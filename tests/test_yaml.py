import datetime
import json
import tempfile
import unittest
from pathlib import Path

from actions_atlas._yaml import MAX_DEPTH, MAX_NODES, ParseError, jsonable, load_mapping, load_yaml


class LoadMappingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, content: bytes | str) -> Path:
        path = self.dir / "f.yml"
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        return path

    def test_returns_the_mapping_with_the_raw_text(self):
        path = self.write("a: 1\n")

        data, text = load_mapping(path)

        self.assertEqual((data, text), ({"a": 1}, "a: 1\n"))

    def test_a_byte_order_mark_is_dropped(self):
        path = self.write(b"\xef\xbb\xbfa: 1\n")

        data, text = load_mapping(path)

        self.assertEqual((data, text), ({"a": 1}, "a: 1\n"))

    def test_invalid_utf8_is_replaced_rather_than_rejected(self):
        path = self.write(b"a: \xff\n")

        data, _ = load_mapping(path)

        self.assertEqual(data, {"a": "\ufffd"})

    def test_broken_yaml_is_reported_with_the_first_line_of_the_parser_message(self):
        path = self.write("a: [oops\n")

        with self.assertRaisesRegex(ParseError, r"^invalid YAML: .+") as caught:
            load_mapping(path)

        self.assertNotIn("\n", str(caught.exception))

    def test_a_root_that_is_not_a_mapping_is_rejected(self):
        path = self.write("- a\n")

        with self.assertRaisesRegex(ParseError, "^not a YAML mapping$"):
            load_mapping(path)

    def test_a_file_that_cannot_be_read_is_reported(self):
        with self.assertRaisesRegex(ParseError, "^unreadable: "):
            load_mapping(self.dir / "absent.yml")


class Yaml12Tests(unittest.TestCase):
    def test_the_words_yaml_1_1_reads_as_booleans_stay_text(self):
        self.assertEqual(
            load_yaml("[on, off, yes, no, y, n, On, NO]"),
            ["on", "off", "yes", "no", "y", "n", "On", "NO"],
        )

    def test_true_and_false_are_booleans_in_the_three_core_spellings(self):
        self.assertEqual(
            load_yaml("[true, True, TRUE, false, False, FALSE]"), [True] * 3 + [False] * 3
        )

    def test_other_casings_of_true_stay_text(self):
        self.assertEqual(load_yaml("[tRue, fALSE]"), ["tRue", "fALSE"])

    def test_an_integer_with_a_leading_zero_is_decimal(self):
        self.assertEqual(load_yaml("[0755, 08, 0, -0012]"), [755, 8, 0, -12])

    def test_octal_and_hexadecimal_integers_use_their_prefixes(self):
        self.assertEqual(load_yaml("[0o17, 0x1F]"), [15, 31])

    def test_sexagesimal_numbers_and_digit_separators_stay_text(self):
        self.assertEqual(load_yaml("[1:30, 1_000]"), ["1:30", "1_000"])

    def test_floats_and_special_floats_keep_their_core_forms(self):
        value = load_yaml("[1e3, .5, 1., -.inf, .Inf]")

        self.assertEqual(value[:3], [1000.0, 0.5, 1.0])
        self.assertEqual(value[3:], [float("-inf"), float("inf")])

    def test_null_spellings_are_null(self):
        self.assertEqual(load_yaml("[~, null, Null, NULL]"), [None] * 4)

    def test_a_lone_equals_sign_stays_text(self):
        self.assertEqual(load_yaml("X: =\n"), {"X": "="})

    def test_a_merge_key_is_an_ordinary_key(self):
        value = load_yaml("base: &b {x: 1}\nuse:\n  <<: *b\n  y: 2\n")

        self.assertEqual(value["use"], {"<<": {"x": 1}, "y": 2})

    def test_a_date_stays_text(self):
        self.assertEqual(load_yaml("2024-01-02"), "2024-01-02")

    def test_the_key_on_stays_text(self):
        self.assertEqual(load_yaml("on: push\n"), {"on": "push"})

    def test_a_folded_boolean_looking_environment_value_stays_text(self):
        self.assertEqual(load_yaml("GO111MODULE: on\n"), {"GO111MODULE": "on"})

    def test_broken_yaml_is_a_parse_error(self):
        with self.assertRaisesRegex(ParseError, "^invalid YAML: "):
            load_yaml("a: [x\n")

    def test_a_document_nested_far_past_any_stack_is_refused_in_every_syntax(self):
        depth = 100_000
        for name, text in (
            ("flow", "[" * depth),
            ("closed flow", "[" * depth + "]" * depth),
            ("block sequence", "- " * depth + "x"),
            ("complex key", "? " * depth + "x"),
            ("flow mapping", "{a: " * depth),
        ):
            with self.subTest(name), self.assertRaises(ParseError):
                load_yaml(text)

    def test_many_collections_side_by_side_are_not_deep(self):
        text = "[" + ", ".join("[]" for _ in range(MAX_DEPTH * 3)) + "]"

        self.assertEqual(len(load_yaml(text)), MAX_DEPTH * 3)

    def test_the_depth_limit_is_inclusive(self):
        self.assertEqual(
            load_yaml("[" * MAX_DEPTH + "]" * MAX_DEPTH), eval("[" * MAX_DEPTH + "]" * MAX_DEPTH)
        )
        with self.assertRaisesRegex(ParseError, "nested too deeply"):
            load_yaml("[" * (MAX_DEPTH + 1) + "]" * (MAX_DEPTH + 1))

    def test_a_document_nested_past_the_recursion_limit_is_a_parse_error(self):
        with self.assertRaises(ParseError):
            load_yaml("[" * 100000 + "]" * 100000)


class TaggedValueTests(unittest.TestCase):
    def test_a_value_that_does_not_fit_its_explicit_tag_is_a_parse_error(self):
        for text in (
            "a: !!bool maybe",
            "a: !!timestamp nonsense",
            "a: !!float ''",
            "a: !!float x",
            "a: !!float " + ":".join(["1"] * 400),
            "a: !!int abc",
            "!!merge [b]: c",
        ):
            with self.subTest(text), self.assertRaises(ParseError):
                load_yaml(text)


class JsonableTests(unittest.TestCase):
    def test_a_node_that_contains_itself_through_an_alias_is_a_parse_error(self):
        data = load_yaml("a: &x [*x]\n")

        with self.assertRaisesRegex(ParseError, "contains it"):
            jsonable(data)

    def test_a_node_used_twice_without_a_cycle_is_fine(self):
        data = load_yaml("a: &x [1]\nb: [*x, *x]\n")

        self.assertEqual(jsonable(data), {"a": [1], "b": [[1], [1]]})

    def test_an_alias_bomb_is_a_parse_error(self):
        lines = ["a0: &a0 [x, x, x, x, x, x, x, x, x, x]"]
        lines += [f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 10)}]" for i in range(1, 12)]

        with self.assertRaisesRegex(ParseError, "too many values"):
            jsonable(load_yaml("\n".join(lines) + "\n"))

    def test_a_large_tree_below_the_limit_is_converted(self):
        self.assertEqual(len(jsonable(list(range(MAX_NODES // 2)))), MAX_NODES // 2)

    def test_non_finite_numbers_become_text_in_values_and_keys(self):
        value = jsonable({float("inf"): [float("nan"), float("-inf")]})

        self.assertEqual(value, {".inf": [".nan", "-.inf"]})

    def test_the_result_is_valid_strict_json_even_with_non_finite_numbers(self):
        text = json.dumps(jsonable(load_yaml("a: [.nan, .inf, -.inf]\n")), allow_nan=False)

        self.assertEqual(json.loads(text), {"a": [".nan", ".inf", "-.inf"]})

    def test_a_tree_nested_past_the_recursion_limit_is_a_parse_error(self):
        deep: list = []
        for _ in range(5000):
            deep = [deep]

        with self.assertRaises(ParseError):
            jsonable(deep)

    def test_dates_become_iso_text(self):
        value = {"d": datetime.date(2024, 1, 2), "t": datetime.datetime(2024, 1, 2, 3, 4)}

        self.assertEqual(jsonable(value), {"d": "2024-01-02", "t": "2024-01-02T03:04:00"})

    def test_keys_become_text(self):
        self.assertEqual(jsonable({2: "a", True: "b"}), {"2": "a", "true": "b"})

    def test_a_null_key_is_spelt_null(self):
        self.assertEqual(jsonable({None: "c"}), {"null": "c"})

    def test_sets_and_tuples_become_lists(self):
        self.assertEqual(jsonable({"t": (1, 2), "s": {3}}), {"t": [1, 2], "s": [3]})

    def test_scalars_pass_through(self):
        self.assertEqual(jsonable([None, "a", 1, 1.5, False]), [None, "a", 1, 1.5, False])

    def test_other_values_become_text(self):
        self.assertEqual(jsonable(b"x"), "b'x'")

    def test_the_result_can_be_dumped_as_json(self):
        json.dumps(jsonable({1: datetime.date(2024, 1, 2), "k": {b"x"}}))


class HugeIntegerTests(unittest.TestCase):
    def test_an_integer_too_long_to_be_written_is_a_parse_error_in_every_base(self):
        for text in ("9" * 5000, "0x" + "f" * 5000, "0o" + "7" * 6000):
            with self.subTest(text[:2]), self.assertRaisesRegex(ParseError, "unreadable"):
                load_yaml(f"a: {text}")

    def test_a_large_hex_integer_within_the_limit_is_still_a_number(self):
        self.assertEqual(load_yaml("a: 0x" + "f" * 100), {"a": 16**100 - 1})


if __name__ == "__main__":
    unittest.main()
