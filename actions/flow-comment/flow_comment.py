"""Keeps the workflow flow of a pull request in one comment of that pull request.

Runs inside the `flow-comment` action with the standard library only. It installs Actions Atlas
from the action's own checkout, runs `actions-atlas flow` against the base of the pull request and
creates or updates a single comment, found by a hidden marker and by its author.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import venv
from collections.abc import Iterator, Mapping
from pathlib import Path

MARKER = "<!-- actions-atlas-flow -->"
NO_CHANGE = "No workflow changes."
FALLBACK_LOGIN = "github-actions[bot]"
"""Author of comments written with the workflow's own token, used when the API does not say."""
DEFAULT_API = "https://api.github.com"
DEFAULT_GRAPHQL = "https://api.github.com/graphql"
# The checkout belongs to the pull request: its git config must not start a program.
_GIT = [
    "git",
    "--no-optional-locks",
    "-c",
    "core.fsmonitor=false",
    "-c",
    f"core.hooksPath={os.devnull}",
    "-c",
    "protocol.allow=never",
]
_NEXT_LINK = re.compile(r'<([^>]+)>;\s*rel="next"')


class ApiError(Exception):
    """A request the GitHub API refused."""

    def __init__(self, status: int, message: str) -> None:
        """Keep the HTTP status next to the message."""
        super().__init__(message)
        self.status = status


class GitHubApi:
    """The few GitHub API calls the action needs."""

    def __init__(self, base_url: str, graphql_url: str, token: str) -> None:
        """Talk to the REST API at `base_url` and the GraphQL API at `graphql_url` with `token`."""
        self.base_url = base_url.rstrip("/")
        self.graphql_url = graphql_url
        self.token = token

    def _request(
        self, method: str, url: str, body: dict | None = None
    ) -> tuple[object, str | None]:
        """Send one request; return the JSON answer and the URL of the next page, if any."""
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "actions-atlas-flow-comment",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.loads(response.read() or b"null")
                found = _NEXT_LINK.search(response.headers.get("Link", ""))
        except urllib.error.HTTPError as error:
            raise ApiError(error.code, f"{method} {url}: HTTP {error.code}") from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise ApiError(0, f"{method} {url}: {error}") from error
        return payload, found.group(1) if found else None

    def pages(self, path: str) -> Iterator[dict]:
        """Yield every item of a paginated list, following `Link: rel="next"` on the same host."""
        url: str | None = self.base_url + path
        while url:
            if not url.startswith(self.base_url + "/"):
                raise ApiError(0, "pagination points outside the API host")
            payload, url = self._request("GET", url)
            yield from payload if isinstance(payload, list) else []

    def login(self) -> str:
        """Return the login comments of this token are written under.

        GraphQL's `viewer` answers for every kind of token; REST's `/user` refuses app tokens.
        """
        payload, _ = self._request("POST", self.graphql_url, {"query": "{viewer{login}}"})
        try:
            return str(payload["data"]["viewer"]["login"])
        except (KeyError, TypeError):
            return FALLBACK_LOGIN

    def create_comment(self, repo: str, number: int, body: str) -> None:
        """Add a comment to a pull request."""
        self._request(
            "POST", f"{self.base_url}/repos/{repo}/issues/{number}/comments", {"body": body}
        )

    def update_comment(self, repo: str, comment_id: int, body: str) -> None:
        """Replace the text of a comment."""
        self._request(
            "PATCH", f"{self.base_url}/repos/{repo}/issues/comments/{comment_id}", {"body": body}
        )


def sync_comment(api: GitHubApi, repo: str, number: int, markdown: str) -> str:
    """Create, update or leave the flow comment (returns what it did).

    The comment is ours when it starts with the marker and was written by the token's own login: a
    marker pasted by someone else is ignored. With no flow left it becomes a one-line note, and
    nothing is posted when there never was one.
    """
    me = api.login()
    existing = next(
        (
            comment
            for comment in api.pages(f"/repos/{repo}/issues/{number}/comments?per_page=100")
            if (comment.get("user") or {}).get("login") == me
            and str(comment.get("body") or "").startswith(MARKER)
        ),
        None,
    )
    if not markdown and existing is None:
        return "skipped"
    body = f"{MARKER}\n{markdown.strip() or NO_CHANGE}\n"
    if existing is None:
        api.create_comment(repo, number, body)
        return "created"
    if str(existing["body"]).replace("\r\n", "\n").strip() == body.strip():
        return "unchanged"
    api.update_comment(repo, existing["id"], body)
    return "updated"


def _git(repo: Path, *args: str) -> str | None:
    done = subprocess.run(
        [*_GIT, "-C", str(repo), *args], capture_output=True, text=True, check=False, timeout=60
    )
    return done.stdout.strip() if done.returncode == 0 else None


def resolve_base(repo: Path, requested: str, pr_base_sha: str) -> str:
    """Return the ref to compare against, or raise `ValueError` with what the user must change.

    The default is the merge base of HEAD with the tip of the pull request's base branch: right for
    a checkout of the merge commit (the tip itself) and for one of the head commit alike.
    """
    if _git(repo, "rev-parse", "--is-shallow-repository") == "true":
        raise ValueError(
            "the checkout is shallow, so the base commit is missing: "
            "set `fetch-depth: 0` on actions/checkout"
        )
    if requested:
        return requested
    found = _git(repo, "merge-base", "HEAD", pr_base_sha)
    if not found:
        raise ValueError(
            f"no merge base with {pr_base_sha}: set `fetch-depth: 0` on actions/checkout, "
            "or pass the `base` input"
        )
    return found


def install_engine(root: Path, folder: Path) -> Path:
    """Install Actions Atlas from `root` into a new virtual environment; return its Python.

    The action's checkout has no git history, which hatch-vcs needs to compute the version, so the
    version is given through the environment instead. Nothing is written to the caller's repository.
    """
    venv.create(folder, with_pip=True)
    python = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run(
        [str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", str(root)],
        check=True,
        env={**os.environ, "SETUPTOOLS_SCM_PRETEND_VERSION": "0.0.0+flowcomment"},
    )
    return python


def run_flow(python: Path, repo: Path, base: str, output: Path) -> None:
    """Write the flow Markdown of `repo` against `base` to `output`; raise on failure."""
    done = subprocess.run(
        [
            str(python),
            "-I",
            "-m",
            "actions_atlas",
            "flow",
            str(repo),
            "--base",
            base,
            "-o",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=output.parent,
    )
    if done.returncode:
        raise RuntimeError(done.stderr.strip() or f"actions-atlas flow exited {done.returncode}")


def _write_summary(env: Mapping[str, str], markdown: str) -> None:
    path = env.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as summary:  # noqa: PTH123
            summary.write((markdown.strip() or NO_CHANGE) + "\n")


def main(env: Mapping[str, str] | None = None) -> int:
    """Run the action; return the exit code."""
    env = os.environ if env is None else env
    try:
        event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        pull = event["pull_request"]
    except (KeyError, OSError, ValueError):
        print("::error::flow-comment runs on pull_request events only")
        return 1
    repo_dir = Path(env["GITHUB_WORKSPACE"])
    try:
        base = resolve_base(repo_dir, env.get("INPUT_BASE", ""), pull["base"]["sha"])
        with tempfile.TemporaryDirectory(prefix="atlas-flow-") as folder:
            python = install_engine(Path(env["ACTION_ROOT"]), Path(folder) / "venv")
            output = Path(folder) / "flow.md"
            run_flow(python, repo_dir, base, output)
            markdown = output.read_text(encoding="utf-8")
    except (ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"::error::{str(error).splitlines()[0] if str(error) else 'flow failed'}")
        return 1
    _write_summary(env, markdown)
    head_repo = (pull.get("head") or {}).get("repo") or {}
    if head_repo.get("full_name") != env["GITHUB_REPOSITORY"]:
        print(
            "::notice::Pull request from a fork: the token is read-only, "
            "the flow is in the job summary"
        )
        return 0
    api = GitHubApi(
        env.get("GITHUB_API_URL") or DEFAULT_API,
        env.get("GITHUB_GRAPHQL_URL") or DEFAULT_GRAPHQL,
        env["GH_TOKEN"],
    )
    try:
        sync_comment(api, env["GITHUB_REPOSITORY"], int(pull["number"]), markdown)
    except ApiError as error:
        if error.status in (401, 403):
            print("::notice::The token cannot write comments: the flow is in the job summary")
            return 0
        print(f"::error::{error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
