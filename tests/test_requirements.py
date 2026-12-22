import textwrap
import unittest

from actions_atlas import RequirementKind
from helpers import RepoCase, action


def desc(text: str) -> str:
    return f"name: a\ndescription: {text!r}\nruns: {{using: node20, main: x.js}}\n"


def steps(text: str) -> str:
    return "description: d\n" + action(steps=text)


class RequirementsCase(RepoCase):
    def found(self, text: str) -> list[tuple[str, str]]:
        model = self.read({"action.yml": text})
        return [(r.kind.value, r.name) for r in model.actions["."].requirements]

    def sentences(self, text: str) -> list[str | None]:
        return [r.text for r in self.read({"action.yml": text}).actions["."].requirements]


class DescriptionTests(RequirementsCase):
    def test_a_variable_named_with_the_word_environment_is_a_requirement(self):
        found = self.found(desc("Needs GH_TOKEN in the caller's environment."))

        self.assertEqual(found, [("env", "GH_TOKEN")])

    def test_each_item_keeps_the_sentence_that_states_it(self):
        text = "Does a thing. Needs GH_TOKEN in the env. Then it stops."

        self.assertEqual(self.sentences(desc(text)), ["Needs GH_TOKEN in the env."])

    def test_a_or_b_lists_both_names_with_the_same_sentence(self):
        text = "Needs A_KEY or B_TOKEN in the caller's environment."

        found = self.found(desc(text))

        self.assertEqual(found, [("env", "A_KEY"), ("env", "B_TOKEN")])
        self.assertEqual(set(self.sentences(desc(text))), {text})

    def test_a_permission_is_read_with_or_without_backticks(self):
        found = self.found(desc("Needs `actions: write` and contents: read."))

        self.assertEqual(
            found, [("permission", "actions: write"), ("permission", "contents: read")]
        )

    def test_the_calling_job_wording_is_a_need(self):
        text = "The calling job needs `pages: write` and `id-token: write`."

        self.assertEqual(len(self.found(desc(text))), 2)

    def test_a_variable_without_the_word_environment_is_not_a_requirement(self):
        self.assertEqual(self.found(desc("Needs GH_TOKEN to be set.")), [])

    def test_a_variable_without_a_need_word_is_not_a_requirement(self):
        self.assertEqual(self.found(desc("Reads GH_TOKEN from the environment.")), [])

    def test_a_need_word_inside_another_word_is_not_a_need(self):
        self.assertEqual(self.found(desc("Heeds GH_TOKEN in the environment.")), [])

    def test_a_negated_need_is_not_a_requirement(self):
        for text in (
            "Needs no `contents: write` permission.",
            "It never requires GH_TOKEN in the environment.",
            "Does not need `actions: write`; it expects nothing.",
        ):
            with self.subTest(text):
                self.assertEqual(self.found(desc(text)), [])

    def test_a_name_in_another_sentence_than_the_need_is_not_a_requirement(self):
        self.assertEqual(
            self.found(desc("Needs a checkout. Sets GH_TOKEN in the environment.")), []
        )

    def test_a_name_that_is_not_a_token_scope_or_not_a_level_is_not_a_permission(self):
        for text in (
            "Needs `part: read`.",
            "Needs `contents: none`.",
            "Needs `contents: reading`.",
            "Needs `my-contents: read`.",
        ):
            with self.subTest(text):
                self.assertEqual(self.found(desc(text)), [])

    def test_a_single_word_in_capitals_is_not_a_variable(self):
        self.assertEqual(self.found(desc("Needs TOKEN in the environment.")), [])

    def test_a_name_repeated_in_a_sentence_is_listed_once(self):
        found = self.found(desc("Needs GH_TOKEN, yes GH_TOKEN, in the env."))

        self.assertEqual(found, [("env", "GH_TOKEN")])

    def test_a_missing_description_gives_nothing(self):
        self.assertEqual(self.found("name: a\nruns: {using: node20, main: x.js}\n"), [])


class StepsTests(RequirementsCase):
    def test_a_variable_read_and_provided_by_nobody_is_a_requirement(self):
        found = self.found(steps("- run: echo ${{ env.MY_VAR }}\n  shell: bash\n"))

        self.assertEqual(found, [("env", "MY_VAR")])
        self.assertEqual(
            self.sentences(steps("- run: echo ${{ env.MY_VAR }}\n  shell: bash\n")), [None]
        )

    def test_the_value_of_a_with_or_an_env_is_read_too(self):
        text = """
            - uses: ./x
              with: {k: "${{ env.IN_WITH }}"}
            """

        self.assertEqual(self.found(steps(text)), [("env", "IN_WITH")])

    def test_a_step_env_provides_the_name(self):
        text = """
            - run: echo ${{ env.MY_VAR }}
              shell: bash
              env: {MY_VAR: x}
            """

        self.assertEqual(self.found(steps(text)), [])

    def test_a_script_that_writes_to_github_env_provides_the_name(self):
        text = """
            - run: echo "MY_VAR=1" >> "$GITHUB_ENV"
              shell: bash
            - run: echo ${{ env.MY_VAR }}
              shell: bash
            """

        self.assertEqual(self.found(steps(text)), [])

    def test_a_script_that_does_not_write_to_github_env_provides_nothing(self):
        text = """
            - run: echo "MY_VAR=1"
              shell: bash
            - run: echo ${{ env.MY_VAR }}
              shell: bash
            """

        self.assertEqual(self.found(steps(text)), [("env", "MY_VAR")])

    def test_runner_provided_names_are_skipped(self):
        text = """
            - run: echo ${{ env.GITHUB_TOKEN }} ${{ env.RUNNER_TEMP }} ${{ env.CI }}
              shell: bash
            """

        self.assertEqual(self.found(steps(text)), [])

    def test_a_read_with_a_fallback_is_not_a_requirement(self):
        text = "- run: echo ${{ env.MY_VAR || 'x' }}\n  shell: bash\n"

        self.assertEqual(self.found(steps(text)), [])

    def test_a_condition_or_a_step_name_is_not_a_read(self):
        text = """
            - name: Run ${{ env.IN_NAME }}
              if: ${{ env.IN_IF == 'y' }}
              run: echo
              shell: bash
            """

        self.assertEqual(self.found(steps(text)), [])

    def test_a_read_after_a_step_that_calls_an_action_is_not_a_requirement(self):
        text = """
            - uses: actions/setup-python@v5
            - run: echo ${{ env.LATE }}
              shell: bash
            """

        self.assertEqual(self.found(steps(text)), [])

    def test_a_read_before_any_call_and_in_the_first_call_is_a_requirement(self):
        text = """
            - run: echo ${{ env.EARLY }}
              shell: bash
            - uses: ./x
              with: {k: "${{ env.IN_CALL }}"}
            - run: echo ${{ env.LATE }}
              shell: bash
            """

        self.assertEqual(self.found(steps(text)), [("env", "EARLY"), ("env", "IN_CALL")])

    def test_an_action_that_is_not_composite_reads_no_steps(self):
        text = (
            "description: d\nruns: {using: node20, main: x.js, steps: [{run: '${{ env.X_Y }}'}]}\n"
        )

        self.assertEqual(self.found(text), [])

    def test_malformed_steps_are_ignored(self):
        text = "description: d\nruns: {using: composite, steps: [a, {run: 3}, {env: x}]}\n"

        self.assertEqual(self.found(text), [])


class BothSourcesTests(RequirementsCase):
    def test_an_item_found_in_both_appears_once_with_the_sentence(self):
        text = textwrap.dedent(
            """
            description: Needs GH_TOKEN in the environment.
            runs:
              using: composite
              steps:
                - run: echo ${{ env.GH_TOKEN }}
                  shell: bash
                - run: echo ${{ env.OTHER_VAR }}
                  shell: bash
            """
        )

        model = self.read({"action.yml": text})

        items = [(r.name, r.text) for r in model.actions["."].requirements]
        self.assertEqual(
            items, [("GH_TOKEN", "Needs GH_TOKEN in the environment."), ("OTHER_VAR", None)]
        )
        self.assertEqual(model.actions["."].requirements[0].kind, RequirementKind.ENV)

    def test_the_inspect_dump_lists_the_requirements(self):
        model = self.read({"action.yml": desc("Needs `contents: read`.")})

        dumped = model.to_dict()["actions"]["."]["requirements"]

        self.assertEqual(
            dumped,
            [{"kind": "permission", "name": "contents: read", "text": "Needs `contents: read`."}],
        )


if __name__ == "__main__":
    unittest.main()
