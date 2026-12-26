import unittest

from actions_atlas.render._links import PageIndex, PageLinks


class PageIndexTests(unittest.TestCase):
    def test_a_page_never_takes_the_folder_of_a_markdown_copy(self):
        pages = PageIndex(["a", "a.md/b"], [], markdown=True)

        files = [pages.action("a"), pages.action("a.md/b")]
        self.assertNotIn("actions/a.md/b.html", files)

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

    def test_the_page_that_has_no_collision_keeps_its_plain_path(self):
        pages = PageIndex([".", "repository-root"], [])

        self.assertEqual(pages.action("repository-root"), "actions/repository-root.html")

    def test_keys_that_differ_only_by_case_get_different_files_ignoring_case(self):
        pages = PageIndex(["Build", "build"], ["CI", "ci"])

        files = [pages.action("Build"), pages.action("build"), pages.workflow("CI")]
        files.append(pages.workflow("ci"))
        self.assertEqual(len({path.casefold() for path in files}), 4)

    def test_keys_that_differ_only_by_unicode_normalisation_get_different_files(self):
        composed, decomposed = "caf\u00e9", "cafe\u0301"

        pages = PageIndex([composed, decomposed], [])

        self.assertNotEqual(pages.action(composed), pages.action(decomposed))

    def test_slash_underscore_and_hidden_folder_keys_all_keep_their_own_path(self):
        keys = ["a/b", "a_b", ".github/actions/a", "a"]

        pages = PageIndex(keys, [])

        self.assertEqual(
            [pages.action(key) for key in keys],
            [
                "actions/a/b.html",
                "actions/a_b.html",
                "actions/.github/actions/a.html",
                "actions/a.html",
            ],
        )

    def test_a_key_whose_page_is_a_folder_of_another_page_gets_a_free_path(self):
        pages = PageIndex(["a", "a.html/b"], [])

        file_path, nested = pages.action("a"), pages.action("a.html/b")
        self.assertFalse(nested.startswith(f"{file_path}/"))
        self.assertEqual(file_path, "actions/a.html")

    def test_a_suffixed_path_never_takes_the_path_of_another_key(self):
        pages = PageIndex(["Build", "build", "build-2"], [])

        self.assertEqual(pages.action("build-2"), "actions/build-2.html")
        self.assertEqual(
            len({pages.action(key).casefold() for key in ("Build", "build", "build-2")}), 3
        )

    def test_the_result_does_not_depend_on_the_order_of_the_keys(self):
        first = PageIndex(["a", "A", "b"], [])
        second = PageIndex(["b", "A", "a"], [])

        self.assertEqual(
            [first.action(key) for key in "aAb"], [second.action(key) for key in "aAb"]
        )

    def test_an_action_and_a_workflow_of_the_same_name_live_in_different_folders(self):
        pages = PageIndex(["ci"], ["ci"])

        self.assertNotEqual(pages.action("ci"), pages.workflow("ci"))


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
