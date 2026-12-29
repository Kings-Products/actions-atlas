"""Options of a site build and the values derived from the model."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from .._rules import HostConfig
from ..model import Model

DEFAULT_BRANCH = "main"
_RELEASE_TAG = re.compile(r"^(v?)(\d+)\.\d+\.\d+$")


class Style(StrEnum):
    """Built-in style sheets."""

    DEFAULT = "default"


class OptionsError(ValueError):
    """An option points to something that cannot be used."""


@dataclass(frozen=True)
class SiteOptions:
    """Everything that shapes the generated site besides the model itself.

    Attributes:
        ref: Git ref written in usage snippets and source links; derived from the model when None.
        default_branch: Branch used for `ref` when the model has no version.
        coverage: Test coverage percent by action key.
        style: A built-in style name, or a CSS file loaded after the default sheet.
        embed: Render pages without the sidebar and the theme toggle.
        base_url: Prefix for every internal link and asset, for hosts serving the site elsewhere.
        site_name: Name shown in the sidebar and the catalog; derived from the repository when None.
        tags: Tags of the repository; a `vN` ref is written only when the tag `vN` is among them.
        source_links: Link to the source files on GitHub; off when the remote is on another host.
        llms: Also publish every page as Markdown, with `llms.txt` and `llms-full.txt`.
        host_page: A built page of an existing site, used as the template of every page; the
            pages are then rendered embedded.
        host: How the pages fit into that site.
    """

    ref: str | None = None
    default_branch: str | None = None
    coverage: dict[str, int] | None = None
    style: str | Path = Style.DEFAULT
    embed: bool = False
    base_url: str | None = None
    site_name: str | None = None
    tags: frozenset[str] = frozenset()
    source_links: bool = True
    llms: bool = True
    host_page: Path | None = None
    host: HostConfig = field(default_factory=HostConfig)


def resolve_ref(model: Model, options: SiteOptions) -> str:
    """Pick the ref for usage snippets: explicit, else the version's major, else the branch.

    Args:
        model: The read repository.
        options: Build options; `ref` wins when set.

    Returns:
        The moving major tag (`N` or `vN`, the release tag's own prefix first) when it exists, the
        version tag itself otherwise, and the default branch when there is no version.
    """
    if options.ref:
        return options.ref
    if model.version:
        release = _RELEASE_TAG.match(model.version)
        if release:
            prefix, number = release.groups()
            for candidate in (f"{prefix}{number}", f"{'' if prefix else 'v'}{number}"):
                if candidate in options.tags:
                    return candidate
        return model.version
    return options.default_branch or DEFAULT_BRANCH


def load_coverage(path: Path) -> dict[str, int]:
    """Read a JSON object that maps action keys to an integer percent.

    Raises:
        OptionsError: The file is unreadable, not an object, or holds a value outside 0-100.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise OptionsError(f"{path}: {error}") from error
    if not isinstance(data, dict):
        raise OptionsError(f"{path}: expected an object of action key to percent")
    for key, value in data.items():
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
            raise OptionsError(f"{path}: {key!r} must be an integer from 0 to 100")
    return data
