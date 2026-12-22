import unittest

from actions_atlas._artifact_names import (
    _name_tokens,
    _overlap,
    _pattern_tokens,
    has_expression,
    names_match,
    pattern_matches,
)


class HasExpressionTests(unittest.TestCase):
    def test_an_expression_is_found_anywhere_in_the_name(self):
        self.assertTrue(has_expression("bin-${{ matrix.os }}"))

    def test_a_plain_name_has_none(self):
        self.assertFalse(has_expression("bin-linux"))


class NamesMatchTests(unittest.TestCase):
    def test_the_same_expression_matches_whatever_its_case_and_spacing(self):
        self.assertTrue(names_match("${{ Matrix.NAME }}", "${{matrix.name}}"))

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

    def test_a_name_that_is_only_an_expression_matches_only_the_same_expression(self):
        self.assertTrue(names_match("${{ matrix.name }}", "${{matrix.name}}"))
        self.assertFalse(names_match("${{ matrix.name }}", "report"))
        self.assertFalse(names_match("report", "${{ inputs.which }}"))

    def test_a_name_made_of_several_bare_expressions_is_still_only_expressions(self):
        self.assertFalse(names_match("${{ a }}${{ b }}", "report"))

    def test_an_expression_with_text_around_it_is_not_bare(self):
        self.assertTrue(names_match("x-${{ a }}", "x-report"))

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

    def test_a_name_that_is_only_an_expression_matches_any_pattern(self):
        self.assertTrue(pattern_matches("${{ x }}", "bin-*"))


class CharacterClassTests(unittest.TestCase):
    def test_a_class_stands_for_exactly_one_character(self):
        self.assertTrue(pattern_matches("${{ e }}abc", "[xy]bc"))
        self.assertFalse(pattern_matches("abcd${{ e }}", "a[xy]c"))

    def test_a_class_may_start_with_a_closing_bracket(self):
        self.assertTrue(pattern_matches("${{ e }}z", "[]a]"))

    def test_a_class_may_be_only_a_closing_bracket(self):
        self.assertTrue(pattern_matches("${{ e }}z", "[]]"))

    def test_a_negated_class_may_start_with_a_closing_bracket(self):
        self.assertTrue(pattern_matches("${{ e }}z", "[!]a]"))

    def test_a_bracket_that_is_never_closed_is_a_plain_character(self):
        self.assertFalse(pattern_matches("a${{ e }}", "[ab"))
        self.assertTrue(pattern_matches("[a${{ e }}", "[ab"))

    def test_the_class_stops_at_the_first_closing_bracket(self):
        self.assertTrue(pattern_matches("${{ e }}z]", "[a]z]"))

    def test_the_class_regex_takes_a_class_with_a_negation_and_a_leading_bracket(self):
        self.assertEqual(
            [
                _pattern_tokens(text) == _pattern_tokens("?")
                for text in ("[a]", "[!a]", "[]a]", "[!]a]")
            ],
            [True] * 4,
        )


class OverlapTests(unittest.TestCase):
    PAIRS = (
        ("bin-${{ x }}", "bin-?"),
        ("${{ x }}z", "?"),
        ("a${{ x }}", "*b"),
        ("ab${{ x }}", "?c"),
        ("${{ x }}", "abc"),
    )

    def test_overlap_gives_the_same_answer_whichever_side_holds_the_wildcards(self):
        for upload, pattern in self.PAIRS:
            with self.subTest(upload=upload, pattern=pattern):
                left, right = _name_tokens(upload), _pattern_tokens(pattern)

                self.assertEqual(_overlap(left, right), _overlap(right, left))

    def test_a_single_character_wildcard_needs_a_character_on_the_other_side(self):
        self.assertTrue(_overlap(_pattern_tokens("?"), _name_tokens("a")))
        self.assertFalse(_overlap(_pattern_tokens("?"), _name_tokens("")))
        self.assertFalse(_overlap(_name_tokens(""), _pattern_tokens("?")))


if __name__ == "__main__":
    unittest.main()
