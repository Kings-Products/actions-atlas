import json
import unittest
from unittest import mock

from actions_atlas import (
    ConfigError,
    Edge,
    Handoff,
    HandoffKind,
    RunnerOs,
    SkippedKind,
    read_repository,
)
from actions_atlas._handoffs import Engine
from helpers import FIXTURES, RepoCase


class ExcludeConfigTests(RepoCase):
    def test_the_exclude_list_of_the_config_replaces_the_default_folders(self):
        model = self.read(
            {
                "actions-atlas.yml": "exclude: [build]\n",
                "build/a/action.yml": "runs: {using: composite}\n",
                "fixtures/b/action.yml": "runs: {using: composite}\n",
            }
        )

        self.assertEqual(list(model.actions), ["fixtures/b"])


class ActionRuleTests(RepoCase):
    RULE = "handoffs:\n  - {action: %s, role: exit, kind: k, name: n}\n"

    def test_a_rule_naming_an_action_that_cannot_be_read_does_not_fail_the_run(self):
        model = self.read(
            {
                "actions-atlas.yml": self.RULE % "broken",
                "broken/action.yml": "a: [\n",
            }
        )

        self.assertEqual([item.path for item in model.skipped], ["broken/action.yml"])

    def test_a_skipped_workflow_does_not_stand_for_an_action_a_rule_names(self):
        with self.assertRaisesRegex(ConfigError, "matches no action"):
            self.read(
                {
                    "actions-atlas.yml": self.RULE % ".github/workflows",
                    ".github/workflows/w.yml": "a: [\n",
                }
            )


class FullFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = read_repository(FIXTURES / "full", repository="Fixture/Repo")

    def test_the_actions_are_keyed_and_sorted(self):
        self.assertEqual(list(self.model.actions), [".", "dock", "git/publish", "greet", "pack"])

    def test_files_that_cannot_be_used_are_skipped_with_their_reason(self):
        self.assertEqual(
            {(s.kind, s.path): s.reason.split(":")[0] for s in self.model.skipped},
            {
                (SkippedKind.ACTION, "actions/broken/action.yml"): "invalid YAML",
                (SkippedKind.ACTION, "actions/noruns/action.yml"): "missing runs.using",
                (SkippedKind.WORKFLOW, ".github/workflows/bad.yml"): "invalid YAML",
            },
        )

    def test_the_workflows_are_keyed_and_sorted(self):
        self.assertEqual(list(self.model.workflows), ["call", "ci", "push", "reusable"])

    def test_only_workflows_that_declare_workflow_call_are_reusable(self):
        self.assertEqual(
            {key: workflow.reusable for key, workflow in self.model.workflows.items()},
            {"call": True, "ci": False, "push": False, "reusable": True},
        )

    def test_the_leading_comment_of_a_workflow_is_its_description(self):
        workflows = self.model.workflows

        self.assertEqual(
            workflows["ci"].leading_comment.splitlines()[0],
            "Builds, tests and releases the project.",
        )
        self.assertEqual(
            workflows["reusable"].leading_comment, "Uploads one artifact named by its input."
        )

    def test_the_systems_of_a_workflow_follow_its_jobs(self):
        self.assertEqual(
            self.model.workflows["ci"].os,
            [
                RunnerOs.LINUX,
                RunnerOs.WINDOWS,
                RunnerOs.EXPRESSION,
                RunnerOs.MACOS,
                RunnerOs.UNKNOWN,
            ],
        )

    def test_used_by_follows_relative_and_own_repository_references(self):
        self.assertEqual(
            self.model.used_by,
            {
                "action:.": ["workflow:push"],
                "action:git/publish": ["workflow:ci"],
                "action:greet": ["action:git/publish", "workflow:ci"],
                "action:pack": ["workflow:ci"],
                "workflow:reusable": ["workflow:call"],
            },
        )

    def test_the_main_workflow_has_an_edge_from_build_to_test(self):
        edges = self.model.workflows["ci"].handoffs.edges

        self.assertEqual(edges, [Edge("build", "test", ("bin",), ("sha", "version"))])

    def test_the_main_workflow_exits_in_step_order(self):
        exits = self.model.workflows["ci"].handoffs.exits

        self.assertEqual(
            [(e.job, e.kind, e.name, e.via) for e in exits],
            [
                ("build", HandoffKind.RUN_ARTIFACT, "pack-out", "pack"),
                ("release", HandoffKind.RELEASE_ASSET, "release assets", "git/publish"),
                ("release", HandoffKind.RELEASE_ASSET, "files attached to the release", "step"),
                ("docs", HandoffKind.PAGES, "GitHub Pages artifact", "step"),
                ("docs", HandoffKind.PAGES, "GitHub Pages deployment", "step"),
                ("unlabelled", HandoffKind.RELEASE_ASSET, "files attached to the release", "step"),
            ],
        )

    def test_the_main_workflow_has_one_entry_from_its_repository_rules(self):
        entries = self.model.workflows["ci"].handoffs.entries

        self.assertEqual(entries, [Handoff("release", "release-asset", "previous release", "step")])

    def test_a_calling_workflow_takes_the_exits_of_the_workflow_it_calls(self):
        exits = self.model.workflows["call"].handoffs.exits

        self.assertEqual(
            exits,
            [
                Handoff(
                    "inner",
                    "run-artifact",
                    "${{ inputs.label }}",
                    "workflow reusable",
                    uncertain=True,
                )
            ],
        )

    def test_a_reusable_workflow_keeps_its_inputs_unresolved(self):
        handoffs = self.model.workflows["reusable"].handoffs

        self.assertEqual(handoffs.exits[0].name, "${{ inputs.name }}")
        self.assertEqual(handoffs.entries[0].via, "step")


class ReadRepositoryTests(RepoCase):
    def test_a_folder_that_is_not_a_git_repository_has_no_version_or_ref(self):
        model = self.read({"action.yml": "runs: {using: node20}\n"})

        self.assertEqual((model.version, model.ref), (None, None))

    def test_a_fixture_folder_inside_another_repository_does_not_report_that_repository(self):
        model = read_repository(FIXTURES / "full")

        self.assertEqual((model.repository, model.version, model.ref), (None, None, None))

    def test_a_workflow_whose_handoffs_fail_unexpectedly_is_skipped_and_the_rest_is_read(self):
        original = Engine._scan_job

        def scan_job(engine, job_id, *args):
            if job_id == "bad":
                raise RuntimeError("boom")
            return original(engine, job_id, *args)

        with mock.patch.object(Engine, "_scan_job", scan_job):
            model = self.read(
                {
                    ".github/workflows/a.yml": "on: push\njobs:\n  ok: {runs-on: x}\n",
                    ".github/workflows/b.yml": "on: push\njobs:\n  bad: {runs-on: x}\n",
                    ".github/workflows/c.yml": "on: push\njobs:\n  call:\n    uses: ./.github/workflows/b.yml\n",
                }
            )

        self.assertEqual(list(model.workflows), ["a", "c"])
        self.assertEqual(
            [(s.path, s.kind, s.reason) for s in model.skipped],
            [(".github/workflows/b.yml", SkippedKind.WORKFLOW, "unexpected RuntimeError: boom")],
        )

    def test_the_given_repository_name_is_kept_as_written(self):
        model = self.read({}, repository="Own/Repo")

        self.assertEqual(model.repository, "Own/Repo")

    def test_every_workflow_gets_its_handoffs(self):
        model = self.read(
            {
                ".github/workflows/a.yml": "on: push\njobs:\n  x:\n    runs-on: ubuntu-latest\n"
                "    steps:\n      - uses: actions/upload-artifact@v4\n",
                ".github/workflows/b.yml": "on: push\n",
            }
        )

        self.assertEqual(len(model.workflows["a"].handoffs.exits), 1)
        self.assertEqual(model.workflows["b"].handoffs.exits, [])

    def test_the_dump_of_the_fixture_repository_is_json_ready(self):
        model = read_repository(FIXTURES / "full")

        json.dumps(model.to_dict())


if __name__ == "__main__":
    unittest.main()
