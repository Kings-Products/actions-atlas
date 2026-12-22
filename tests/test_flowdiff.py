import unittest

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
            "with": ("    runs-on: ubuntu-latest", "    runs-on: ubuntu-latest\n    with: {k: 1}"),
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

        self.assertEqual(self.kinds(old, new), [(ChangeState.CHANGED, ("with",))])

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


if __name__ == "__main__":
    unittest.main()
