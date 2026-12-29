import re
import tempfile
import unittest
from pathlib import Path

from actions_atlas import Action, ActionType, ConfigError, HandoffKind, Role
from actions_atlas._discovery import EXCLUDED_DIRS
from actions_atlas._rules import (
    DEFAULT_RULES,
    HostConfig,
    HostTheme,
    Rule,
    bind_actions,
    find_config,
    load_config,
)


class LoadRulesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def load(self, text: str) -> tuple[Rule, ...]:
        path = self.dir / "c.yml"
        path.write_text(text, encoding="utf-8")
        return load_config(path).rules

    def test_no_file_gives_the_defaults(self):
        self.assertEqual(load_config(None).rules, DEFAULT_RULES)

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
            load_config(self.dir / "absent.yml")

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
            load_config(path)

    def test_a_config_value_that_yaml_1_1_reads_as_a_boolean_stays_text(self):
        rules = self.load("handoffs:\n  - {run: x, role: exit, kind: on, name: n}\n")

        self.assertEqual(rules[-1].kind, "on")

    def test_the_error_names_the_rule_by_its_position(self):
        text = "handoffs:\n  - {run: x, role: exit, kind: k, name: n}\n  - {run: x}\n"

        with self.assertRaisesRegex(ConfigError, "handoffs rule 2"):
            self.load(text)


class ExcludeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def exclude(self, text: str) -> tuple[str, ...]:
        path = self.dir / "c.yml"
        path.write_text(text, encoding="utf-8")
        return load_config(path).exclude

    def test_without_the_key_the_default_folders_are_kept(self):
        self.assertEqual(self.exclude("handoffs: []\n"), EXCLUDED_DIRS)

    def test_a_declared_list_replaces_the_default(self):
        self.assertEqual(
            self.exclude("exclude: [dist, docs/examples]\n"), ("dist", "docs/examples")
        )

    def test_an_empty_list_excludes_nothing(self):
        self.assertEqual(self.exclude("exclude: []\n"), ())

    def test_a_dot_slash_and_trailing_slash_are_dropped_and_repeats_kept_once(self):
        self.assertEqual(self.exclude("exclude: ['./a/b/', a/b, a/b/]\n"), ("a/b",))

    def test_a_single_name_with_a_leading_dot_slash_or_a_trailing_slash_is_a_root_path(self):
        for entry in ("./examples", "examples/", "./examples/"):
            with self.subTest(entry):
                self.assertEqual(self.exclude(f"exclude: ['{entry}']\n"), ("./examples",))

    def test_exclude_that_is_not_a_list_raises_a_config_error(self):
        for value in ("dist", "null", "{a: 1}"):
            with self.subTest(value), self.assertRaisesRegex(ConfigError, "exclude must be a list"):
                self.exclude(f"exclude: {value}\n")

    def test_an_entry_that_is_not_text_raises_a_config_error(self):
        with self.assertRaisesRegex(ConfigError, "exclude entries must be strings"):
            self.exclude("exclude: [3]\n")

    def test_an_entry_that_leaves_the_repository_or_is_empty_raises_a_config_error(self):
        for entry in ("''", "/abs", "../up", "a/../b", "a/./b", "a\\\\b", "'.'"):
            with self.subTest(entry), self.assertRaisesRegex(ConfigError, "exclude entry"):
                self.exclude(f"exclude: [{entry}]\n")


class HostTests(unittest.TestCase):
    def host(self, text: str) -> HostConfig:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "actions-atlas.yml"
            path.write_text(text, encoding="utf-8")
            return load_config(path).host

    def test_without_the_key_the_defaults_apply(self):
        self.assertEqual(self.host("llms: true\n"), HostConfig())

    def test_the_templates_the_class_and_the_theme_are_read(self):
        text = "host:\n  item: '<a href={href}>{label}</a>'\n  current: active\n  theme: dark\n"

        host = self.host(text)

        self.assertEqual(
            host, HostConfig(None, "<a href={href}>{label}</a>", "active", HostTheme.DARK)
        )

    def test_mistakes_are_refused(self):
        cases = {
            "host: yes\n": "host must be a mapping",
            "host: {menu: x}\n": "unknown host key",
            "host: {theme: blue}\n": "theme must be one of auto, light, dark",
            "host: {group: '<ul></ul>'}\n": "group must hold {items}",
            "host: {item: '<a>{label}</a>'}\n": "item must hold {href} and {label}",
            "host: {current: 1}\n": "current must be a string",
        }
        for text, message in cases.items():
            with self.subTest(text), self.assertRaisesRegex(ConfigError, re.escape(message)):
                self.host(text)


class LlmsSwitchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "c.yml"

    def llms(self, text: str) -> bool:
        self.path.write_text(text, encoding="utf-8")
        return load_config(self.path).llms

    def test_it_is_on_without_the_key(self):
        self.assertTrue(self.llms("handoffs: []\n"))
        self.assertTrue(load_config(None).llms)

    def test_false_turns_it_off(self):
        self.assertFalse(self.llms("llms: false\n"))

    def test_a_value_that_is_not_a_boolean_raises_a_config_error(self):
        for value in ("off", "0", "null"):
            with self.subTest(value), self.assertRaisesRegex(ConfigError, "llms must be true"):
                self.llms(f"llms: {value}\n")


def local(source: str) -> Action:
    return Action(None, None, {}, {}, {}, ActionType.COMPOSITE, "composite", source)


class BindActionsTests(unittest.TestCase):
    def rule(self, action: str) -> Rule:
        return Rule(Role.EXIT, "k", "n", action=action)

    def bind(self, action: str, sources: list[str], keys: list[str]) -> str | None:
        actions = {key: local(source) for key, source in zip(keys, sources, strict=True)}
        return bind_actions((self.rule(action),), actions)[0].action

    def test_a_unique_short_key_is_found_by_key_short_name_and_folder(self):
        for name in ("publish", "actions/publish", "./actions/publish/"):
            with self.subTest(name):
                self.assertEqual(
                    self.bind(name, ["actions/publish/action.yml"], ["publish"]), "publish"
                )

    def test_a_short_name_still_finds_the_action_when_its_key_became_the_folder_path(self):
        found = self.bind("publish", ["actions/publish/action.yml"], ["actions/publish"])

        self.assertEqual(found, "actions/publish")

    def test_the_folder_path_names_one_of_two_actions_with_the_same_short_name(self):
        sources = ["actions/publish/action.yml", ".github/actions/publish/action.yml"]
        keys = ["actions/publish", ".github/actions/publish"]

        found = self.bind(".github/actions/publish", sources, keys)

        self.assertEqual(found, ".github/actions/publish")

    def test_a_root_folder_beats_the_short_name_of_an_action_under_actions(self):
        sources = ["publish/action.yml", "actions/publish/action.yml"]
        keys = ["publish", "actions/publish"]

        found = self.bind("publish", sources, keys)

        self.assertEqual(found, "publish")

    def test_the_full_path_still_names_the_action_under_actions_beside_a_root_one(self):
        sources = ["publish/action.yml", "actions/publish/action.yml"]
        keys = ["publish", "actions/publish"]

        found = self.bind("actions/publish", sources, keys)

        self.assertEqual(found, "actions/publish")

    def test_a_rule_that_names_an_unreadable_action_is_dropped(self):
        rule = self.rule("actions/broken")

        bound = bind_actions((rule,), {}, ["actions/broken/action.yml"])

        self.assertEqual(bound, ())

    def test_an_unreadable_action_does_not_hide_a_readable_one_with_the_same_short_name(self):
        actions = {"publish": local("publish/action.yml")}

        bound = bind_actions((self.rule("publish"),), actions, ["actions/publish/action.yml"])

        self.assertEqual([rule.action for rule in bound], ["publish"])

    def test_an_unreadable_file_of_the_same_folder_does_not_hide_a_readable_action_named_by_path(
        self,
    ):
        actions = {"publish": local("actions/publish/action.yml")}

        bound = bind_actions(
            (self.rule("actions/publish"),), actions, ["actions/publish/action.yaml"]
        )

        self.assertEqual([rule.action for rule in bound], ["publish"])

    def test_a_rule_that_names_nothing_known_still_fails_beside_unreadable_actions(self):
        with self.assertRaisesRegex(ConfigError, "matches no action"):
            bind_actions((self.rule("ghost"),), {}, ["actions/broken/action.yml"])

    def test_a_short_name_shared_by_two_actions_is_ambiguous(self):
        sources = ["actions/publish/action.yml", ".github/actions/publish/action.yml"]
        keys = ["actions/publish", ".github/actions/publish"]

        with self.assertRaisesRegex(
            ConfigError, r"'publish' matches more than one action \(.*actions/publish"
        ):
            self.bind("publish", sources, keys)

    def test_a_name_that_matches_no_action_raises_a_config_error_that_lists_the_known_ones(self):
        with self.assertRaisesRegex(ConfigError, r"'ghost' matches no action .*actions: a, b"):
            self.bind("ghost", ["a/action.yml", "b/action.yml"], ["a", "b"])

    def test_the_root_action_is_named_by_a_dot(self):
        self.assertEqual(self.bind(".", ["action.yml"], ["."]), ".")

    def test_other_rules_are_untouched(self):
        rules = (Rule(Role.EXIT, "k", "n", run="x"),)

        self.assertEqual(bind_actions(rules, {}), rules)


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
