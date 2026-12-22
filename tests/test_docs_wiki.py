import unittest

from docs import DocsError
from docs.wiki import LOGO_URL, Anchor, Page, convert, navigation, read_sidebar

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
