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
_GIT_TIMEOUT_SECONDS = 30
# The folder may come from someone else, and its `.git/config` can name programs git would run
# (`core.fsmonitor`, hooks). Every call switches those off and takes no optional lock.
_SAFE_OPTIONS = (
    "--no-optional-locks",
    "-c",
    "core.fsmonitor=false",
    "-c",
    f"core.hooksPath={os.devnull}",
)


def parse_remote(url: str) -> str | None:
    """Return `owner/name` from an https, ssh or scp-style remote URL, or None if unrecognised."""
    found = _REMOTE.search(url.strip())
    return f"{found.group(1)}/{found.group(2)}" if found else None


def repository_name(repo: Path) -> str | None:
    """Return `owner/name` from the `origin` remote of `repo`, or None."""
    url = _git_at_root(repo, "remote", "get-url", "origin")
    return parse_remote(url) if url else None


def commit_sha(repo: Path) -> str | None:
    """Return the commit SHA of HEAD, or None when there is none."""
    return _git_at_root(repo, "rev-parse", "HEAD") or None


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
    try:
        done = subprocess.run(
            ["git", *_SAFE_OPTIONS, "-C", str(repo), *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=_GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None
