"""Extracts the description a workflow author wrote as a leading `#` comment."""

import re

_DECORATION = re.compile(r"^[^\w]*$")
_BOILERPLATE = re.compile(
    r"copyright|licensed (to|under)|spdx-license|apache\.org/licenses|without warranties"
    r"|generated (file|automatically)|do not edit|^authors?:",
    re.I,
)
_DIRECTIVE = re.compile(r"^(yaml-language-server|yamllint|zizmor|shellcheck|vim|-\*-)", re.I)


def leading_comment(text: str) -> str | None:
    """Return the description in the comments at the top of a YAML file.

    That is the `#` block before the first key or, failing that, the one right after a leading
    `name:` key. Licence headers, generated-file notices and editor or linter directives are not
    descriptions and are dropped, and so are separator lines such as `# -----`.

    Args:
        text: The raw file content.

    Returns:
        Paragraphs joined by blank lines, with each paragraph on one line, or None when there is
        no description.
    """
    lines = text.splitlines()
    found, stopped_at = _comment_block(lines, 0)
    if found or stopped_at is None or not lines[stopped_at].startswith("name:"):
        return found
    return _comment_block(lines, stopped_at + 1)[0]


def _comment_block(lines: list[str], start: int) -> tuple[str | None, int | None]:
    """Read comments from `start` up to the first line of content.

    Returns:
        The description found and the index of the line that ended the block, or None when the
        file ended first.
    """
    paragraphs: list[list[str]] = [[]]
    for index in range(start, len(lines)):
        line = lines[index].rstrip()
        if line.startswith("#"):
            body = line.lstrip("#").strip()
            if not body or _DECORATION.match(body):
                paragraphs.append([])
            elif not _DIRECTIVE.match(body):
                paragraphs[-1].append(body)
        elif line and line != "---":
            return _join(paragraphs), index
    return _join(paragraphs), None


def _join(paragraphs: list[list[str]]) -> str | None:
    """Join the lines of each paragraph, drop boilerplate paragraphs and separate with a blank."""
    texts = (" ".join(lines) for lines in paragraphs if lines)
    text = "\n\n".join(paragraph for paragraph in texts if not _BOILERPLATE.search(paragraph))
    return text or None
