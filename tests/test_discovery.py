import unittest
from pathlib import PurePosixPath

from actions_atlas import ActionType, RunnerOs, SkippedKind
from actions_atlas._discovery import action_key, action_type, discover, runner_os, trigger_names
from helpers import FIXTURES, RepoCase, action


class ActionKeyTests(unittest.TestCase):
    def test_a_folder_below_the_actions_root_is_keyed_by_what_follows_it(self):
        self.assertEqual(action_key(PurePosixPath("actions/git/b")), "git/b")

    def test_a_folder_below_the_dotted_actions_root_is_keyed_by_what_follows_it(self):
        self.assertEqual(action_key(PurePosixPath(".github/actions/c")), "c")

    def test_any_other_folder_keeps_its_repository_path(self):
        self.assertEqual(action_key(PurePosixPath("tools/d")), "tools/d")

    def test_the_repository_root_is_a_dot(self):
        self.assertEqual(action_key(PurePosixPath(".")), ".")

    def test_the_actions_root_itself_keeps_its_repository_path(self):
        self.assertEqual(action_key(PurePosixPath("actions")), "actions")


class ActionTypeTests(unittest.TestCase):
    def test_composite_and_docker_are_kept(self):
        self.assertEqual(action_type("composite"), ActionType.COMPOSITE)
        self.assertEqual(action_type("docker"), ActionType.DOCKER)

    def test_every_node_version_is_node(self):
        for using in ("node", "node16", "node20"):
            with self.subTest(using):
                self.assertEqual(action_type(using), ActionType.NODE)

    def test_anything_else_is_unknown(self):
        self.assertEqual(action_type("mystery"), ActionType.UNKNOWN)
        self.assertEqual(action_type("nodejs"), ActionType.UNKNOWN)


class TriggerNamesTests(unittest.TestCase):
    def test_a_string_is_one_trigger(self):
        self.assertEqual(trigger_names("push"), ["push"])

    def test_a_list_keeps_its_order(self):
        self.assertEqual(trigger_names(["push", "pull_request"]), ["push", "pull_request"])

    def test_a_mapping_gives_its_keys(self):
        self.assertEqual(
            trigger_names({"push": {}, "workflow_call": None}), ["push", "workflow_call"]
        )

    def test_anything_else_gives_none(self):
        self.assertEqual(trigger_names(None), [])


class RunnerOsTests(unittest.TestCase):
    def test_each_system_is_recognised_in_a_string_label(self):
        cases = {
            "ubuntu-latest": RunnerOs.LINUX,
            "windows-2022": RunnerOs.WINDOWS,
            "macos-14": RunnerOs.MACOS,
        }
        for label, expected in cases.items():
            with self.subTest(label):
                self.assertEqual(runner_os({"runs-on": label}), expected)

    def test_labels_are_compared_in_lower_case(self):
        self.assertEqual(runner_os({"runs-on": ["self-hosted", "Windows"]}), RunnerOs.WINDOWS)

    def test_labels_inside_a_mapping_are_read(self):
        self.assertEqual(
            runner_os({"runs-on": {"group": "g", "labels": "macos-14"}}), RunnerOs.MACOS
        )
        self.assertEqual(runner_os({"runs-on": {"labels": ["linux", "x64"]}}), RunnerOs.LINUX)

    def test_an_expression_in_any_label_is_an_expression(self):
        self.assertEqual(runner_os({"runs-on": "${{ matrix.os }}"}), RunnerOs.EXPRESSION)
        self.assertEqual(
            runner_os({"runs-on": ["self-hosted", "${{ inputs.label }}"]}), RunnerOs.EXPRESSION
        )

    def test_a_job_that_calls_a_workflow_has_no_system(self):
        self.assertEqual(runner_os({"uses": "./.github/workflows/x.yml"}), RunnerOs.NONE)

    def test_a_job_without_runs_on_has_no_system(self):
        self.assertEqual(runner_os({}), RunnerOs.NONE)
        self.assertEqual(runner_os({"runs-on": None}), RunnerOs.NONE)

    def test_a_label_that_names_no_system_is_unknown(self):
        self.assertEqual(runner_os({"runs-on": "custom-pool"}), RunnerOs.UNKNOWN)

    def test_a_group_without_labels_is_unknown(self):
        self.assertEqual(runner_os({"runs-on": {"group": "only-a-group"}}), RunnerOs.UNKNOWN)


class ActionDiscoveryTests(RepoCase):
    def test_both_spellings_and_nested_groups_are_keyed_below_the_actions_root(self):
        found = self.discover(
            {
                "actions/a/action.yml": action(),
                "actions/git/b/action.yaml": action(),
                ".github/actions/c/action.yml": action(),
                "tools/d/action.yml": action(),
            }
        )

        self.assertEqual(list(found.actions), ["a", "c", "git/b", "tools/d"])
        self.assertEqual(found.actions["git/b"].source, "actions/git/b/action.yaml")
        self.assertEqual(found.actions["c"].source, ".github/actions/c/action.yml")

    def test_an_action_at_the_repository_root_has_the_dot_key(self):
        found = self.discover({"action.yml": action("node20")})

        self.assertEqual(list(found.actions), ["."])
        self.assertEqual(found.actions["."].source, "action.yml")

    def test_a_file_directly_in_the_actions_root_keeps_its_repository_path(self):
        found = self.discover({"actions/action.yml": action()})

        self.assertEqual(list(found.actions), ["actions"])

    def test_the_type_follows_runs_using(self):
        found = self.discover(
            {
                "a/action.yml": action("composite"),
                "b/action.yml": action("docker"),
                "c/action.yml": action("node20"),
                "e/action.yml": action("mystery"),
            }
        )

        self.assertEqual(
            {key: (a.type, a.using) for key, a in found.actions.items()},
            {
                "a": (ActionType.COMPOSITE, "composite"),
                "b": (ActionType.DOCKER, "docker"),
                "c": (ActionType.NODE, "node20"),
                "e": (ActionType.UNKNOWN, "mystery"),
            },
        )

    def test_excluded_folders_are_not_scanned_below_the_root(self):
        names = [".git", "node_modules", "__tests__", "fixtures", "testdata"]
        files = {f"x/{n}/action.yml": action() for n in names}
        files["x/keep/action.yml"] = action()

        found = self.discover(files)

        self.assertEqual(list(found.actions), ["x/keep"])

    def test_a_root_living_under_a_folder_called_fixtures_is_still_scanned(self):
        found = discover(FIXTURES / "full")

        self.assertIn("greet", found.actions)

    def test_a_file_without_runs_using_is_skipped_with_a_reason(self):
        found = self.discover(
            {
                "a/action.yml": "name: nothing\n",
                "b/action.yml": "runs: {}\n",
                "c/action.yml": "runs: composite\n",
                "d/action.yml": "- a list\n",
                "e/action.yml": action(),
            }
        )

        self.assertEqual(list(found.actions), ["e"])
        self.assertEqual(
            {s.path: s.reason for s in found.skipped},
            {
                "a/action.yml": "missing runs.using",
                "b/action.yml": "missing runs.using",
                "c/action.yml": "missing runs.using",
                "d/action.yml": "not a YAML mapping",
            },
        )

    def test_a_file_with_broken_yaml_is_skipped_with_the_parser_error(self):
        found = self.discover({"a/action.yml": "runs: [oops\n", "b/action.yml": action()})

        self.assertEqual(list(found.actions), ["b"])
        (skipped,) = found.skipped
        self.assertEqual((skipped.kind, skipped.path), (SkippedKind.ACTION, "a/action.yml"))
        self.assertTrue(skipped.reason.startswith("invalid YAML:"))

    def test_invalid_utf8_does_not_crash(self):
        self.write({"a/action.yml": action()})
        (self.root / "b").mkdir()
        (self.root / "b" / "action.yml").write_bytes(b"name: \xff\xfe\nruns: {using: composite}\n")

        found = discover(self.root)

        self.assertEqual(sorted(found.actions), ["a", "b"])

    def test_both_spellings_in_one_folder_keep_the_first_and_skip_the_other(self):
        found = self.discover({"a/action.yml": action(), "a/action.yaml": action()})

        self.assertEqual(list(found.actions), ["a"])
        self.assertEqual(found.skipped[0].path, "a/action.yaml")
        self.assertEqual(found.skipped[0].reason, "same folder as a/action.yml")

    def test_the_same_key_in_two_actions_roots_keeps_both(self):
        found = self.discover(
            {"actions/a/action.yml": action(), ".github/actions/a/action.yml": action()}
        )

        self.assertEqual(sorted(found.actions), ["a", "actions/a"])
        self.assertEqual(found.actions["a"].source, ".github/actions/a/action.yml")

    def test_inputs_and_outputs_pass_through(self):
        found = self.discover(
            {
                "a/action.yml": action(
                    extra="inputs:\n  x:\n    default: 1\n  y:\noutputs:\n  o:\n    value: v\n"
                )
            }
        )

        self.assertEqual(found.actions["a"].inputs, {"x": {"default": 1}, "y": {}})
        self.assertEqual(found.actions["a"].outputs, {"o": {"value": "v"}})

    def test_missing_inputs_and_outputs_are_empty(self):
        found = self.discover({"b/action.yml": action()})

        self.assertEqual(found.actions["b"].inputs, {})
        self.assertEqual(found.actions["b"].outputs, {})

    def test_the_name_and_description_are_stripped(self):
        found = self.discover(
            {"a/action.yml": "name: ' Greet '\ndescription: d\nruns: {using: node20}\n"}
        )

        self.assertEqual((found.actions["a"].name, found.actions["a"].description), ("Greet", "d"))


class WorkflowDiscoveryTests(RepoCase):
    def test_only_files_directly_in_the_workflows_folder_count(self):
        found = self.discover(
            {
                ".github/workflows/a.yml": "on: push\njobs: {}\n",
                ".github/workflows/b.yaml": "on: push\njobs: {}\n",
                ".github/workflows/c.txt": "on: push\n",
                ".github/workflows/sub/d.yml": "on: push\n",
            }
        )

        self.assertEqual(list(found.workflows), ["a", "b"])
        self.assertEqual(found.workflows["b"].source, ".github/workflows/b.yaml")

    def test_a_string_on_is_one_trigger(self):
        workflow = self.workflow("on: push\n")

        self.assertEqual((workflow.on, workflow.triggers), ("push", ["push"]))

    def test_a_list_on_gives_the_triggers_in_order(self):
        workflow = self.workflow("on: [push, pull_request]\n")

        self.assertEqual(workflow.triggers, ["push", "pull_request"])

    def test_a_mapping_on_gives_its_keys_and_keeps_its_content(self):
        workflow = self.workflow("on:\n  push:\n    branches: [main]\n  workflow_call:\n")

        self.assertEqual(workflow.triggers, ["push", "workflow_call"])
        self.assertEqual(workflow.on["push"], {"branches": ["main"]})

    def test_the_on_key_is_not_lost_to_the_yaml_boolean(self):
        workflow = self.workflow("on: push\njobs: {}\n")

        dumped = workflow.to_dict()
        self.assertEqual(dumped["on"], "push")
        self.assertNotIn("true", dumped)
        self.assertNotIn("True", dumped)

    def test_workflow_call_in_any_form_makes_a_workflow_reusable(self):
        found = self.discover(
            {
                ".github/workflows/a.yml": "on: workflow_call\n",
                ".github/workflows/b.yml": "on: [push, workflow_call]\n",
                ".github/workflows/c.yml": "on:\n  workflow_call:\n    inputs: {}\n",
                ".github/workflows/d.yml": "on: push\n",
                ".github/workflows/e.yml": "jobs: {}\n",
            }
        )

        flags = {key: workflow.reusable for key, workflow in found.workflows.items()}
        self.assertEqual(flags, {"a": True, "b": True, "c": True, "d": False, "e": False})

    def test_a_broken_workflow_is_skipped(self):
        found = self.discover(
            {".github/workflows/a.yml": "on: [push\n", ".github/workflows/b.yml": "on: push\n"}
        )

        self.assertEqual(list(found.workflows), ["b"])
        self.assertEqual(found.skipped[0].kind, SkippedKind.WORKFLOW)
        self.assertTrue(found.skipped[0].reason.startswith("invalid YAML:"))

    def test_both_spellings_of_one_workflow_keep_the_first_and_skip_the_other(self):
        found = self.discover(
            {".github/workflows/a.yml": "on: push\n", ".github/workflows/a.yaml": "on: push\n"}
        )

        self.assertEqual(list(found.workflows), ["a"])
        self.assertEqual(found.skipped[0].reason, "same key as .github/workflows/a.yaml")

    def test_every_job_is_given_its_system(self):
        workflow = self.workflow(
            """
            on: push
            jobs:
              a: {runs-on: ubuntu-latest}
              b: {runs-on: [self-hosted, Windows]}
              f: {uses: ./.github/workflows/x.yml}
            """
        )

        self.assertEqual(
            {j: job["os"] for j, job in workflow.jobs.items()},
            {
                "a": RunnerOs.LINUX,
                "b": RunnerOs.WINDOWS,
                "f": RunnerOs.NONE,
            },
        )

    def test_a_job_keeps_its_runs_on_as_written(self):
        workflow = self.workflow("on: push\njobs:\n  c: {runs-on: {group: g, labels: macos-14}}\n")

        self.assertEqual(workflow.jobs["c"]["runs-on"], {"group": "g", "labels": "macos-14"})

    def test_the_systems_of_a_workflow_are_distinct_and_in_order_of_appearance(self):
        workflow = self.workflow(
            "on: push\njobs:\n  a: {runs-on: macos-14}\n  b: {runs-on: ubuntu-latest}\n"
            "  c: {runs-on: macos-13}\n  d: {}\n"
        )

        self.assertEqual(workflow.os, [RunnerOs.MACOS, RunnerOs.LINUX, RunnerOs.NONE])

    def test_a_job_that_is_empty_or_not_a_mapping_has_no_system(self):
        workflow = self.workflow("on: push\njobs:\n  a: {}\n  b:\n")

        self.assertEqual([job["os"] for job in workflow.jobs.values()], [RunnerOs.NONE] * 2)

    def test_the_other_workflow_fields_pass_through(self):
        workflow = self.workflow(
            "name: Wf\non: push\npermissions: {contents: read}\nconcurrency: grp\njobs: {}\n"
        )

        self.assertEqual(
            (workflow.name, workflow.permissions, workflow.concurrency, workflow.source),
            ("Wf", {"contents": "read"}, "grp", ".github/workflows/w.yml"),
        )

    def test_the_leading_comment_is_read_from_the_file(self):
        workflow = self.workflow("# Builds it.\non: push\n")

        self.assertEqual(workflow.leading_comment, "Builds it.")


class OrderingTests(RepoCase):
    def test_actions_and_workflows_are_sorted_by_key_and_actions_are_skipped_first(self):
        found = self.discover(
            {
                "b/action.yml": action(),
                "a/action.yml": action(),
                "c/action.yml": "runs: {}\n",
                ".github/workflows/z.yml": "on: push\n",
                ".github/workflows/y.yml": "on: [push\n",
            }
        )

        self.assertEqual(list(found.actions), ["a", "b"])
        self.assertEqual(
            [s.kind for s in found.skipped], [SkippedKind.ACTION, SkippedKind.WORKFLOW]
        )


if __name__ == "__main__":
    unittest.main()
