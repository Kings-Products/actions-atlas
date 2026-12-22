import unittest

from render.support import html_problems


class HtmlProblemsTests(unittest.TestCase):
    def test_a_well_formed_document_has_no_problem(self):
        text = '<div id="a"><p>x<br></p><input id="b"><svg><path d="m0"/></svg></div>'

        self.assertEqual(html_problems(text), [])

    def test_a_tag_that_is_never_closed_is_reported(self):
        self.assertEqual(
            html_problems("<div><span>x</div>"), ["<span> is not closed before </div>"]
        )

    def test_a_tag_left_open_at_the_end_is_reported(self):
        self.assertEqual(html_problems("<div>x"), ["<div> is never closed"])

    def test_an_end_tag_without_a_start_is_reported(self):
        self.assertEqual(html_problems("<p>x</p></div>"), ["</div> closes nothing"])

    def test_a_duplicate_id_is_reported(self):
        self.assertEqual(html_problems('<i id="a"></i><b id="a"></b>'), ["duplicate id 'a'"])

    def test_an_attribute_given_twice_is_reported(self):
        self.assertEqual(
            html_problems('<i class="a" class="b"></i>'), ["attribute class given twice"]
        )

    def test_a_reference_to_a_missing_id_is_reported(self):
        self.assertEqual(
            html_problems('<button aria-controls="gone"></button>'),
            ["reference to missing id 'gone'"],
        )

    def test_a_reference_to_an_existing_id_is_fine(self):
        self.assertEqual(html_problems('<button aria-controls="x"></button><div id="x"></div>'), [])


if __name__ == "__main__":
    unittest.main()
