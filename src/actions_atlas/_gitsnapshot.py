"""Reads the workflow files of a git ref as git objects, without running anything.

The repository and its ref come from a pull request. Nothing is checked out (so no filter, hook or
attribute runs) and nothing is written to disk: only the regular `.yml` and `.yaml` blobs directly
inside `.github/workflows` are read, through the hardened git call.
"""

from pathlib import Path

from . import _gitinfo
from ._flowfiles import WorkflowFile, clean_name, is_workflow_name, within_limits
from ._references import WORKFLOWS_DIR

_REGULAR_MODES = {"100644", "100755"}


class RefError(Exception):
    """The ref does not name a commit, or the repository cannot be read."""


def base_files(repo: Path, ref: str) -> list[WorkflowFile]:
    """Return the workflow files of `ref` in `repo`.

    Raises:
        RefError: `repo` is not the root of a git repository, `ref` is not a commit in it, or an
            object that the commit lists cannot be read (a partial clone without it, for example):
            a version that cannot be read completely is never compared as if it were empty.
    """
    if not _gitinfo.is_repository_root(repo):
        raise RefError(f"{repo} is not the root of a git repository")
    commit = _resolve(repo, ref)
    listing = _gitinfo.git_bytes(repo, "ls-tree", "-l", "-z", commit, "--", f"{WORKFLOWS_DIR}/")
    if listing is None:
        raise RefError(f"cannot read the files of {ref!r}")
    entries = list(_entries(listing))
    refused = within_limits([(name, size) for _, name, size in entries])
    wanted = [(oid, name) for oid, name, _ in entries if name not in refused]
    blobs = _read_blobs(repo, [oid for oid, _ in wanted])
    files = [WorkflowFile(name, content) for (_, name), content in zip(wanted, blobs, strict=True)]
    return files + [WorkflowFile(name, None, reason) for name, reason in sorted(refused.items())]


def _resolve(repo: Path, ref: str) -> str:
    if not ref or ref.startswith("-"):
        raise RefError(f"unknown git ref {ref!r}")
    found = _gitinfo.git_bytes(
        repo, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}"
    )
    if not found:
        raise RefError(f"unknown git ref {ref!r}")
    return found.decode().strip()


def _entries(listing: bytes):
    """Yield (blob id, name, size) of each regular workflow file in a `ls-tree -l -z` listing."""
    for entry in listing.split(b"\0"):
        head, _, raw_path = entry.partition(b"\t")
        fields = head.decode("ascii", errors="replace").split()
        if len(fields) != 4 or fields[0] not in _REGULAR_MODES or fields[1] != "blob":
            continue
        name = clean_name(raw_path.decode("utf-8", errors="replace").rsplit("/", 1)[-1])
        if not is_workflow_name(name):
            continue
        if not fields[3].isdigit():
            raise RefError(f"cannot read the workflow file {name}: the object is missing")
        yield fields[2], name, int(fields[3])


def _read_blobs(repo: Path, oids: list[str]) -> list[bytes]:
    """Return the content of each blob, in order; raise `RefError` when any cannot be read."""
    if not oids:
        return []
    stream = _gitinfo.git_bytes(
        repo, "cat-file", "--batch", stdin="".join(f"{oid}\n" for oid in oids).encode()
    )
    if stream is None:
        raise RefError("cannot read the workflow files: git cat-file failed")
    blobs, position = [], 0
    for oid in oids:
        end = stream.find(b"\n", position)
        header = stream[position:end].split() if end != -1 else []
        if len(header) != 3 or header[1] != b"blob":
            raise RefError(f"cannot read the workflow file {oid}: the object is missing")
        size = int(header[2])
        blobs.append(stream[end + 1 : end + 1 + size])
        position = end + 1 + size + 1
    return blobs
