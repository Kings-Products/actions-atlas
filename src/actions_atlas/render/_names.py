"""Names of actions as displayed: folder prefix and short name."""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict

ROOT_ACTION_KEY = "."


def split_key(key: str, site_name: str) -> tuple[str, str]:
    """Split an action key into its folder prefix (with a trailing slash) and its short name."""
    if key == ROOT_ACTION_KEY:
        return "", site_name
    folder, _, short = key.rpartition("/")
    return (f"{folder}/" if folder else ""), short


def group_actions(keys: list[str]) -> tuple[dict[str, list[str]], list[str]]:
    """Group action keys by their folder.

    Returns:
        The keys of each folder (sorted by folder), and the keys without a folder.
    """
    folders: dict[str, list[str]] = defaultdict(list)
    top_level = []
    for key in sorted(keys):
        folder = posixpath.dirname(key) if key != ROOT_ACTION_KEY else ""
        (folders[f"{folder}/"] if folder else top_level).append(key)
    return dict(sorted(folders.items())), top_level


_UNSAFE_ID_CHARS = re.compile(r"[^\w.-]+")


def dom_id(*parts: str) -> str:
    """An element id from the parts; characters other than word, dot and dash become `_`."""
    return _UNSAFE_ID_CHARS.sub("_", "-".join(parts))
