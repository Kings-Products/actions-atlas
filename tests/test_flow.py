import unittest

from actions_atlas._flow import _needs, iter_strings, to_str


class ToStrTests(unittest.TestCase):
    def test_no_value_is_empty(self):
        self.assertEqual(to_str(None), "")

    def test_booleans_are_lower_case(self):
        self.assertEqual((to_str(True), to_str(False)), ("true", "false"))

    def test_other_values_are_their_text(self):
        self.assertEqual((to_str(3), to_str("x")), ("3", "x"))


class IterStringsTests(unittest.TestCase):
    def test_strings_are_found_at_any_depth(self):
        value = {"a": "1", "b": ["2", {"c": "3"}], "d": 4}

        self.assertEqual(list(iter_strings(value)), ["1", "2", "3"])


class NeedsListTests(unittest.TestCase):
    def test_the_needs_of_a_job_are_sorted_and_listed_once(self):
        self.assertEqual(_needs({"needs": ["b", "a", "b"]}), ["a", "b"])

    def test_a_single_need_is_a_list_of_one(self):
        self.assertEqual(_needs({"needs": "a"}), ["a"])

    def test_no_needs_is_an_empty_list(self):
        self.assertEqual(_needs({}), [])


if __name__ == "__main__":
    unittest.main()
