import tempfile
import unittest
from pathlib import Path

from actions_atlas import ConfigError, HandoffKind, Role
from actions_atlas._rules import DEFAULT_RULES, Rule, find_config, load_rules


class LoadRulesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def load(self, text: str) -> tuple[Rule, ...]:
        path = self.dir / "c.yml"
        path.write_text(text, encoding="utf-8")
        return load_rules(path)

    def test_no_file_gives_the_defaults(self):
        self.assertEqual(load_rules(None), DEFAULT_RULES)

    def test_an_empty_file_gives_the_defaults(self):
        self.assertEqual(self.load(""), DEFAULT_RULES)

    def test_declared_rules_follow_the_defaults(self):
        rules = self.load("handoffs:\n  - {uses: a/b, input: x, role: exit, kind: k, name: n}\n")

        self.assertEqual(rules[: len(DEFAULT_RULES)], DEFAULT_RULES)
        self.assertEqual(rules[-1], Rule(Role.EXIT, "k", "n", uses="a/b", input="x"))

    def test_a_rule_can_match_a_local_action_or_a_script(self):
        rules = self.load(
            "handoffs:\n  - {action: x/y, role: entry, kind: k, name: n}\n"
            "  - {run: curl, role: exit, kind: k, name: m}\n"
        )

        self.assertEqual(
            rules[-2:],
            (Rule(Role.ENTRY, "k", "n", action="x/y"), Rule(Role.EXIT, "k", "m", run="curl")),
        )

    def test_the_default_rules_use_the_built_in_kinds(self):
        self.assertEqual(
            {rule.kind for rule in DEFAULT_RULES},
            {HandoffKind.RELEASE_ASSET, HandoffKind.PAGES},
        )

    def test_a_missing_file_raises_a_config_error(self):
        with self.assertRaises(ConfigError):
            load_rules(self.dir / "absent.yml")

    def test_broken_yaml_raises_a_config_error(self):
        with self.assertRaises(ConfigError):
            self.load("handoffs: [\n")

    def test_a_file_that_is_not_a_mapping_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "expected a mapping"):
            self.load("- a\n")

    def test_handoffs_that_is_not_a_list_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "handoffs must be a list"):
            self.load("handoffs: 1\n")

    def test_a_rule_that_is_not_a_mapping_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "handoffs rule 1: expected a mapping"):
            self.load("handoffs: [1]\n")

    def test_an_unknown_field_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "unknown field"):
            self.load("handoffs:\n  - {run: x, role: exit, kind: k, name: n, nope: 1}\n")

    def test_a_rule_without_a_matcher_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "exactly one of uses, action, run"):
            self.load("handoffs:\n  - {role: exit, kind: k, name: n}\n")

    def test_a_rule_with_two_matchers_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "exactly one of uses, action, run"):
            self.load("handoffs:\n  - {run: x, uses: y, role: exit, kind: k, name: n}\n")

    def test_an_unknown_role_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "role must be one of exit, entry"):
            self.load("handoffs:\n  - {run: x, role: both, kind: k, name: n}\n")

    def test_a_role_that_is_not_text_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "role must be one of"):
            self.load("handoffs:\n  - {run: x, role: [exit], kind: k, name: n}\n")

    def test_a_missing_kind_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "kind is required"):
            self.load("handoffs:\n  - {run: x, role: exit, name: n}\n")

    def test_a_missing_name_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "name is required"):
            self.load("handoffs:\n  - {run: x, role: exit, kind: k}\n")

    def test_an_input_that_is_not_text_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "input must be a string"):
            self.load("handoffs:\n  - {run: x, input: 3, role: exit, kind: k, name: n}\n")

    def test_a_matcher_that_is_not_text_raises_a_config_error(self):
        for matcher in ("uses: 123", "action: [a]", "run: [curl]", "run: 1.5", "uses: null"):
            with self.subTest(matcher), self.assertRaisesRegex(ConfigError, "must be a string"):
                self.load(f"handoffs:\n  - {{{matcher}, role: exit, kind: k, name: n}}\n")

    def test_an_empty_matcher_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "run must not be empty"):
            self.load("handoffs:\n  - {run: '', role: exit, kind: k, name: n}\n")

    def test_a_kind_that_is_not_text_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "kind must be a string"):
            self.load("handoffs:\n  - {run: x, role: exit, kind: 5, name: n}\n")

    def test_a_uses_with_a_ref_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "uses must not contain @ref"):
            self.load("handoffs:\n  - {uses: acme/tool@v1, role: exit, kind: k, name: n}\n")

    def test_an_unknown_top_level_key_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "unknown key.*handoff"):
            self.load("handoff:\n  - {run: x, role: exit, kind: k, name: n}\n")

    def test_a_file_that_is_not_utf8_raises_a_config_error(self):
        path = self.dir / "c.yml"
        path.write_bytes(b"handoffs: []\n# \xff\n")

        with self.assertRaises(ConfigError):
            load_rules(path)

    def test_a_config_value_that_yaml_1_1_reads_as_a_boolean_stays_text(self):
        rules = self.load("handoffs:\n  - {run: x, role: exit, kind: on, name: n}\n")

        self.assertEqual(rules[-1].kind, "on")

    def test_the_error_names_the_rule_by_its_position(self):
        text = "handoffs:\n  - {run: x, role: exit, kind: k, name: n}\n  - {run: x}\n"

        with self.assertRaisesRegex(ConfigError, "handoffs rule 2"):
            self.load(text)


class FindConfigTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_a_folder_without_a_config_gives_none(self):
        self.assertIsNone(find_config(self.dir))

    def test_the_dotted_name_is_found(self):
        (self.dir / ".actions-atlas.yml").write_text("", encoding="utf-8")

        self.assertEqual(find_config(self.dir), self.dir / ".actions-atlas.yml")

    def test_the_plain_name_wins_over_the_dotted_one(self):
        (self.dir / ".actions-atlas.yml").write_text("", encoding="utf-8")
        (self.dir / "actions-atlas.yml").write_text("", encoding="utf-8")

        self.assertEqual(find_config(self.dir), self.dir / "actions-atlas.yml")


if __name__ == "__main__":
    unittest.main()
