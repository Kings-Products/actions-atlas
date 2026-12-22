import unittest

from actions_atlas.reader import read_repository
from helpers import FIXTURES


class FullFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = read_repository(FIXTURES / "full", repository="Fixture/Repo")

    def test_actions_and_what_was_skipped(self):
        self.assertEqual(list(self.model.actions), [".", "dock", "git/publish", "greet", "pack"])
        self.assertEqual(
            {(s.kind, s.path): s.reason.split(":")[0] for s in self.model.skipped},
            {
                ("action", "actions/broken/action.yml"): "invalid YAML",
                ("action", "actions/noruns/action.yml"): "missing runs.using",
                ("workflow", ".github/workflows/bad.yml"): "invalid YAML",
            },
        )

    def test_workflows(self):
        workflows = self.model.workflows
        self.assertEqual(list(workflows), ["call", "ci", "push", "reusable"])
        self.assertEqual(
            {k: w.reusable for k, w in workflows.items()},
            {"call": True, "ci": False, "push": False, "reusable": True},
        )
        self.assertEqual(
            workflows["ci"].leading_comment.splitlines()[0],
            "Builds, tests and releases the project.",
        )
        self.assertEqual(
            workflows["reusable"].leading_comment, "Uploads one artifact named by its input."
        )
        self.assertEqual(workflows["ci"].os, ["linux", "windows", "expression", "macos", "unknown"])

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

    def test_handoffs_of_the_main_workflow(self):
        handoffs = self.model.workflows["ci"].handoffs
        self.assertEqual(
            handoffs["edges"],
            [{"from": "build", "to": "test", "files": ["bin"], "values": ["sha", "version"]}],
        )
        self.assertEqual(
            [(e["job"], e["kind"], e["name"], e["via"]) for e in handoffs["exits"]],
            [
                ("build", "run-artifact", "pack-out", "pack"),
                ("release", "release-asset", "release assets", "git/publish"),
                ("release", "release-asset", "files attached to the release", "step"),
                ("docs", "pages", "GitHub Pages artifact", "step"),
                ("docs", "pages", "GitHub Pages deployment", "step"),
                ("unlabelled", "release-asset", "files attached to the release", "step"),
            ],
        )
        self.assertEqual(
            handoffs["entries"],
            [
                {
                    "job": "release",
                    "kind": "release-asset",
                    "name": "previous release",
                    "via": "step",
                }
            ],
        )

    def test_handoffs_through_a_called_workflow(self):
        exits = self.model.workflows["call"].handoffs["exits"]
        self.assertEqual(
            exits,
            [
                {
                    "job": "inner",
                    "kind": "run-artifact",
                    "name": "${{ inputs.label }}",
                    "via": "workflow reusable",
                }
            ],
        )
        self.assertEqual(
            self.model.workflows["reusable"].handoffs["exits"][0]["name"], "${{ inputs.name }}"
        )
        self.assertEqual(self.model.workflows["reusable"].handoffs["entries"][0]["via"], "step")


if __name__ == "__main__":
    unittest.main()
