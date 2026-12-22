"""Extracts the description a workflow author wrote as a leading `#` comment."""

import re

_DECORATION = re.compile(r"^[^\w]*$")
# A licence or generated-file notice opens its paragraph; a description that only mentions the
# words ("checks the copyright header") must survive. `DO NOT EDIT` is matched in capitals only,
# the way generators write it.
_BOILERPLATE = re.compile(
    r"^(?:\d+[.)]\s+)?(?:"
    r"copyright\s+(?:\(c\)|©|\d)"
    r"|copyright(?:\s+(?:(?-i:[A-Z][\w.,&'-]*)|the|of|by|and|&)){1,6}\s+"
    r"(?:authors|contributors|holders|inc|llc|ltd|gmbh|corp|foundation|(?:19|20)\d\d)\b"
    r"|\(c\)\s|©|all rights reserved"
    r"|spdx-[\w-]+:"
    r"|(?:this \w+ )?(?:is )?licen[sc]ed (?:to|under)\b"
    r"|(?:\S+ ){0,4}is (?:free software|distributed in the hope)"
    r"|permission is hereby granted"
    r"|the above copyright notice"
    r"|(?:the|this) software is provided"
    r"|redistributions? (?:and use|of (?:source|binary)|in (?:source|binary))\b"
    r"|neither the name of"
    r"|you should have received a copy"
    r"|this file is part of (?-i:[A-Z][\w.-]*)(?: (?-i:[A-Z][\w.-]*))*\.?$"
    r"|unless required by applicable law"
    r"|you may (?:not use this file|obtain a copy)"
    r"|see the licen[sc]e"
    r"|https?://\S*(?:licen[sc]e|apache\.org|gnu\.org)\S*$"
    r"|authors?:"
    r"|(?:warning:\s*)?this \w+ (?:is|was) (?:auto-?|automatically )?generated"
    r"|(?:auto-?generated|generated automatically|generated (?:by|from)|code generated)\b"
    r"|@generated\b"
    r")",
    re.I,
)
_CLOSING_FRAME = re.compile(r"\s+#+$")
_GENERATED_MARKER = re.compile(r"\bDO NOT EDIT\b")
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
            body = _CLOSING_FRAME.sub("", line.lstrip("#")).strip()
            if not body or _DECORATION.match(body):
                paragraphs.append([])
            elif not _DIRECTIVE.match(body):
                paragraphs[-1].append(body)
        elif line and line != "---":
            return _join(paragraphs), index
    return _join(paragraphs), None


def _is_boilerplate(paragraph: str) -> bool:
    """Tell whether a paragraph is a licence or generated-file notice."""
    return (
        _BOILERPLATE.match(paragraph) is not None or _GENERATED_MARKER.search(paragraph) is not None
    )


def _join(paragraphs: list[list[str]]) -> str | None:
    """Join the lines of each paragraph, drop boilerplate paragraphs and separate with a blank."""
    texts = (" ".join(lines) for lines in paragraphs if lines)
    text = "\n\n".join(paragraph for paragraph in texts if not _is_boilerplate(paragraph))
    return text or None
