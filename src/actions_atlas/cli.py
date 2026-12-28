"""Command line entry point of Actions Atlas."""

import argparse
import contextlib
import json
import os
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__, _gitinfo
from ._flowdiff import ChangeState, diff_sides
from ._flowfiles import drop_unchanged, read_side, working_files
from ._flowreport import render_comment
from ._gitsnapshot import RefError, base_files
from ._rules import Config, ConfigError, find_config, load_config
from .model import Model
from .reader import read_with_config
from .render import OptionsError, SiteOptions, Style, build_site, load_coverage

USAGE_EXIT_CODE = 2
WRITE_ERROR_EXIT_CODE = 1

GITHUB_HOST = "github.com"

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

    _add_build_arguments(
        subcommands.add_parser("build", help="build the reference site of a repository")
    )

    inspect = subcommands.add_parser("inspect", help="print the model of a repository as JSON")
    _add_read_arguments(inspect)
    inspect.add_argument("-o", "--output", type=Path, help="write the JSON here instead of stdout")

    flow = subcommands.add_parser(
        "flow", help="draw the workflows that changed since a git ref as Mermaid, as Markdown"
    )
    flow.add_argument("repo", type=Path, help="path of the GitHub Actions repository to read")
    flow.add_argument("--base", required=True, help="git ref of the version to compare against")
    flow.add_argument("-o", "--output", type=Path, help="write the Markdown here instead of stdout")
    return parser


def _add_read_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments that decide how a repository is read."""
    parser.add_argument("repo", type=Path, help="path of the GitHub Actions repository to read")
    parser.add_argument(
        "--repository",
        metavar="OWNER/NAME",
        type=repository_name,
        help="own repository, to recognise its references (default: origin remote)",
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="config file with handoff rules and exclude (default: actions-atlas.yml in the repo)",
    )


def _add_build_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of `build`."""
    _add_read_arguments(parser)
    parser.add_argument("-o", "--output", type=Path, required=True, help="folder of the site")
    parser.add_argument(
        "--ref",
        help="git ref in usage snippets and source links (default: the major of the version, "
        "else the version, else the default branch)",
    )
    parser.add_argument(
        "--coverage",
        type=Path,
        metavar="FILE.json",
        help="JSON object that maps an action key to its test coverage percent",
    )
    parser.add_argument(
        "--style",
        default=Style.DEFAULT,
        metavar="NAME|FILE.css",
        help="built-in style name, or a CSS file loaded after the default one",
    )
    parser.add_argument(
        "--embed", action="store_true", help="omit the sidebar and the theme toggle"
    )
    parser.add_argument(
        "--host-page",
        type=Path,
        metavar="PAGE.html",
        help="built page of your own site, holding <!-- actions-atlas:content -->, to use as the "
        "template of every page (implies --embed)",
    )
    parser.add_argument(
        "--base-url",
        help="prefix every internal link and asset with this URL instead of relative links",
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line.

    Args:
        argv: The arguments after the program name; defaults to `sys.argv`.

    Returns:
        The exit code: 0 on success, 2 for a usage error, 1 when the output cannot be written.
    """
    args = build_parser().parse_args(argv)
    if args.command == "inspect":
        return _inspect(args.repo, args.output, args.repository, args.config)
    if args.command == "flow":
        return _flow(args)
    return _build(args)


def _read_model(
    repo: Path, repository: str | None, config: Path | None
) -> tuple[Model, Config] | None:
    """Read `repo` and its config, or report why that fails on stderr and return `None`."""
    if not repo.is_dir():
        print(f"actions-atlas: {repo} is not a folder", file=sys.stderr)
        return None
    try:
        settings = load_config(config or find_config(repo.resolve()))
        return read_with_config(repo, settings, repository), settings
    except ConfigError as error:
        print(f"actions-atlas: {error}", file=sys.stderr)
        return None


def _build(args: argparse.Namespace) -> int:
    """Read the repository and write its site."""
    read = _read_model(args.repo, args.repository, args.config)
    if read is None:
        return USAGE_EXIT_CODE
    model, settings = read
    _report_skipped(model)
    try:
        coverage = load_coverage(args.coverage) if args.coverage else None
        _report_unknown_coverage(model, coverage or {})
        options = SiteOptions(
            ref=args.ref,
            default_branch=_gitinfo.default_branch(args.repo),
            tags=_gitinfo.tag_names(args.repo),
            source_links=_gitinfo.remote_host(args.repo) in (None, GITHUB_HOST),
            coverage=coverage,
            style=args.style,
            embed=args.embed,
            base_url=args.base_url,
            llms=settings.llms,
            host_page=args.host_page,
            host=settings.host,
        )
        notes: list[str] = []
        build_site(
            model,
            args.output,
            options,
            args.repo.resolve().name,
            source_root=args.repo,
            read_files=[path for path in (args.config, args.coverage) if path],
            notes=notes,
        )
        for note in notes:
            print(f"actions-atlas: {note}", file=sys.stderr)
    except OptionsError as error:
        print(f"actions-atlas: {error}", file=sys.stderr)
        return USAGE_EXIT_CODE
    except OSError as error:
        print(f"actions-atlas: cannot write {args.output}: {error}", file=sys.stderr)
        return WRITE_ERROR_EXIT_CODE
    return 0


def _report_skipped(model: Model) -> None:
    """Tell on stderr which files were left out of the site and why."""
    for item in model.skipped:
        print(f"actions-atlas: skipped {item.path}: {item.reason}", file=sys.stderr)


def _report_unknown_coverage(model: Model, coverage: dict[str, int]) -> None:
    """Warn on stderr about a coverage entry that names no action of the repository."""
    for key in sorted(set(coverage) - set(model.actions)):
        print(
            f"actions-atlas: coverage file lists {key!r}, which is not an action", file=sys.stderr
        )


def _flow(args: argparse.Namespace) -> int:
    """Compare the working tree with `--base` and write the Markdown of the changed workflows."""
    if not args.repo.is_dir():
        print(f"actions-atlas: {args.repo} is not a folder", file=sys.stderr)
        return USAGE_EXIT_CODE
    try:
        base, head = drop_unchanged(base_files(args.repo, args.base), working_files(args.repo))
    except RefError as error:
        print(f"actions-atlas: {error}", file=sys.stderr)
        return USAGE_EXIT_CODE
    diffs = diff_sides(read_side(base), read_side(head))
    for diff in diffs:
        if diff.state is ChangeState.UNREADABLE:
            message = f"actions-atlas: could not read {diff.source}: {diff.note}"
            print(" ".join(message.split()), file=sys.stderr)
    return _write_text(render_comment(diffs), args.output)


def _write_text(text: str, output: Path | None) -> int:
    """Write `text` to `output` or stdout and return the exit code."""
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


def _inspect(repo: Path, output: Path | None, repository: str | None, config: Path | None) -> int:
    """Print or save the JSON model of `repo`."""
    read = _read_model(repo, repository, config)
    if read is None:
        return USAGE_EXIT_CODE
    model, _ = read
    text = json.dumps(model.to_dict(), indent=1, ensure_ascii=False, allow_nan=False) + "\n"
    return _write_text(text, output)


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
