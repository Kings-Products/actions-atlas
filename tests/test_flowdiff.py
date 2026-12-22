import time
import tracemalloc
import unittest
from typing import ClassVar
from unittest import mock

from actions_atlas import _flowdiff
from actions_atlas._flowdiff import ChangeState, diff_steps, match_steps
from helpers import FlowCase

BASE = """
name: W
on: push
jobs:
  build:
    name: Build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: make
"""


def states(diff):
    return {job.job_id: (job.state, job.labels) for job in diff.jobs}


class WorkflowDiffTests(FlowCase):
    def test_identical_workflows_give_no_diff(self):
        self.assertEqual(self.compare({"w.yml": BASE}, {"w.yml": BASE}), [])

    def test_comments_and_formatting_are_not_changes(self):
        head = """
        # a comment
        name:   W
        on: push
        jobs:
          build:
            name: "Build"   # another
            runs-on: ubuntu-latest
            steps:
              - {uses: actions/checkout@v4}
              - run:    make
        """

        self.assertEqual(self.compare({"w.yml": BASE}, {"w.yml": head}), [])

    def test_a_new_workflow_is_added_with_every_job_new(self):
        diff = self.compare({}, {"w.yml": BASE})[0]

        self.assertEqual(diff.state, ChangeState.ADDED)
        self.assertEqual(states(diff), {"build": (ChangeState.ADDED, ("new",))})

    def test_a_deleted_workflow_is_removed(self):
        diff = self.compare({"w.yml": BASE}, {})[0]

        self.assertEqual(diff.state, ChangeState.REMOVED)
        self.assertEqual(states(diff), {"build": (ChangeState.REMOVED, ("removed",))})

    def test_a_job_added_and_a_job_removed_are_both_listed(self):
        head = BASE.replace("  build:", "  other:\n    runs-on: x\n    steps: []\n  b2:")

        diff = self.compare_one(BASE, head)

        self.assertEqual(diff.state, ChangeState.CHANGED)
        self.assertEqual(states(diff)["other"][0], ChangeState.ADDED)
        self.assertEqual(states(diff)["build"][0], ChangeState.REMOVED)

    def test_each_tracked_field_has_its_own_label(self):
        cases = {
            "renamed": ("name: Build", "name: Compile"),
            "needs": ("    name: Build", "    name: Build\n    needs: other"),
            "condition": ("    name: Build", "    name: Build\n    if: github.ref == 'x'"),
            "runner": ("ubuntu-latest", "macos-latest"),
            "environment": ("    name: Build", "    name: Build\n    environment: prod"),
        }
        base = BASE + "  other:\n    runs-on: x\n    steps: []\n"
        for label, (old, new) in cases.items():
            with self.subTest(label):
                diff = self.compare_one(base, base.replace(old, new, 1))

                self.assertEqual(states(diff)["build"], (ChangeState.CHANGED, (label,)))

    def test_new_tracked_fields_have_their_words(self):
        cases = {
            "inputs": (
                "    runs-on: ubuntu-latest",
                "    runs-on: ubuntu-latest\n    with: {k: 1}",
            ),
            "secrets": (
                "    runs-on: ubuntu-latest",
                "    runs-on: ubuntu-latest\n    secrets: inherit",
            ),
            "permissions": (
                "    runs-on: ubuntu-latest",
                "    runs-on: ubuntu-latest\n    permissions: {contents: read}",
            ),
            "matrix": (
                "    runs-on: ubuntu-latest",
                "    runs-on: ubuntu-latest\n    strategy: {matrix: {os: [a]}}",
            ),
        }
        for label, (old, new) in cases.items():
            with self.subTest(label):
                diff = self.compare_one(BASE, BASE.replace(old, new, 1))

                self.assertEqual(states(diff)["build"], (ChangeState.CHANGED, (label,)))

    def test_needs_as_text_or_as_a_list_in_any_order_is_the_same(self):
        jobs = "  a: {runs-on: x, steps: []}\n  b: {runs-on: x, steps: []}\n"
        base = "on: push\njobs:\n" + jobs + "  c: {needs: a, runs-on: x, steps: []}\n"
        head = "on: push\njobs:\n" + jobs + "  c: {needs: [a], runs-on: x, steps: []}\n"
        two = "on: push\njobs:\n" + jobs + "  c: {needs: [b, a], runs-on: x, steps: []}\n"
        same = "on: push\njobs:\n" + jobs + "  c: {needs: [a, b], runs-on: x, steps: []}\n"

        self.assertEqual(self.compare({"w.yml": base}, {"w.yml": head}), [])
        self.assertEqual(self.compare({"w.yml": two}, {"w.yml": same}), [])

    def test_a_trigger_change_alone_makes_the_workflow_changed(self):
        diff = self.compare_one(BASE, BASE.replace("on: push", "on: pull_request"))

        self.assertTrue(diff.trigger_changed)
        self.assertEqual(diff.state, ChangeState.CHANGED)

    def test_the_three_forms_of_on_are_the_same_trigger(self):
        for form in ("on: [push]", "on:\n  push:", "on: push"):
            with self.subTest(form):
                self.assertEqual(
                    self.compare({"w.yml": BASE}, {"w.yml": BASE.replace("on: push", form)}), []
                )

    def test_a_file_renamed_with_the_same_jobs_and_triggers_is_a_rename(self):
        diffs = self.compare({"old.yml": BASE}, {"new.yml": BASE})

        self.assertEqual(len(diffs), 1)
        self.assertEqual(diffs[0].renamed_from, ".github/workflows/old.yml")
        self.assertTrue(all(job.state is ChangeState.UNCHANGED for job in diffs[0].jobs))

    def test_a_file_renamed_and_edited_is_removed_plus_added(self):
        diffs = self.compare({"old.yml": BASE}, {"new.yml": BASE.replace("make", "make all")})

        self.assertEqual(sorted(d.state for d in diffs), [ChangeState.ADDED, ChangeState.REMOVED])

    def test_a_changed_called_workflow_is_labelled(self):
        base = "on: push\njobs:\n  c:\n    uses: ./.github/workflows/a.yml\n"
        head = base.replace("a.yml", "b.yml")

        self.assertEqual(states(self.compare_one(base, head))["c"][1], ("called workflow",))

    def test_step_count_is_in_the_label(self):
        head = BASE + "      - run: more\n      - run: more2\n"

        diff = self.compare_one(BASE, head)

        self.assertEqual(states(diff)["build"][1], ("2 steps -> 4 steps",))

    def test_a_step_changed_with_the_same_count_says_so(self):
        diff = self.compare_one(BASE, BASE.replace("make", "make all"))

        self.assertEqual(states(diff)["build"][1], ("steps changed",))


class JobSettingsTests(FlowCase):
    def test_every_other_job_key_reads_settings(self):
        for line in (
            "env: {A: 1}",
            "timeout-minutes: 5",
            "container: evil/img",
            "services: {db: {image: x}}",
            "concurrency: g",
            "defaults: {run: {shell: bash}}",
            "outputs: {o: x}",
            "continue-on-error: true",
            "some-future-key: 1",
        ):
            with self.subTest(line):
                diff = self.compare_one(BASE, BASE + f"    {line}\n")

                self.assertEqual(states(diff)["build"], (ChangeState.CHANGED, ("settings",)))

    def test_a_table_key_and_another_key_give_both_words(self):
        diff = self.compare_one(
            BASE, BASE.replace("ubuntu-latest", "macos-latest") + "    env: {A: 1}\n"
        )

        self.assertEqual(states(diff)["build"][1], ("runner", "settings"))


class WorkflowSettingsTests(FlowCase):
    def test_each_workflow_level_key_is_worded_plainly(self):
        for line, word in (
            ("permissions: write-all", "permissions"),
            ("env: {A: 1}", "env"),
            ("concurrency: g", "concurrency"),
            ("defaults: {run: {shell: bash}}", "defaults"),
            ("run-name: other", "settings"),
        ):
            with self.subTest(line):
                diff = self.compare_one(BASE, BASE.replace("on: push", f"on: push\n{line}"))

                self.assertEqual(diff.settings_changed, (word,))
                self.assertEqual(diff.state, ChangeState.CHANGED)

    def test_a_rename_that_also_changes_permissions_is_not_a_pure_rename(self):
        base = BASE.replace("on: push", "on: push\npermissions: {contents: read}")
        head = BASE.replace("on: push", "on: push\npermissions: write-all")

        diffs = self.compare({"old.yml": base}, {"new.yml": head})

        self.assertEqual(sorted(d.state for d in diffs), [ChangeState.ADDED, ChangeState.REMOVED])
        self.assertTrue(all(d.renamed_from is None for d in diffs))

    def test_a_rename_that_changes_the_workflow_name_is_not_a_pure_rename(self):
        diffs = self.compare({"old.yml": BASE}, {"new.yml": BASE.replace("name: W", "name: V")})

        self.assertEqual(sorted(d.state for d in diffs), [ChangeState.ADDED, ChangeState.REMOVED])


class UnreadableTests(FlowCase):
    BAD = BASE + "  b: [\n"

    def test_a_head_file_that_cannot_be_parsed_is_not_a_removal(self):
        diffs = self.compare({"w.yml": BASE}, {"w.yml": self.BAD})

        self.assertEqual([d.state for d in diffs], [ChangeState.UNREADABLE])
        self.assertIn("head: invalid YAML", diffs[0].note)
        self.assertEqual(diffs[0].source, ".github/workflows/w.yml")

    def test_a_base_file_that_cannot_be_parsed_is_not_a_new_workflow(self):
        diffs = self.compare({"w.yml": self.BAD}, {"w.yml": BASE})

        self.assertEqual([d.state for d in diffs], [ChangeState.UNREADABLE])
        self.assertIn("base: invalid YAML", diffs[0].note)

    def test_a_file_unreadable_on_one_side_hides_only_the_same_file_name_on_the_other(self):
        diffs = self.compare(
            {"w.yml": BASE}, {"w.yml": BASE.replace("make", "m"), "w.yaml": self.BAD}
        )

        self.assertEqual(
            sorted((d.source, d.state) for d in diffs),
            [
                (".github/workflows/w.yaml", ChangeState.UNREADABLE),
                (".github/workflows/w.yml", ChangeState.CHANGED),
            ],
        )

    def test_a_workflow_replaced_by_a_broken_file_of_its_stem_is_not_drawn_as_removed(self):
        diffs = self.compare({"w.yml": BASE}, {"w.yaml": self.BAD})

        self.assertEqual(
            [(d.source, d.state, d.renamed_from) for d in diffs],
            [(".github/workflows/w.yaml", ChangeState.UNREADABLE, ".github/workflows/w.yml")],
        )

    def test_a_workflow_removed_next_to_a_broken_file_of_another_stem_stays_removed(self):
        diffs = self.compare({"w.yml": BASE}, {"x.yaml": self.BAD})

        self.assertEqual([d.state for d in diffs], [ChangeState.REMOVED, ChangeState.UNREADABLE])

    def test_readable_files_are_still_compared(self):
        diffs = self.compare(
            {"w.yml": BASE, "x.yml": BASE}, {"w.yml": self.BAD, "x.yml": BASE.replace("make", "m")}
        )

        self.assertEqual(
            sorted(d.state for d in diffs), [ChangeState.CHANGED, ChangeState.UNREADABLE]
        )


class ComparisonTests(FlowCase):
    def test_a_yml_renamed_to_yaml_is_a_rename(self):
        diffs = self.compare({"w.yml": BASE}, {"w.yaml": BASE})

        self.assertEqual(len(diffs), 1)
        self.assertEqual(diffs[0].renamed_from, ".github/workflows/w.yml")
        self.assertEqual(diffs[0].source, ".github/workflows/w.yaml")

    def test_true_and_one_are_different_values(self):
        for old, new in (("true", "1"), ("1", '"1"'), ("1", "1.0")):
            with self.subTest((old, new)):
                base = f"on: push\njobs:\n  c:\n    uses: ./x.yml\n    with: {{k: {old}}}\n"
                head = base.replace(f"k: {old}", f"k: {new}")

                diff = self.compare_one(base, head)

                self.assertEqual(states(diff)["c"][1], ("inputs",))

    def test_true_and_one_differ_inside_a_step_too(self):
        old = [{"uses": "a/b@v1", "with": {"k": True}}]
        new = [{"uses": "a/b@v1", "with": {"k": 1}}]

        self.assertEqual([s.labels for s in diff_steps(old, new)], [("inputs",)])

    def test_two_identical_renamed_files_pair_in_name_order(self):
        base = {"a.yml": BASE, "b.yml": BASE}
        head = {"c.yml": BASE, "d.yml": BASE}

        diffs = self.compare(base, head)

        self.assertEqual(
            [(d.key, d.renamed_from) for d in diffs],
            [("c.yml", ".github/workflows/a.yml"), ("d.yml", ".github/workflows/b.yml")],
        )


class SpellingTests(FlowCase):
    CHANGED = BASE.replace("make", "make all")

    def test_adding_a_yaml_next_to_a_yml_does_not_hide_the_changes_of_the_yml(self):
        diffs = self.compare({"a.yml": BASE}, {"a.yml": self.CHANGED, "a.yaml": BASE})

        self.assertEqual(
            sorted((d.source, d.state) for d in diffs),
            [
                (".github/workflows/a.yaml", ChangeState.ADDED),
                (".github/workflows/a.yml", ChangeState.CHANGED),
            ],
        )

    def test_a_changed_extension_with_changed_content_is_one_renamed_workflow(self):
        diffs = self.compare({"w.yml": BASE}, {"w.yaml": self.CHANGED})

        self.assertEqual(len(diffs), 1)
        self.assertEqual(diffs[0].renamed_from, ".github/workflows/w.yml")
        self.assertEqual(diffs[0].state, ChangeState.CHANGED)
        self.assertEqual(states(diffs[0])["build"], (ChangeState.CHANGED, ("steps changed",)))

    def test_two_workflows_of_the_same_stem_that_both_stay_are_not_paired(self):
        diffs = self.compare({"a.yml": BASE, "a.yaml": BASE}, {"a.yml": BASE, "a.yaml": BASE})

        self.assertEqual(diffs, [])


class WorkflowNameTests(FlowCase):
    def test_a_change_of_only_the_workflow_name_is_reported(self):
        diff = self.compare_one(BASE, BASE.replace("name: W", "name: Renamed"))

        self.assertEqual(diff.settings_changed, ("name",))
        self.assertEqual(diff.name, "Renamed")

    def test_a_workflow_without_a_name_shows_the_file_name_without_extension(self):
        diff = self.compare({}, {"w.yml": BASE.replace("name: W\n", "")})[0]

        self.assertEqual(diff.name, "w")


class AliasTests(FlowCase):
    def test_a_long_text_aliased_many_times_is_compared_in_little_memory(self):
        big = "x" * 100_000
        steps = "".join("      - run: *big\n" for _ in range(4000))
        base = f"on: push\njobs:\n  a:\n    steps:\n      - run: &big {big}\n{steps}"
        head = base + "      - run: other\n"

        tracemalloc.start()
        diff = self.compare_one(base, head)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()

        self.assertEqual(states(diff)["a"], (ChangeState.CHANGED, ("4001 steps -> 4002 steps",)))
        self.assertLess(peak, 60_000_000)

    def test_a_long_text_repeated_is_hashed_once_not_once_per_alias(self):
        big = "x" * 1_000_000
        value = [big for _ in range(5000)]
        started = time.monotonic()

        _flowdiff._digest(value)

        self.assertLess(time.monotonic() - started, 2)

    def test_nested_aliases_that_expand_exponentially_are_refused_by_the_reader(self):
        levels = ["a0: &a0 [x, x, x, x, x, x, x, x, x, x]"]
        for n in range(1, 12):
            previous = f"*a{n - 1}"
            levels.append(f"a{n}: &a{n} [{', '.join([previous] * 10)}]")
        text = "on: push\nx:\n  " + "\n  ".join(levels) + "\njobs: {}\n"
        started = time.monotonic()

        diffs = self.compare({"w.yml": BASE}, {"w.yml": text})

        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual([d.state for d in diffs], [ChangeState.UNREADABLE])
        self.assertIn("too many values", diffs[0].note)


class DigestTests(unittest.TestCase):
    def test_values_that_python_calls_equal_but_yaml_does_not_have_different_digests(self):
        for a, b in ((True, 1), (1, 1.0), (1, "1"), (None, ""), ([], {}), ([1], ["1"])):
            with self.subTest((a, b)):
                self.assertNotEqual(_flowdiff._digest(a), _flowdiff._digest(b))

    def test_the_order_of_keys_does_not_matter_but_the_order_of_a_list_does(self):
        self.assertEqual(_flowdiff._digest({"a": 1, "b": 2}), _flowdiff._digest({"b": 2, "a": 1}))
        self.assertNotEqual(_flowdiff._digest([1, 2]), _flowdiff._digest([2, 1]))

    def test_a_long_text_is_told_from_another_of_the_same_length(self):
        self.assertNotEqual(_flowdiff._digest("a" * 100), _flowdiff._digest("a" * 99 + "b"))


class VersionLabelTests(unittest.TestCase):
    def label(self, old: str, new: str) -> str:
        return diff_steps([{"uses": f"a/b@{old}"}], [{"uses": f"a/b@{new}"}])[0].labels[0]

    def test_a_commit_sha_is_cut_to_seven_characters(self):
        self.assertEqual(self.label("a" * 40, "b" * 40), "version aaaaaaa -> bbbbbbb")

    def test_shas_that_share_their_first_seven_characters_read_just_version(self):
        self.assertEqual(self.label("a" * 7 + "1" * 33, "a" * 7 + "2" * 33), "version")

    def test_a_ref_that_is_not_a_sha_is_kept_whole(self):
        self.assertEqual(
            self.label("release-2024-01", "release-2024-02"),
            "version release-2024-01 -> release-2024-02",
        )

    def test_a_forty_character_ref_that_is_not_hex_is_kept_whole(self):
        old, new = "v" * 40, "w" * 40

        self.assertEqual(self.label(old, new), f"version {old} -> {new}")

    def test_a_very_long_ref_is_capped(self):
        label = self.label("v" * 500, "w" * 500)

        self.assertLess(len(label), 200)


class IdenticalStepPairingTests(unittest.TestCase):
    CHECKOUT: ClassVar = {"uses": "actions/checkout@v4"}
    BUILD: ClassVar = {"run": "build"}

    def states(self, old, new):
        return [(s.state, s.unchanged) for s in diff_steps(old, new)]

    def test_removing_the_first_of_two_identical_steps_removes_the_first(self):
        result = self.states(
            [self.CHECKOUT, self.BUILD, self.CHECKOUT], [self.BUILD, self.CHECKOUT]
        )

        self.assertEqual(result, [(ChangeState.REMOVED, 0), (ChangeState.UNCHANGED, 2)])

    def test_inserting_a_copy_at_the_front_adds_the_front_one(self):
        result = self.states(
            [self.BUILD, self.CHECKOUT], [self.CHECKOUT, self.BUILD, self.CHECKOUT]
        )

        self.assertEqual(result, [(ChangeState.ADDED, 0), (ChangeState.UNCHANGED, 2)])

    MIDDLE_OLD: ClassVar = [{"run": name} for name in ("p", "a", "b", "a", "q")]
    MIDDLE_NEW: ClassVar = [{"run": name} for name in ("r", "b", "a", "s")]

    def test_the_longest_common_run_in_the_middle_is_kept_in_order(self):
        pairs = match_steps(self.MIDDLE_OLD, self.MIDDLE_NEW)

        self.assertEqual((pairs[1], pairs[2]), (2, 3))

    def test_past_the_size_cap_identical_steps_pair_greedily(self):
        with mock.patch.object(_flowdiff, "MAX_LCS_CELLS", 1):
            pairs = match_steps(self.MIDDLE_OLD, self.MIDDLE_NEW)

        self.assertEqual((pairs[1], pairs[2]), (2, 1))

    def test_the_table_may_hold_exactly_the_cap_and_the_order_is_still_kept(self):
        with mock.patch.object(_flowdiff, "MAX_LCS_CELLS", 5 * 4):
            pairs = match_steps(self.MIDDLE_OLD, self.MIDDLE_NEW)

        self.assertEqual((pairs[1], pairs[2]), (2, 3))


class StepDiffTests(unittest.TestCase):
    def kinds(self, old, new):
        return [(s.state, s.labels) for s in diff_steps(old, new)]

    def test_an_added_step_between_unchanged_ones_keeps_both_runs(self):
        old = [{"name": "a", "run": "1"}, {"name": "b", "run": "2"}]
        new = [old[0], {"name": "x", "run": "9"}, old[1]]

        result = diff_steps(old, new)

        self.assertEqual(
            [(s.state, s.unchanged) for s in result],
            [
                (ChangeState.UNCHANGED, 1),
                (ChangeState.ADDED, 0),
                (ChangeState.UNCHANGED, 1),
            ],
        )

    def test_unnamed_scripts_match_when_identical_so_an_insertion_is_just_new(self):
        old = [{"run": "a"}, {"run": "b"}]
        new = [{"run": "a"}, {"run": "x"}, {"run": "b"}]

        states_ = [s.state for s in diff_steps(old, new)]

        self.assertEqual(states_, [ChangeState.UNCHANGED, ChangeState.ADDED, ChangeState.UNCHANGED])

    def test_runs_of_unchanged_steps_collapse_with_their_count(self):
        old = [{"run": "a"}, {"run": "b"}, {"run": "c"}]
        new = [*old, {"run": "d"}]

        result = diff_steps(old, new)

        self.assertEqual((result[0].state, result[0].unchanged), (ChangeState.UNCHANGED, 3))

    def test_an_action_version_bump_is_changed_not_removed_and_new(self):
        old = [{"uses": "actions/checkout@v3"}]
        new = [{"uses": "actions/checkout@v4"}]

        self.assertEqual(self.kinds(old, new), [(ChangeState.CHANGED, ("version v3 -> v4",))])

    def test_each_step_field_names_what_changed(self):
        base = {"id": "s", "name": "n", "run": "x", "if": "a", "env": {"A": "1"}}
        for key, value, label in (
            ("name", "m", "name"),
            ("run", "y", "script"),
            ("if", "b", "condition"),
            ("env", {"A": "2"}, "env"),
            ("shell", "bash", "settings"),
        ):
            with self.subTest(label):
                self.assertEqual(
                    self.kinds([base], [{**base, key: value}]),
                    [(ChangeState.CHANGED, (label,))],
                )

    def test_with_changes_are_labelled(self):
        old = [{"uses": "a/b@v1", "with": {"k": 1}}]
        new = [{"uses": "a/b@v1", "with": {"k": 2}}]

        self.assertEqual(self.kinds(old, new), [(ChangeState.CHANGED, ("inputs",))])

    def test_a_removed_step_sits_after_the_step_that_preceded_it(self):
        old = [{"name": "a", "run": "1"}, {"name": "b", "run": "2"}, {"name": "c", "run": "3"}]
        new = [old[0], old[2]]

        result = diff_steps(old, new)

        self.assertEqual(
            [s.state for s in result],
            [ChangeState.UNCHANGED, ChangeState.REMOVED, ChangeState.UNCHANGED],
        )
        self.assertEqual(result[1].step["name"], "b")

    def test_a_moved_step_is_labelled_moved(self):
        a, b, c = ({"name": n, "run": n} for n in "abc")

        result = diff_steps([a, b, c], [b, c, a])

        self.assertEqual([s.labels for s in result if s.labels], [("moved",)])

    def test_matching_goes_by_id_then_name_then_action_then_position(self):
        old = [{"id": "i", "run": "1"}, {"name": "n", "run": "2"}, {"uses": "a/b@v1"}, {"run": "3"}]
        new = [{"run": "4"}, {"uses": "a/b@v2"}, {"name": "n", "run": "5"}, {"id": "i", "run": "6"}]

        pairs = match_steps(old, new)

        self.assertEqual(pairs, {3: 0, 2: 1, 1: 2, 0: 3})

    def test_position_never_pairs_a_script_with_an_action(self):
        self.assertEqual(match_steps([{"run": "a"}], [{"uses": "x/y@v1"}]), {})

    def test_steps_that_are_not_mappings_do_not_fail(self):
        result = diff_steps(["text", None], [1, {"run": "x"}])

        self.assertTrue(result)


class RepeatedTextTests(unittest.TestCase):
    def test_a_long_text_repeated_by_an_alias_is_hashed_once(self):
        text = "x" * 1000

        with mock.patch.object(_flowdiff, "_text_digest", return_value=b"d") as hashed:
            _flowdiff._digest([text] * 50)

        hashed.assert_called_once_with(text)


if __name__ == "__main__":
    unittest.main()
