import unittest

from actions_atlas.model import RunnerOs
from actions_atlas.render._runners import job_runner, os_class, runner_icons, runs_on_text
from render.support import SiteCase


class RunsOnTextTests(unittest.TestCase):
    def test_a_single_label_is_shown_as_written(self):
        self.assertEqual(runs_on_text({"runs-on": "ubuntu-latest"}), "ubuntu-latest")

    def test_a_list_of_labels_is_joined(self):
        self.assertEqual(runs_on_text({"runs-on": ["self-hosted", "linux"]}), "self-hosted, linux")

    def test_labels_of_a_runner_group_win_over_its_group_name(self):
        declared = {"group": "big", "labels": ["gpu"]}

        self.assertEqual(runs_on_text({"runs-on": declared}), "gpu")

    def test_a_group_without_labels_shows_the_group_name(self):
        self.assertEqual(runs_on_text({"runs-on": {"group": "big"}}), "big")

    def test_a_job_without_runs_on_has_no_text(self):
        self.assertIsNone(runs_on_text({}))


class OsClassTests(unittest.TestCase):
    def test_a_job_that_calls_a_workflow_is_a_call_whatever_its_system(self):
        self.assertEqual(os_class({"uses": "./w.yml"}, RunnerOs.NONE), "call")

    def test_a_known_system_is_its_own_class(self):
        self.assertEqual(os_class({"runs-on": "x"}, RunnerOs.MACOS), "macos")

    def test_an_expression_runner_has_the_short_expression_class(self):
        self.assertEqual(os_class({"runs-on": "${{ x }}"}, RunnerOs.EXPRESSION), "expr")

    def test_an_unknown_label_has_the_unknown_class(self):
        self.assertEqual(os_class({"runs-on": "pool"}, RunnerOs.UNKNOWN), "unknown")


class JobRunnerTests(SiteCase):
    def setUp(self):
        super().setUp()
        self.ctx = self.context(
            {
                ".github/workflows/leaf.yml": "name: l\non: {workflow_call: {}}\njobs: {}\n",
                "actions/a/action.yml": "name: a\nruns: {using: composite, steps: []}\n",
            }
        )
        self.links = self.ctx.links("workflows/ci.html")

    def test_a_job_on_a_machine_shows_its_label_and_system(self):
        runner = job_runner(self.ctx, self.links, {"runs-on": "windows-latest"}, RunnerOs.WINDOWS)

        self.assertEqual(
            (runner.label, runner.title, runner.icon, runner.href),
            ("windows-latest", "Windows: windows-latest", "windows", None),
        )

    def test_a_job_without_runs_on_shows_no_runner(self):
        self.assertIsNone(job_runner(self.ctx, self.links, {}, RunnerOs.NONE))

    def test_an_unknown_label_is_shown_raw_with_no_icon(self):
        runner = job_runner(self.ctx, self.links, {"runs-on": "pool"}, RunnerOs.UNKNOWN)

        self.assertEqual((runner.label, runner.title, runner.icon), ("pool", "Runner: pool", None))

    def test_an_expression_label_gets_the_variable_icon(self):
        runner = job_runner(self.ctx, self.links, {"runs-on": "${{ m.os }}"}, RunnerOs.EXPRESSION)

        self.assertEqual((runner.title, runner.icon), ("Expression: ${{ m.os }}", "variable"))

    def test_a_job_that_uses_a_local_action_links_to_the_page_of_the_action(self):
        job = {"uses": "./actions/a"}

        runner = job_runner(self.ctx, self.links, job, RunnerOs.NONE)

        self.assertEqual((runner.label, runner.href), ("a", "../actions/a.html"))

    def test_a_call_to_a_local_workflow_links_to_its_page(self):
        job = {"uses": "./.github/workflows/leaf.yml"}

        runner = job_runner(self.ctx, self.links, job, RunnerOs.NONE)

        self.assertEqual(
            (runner.label, runner.icon, runner.href), ("leaf", "workflow", "leaf.html")
        )

    def test_a_call_to_an_external_workflow_keeps_its_reference_and_has_no_link(self):
        job = {"uses": "other/repo/.github/workflows/x.yml@v1"}

        runner = job_runner(self.ctx, self.links, job, RunnerOs.NONE)

        self.assertEqual(runner.label, "other/repo/.github/workflows/x.yml@v1")
        self.assertEqual(runner.title, f"Calls the reusable workflow {runner.label}")


class RunnerIconsTests(unittest.TestCase):
    def test_one_icon_per_system_in_a_fixed_order(self):
        jobs = {
            "a": {"runs-on": "macos-latest"},
            "b": {"runs-on": "ubuntu-latest"},
            "c": {"runs-on": "ubuntu-22.04"},
        }
        job_os = {"a": RunnerOs.MACOS, "b": RunnerOs.LINUX, "c": RunnerOs.LINUX}

        icons = runner_icons(jobs, job_os)

        self.assertEqual([i.os for i in icons], ["linux", "macos"])
        self.assertEqual(icons[0].title, "Linux: ubuntu-22.04, ubuntu-latest")

    def test_jobs_with_no_listed_system_add_no_icon(self):
        jobs = {"a": {"runs-on": "${{ x }}"}, "b": {"uses": "./w.yml"}, "c": {"runs-on": "pool"}}
        job_os = {"a": RunnerOs.EXPRESSION, "b": RunnerOs.NONE, "c": RunnerOs.UNKNOWN}

        self.assertEqual(runner_icons(jobs, job_os), ())


if __name__ == "__main__":
    unittest.main()
