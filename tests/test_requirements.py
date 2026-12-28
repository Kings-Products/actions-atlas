import time
import unittest

from actions_atlas import RequirementKind
from helpers import RepoCase


def desc(text: str) -> str:
    return f"name: a\ndescription: {text!r}\nruns: {{using: node20, main: x.js}}\n"


class RequirementsCase(RepoCase):
    def found(self, text: str) -> list[tuple[str, str]]:
        model = self.read({"action.yml": desc(text)})
        return [(r.kind.value, r.name) for r in model.actions["."].requirements]


class StatedTests(RequirementsCase):
    def test_a_variable_named_with_the_word_environment_is_a_requirement(self):
        self.assertEqual(
            self.found("Needs GH_TOKEN in the caller's environment."), [("env", "GH_TOKEN")]
        )

    def test_each_item_keeps_the_sentence_that_states_it(self):
        model = self.read(
            {"action.yml": desc("Does a thing. Needs GH_TOKEN in the env. Then it stops.")}
        )

        self.assertEqual(
            [r.text for r in model.actions["."].requirements], ["Needs GH_TOKEN in the env."]
        )
        self.assertEqual(model.actions["."].requirements[0].kind, RequirementKind.ENV)

    def test_the_dot_of_an_abbreviation_does_not_end_the_sentence(self):
        for text in (
            "Needs contents: write, e.g. `gh release`.",
            "Needs contents: write (E.g. To tag).",
            "Needs contents: write, i.e. A token.",
            "Needs contents: write (I.e. A token).",
        ):
            with self.subTest(text):
                model = self.read({"action.yml": desc(text)})

                self.assertEqual([r.text for r in model.actions["."].requirements], [text])

    def test_a_word_that_ends_like_an_abbreviation_ends_the_sentence(self):
        for text in ("Needs contents: write for Cafe.g.", "Needs contents: write for Mari.e."):
            with self.subTest(text):
                model = self.read({"action.yml": desc(f"{text} More.")})

                self.assertEqual([r.text for r in model.actions["."].requirements], [text])

    def test_the_dump_lists_the_requirements(self):
        model = self.read({"action.yml": desc("Needs `contents: read`.")})

        self.assertEqual(
            model.to_dict()["actions"]["."]["requirements"],
            [{"kind": "permission", "name": "contents: read", "text": "Needs `contents: read`."}],
        )

    def test_a_or_b_lists_both_names_with_the_same_sentence(self):
        text = "Needs A_KEY or B_TOKEN in the caller's environment."

        self.assertEqual(self.found(text), [("env", "A_KEY"), ("env", "B_TOKEN")])

    def test_permissions_are_read_with_or_without_backticks(self):
        self.assertEqual(
            self.found("Needs `actions: write` and contents: read."),
            [("permission", "actions: write"), ("permission", "contents: read")],
        )

    def test_a_name_repeated_in_a_sentence_is_listed_once(self):
        self.assertEqual(
            self.found("Needs GH_TOKEN, yes GH_TOKEN, in the env."), [("env", "GH_TOKEN")]
        )

    def test_every_need_word_states_a_need(self):
        for word in ("needs", "Requires", "EXPECTS", "must have"):
            with self.subTest(word):
                self.assertEqual(
                    self.found(f"It {word} `pages: write`."), [("permission", "pages: write")]
                )

    def test_text_that_is_not_a_whole_need_word_states_nothing(self):
        for text in (
            "Heeds `pages: write`.",
            "It needed `pages: write`.",
            "Must haves `pages: write`.",
        ):
            with self.subTest(text):
                self.assertEqual(self.found(text), [])

    def test_a_missing_description_gives_nothing(self):
        model = self.read({"action.yml": "name: a\nruns: {using: node20, main: x.js}\n"})

        self.assertEqual(model.actions["."].requirements, [])


class NothingStatedTests(RequirementsCase):
    def test_a_variable_needs_the_word_environment_or_env(self):
        self.assertEqual(self.found("Needs GH_TOKEN to be set."), [])

    def test_a_single_word_in_capitals_is_not_a_variable(self):
        self.assertEqual(self.found("Needs TOKEN in the environment."), [])

    def test_a_name_must_follow_the_need_word(self):
        for text in (
            "Reads GH_TOKEN from the environment.",
            "Sets GH_TOKEN in the environment. Needs a checkout.",
            "Exports JAVA_HOME to the environment for tools that expects it.",
            "Needs Python; sets GH_TOKEN in the environment.",
            "Needs Python, then sets GH_TOKEN in the environment.",
            "Needs a runner who has GH_TOKEN in the environment.",
            "Needs a token which has `pages: write`.",
        ):
            with self.subTest(text):
                self.assertEqual(self.found(text), [])

    def test_a_name_in_another_sentence_than_the_need_is_not_a_requirement(self):
        self.assertEqual(self.found("Needs a checkout. Sets GH_TOKEN in the environment."), [])

    def test_a_clause_after_the_need_keeps_only_what_it_states(self):
        self.assertEqual(
            self.found("Needs `contents: read`, not `contents: write`."),
            [("permission", "contents: read")],
        )
        self.assertEqual(
            self.found("Needs `contents: read` but not `pages: write`."),
            [("permission", "contents: read")],
        )

    def test_what_the_action_itself_sets_is_not_a_requirement(self):
        for verb in ("sets", "exports", "writes"):
            with self.subTest(verb=verb):
                self.assertEqual(
                    self.found(f"Requires `actions: write` and {verb} A_B in the environment."),
                    [("permission", "actions: write")],
                )

    def test_a_negator_before_or_after_the_need_word_negates_it(self):
        for negator in ("not", "no", "never", "without", "nothing", "none", "neither"):
            for text in (
                f"It does {negator} need or {negator} requires `pages: write`.",
                f"Requires {negator} `pages: write`.",
            ):
                with self.subTest(text):
                    self.assertEqual(self.found(text), [])

    def test_the_negator_counts_up_to_three_words_before_and_not_four(self):
        self.assertEqual(self.found("Not a b requires `pages: write`."), [])
        self.assertEqual(
            self.found("Not a b c requires `pages: write`."), [("permission", "pages: write")]
        )

    def test_the_negator_counts_for_the_next_word_only(self):
        self.assertEqual(
            self.found("Requires a no `pages: write`."), [("permission", "pages: write")]
        )

    def test_a_contraction_negates_with_either_apostrophe(self):
        for text in (
            "This doesn't mean it requires GH_TOKEN in the env.",
            "This doesn" + chr(0x2019) + "t mean it requires GH_TOKEN in the env.",
        ):
            with self.subTest(text):
                self.assertEqual(self.found(text), [])

    def test_neither_nor_states_nothing(self):
        self.assertEqual(self.found("It requires neither GH_TOKEN nor A_B in the environment."), [])

    def test_a_negated_need_does_not_hide_a_later_one(self):
        self.assertEqual(
            self.found("It never needs `actions: read` but it requires `pages: write`."),
            [("permission", "pages: write")],
        )

    def test_names_that_are_not_a_token_scope_or_level_are_not_permissions(self):
        for text in (
            "Needs `part: read`.",
            "Needs `contents: none`.",
            "Needs `contents: reading`.",
            "Needs `my-contents: read`.",
        ):
            with self.subTest(text):
                self.assertEqual(self.found(text), [])


class SizeTests(RequirementsCase):
    def test_long_descriptions_are_read_in_linear_time(self):
        # The bound is far above the linear cost (milliseconds) and far below the quadratic one
        # (seconds), so it does not depend on the speed of the machine.
        for text in ("not needs " * 20000, "needs " * 20000, "needs ; " * 20000):
            with self.subTest(text[:12]):
                start = time.monotonic()

                self.found(text)

                self.assertLess(time.monotonic() - start, 5)


if __name__ == "__main__":
    unittest.main()
