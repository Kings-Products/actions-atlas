import unittest

from markupsafe import Markup

from actions_atlas.render._links import PageIndex, PageLinks
from actions_atlas.render._text import Prose, as_list, is_required, mapping, plural, show, text_of


class ValueReaderTests(unittest.TestCase):
    def test_mapping_ignores_values_that_are_not_mappings(self):
        self.assertEqual(mapping("text"), {})
        self.assertEqual(mapping({"a": 1}), {"a": 1})

    def test_as_list_wraps_a_scalar_and_keeps_a_list(self):
        self.assertEqual(as_list("a"), ["a"])
        self.assertEqual(as_list(["a", "b"]), ["a", "b"])
        self.assertEqual(as_list(None), [])

    def test_text_of_turns_scalars_into_text_and_drops_the_rest(self):
        self.assertEqual(text_of(12), "12")
        self.assertIsNone(text_of({"a": 1}))
        self.assertIsNone(text_of("  "))

    def test_show_writes_booleans_and_empty_values_as_yaml_does(self):
        self.assertEqual(show(True), "true")
        self.assertEqual(show(""), '""')

    def test_show_cuts_multiline_text_after_its_first_line(self):
        self.assertEqual(show("one\ntwo"), "one …")

    def test_show_skips_the_blank_lines_before_the_first_line_of_text(self):
        self.assertEqual(show("\n\nfoo\nbar"), "foo …")

    def test_show_keeps_text_of_only_spaces_visible(self):
        self.assertEqual(show("  "), '"  "')
        self.assertEqual(show("\n"), '"\\n"')

    def test_show_writes_a_list_or_mapping_as_flow_yaml(self):
        self.assertEqual(show(["a", 1]), '["a", 1]')
        self.assertEqual(show({"k": "v"}), '{"k": "v"}')

    def test_only_true_in_any_case_makes_a_parameter_required(self):
        self.assertTrue(is_required({"required": True}))
        self.assertTrue(is_required({"required": "TRUE"}))
        self.assertFalse(is_required({"required": "false"}))
        self.assertFalse(is_required({"required": False}))
        self.assertFalse(is_required({"required": 1}))
        self.assertFalse(is_required({}))

    def test_plural_uses_the_irregular_form_when_given(self):
        self.assertEqual(plural(1, "dependency", "dependencies"), "1 dependency")
        self.assertEqual(plural(2, "dependency", "dependencies"), "2 dependencies")
        self.assertEqual(plural(0, "input"), "0 inputs")


class ProseTests(unittest.TestCase):
    def setUp(self):
        self.pages = PageIndex(["git/tag-create", "build"], ["pr-check"])
        self.links = PageLinks(self.pages, "index.html")
        self.prose = Prose(self.pages, ["git/tag-create", "build", "pr-check"])

    def test_a_code_span_with_a_known_name_becomes_a_link(self):
        html = self.prose.inline("Run `build` first", self.links)

        self.assertIn('<a class="id" href="actions/build.html">build</a>', html)

    def test_a_code_span_with_an_unknown_name_stays_code(self):
        self.assertIn("<code>other</code>", self.prose.inline("See `other`", self.links))

    def test_a_bare_name_with_a_dash_or_slash_is_linked(self):
        html = self.prose.inline("Needs git/tag-create and pr-check", self.links)

        self.assertIn('href="actions/git/tag-create.html"', html)
        self.assertIn('href="workflows/pr-check.html"', html)

    def test_a_bare_name_without_dash_or_slash_stays_text(self):
        self.assertNotIn("<a", self.prose.inline("It will build the thing", self.links))

    def test_names_listed_as_plain_are_not_linked(self):
        html = self.prose.inline("Needs pr-check", self.links, plain=("pr-check",))

        self.assertNotIn("<a", html)

    def test_html_in_the_text_is_escaped(self):
        html = self.prose.inline("<script>alert(1)</script> `<b>`", self.links)

        self.assertNotIn("<script>", html)
        self.assertNotIn("<b>", html)

    def test_block_text_becomes_one_paragraph_per_blank_line(self):
        html = self.prose.block("one\nline\n\ntwo", self.links)

        self.assertEqual(html, Markup("<p>one line</p><p>two</p>"))

    def test_a_repository_without_linkable_names_renders_plain_text(self):
        prose = Prose(PageIndex([], []), [])

        self.assertEqual(prose.inline("a-b", self.links), Markup("a-b"))


if __name__ == "__main__":
    unittest.main()
