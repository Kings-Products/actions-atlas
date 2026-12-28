"""The output folder of a build: what may be written to it and what a rebuild may delete.

A site is rendered into a temporary folder first. Only then is the previous build removed, and
only the files that build listed in its manifest, so the files of anyone else in the folder, and
the repository's own files, are never at risk.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable, Iterable
from pathlib import Path, PurePosixPath, PureWindowsPath

from ._options import OptionsError

MANIFEST_NAME = ".actions-atlas.json"
_TOOL = "actions-atlas"
# Every file is written under this short name in its own folder and then renamed onto its target,
# so the name of a long page never overflows the limit of the file system.
TEMP_NAME = ".atlas-tmp"


def prepare_output(
    output: Path,
    source_root: Path | None,
    read_files: Iterable[Path],
    host_page: Path | None = None,
) -> tuple[str, ...]:
    """Check that `output` can receive a site and return the files its last build wrote.

    Args:
        output: The folder the site is written to.
        source_root: The repository folder that was read, when known.
        read_files: Files the build read, as paths relative to the working folder or absolute.
        host_page: The page of an existing site the build uses as template; a folder that holds
            nothing but this file and its Markdown copy may receive the site.

    Returns:
        The paths, relative to `output`, that the previous build listed in its manifest; empty
        for a missing or empty folder.

    Raises:
        OptionsError: The folder is the repository or one of its parents, contains a file the
            build read, or holds files that no earlier build wrote.
        OSError: The path exists and is not a folder.
    """
    folder = output.resolve()
    if source_root is not None and _contains(folder, source_root):
        raise OptionsError(
            f"refusing to write the site into {output}: it is the repository folder or one of "
            "its parents"
        )
    for path in read_files:
        if _contains(folder, path):
            raise OptionsError(
                f"refusing to write the site into {output}: it contains {path}, which this "
                "build reads"
            )
    if not folder.exists():
        return ()
    template = _template_files(host_page)
    if all(
        entry in template and entry.is_file() and not entry.is_symlink()
        for entry in folder.iterdir()
    ):
        return ()
    manifest = folder / MANIFEST_NAME
    if manifest.is_symlink():
        raise OptionsError(
            f"{manifest} is a symbolic link; remove it or pick another output folder"
        )
    if not manifest.is_file():
        raise OptionsError(
            f"{output} is not empty and was not made by actions-atlas; pick an empty folder"
        )
    return _read_manifest(folder, manifest)


def publish(
    output: Path, staged: Path, previous: tuple[str, ...], host_page: Path | None = None
) -> None:
    """Replace the previous build in `output` with the files rendered in `staged`.

    Args:
        output: The folder of the site, already checked by `prepare_output`.
        staged: Folder that holds the new site.
        previous: What `prepare_output` returned.
        host_page: The template page of an existing site. It and its Markdown copy may be
            replaced without being listed, and are never deleted.

    Raises:
        OptionsError: A path the new site needs is a symbolic link, has the wrong type, or is a
            file that no earlier build wrote.
    """
    folder = output.resolve()
    new_files = sorted(
        path.relative_to(staged).as_posix() for path in staged.rglob("*") if path.is_file()
    )
    template = {_relative_name(folder, path) for path in _template_files(host_page)}
    # A template file may have been written by the site's generator since the last build.
    stale = tuple(name for name in previous if name not in new_files and name not in template)
    spelled_differently = _same_file_names(folder, stale, new_files)
    for name in new_files:
        listed = name in previous or name in spelled_differently or name in template
        _check_destination(folder, name, listed)
    temporaries = _temporary_names(new_files)
    for name in temporaries:
        if name not in previous and os.path.lexists(_path(folder, name)):
            raise OptionsError(
                f"{_path(folder, name)} already exists and was not written by actions-atlas; "
                "move it away or pick another output folder"
            )
    folder.mkdir(parents=True, exist_ok=True)
    _write_manifest(folder, sorted({*previous, *new_files, *temporaries}))
    # On a disk that ignores case, the old spelling of a renamed page is the new page itself:
    # removing it first lets the new spelling be the one that is written.
    leftovers = tuple(name for name in previous if PurePosixPath(name).name == TEMP_NAME)
    _remove(folder, (*leftovers, *spelled_differently.values()))
    for name in new_files:
        target = folder.joinpath(*PurePosixPath(name).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        _replace_file(staged / name, target)
    written = {_identity(folder.joinpath(*PurePosixPath(name).parts)) for name in new_files}
    _remove(folder, tuple(name for name in stale if _identity(_path(folder, name)) not in written))
    _write_manifest(folder, new_files)


def _template_files(host_page: Path | None) -> tuple[Path, ...]:
    """The files of the host site that stand for the template: the page and its Markdown copy.

    Generators that publish their pages as text (`llmstxt` plugins) write the copy beside the page.
    """
    if host_page is None:
        return ()
    page = host_page.resolve()
    return (page, page.with_suffix(".md"))


def _relative_name(folder: Path, path: Path) -> str | None:
    """The manifest spelling of `path` inside `folder`, or None when it is elsewhere.

    A link is not followed: it is not the file of the template.
    """
    if not path.is_relative_to(folder):
        return None
    return path.relative_to(folder).as_posix()


def _temporary_names(new_files: list[str]) -> list[str]:
    """The temporary file of every folder the new site writes to, and of the output itself."""
    folders = {PurePosixPath(name).parent for name in new_files} | {PurePosixPath(".")}
    return sorted((folder / TEMP_NAME).as_posix() for folder in folders)


def _path(folder: Path, name: str) -> Path:
    return folder.joinpath(*PurePosixPath(name).parts)


def _identity(path: Path) -> tuple[int, int] | None:
    """Device and inode of a file (a link itself, not its target), or None when it is missing."""
    try:
        status = path.lstat()
    except OSError:
        return None
    return (status.st_dev, status.st_ino)


def _same_file_names(folder: Path, stale: tuple[str, ...], new_files: list[str]) -> dict[str, str]:
    """New paths that already exist as the same file as a stale listed one, by the stale name.

    This is what a rename that only changes letter case looks like on a disk that ignores case.
    """
    stale_by_file = {}
    for name in stale:
        identity = _identity(_path(folder, name))
        if identity is not None and not _path(folder, name).is_symlink():
            stale_by_file[identity] = name
    found = {}
    for name in new_files:
        target = _path(folder, name)
        identity = _identity(target)
        if identity in stale_by_file and not target.is_symlink():
            found[name] = stale_by_file[identity]
    return found


def _replace_file(source: Path, target: Path) -> None:
    """Write `source` to `target` through a new file, so a hard link to the old one is untouched."""
    _publish(target, lambda temporary: shutil.copyfile(source, temporary))


def _publish(target: Path, write: Callable[[Path], object]) -> None:
    """Fill a temporary file next to `target` and move it over; a failure leaves `target` as it was.

    The temporary name is listed in the manifest before the first write, so one left by a build
    that was killed is removed by the next build, and a file the user put there is never touched.
    """
    temporary = target.with_name(TEMP_NAME)
    try:
        write(temporary)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def _contains(folder: Path, path: Path) -> bool:
    """Whether `path` is `folder` or inside it, checked with and without following links."""
    return any(candidate.is_relative_to(folder) for candidate in (path.resolve(), path.absolute()))


def _read_manifest(folder: Path, manifest: Path) -> tuple[str, ...]:
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        names = data["files"]
        valid = data["tool"] == _TOOL and isinstance(names, list)
    except (OSError, ValueError, KeyError, TypeError):
        valid = False
    if not valid:
        raise OptionsError(
            f"{manifest} is not a manifest written by actions-atlas; pick an empty folder"
        )
    for name in names:
        if not _stays_inside(name):
            raise OptionsError(f"{manifest} lists {name!r}, which is outside {folder}")
    return tuple(names)


def _stays_inside(name: object) -> bool:
    """Whether a manifest entry is a plain relative path with no `.`, `..` or empty part."""
    if not isinstance(name, str) or not name:
        return False
    if PurePosixPath(name).is_absolute() or PureWindowsPath(name).anchor:
        return False
    return all(part not in ("", ".", "..") for part in name.split("/"))


def _write_manifest(folder: Path, names: list[str]) -> None:
    manifest = folder / MANIFEST_NAME
    if manifest.is_symlink():
        raise OptionsError(f"{manifest} is a symbolic link; remove it")
    text = json.dumps({"tool": _TOOL, "files": names}, indent=1) + "\n"
    _publish(manifest, lambda temporary: temporary.write_text(text, encoding="utf-8", newline="\n"))


def _check_destination(folder: Path, name: str, listed: bool) -> None:
    """Refuse a file whose path crosses a link, or that would replace a file nobody listed.

    Args:
        folder: The output folder.
        name: Path of the file to write, relative to `folder`.
        listed: Whether the previous build's manifest lists `name`.
    """
    parts = PurePosixPath(name).parts
    current = folder
    for index, part in enumerate(parts):
        current = current / part
        if current.is_symlink():
            raise OptionsError(
                f"{current} is a symbolic link; remove it or pick another output folder"
            )
        last = index == len(parts) - 1
        if current.exists() and current.is_dir() != (not last):
            kind = "a folder" if current.is_dir() else "a file"
            raise OptionsError(f"{current} is {kind}, which the site needs to be the other way")
        if last and current.exists() and not listed:
            raise OptionsError(
                f"{current} already exists and was not written by actions-atlas; move it away "
                "or pick another output folder"
            )


def _remove(folder: Path, names: tuple[str, ...]) -> None:
    """Delete the listed files, never through a symbolic link, then the folders left empty."""
    parents: set[Path] = set()
    for name in names:
        parts = PurePosixPath(name).parts
        if _crosses_symlink(folder, parts):
            continue
        target = folder.joinpath(*parts)
        if target.is_symlink() or target.is_file():
            target.unlink()
        parents.update(target.parents)
    for parent in sorted(parents, key=lambda path: len(path.parts), reverse=True):
        if parent != folder and parent.is_relative_to(folder) and _is_empty_folder(parent):
            parent.rmdir()


def _crosses_symlink(folder: Path, parts: tuple[str, ...]) -> bool:
    current = folder
    for part in parts[:-1]:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _is_empty_folder(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink() and not any(path.iterdir())
