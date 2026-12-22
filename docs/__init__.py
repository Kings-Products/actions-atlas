"""Builds the documentation site from the pages of the repository's wiki: `python -m docs`."""


class DocsError(Exception):
    """A problem of the wiki or of the built site that stops the build."""
