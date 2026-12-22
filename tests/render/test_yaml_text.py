import unittest

from actions_atlas._yaml import load_yaml
from actions_atlas.render._yaml_text import entry_lines


def uncomment(lines: list[str]) -> str:
    return "\n".join(line.replace("# ", "", 1).replace("#", "", 1) for line in lines)


class PlainValueTests(unittest.TestCase):
    def test_text_that_reads_back_unchanged_stays_plain(self):
        self.assertEqual(entry_lines("name", "fast", 4), ["    name: fast"])

    def test_a_version_that_looks_like_a_number_is_quoted(self):
        self.assertEqual(entry_lines("python", "3.10", 2), ["  python: '3.10'"])

    def test_text_that_looks_like_a_boolean_or_null_is_quoted(self):
        self.assertEqual(entry_lines("a", "true", 0), ["a: 'true'"])
        self.assertEqual(entry_lines("a", "null", 0), ["a: 'null'"])

    def test_an_empty_string_is_two_quotes(self):
        self.assertEqual(entry_lines("a", "", 0), ['a: ""'])

    def test_a_single_quote_inside_quoted_text_is_doubled(self):
        self.assertEqual(entry_lines("a", "it's: 1", 0), ["a: 'it''s: 1'"])

    def test_text_a_single_quoted_scalar_cannot_hold_uses_double_quotes(self):
        self.assertEqual(entry_lines("a", "x\ty\x01", 0), ['a: "x\\ty\\u0001"'])

    def test_text_with_a_comment_marker_is_quoted(self):
        self.assertEqual(entry_lines("a", "x #y", 0), ["a: 'x #y'"])

    def test_an_expression_stays_plain(self):
        self.assertEqual(
            entry_lines("token", "${{ github.token }}", 0), ["token: ${{ github.token }}"]
        )

    def test_booleans_numbers_and_null_are_written_as_yaml_scalars(self):
        self.assertEqual(entry_lines("a", False, 0), ["a: false"])
        self.assertEqual(entry_lines("a", 3, 0), ["a: 3"])
        self.assertEqual(entry_lines("a", 1.5, 0), ["a: 1.5"])
        self.assertEqual(entry_lines("a", None, 0), ["a: null"])

    def test_a_list_or_mapping_is_written_in_flow_style(self):
        self.assertEqual(entry_lines("a", ["x", 1], 0), ['a: ["x", 1]'])
        self.assertEqual(entry_lines("a", {"k": "v"}, 0), ['a: {"k": "v"}'])

    def test_a_key_that_needs_quotes_is_quoted(self):
        self.assertEqual(entry_lines("a: b", "x", 0), ["'a: b': x"])


class NoteAndCommentTests(unittest.TestCase):
    def test_a_note_follows_the_value_as_a_comment(self):
        self.assertEqual(entry_lines("a", "x", 0, note="required"), ["a: x  # required"])

    def test_a_commented_entry_puts_the_marker_after_the_indent(self):
        self.assertEqual(entry_lines("a", "x", 4, commented=True), ["    # a: x"])


class BlockScalarTests(unittest.TestCase):
    def read(self, lines: list[str], name: str = "a"):
        return load_yaml("\n".join(lines) + "\n")[name]

    def test_multiline_text_becomes_a_literal_block(self):
        lines = entry_lines("a", "one\ntwo", 0)

        self.assertEqual(lines, ["a: |-", "  one", "  two"])
        self.assertEqual(self.read(lines), "one\ntwo")

    def test_a_single_final_newline_is_kept_by_the_default_chomping(self):
        lines = entry_lines("a", "one\ntwo\n", 0)

        self.assertEqual(lines[0], "a: |")
        self.assertEqual(self.read(lines), "one\ntwo\n")

    def test_several_final_newlines_are_kept(self):
        lines = entry_lines("a", "one\n\n\n", 0)

        self.assertEqual(lines[0], "a: |+")
        self.assertEqual(self.read(lines), "one\n\n\n")

    def test_a_first_line_that_starts_with_spaces_gets_an_indentation_indicator(self):
        lines = entry_lines("a", "  indented\nplain", 0)

        self.assertEqual(self.read(lines), "  indented\nplain")

    def test_a_leading_newline_is_kept(self):
        lines = entry_lines("a", "\nfoo\nbar", 0)

        self.assertEqual(self.read(lines), "\nfoo\nbar")

    def test_blank_lines_inside_the_text_are_kept(self):
        lines = entry_lines("a", "one\n\ntwo", 0)

        self.assertEqual(self.read(lines), "one\n\ntwo")

    def test_a_commented_block_reads_back_once_the_markers_are_removed(self):
        lines = entry_lines("a", "one\n\ntwo\n", 2, commented=True)

        self.assertEqual(load_yaml(uncomment(lines) + "\n")["a"], "one\n\ntwo\n")

    def test_a_block_with_a_note_keeps_the_note_on_the_header(self):
        lines = entry_lines("a", "one\ntwo", 0, note="required")

        self.assertEqual(lines[0], "a: |-  # required")
        self.assertEqual(self.read(lines), "one\ntwo")

    def test_text_that_is_only_newlines_is_a_quoted_string(self):
        self.assertEqual(entry_lines("a", "\n\n", 0), ['a: "\\n\\n"'])

    def test_text_with_a_control_character_is_a_quoted_string(self):
        lines = entry_lines("a", "one\x01\ntwo", 0)

        self.assertEqual(self.read(lines), "one\x01\ntwo")


if __name__ == "__main__":
    unittest.main()
