"""The static files of the site: script, icon, default sheet and an optional custom sheet."""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

from ._links import ASSETS_DIR
from ._options import OptionsError, Style

SITE_CSS = "site.css"
SITE_JS = "site.js"
FAVICON = "favicon.svg"
STYLE_CSS = "style.css"


def resolve_style(style: str | Path) -> Path | None:
    """The custom CSS file a style option names, or None for the built-in default.

    Raises:
        OptionsError: The value is neither a built-in style nor an existing file.
    """
    if style == Style.DEFAULT:
        return None
    path = Path(style)
    if not path.is_file():
        built_in = ", ".join(Style)
        raise OptionsError(
            f"style {str(style)!r} is neither a built-in style ({built_in}) nor a file"
        )
    return path


def write_assets(output: Path, custom_style: Path | None) -> list[str]:
    """Write the assets folder.

    Args:
        output: Site folder.
        custom_style: CSS file copied next to `site.css`, or None.

    Returns:
        The names of the stylesheets to load, in order.
    """
    target = output / ASSETS_DIR
    target.mkdir(parents=True, exist_ok=True)
    static = files("actions_atlas").joinpath("static")
    for name in (SITE_CSS, SITE_JS, FAVICON):
        (target / name).write_bytes(static.joinpath(name).read_bytes())
    sheets = [SITE_CSS]
    if custom_style is not None:
        (target / STYLE_CSS).write_bytes(custom_style.read_bytes())
        sheets.append(STYLE_CSS)
    return sheets
