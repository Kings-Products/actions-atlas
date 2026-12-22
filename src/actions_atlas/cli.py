"""Command line entry point of Actions Atlas."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from actions_atlas import __version__

NOT_IMPLEMENTED_EXIT_CODE = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="actions-atlas",
        description="Generate a static reference site from a GitHub Actions repository.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subcommands = parser.add_subparsers(dest="command", required=True)

    build = subcommands.add_parser("build", help="build the reference site of a repository")
    build.add_argument("repo", type=Path, help="path of the GitHub Actions repository to read")
    build.add_argument("-o", "--output", type=Path, required=True, help="folder of the site")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "build":
        print("actions-atlas: 'build' is not implemented yet", file=sys.stderr)
        return NOT_IMPLEMENTED_EXIT_CODE
    return 0
