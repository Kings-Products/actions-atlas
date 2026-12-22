"""Writes the workflow and action files of a git ref into a folder, without running anything.

The repository and its ref come from a pull request. Files are read as git objects (never checked
out, so no filter, hook or attribute runs), only regular `.yml` and `.yaml` blobs are written, and
a path that could leave the folder is skipped.
"""

from pathlib import Path, PurePosixPath

from . import _gitinfo

MAX_FILE_BYTES = 1_048_576
_REGULAR_MODES = {"100644", "100755"}
_YAML_SUFFIXES = {".yml", ".yaml"}


class RefError(Exception):
    """The ref does not name a commit, or the repository cannot be read."""


def snapshot(repo: Path, ref: str, destination: Path) -> None:
    """Write the YAML files of `ref` in `repo` below `destination`, which must be empty.

    Raises:
        RefError: `repo` is not the root of a git repository, or `ref` is not a commit in it.
    """
    if not _gitinfo.is_repository_root(repo):
        raise RefError(f"{repo} is not the root of a git repository")
    commit = _resolve(repo, ref)
    listing = _gitinfo.git_bytes(repo, "ls-tree", "-r", "-l", "-z", "--full-tree", commit)
    if listing is None:
        raise RefError(f"cannot read the files of {ref!r}")
    wanted = list(_wanted(listing))
    contents = _gitinfo.git_bytes(
        repo, "cat-file", "--batch", stdin="".join(f"{oid}\n" for oid, _ in wanted).encode()
    )
    for (_, path), data in zip(wanted, _blobs(contents or b"", len(wanted)), strict=False):
        if data is not None:
            _write(destination, path, data)


def _resolve(repo: Path, ref: str) -> str:
    if not ref or ref.startswith("-"):
        raise RefError(f"unknown git ref {ref!r}")
    out = _gitinfo.git_bytes(
        repo, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}"
    )
    if not out:
        raise RefError(f"unknown git ref {ref!r}")
    return out.decode().strip()


def _wanted(listing: bytes):
    """Yield (blob id, path) of every regular small YAML file of a `git ls-tree -l -z` listing."""
    for entry in listing.split(b"\0"):
        head, _, raw_path = entry.partition(b"\t")
        fields = head.decode("ascii", errors="replace").split()
        if len(fields) != 4 or fields[0] not in _REGULAR_MODES or fields[1] != "blob":
            continue
        try:
            path, size = raw_path.decode("utf-8"), int(fields[3])
        except ValueError:
            continue
        if size <= MAX_FILE_BYTES and _is_safe(path):
            yield fields[2], path


def _is_safe(path: str) -> bool:
    pure = PurePosixPath(path)
    parts = pure.parts
    return (
        pure.suffix.lower() in _YAML_SUFFIXES
        and not pure.is_absolute()
        and all(part not in ("", ".", "..") and part.lower() != ".git" for part in parts)
        and "\\" not in path
    )


def _blobs(stream: bytes, count: int):
    """Yield each requested blob of `git cat-file --batch` output, None when it is missing."""
    position = 0
    for _ in range(count):
        end = stream.find(b"\n", position)
        if end == -1:
            return
        header = stream[position:end].split()
        position = end + 1
        if len(header) != 3 or header[1] != b"blob":
            yield None
            continue
        size = int(header[2])
        yield stream[position : position + size]
        position += size + 1


def _write(destination: Path, relative: str, data: bytes) -> None:
    target = destination / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
