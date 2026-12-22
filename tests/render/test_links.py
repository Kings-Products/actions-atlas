import unittest

from actions_atlas.render._links import PageIndex, PageLinks


class PageIndexTests(unittest.TestCase):
    def test_actions_and_workflows_get_pages_in_their_own_folders(self):
        pages = PageIndex(["build", "git/tag"], ["ci"])

        self.assertEqual(pages.action("git/tag"), "actions/git/tag.html")
        self.assertEqual(pages.workflow("ci"), "workflows/ci.html")

    def test_the_root_action_gets_a_page_name_that_is_not_a_path_segment(self):
        pages = PageIndex(["."], [])

        self.assertEqual(pages.action("."), "actions/repository-root.html")

    def test_the_root_action_page_never_collides_with_another_action(self):
        pages = PageIndex([".", "repository-root"], [])

        self.assertNotEqual(pages.action("."), pages.action("repository-root"))


class PageLinksTests(unittest.TestCase):
    def setUp(self):
        self.pages = PageIndex(["git/tag"], ["ci"])

    def test_links_are_relative_to_the_page_they_are_written_in(self):
        links = PageLinks(self.pages, "actions/git/tag.html")

        self.assertEqual(links.workflow("ci"), "../../workflows/ci.html")
        self.assertEqual(links.index(), "../../index.html")
        self.assertEqual(links.asset("site.css"), "../../assets/site.css")

    def test_a_link_from_the_catalog_has_no_parent_segments(self):
        links = PageLinks(self.pages, "index.html")

        self.assertEqual(links.action("git/tag"), "actions/git/tag.html")

    def test_a_base_url_makes_every_link_absolute(self):
        links = PageLinks(self.pages, "workflows/ci.html", "https://host.test/docs/")

        self.assertEqual(links.index(), "https://host.test/docs/index.html")

    def test_unsafe_characters_in_a_page_path_are_percent_encoded(self):
        links = PageLinks(PageIndex(["a b#c"], []), "index.html")

        self.assertEqual(links.action("a b#c"), "actions/a%20b%23c.html")


if __name__ == "__main__":
    unittest.main()
