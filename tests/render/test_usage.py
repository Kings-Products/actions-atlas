import re
import textwrap
import unittest

from actions_atlas._yaml import load_yaml
from actions_atlas.render._usage import (
    LineGroup,
    code_block,
    highlight_line,
    job_id_of,
    permission_tags,
    permission_union,
)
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
        group = LineGroup("  with:", [["    r: 1"]], [["    # o: 2"]])

        block = code_block("x", "T", ["- uses: a"], group)

        self.assertEqual(block.hidden_count, 0)
        self.assertNotIn("hidden", block.html)

    def test_many_optional_entries_are_folded_behind_a_toggle(self):
        optional = [[f"    # o{i}:"] for i in range(9)]
        group = LineGroup("  with:", [["    r: 1"]], optional)

        block = code_block("x", "T", ["- uses: a"], group)

        self.assertEqual(block.hidden_count, 9)
        self.assertIn('<span class="opt" hidden>', block.html)

    def test_a_block_scalar_counts_as_one_optional_entry(self):
        optional = [["    # o: |", "    #   one", "    #   two"]] + [
            [f"    # o{i}:"] for i in range(8)
        ]

        block = code_block("x", "T", [], LineGroup("  with:", (), optional))

        self.assertEqual(block.hidden_count, 9)

    def test_optional_entries_of_all_groups_count_toward_the_fold(self):
        first = LineGroup("    with:", (), [[f"      # a{i}:"] for i in range(5)])
        second = LineGroup("    secrets:", (), [[f"      # s{i}:"] for i in range(5)])

        block = code_block("x", "T", [], first, second)

        self.assertEqual(block.hidden_count, 10)

    def test_lines_are_separated_by_newlines_without_a_trailing_one(self):
        block = code_block("x", "T", ["a: 1", "b: 2"])

        self.assertNotIn("\n</", str(block.html))
        self.assertEqual(str(block.html).count("\n"), 1)

    def test_the_header_is_commented_out_when_nothing_below_it_is_active(self):
        group = LineGroup("  with:", (), [["    # o: 1"]])

        block = code_block("x", "T", ["- uses: a"], group)

        self.assertEqual(str(block.html).count("with:"), 1)
        self.assertIn("  # with:", re.sub(r"<[^>]+>", "", str(block.html)))

    def test_the_header_stays_active_when_an_entry_is_required(self):
        group = LineGroup("  with:", [["    r: 1"]], [["    # o: 1"]])

        block = code_block("x", "T", ["- uses: a"], group)

        self.assertNotIn("# with:", block.html)

    def test_a_group_with_no_entries_leaves_no_header(self):
        block = code_block("x", "T", ["- uses: a"], LineGroup("  with:"))

        self.assertNotIn("with", block.html)


class UsageSnippetTests(SiteCase):
    def snippet(self, page: str, **options) -> str:
        site = self.build(
            {
                "actions/build/action.yml": "name: b\nruns: {using: composite, steps: []}\n"
                "inputs: {a: {required: true, type: boolean}, b: {default: x}, c: {}, d: {required: true}, n: {required: true, type: number}}\n",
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
        self.assertIn("n: 0  # required", text)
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


class SnippetValidityTests(SiteCase):
    INPUTS = r"""
        inputs:
          plain: {default: fast}
          version: {default: "3.10"}
          switch: {default: false}
          count: {default: 3}
          flag-text: {default: "true"}
          empty: {default: ""}
          script:
            default: |
              echo one
                echo two
          lead:
            default: "\nfoo\nbar"
          trailing:
            default: "a\nb\n\n"
          expr: {default: "${{ github.token }}"}
          nothing: {}
          needed: {required: true}
          needed-default: {required: true, default: main}
          needed-switch: {required: true, type: boolean}
        """

    def action_text(self, extra: str = "", **options) -> str:
        files = {
            "actions/x/action.yml": "name: x\nruns: {using: composite, steps: []}\n"
            + textwrap.dedent(self.INPUTS)
            + extra
        }
        return read_page(self.build(files, **options), "actions/x.html").find("code")[0].text

    def parsed(self, text: str, uncomment: bool) -> dict:
        lines = text.splitlines()
        if uncomment:
            lines = [re.sub(r"^(\s*)# ?", r"\1", line) for line in lines]
        return load_yaml("\n".join(lines) + "\n")[0]

    def test_the_default_snippet_holds_only_the_required_inputs_with_their_values(self):
        step = self.parsed(self.action_text(), uncomment=False)

        self.assertEqual(
            step["with"], {"needed": "", "needed-default": "main", "needed-switch": False}
        )

    def test_uncommenting_every_optional_line_gives_the_default_of_each_input(self):
        step = self.parsed(self.action_text(), uncomment=True)

        self.assertEqual(
            step["with"],
            {
                "plain": "fast",
                "version": "3.10",
                "switch": False,
                "count": 3,
                "flag-text": "true",
                "empty": "",
                "script": "echo one\n  echo two\n",
                "lead": "\nfoo\nbar",
                "trailing": "a\nb\n\n",
                "expr": "${{ github.token }}",
                "nothing": None,
                "needed": "",
                "needed-default": "main",
                "needed-switch": False,
            },
        )

    def test_a_required_input_with_a_default_shows_the_default(self):
        self.assertIn("needed-default: main  # required", self.action_text())

    def test_a_version_default_stays_a_string_in_the_comment(self):
        self.assertIn("# version: '3.10'", self.action_text())

    def test_a_multiline_default_is_a_commented_block(self):
        text = self.action_text()

        self.assertIn("# script: |\n    #   echo one\n    #     echo two", text)

    def test_the_with_header_is_commented_when_every_input_is_optional(self):
        files = {
            "actions/x/action.yml": "name: x\nruns: {using: composite, steps: []}\ninputs: {a: {default: 1}}\n"
        }

        text = read_page(self.build(files), "actions/x.html").find("code")[0].text

        self.assertIn("  # with:", text)
        self.assertEqual(self.parsed(text, uncomment=False), {"uses": "acme/tools/actions/x@main"})

    def test_a_required_text_of_false_is_not_required(self):
        files = {
            "actions/x/action.yml": "name: x\nruns: {using: composite, steps: []}\ninputs: {a: {required: 'false', default: 1}}\n"
        }

        text = read_page(self.build(files), "actions/x.html").find("code")[0].text

        self.assertIn("# a: 1", text)
        self.assertNotIn("# required", text)

    def test_a_required_text_of_true_is_required(self):
        files = {
            "actions/x/action.yml": "name: x\nruns: {using: composite, steps: []}\ninputs: {a: {required: 'TRUE'}}\n"
        }

        text = read_page(self.build(files), "actions/x.html").find("code")[0].text

        self.assertIn('a: ""  # required', text)


class WorkflowSnippetTests(SiteCase):
    def snippet(self, workflow: str, repository: str | None = "acme/tools", name="ci.yml") -> str:
        files = {f".github/workflows/{name}": textwrap.dedent(workflow)}
        key = name.rsplit(".", 1)[0]
        site = self.build(files, repository=repository)
        return read_page(site, f"workflows/{key}.html").find("code")[0].text

    def job(self, text: str) -> dict:
        return next(iter(load_yaml(text + "\n")["jobs"].values()))

    def test_a_workflow_that_grants_write_all_asks_the_caller_for_write_all(self):
        text = self.snippet("on: workflow_call\npermissions: write-all\njobs: {j: {runs-on: x}}\n")

        self.assertEqual(self.job(text)["permissions"], "write-all")

    def test_a_workflow_that_grants_read_all_asks_the_caller_for_read_all(self):
        text = self.snippet("on: workflow_call\npermissions: read-all\njobs: {j: {runs-on: x}}\n")

        self.assertEqual(self.job(text)["permissions"], "read-all")

    def test_empty_permissions_are_kept_as_an_empty_mapping(self):
        text = self.snippet("on: workflow_call\npermissions: {}\njobs: {j: {runs-on: x}}\n")

        self.assertEqual(self.job(text)["permissions"], {})

    def test_a_job_that_asks_for_write_all_wins_over_a_readable_workflow(self):
        text = self.snippet(
            "on: workflow_call\npermissions: {contents: read}\n"
            "jobs: {j: {runs-on: x, permissions: write-all}}\n"
        )

        self.assertEqual(self.job(text)["permissions"], "write-all")

    def test_read_all_with_a_job_that_writes_lists_every_scope(self):
        text = self.snippet(
            "on: workflow_call\npermissions: read-all\n"
            "jobs: {j: {runs-on: x, permissions: {issues: write}}}\n"
        )

        permissions = self.job(text)["permissions"]
        self.assertEqual(permissions["issues"], "write")
        self.assertEqual(permissions["contents"], "read")
        self.assertNotIn("id-token", permissions)

    def test_a_workflow_with_no_permissions_adds_no_line(self):
        text = self.snippet("on: workflow_call\njobs: {j: {runs-on: x}}\n")

        self.assertNotIn("permissions", text)

    def test_the_job_id_is_valid_for_a_file_name_with_dots(self):
        text = self.snippet("on: workflow_call\njobs: {j: {runs-on: x}}\n", name="ci.release.yml")

        self.assertIn("  ci-release:", text)

    def test_the_secrets_header_is_commented_when_every_secret_is_optional(self):
        text = self.snippet("on: {workflow_call: {secrets: {tok: {}}}}\njobs: {j: {runs-on: x}}\n")

        self.assertIn("    # secrets:", text)
        self.assertNotIn("secrets", self.job(text))

    def test_uncommenting_the_secrets_gives_the_reference_of_each(self):
        text = self.snippet(
            "on: {workflow_call: {secrets: {tok: {}, req: {required: true}}}}\n"
            "jobs: {j: {runs-on: x}}\n"
        )

        lines = [re.sub(r"^(\s*)# ?", r"\1", line) for line in text.splitlines()]
        job = self.job("\n".join(lines))
        self.assertEqual(job["secrets"], {"tok": "${{ secrets.TOK }}", "req": "${{ secrets.REQ }}"})


class PermissionUnionTests(SiteCase):
    def union(self, text: str):
        return permission_union(self.workflow(text))

    def test_the_highest_level_of_each_scope_wins(self):
        union = self.union(
            "on: push\npermissions: {contents: read}\n"
            "jobs: {j: {runs-on: x, permissions: {contents: write, issues: read}}}\n"
        )

        self.assertEqual(union, {"contents": "write", "issues": "read"})

    def test_nothing_declared_is_none(self):
        self.assertIsNone(self.union("on: push\njobs: {j: {runs-on: x}}\n"))

    def test_a_level_that_is_not_text_is_ignored(self):
        union = self.union("on: push\npermissions: {contents: [read]}\njobs: {j: {runs-on: x}}\n")

        self.assertEqual(union, {})

    def test_tags_name_a_keyword_a_pair_or_an_empty_mapping(self):
        self.assertEqual(permission_tags("read-all"), ("read-all",))
        self.assertEqual(permission_tags({"issues": "write"}), ("issues: write",))
        self.assertEqual(permission_tags({}), ("none ({})",))
        self.assertEqual(permission_tags(None), ())


class JobIdTests(unittest.TestCase):
    def test_dots_become_dashes(self):
        self.assertEqual(job_id_of("ci.release"), "ci-release")

    def test_an_id_that_starts_with_a_digit_gets_an_underscore(self):
        self.assertEqual(job_id_of("1-build"), "_1-build")

    def test_a_key_with_no_usable_character_becomes_call(self):
        self.assertEqual(job_id_of("..."), "call")

    def test_a_valid_id_is_kept(self):
        self.assertEqual(job_id_of("build_and-test"), "build_and-test")


class ReferenceTests(SiteCase):
    def test_a_root_action_without_a_repository_is_referenced_as_dot_slash(self):
        files = {"action.yml": "name: r\nruns: {using: composite, steps: []}\n"}

        site = self.build(files, repository=None)

        text = read_page(site, "actions/repository-root.html").find("code")[0].text
        self.assertIn("- uses: ./\n", text + "\n")


if __name__ == "__main__":
    unittest.main()
