import unittest

from actions_atlas._names import (
    MAX_MATRIX_NAMES,
    OPAQUE,
    Matrix,
    make_opaque,
    readable,
    scope_names,
)
from actions_atlas.model import Workflow
from helpers import RepoCase

NAME = "b-${{ matrix.os }}-${{ matrix.arch }}"


def matrix(**keys) -> Matrix:
    return Matrix({"strategy": {"matrix": keys}})


class MatrixNamesTests(unittest.TestCase):
    def test_a_name_without_a_matrix_reference_is_kept(self):
        self.assertEqual(matrix(os=["a"]).names("plain"), ["plain"])

    def test_each_value_of_a_key_gives_a_name(self):
        self.assertEqual(matrix(os=["a", "b"]).names("x-${{ matrix.os }}"), ["x-a", "x-b"])

    def test_two_keys_give_every_combination_once(self):
        names = matrix(os=["a", "b"], arch=[1, 2]).names(NAME)

        self.assertCountEqual(names, ["b-a-1", "b-a-2", "b-b-1", "b-b-2"])

    def test_a_key_the_name_does_not_use_does_not_multiply_the_names(self):
        self.assertEqual(matrix(os=["a"], arch=[1, 2, 3]).names("${{ matrix.os }}"), ["a"])

    def test_an_include_key_in_capitals_is_the_key_in_lower_case(self):
        names = matrix(os=["a"], include=[{"OS": "z"}]).names("${{ matrix.os }}")

        self.assertCountEqual(names, ["a", "z"])

    def test_a_scalar_value_is_one_value(self):
        self.assertEqual(matrix(os="a").names("${{ matrix.os }}"), ["a"])

    def test_a_key_that_is_an_expression_leaves_the_name_as_written(self):
        name = "${{ matrix.os }}"

        self.assertEqual(matrix(os="${{ fromJson(needs.p.outputs.l) }}").names(name), [name])

    def test_a_key_that_is_an_expression_in_one_value_and_literal_in_the_next_is_unknown(self):
        name = "${{ matrix.os }}"

        self.assertEqual(matrix(os=["a", "${{ inputs.b }}"]).names(name), [name])

    def test_a_key_the_matrix_does_not_define_leaves_the_name_as_written(self):
        name = "${{ matrix.other }}"

        self.assertEqual(matrix(os=["a"]).names(name), [name])

    def test_more_combinations_than_the_limit_leave_the_name_as_written(self):
        values = list(range(MAX_MATRIX_NAMES + 1))
        name = "${{ matrix.n }}"

        self.assertEqual(matrix(n=values).names(name), [name])

    def test_an_include_row_that_takes_the_combinations_over_the_limit_leaves_the_name_as_written(
        self,
    ):
        values = list(range(MAX_MATRIX_NAMES))
        name = "${{ matrix.n }}"

        self.assertEqual(matrix(n=values, include=[{"n": "new"}]).names(name), [name])

    def test_the_limit_itself_is_read(self):
        values = list(range(MAX_MATRIX_NAMES))

        self.assertEqual(len(matrix(n=values).names("${{ matrix.n }}")), MAX_MATRIX_NAMES)

    def test_an_exclude_entry_removes_the_combinations_it_matches(self):
        names = matrix(os=["a", "b"], arch=[1, 2], exclude=[{"os": "a", "arch": 1}]).names(NAME)

        self.assertCountEqual(names, ["b-a-2", "b-b-1", "b-b-2"])

    def test_an_exclude_entry_that_is_an_expression_is_ignored(self):
        names = matrix(os=["a", "b"], exclude=[{"os": "${{ inputs.x }}"}]).names("${{ matrix.os }}")

        self.assertEqual(names, ["a", "b"])

    def test_an_exclude_that_is_not_a_list_is_ignored(self):
        self.assertEqual(matrix(os=["a"], exclude="x").names("${{ matrix.os }}"), ["a"])

    def test_a_matrix_whose_combinations_are_all_excluded_leaves_the_name_as_written(self):
        name = "${{ matrix.os }}"

        self.assertEqual(matrix(os=["a"], exclude=[{"os": "a"}]).names(name), [name])

    def test_an_exclude_entry_naming_a_key_the_name_does_not_use_leaves_the_name_as_written(self):
        name = "${{ matrix.os }}"

        names = matrix(os=["a"], arch=[1, 2], exclude=[{"os": "a", "arch": 1}]).names(name)

        self.assertEqual(names, [name])

    def test_an_include_row_adds_its_extra_keys_to_the_combinations_it_agrees_with(self):
        names = matrix(os=["a"], include=[{"os": "a", "arch": "x"}]).names(NAME)

        self.assertEqual(names, ["b-a-x"])

    def test_an_include_row_that_agrees_with_nothing_is_one_more_combination(self):
        names = matrix(os=["a"], arch=[1], include=[{"os": "z", "arch": 2}]).names(NAME)

        self.assertCountEqual(names, ["b-a-1", "b-z-2"])

    def test_an_include_only_matrix_has_one_combination_per_row(self):
        include = [{"os": "linux", "arch": "arm"}, {"os": "mac", "arch": "x64"}]

        names = matrix(include=include).names(NAME)

        self.assertEqual(names, ["b-linux-arm", "b-mac-x64"])

    def test_an_include_row_is_not_mixed_with_the_values_of_another_row(self):
        include = [{"os": "linux", "arch": "arm"}, {"os": "mac", "arch": "x64"}]

        self.assertNotIn("b-linux-x64", matrix(include=include).names(NAME))

    def test_an_include_row_may_name_a_key_the_name_does_not_use(self):
        names = matrix(os=["a", "b"], include=[{"os": "a", "extra": "x"}]).names(
            "${{ matrix.extra }}"
        )

        self.assertEqual(names, ["${{ matrix.extra }}"])

    def test_an_include_row_that_names_an_unused_key_extends_only_what_agrees(self):
        include = [{"arch": 1, "tag": "t"}]

        names = matrix(os=["a", "b"], arch=[1, 2], include=include).names("${{ matrix.tag }}")

        self.assertEqual(names, ["${{ matrix.tag }}"])

    def test_an_include_row_that_lacks_a_key_the_name_uses_still_leaves_the_other_names(self):
        names = matrix(os=["a", "b"], arch=[1], include=[{"os": "a", "extra": "e"}]).names(NAME)

        self.assertCountEqual(names, ["b-a-1", "b-b-1"])

    def test_an_include_row_adds_back_a_combination_that_exclude_removed(self):
        names = matrix(k=["a", "b"], exclude=[{"k": "a"}], include=[{"k": "a"}]).names(
            "${{ matrix.k }}"
        )

        self.assertEqual(names, ["b", "a"])

    def test_an_include_row_that_is_an_expression_leaves_the_name_as_written(self):
        name = "${{ matrix.k }}"

        self.assertEqual(matrix(k=["a"], include=[{"k": "${{ inputs.x }}"}]).names(name), [name])

    def test_an_include_row_with_an_expression_in_a_key_the_name_does_not_use_is_still_read(self):
        include = [
            {"runs-on": "ubuntu-latest", "arch": "amd64"},
            {"runs-on": "${{ vars.RUNNER }}", "arch": "arm64"},
        ]

        names = matrix(include=include).names("bundle-${{ matrix.arch }}")

        self.assertEqual(names, ["bundle-amd64", "bundle-arm64"])

    def test_an_include_row_with_an_expression_for_a_key_only_it_adds_leaves_the_name_as_written(
        self,
    ):
        name = "${{ matrix.extra }}"
        include = [{"k": "a", "extra": "${{ inputs.x }}"}]

        self.assertEqual(matrix(k=["a"], include=include).names(name), [name])

    def test_a_dynamic_value_for_a_key_only_a_separate_include_row_adds_leaves_the_name_as_written(
        self,
    ):
        name = "${{ matrix.extra }}"
        include = [{"extra": "${{ inputs.x }}"}]

        self.assertEqual(matrix(k=["a"], include=include).names(name), [name])

    def test_an_include_row_literal_after_a_dynamic_one_is_still_unknown(self):
        include = [{"k": "${{ inputs.x }}"}, {"k": "b"}]
        name = "${{ matrix.k }}"

        self.assertEqual(matrix(k=["a"], include=include).names(name), [name])

    def test_include_that_is_not_a_list_leaves_the_name_as_written(self):
        name = "${{ matrix.k }}"

        self.assertEqual(matrix(k=["a"], include="x").names(name), [name])

    def test_a_job_without_a_matrix_leaves_the_name_as_written(self):
        name = "${{ matrix.k }}"

        self.assertEqual(Matrix({}).names(name), [name])
        self.assertEqual(Matrix({"strategy": "x"}).names(name), [name])

    def test_keys_and_references_are_case_insensitive(self):
        self.assertEqual(matrix(OS=["a"]).names("${{ MATRIX.os }}"), ["a"])


class MatrixSharesTests(unittest.TestCase):
    def test_a_key_defined_by_the_same_text_is_shared(self):
        self.assertTrue(matrix(k=["a"]).shares("k", matrix(k=["a"])))

    def test_a_key_defined_by_different_text_is_not_shared(self):
        self.assertFalse(matrix(k=["a"]).shares("k", matrix(k=["b"])))

    def test_a_key_the_matrix_lacks_is_not_shared(self):
        self.assertFalse(matrix(k=["a"]).shares("j", matrix(k=["a"])))

    def test_the_same_dynamic_text_is_shared(self):
        dynamic = "${{ fromJson(needs.p.outputs.l) }}"

        self.assertTrue(matrix(k=dynamic).shares("k", matrix(k=dynamic)))

    def test_a_key_adjusted_differently_is_not_shared(self):
        self.assertFalse(matrix(k=["a"], exclude=[{"k": "a"}]).shares("k", matrix(k=["a"])))


class ScopeNamesTests(RepoCase):
    def scope(self, text: str, job: str, name: str) -> list[str]:
        workflow: Workflow = self.workflow(text)
        return scope_names(workflow, job, name)

    def test_a_name_is_read_through_the_matrix_of_its_own_job(self):
        text = (
            "on: push\njobs:\n  a:\n    runs-on: x\n    strategy:\n      matrix:\n        k: [p, q]\n"
            "    steps:\n      - run: x\n"
        )

        self.assertEqual(self.scope(text, "a", "n-${{ matrix.k }}"), ["n-p", "n-q"])

    def test_a_literal_job_env_value_is_filled_in(self):
        text = "on: push\nenv:\n  N: w\njobs:\n  a:\n    runs-on: x\n    env:\n      N: j\n    steps:\n      - run: x\n"

        self.assertEqual(self.scope(text, "a", "${{ env.n }}"), ["j"])

    def test_a_workflow_env_value_is_filled_in_when_the_job_has_none(self):
        text = "on: push\nenv:\n  N: w\njobs:\n  a:\n    runs-on: x\n    steps:\n      - run: x\n"

        self.assertEqual(self.scope(text, "a", "${{ env.N }}"), ["w"])

    def test_an_env_value_that_is_an_expression_is_left_as_written(self):
        text = "on: push\nenv:\n  N: ${{ github.sha }}\njobs:\n  a:\n    runs-on: x\n    steps:\n      - run: x\n"

        self.assertEqual(self.scope(text, "a", "${{ env.N }}"), ["${{ env.N }}"])

    def test_a_job_env_value_that_is_an_expression_hides_the_workflows_value(self):
        text = (
            "on: push\nenv:\n  N: w\njobs:\n  a:\n    runs-on: x\n    env:\n"
            "      N: ${{ github.ref_name }}\n    steps:\n      - run: x\n"
        )

        self.assertEqual(self.scope(text, "a", "${{ env.N }}"), ["${{ env.N }}"])

    def test_a_job_that_writes_to_github_env_keeps_its_env_names_as_written(self):
        text = (
            "on: push\nenv:\n  N: w\njobs:\n  a:\n    runs-on: x\n    steps:\n"
            "      - run: echo N=other >> $GITHUB_ENV\n"
        )

        self.assertEqual(self.scope(text, "a", "${{ env.N }}"), ["${{ env.N }}"])

    def test_a_name_followed_through_a_job_output_is_read_through_the_matrix(self):
        text = (
            "on: push\njobs:\n  a:\n    runs-on: x\n    outputs:\n      n: v-${{ matrix.k }}\n"
            "    strategy:\n      matrix:\n        k: [p]\n    steps:\n      - run: x\n"
            "  b:\n    runs-on: x\n    needs: a\n    steps:\n      - run: x\n"
        )

        self.assertEqual(self.scope(text, "a", "${{ needs.a.outputs.n }}"), ["v-p"])

    def test_an_unknown_job_leaves_the_name_as_written(self):
        text = "on: push\njobs:\n  a:\n    runs-on: x\n    steps:\n      - run: x\n"

        self.assertEqual(self.scope(text, "zz", "${{ matrix.k }}"), ["${{ matrix.k }}"])


if __name__ == "__main__":
    unittest.main()


class MakeOpaqueTests(unittest.TestCase):
    def test_an_expression_about_the_jobs_of_the_workflow_is_marked(self):
        for text in (
            "${{ matrix.k }}",
            "${{ needs.a.outputs.b }}",
            "${{ env.N }}",
            "${{ steps.s.outputs.o }}",
        ):
            with self.subTest(text=text):
                self.assertEqual(make_opaque(f"x-{text}"), "x-${{" + OPAQUE + text[3:])

    def test_the_inputs_and_the_context_of_the_run_are_left_alone(self):
        text = "${{ inputs.n }}-${{ vars.V }}-${{ github.sha }}"

        self.assertEqual(make_opaque(text), text)

    def test_a_marked_expression_is_not_marked_twice(self):
        once = make_opaque("${{ matrix.k }}")

        self.assertEqual(make_opaque(once), once)

    def test_runner_strategy_and_the_job_and_action_of_the_run_are_marked(self):
        for text in ("runner.os", "strategy.job-index", "github.job", "github.action_path"):
            with self.subTest(text=text):
                self.assertIn(OPAQUE, make_opaque("${{ " + text + " }}"))

    def test_the_other_github_properties_are_left_alone(self):
        for text in ("github.actor", "github.ref", "github.event.inputs.env"):
            with self.subTest(text=text):
                self.assertNotIn(OPAQUE, make_opaque("${{ " + text + " }}"))

    def test_a_context_word_after_a_dot_or_a_hyphen_is_not_a_reference(self):
        for text in ("inputs.env", "inputs.build-env", "vars.matrix", "inputs.job"):
            with self.subTest(text=text):
                self.assertNotIn(OPAQUE, make_opaque("${{ " + text + " }}"))


class ReadableTests(unittest.TestCase):
    def test_a_mark_after_an_expression_opening_is_removed(self):
        self.assertEqual(
            readable(make_opaque("a-${{ matrix.k }}-${{ env.N }}")),
            "a-${{ matrix.k }}-${{ env.N }}",
        )

    def test_a_mark_anywhere_else_is_part_of_the_name(self):
        name = f"a{OPAQUE}b"

        self.assertEqual(readable(name), name)
