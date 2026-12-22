"""Keeps the workflow flow of a pull request in one comment of that pull request.

Runs inside the `flow-comment` action with the standard library only. It installs Actions Atlas
from the action's own checkout, runs `actions-atlas flow` against the base of the pull request and
creates or updates a single comment, found by a hidden marker and by its author.

The workspace belongs to the pull request, so no child process runs with it as its working folder or
with the token in its environment, and git is told not to start programs from its configuration.
"""

import http.client
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC
from email.utils import parsedate_to_datetime
from pathlib import Path

MARKER = "<!-- actions-atlas-flow -->"
NO_CHANGE = "No workflow changes."
TOO_LARGE = (
    "The changed workflows are too large for a comment: the drawing is in the job summary "
    "of the run."
)
FALLBACK_LOGIN = "github-actions[bot]"
"""Author of comments written with the workflow's own token, for when GraphQL does not say."""
DEFAULT_API = "https://api.github.com"
DEFAULT_GRAPHQL = "https://api.github.com/graphql"
MAX_BODY = 65_536
"""GitHub's limit for the body of a comment, in characters."""
BODY_BUDGET = MAX_BODY - 400
"""What marker, text and footer may take: the rest is room for the one-line failure warning."""
ATTEMPTS = 3
MAX_RETRY_WAIT = 60.0
"""Longest pause before a retry, in seconds, whatever the server asks for."""
# What git, venv and pip need from the runner. Everything else stays out, so a secret does not have
# to be recognised by its name. PIP_* passes whole: the caller's index, proxy and certificates.
_CHILD_VARIABLES = frozenset(
    """
    PATH PATHEXT HOME USER LOGNAME USERNAME USERPROFILE HOMEDRIVE HOMEPATH APPDATA LOCALAPPDATA
    PROGRAMDATA ALLUSERSPROFILE PROGRAMFILES PROGRAMFILES(X86) PROGRAMW6432 SYSTEMROOT SYSTEMDRIVE
    WINDIR COMSPEC OS NUMBER_OF_PROCESSORS PROCESSOR_ARCHITECTURE TEMP TMP TMPDIR LANG LANGUAGE TZ
    XDG_CONFIG_HOME XDG_CONFIG_DIRS XDG_CACHE_HOME
    HTTP_PROXY HTTPS_PROXY NO_PROXY ALL_PROXY
    SSL_CERT_FILE SSL_CERT_DIR REQUESTS_CA_BUNDLE CURL_CA_BUNDLE GIT_SSL_CAINFO GIT_SSL_CAPATH
    GIT_CONFIG_GLOBAL GIT_CONFIG_SYSTEM GIT_CONFIG_NOSYSTEM
    """.split()  # noqa: SIM905
)
_CHILD_PREFIXES = ("LC_", "PIP_")
_GIT_OPTIONS = [
    "--no-optional-locks",
    "-c",
    "core.fsmonitor=false",
    "-c",
    f"core.hooksPath={os.devnull}",
    "-c",
    "protocol.allow=never",
]
_NEXT_LINK = re.compile(r'<([^>]+)>;\s*rel="next"')
_FOOTER = re.compile(r"^<sub>Drawn for commit `[0-9a-f]+`</sub>\n?", re.MULTILINE)
_WARNING = re.compile(r"^\*\*The last run failed for commit .*\*\*\n\n?", re.MULTILINE)


class ApiError(Exception):
    """A request the GitHub API refused or could not complete."""

    def __init__(
        self,
        status: int,
        message: str,
        *,
        rate_limited: bool = False,
        retryable: bool = False,
        retry_after: float = 0.0,
    ) -> None:
        """Keep the HTTP status (0 when there was none) and how to treat the failure."""
        super().__init__(message)
        self.status = status
        self.rate_limited = rate_limited
        self.retry_after = retry_after
        """Seconds the server asked to wait before trying again, or 0."""
        self.retryable = retryable or rate_limited or status >= 500

    @property
    def refused(self) -> bool:
        """Whether the token itself was refused: 401, or 403 that is not a rate limit."""
        return self.status == 401 or (self.status == 403 and not self.rate_limited)


def _is_rate_limited(headers: Mapping[str, str], body: str) -> bool:
    return (
        "Retry-After" in headers
        or headers.get("x-ratelimit-remaining") == "0"
        or "rate limit" in body.lower()
    )


def _retry_after(value: str | None) -> float:
    """Read a `Retry-After` header, in seconds or as an HTTP date; 0 when there is none to use."""
    text = (value or "").strip()
    if text.isascii() and text.isdigit():
        return float(text)
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(when.timestamp() - time.time(), 0.0)


class AlreadyMergedError(Exception):
    """The base branch holds the pull request head, so a comparison would show nothing."""


class GitHubApi:
    """The few GitHub API calls the action needs."""

    def __init__(
        self,
        base_url: str,
        graphql_url: str,
        token: str,
        fallback_login: str | None = None,
    ) -> None:
        """Talk to the REST API at `base_url` and GraphQL at `graphql_url` with `token`.

        `fallback_login` is the author to assume when GraphQL cannot say who the token is; leave it
        unset for a token that is not the workflow's own.
        """
        self.base_url = base_url.rstrip("/")
        self.graphql_url = graphql_url
        self.token = token
        self.fallback_login = fallback_login
        self.wait = 2.0
        """Seconds to wait before the first retry; each further one waits longer."""

    def _send(self, method: str, url: str, body: dict | None) -> tuple[object, str | None]:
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
            text = _read_quietly(error)
            limited = _is_rate_limited(error.headers, text)
            raise ApiError(
                error.code,
                f"{method} {url}: HTTP {error.code}",
                rate_limited=limited or error.code == 429,
                retry_after=_retry_after(error.headers.get("Retry-After")),
            ) from error
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise ApiError(0, f"{method} {url}: {error}", retryable=True) from error
        return payload, found.group(1) if found else None

    def _request(
        self, method: str, url: str, body: dict | None = None, *, retry: bool = True
    ) -> tuple[object, str | None]:
        """Send a request, repeating it on a server, rate limit or network failure when `retry`.

        A request that creates something must pass `retry=False`: the first attempt may have
        reached the server even when its answer never arrived.
        """
        for attempt in range(1, ATTEMPTS + 1):
            try:
                return self._send(method, url, body)
            except ApiError as error:
                if not (retry and error.retryable) or attempt == ATTEMPTS:
                    raise
                time.sleep(min(max(self.wait * attempt, error.retry_after), MAX_RETRY_WAIT))
        raise AssertionError("unreachable")  # pragma: no cover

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

        GraphQL's `viewer` answers for every kind of token that has a user or an app; REST's `/user`
        refuses app tokens. Only the workflow's own token has a fallback, as its author is known:
        for any other token a missing answer would hide whose comments to edit.
        """
        payload, _ = self._request("POST", self.graphql_url, {"query": "{viewer{login}}"})
        try:
            return str(payload["data"]["viewer"]["login"])
        except (KeyError, TypeError):
            if self.fallback_login:
                return self.fallback_login
            raise ApiError(0, "GraphQL could not tell which user the token belongs to") from None

    def create_comment(self, repo: str, number: int, body: str) -> None:
        """Add a comment to a pull request (never repeated: it could be created twice)."""
        self._request(
            "POST",
            f"{self.base_url}/repos/{repo}/issues/{number}/comments",
            {"body": body},
            retry=False,
        )

    def update_comment(self, repo: str, comment_id: int, body: str) -> None:
        """Replace the text of a comment."""
        self._request(
            "PATCH", f"{self.base_url}/repos/{repo}/issues/comments/{comment_id}", {"body": body}
        )

    def delete_comment(self, repo: str, comment_id: int) -> None:
        """Delete a comment; one that is already gone is fine."""
        try:
            self._request("DELETE", f"{self.base_url}/repos/{repo}/issues/comments/{comment_id}")
        except ApiError as error:
            if error.status != 404:
                raise


def _read_quietly(error: urllib.error.HTTPError) -> str:
    try:
        return error.read().decode("utf-8", "replace")
    except (OSError, http.client.HTTPException):
        return ""


def _footer(sha: str) -> str:
    return f"<sub>Drawn for commit `{sha[:7]}`</sub>"


def compose_body(markdown: str, sha: str) -> str:
    """Return the comment text: marker, the flow, and the commit it was drawn for.

    A flow that does not fit in a comment is replaced by a note that points to the job summary.
    """
    for text in (markdown.strip() or NO_CHANGE, TOO_LARGE):
        body = f"{MARKER}\n{text}\n\n{_footer(sha)}\n"
        if len(body) <= BODY_BUDGET:
            return body
    raise AssertionError("unreachable")  # pragma: no cover


def add_warning(body: str, sha: str) -> str:
    """Return `body` with the line that says the last run failed, replacing an earlier one."""
    body = _WARNING.sub("", body.replace("\r\n", "\n"))
    warning = (
        f"**The last run failed for commit `{sha[:7]}`; the drawing below may be out of date.**"
    )
    return body.replace(f"{MARKER}\n", f"{MARKER}\n{warning}\n\n", 1)


def _comparable(body: str) -> str:
    """The text of a comment without its line endings and without the commit footer."""
    return _FOOTER.sub("", body.replace("\r\n", "\n")).strip()


def _own_comments(api: GitHubApi, repo: str, number: int) -> list[dict]:
    """The flow comments written by the token's own login, oldest first.

    A marker pasted by someone else, or quoted inside other text, is not ours.
    """
    me = api.login()
    return [
        comment
        for comment in api.pages(f"/repos/{repo}/issues/{number}/comments?per_page=100")
        if (comment.get("user") or {}).get("login") == me
        and str(comment.get("body") or "").startswith(MARKER)
    ]


def sync_comment(api: GitHubApi, repo: str, number: int, markdown: str, sha: str) -> str:
    """Create, update or leave the flow comment (returns what it did).

    With no flow left it becomes a one-line note, and nothing is posted when there never was one.
    Of several comments of ours (two runs that raced) the oldest is kept and the others deleted.
    """
    own = _own_comments(api, repo, number)
    if not markdown and not own:
        return "skipped"
    body = compose_body(markdown, sha)
    if not own:
        api.create_comment(repo, number, body)
        return "created"
    first, *duplicates = own
    done = "unchanged"
    if _comparable(str(first["body"])) != _comparable(body):
        api.update_comment(repo, first["id"], body)
        done = "updated"
    for duplicate in duplicates:
        api.delete_comment(repo, duplicate["id"])
    return done


def mark_failed(api: GitHubApi, repo: str, number: int, sha: str) -> None:
    """Tell, on the existing flow comment, that the last run failed; never create one."""
    own = _own_comments(api, repo, number)
    if not own:
        return
    current = str(own[0]["body"]).replace("\r\n", "\n")
    warned = add_warning(current, sha)
    if warned != current:
        api.update_comment(repo, own[0]["id"], warned)


def _child_env(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment of a child process: the allowed part of ours, plus `extra`."""
    env = {
        name: value
        for name, value in os.environ.items()
        if name.upper() in _CHILD_VARIABLES or name.upper().startswith(_CHILD_PREFIXES)
    }
    # setup-python sets no LD_LIBRARY_PATH here (update-environment: false), but in a container job
    # an earlier step's may be what finds this interpreter's own library: keep that entry only.
    library = os.path.normpath(Path(sys.base_prefix) / "lib")
    entries = os.environ.get("LD_LIBRARY_PATH", "").split(os.pathsep)
    if library in map(os.path.normpath, filter(None, entries)):
        env["LD_LIBRARY_PATH"] = library
    return {**env, **(extra or {})}


def _run(
    command: list[str],
    cwd: Path,
    *,
    timeout: int,
    extra_env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a child process with captured output, a time limit and a reduced environment."""
    name = Path(command[0]).name
    try:
        return subprocess.run(
            command,
            cwd=cwd,
            env=_child_env(extra_env),
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{name} did not finish in {timeout} seconds") from None
    except OSError as error:
        raise RuntimeError(f"cannot run {name}: {error}") from error


def _non_empty_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _log_untrusted(text: str) -> None:
    """Print text a child wrote so that no line of it can be read as a workflow command.

    The pull request controls some of it (file names, YAML), and `::set-output::`-style lines in a
    log are executed by the runner unless commands are stopped with a token nobody can guess.
    """
    if not text.strip():
        return
    token = secrets.token_hex(16)
    print(f"::stop-commands::{token}")
    print(text.rstrip())
    print(f"::{token}::")


def _failure(
    what: str, done: subprocess.CompletedProcess[str], *, first_line: bool = False
) -> RuntimeError:
    """Log the child's whole stderr and return the error that names one line of it.

    That is the last line (where a traceback ends), or the first for git, whose own message
    comes first and is followed by hints.
    """
    _log_untrusted(done.stderr)
    lines = _non_empty_lines(done.stderr)
    reason = (lines[0] if first_line else lines[-1]) if lines else f"exit code {done.returncode}"
    return RuntimeError(f"{what} failed: {reason}")


def _annotate(level: str, message: str) -> None:
    """Print a workflow annotation on one line, escaped as the runner expects."""
    text = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::{level}::{text}")


def _git(repo: Path, *args: str) -> str | None:
    """Run git in `repo` and return its output; None when it fails without a word.

    A failure that prints something (an unsafe directory, a damaged repository) is an error with
    git's own message: it is not the quiet "no such commit" the callers expect.
    """
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("git is not installed")
    done = _run(
        [git, *_GIT_OPTIONS, "-C", str(repo), *args], Path(tempfile.gettempdir()), timeout=60
    )
    if done.returncode == 0:
        return done.stdout.strip()
    if done.stderr.strip():
        raise _failure("git", done, first_line=True)
    return None


def _is_commit(repo: Path, ref: str) -> bool:
    return _git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}") is not None


def _is_shallow(repo: Path) -> bool:
    return _git(repo, "rev-parse", "--is-shallow-repository") == "true"


def _merge_base(repo: Path, ref: str) -> str | None:
    """The merge base of HEAD and `ref`, or None when `ref` is not in the checkout."""
    return _git(repo, "merge-base", "HEAD", ref) if _is_commit(repo, ref) else None


def _unusable(repo: Path, problem: str) -> ValueError:
    """The error for a checkout that cannot give the base, with what the user can change."""
    shallow = " (the checkout is shallow)" if _is_shallow(repo) else ""
    return ValueError(
        f"{problem}{shallow}: set `fetch-depth: 0` on actions/checkout, or fix the `base` input"
    )


def _merged_base(repo: Path, head: str, pull_head_sha: str) -> str | None:
    """The first parent of HEAD when it merges the pull request head as its second parent."""
    parents = (_git(repo, "rev-list", "--parents", "-n", "1", head) or "").split()[1:]
    if len(parents) == 2 and parents[1] == pull_head_sha:
        return parents[0]
    return None


def resolve_base(repo: Path, requested: str, pull: Mapping) -> str:
    """Return the ref to compare against, or raise `ValueError` with what the user must change.

    An explicit `requested` ref is used when it resolves. Otherwise HEAD must be the pull request
    head or a merge commit of it (what `pull_request` checks out): the base is the merge's first
    parent, which is the base branch as it was when the merge was made, or the merge base with the
    base branch for the plain head, falling back to the base commit GitHub reported.

    Raises:
        AlreadyMergedError: The plain head is checked out and the base branch already holds it.
        ValueError: The checkout cannot give the base.
    """
    if requested:
        if not _is_commit(repo, requested):
            raise _unusable(repo, f"the base `{requested}` is not a commit of the checkout")
        return requested
    head_sha = pull["head"]["sha"]
    head = _git(repo, "rev-parse", "HEAD")
    if head == head_sha:
        base = _merge_base(repo, f"origin/{pull['base']['ref']}")
        base = base or _merge_base(repo, pull["base"]["sha"])
        if base == head_sha:
            raise AlreadyMergedError(
                "The base branch already holds the pull request head (it was merged): nothing is "
                "compared and the comment stays as it is. Pass the `base` input to compare anyway"
            )
    else:
        base = _merged_base(repo, "HEAD", head_sha)
        if base is None and not _is_shallow(repo):
            raise ValueError(
                f"the checkout is at {str(head)[:7]}, which is neither the pull request head "
                f"{head_sha[:7]} nor a merge of it: check out the pull request "
                "(`pull_request` does), or pass the `base` input"
            )
    if not base or not _is_commit(repo, base):
        raise _unusable(repo, "the base commit of the pull request is not in the checkout")
    return base


def install_engine(root: Path, folder: Path) -> Path:
    """Install Actions Atlas from `root` into a new virtual environment; return its Python.

    The action's checkout has no git history, which hatch-vcs needs to compute the version, so the
    version is given through the environment instead. Nothing is written to the caller's
    repository, and pip runs isolated and away from the workspace: a `pip.py` there would
    otherwise be imported with the token at hand.
    """
    cwd = folder.parent
    created = _run([sys.executable, "-I", "-m", "venv", str(folder)], cwd, timeout=300)
    if created.returncode:
        raise _failure("creating the virtual environment", created)
    python = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    installed = _run(
        [
            str(python),
            "-I",
            "-m",
            "pip",
            "install",
            "--quiet",
            "--disable-pip-version-check",
            str(root),
        ],
        cwd,
        timeout=900,
        extra_env={"SETUPTOOLS_SCM_PRETEND_VERSION": "0.0.0+flowcomment"},
    )
    if installed.returncode:
        raise _failure("installing Actions Atlas", installed)
    return python


def run_flow(python: Path, repo: Path, base: str, output: Path) -> None:
    """Write the flow Markdown of `repo` against `base` to `output`; raise on failure."""
    done = _run(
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
        output.parent,
        timeout=600,
    )
    if done.returncode:
        raise _failure("actions-atlas flow", done)


def _write_summary(env: Mapping[str, str], markdown: str) -> None:
    path = env.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as summary:  # noqa: PTH123
            summary.write((markdown.strip() or NO_CHANGE) + "\n")


def _draw(env: Mapping[str, str], pull: Mapping) -> str:
    """Return the flow Markdown of the pull request; raise `ValueError` or `RuntimeError`."""
    base = resolve_base(Path(env["GITHUB_WORKSPACE"]), env.get("INPUT_BASE", ""), pull)
    root = Path(env["GITHUB_ACTION_PATH"]).parents[1]
    with tempfile.TemporaryDirectory(prefix="atlas-flow-", dir=env.get("RUNNER_TEMP")) as folder:
        python = install_engine(root, Path(folder) / "venv")
        output = Path(folder) / "flow.md"
        run_flow(python, Path(env["GITHUB_WORKSPACE"]), base, output)
        return output.read_text(encoding="utf-8")


def _api(env: Mapping[str, str]) -> GitHubApi:
    token = env["GH_TOKEN"]
    own_token = token == env.get("DEFAULT_TOKEN")
    return GitHubApi(
        env.get("GITHUB_API_URL") or DEFAULT_API,
        env.get("GITHUB_GRAPHQL_URL") or DEFAULT_GRAPHQL,
        token,
        FALLBACK_LOGIN if own_token else None,
    )


def _from_fork(env: Mapping[str, str], pull: Mapping) -> bool:
    head_repo = (pull.get("head") or {}).get("repo") or {}
    return head_repo.get("full_name") != env["GITHUB_REPOSITORY"]


def _write_comment(env: Mapping[str, str], action: Callable[[GitHubApi], object]) -> int:
    """Run `action` against the API; a token that is refused is a notice, any other error fails."""
    try:
        action(_api(env))
    except ApiError as error:
        if error.refused:
            _annotate("notice", "The token cannot write comments: the flow is in the job summary")
            return 0
        _annotate("error", str(error))
        return 1
    return 0


def _report_failure(env: Mapping[str, str], pull: Mapping) -> None:
    """Warn on the existing comment that this run failed (the run fails either way)."""
    if _from_fork(env, pull):
        return
    number, sha = int(pull["number"]), pull["head"]["sha"]
    repo = env["GITHUB_REPOSITORY"]
    _write_comment(env, lambda api: mark_failed(api, repo, number, sha))


def main(env: Mapping[str, str] | None = None) -> int:
    """Run the action; return the exit code."""
    env = os.environ if env is None else env
    if env.get("GITHUB_EVENT_NAME") == "pull_request_target":
        _annotate(
            "error",
            "flow-comment does not run on pull_request_target: that event checks out the base "
            "branch, not the pull request. Use the pull_request event",
        )
        return 1
    try:
        event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        pull = event["pull_request"]
    except (KeyError, OSError, ValueError):
        _annotate("error", "flow-comment runs on pull_request events only")
        return 1
    try:
        markdown = _draw(env, pull)
    except AlreadyMergedError as error:
        _annotate("notice", str(error))
        return 0
    except (ValueError, RuntimeError) as error:
        _annotate("error", str(error) or "flow failed")
        _report_failure(env, pull)
        return 1
    _write_summary(env, markdown)
    if _from_fork(env, pull):
        _annotate(
            "notice",
            "Pull request from a fork: the token is read-only, the flow is in the job summary",
        )
        return 0
    repo, number, sha = env["GITHUB_REPOSITORY"], int(pull["number"]), pull["head"]["sha"]
    return _write_comment(env, lambda api: sync_comment(api, repo, number, markdown, sha))


if __name__ == "__main__":
    sys.exit(main())
