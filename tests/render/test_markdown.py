import unittest

from actions_atlas.render._links import PageIndex
from actions_atlas.render._markdown import (
    MarkdownLinks,
    MarkdownProse,
    code_fence,
    code_span,
    escape_start,
    escape_text,
    link,
)


class EscapeTests(unittest.TestCase):
    def test_characters_that_open_a_structure_are_escaped(self):
        self.assertEqual(escape_text("a | <b> [c] *d* `e`"), "a \\| \\<b> \\[c\\] \\*d\\* \\`e\\`")

    def test_underscores_inside_a_word_stay_readable(self):
        self.assertEqual(
            escape_text("workflow_call and __init__"), "workflow_call and \\_\\_init\\_\\_"
        )

    def test_text_is_kept_on_one_line(self):
        self.assertEqual(escape_text("one\n# two"), "one # two")

    def test_a_mark_that_opens_a_block_is_escaped(self):
        cases = {
            "# a": "\\# a",
            "- a": "\\- a",
            "> a": "\\> a",
            "1. a": "1\\. a",
            "1) a": "1\\) a",
            "~~~": "\\~~~",
        }

        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(escape_start(text), expected)

    def test_a_number_that_opens_no_list_is_left_alone(self):
        self.assertEqual(escape_start("1.5 times"), "1.5 times")


class CodeTests(unittest.TestCase):
    def test_a_code_span_is_longer_than_the_backticks_inside(self):
        self.assertEqual(code_span("a `b` c"), "``a `b` c``")

    def test_a_backtick_at_either_end_is_padded_off_the_fence(self):
        self.assertEqual(code_span("a `b`"), "`` a `b` ``")
        self.assertEqual(code_span("`b` c"), "`` `b` c ``")

    def test_a_code_span_of_nothing_stays_visible(self):
        self.assertEqual(code_span(""), '`""`')

    def test_a_fence_is_longer_than_the_fences_of_its_content(self):
        block = code_fence("run: |\n  ```\n  x\n  ```", "yaml")

        self.assertTrue(block.startswith("````yaml\n"))
        self.assertTrue(block.endswith("\n````"))


class LinkTests(unittest.TestCase):
    def test_a_target_cannot_close_the_link_early(self):
        self.assertEqual(link("a", "https://host.test/x (1)"), "[a](https://host.test/x%20%281%29)")

    def test_pages_are_linked_by_their_markdown_copy(self):
        links = MarkdownLinks(PageIndex(["git/tag"], []), "actions/build.md")

        self.assertEqual(links.action("git/tag"), "git/tag.md")
        self.assertEqual(links.index(), "../index.md")
        self.assertEqual(links.to("llms.txt"), "../llms.txt")


class KeptSpaceTests(unittest.TestCase):
    def test_inner_and_outer_spaces_of_a_value_are_kept(self):
        self.assertEqual(code_span("  lead  two  "), "`   lead  two   `")
        self.assertEqual(code_span("a   b "), "`a   b `")

    def test_a_value_of_several_lines_is_joined_into_one(self):
        self.assertEqual(code_span("a &&\n  b\n"), "`a && b`")


class MarkdownProseTests(unittest.TestCase):
    def setUp(self):
        pages = PageIndex(["build-app"], [])
        self.prose = MarkdownProse(pages, ["build-app"])
        self.links = MarkdownLinks(pages, "index.md")

    def test_names_and_code_spans_of_known_pages_become_links(self):
        text = str(self.prose.inline("Run build-app or `build-app`, not `<x>`.", self.links))

        self.assertEqual(
            text,
            "Run [build-app](actions/build-app.md) or [build-app](actions/build-app.md), not `<x>`.",
        )

    def test_plain_text_and_the_names_of_links_are_escaped(self):
        self.assertEqual(str(self.prose.text("*a* <b>")), "\\*a\\* \\<b>")
        self.assertEqual(str(self.prose.link("a*[b]", "x.md")), "[a\\*\\[b\\]](x.md)")

    def test_entities_and_strikethrough_are_escaped(self):
        self.assertEqual(
            escape_text("&amp; &#38; ~~x~~ a & b ~c"), "\\&amp; \\&#38; \\~~x\\~~ a & b ~c"
        )

    def test_paragraphs_stay_apart_and_cannot_open_blocks(self):
        text = str(self.prose.block("# not a heading\n\n```\nfence", self.links))

        self.assertEqual(text, "\\# not a heading\n\n\\`\\`\\` fence")


if __name__ == "__main__":
    unittest.main()
