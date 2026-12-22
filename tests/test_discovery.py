import unittest
from pathlib import PurePosixPath
from unittest import mock

from actions_atlas import ActionType, RunnerOs, SkippedKind, read_repository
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

    def test_a_job_without_runs_on_has_no_system(self):
        self.assertEqual(runner_os({}), RunnerOs.NONE)
        self.assertEqual(runner_os({"runs-on": None}), RunnerOs.NONE)

    def test_a_label_that_names_no_system_is_unknown(self):
        self.assertEqual(runner_os({"runs-on": "custom-pool"}), RunnerOs.UNKNOWN)

    def test_a_group_without_labels_is_unknown(self):
        self.assertEqual(runner_os({"runs-on": {"group": "only-a-group"}}), RunnerOs.UNKNOWN)


class ActionDiscoveryTests(RepoCase):
    def test_nested_groups_are_keyed_below_the_actions_root(self):
        found = self.discover(
            {
                "actions/a/action.yml": action(),
                "actions/git/b/action.yml": action(),
                ".github/actions/c/action.yml": action(),
                "tools/d/action.yml": action(),
            }
        )

        self.assertEqual(list(found.actions), ["a", "c", "git/b", "tools/d"])

    def test_an_action_file_may_use_the_yaml_spelling(self):
        found = self.discover({"actions/git/b/action.yaml": action()})

        self.assertEqual(found.actions["git/b"].source, "actions/git/b/action.yaml")

    def test_an_action_at_the_repository_root_has_the_dot_key(self):
        found = self.discover({"action.yml": action("node20")})

        self.assertEqual(list(found.actions), ["."])
        self.assertEqual(found.actions["."].source, "action.yml")

    def test_a_file_directly_in_the_actions_root_keeps_its_repository_path(self):
        found = self.discover({"actions/action.yml": action()})

        self.assertEqual(list(found.actions), ["actions"])

    def test_a_runs_using_with_surrounding_spaces_is_trimmed(self):
        found = self.discover({"a/action.yml": "runs: {using: ' composite '}\n"})

        action_ = found.actions["a"]
        self.assertEqual((action_.type, action_.using), (ActionType.COMPOSITE, "composite"))
        self.assertEqual(action_.runs["using"], " composite ")

    def test_a_blank_runs_using_is_missing(self):
        found = self.discover({"a/action.yml": "runs: {using: '  '}\n"})

        self.assertEqual(
            [(item.path, item.reason) for item in found.skipped],
            [("a/action.yml", "missing runs.using")],
        )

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

    def test_a_declared_list_replaces_the_default_folders(self):
        self.write({"x/fixtures/action.yml": action(), "x/dist/action.yml": action()})

        found = discover(self.root, ["dist"])

        self.assertEqual(list(found.actions), ["x/fixtures"])

    def test_a_declared_name_is_excluded_at_any_depth(self):
        self.write(
            {
                "dist/action.yml": action(),
                "a/b/dist/action.yml": action(),
                "a/ok/action.yml": action(),
            }
        )

        found = discover(self.root, ["dist"])

        self.assertEqual(list(found.actions), ["a/ok"])

    def test_a_declared_path_is_excluded_only_from_the_repository_root(self):
        self.write(
            {
                "docs/examples/action.yml": action(),
                "docs/examples/inner/action.yml": action(),
                "other/docs/examples/action.yml": action(),
            }
        )

        found = discover(self.root, ["docs/examples"])

        self.assertEqual(list(found.actions), ["other/docs/examples"])

    def test_a_root_path_of_one_name_leaves_deeper_folders_of_that_name(self):
        self.write({"examples/action.yml": action(), "docs/examples/action.yml": action()})

        found = discover(self.root, ["./examples"])

        self.assertEqual(list(found.actions), ["docs/examples"])

    def test_the_git_folder_is_left_out_even_when_the_list_is_empty(self):
        self.write({".git/x/action.yml": action(), "ok/action.yml": action()})

        found = discover(self.root, [])

        self.assertEqual(list(found.actions), ["ok"])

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

    def test_the_same_short_key_in_two_actions_roots_gives_both_their_folder_path(self):
        found = self.discover(
            {"actions/a/action.yml": action(), ".github/actions/a/action.yml": action()}
        )

        self.assertEqual(sorted(found.actions), [".github/actions/a", "actions/a"])
        self.assertEqual(found.actions["actions/a"].source, "actions/a/action.yml")

    def test_a_fallback_key_that_equals_another_short_key_loses_no_action(self):
        found = self.discover(
            {"actions/tools/x/action.yml": action(), "tools/x/action.yml": action()}
        )

        self.assertEqual(sorted(found.actions), ["actions/tools/x", "tools/x"])
        self.assertEqual(found.skipped, [])

    def test_a_key_still_taken_after_the_fallback_skips_the_later_folder_with_a_reason(self):
        found = self.discover(
            {
                "actions/a/x/action.yml": action(),
                "a/x/action.yml": action(),
                "actions/actions/a/x/action.yml": action(),
            }
        )

        self.assertEqual(sorted(found.actions), ["a/x", "actions/a/x"])
        self.assertEqual(found.skipped[0].path, "actions/actions/a/x/action.yml")
        self.assertEqual(
            found.skipped[0].reason, "key actions/a/x is already used by actions/a/x/action.yml"
        )

    def test_a_short_key_that_is_unique_stays_short(self):
        found = self.discover(
            {"actions/a/action.yml": action(), ".github/actions/b/action.yml": action()}
        )

        self.assertEqual(list(found.actions), ["a", "b"])

    def test_the_keys_do_not_depend_on_the_order_the_files_are_found_in(self):
        files = {
            "actions/tools/x/action.yml": action(),
            "tools/x/action.yml": action(),
            "actions/a/x/action.yml": action(),
            "a/x/action.yml": action(),
        }
        self.write(files)
        found = sorted(self.root.rglob("action.yml"))

        keys = []
        for ordered in (found, found[::-1]):
            with mock.patch("actions_atlas._discovery.find_action_files", return_value=ordered):
                keys.append({key: a.source for key, a in discover(self.root).actions.items()})

        self.assertEqual(keys[0], keys[1])

    def test_the_other_spelling_is_skipped_even_when_the_yml_is_invalid(self):
        found = self.discover({"a/action.yml": "runs: {}\n", "a/action.yaml": action()})

        self.assertEqual(found.actions, {})
        self.assertEqual(
            [(s.path, s.reason) for s in found.skipped],
            [
                ("a/action.yml", "missing runs.using"),
                ("a/action.yaml", "same folder as a/action.yml"),
            ],
        )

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

    def test_a_workflow_is_shared_when_it_can_be_called_and_is_not_marked(self):
        found = self.discover(
            {
                ".github/workflows/a.yml": "on: workflow_call\n",
                ".github/workflows/b.yml": "on: [push, workflow_call]\n",
                ".github/workflows/c.yml": "# atlas: repository\non: workflow_call\n",
                ".github/workflows/d.yml": "on: push\n",
            }
        )

        scopes = {key: str(workflow.scope) for key, workflow in found.workflows.items()}
        self.assertEqual(
            scopes, {"a": "shared", "b": "shared", "c": "repository", "d": "repository"}
        )
        self.assertTrue(found.workflows["c"].reusable)

    def test_a_broken_workflow_is_skipped(self):
        found = self.discover(
            {".github/workflows/a.yml": "on: [push\n", ".github/workflows/b.yml": "on: push\n"}
        )

        self.assertEqual(list(found.workflows), ["b"])
        self.assertEqual(found.skipped[0].kind, SkippedKind.WORKFLOW)
        self.assertTrue(found.skipped[0].reason.startswith("invalid YAML:"))

    def test_both_spellings_of_one_workflow_keep_the_yml_and_skip_the_yaml(self):
        found = self.discover(
            {".github/workflows/a.yml": "on: push\n", ".github/workflows/a.yaml": "on: push\n"}
        )

        self.assertEqual(found.workflows["a"].source, ".github/workflows/a.yml")
        self.assertEqual(found.skipped[0].path, ".github/workflows/a.yaml")
        self.assertEqual(found.skipped[0].reason, "same key as .github/workflows/a.yml")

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
            workflow.job_os,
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

        self.assertEqual(list(workflow.job_os.values()), [RunnerOs.NONE] * 2)

    def test_the_jobs_are_kept_as_written_without_a_derived_os(self):
        workflow = self.workflow("on: push\njobs:\n  a: {runs-on: ubuntu-latest}\n")

        self.assertEqual(workflow.jobs, {"a": {"runs-on": "ubuntu-latest"}})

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


class TolerantReadingTests(RepoCase):
    WRONG_TYPES = (
        "on: 5\njobs: 5\n",
        "on: [1, {a: b}]\njobs: [x]\n",
        "on: push\njobs:\n  a: 5\n  b: [x]\n  c:\n",
        "on: push\njobs:\n  a: {runs-on: 5, steps: 5}\n",
        "on: push\njobs:\n  a: {runs-on: [1, {x: y}, null], steps: [5, null, [x]]}\n",
        "on: push\njobs:\n  a: {uses: 5, with: 5, needs: 5}\n",
        "on: push\njobs:\n  a: {runs-on: x, steps: [{uses: 5, with: [x]}, {uses: [a]}, {run: 5}]}\n",
        "on: push\njobs:\n  a: {runs-on: x, steps: [{uses: actions/upload-artifact@v4, with: {name: [a], if: {b: c}}}]}\n",
        "on: push\njobs:\n  a: {runs-on: x, steps: [{uses: actions/download-artifact@v4, with: {name: {a: b}, pattern: [x]}}]}\n",
        "on: {workflow_call: 5}\njobs: {}\n",
        "on: {workflow_call: {inputs: [x]}}\njobs: {}\n",
        "on: {workflow_call: {inputs: {x: 5}}}\njobs: {}\n",
        "on: push\npermissions: 5\nconcurrency: [x]\nname: [x]\njobs: {}\n",
        "jobs:\n  a: {uses: ./.github/workflows/w.yml, with: [x]}\n",
        "on: push\njobs:\n  a: {runs-on: x, steps: [{uses: ./actions/a, with: 5}]}\n",
    )

    def test_a_workflow_with_values_of_the_wrong_type_never_stops_the_run(self):
        for text in self.WRONG_TYPES:
            with self.subTest(text):
                self.write({".github/workflows/w.yml": text, "actions/a/action.yml": action()})

                model = read_repository(self.root, repository="o/r")

                self.assertIn("w", model.workflows)

    def test_an_action_with_values_of_the_wrong_type_never_stops_the_run(self):
        for body in (
            "runs: {using: composite, steps: 5}\ninputs: 5\noutputs: [x]\nname: [x]\n",
            "runs: {using: composite, steps: [5, null, {uses: 3}, {uses: [a]}]}\n",
            "runs: {using: composite, steps: [{uses: ./actions/a, with: 5}]}\ninputs: {x: 5}\n",
        ):
            with self.subTest(body):
                self.write({"actions/a/action.yml": body})
                self.write(
                    {
                        ".github/workflows/w.yml": "on: push\njobs:\n  j:\n    runs-on: x\n    steps:\n      - uses: ./actions/a\n"
                    }
                )

                model = read_repository(self.root, repository="o/r")

                self.assertIn("a", model.actions)

    def test_an_action_that_fails_unexpectedly_is_skipped_with_the_error(self):
        self.write({"a/action.yml": action(), "b/action.yml": action()})

        with mock.patch(
            "actions_atlas._discovery.build_action", side_effect=[KeyError("k"), mock.DEFAULT]
        ):
            found = discover(self.root)

        self.assertEqual(found.skipped[0].path, "a/action.yml")
        self.assertEqual(found.skipped[0].reason, "unexpected KeyError: 'k'")
        self.assertEqual(list(found.actions), ["b"])

    def test_a_workflow_that_fails_unexpectedly_is_skipped_with_the_error(self):
        self.write(
            {".github/workflows/a.yml": "on: push\n", ".github/workflows/b.yml": "on: push\n"}
        )

        with mock.patch(
            "actions_atlas._discovery.build_workflow", side_effect=[ValueError("v"), mock.DEFAULT]
        ):
            found = discover(self.root)

        self.assertEqual(found.skipped[0].reason, "unexpected ValueError: v")
        self.assertEqual(list(found.workflows), ["b"])

    def test_a_file_whose_alias_refers_to_itself_is_skipped(self):
        found = self.discover({".github/workflows/w.yml": "on: push\nx: &a [*a]\njobs: {}\n"})

        self.assertEqual(found.workflows, {})
        self.assertEqual(found.skipped[0].reason, "an alias refers to the node that contains it")

    def test_an_action_whose_alias_refers_to_itself_is_skipped(self):
        found = self.discover({"a/action.yml": "runs: {using: composite}\nx: &a [*a]\n"})

        self.assertEqual(found.actions, {})
        self.assertEqual(found.skipped[0].path, "a/action.yml")


class Yaml12WorkflowTests(RepoCase):
    def test_a_job_named_on_keeps_its_name(self):
        workflow = self.workflow("on: push\njobs:\n  on:\n    runs-on: ubuntu-latest\n")

        self.assertEqual(list(workflow.jobs), ["on"])

    def test_a_boolean_looking_environment_value_stays_text(self):
        workflow = self.workflow(
            "on: push\njobs:\n  a:\n    runs-on: x\n    env:\n      GO111MODULE: on\n      MODE: 0755\n"
        )

        self.assertEqual(workflow.jobs["a"]["env"], {"GO111MODULE": "on", "MODE": 755})

    def test_a_boolean_looking_matrix_entry_stays_text(self):
        workflow = self.workflow(
            "on: push\njobs:\n  a:\n    runs-on: x\n    strategy:\n      matrix:\n        branch: [no]\n"
        )

        self.assertEqual(workflow.jobs["a"]["strategy"]["matrix"]["branch"], ["no"])

    def test_the_on_key_with_a_yaml_1_1_boolean_looking_trigger_list_is_read(self):
        workflow = self.workflow("on:\n  push:\n    branches: [no, off]\n")

        self.assertEqual(workflow.on["push"]["branches"], ["no", "off"])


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
