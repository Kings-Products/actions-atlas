"""Facts read from the git repository a folder is the root of.

Every function tolerates a plain folder. A folder inside a repository, but not its root, has no
facts: they would describe the enclosing repository, not the folder.
"""

import os
import re
import subprocess
from pathlib import Path

_VERSION_TAG = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_REMOTE = re.compile(r"[:/]([^/:]+)/([^/:]+?)(?:\.git)?/?$")
_REMOTE_HOST = re.compile(r"^(?:[\w+.-]+://)?(?:[^@/]+@)?(\[[^\]]+\]|[^/:@]+)")
_GIT_TIMEOUT_SECONDS = 30
# The folder may come from someone else, and its `.git/config` can name programs git would run:
# a file system monitor, hooks, or the ssh command of a remote that a partial clone fetches missing
# objects from. Every call switches those off, never fetches and takes no optional lock.
_SAFE_OPTIONS = (
    "--no-optional-locks",
    "-c",
    "core.fsmonitor=false",
    "-c",
    f"core.hooksPath={os.devnull}",
    "-c",
    "protocol.allow=never",
)
_SAFE_ENVIRONMENT = {
    "GIT_NO_LAZY_FETCH": "1",
    "GIT_ALLOW_PROTOCOL": "none",
    "GIT_TERMINAL_PROMPT": "0",
}


def parse_remote(url: str) -> str | None:
    """Return `owner/name` from an https, ssh or scp-style remote URL, or None if unrecognised."""
    found = _REMOTE.search(url.strip())
    return f"{found.group(1)}/{found.group(2)}" if found else None


def parse_remote_host(url: str) -> str | None:
    """Return the lower-case host of an https, ssh or scp-style remote URL, or None."""
    found = _REMOTE_HOST.search(url.strip())
    return found.group(1).lower() if found else None


def remote_host(repo: Path) -> str | None:
    """Return the host of the `origin` remote of `repo`, or None."""
    url = _git_at_root(repo, "remote", "get-url", "origin")
    return parse_remote_host(url) if url else None


def repository_name(repo: Path) -> str | None:
    """Return `owner/name` from the `origin` remote of `repo`, or None."""
    url = _git_at_root(repo, "remote", "get-url", "origin")
    return parse_remote(url) if url else None


def commit_sha(repo: Path) -> str | None:
    """Return the commit SHA of HEAD, or None when there is none."""
    return _git_at_root(repo, "rev-parse", "HEAD") or None


def default_branch(repo: Path) -> str | None:
    """Return the default branch name from the `origin` remote, or None when it is not recorded."""
    head = _git_at_root(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    return head.removeprefix("origin/") if head else None


def tag_names(repo: Path) -> frozenset[str]:
    """Return every tag of the repository `repo` is the root of; empty without git or tags."""
    return frozenset((_git_at_root(repo, "tag", "--list") or "").splitlines())


def latest_version(repo: Path) -> str | None:
    """Return the highest `X.Y.Z` or `vX.Y.Z` tag reachable from HEAD, as written in the tag."""
    tags = _git_at_root(repo, "tag", "--merged", "HEAD")
    if not tags:
        return None
    versions = [
        (tuple(int(number) for number in found.groups()), tag)
        for tag in tags.splitlines()
        if (found := _VERSION_TAG.match(tag))
    ]
    return max(versions)[1] if versions else None


def _git_at_root(repo: Path, *args: str) -> str | None:
    """Run git in `repo` only when `repo` is the top folder of its working tree.

    Git looks for a repository in the parents of a folder; this does not, so a folder inside a
    repository does not report that repository's facts. The top folder holds `.git` (a folder, or
    a file for a worktree or a submodule).
    """
    if not (repo / ".git").exists():
        return None
    return _git(repo, *args)


def _git(repo: Path, *args: str) -> str | None:
    """Run git in `repo` and return its trimmed output, or None when it fails or is missing."""
    out = git_bytes(repo, *args)
    return out.decode("utf-8", errors="replace").strip() if out is not None else None


def is_repository_root(repo: Path) -> bool:
    """Whether `repo` is the top folder of a git working tree."""
    return (repo / ".git").exists()


def git_bytes(repo: Path, *args: str, stdin: bytes | None = None) -> bytes | None:
    """Run git in `repo` with the safe options and return its raw output, or None on failure."""
    try:
        done = subprocess.run(
            ["git", *_SAFE_OPTIONS, "-C", str(repo), *args],
            capture_output=True,
            check=False,
            input=stdin,
            env={**os.environ, **_SAFE_ENVIRONMENT},
            timeout=_GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None
