import unittest

from actions_atlas._artifact_names import has_expression, names_match, pattern_matches


class HasExpressionTests(unittest.TestCase):
    def test_an_expression_is_found_anywhere_in_the_name(self):
        self.assertTrue(has_expression("bin-${{ matrix.os }}"))

    def test_a_plain_name_has_none(self):
        self.assertFalse(has_expression("bin-linux"))


class NamesMatchTests(unittest.TestCase):
    def test_equal_literal_names_match(self):
        self.assertTrue(names_match("bin", "bin"))

    def test_different_literal_names_do_not_match(self):
        self.assertFalse(names_match("bin", "bin2"))

    def test_an_expression_matches_any_text(self):
        self.assertTrue(names_match("bin-${{ matrix.os }}", "bin-linux"))

    def test_an_expression_in_the_download_matches_a_literal_upload(self):
        self.assertTrue(names_match("bin-linux", "bin-${{ matrix.os }}"))

    def test_an_expression_still_needs_the_literal_parts_around_it(self):
        self.assertFalse(names_match("bin-${{ matrix.os }}", "logs-linux"))

    def test_expressions_on_both_sides_match_when_the_literal_parts_agree(self):
        self.assertTrue(names_match("a-${{ x }}-z", "a-${{ y }}-z"))

    def test_expressions_on_both_sides_do_not_match_when_the_literal_parts_clash(self):
        self.assertFalse(names_match("a-${{ x }}", "b-${{ y }}"))

    def test_a_star_in_a_name_is_a_plain_character(self):
        self.assertFalse(names_match("bin-linux", "bin-*"))

    def test_a_long_name_does_not_exhaust_the_stack(self):
        name = "a" * 300

        self.assertTrue(names_match(name + "${{ x }}", name))


class PatternMatchesTests(unittest.TestCase):
    def test_a_star_matches_any_run_of_characters(self):
        self.assertTrue(pattern_matches("bin-linux", "bin-*"))

    def test_a_literal_upload_is_matched_by_exact_glob_rules(self):
        self.assertFalse(pattern_matches("bin-c", "bin-[ab]"))

    def test_a_character_class_is_any_one_character_for_an_upload_with_an_expression(self):
        self.assertTrue(pattern_matches("bin-${{ x }}", "bin-[ab]"))

    def test_a_question_mark_is_one_character_for_an_upload_with_an_expression(self):
        self.assertFalse(pattern_matches("bin-${{ x }}", "logs-?"))

    def test_an_expression_in_the_pattern_matches_any_text(self):
        self.assertTrue(pattern_matches("bin-linux", "bin-${{ matrix.os }}"))

    def test_a_pattern_and_an_upload_with_expressions_match_when_some_text_fits_both(self):
        self.assertTrue(pattern_matches("bin-${{ x }}", "*-linux"))


if __name__ == "__main__":
    unittest.main()
