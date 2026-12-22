import tempfile
import unittest
from pathlib import Path

from actions_atlas.rules import DEFAULT_RULES, ConfigError, Rule, find_config, load_rules


class RulesFileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def load(self, text: str):
        path = self.dir / "c.yml"
        path.write_text(text, encoding="utf-8")
        return load_rules(path)

    def test_no_file_gives_the_defaults(self):
        self.assertEqual(load_rules(None), DEFAULT_RULES)

    def test_an_empty_file_gives_the_defaults(self):
        self.assertEqual(self.load(""), DEFAULT_RULES)

    def test_rules_are_appended_to_the_defaults(self):
        rules = self.load("handoffs:\n  - {uses: a/b, input: x, role: exit, kind: k, name: n}\n")
        self.assertEqual(rules[: len(DEFAULT_RULES)], DEFAULT_RULES)
        self.assertEqual(rules[-1], Rule("exit", "k", "n", uses="a/b", input="x"))

    def test_invalid_files_raise_a_config_error(self):
        good = "role: exit, kind: k, name: n"
        cases = {
            "not a mapping": "- a\n",
            "handoffs not a list": "handoffs: 1\n",
            "rule not a mapping": "handoffs: [1]\n",
            "unknown field": "handoffs:\n  - {run: x, role: exit, kind: k, name: n, nope: 1}\n",
            "no matcher": "handoffs:\n  - {role: exit, kind: k, name: n}\n",
            "two matchers": "handoffs:\n  - {run: x, uses: y, role: exit, kind: k, name: n}\n",
            "bad role": "handoffs:\n  - {run: x, role: both, kind: k, name: n}\n",
            "missing kind": "handoffs:\n  - {run: x, role: exit, name: n}\n",
            "missing name": "handoffs:\n  - {run: x, role: exit, kind: k}\n",
            "bad input": f"handoffs:\n  - {{run: x, input: 3, {good}}}\n",
            "broken yaml": "handoffs: [\n",
        }
        for label, text in cases.items():
            with self.subTest(label), self.assertRaises(ConfigError):
                self.load(text)

    def test_a_missing_file_raises_a_config_error(self):
        with self.assertRaises(ConfigError):
            load_rules(self.dir / "absent.yml")

    def test_find_config_prefers_the_plain_name(self):
        self.assertIsNone(find_config(self.dir))
        (self.dir / ".actions-atlas.yml").write_text("", encoding="utf-8")
        self.assertEqual(find_config(self.dir), self.dir / ".actions-atlas.yml")
        (self.dir / "actions-atlas.yml").write_text("", encoding="utf-8")
        self.assertEqual(find_config(self.dir), self.dir / "actions-atlas.yml")


if __name__ == "__main__":
    unittest.main()
