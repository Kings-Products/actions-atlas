"""Command line entry point of Actions Atlas."""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from actions_atlas import __version__
from actions_atlas.reader import read_repository
from actions_atlas.rules import ConfigError

NOT_IMPLEMENTED_EXIT_CODE = 2
USAGE_EXIT_CODE = 2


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

    inspect = subcommands.add_parser("inspect", help="print the model of a repository as JSON")
    inspect.add_argument("repo", type=Path, help="path of the GitHub Actions repository to read")
    inspect.add_argument("-o", "--output", type=Path, help="write the JSON here instead of stdout")
    inspect.add_argument(
        "--repository",
        metavar="OWNER/NAME",
        help="own repository, to recognise its references (default: origin remote)",
    )
    inspect.add_argument(
        "--config", type=Path, help="handoff rules file (default: actions-atlas.yml in the repo)"
    )
    return parser


def _inspect(args: argparse.Namespace) -> int:
    if not args.repo.is_dir():
        print(f"actions-atlas: {args.repo} is not a folder", file=sys.stderr)
        return USAGE_EXIT_CODE
    try:
        model = read_repository(args.repo, args.repository, args.config)
    except ConfigError as error:
        print(f"actions-atlas: {error}", file=sys.stderr)
        return USAGE_EXIT_CODE
    text = json.dumps(model.to_dict(), indent=1, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        # Bytes keep the output UTF-8 whatever the terminal encoding is.
        stream = getattr(sys.stdout, "buffer", None)
        if stream is not None:
            stream.write(text.encode("utf-8"))
        else:
            sys.stdout.write(text)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "inspect":
        return _inspect(args)
    print("actions-atlas: 'build' is not implemented yet", file=sys.stderr)
    return NOT_IMPLEMENTED_EXIT_CODE
