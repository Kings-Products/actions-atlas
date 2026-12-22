import contextlib
import http.client
import importlib.util
import io
import json
import os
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
ACTION_DIR = ROOT / "actions" / "flow-comment"
SPEC = importlib.util.spec_from_file_location("flow_comment", ACTION_DIR / "flow_comment.py")
fc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fc)

REPO = "own/repo"
COMMENTS = f"/repos/{REPO}/issues/7/comments"
PAGE_SIZE = 2
SHA = "abcdef0123456789abcdef0123456789abcdef01"
FOOTER = "<sub>Drawn for commit `abcdef0`</sub>"


class FakeGitHub:
    """A GitHub API on localhost: comments in pages of two, identity, faults and a read-only switch.

    `faults` is a list of (method, status, headers, raw body); the first one that matches a request
    is answered instead of the normal reply. Method "GRAPHQL" is the identity query; status 0 drops
    the connection. `auth` collects the Authorization header of every request.
    """

    def __init__(self, comments: list[dict], login: str | None = "bot", read_only: bool = False):
        self.comments, self.login, self.read_only = comments, login, read_only
        self.calls: list[tuple[str, str]] = []
        self.auth: list[str | None] = []
        self.faults: list[tuple[str, int, dict, bytes]] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send(self, status: int, body: object, link: str = "") -> None:
                self.send_raw(status, json.dumps(body).encode(), {"Link": link} if link else {})

            def send_raw(self, status: int, data: bytes, headers: dict) -> None:
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def body(self) -> dict:
                return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))

            def faulted(self, method: str) -> bool:
                fake.auth.append(self.headers.get("Authorization"))
                for fault in fake.faults:
                    if fault[0] == method:
                        fake.faults.remove(fault)
                        _, status, headers, data = fault
                        if status == 0:
                            self.close_connection = True
                        else:
                            self.send_raw(status, data, headers)
                        return True
                return False

            def do_GET(self):
                fake.calls.append(("GET", self.path))
                if self.faulted("GET"):
                    return
                path, _, query = self.path.partition("?")
                page = int(dict(p.split("=") for p in query.split("&")).get("page", 1))
                start = (page - 1) * PAGE_SIZE
                more = start + PAGE_SIZE < len(fake.comments)
                link = f'<{fake.url}{path}?page={page + 1}>; rel="next"' if more else ""
                self.send(200, fake.comments[start : start + PAGE_SIZE], link)

            def do_POST(self):
                if self.path == "/graphql":
                    self.body()
                    fake.calls.append(("GRAPHQL", self.path))
                    if self.faulted("GRAPHQL"):
                        return
                    if fake.login is None:
                        return self.send(200, {"data": None, "errors": [{}]})
                    return self.send(200, {"data": {"viewer": {"login": fake.login}}})
                fake.calls.append(("POST", self.path))
                if self.faulted("POST"):
                    return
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
                if self.faulted("PATCH"):
                    return
                if fake.read_only:
                    return self.send(403, {})
                comment_id = int(self.path.rsplit("/", 1)[1])
                next(c for c in fake.comments if c["id"] == comment_id).update(self.body())
                self.send(200, {})

            def do_DELETE(self):
                fake.calls.append(("DELETE", self.path))
                if self.faulted("DELETE"):
                    return
                comment_id = int(self.path.rsplit("/", 1)[1])
                fake.comments[:] = [c for c in fake.comments if c["id"] != comment_id]
                self.send_raw(204, b"", {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def count(self, method: str) -> int:
        return sum(1 for m, _ in self.calls if m == method)

    def writes(self) -> list[str]:
        return [m for m, _ in self.calls if m not in ("GET", "GRAPHQL")]

    def fail(self, method: str, status: int, headers: dict | None = None, data: bytes = b"{}"):
        self.faults.append((method, status, headers or {}, data))


def mine(comment_id: int, body: str, login: str = "bot") -> dict:
    return {"id": comment_id, "user": {"login": login}, "body": body}


def body_of(text: str, footer: str = FOOTER) -> str:
    return f"{fc.MARKER}\n{text}\n\n{footer}\n"


class SyncCommentTests(unittest.TestCase):
    def fake(self, comments: list[dict], fallback: str | None = None, **options) -> FakeGitHub:
        fake = FakeGitHub(comments, **options)
        self.addCleanup(fake.close)
        self.api = fc.GitHubApi(fake.url, f"{fake.url}/graphql", "token", fallback)
        self.api.wait = 0
        return fake

    def sync(self, markdown: str, sha: str = SHA) -> str:
        return fc.sync_comment(self.api, REPO, 7, markdown, sha)

    def test_a_first_flow_creates_the_comment_with_the_marker_and_the_commit(self):
        fake = self.fake([])

        self.assertEqual(self.sync("flow"), "created")
        self.assertEqual(fake.comments[0]["body"], body_of("flow"))

    def test_a_different_flow_updates_the_same_comment(self):
        fake = self.fake([mine(5, body_of("old"))])

        self.assertEqual(self.sync("new"), "updated")
        self.assertEqual(len(fake.comments), 1)
        self.assertEqual(fake.comments[0]["body"], body_of("new"))

    def test_the_same_flow_writes_nothing(self):
        fake = self.fake([mine(5, body_of("same"))])

        self.assertEqual(self.sync("same"), "unchanged")
        self.assertEqual(fake.writes(), [])

    def test_a_push_with_the_same_flow_writes_nothing_though_the_commit_changed(self):
        fake = self.fake([mine(5, body_of("same"))])

        self.assertEqual(self.sync("same", sha="1234567" + "0" * 33), "unchanged")
        self.assertEqual(fake.writes(), [])

    def test_windows_line_endings_do_not_count_as_a_difference(self):
        fake = self.fake([mine(5, body_of("same").replace("\n", "\r\n"))])

        self.assertEqual(self.sync("same"), "unchanged")
        self.assertEqual(fake.writes(), [])

    def test_the_comment_is_found_on_a_later_page(self):
        comments = [mine(n, "chatter", "someone") for n in range(1, 5)] + [mine(9, body_of("old"))]
        fake = self.fake(comments)

        self.assertEqual(self.sync("new"), "updated")
        self.assertEqual(fake.count("GET"), 3)
        self.assertEqual(len(fake.comments), 5)

    def test_a_marker_forged_by_another_user_is_ignored(self):
        fake = self.fake([mine(5, body_of("forged"), "mallory")])

        self.assertEqual(self.sync("flow"), "created")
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
        fake = self.fake([mine(5, body_of("old"))])

        self.assertEqual(self.sync(""), "updated")
        self.assertEqual(fake.comments[0]["body"], body_of(fc.NO_CHANGE))
        self.assertEqual(self.sync(""), "unchanged")

    def test_with_several_comments_of_ours_the_first_is_updated_and_the_rest_deleted(self):
        fake = self.fake(
            [mine(5, body_of("old")), mine(6, body_of("old")), mine(7, "chatter", "x")]
        )

        self.assertEqual(self.sync("new"), "updated")
        self.assertEqual([c["id"] for c in fake.comments], [5, 7])
        self.assertEqual(fake.comments[0]["body"], body_of("new"))

    def test_duplicates_are_deleted_even_when_the_first_is_up_to_date(self):
        fake = self.fake([mine(5, body_of("same")), mine(6, body_of("same"))])

        self.sync("same")

        self.assertEqual([c["id"] for c in fake.comments], [5])
        self.assertEqual(fake.count("PATCH"), 0)

    def test_a_duplicate_already_deleted_by_another_run_is_fine(self):
        fake = self.fake([mine(5, body_of("same")), mine(6, body_of("same"))])
        fake.fail("DELETE", 404)

        self.assertEqual(self.sync("same"), "unchanged")

    def test_the_workflows_own_token_falls_back_to_the_actions_bot_when_graphql_refuses(self):
        fake = self.fake(
            [mine(5, body_of("old"), fc.FALLBACK_LOGIN)], fallback=fc.FALLBACK_LOGIN, login=None
        )

        self.assertEqual(self.sync("new"), "updated")
        self.assertEqual(fake.comments[0]["body"], body_of("new"))

    def test_any_other_token_that_graphql_refuses_is_an_error_not_a_guess(self):
        fake = self.fake([mine(5, body_of("old"), "my-app[bot]")], login=None)

        with self.assertRaises(fc.ApiError):
            self.sync("new")
        self.assertEqual(fake.writes(), [])

    def test_a_flow_too_large_for_a_comment_becomes_the_summary_note(self):
        fake = self.fake([])

        self.sync("x" * fc.MAX_BODY)

        self.assertEqual(fake.comments[0]["body"], body_of(fc.TOO_LARGE))

    def test_the_fullest_body_still_fits_in_the_limit_with_the_failure_line(self):
        text = "x" * (fc.BODY_BUDGET - 200)

        body = fc.compose_body(text, SHA)

        self.assertIn(text, body)
        self.assertLessEqual(len(fc.add_warning(body, SHA)), fc.MAX_BODY)

    def test_the_token_is_sent_as_a_bearer_on_every_request(self):
        fake = self.fake([mine(5, body_of("old")), mine(6, body_of("old"))])

        self.sync("new")

        self.assertGreaterEqual(len(fake.auth), 4)
        self.assertEqual(set(fake.auth), {"Bearer token"})

    def test_a_next_page_on_another_host_is_never_followed(self):
        class Evil(fc.GitHubApi):
            def _send(self, method, url, body):
                return [], "http://evil.test/steal"

        with self.assertRaises(fc.ApiError):
            list(Evil("http://api.test", "http://api.test/graphql", "t").pages("/x"))


class MarkFailedTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeGitHub([mine(5, body_of("drawing"))])
        self.addCleanup(self.fake.close)
        self.api = fc.GitHubApi(self.fake.url, f"{self.fake.url}/graphql", "t")
        self.api.wait = 0

    def mark(self, sha: str = SHA) -> None:
        fc.mark_failed(self.api, REPO, 7, sha)

    def test_the_comment_gets_a_line_on_top_below_the_marker(self):
        self.mark()

        lines = self.fake.comments[0]["body"].splitlines()
        self.assertEqual(lines[0], fc.MARKER)
        self.assertIn("last run failed for commit `abcdef0`", lines[1])
        self.assertIn("drawing", lines)

    def test_marking_twice_keeps_one_line_and_the_second_write_is_skipped(self):
        self.mark()
        self.mark()

        self.assertEqual(self.fake.count("PATCH"), 1)
        self.assertEqual(self.fake.comments[0]["body"].count("last run failed"), 1)

    def test_a_later_failure_replaces_the_commit_of_the_line(self):
        self.mark()
        self.mark("1234567" + "0" * 33)

        self.assertEqual(self.fake.comments[0]["body"].count("last run failed"), 1)
        self.assertIn("`1234567`", self.fake.comments[0]["body"])

    def test_a_good_run_removes_the_line(self):
        self.mark()

        fc.sync_comment(self.api, REPO, 7, "drawing", SHA)

        self.assertEqual(self.fake.comments[0]["body"], body_of("drawing"))

    def test_with_no_comment_of_ours_nothing_is_created(self):
        self.fake.comments.clear()

        self.mark()

        self.assertEqual(self.fake.writes(), [])


class ApiErrorTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeGitHub([mine(5, body_of("old"))])
        self.addCleanup(self.fake.close)
        self.api = fc.GitHubApi(self.fake.url, f"{self.fake.url}/graphql", "t")
        self.api.wait = 0

    def update(self) -> None:
        self.api.update_comment(REPO, 5, "new")

    def test_401_means_the_token_is_refused(self):
        self.fake.fail("PATCH", 401)

        with self.assertRaises(fc.ApiError) as caught:
            self.update()

        self.assertTrue(caught.exception.refused)
        self.assertEqual(self.fake.count("PATCH"), 1)

    def test_403_without_rate_limit_signs_means_the_token_is_refused(self):
        self.fake.fail("PATCH", 403, data=b'{"message": "Resource not accessible by integration"}')

        with self.assertRaises(fc.ApiError) as caught:
            self.update()

        self.assertTrue(caught.exception.refused)

    def test_403_with_a_rate_limit_sign_is_retried_and_is_not_a_refusal(self):
        signs = [
            ({"Retry-After": "1"}, b"{}"),
            ({"x-ratelimit-remaining": "0"}, b"{}"),
            ({}, b'{"message": "You have exceeded a secondary Rate Limit"}'),
        ]
        for headers, data in signs:
            with self.subTest(headers=headers, data=data):
                self.fake.calls.clear()
                for _ in range(fc.ATTEMPTS):
                    self.fake.fail("PATCH", 403, headers, data)

                with self.assertRaises(fc.ApiError) as caught:
                    self.update()

                self.assertFalse(caught.exception.refused)
                self.assertEqual(self.fake.count("PATCH"), fc.ATTEMPTS)

    def test_429_without_any_other_sign_is_retried(self):
        self.fake.fail("PATCH", 429)

        self.update()

        self.assertEqual(self.fake.count("PATCH"), 2)
        self.assertEqual(self.fake.comments[0]["body"], "new")

    def slept(self, retry_after: str) -> float:
        """Fail once with `retry_after` and return how long the client asked to sleep."""
        self.fake.fail("PATCH", 429, {"Retry-After": retry_after})
        with (
            mock.patch.object(fc.time, "sleep") as sleep,
            mock.patch.object(fc.time, "time", return_value=1_445_412_480.0),
        ):
            self.update()
        return sleep.call_args.args[0]

    def test_the_wait_is_what_retry_after_asks_for(self):
        for value, seconds in (("7", 7.0), ("Wed, 21 Oct 2015 07:28:30 GMT", 30.0)):
            with self.subTest(value):
                self.assertEqual(self.slept(value), seconds)

    def test_the_wait_is_capped_however_long_retry_after_is(self):
        for value in ("3600", "9" * 5000, "Fri, 01 Jan 2100 00:00:00 GMT"):
            with self.subTest(value[:20]):
                self.assertEqual(self.slept(value), fc.MAX_RETRY_WAIT)

    def test_a_retry_after_that_is_past_or_unreadable_adds_no_wait(self):
        for value in ("Wed, 21 Oct 2015 07:00:00 GMT", "soon", "-5", "\u00b2"):
            with self.subTest(value):
                self.assertEqual(fc._retry_after(value), 0.0)

    def test_a_server_error_is_retried_until_it_works(self):
        self.fake.fail("PATCH", 500)
        self.fake.fail("PATCH", 502)

        self.update()

        self.assertEqual(self.fake.count("PATCH"), 3)
        self.assertEqual(self.fake.comments[0]["body"], "new")

    def test_a_server_error_that_never_ends_raises_after_the_attempts(self):
        for _ in range(fc.ATTEMPTS):
            self.fake.fail("PATCH", 500)

        with self.assertRaises(fc.ApiError) as caught:
            self.update()

        self.assertEqual(caught.exception.status, 500)
        self.assertEqual(self.fake.count("PATCH"), fc.ATTEMPTS)

    def test_a_list_request_is_retried(self):
        self.fake.fail("GET", 503)

        self.assertEqual(len(list(self.api.pages(COMMENTS + "?per_page=100"))), 1)

    def test_the_identity_query_is_retried(self):
        self.fake.fail("GRAPHQL", 500)

        self.assertEqual(self.api.login(), "bot")

    def test_creating_a_comment_is_never_retried(self):
        self.fake.fail("POST", 500)
        self.fake.fail("POST", 500)

        with self.assertRaises(fc.ApiError):
            self.api.create_comment(REPO, 7, "x")

        self.assertEqual(self.fake.count("POST"), 1)

    def test_a_dropped_connection_is_an_api_error_after_retries(self):
        for _ in range(fc.ATTEMPTS):
            self.fake.fail("PATCH", 0)

        with self.assertRaises(fc.ApiError) as caught:
            self.update()

        self.assertEqual(caught.exception.status, 0)
        self.assertEqual(self.fake.count("PATCH"), fc.ATTEMPTS)

    def test_a_truncated_answer_is_an_api_error(self):
        broken = http.client.IncompleteRead(b"")

        with (
            mock.patch.object(fc.urllib.request, "urlopen", side_effect=broken),
            self.assertRaises(fc.ApiError),
        ):
            self.api.update_comment(REPO, 5, "new")

    def test_an_answer_that_is_not_json_is_an_api_error(self):
        self.fake.fail("GET", 200, data=b"<html>")
        self.fake.fail("GET", 200, data=b"<html>")
        self.fake.fail("GET", 200, data=b"<html>")

        with self.assertRaises(fc.ApiError):
            list(self.api.pages(COMMENTS + "?per_page=100"))

    def test_an_address_nobody_listens_on_is_an_api_error(self):
        api = fc.GitHubApi("http://127.0.0.1:1", "http://127.0.0.1:1/graphql", "t")
        api.wait = 0

        with self.assertRaises(fc.ApiError):
            list(api.pages("/x"))


def pull_of(head: str, base_sha: str, base_ref: str = "main") -> dict:
    return {"head": {"sha": head}, "base": {"ref": base_ref, "sha": base_sha}}


class ResolveBaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        self.fork_point = self.commit("a")

    def sha(self, ref: str = "HEAD") -> str:
        return fc._git(self.repo, "rev-parse", ref)

    def commit(self, name: str) -> str:
        (self.repo / name).write_text(name, encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", name)
        return self.sha()

    def diverge(self) -> tuple[str, str]:
        """Add a commit to a feature branch and one to main; end on the feature branch."""
        git(self.repo, "checkout", "-q", "-b", "feature")
        head = self.commit("f")
        git(self.repo, "checkout", "-q", "main")
        tip = self.commit("m")
        git(self.repo, "checkout", "-q", "feature")
        return head, tip

    def test_the_default_is_the_merge_base_with_the_remote_base_branch(self):
        head, tip = self.diverge()
        git(self.repo, "update-ref", "refs/remotes/origin/main", tip)

        base = fc.resolve_base(self.repo, "", pull_of(head, base_sha=head))

        self.assertEqual(base, self.fork_point)

    def test_without_the_remote_branch_the_base_commit_of_the_event_is_used(self):
        head, _ = self.diverge()

        base = fc.resolve_base(self.repo, "", pull_of(head, base_sha=self.fork_point))

        self.assertEqual(base, self.fork_point)

    def test_a_merge_commit_of_the_head_is_compared_with_its_first_parent(self):
        head, tip = self.diverge()
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge", "feature")

        base = fc.resolve_base(self.repo, "", pull_of(head, base_sha=self.fork_point))

        self.assertEqual(base, tip)

    def test_a_plain_head_already_in_the_base_branch_has_nothing_to_compare(self):
        head, _ = self.diverge()
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge", "feature")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "main")
        git(self.repo, "checkout", "-q", head)

        with self.assertRaises(fc.AlreadyMergedError):
            fc.resolve_base(self.repo, "", pull_of(head, base_sha=self.fork_point))

    def test_a_merged_head_is_found_through_the_base_commit_without_the_remote_branch(self):
        head, _ = self.diverge()

        with self.assertRaises(fc.AlreadyMergedError):
            fc.resolve_base(self.repo, "", pull_of(head, base_sha=head))

    def test_a_checkout_that_is_not_the_pull_request_is_refused(self):
        head, tip = self.diverge()
        git(self.repo, "checkout", "-q", "main")

        with self.assertRaisesRegex(ValueError, "neither the pull request head"):
            fc.resolve_base(self.repo, "", pull_of(head, base_sha=tip))

    def test_a_merge_whose_second_parent_is_not_the_head_is_refused(self):
        head, _ = self.diverge()
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge", "feature")

        with self.assertRaisesRegex(ValueError, "neither the pull request head"):
            fc.resolve_base(self.repo, "", pull_of("1" * 40, base_sha=head))

    def test_a_requested_base_that_exists_wins(self):
        self.diverge()

        base = fc.resolve_base(self.repo, "main", pull_of("1" * 40, base_sha="0" * 40))

        self.assertEqual(base, "main")

    def test_a_requested_base_that_does_not_exist_is_refused(self):
        with self.assertRaisesRegex(ValueError, "not a commit of the checkout"):
            fc.resolve_base(self.repo, "v9", pull_of("1" * 40, base_sha="0" * 40))

    def shallow(self) -> Path:
        self.commit("b")
        shallow = self.tmp / "shallow"
        subprocess.run(
            ["git", "clone", "-q", "--depth", "1", f"file://{self.repo}", str(shallow)], check=True
        )
        git(shallow, "update-ref", "-d", "refs/remotes/origin/main")
        return shallow

    def test_a_shallow_checkout_with_a_requested_base_it_has_goes_on(self):
        shallow = self.shallow()

        base = fc.resolve_base(shallow, "HEAD", pull_of("1" * 40, base_sha="0" * 40))

        self.assertEqual(base, "HEAD")

    def test_a_shallow_checkout_missing_the_base_asks_for_fetch_depth_zero(self):
        shallow = self.shallow()
        head = fc._git(shallow, "rev-parse", "HEAD")

        with self.assertRaisesRegex(ValueError, "shallow.*fetch-depth: 0"):
            fc.resolve_base(shallow, "", pull_of(head, base_sha=self.fork_point))

    def test_an_unknown_base_commit_asks_for_fetch_depth_zero(self):
        with self.assertRaisesRegex(ValueError, "fetch-depth: 0"):
            fc.resolve_base(self.repo, "", pull_of(self.sha(), base_sha="0" * 40))

    def test_git_failures_show_gits_own_message(self):
        # A CI runner's own configuration may trust every folder.
        other_owner = {
            "GIT_TEST_ASSUME_DIFFERENT_OWNER": "1",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        with (
            mock.patch.dict(os.environ, other_owner),
            mock.patch.object(fc, "_CHILD_VARIABLES", fc._CHILD_VARIABLES | set(other_owner)),
            contextlib.redirect_stdout(io.StringIO()) as log,
            self.assertRaisesRegex(RuntimeError, "dubious ownership"),
        ):
            fc.resolve_base(self.repo, "", pull_of(self.sha(), base_sha=self.fork_point))

        self.assertIn("dubious ownership", log.getvalue())


class ChildProcessTests(unittest.TestCase):
    """What the action's children may see: no secret, no workspace folder, no workflow commands."""

    SECRETS = ("GH_TOKEN", "GITHUB_TOKEN", "DEFAULT_TOKEN")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = mock.patch.dict(
            os.environ,
            {"GH_TOKEN": "secret", "GITHUB_TOKEN": "secret", "DEFAULT_TOKEN": "secret"},
        )
        env.start()
        self.addCleanup(env.stop)

    def record(self) -> list[mock.call]:
        calls = []

        def fake_run(command, **options):
            calls.append((command, options))
            return subprocess.CompletedProcess(command, 0, "", "")

        patch = mock.patch.object(fc.subprocess, "run", side_effect=fake_run)
        patch.start()
        self.addCleanup(patch.stop)
        return calls

    def test_installing_runs_an_isolated_pip_in_the_temporary_folder_without_the_token(self):
        calls = self.record()
        folder = self.tmp / "venv"

        python = fc.install_engine(ROOT, folder)

        (_, venv_options), (pip, pip_options) = calls
        expected = [str(python), "-I", "-m", "pip", "install", "--quiet"]
        self.assertEqual(pip, [*expected, "--disable-pip-version-check", str(ROOT)])
        self.assertEqual(pip_options["cwd"], self.tmp)
        self.assertEqual(venv_options["cwd"], self.tmp)
        for options in (venv_options, pip_options):
            self.assertFalse(set(self.SECRETS) & set(options["env"]))
        self.assertEqual(pip_options["env"]["SETUPTOOLS_SCM_PRETEND_VERSION"], "0.0.0+flowcomment")

    def test_the_flow_runs_isolated_in_the_temporary_folder_without_the_token(self):
        calls = self.record()

        fc.run_flow(Path("py"), self.tmp / "ws", "base", self.tmp / "flow.md")

        ((command, options),) = calls
        self.assertEqual(command[:4], ["py", "-I", "-m", "actions_atlas"])
        self.assertEqual(options["cwd"], self.tmp)
        self.assertFalse(set(self.SECRETS) & set(options["env"]))

    def test_git_runs_by_its_absolute_path_without_the_token(self):
        calls = self.record()

        fc._git(self.tmp, "status")

        ((command, options),) = calls
        self.assertTrue(Path(command[0]).is_absolute())
        self.assertFalse(set(self.SECRETS) & set(options["env"]))

    def child_env(self, **variables: str) -> dict[str, str]:
        with mock.patch.dict(os.environ, variables, clear=True):
            return fc._child_env()

    def test_a_secret_or_a_loader_variable_never_reaches_a_child(self):
        names = """
            NPM_TOKEN AWS_SECRET_ACCESS_KEY ACTIONS_RUNTIME_TOKEN INPUT_GITHUB-TOKEN SOMETHING
            LD_PRELOAD LD_LIBRARY_PATH DYLD_INSERT_LIBRARIES PYTHONPATH PYTHONHOME
            GIT_CONFIG_PARAMETERS
        """.split()  # noqa: SIM905

        env = self.child_env(**dict.fromkeys(names, "x"))

        self.assertEqual(env, {})

    def test_what_git_and_pip_need_reaches_a_child_in_any_letter_case(self):
        names = """
            PATH HOME SystemRoot TEMP LC_ALL https_proxy NO_PROXY SSL_CERT_FILE PIP_INDEX_URL
            PIP_CERT GIT_SSL_CAINFO
        """.split()  # noqa: SIM905

        env = self.child_env(**dict.fromkeys(names, "x"))

        self.assertEqual({name.upper() for name in env}, {name.upper() for name in names})

    def test_only_the_interpreters_own_library_folder_stays_in_ld_library_path(self):
        own = str(Path(sys.base_prefix) / "lib")

        env = self.child_env(LD_LIBRARY_PATH=os.pathsep.join(["/elsewhere", own]))

        self.assertEqual(env, {"LD_LIBRARY_PATH": own})

    def test_the_library_folder_is_recognised_with_a_trailing_slash(self):
        own = str(Path(sys.base_prefix) / "lib")

        env = self.child_env(LD_LIBRARY_PATH=f"{own}/")

        self.assertEqual(env, {"LD_LIBRARY_PATH": own})

    def test_git_is_told_not_to_start_programs_from_the_checkouts_config(self):
        calls = self.record()

        fc._git(self.tmp, "status")

        ((command, _),) = calls
        for option in (
            "core.fsmonitor=false",
            f"core.hooksPath={os.devnull}",
            "protocol.allow=never",
        ):
            self.assertIn(option, command)

    def plant_pip(self, folder: Path) -> Path:
        marker = self.tmp / f"ran-{folder.name}"
        folder.mkdir(exist_ok=True)
        (folder / "pip.py").write_text(
            f"import os, pathlib\n"
            f"pathlib.Path({str(marker)!r}).write_text(os.environ.get('GH_TOKEN', 'no token'))\n"
            "raise SystemExit(0)\n",
            encoding="utf-8",
        )
        return marker

    def install_nothing(self, folder: Path) -> None:
        """Run the real install against a path pip cannot use (no network is needed to fail)."""
        with self.assertRaises(RuntimeError):
            fc.install_engine(self.tmp / "no-such-project", folder)

    def test_a_pip_py_in_the_workspace_never_runs(self):
        workspace = self.tmp / "workspace"
        marker = self.plant_pip(workspace)
        before = Path.cwd()
        os.chdir(workspace)
        self.addCleanup(os.chdir, before)

        self.install_nothing(self.tmp / "temp" / "venv")

        self.assertFalse(marker.exists())

    def test_a_pip_py_next_to_the_environment_does_not_run_with_the_isolated_flag(self):
        marker = self.plant_pip(self.tmp / "temp")

        self.install_nothing(self.tmp / "temp" / "venv")

        self.assertFalse(marker.exists())

    def test_a_child_that_takes_too_long_is_an_error(self):
        with (
            mock.patch.object(fc.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 1)),
            self.assertRaisesRegex(RuntimeError, "did not finish"),
        ):
            fc.run_flow(Path("py"), self.tmp, "base", self.tmp / "flow.md")

    def test_the_stderr_is_logged_between_stop_commands_lines_with_a_random_token(self):
        logs = []
        for _ in range(2):
            with contextlib.redirect_stdout(io.StringIO()) as log:
                fc._log_untrusted("::set-output name=x::y\nreal reason\n")
            logs.append(log.getvalue().splitlines())

        first, second = logs
        self.assertRegex(first[0], r"^::stop-commands::[0-9a-f]{32}$")
        self.assertEqual(first[1:3], ["::set-output name=x::y", "real reason"])
        self.assertEqual(first[3], "::" + first[0].split("::")[2] + "::")
        self.assertNotEqual(first[0], second[0])

    def test_an_annotation_escapes_percent_and_line_breaks(self):
        with contextlib.redirect_stdout(io.StringIO()) as log:
            fc._annotate("error", "100%\r\n::notice::forged")

        self.assertEqual(log.getvalue(), "::error::100%25%0D%0A::notice::forged\n")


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
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "head")
        self.summary = self.tmp / "summary.md"
        self.engine = Path(sys.executable)
        self.engine_folders: list[Path] = []
        self.event_head = ""
        patch = mock.patch.object(fc, "install_engine", side_effect=self.install)
        patch.start()
        self.addCleanup(patch.stop)
        sleep = mock.patch.object(fc.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def install(self, root: Path, folder: Path) -> Path:
        self.engine_folders.append(folder)
        return self.engine

    def workflow(self, jobs: str) -> None:
        path = self.repo / ".github" / "workflows" / "w.yml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("on: push\n" + jobs, encoding="utf-8")

    def change(self) -> None:
        self.workflow(
            "jobs:\n  a:\n    runs-on: x\n    steps: [{run: a}]\n  b:\n    runs-on: x\n    steps: []\n"
        )

    def head(self) -> str:
        return fc._git(self.repo, "rev-parse", "HEAD")

    def run_main(self, fake: FakeGitHub, head_repo: str = REPO, **extra: str) -> int:
        event = self.tmp / "event.json"
        event.write_text(
            json.dumps(
                {
                    "pull_request": {
                        "number": 7,
                        "base": {"ref": "main", "sha": self.base},
                        "head": {
                            "sha": self.event_head or self.head(),
                            "repo": {"full_name": head_repo},
                        },
                    }
                }
            ),
            encoding="utf-8",
        )
        env = {
            "GITHUB_EVENT_NAME": "pull_request",
            "GITHUB_EVENT_PATH": str(event),
            "GITHUB_WORKSPACE": str(self.repo),
            "GITHUB_REPOSITORY": REPO,
            "GITHUB_API_URL": fake.url,
            "GITHUB_GRAPHQL_URL": f"{fake.url}/graphql",
            "GITHUB_STEP_SUMMARY": str(self.summary),
            "GITHUB_ACTION_PATH": str(ACTION_DIR),
            "GH_TOKEN": "t",
            "INPUT_BASE": "",
            **extra,
        }
        return fc.main(env)

    def fake(self, comments: list[dict] | None = None, **options) -> FakeGitHub:
        fake = FakeGitHub(comments or [], login="bot", **options)
        self.addCleanup(fake.close)
        return fake

    def quiet_main(self, fake: FakeGitHub, **extra: str) -> tuple[int, list[str]]:
        with contextlib.redirect_stdout(io.StringIO()) as log:
            code = self.run_main(fake, **extra)
        return code, log.getvalue().splitlines()

    def test_a_change_is_posted_and_written_to_the_summary(self):
        self.change()
        fake = self.fake()

        code = self.run_main(fake)

        self.assertEqual(code, 0)
        self.assertIn("flowchart TD", fake.comments[0]["body"])
        self.assertIn(f"`{self.head()[:7]}`", fake.comments[0]["body"])
        self.assertIn("flowchart TD", self.summary.read_text(encoding="utf-8"))
        self.assertEqual(set(fake.auth), {"Bearer t"})

    def test_no_change_posts_nothing_but_writes_the_summary(self):
        fake = self.fake()

        self.assertEqual(self.run_main(fake), 0)
        self.assertEqual(fake.writes(), [])
        self.assertIn(fc.NO_CHANGE, self.summary.read_text(encoding="utf-8"))

    def test_the_input_base_is_the_base_of_the_comparison(self):
        self.change()
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "change")
        self.base = self.head()
        fake = self.fake()

        self.assertEqual(self.run_main(fake), 0)
        self.assertEqual(fake.writes(), [])

        self.assertEqual(self.run_main(fake, INPUT_BASE="HEAD^"), 0)
        self.assertIn("flowchart TD", fake.comments[0]["body"])

    def test_the_temporary_folder_is_under_the_runner_temp_folder(self):
        runner_temp = self.tmp / "runner"
        runner_temp.mkdir()

        self.run_main(self.fake(), RUNNER_TEMP=str(runner_temp))

        self.assertEqual(self.engine_folders[0].parents[1], runner_temp)

    def test_a_fork_pull_request_writes_only_the_summary_and_stays_green(self):
        self.change()
        fake = self.fake()

        code = self.run_main(fake, head_repo="other/repo")

        self.assertEqual(code, 0)
        self.assertEqual(fake.calls, [])
        self.assertIn("flowchart TD", self.summary.read_text(encoding="utf-8"))

    def test_a_refused_token_stays_green_with_the_summary(self):
        for status in (401, 403):
            with self.subTest(status=status):
                self.change()
                fake = self.fake()
                fake.fail("GRAPHQL", status)

                self.assertEqual(self.run_main(fake), 0)
                self.assertIn("flowchart TD", self.summary.read_text(encoding="utf-8"))

    def test_a_read_only_token_stays_green(self):
        self.change()
        fake = self.fake(read_only=True)

        self.assertEqual(self.run_main(fake), 0)

    def test_a_server_error_fails_the_run(self):
        self.change()
        fake = self.fake()
        fake.fail("POST", 500)

        code, log = self.quiet_main(fake)

        self.assertEqual(code, 1)
        self.assertTrue(any(line.startswith("::error::POST") for line in log))
        self.assertEqual(fake.count("POST"), 1)

    def test_a_rate_limited_answer_is_not_taken_for_a_refused_token(self):
        self.change()
        fake = self.fake()
        for _ in range(fc.ATTEMPTS):
            fake.fail("GRAPHQL", 403, {"Retry-After": "1"})

        code, log = self.quiet_main(fake)

        self.assertEqual(code, 1)
        self.assertTrue(any(line.startswith("::error::") for line in log))

    def test_a_token_that_graphql_cannot_name_fails_unless_it_is_the_workflows_own(self):
        self.change()
        fake = FakeGitHub([], login=None)
        self.addCleanup(fake.close)

        self.assertEqual(self.quiet_main(fake)[0], 1)
        self.assertEqual(self.quiet_main(fake, DEFAULT_TOKEN="t")[0], 0)
        self.assertEqual(fake.comments[0]["user"]["login"], fc.FALLBACK_LOGIN)

    def test_a_shallow_checkout_fails_with_the_instruction(self):
        shallow = self.tmp / "shallow"
        (self.repo / "x").write_text("x", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "second")
        subprocess.run(
            ["git", "clone", "-q", "--depth", "1", f"file://{self.repo}", str(shallow)], check=True
        )
        git(shallow, "update-ref", "-d", "refs/remotes/origin/main")
        fake = self.fake()
        self.repo = shallow

        code, log = self.quiet_main(fake)

        self.assertEqual(code, 1)
        self.assertIn("fetch-depth: 0", log[-1])

    def test_a_checkout_that_is_not_the_pull_request_fails_and_never_says_no_changes(self):
        self.event_head = "1" * 40
        fake = self.fake()

        code, log = self.quiet_main(fake)

        self.assertEqual(code, 1)
        self.assertIn("neither the pull request head", log[-1])
        self.assertEqual(fake.writes(), [])
        self.assertFalse(self.summary.exists())

    def test_a_rerun_after_the_merge_leaves_the_comment_and_ends_with_a_notice(self):
        git(self.repo, "checkout", "-q", "-b", "feature")
        self.change()
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "change")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        fake = self.fake([mine(5, body_of("drawing"))])

        code, log = self.quiet_main(fake)

        self.assertEqual(code, 0)
        self.assertTrue(log[-1].startswith("::notice::The base branch already holds"))
        self.assertEqual((fake.calls, self.engine_folders), ([], []))

    def test_pull_request_target_is_refused_before_anything_runs(self):
        fake = self.fake()

        code, log = self.quiet_main(fake, GITHUB_EVENT_NAME="pull_request_target")

        self.assertEqual(code, 1)
        self.assertIn("pull_request_target", log[-1])
        self.assertEqual((fake.calls, self.engine_folders), ([], []))

    def test_an_event_that_is_not_a_pull_request_fails(self):
        fake = self.fake()
        event = self.tmp / "event.json"
        event.write_text("{}", encoding="utf-8")

        with contextlib.redirect_stdout(io.StringIO()):
            code = fc.main({"GITHUB_EVENT_PATH": str(event), "GITHUB_WORKSPACE": str(self.repo)})

        self.assertEqual((code, fake.calls), (1, []))

    def crash(self, message: str) -> None:
        script = self.tmp / "py"
        script.write_text(f"#!/bin/sh\ncat >&2 <<'EOF'\n{message}\nEOF\nexit 3\n", encoding="utf-8")
        script.chmod(0o755)
        self.engine = script

    def test_an_engine_failure_is_logged_whole_but_annotated_by_its_last_line(self):
        self.change()
        self.crash("::set-output name=x::y\nTraceback\n\nPermissionError: the real reason\n")
        fake = self.fake()

        code, log = self.quiet_main(fake)

        self.assertEqual(code, 1)
        stop = next(i for i, line in enumerate(log) if line.startswith("::stop-commands::"))
        self.assertEqual(log[stop + 1], "::set-output name=x::y")
        self.assertEqual(
            log[-1], "::error::actions-atlas flow failed: PermissionError: the real reason"
        )

    def test_a_failed_run_marks_the_existing_comment_and_never_creates_one(self):
        self.change()
        self.crash("boom")
        fake = self.fake([mine(5, body_of("old drawing"))])

        self.assertEqual(self.quiet_main(fake)[0], 1)

        warned = fake.comments[0]["body"]
        self.assertTrue(warned.startswith(f"{fc.MARKER}\n**The last run failed for commit"))
        self.assertIn("old drawing", warned)
        empty = self.fake()
        self.assertEqual(self.quiet_main(empty)[0], 1)
        self.assertEqual(empty.writes(), [])

    def test_the_next_good_run_removes_the_failure_line(self):
        self.change()
        fake = self.fake([mine(5, body_of("old drawing"))])
        self.crash("boom")
        self.quiet_main(fake)
        self.engine = Path(sys.executable)

        self.assertEqual(self.quiet_main(fake)[0], 0)

        self.assertNotIn("last run failed", fake.comments[0]["body"])
        self.assertIn("flowchart TD", fake.comments[0]["body"])


class WorkflowAuditTests(unittest.TestCase):
    def test_the_published_action_is_audited_on_every_pull_request(self):
        workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "pr.yml").read_text("utf-8"))

        audited = [
            step["with"]["path"]
            for step in workflow["jobs"]["verify"]["steps"]
            if "/actions/zizmor@" in step.get("uses", "")
        ]

        self.assertIn(ACTION_DIR.relative_to(ROOT).as_posix(), audited)


class ActionFileTests(unittest.TestCase):
    def setUp(self):
        self.action = yaml.safe_load((ACTION_DIR / "action.yml").read_text("utf-8"))
        self.setup, self.script = self.action["runs"]["steps"]

    def test_the_action_file_has_every_input(self):
        self.assertEqual(set(self.action["inputs"]), {"base", "github-token", "python-version"})

    def test_the_token_input_reaches_the_script_and_the_default_token_is_told_apart(self):
        env = self.script["env"]

        self.assertEqual(env["GH_TOKEN"], "${{ inputs.github-token }}")
        self.assertEqual(env["DEFAULT_TOKEN"], "${{ github.token }}")
        self.assertEqual(env["INPUT_BASE"], "${{ inputs.base }}")

    def test_the_script_runs_isolated_from_a_path_that_exists(self):
        command = self.script["run"]

        self.assertIn('"$GITHUB_ACTION_PATH/flow_comment.py"', command)
        self.assertIn(" -I ", command)
        self.assertTrue((ACTION_DIR / "flow_comment.py").is_file())

    def test_python_is_the_one_setup_python_installed_without_changing_the_job(self):
        self.assertIs(self.setup["with"]["update-environment"], False)
        self.assertEqual(
            self.script["env"]["PYTHON_BIN"],
            f"${{{{ steps.{self.setup['id']}.outputs.python-path }}}}",
        )
        self.assertTrue(self.script["run"].startswith('"$PYTHON_BIN"'))

    def test_no_expression_reaches_a_run_step_directly(self):
        text = (ACTION_DIR / "action.yml").read_text(encoding="utf-8")
        runs = [line for line in text.splitlines() if line.strip().startswith("run:")]

        self.assertTrue(runs)
        self.assertTrue(all("${{" not in line for line in runs))


if __name__ == "__main__":
    unittest.main()
