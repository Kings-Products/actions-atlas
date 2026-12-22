import argparse
import re
import unittest
from pathlib import Path

from actions_atlas.cli import build_parser

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
BUILT = ROOT / "build" / "docs-site"
CONFIG = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
SITE_URL = re.search(r"^site_url: (\S+)$", CONFIG, re.M)[1]

_FENCE = re.compile(r"^( *)(`{3,}).*?^\1\2 *$", re.M | re.S)
_LINK = re.compile(r"\]\(([^)\s]+)\)")


def pages():
    return sorted(path.relative_to(DOCS).as_posix() for path in DOCS.rglob("*.md"))


def nav_pages():
    nav = CONFIG.split("\nnav:\n", 1)[1]
    return sorted(re.findall(r"(\S+\.md)$", nav, re.M))


def prose(path):
    return _FENCE.sub("", path.read_text(encoding="utf-8"))


def anchors(path):
    """The heading ids of a Markdown file, as the site and GitHub spell them."""
    found = set()
    for title in re.findall(r"^#{1,6} +(.+)$", prose(path), re.M):
        text = re.sub(r"[^\w\s-]", "", title).strip().lower()
        found.add(re.sub(r"[-\s]+", "-", text))
    return found


def target_of(source, link):
    """The file and anchor a link of `source` points to, or None for an outside link."""
    address, _, anchor = link.partition("#")
    if address.startswith(SITE_URL):
        page = address.removeprefix(SITE_URL).strip("/")
        names = [f"{page}.md", f"{page}/index.md"] if page else ["index.md"]
        found = next((DOCS / name for name in names if (DOCS / name).is_file()), DOCS / page)
        return found, anchor
    if "://" in address:
        return None
    return (source.parent / address).resolve() if address else source, anchor


def block(text, heading):
    """The text of one second-level section."""
    return text.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]


def first_column(text, header):
    """The first cell of every row of the table whose first header cell is `header`."""
    table = re.search(rf"^\| {header} \|.*\n\|[-| ]+\n((?:\|.*\n?)+)", text, re.M)
    return [row.split("|")[1].strip() for row in table[1].splitlines()]


def words(text):
    return re.findall(r"[A-Za-z]{4,}", text)


def missing_text(source, html):
    """Whether the page has no text of its own, or its built version lost some of the words."""
    # An image's text and an admonition's type are not in the built page's text.
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)|^ *(?:!!!|\?\?\?\+?) *\w+", " ", prose(source), flags=re.M)
    text = re.sub(r"\]\([^)]*\)|\{[^}]*\}|<[^>]*>", " ", text)
    article = re.search(r"<article.*?</article>", html, re.S)
    shown = set(words(re.sub(r"<[^>]*>", " ", article[0]))) if article else set()
    return len(words(text)) < 20 or not set(words(text)) <= shown


class NavigationTests(unittest.TestCase):
    def test_every_page_of_the_nav_exists_and_every_page_is_in_the_nav(self):
        self.assertEqual(nav_pages(), pages())


class LinkTests(unittest.TestCase):
    def test_internal_links_and_anchors_resolve(self):
        sources = [DOCS / page for page in pages()]
        sources += [ROOT / "README.md", ROOT / "CONTRIBUTING.md"]
        broken = []

        for source in sources:
            for link in _LINK.findall(prose(source)):
                target = target_of(source, link)
                if target is None:
                    continue
                path, anchor = target
                if not path.is_file() or (anchor and anchor not in anchors(path)):
                    broken.append(f"{source.relative_to(ROOT)}: {link}")

        self.assertEqual(broken, [])


class CommandLineReferenceTests(unittest.TestCase):
    def test_every_command_lists_exactly_its_options(self):
        text = (DOCS / "reference" / "cli.md").read_text(encoding="utf-8")
        commands = next(
            action.choices
            for action in build_parser()._actions
            if isinstance(action, argparse._SubParsersAction)
        )

        for name, parser in commands.items():
            with self.subTest(command=name):
                options = {o for action in parser._actions for o in action.option_strings}
                cells = first_column(block(text, name), "Option")
                listed = {option for cell in cells for option in re.findall(r"`(-[\w-]+)`", cell)}

                self.assertEqual(listed, options - {"-h", "--help"})


class FlowCommentReferenceTests(unittest.TestCase):
    def test_the_inputs_table_matches_the_action(self):
        page = (DOCS / "actions" / "flow-comment.md").read_text(encoding="utf-8")
        action = (ROOT / "actions" / "flow-comment" / "action.yml").read_text(encoding="utf-8")
        inputs = action.split("\ninputs:\n", 1)[1].split("\nruns:\n", 1)[0]

        listed = [cell.strip("`") for cell in first_column(block(page, "Inputs"), "Input")]

        self.assertEqual(listed, re.findall(r"^  ([\w-]+):$", inputs, re.M))


class AssetTests(unittest.TestCase):
    def test_the_favicon_of_the_docs_is_the_one_of_the_product(self):
        product = ROOT / "src" / "actions_atlas" / "static" / "favicon.svg"

        self.assertEqual((DOCS / "assets" / "favicon.svg").read_bytes(), product.read_bytes())


class MissingTextTests(unittest.TestCase):
    page = DOCS / "getting-started.md"

    def test_a_page_with_headings_and_no_body_is_reported(self):
        self.assertTrue(missing_text(self.page, "<article><h1>Getting started</h1></article>"))

    def test_a_page_with_all_its_text_is_not_reported(self):
        self.assertFalse(missing_text(self.page, f"<article>{prose(self.page)}</article>"))


@unittest.skipUnless(BUILT.is_dir(), "the site is not built: run `zensical build --strict`")
class BuiltSiteTests(unittest.TestCase):
    def test_every_page_is_complete(self):
        unfinished = []

        for page in pages():
            relative = Path(page)
            folder = relative.parent if relative.stem == "index" else relative.with_suffix("")
            built = BUILT / folder / "index.html"
            html = built.read_text(encoding="utf-8") if built.is_file() else ""
            headings = re.findall(r"^##+ ", prose(DOCS / page), re.M)
            complete = html.rstrip().endswith("</html>") and "<h1" in html
            all_headings = len(re.findall(r"<h[2-6] id=", html)) >= len(headings)
            if not complete or not all_headings or missing_text(DOCS / page, html):
                unfinished.append(page)

        self.assertEqual(unfinished, [], "rebuild with `zensical build --clean --strict`")


if __name__ == "__main__":
    unittest.main()
