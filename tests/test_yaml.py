import datetime
import json
import tempfile
import unittest
from pathlib import Path

from actions_atlas._yaml import ParseError, jsonable, load_mapping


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


class JsonableTests(unittest.TestCase):
    def test_dates_become_iso_text(self):
        value = {"d": datetime.date(2024, 1, 2), "t": datetime.datetime(2024, 1, 2, 3, 4)}

        self.assertEqual(jsonable(value), {"d": "2024-01-02", "t": "2024-01-02T03:04:00"})

    def test_keys_become_text(self):
        self.assertEqual(
            jsonable({2: "a", True: "b", None: "c"}), {"2": "a", "true": "b", "None": "c"}
        )

    def test_sets_and_tuples_become_lists(self):
        self.assertEqual(jsonable({"t": (1, 2), "s": {3}}), {"t": [1, 2], "s": [3]})

    def test_scalars_pass_through(self):
        self.assertEqual(jsonable([None, "a", 1, 1.5, False]), [None, "a", 1, 1.5, False])

    def test_other_values_become_text(self):
        self.assertEqual(jsonable(b"x"), "b'x'")

    def test_the_result_can_be_dumped_as_json(self):
        json.dumps(jsonable({1: datetime.date(2024, 1, 2), "k": {b"x"}}))


if __name__ == "__main__":
    unittest.main()
