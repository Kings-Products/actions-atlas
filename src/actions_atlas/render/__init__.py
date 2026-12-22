"""Static site generation from a read repository."""

from ._options import OptionsError, SiteOptions, Style, load_coverage, resolve_ref
from ._site import build_site

__all__ = [
    "OptionsError",
    "SiteOptions",
    "Style",
    "build_site",
    "load_coverage",
    "resolve_ref",
]
