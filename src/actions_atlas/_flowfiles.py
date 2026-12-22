"""The workflow files of one side of a comparison, read the same way whatever the side is.

`flow` reads `.github/workflows` and nothing else. The head comes from the working tree and the base
from git objects (`_gitsnapshot`); both give the same kind of list, with the same rules: regular
files only (no symlink), a size cap per file and in total, parsed by workflow discovery alone.
"""

import os
import stat
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from ._discovery import WORKFLOW_SUFFIXES, parse_workflow
from ._references import WORKFLOWS_DIR
from ._yaml import ParseError
from .model import Workflow

MAX_FILE_BYTES = 1_048_576
MAX_TOTAL_BYTES = 8_388_608
MAX_FILES = 500


@dataclass(frozen=True, slots=True)
class WorkflowFile:
    """One file of `.github/workflows`, with its content unless it could not be taken."""

    name: str
    content: bytes | None
    reason: str = ""
    """Why `content` is missing."""


@dataclass(slots=True)
class Side:
    """The readable workflows of one version, by file name, and the others."""

    workflows: dict[str, Workflow] = field(default_factory=dict)
    unreadable: dict[str, str] = field(default_factory=dict)
    """File name to the reason it could not be read."""


def file_name(raw: bytes) -> str:
    r"""Decode the bytes of a file name, keeping names that differ in any byte apart.

    Git paths are UTF-8 by convention, on every system. A byte that is not is written `\xNN`, and
    a backslash of the name is doubled so that it cannot pass for one.
    """
    return raw.replace(b"\\", b"\\\\").decode("utf-8", errors="backslashreplace")


def clean_name(name: str) -> str:
    """Make any text printable: U+FFFD for each lone surrogate or undecodable byte."""
    try:
        raw = name.encode("utf-8", errors="surrogateescape")
    except UnicodeEncodeError:
        raw = name.encode("utf-8", errors="replace")
    return raw.decode("utf-8", errors="replace")


def is_workflow_name(name: str) -> bool:
    """Whether a file name in `.github/workflows` is a workflow file."""
    return PurePosixPath(name).suffix in WORKFLOW_SUFFIXES


def within_limits(sizes: list[tuple[str, int]]) -> dict[str, str]:
    """Return the reason each file beyond a cap is not taken; names in sorted order."""
    refused: dict[str, str] = {}
    total = 0
    for index, (name, size) in enumerate(sorted(sizes)):
        if index >= MAX_FILES:
            refused[name] = f"more than {MAX_FILES} workflow files"
        elif size > MAX_FILE_BYTES:
            refused[name] = f"larger than {MAX_FILE_BYTES} bytes"
        elif total + size > MAX_TOTAL_BYTES:
            refused[name] = f"the workflow files together exceed {MAX_TOTAL_BYTES} bytes"
        else:
            total += size
    return refused


def working_files(repo: Path) -> list[WorkflowFile]:
    """Return the workflow files of the working tree, leaving out symlinks and special files."""
    folder = repo / WORKFLOWS_DIR
    if (repo / ".github").is_symlink() or folder.is_symlink() or not folder.is_dir():
        return []
    sizes, paths = {}, {}
    for path in folder.iterdir():
        info = path.lstat()
        name = file_name(os.fsencode(path.name))
        if stat.S_ISREG(info.st_mode) and is_workflow_name(name):
            sizes[name], paths[name] = info.st_size, path
    refused = within_limits(list(sizes.items()))
    files = []
    for name in sorted(sizes):
        if name in refused:
            files.append(WorkflowFile(name, None, refused[name]))
            continue
        try:
            files.append(WorkflowFile(name, paths[name].read_bytes()))
        except OSError as error:
            files.append(WorkflowFile(name, None, f"unreadable: {error.strerror}"))
    return files


def drop_unchanged(
    base: list[WorkflowFile], head: list[WorkflowFile]
) -> tuple[list[WorkflowFile], list[WorkflowFile]]:
    """Leave out the files with the same name and content on both sides.

    They have nothing to compare, and one that never parsed must not be reported on every change.
    """
    same = {file for file in base if file.content is not None} & set(head)
    return [f for f in base if f not in same], [f for f in head if f not in same]


def read_side(files: list[WorkflowFile]) -> Side:
    """Parse the files with workflow discovery; a file that cannot be parsed goes to `unreadable`.

    `a.yml` and `a.yaml` are two workflows: each is keyed by its whole file name.
    """
    side = Side()
    for file in sorted(files, key=lambda f: f.name):
        try:
            if file.content is None:
                raise ParseError(file.reason)
            side.workflows[file.name] = parse_workflow(file.content, f"{WORKFLOWS_DIR}/{file.name}")
        except ParseError as error:
            side.unreadable[file.name] = str(error)
    return side
