import unittest

from docs import DocsError
from docs.wiki import (
    LOGO_URL,
    Anchor,
    Page,
    convert,
    describe,
    llms_sections,
    navigation,
    read_sidebar,
)

from helpers import RepoCase

SIDEBAR = """**[[About this wiki|Home]]**

- [[Home|Overview]]
- [[Getting started|Getting-started]]

**Features**

- [[What is read|Features]]
- [[Handoffs]]
"""

HOME = Page("Overview", "Home", "", "index.md")
HANDOFFS = Page("Handoffs", "Handoffs", "Features", "features/handoffs.md")


class SidebarTests(RepoCase):
    def wiki(self, sidebar, *names):
        self.write({"_Sidebar.md": sidebar, **{f"{name}.md": "# Page\n" for name in names}})
        return self.root

    def test_the_sidebar_gives_the_names_the_order_and_the_folders(self):
        wiki = self.wiki(SIDEBAR, "Overview", "Getting-started", "Features", "Handoffs")

        pages = read_sidebar(wiki)

        self.assertEqual(
            [(page.title, page.path) for page in pages],
            [
                ("Home", "index.md"),
                ("Getting started", "getting-started.md"),
                ("What is read", "features/index.md"),
                ("Handoffs", "features/handoffs.md"),
            ],
        )

    def test_the_navigation_groups_the_pages_of_a_section(self):
        nav = navigation([HOME, HANDOFFS])

        self.assertEqual(
            nav, [{"Home": "index.md"}, {"Features": [{"Handoffs": "features/handoffs.md"}]}]
        )

    def test_a_wiki_without_a_sidebar_is_refused(self):
        with self.assertRaisesRegex(DocsError, "no _Sidebar.md"):
            read_sidebar(self.root)

    def test_a_line_that_cannot_be_read_is_refused(self):
        wiki = self.wiki("- [[Home|Overview]]\n* Handoffs\n", "Overview")

        with self.assertRaisesRegex(DocsError, "line 2 cannot be read"):
            read_sidebar(wiki)

    def test_a_listed_page_that_does_not_exist_is_refused(self):
        wiki = self.wiki("- [[Home|Overview]]\n")

        with self.assertRaisesRegex(DocsError, "Overview.md, which is not in the wiki"):
            read_sidebar(wiki)

    def test_a_sidebar_that_starts_with_a_section_is_refused(self):
        wiki = self.wiki("**Features**\n- [[Handoffs]]\n", "Handoffs")

        with self.assertRaisesRegex(DocsError, "landing page"):
            read_sidebar(wiki)

    def test_two_pages_with_one_address_are_refused(self):
        wiki = self.wiki("- [[Home|Overview]]\n- [[A]]\n- [[Again|A]]\n", "Overview", "A")

        with self.assertRaisesRegex(DocsError, "two pages"):
            read_sidebar(wiki)


class DescriptionTests(unittest.TestCase):
    def test_the_description_is_the_first_sentence_under_the_title_without_its_links(self):
        text = "# Handoffs\n\nFiles of [a `b/<c>`](x.md), e.g. skills. More.\n\nOther.\n"

        self.assertEqual(describe(text, HANDOFFS), "Files of a `b/<c>`, e.g. skills.")

    def test_a_mark_before_a_lower_case_word_does_not_end_the_description(self):
        text = "# Handoffs\n\nWork that moves, e.g. an artifact\nof a run. More.\n"

        self.assertEqual(describe(text, HANDOFFS), "Work that moves, e.g. an artifact of a run.")

    def test_the_dot_of_an_abbreviation_does_not_end_the_description(self):
        for sentence in (
            "Files that move, e.g. `report`.",
            "Files that move (E.g. Reports).",
            "Files that move, i.e. Artifacts.",
            "Files that move (I.e. Artifacts).",
        ):
            with self.subTest(sentence):
                text = f"# Handoffs\n\n{sentence} More.\n"

                self.assertEqual(describe(text, HANDOFFS), sentence)

    def test_a_word_that_ends_like_an_abbreviation_ends_the_description(self):
        for sentence in ("Files of Cafe.g.", "Files of Mari.e."):
            with self.subTest(sentence):
                text = f"# Handoffs\n\n{sentence} More.\n"

                self.assertEqual(describe(text, HANDOFFS), sentence)

    def test_a_page_with_no_paragraph_under_its_title_is_refused(self):
        blocks = [
            "| Key | What |\n|---|---|",
            "## Rules",
            "- one",
            "* one",
            "+ one",
            "1. one",
            "> quoted",
            "```\ncode\n```",
            "~~~\ncode\n~~~",
            "![a picture](a.png)",
            "<div>text</div>",
            "",
        ]
        for block in blocks:
            refusal = self.assertRaisesRegex(DocsError, "Handoffs.md has no paragraph")
            with self.subTest(block=block), refusal:
                describe(f"# Handoffs\n\n{block}\n", HANDOFFS)

    def test_the_sections_of_llms_txt_are_those_of_the_sidebar(self):
        sections = llms_sections([HOME, HANDOFFS], ["Start.", "Cases."])

        self.assertEqual(
            list(sections.items()),
            [
                ("Docs", [{"index.md": "Start."}]),
                ("Features", [{"features/handoffs.md": "Cases."}]),
            ],
        )


class ConvertTests(unittest.TestCase):
    def convert(self, text, page=HANDOFFS):
        return convert(text, page, [HOME, HANDOFFS])

    def test_a_link_to_a_page_becomes_a_link_to_its_file(self):
        text, anchors = self.convert("[a](Overview) [[Start|Overview]] [b](Handoffs)")

        self.assertEqual(text, "[a](../index.md) [Start](../index.md) [b](handoffs.md)")
        self.assertEqual(anchors, [])

    def test_links_to_headings_are_reported(self):
        text, anchors = self.convert("[a](Overview#top) [b](#rules)")

        self.assertEqual(text, "[a](../index.md#top) [b](#rules)")
        self.assertEqual(
            anchors, [Anchor(HANDOFFS, HOME, "top"), Anchor(HANDOFFS, HANDOFFS, "rules")]
        )

    def test_outside_links_and_code_are_left_alone(self):
        source = "[a](https://example.test/x) `[[ -n x ]]`\n\n```bash\n[b](nowhere)\n```\n"

        text, _ = self.convert(source)

        self.assertEqual(text, source)

    def test_the_logo_of_the_repository_becomes_the_logo_of_the_site(self):
        text, _ = self.convert(f"# ![Atlas]({LOGO_URL})", HOME)

        self.assertEqual(text, "# ![Atlas](logo.svg){ .atlas-logo }")

    def test_a_link_to_a_page_outside_the_sidebar_is_refused(self):
        with self.assertRaisesRegex(DocsError, "not a page of the sidebar"):
            self.convert("[a](Home)")

    def test_a_link_with_a_title_is_refused(self):
        with self.assertRaisesRegex(DocsError, "more than its address"):
            self.convert('[a](Overview "The start")')


if __name__ == "__main__":
    unittest.main()
