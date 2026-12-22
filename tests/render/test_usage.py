import unittest

from actions_atlas.render._usage import code_block, highlight_line
from render.support import SiteCase, read_page


class HighlightLineTests(unittest.TestCase):
    def test_a_key_and_a_trailing_comment_get_their_own_spans(self):
        html = highlight_line("  version: 1  # required")

        self.assertIn('<span class="tk">version</span>', html)
        self.assertIn('<span class="tc"> # required</span>', html)

    def test_a_comment_line_is_one_comment_span(self):
        self.assertIn('<span class="tc"># name: x</span>', highlight_line("# name: x"))

    def test_markup_in_a_value_is_escaped(self):
        self.assertIn("&lt;b&gt;", highlight_line("name: <b>"))


class CodeBlockTests(unittest.TestCase):
    def test_few_optional_lines_stay_visible(self):
        block = code_block("x", "T", ["- uses: a"], "  with:", ["    r: 1"], ["    # o: 2"])

        self.assertEqual(block.hidden_count, 0)
        self.assertNotIn("hidden", block.html)

    def test_many_optional_lines_are_folded_behind_a_toggle(self):
        optional = [f"    # o{i}:" for i in range(9)]

        block = code_block("x", "T", ["- uses: a"], "  with:", ["    r: 1"], optional)

        self.assertEqual(block.hidden_count, 9)
        self.assertIn('<span class="opt" hidden>', block.html)

    def test_lines_are_separated_by_newlines_without_a_trailing_one(self):
        block = code_block("x", "T", ["a: 1", "b: 2"])

        self.assertNotIn("\n</", str(block.html))
        self.assertEqual(str(block.html).count("\n"), 1)

    def test_optional_lines_get_their_own_with_header_when_nothing_is_required(self):
        block = code_block("x", "T", ["- uses: a"], "  with:", [], ["    # o: 1"])

        self.assertIn("with", block.html)


class UsageSnippetTests(SiteCase):
    def snippet(self, page: str, **options) -> str:
        site = self.build(
            {
                "actions/build/action.yml": "name: b\nruns: {using: composite, steps: []}\n"
                "inputs: {a: {required: true, type: boolean}, b: {default: x}, c: {}, d: {required: true}}\n",
                ".github/workflows/ci.yml": "on:\n  workflow_call:\n    secrets: {tok: {required: true}, opt: {}}\n"
                "permissions: {contents: read}\njobs:\n  j: {runs-on: ubuntu-latest, steps: []}\n",
            },
            **options,
        )
        code = read_page(site, page).find("code")[0]
        return code.text

    def test_an_action_is_referenced_by_repository_source_folder_and_ref(self):
        text = self.snippet("actions/build.html", ref="v3")

        self.assertIn("- uses: acme/tools/actions/build@v3", text)

    def test_required_inputs_are_filled_with_a_zero_value_of_their_type(self):
        text = self.snippet("actions/build.html")

        self.assertIn("a: false  # required", text)
        self.assertIn('d: ""  # required', text)

    def test_optional_inputs_are_commented_with_their_default(self):
        text = self.snippet("actions/build.html")

        self.assertIn("# b: x", text)
        self.assertIn("# c:", text)

    def test_a_workflow_is_referenced_by_its_file_path(self):
        text = self.snippet("workflows/ci.html", ref="v3")

        self.assertIn("uses: acme/tools/.github/workflows/ci.yml@v3", text)

    def test_workflow_secrets_and_permissions_are_part_of_the_snippet(self):
        text = self.snippet("workflows/ci.html")

        self.assertIn("tok: ${{ secrets.TOK }}  # required", text)
        self.assertIn("# opt: ${{ secrets.OPT }}", text)
        self.assertIn("contents: read", text)

    def test_without_a_repository_the_reference_is_local(self):
        site = self.build(
            {"actions/build/action.yml": "name: b\nruns: {using: composite, steps: []}\n"},
            repository=None,
        )

        text = read_page(site, "actions/build.html").find("code")[0].text

        self.assertIn("- uses: ./actions/build", text)
        self.assertNotIn("@", text)


if __name__ == "__main__":
    unittest.main()
