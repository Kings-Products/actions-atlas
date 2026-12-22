import unittest

from actions_atlas.render._names import dom_id, group_actions, split_key


class SplitKeyTests(unittest.TestCase):
    def test_a_nested_key_splits_into_folder_prefix_and_short_name(self):
        self.assertEqual(split_key("git/tags/create", "site"), ("git/tags/", "create"))

    def test_a_top_level_key_has_no_prefix(self):
        self.assertEqual(split_key("build", "site"), ("", "build"))

    def test_the_root_action_is_named_after_the_site(self):
        self.assertEqual(split_key(".", "my-repo"), ("", "my-repo"))


class GroupActionsTests(unittest.TestCase):
    def test_keys_are_grouped_by_their_full_folder(self):
        folders, top_level = group_actions(["z", "a/b/c", "a/d", "a/b/e", "."])

        self.assertEqual(folders, {"a/": ["a/d"], "a/b/": ["a/b/c", "a/b/e"]})
        self.assertEqual(top_level, [".", "z"])


class DomIdTests(unittest.TestCase):
    def test_parts_are_joined_with_dashes(self):
        self.assertEqual(dom_id("w", "input", "tag-prefix"), "w-input-tag-prefix")

    def test_characters_that_are_unsafe_in_an_id_are_replaced(self):
        self.assertEqual(dom_id("w", 'a b"<c>'), "w-a_b_c_")


if __name__ == "__main__":
    unittest.main()
