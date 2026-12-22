"""Actions Atlas: reference documentation generated from a GitHub Actions repository."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("actions-atlas")
except PackageNotFoundError:  # running from a source tree that was never installed
    __version__ = "0+unknown"

__all__ = ["__version__"]
