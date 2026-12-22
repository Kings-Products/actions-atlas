"""The Jinja environment that renders every page."""

from __future__ import annotations

from jinja2 import Environment, PackageLoader, StrictUndefined


def create_environment() -> Environment:
    """An environment over the packaged templates, escaping everything by default."""
    return Environment(
        loader=PackageLoader("actions_atlas", "templates"),
        autoescape=True,
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=StrictUndefined,
    )
