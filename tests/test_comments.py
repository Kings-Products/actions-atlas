import textwrap
import unittest

from actions_atlas._comments import leading_comment


def comment(text: str) -> str | None:
    return leading_comment(textwrap.dedent(text).lstrip("\n"))


class LeadingCommentTests(unittest.TestCase):
    def test_the_block_before_the_first_key_is_the_description(self):
        text = """
            # Builds the thing.
            # On two lines.
            #
            # Second paragraph.

            name: w
            on: push
            """

        self.assertEqual(comment(text), "Builds the thing. On two lines.\n\nSecond paragraph.")

    def test_the_block_right_after_a_leading_name_is_the_description(self):
        text = "name: w\n\n# Described here.\n\non: push\n"

        self.assertEqual(comment(text), "Described here.")

    def test_the_block_before_the_first_key_wins_over_the_one_after_name(self):
        text = "# First.\nname: w\n# Second.\non: push\n"

        self.assertEqual(comment(text), "First.")

    def test_comments_further_down_are_not_a_description(self):
        self.assertIsNone(comment("on: push\n# not a description\njobs: {}\n"))

    def test_a_file_without_comments_has_no_description(self):
        self.assertIsNone(comment("on: push\n"))

    def test_a_document_start_marker_does_not_end_the_block(self):
        self.assertEqual(comment("# Described.\n---\non: push\n"), "Described.")

    def test_a_file_made_only_of_comments_is_read_to_the_end(self):
        self.assertEqual(comment("# Only this.\n"), "Only this.")

    def test_licence_headers_are_not_descriptions(self):
        text = """
            # Copyright 2024 Someone. Licensed under the Apache License.
            #
            # Real description.
            on: push
            """

        self.assertEqual(comment(text), "Real description.")

    def test_tool_directives_are_dropped(self):
        text = "# yaml-language-server: $schema=x\n# Real description.\non: push\n"

        self.assertEqual(comment(text), "Real description.")

    def test_separator_lines_split_paragraphs(self):
        text = "# One.\n# ----------\n# Two.\non: push\n"

        self.assertEqual(comment(text), "One.\n\nTwo.")


if __name__ == "__main__":
    unittest.main()
