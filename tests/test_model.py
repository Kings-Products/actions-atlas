import json
import unittest

from actions_atlas import (
    Action,
    ActionType,
    Edge,
    Handoff,
    HandoffKind,
    Handoffs,
    Model,
    Role,
    RunnerOs,
    Skipped,
    SkippedKind,
    Workflow,
)


class EnumTests(unittest.TestCase):
    def test_runner_os_values_are_the_names_in_the_json(self):
        self.assertEqual(
            [member.value for member in RunnerOs],
            ["linux", "windows", "macos", "expression", "none", "unknown"],
        )

    def test_action_type_values_are_the_names_in_the_json(self):
        self.assertEqual(
            [member.value for member in ActionType], ["composite", "docker", "node", "unknown"]
        )

    def test_handoff_kind_values_are_the_names_in_the_json(self):
        self.assertEqual(
            [member.value for member in HandoffKind], ["run-artifact", "release-asset", "pages"]
        )

    def test_role_and_skipped_kind_values_are_the_names_in_the_json(self):
        self.assertEqual([member.value for member in Role], ["exit", "entry"])
        self.assertEqual([member.value for member in SkippedKind], ["action", "workflow"])

    def test_a_member_equals_its_text(self):
        self.assertEqual(RunnerOs.LINUX, "linux")


class HandoffTests(unittest.TestCase):
    def test_an_edge_is_dumped_with_from_and_to(self):
        edge = Edge("build", "test", ("bin",), ("sha",))

        self.assertEqual(
            edge.to_dict(), {"from": "build", "to": "test", "files": ["bin"], "values": ["sha"]}
        )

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
            ["name", "description", "inputs", "outputs", "runs", "type", "using", "source"],
        )

    def test_a_workflow_dump_keeps_the_documented_key_order(self):
        self.assertEqual(
            list(_workflow().to_dict()),
            [
                "name",
                "on",
                "triggers",
                "reusable",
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


def _workflow() -> Workflow:
    return Workflow(
        name=None,
        on="push",
        triggers=["push"],
        reusable=False,
        os=[],
        permissions=None,
        concurrency=None,
        jobs={},
        source="w.yml",
        leading_comment=None,
    )


if __name__ == "__main__":
    unittest.main()
