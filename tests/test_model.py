import json
import unittest

import yaml

from actions_atlas import (
    Action,
    ActionType,
    Edge,
    Handoff,
    HandoffKind,
    Handoffs,
    Model,
    RefKind,
    Requirement,
    RequirementKind,
    Role,
    RunnerOs,
    Skipped,
    SkippedKind,
    Workflow,
    WorkflowScope,
)


class EnumTests(unittest.TestCase):
    def test_the_enum_values_are_the_text_other_tools_read_in_the_json(self):
        contract = {
            RunnerOs: ["linux", "windows", "macos", "expression", "none", "unknown"],
            ActionType: ["composite", "docker", "node", "unknown"],
            HandoffKind: ["run-artifact", "release-asset", "pages"],
            Role: ["exit", "entry"],
            RequirementKind: ["env", "permission"],
            SkippedKind: ["action", "workflow"],
            RefKind: ["action", "workflow"],
        }

        self.assertEqual({kind: [member.value for member in kind] for kind in contract}, contract)


class HandoffTests(unittest.TestCase):
    def test_an_edge_is_dumped_with_from_and_to(self):
        edge = Edge("build", "test", ("bin",), ("sha",))

        self.assertEqual(
            edge.to_dict(), {"from": "build", "to": "test", "files": ["bin"], "values": ["sha"]}
        )

    def test_an_edge_is_dumped_with_uncertain_only_when_it_is(self):
        certain = Edge("a", "b", ("x",), ())
        guessed = Edge("a", "b", ("x",), (), True)

        self.assertNotIn("uncertain", certain.to_dict())
        self.assertIs(guessed.to_dict()["uncertain"], True)

    def test_a_handoff_is_dumped_with_uncertain_last_and_only_when_it_is(self):
        certain = Handoff("a", HandoffKind.RUN_ARTIFACT, "r", "step", "always()")
        guessed = Handoff("a", HandoffKind.RUN_ARTIFACT, "r", "step", "always()", True)

        self.assertNotIn("uncertain", certain.to_dict())
        self.assertEqual(list(guessed.to_dict()), ["job", "kind", "name", "via", "if", "uncertain"])

    def test_a_handoff_without_a_condition_has_no_if(self):
        row = Handoff("a", HandoffKind.PAGES, "site", "step")

        self.assertEqual(
            row.to_dict(), {"job": "a", "kind": "pages", "name": "site", "via": "step"}
        )

    def test_a_handoff_with_a_condition_ends_with_if(self):
        row = Handoff("a", HandoffKind.RUN_ARTIFACT, "r", "step", "always()")

        self.assertEqual(list(row.to_dict()), ["job", "kind", "name", "via", "if"])
        self.assertEqual(row.to_dict()["if"], "always()")

    def test_handoffs_default_to_empty_lists(self):
        self.assertEqual(Handoffs().to_dict(), {"edges": [], "exits": [], "entries": []})

    def test_two_workflows_do_not_share_their_default_handoffs(self):
        first, second = (_workflow() for _ in range(2))

        first.handoffs.exits.append(Handoff("a", "k", "n", "step"))

        self.assertEqual(second.handoffs.exits, [])


class RequirementTests(unittest.TestCase):
    def test_the_dump_has_the_kind_as_text_and_a_null_sentence_when_only_the_steps_show_it(self):
        item = Requirement(RequirementKind.ENV, "GH_TOKEN", None)

        self.assertEqual(item.to_dict(), {"kind": "env", "name": "GH_TOKEN", "text": None})


class ModelTests(unittest.TestCase):
    def test_the_dump_keeps_the_documented_key_order(self):
        model = Model("o/r", "1.0.0", "abc")

        self.assertEqual(
            list(model.to_dict()),
            ["repository", "version", "ref", "actions", "workflows", "used_by", "skipped"],
        )

    def test_an_action_dump_keeps_the_documented_key_order(self):
        action = Action("n", "d", {}, {}, {"using": "node20"}, ActionType.NODE, "node20", "a.yml")

        self.assertEqual(
            list(action.to_dict()),
            [
                "name",
                "description",
                "inputs",
                "outputs",
                "runs",
                "type",
                "using",
                "source",
                "requirements",
            ],
        )

    def test_a_workflow_dump_keeps_the_documented_key_order(self):
        self.assertEqual(
            list(_workflow().to_dict()),
            [
                "name",
                "on",
                "triggers",
                "reusable",
                "scope",
                "os",
                "permissions",
                "concurrency",
                "jobs",
                "source",
                "leading_comment",
                "handoffs",
            ],
        )

    def test_a_skipped_file_is_dumped_with_its_kind_as_text(self):
        item = Skipped("a/action.yml", SkippedKind.ACTION, "missing runs.using")

        self.assertEqual(
            item.to_dict(),
            {"path": "a/action.yml", "kind": "action", "reason": "missing runs.using"},
        )

    def test_the_dump_is_json_serialisable_with_enums_as_text(self):
        workflow = _workflow()
        workflow.os = [RunnerOs.LINUX]
        model = Model("o/r", None, None, workflows={"w": workflow})

        dumped = json.loads(json.dumps(model.to_dict()))

        self.assertEqual(dumped["workflows"]["w"]["os"], ["linux"])


class PlainDumpTests(unittest.TestCase):
    def model(self) -> Model:
        workflow = _workflow()
        workflow.os = [RunnerOs.LINUX]
        workflow.jobs = {"b": {"runs-on": "ubuntu-latest", "steps": [{"run": "x"}]}}
        workflow.job_os = {"b": RunnerOs.LINUX}
        workflow.handoffs = Handoffs(
            exits=[Handoff("b", HandoffKind.RUN_ARTIFACT, "n", "step")],
        )
        action = Action(
            "n", "d", {"i": {}}, {}, {"using": "node20"}, ActionType.NODE, "node20", "a"
        )
        return Model(
            "o/r",
            None,
            None,
            actions={"a": action},
            workflows={"w": workflow},
            used_by={"action:a": ["workflow:w"]},
            skipped=[Skipped("x.yml", SkippedKind.WORKFLOW, "r")],
        )

    def test_the_dump_holds_only_plain_strings_not_enum_members(self):
        dumped = self.model().to_dict()

        self.assertIs(type(dumped["workflows"]["w"]["os"][0]), str)
        self.assertIs(type(dumped["workflows"]["w"]["jobs"]["b"]["os"]), str)
        self.assertIs(type(dumped["workflows"]["w"]["handoffs"]["exits"][0]["kind"]), str)
        self.assertIs(type(dumped["actions"]["a"]["type"]), str)
        self.assertIs(type(dumped["skipped"][0]["kind"]), str)

    def test_the_dump_can_be_written_by_a_yaml_safe_dumper(self):
        text = yaml.safe_dump(self.model().to_dict())

        self.assertEqual(yaml.safe_load(text)["workflows"]["w"]["jobs"]["b"]["os"], "linux")

    def test_changing_the_dump_does_not_change_the_model(self):
        model = self.model()

        dumped = model.to_dict()
        dumped["workflows"]["w"]["jobs"]["b"]["steps"].append("x")
        dumped["workflows"]["w"]["jobs"]["b"]["runs-on"] = "changed"
        dumped["actions"]["a"]["inputs"]["new"] = {}
        dumped["used_by"]["action:a"].append("workflow:z")

        self.assertEqual(
            model.workflows["w"].jobs["b"], {"runs-on": "ubuntu-latest", "steps": [{"run": "x"}]}
        )
        self.assertEqual(model.actions["a"].inputs, {"i": {}})
        self.assertEqual(model.used_by, {"action:a": ["workflow:w"]})

    def test_each_job_shows_its_system_without_the_model_holding_it_in_the_job(self):
        model = self.model()

        dumped = model.to_dict()

        self.assertEqual(dumped["workflows"]["w"]["jobs"]["b"]["os"], "linux")
        self.assertNotIn("os", model.workflows["w"].jobs["b"])


def _workflow() -> Workflow:
    return Workflow(
        name=None,
        on="push",
        triggers=["push"],
        reusable=False,
        scope=WorkflowScope.REPOSITORY,
        os=[],
        permissions=None,
        concurrency=None,
        jobs={},
        job_os={},
        source="w.yml",
        leading_comment=None,
    )


if __name__ == "__main__":
    unittest.main()
