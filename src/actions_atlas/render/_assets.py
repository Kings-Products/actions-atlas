"""The static files of the site: script, icon, default sheet and an optional custom sheet.

Inside a host page the sheets are scoped to the container and the script is wrapped so that it
sees only the container.
"""

from __future__ import annotations

import re
from importlib.resources import files
from pathlib import Path

from yaml2flow import script as graph_script
from yaml2flow import stylesheet as graph_stylesheet

from .._rules import HostTheme
from ._links import ASSETS_DIR
from ._options import OptionsError, Style
from ._scope import CONTAINER, scope_css

SITE_CSS = "site.css"
SITE_JS = "site.js"
FAVICON = "favicon.svg"
STYLE_CSS = "style.css"
_HOST_RESET_CSS = "host-reset.css"
_HOST_CSS = "host.css"
_HOST_JS = "host.js"

# The tokens a host page may lend its own value to.
_HOST_TOKENS = re.compile(
    r"--(font-ui|font-mono|text|bg|bg-subtle|bg-muted|code-bg|accent|accent-hover|accent-subtle)"
    r":\s*([^;]+);"
)
# A content column is narrower than a window: the phone layout starts later inside one.
_PHONE_QUERY = "@container site (max-width: 760px)"
_HOSTED_PHONE_QUERY = "@container site (max-width: 600px)"
# What the browser draws itself, scrollbars and form fields, follows the theme of the container.
_COLOR_SCHEME = ':root { color-scheme: light; }\n[data-theme="dark"] { color-scheme: dark; }\n'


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


def write_assets(
    output: Path,
    custom_style: Path | None,
    hosted: HostTheme | None = None,
    layered: bool = True,
) -> list[str]:
    """Write the assets folder.

    Args:
        output: Site folder.
        custom_style: CSS file copied next to `site.css`, or None.
        hosted: The theme setting when the pages go inside a host page, else None.
        layered: Whether the host's sheets are loaded in a cascade layer.

    Returns:
        The names of the stylesheets to load, in order.

    Raises:
        OptionsError: The custom sheet of a hosted site is not UTF-8 text.
    """
    target = output / ASSETS_DIR
    target.mkdir(parents=True, exist_ok=True)
    (target / FAVICON).write_bytes(_static(FAVICON))
    # The job graph is drawn by yaml2flow, which brings its own sheet and script. Its sheet goes
    # first, so that the site's theme of it wins.
    _write_text(target / SITE_CSS, f"{_graph_sheet()}\n{_text(SITE_CSS)}")
    _write_text(target / SITE_JS, f"{_text(SITE_JS)}\n{graph_script()}")
    sheets = [SITE_CSS]
    if custom_style is not None:
        (target / STYLE_CSS).write_bytes(custom_style.read_bytes())
        sheets.append(STYLE_CSS)
    if hosted is not None:
        _adapt_to_host(target, custom_style, hosted, layered)
    return sheets


def _static(name: str) -> bytes:
    return files("actions_atlas").joinpath("static", name).read_bytes()


def _graph_sheet() -> str:
    # A drawing asks for its own width only on a narrow page (760px), where it is always narrower
    # than the page: with that width here, every narrow page stacks, whatever its padding.
    return graph_stylesheet(stack_at=760)


def _text(name: str) -> str:
    return _static(name).decode("utf-8")


def _adapt_to_host(
    target: Path, custom_style: Path | None, theme: HostTheme, layered: bool
) -> None:
    """Replace the sheets and the script of `target` with their forms for a host page."""
    sheet = _text(SITE_CSS).replace(_PHONE_QUERY, _HOSTED_PHONE_QUERY)
    sheet = _HOST_TOKENS.sub(r"--\1: var(--aa-\1, \2);", sheet)
    scoped = scope_css(sheet, theme)
    if layered:
        # A host with a sticky header gives a target its own margin, which its layer holds.
        anchors = f"{CONTAINER} [id]:target {{ scroll-margin-top: revert-layer; }}\n"
    else:
        # Without layers the host's margin wins by being the more specific selector.
        scoped = scoped.replace(f"{CONTAINER} [id] {{", f":where({CONTAINER}) [id] {{")
        anchors = ""
    _write_text(
        target / SITE_CSS,
        _static(_HOST_RESET_CSS).decode("utf-8")
        + scope_css(_graph_sheet(), theme)
        + scoped
        + _static(_HOST_CSS).decode("utf-8")
        # Scoped like the sheets, so that the configured theme decides it too.
        + scope_css(_COLOR_SCHEME, theme)
        + anchors,
    )
    script = f"{_text(SITE_JS)}\n{graph_script()}"
    _write_text(
        target / SITE_JS,
        "(() => {\n"
        + _static(_HOST_JS).decode("utf-8")
        + f"((document) => {{\n{script}}})(atlasDocument);\n}})();\n",
    )
    if custom_style is not None:
        try:
            own = custom_style.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as error:
            raise OptionsError(f"{custom_style}: {error}") from error
        _write_text(target / STYLE_CSS, scope_css(own, theme))


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")
