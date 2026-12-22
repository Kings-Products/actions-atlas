import unittest

from actions_atlas.reader import read_repository
from helpers import FIXTURES, RepoCase, action


class ActionDiscoveryTests(RepoCase):
    def test_both_spellings_and_nested_groups_use_the_folder_below_the_actions_root(self):
        model = self.read(
            {
                "actions/a/action.yml": action(),
                "actions/git/b/action.yaml": action(),
                ".github/actions/c/action.yml": action(),
                "tools/d/action.yml": action(),
            }
        )
        self.assertEqual(list(model.actions), ["a", "c", "git/b", "tools/d"])
        self.assertEqual(model.actions["git/b"].source, "actions/git/b/action.yaml")
        self.assertEqual(model.actions["c"].source, ".github/actions/c/action.yml")

    def test_root_action_has_the_dot_key(self):
        model = self.read({"action.yml": action("node20")})
        self.assertEqual(list(model.actions), ["."])
        self.assertEqual(model.actions["."].source, "action.yml")

    def test_a_file_directly_in_the_actions_root_keeps_its_repository_path(self):
        model = self.read({"actions/action.yml": action()})
        self.assertEqual(list(model.actions), ["actions"])

    def test_type_follows_runs_using(self):
        model = self.read(
            {
                "a/action.yml": action("composite"),
                "b/action.yml": action("docker"),
                "c/action.yml": action("node20"),
                "d/action.yml": action("node16"),
                "e/action.yml": action("mystery"),
            }
        )
        types = {key: (a.type, a.using) for key, a in model.actions.items()}
        self.assertEqual(
            types,
            {
                "a": ("composite", "composite"),
                "b": ("docker", "docker"),
                "c": ("node", "node20"),
                "d": ("node", "node16"),
                "e": ("unknown", "mystery"),
            },
        )

    def test_excluded_folders_are_not_scanned_below_the_root(self):
        names = [".git", "node_modules", "__tests__", "fixtures", "testdata"]
        files = {f"x/{n}/action.yml": action() for n in names}
        files["x/keep/action.yml"] = action()
        self.assertEqual(list(self.read(files).actions), ["x/keep"])

    def test_a_root_living_under_a_folder_called_fixtures_is_still_scanned(self):
        model = read_repository(FIXTURES / "full")
        self.assertIn("greet", model.actions)

    def test_a_file_without_runs_using_is_skipped_with_a_reason(self):
        model = self.read(
            {
                "a/action.yml": "name: nothing\n",
                "b/action.yml": "runs: {}\n",
                "c/action.yml": "runs: composite\n",
                "d/action.yml": "- a list\n",
                "e/action.yml": action(),
            }
        )
        self.assertEqual(list(model.actions), ["e"])
        reasons = {s.path: s.reason for s in model.skipped}
        self.assertEqual(reasons["a/action.yml"], "missing runs.using")
        self.assertEqual(reasons["b/action.yml"], "missing runs.using")
        self.assertEqual(reasons["c/action.yml"], "missing runs.using")
        self.assertEqual(reasons["d/action.yml"], "not a YAML mapping")

    def test_broken_yaml_is_skipped_with_the_parser_error(self):
        model = self.read({"a/action.yml": "runs: [oops\n", "b/action.yml": action()})
        self.assertEqual(list(model.actions), ["b"])
        (skipped,) = model.skipped
        self.assertEqual((skipped.kind, skipped.path), ("action", "a/action.yml"))
        self.assertTrue(skipped.reason.startswith("invalid YAML:"))

    def test_invalid_utf8_does_not_crash(self):
        self.write({"a/action.yml": action()})
        (self.root / "b").mkdir()
        (self.root / "b" / "action.yml").write_bytes(b"name: \xff\xfe\nruns: {using: composite}\n")
        model = read_repository(self.root)
        self.assertEqual(sorted(model.actions), ["a", "b"])

    def test_both_spellings_in_one_folder_keep_the_first_and_report_the_other(self):
        model = self.read({"a/action.yml": action(), "a/action.yaml": action()})
        self.assertEqual(list(model.actions), ["a"])
        self.assertEqual(model.skipped[0].path, "a/action.yaml")

    def test_same_key_in_two_actions_roots_keeps_both(self):
        model = self.read(
            {"actions/a/action.yml": action(), ".github/actions/a/action.yml": action()}
        )
        self.assertEqual(sorted(model.actions), ["a", "actions/a"])
        self.assertEqual(model.actions["a"].source, ".github/actions/a/action.yml")

    def test_inputs_and_outputs_pass_through_and_default_to_empty(self):
        model = self.read(
            {
                "a/action.yml": action(
                    extra="inputs:\n  x:\n    default: 1\n  y:\noutputs:\n  o:\n    value: v\n"
                ),
                "b/action.yml": action(),
            }
        )
        self.assertEqual(model.actions["a"].inputs, {"x": {"default": 1}, "y": {}})
        self.assertEqual(model.actions["a"].outputs, {"o": {"value": "v"}})
        self.assertEqual(model.actions["b"].inputs, {})

    def test_yaml_dates_and_odd_keys_stay_json_serialisable(self):
        import json

        model = self.read(
            {"a/action.yml": action(extra="inputs:\n  d:\n    default: 2024-01-02\n")}
        )
        self.assertEqual(model.actions["a"].inputs["d"]["default"], "2024-01-02")
        json.dumps(model.to_dict())


class WorkflowDiscoveryTests(RepoCase):
    def test_only_files_directly_in_the_workflows_folder_count(self):
        model = self.read(
            {
                ".github/workflows/a.yml": "on: push\njobs: {}\n",
                ".github/workflows/b.yaml": "on: push\njobs: {}\n",
                ".github/workflows/c.txt": "on: push\n",
                ".github/workflows/sub/d.yml": "on: push\n",
            }
        )
        self.assertEqual(list(model.workflows), ["a", "b"])
        self.assertEqual(model.workflows["b"].source, ".github/workflows/b.yaml")

    def test_on_as_a_string_a_list_and_a_mapping(self):
        model = self.read(
            {
                ".github/workflows/s.yml": "on: push\n",
                ".github/workflows/l.yml": "on: [push, pull_request]\n",
                ".github/workflows/m.yml": "on:\n  push:\n    branches: [main]\n  workflow_call:\n",
            }
        )
        self.assertEqual(model.workflows["s"].triggers, ["push"])
        self.assertEqual(model.workflows["l"].triggers, ["push", "pull_request"])
        self.assertEqual(model.workflows["m"].triggers, ["push", "workflow_call"])
        self.assertEqual(model.workflows["s"].on, "push")
        self.assertEqual(model.workflows["m"].on["push"], {"branches": ["main"]})

    def test_the_on_key_is_not_lost_to_the_yaml_boolean(self):
        model = self.read({".github/workflows/w.yml": "on: push\njobs: {}\n"})
        dumped = model.to_dict()["workflows"]["w"]
        self.assertEqual(dumped["on"], "push")
        self.assertNotIn("true", dumped)
        self.assertNotIn("True", dumped)

    def test_reusable_means_workflow_call_in_any_form(self):
        model = self.read(
            {
                ".github/workflows/a.yml": "on: workflow_call\n",
                ".github/workflows/b.yml": "on: [push, workflow_call]\n",
                ".github/workflows/c.yml": "on:\n  workflow_call:\n    inputs: {}\n",
                ".github/workflows/d.yml": "on: push\n",
                ".github/workflows/e.yml": "jobs: {}\n",
            }
        )
        flags = {k: w.reusable for k, w in model.workflows.items()}
        self.assertEqual(flags, {"a": True, "b": True, "c": True, "d": False, "e": False})

    def test_broken_workflow_is_skipped(self):
        model = self.read(
            {".github/workflows/a.yml": "on: [push\n", ".github/workflows/b.yml": "on: push\n"}
        )
        self.assertEqual(list(model.workflows), ["b"])
        self.assertEqual(model.skipped[0].kind, "workflow")
        self.assertTrue(model.skipped[0].reason.startswith("invalid YAML:"))

    def test_leading_comment_before_the_first_key(self):
        workflow = self.workflow(
            """
            # Builds the thing.
            # On two lines.
            #
            # Second paragraph.

            name: w
            on: push
            """
        )
        self.assertEqual(
            workflow.leading_comment, "Builds the thing. On two lines.\n\nSecond paragraph."
        )

    def test_leading_comment_right_after_name(self):
        workflow = self.workflow("name: w\n\n# Described here.\n\non: push\n")
        self.assertEqual(workflow.leading_comment, "Described here.")

    def test_comments_further_down_are_not_a_description(self):
        workflow = self.workflow("on: push\n# not a description\njobs: {}\n")
        self.assertIsNone(workflow.leading_comment)

    def test_licence_headers_and_tool_directives_are_not_descriptions(self):
        workflow = self.workflow(
            """
            # yaml-language-server: $schema=x
            # Copyright 2024 Someone. Licensed under the Apache License.
            # ----------
            # Real description.
            on: push
            """
        )
        self.assertEqual(workflow.leading_comment, "Real description.")

    def test_runs_on_string_list_mapping_and_expression(self):
        workflow = self.workflow(
            """
            on: push
            jobs:
              a: {runs-on: ubuntu-latest}
              b: {runs-on: [self-hosted, Windows]}
              c: {runs-on: {group: g, labels: macos-14}}
              d: {runs-on: "${{ matrix.os }}"}
              e: {runs-on: [self-hosted, "${{ inputs.label }}"]}
              f: {uses: ./.github/workflows/x.yml}
              g: {runs-on: {group: only-a-group}}
              h: {runs-on: custom-pool}
              i: {runs-on: {labels: [linux, x64]}}
            """
        )
        got = {j: job["os"] for j, job in workflow.jobs.items()}
        self.assertEqual(
            got,
            {
                "a": "linux",
                "b": "windows",
                "c": "macos",
                "d": "expression",
                "e": "expression",
                "f": "none",
                "g": "unknown",
                "h": "unknown",
                "i": "linux",
            },
        )
        self.assertEqual(workflow.jobs["c"]["runs-on"], {"group": "g", "labels": "macos-14"})
        self.assertEqual(
            workflow.os, ["linux", "windows", "macos", "expression", "none", "unknown"]
        )

    def test_job_without_runs_on_has_no_os(self):
        workflow = self.workflow("on: push\njobs:\n  a: {}\n  b:\n")
        self.assertEqual([j["os"] for j in workflow.jobs.values()], ["none", "none"])

    def test_workflow_fields_pass_through(self):
        workflow = self.workflow(
            "name: Wf\non: push\npermissions: {contents: read}\nconcurrency: grp\njobs: {}\n"
        )
        self.assertEqual(
            (workflow.name, workflow.permissions, workflow.concurrency, workflow.source),
            ("Wf", {"contents": "read"}, "grp", ".github/workflows/w.yml"),
        )


if __name__ == "__main__":
    unittest.main()
