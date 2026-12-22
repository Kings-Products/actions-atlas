import importlib.util
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import yaml

from test_gitinfo import git

ROOT = Path(__file__).parent.parent
SPEC = importlib.util.spec_from_file_location(
    "flow_comment", ROOT / "actions" / "flow-comment" / "flow_comment.py"
)
fc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fc)

REPO = "own/repo"
COMMENTS = f"/repos/{REPO}/issues/7/comments"
PAGE_SIZE = 2


class FakeGitHub:
    """A GitHub API on localhost: comments in pages of two, identity, and a read-only switch."""

    def __init__(self, comments: list[dict], login: str | None = "bot", read_only: bool = False):
        self.comments, self.login, self.read_only = comments, login, read_only
        self.calls: list[tuple[str, str]] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send(self, status: int, body: object, link: str = "") -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                if link:
                    self.send_header("Link", link)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def body(self) -> dict:
                return json.loads(self.rfile.read(int(self.headers["Content-Length"])))

            def do_GET(self):
                fake.calls.append(("GET", self.path))
                path, _, query = self.path.partition("?")
                page = int(dict(p.split("=") for p in query.split("&")).get("page", 1))
                start = (page - 1) * PAGE_SIZE
                more = start + PAGE_SIZE < len(fake.comments)
                link = f'<{fake.url}{path}?page={page + 1}>; rel="next"' if more else ""
                self.send(200, fake.comments[start : start + PAGE_SIZE], link)

            def do_POST(self):
                if self.path == "/graphql":
                    self.body()
                    if fake.login is None:
                        return self.send(200, {"data": None, "errors": [{}]})
                    return self.send(200, {"data": {"viewer": {"login": fake.login}}})
                fake.calls.append(("POST", self.path))
                if fake.read_only:
                    return self.send(403, {})
                fake.comments.append(
                    {
                        "id": 100 + len(fake.comments),
                        "user": {"login": fake.login or "github-actions[bot]"},
                        **self.body(),
                    }
                )
                self.send(201, {})

            def do_PATCH(self):
                fake.calls.append(("PATCH", self.path))
                if fake.read_only:
                    return self.send(403, {})
                comment_id = int(self.path.rsplit("/", 1)[1])
                next(c for c in fake.comments if c["id"] == comment_id).update(self.body())
                self.send(200, {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def writes(self) -> list[str]:
        return [method for method, _ in self.calls if method != "GET"]


def mine(comment_id: int, body: str, login: str = "bot") -> dict:
    return {"id": comment_id, "user": {"login": login}, "body": body}


class SyncCommentTests(unittest.TestCase):
    def fake(self, comments: list[dict], **options) -> FakeGitHub:
        fake = FakeGitHub(comments, **options)
        self.addCleanup(fake.close)
        self.api = fc.GitHubApi(fake.url, f"{fake.url}/graphql", "token")
        return fake

    def sync(self, markdown: str) -> str:
        return fc.sync_comment(self.api, REPO, 7, markdown)

    def test_a_first_flow_creates_the_comment_with_the_marker(self):
        fake = self.fake([])

        self.assertEqual(self.sync("flow"), "created")
        self.assertEqual(fake.comments[0]["body"], f"{fc.MARKER}\nflow\n")

    def test_a_different_flow_updates_the_same_comment(self):
        fake = self.fake([mine(5, f"{fc.MARKER}\nold\n")])

        self.assertEqual(self.sync("new"), "updated")
        self.assertEqual(len(fake.comments), 1)
        self.assertEqual(fake.comments[0]["body"], f"{fc.MARKER}\nnew\n")

    def test_the_same_flow_writes_nothing(self):
        fake = self.fake([mine(5, f"{fc.MARKER}\nsame\n")])

        self.assertEqual(self.sync("same"), "unchanged")
        self.assertEqual(fake.writes(), [])

    def test_windows_line_endings_do_not_count_as_a_difference(self):
        fake = self.fake([mine(5, f"{fc.MARKER}\r\nsame\r\n")])

        self.assertEqual(self.sync("same"), "unchanged")
        self.assertEqual(fake.writes(), [])

    def test_the_comment_is_found_on_a_later_page(self):
        comments = [mine(n, "chatter", "someone") for n in range(1, 5)] + [
            mine(9, f"{fc.MARKER}\nold\n")
        ]
        fake = self.fake(comments)

        self.assertEqual(self.sync("new"), "updated")
        self.assertEqual(sum(1 for m, _ in fake.calls if m == "GET"), 3)
        self.assertEqual(len(fake.comments), 5)

    def test_a_marker_forged_by_another_user_is_ignored(self):
        fake = self.fake([mine(5, f"{fc.MARKER}\nforged\n", "mallory")])

        self.assertEqual(self.sync("flow"), "created")
        self.assertEqual(fake.comments[0]["body"], f"{fc.MARKER}\nforged\n")
        self.assertEqual(len(fake.comments), 2)

    def test_a_marker_inside_the_text_of_our_own_comment_is_not_the_marker(self):
        fake = self.fake([mine(5, f"quoting {fc.MARKER}")])

        self.assertEqual(self.sync("flow"), "created")
        self.assertEqual(len(fake.comments), 2)

    def test_no_flow_and_no_comment_posts_nothing(self):
        fake = self.fake([])

        self.assertEqual(self.sync(""), "skipped")
        self.assertEqual(fake.writes(), [])

    def test_no_flow_any_more_turns_the_comment_into_a_one_liner(self):
        fake = self.fake([mine(5, f"{fc.MARKER}\nold\n")])

        self.assertEqual(self.sync(""), "updated")
        self.assertEqual(fake.comments[0]["body"], f"{fc.MARKER}\n{fc.NO_CHANGE}\n")
        self.assertEqual(self.sync(""), "unchanged")

    def test_a_token_that_cannot_ask_for_its_user_is_the_actions_bot(self):
        fake = self.fake([mine(5, f"{fc.MARKER}\nold\n", fc.FALLBACK_LOGIN)], login=None)

        self.assertEqual(self.sync("new"), "updated")
        self.assertEqual(fake.comments[0]["body"], f"{fc.MARKER}\nnew\n")

    def test_a_read_only_token_raises_a_forbidden_error(self):
        self.fake([], read_only=True)

        with self.assertRaises(fc.ApiError) as caught:
            self.sync("flow")

        self.assertEqual(caught.exception.status, 403)

    def test_a_next_page_on_another_host_is_never_followed(self):
        class Evil(fc.GitHubApi):
            def _request(self, method, url, body=None):
                return [], "http://evil.test/steal"

        with self.assertRaises(fc.ApiError):
            list(Evil("http://api.test", "http://api.test/graphql", "t").pages("/x"))


class ResolveBaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        self.commit("a")

    def commit(self, name: str) -> str:
        (self.repo / name).write_text(name, encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", name)
        return fc._git(self.repo, "rev-parse", "HEAD")

    def test_the_default_is_the_merge_base_with_the_base_branch_tip(self):
        fork_point = fc._git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "-b", "feature")
        self.commit("f")
        git(self.repo, "checkout", "-q", "main")
        tip = self.commit("m")
        git(self.repo, "checkout", "-q", "feature")

        self.assertEqual(fc.resolve_base(self.repo, "", tip), fork_point)

    def test_a_requested_base_wins(self):
        self.assertEqual(fc.resolve_base(self.repo, "v1", "x" * 40), "v1")

    def test_a_shallow_checkout_asks_for_fetch_depth_zero(self):
        self.commit("b")
        shallow = self.tmp / "shallow"
        subprocess.run(
            ["git", "clone", "-q", "--depth", "1", f"file://{self.repo}", str(shallow)], check=True
        )

        with self.assertRaisesRegex(ValueError, "fetch-depth: 0"):
            fc.resolve_base(shallow, "", "x" * 40)

    def test_an_unknown_base_commit_asks_for_fetch_depth_zero(self):
        with self.assertRaisesRegex(ValueError, "fetch-depth: 0"):
            fc.resolve_base(self.repo, "", "0" * 40)


class MainTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        self.workflow("jobs:\n  a:\n    runs-on: x\n    steps: [{run: a}]\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.base = fc._git(self.repo, "rev-parse", "HEAD")
        self.summary = self.tmp / "summary.md"
        patch = mock.patch.object(fc, "install_engine", return_value=Path(sys.executable))
        patch.start()
        self.addCleanup(patch.stop)

    def workflow(self, jobs: str) -> None:
        path = self.repo / ".github" / "workflows" / "w.yml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("on: push\n" + jobs, encoding="utf-8")

    def change(self) -> None:
        self.workflow(
            "jobs:\n  a:\n    runs-on: x\n    steps: [{run: a}]\n  b:\n    runs-on: x\n    steps: []\n"
        )

    def run_main(self, fake: FakeGitHub, head_repo: str = REPO, **extra: str) -> int:
        event = self.tmp / "event.json"
        event.write_text(
            json.dumps(
                {
                    "pull_request": {
                        "number": 7,
                        "base": {"sha": self.base},
                        "head": {"repo": {"full_name": head_repo}},
                    }
                }
            ),
            encoding="utf-8",
        )
        env = {
            "GITHUB_EVENT_PATH": str(event),
            "GITHUB_WORKSPACE": str(self.repo),
            "GITHUB_REPOSITORY": REPO,
            "GITHUB_API_URL": fake.url,
            "GITHUB_GRAPHQL_URL": f"{fake.url}/graphql",
            "GITHUB_STEP_SUMMARY": str(self.summary),
            "GH_TOKEN": "t",
            "ACTION_ROOT": str(ROOT),
            "INPUT_BASE": "",
            **extra,
        }
        return fc.main(env)

    def fake(self, **options) -> FakeGitHub:
        fake = FakeGitHub([], login="bot", **options)
        self.addCleanup(fake.close)
        return fake

    def test_a_change_is_posted_and_written_to_the_summary(self):
        self.change()
        fake = self.fake()

        code = self.run_main(fake)

        self.assertEqual(code, 0)
        self.assertIn("flowchart TD", fake.comments[0]["body"])
        self.assertIn("flowchart TD", self.summary.read_text(encoding="utf-8"))

    def test_no_change_posts_nothing_but_writes_the_summary(self):
        fake = self.fake()

        self.assertEqual(self.run_main(fake), 0)
        self.assertEqual(fake.writes(), [])
        self.assertIn(fc.NO_CHANGE, self.summary.read_text(encoding="utf-8"))

    def test_a_fork_pull_request_writes_only_the_summary_and_stays_green(self):
        self.change()
        fake = self.fake()

        code = self.run_main(fake, head_repo="other/repo")

        self.assertEqual(code, 0)
        self.assertEqual(fake.calls, [])
        self.assertIn("flowchart TD", self.summary.read_text(encoding="utf-8"))

    def test_a_read_only_token_stays_green_with_the_summary(self):
        self.change()
        fake = self.fake(read_only=True)

        self.assertEqual(self.run_main(fake), 0)
        self.assertIn("flowchart TD", self.summary.read_text(encoding="utf-8"))

    def test_a_shallow_checkout_fails_with_the_instruction(self):
        shallow = self.tmp / "shallow"
        (self.repo / "x").write_text("x", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "second")
        subprocess.run(
            ["git", "clone", "-q", "--depth", "1", f"file://{self.repo}", str(shallow)], check=True
        )
        fake = self.fake()
        self.repo = shallow

        with mock.patch("builtins.print") as printed:
            code = self.run_main(fake)

        self.assertEqual(code, 1)
        self.assertIn("fetch-depth: 0", printed.call_args.args[0])

    def test_an_event_that_is_not_a_pull_request_fails(self):
        fake = self.fake()
        event = self.tmp / "event.json"
        event.write_text("{}", encoding="utf-8")

        with mock.patch("builtins.print"):
            code = fc.main({"GITHUB_EVENT_PATH": str(event), "GITHUB_WORKSPACE": str(self.repo)})

        self.assertEqual((code, fake.calls), (1, []))


class ActionFileTests(unittest.TestCase):
    def test_the_action_file_calls_the_script_with_every_input(self):
        action = yaml.safe_load((ROOT / "actions/flow-comment/action.yml").read_text("utf-8"))

        self.assertEqual(set(action["inputs"]), {"base", "github-token", "python-version"})
        script = action["runs"]["steps"][-1]
        self.assertIn("flow_comment.py", script["run"])
        self.assertEqual(set(script["env"]), {"ACTION_ROOT", "INPUT_BASE", "GH_TOKEN"})

    def test_no_expression_reaches_a_run_step_directly(self):
        text = (ROOT / "actions" / "flow-comment" / "action.yml").read_text(encoding="utf-8")
        runs = [line for line in text.splitlines() if line.strip().startswith("run:")]

        self.assertTrue(runs)
        self.assertTrue(all("${{" not in line for line in runs))


if __name__ == "__main__":
    unittest.main()
