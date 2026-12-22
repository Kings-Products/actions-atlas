"""Command line entry point of Actions Atlas."""

import argparse
import contextlib
import json
import os
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from ._rules import ConfigError
from .reader import read_repository

NOT_IMPLEMENTED_EXIT_CODE = 2
USAGE_EXIT_CODE = 2
WRITE_ERROR_EXIT_CODE = 1

# An owner starts with a letter or digit (underscores appear in managed-user accounts); a repository
# may use dots but is never `.` or `..`.
_REPOSITORY_NAME = re.compile(r"[A-Za-z0-9][\w-]*/(?!\.{1,2}$)[\w.-]+", re.ASCII)


def repository_name(text: str) -> str:
    """Check the `owner/name` form of the `--repository` option and return it unchanged."""
    if not _REPOSITORY_NAME.fullmatch(text):
        raise argparse.ArgumentTypeError(f"{text!r} is not in the form owner/name")
    return text


def build_parser() -> argparse.ArgumentParser:
    """Build the parser with its `build` and `inspect` subcommands."""
    parser = argparse.ArgumentParser(
        prog="actions-atlas",
        description="Generate a static reference site from a GitHub Actions repository.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subcommands = parser.add_subparsers(dest="command", required=True)

    build = subcommands.add_parser("build", help="build the reference site of a repository")
    build.add_argument("repo", type=Path, help="path of the GitHub Actions repository to read")
    build.add_argument("-o", "--output", type=Path, required=True, help="folder of the site")

    inspect = subcommands.add_parser("inspect", help="print the model of a repository as JSON")
    inspect.add_argument("repo", type=Path, help="path of the GitHub Actions repository to read")
    inspect.add_argument("-o", "--output", type=Path, help="write the JSON here instead of stdout")
    inspect.add_argument(
        "--repository",
        metavar="OWNER/NAME",
        type=repository_name,
        help="own repository, to recognise its references (default: origin remote)",
    )
    inspect.add_argument(
        "--config",
        type=Path,
        help="config file with handoff rules and exclude (default: actions-atlas.yml in the repo)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line.

    Args:
        argv: The arguments after the program name; defaults to `sys.argv`.

    Returns:
        The exit code: 0 on success, 2 for a usage error or the unimplemented `build`, 1 when the
        output cannot be written.
    """
    args = build_parser().parse_args(argv)
    if args.command == "inspect":
        return _inspect(args.repo, args.output, args.repository, args.config)
    print("actions-atlas: 'build' is not implemented yet", file=sys.stderr)
    return NOT_IMPLEMENTED_EXIT_CODE


def _inspect(repo: Path, output: Path | None, repository: str | None, config: Path | None) -> int:
    """Print or save the JSON model of `repo`."""
    if not repo.is_dir():
        print(f"actions-atlas: {repo} is not a folder", file=sys.stderr)
        return USAGE_EXIT_CODE
    try:
        model = read_repository(repo, repository, config)
    except ConfigError as error:
        print(f"actions-atlas: {error}", file=sys.stderr)
        return USAGE_EXIT_CODE
    text = json.dumps(model.to_dict(), indent=1, ensure_ascii=False, allow_nan=False) + "\n"
    try:
        if output:
            output.write_text(text, encoding="utf-8")
        else:
            _write_stdout(text)
    except BrokenPipeError:
        _discard_stdout()
        return WRITE_ERROR_EXIT_CODE
    except OSError as error:
        print(f"actions-atlas: cannot write {output or 'stdout'}: {error}", file=sys.stderr)
        return WRITE_ERROR_EXIT_CODE
    return 0


def _write_stdout(text: str) -> None:
    """Write UTF-8 bytes when the stream allows it, whatever the terminal encoding is."""
    stream = getattr(sys.stdout, "buffer", None)
    if stream is not None:
        stream.write(text.encode("utf-8"))
        stream.flush()
    else:
        sys.stdout.write(text)
        sys.stdout.flush()


def _discard_stdout() -> None:
    """Point stdout at the null device so the flush at exit does not fail on a closed pipe."""
    with contextlib.suppress(OSError, ValueError):
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
