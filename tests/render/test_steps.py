import unittest

from actions_atlas.render._steps import first_line, step_row, steps_body, uses_ref
from render.support import SiteCase

FILES = {
    "actions/lib/action.yml": "name: l\nruns: {using: composite, steps: []}\n",
    ".github/workflows/leaf.yml": "name: l\non: {workflow_call: {}}\njobs: {}\n",
}


class FirstLineTests(unittest.TestCase):
    def test_a_multi_line_script_gives_its_first_line(self):
        self.assertEqual(first_line("make\nmake test"), "make")

    def test_leading_blank_lines_are_skipped(self):
        self.assertEqual(first_line("\n\n  echo hi\nnext"), "echo hi")

    def test_nothing_gives_an_empty_string(self):
        self.assertEqual((first_line(None), first_line("  \n ")), ("", ""))


class UsesRefTests(SiteCase):
    def setUp(self):
        super().setUp()
        self.ctx = self.context(FILES)
        self.links = self.ctx.links("actions/user.html")

    def test_a_local_action_links_to_its_page(self):
        ref = uses_ref(self.ctx, self.links, "./actions/lib")

        self.assertEqual((ref.text, ref.href, ref.external), ("lib", "lib.html", False))

    def test_a_local_workflow_links_to_its_page(self):
        ref = uses_ref(self.ctx, self.links, "./.github/workflows/leaf.yml")

        self.assertEqual((ref.text, ref.href), ("leaf", "../workflows/leaf.html"))

    def test_an_action_of_another_repository_links_to_that_repository_on_github(self):
        ref = uses_ref(self.ctx, self.links, "actions/checkout@v4")

        self.assertEqual(
            (ref.text, ref.href, ref.external),
            ("actions/checkout@v4", "https://github.com/actions/checkout", True),
        )

    def test_a_docker_image_is_plain_text(self):
        ref = uses_ref(self.ctx, self.links, "docker://alpine:3")

        self.assertEqual((ref.text, ref.href), ("docker://alpine:3", None))

    def test_a_link_never_comes_from_the_text_of_the_reference(self):
        ref = uses_ref(self.ctx, self.links, "javascript:alert(1)")

        self.assertIsNone(ref.href)


class StepRowTests(SiteCase):
    def setUp(self):
        super().setUp()
        self.ctx = self.context(FILES)
        self.links = self.ctx.links("actions/user.html")

    def row(self, step, index=1):
        return step_row(self.ctx, self.links, index, step)

    def test_an_unnamed_use_step_shows_the_reference_as_its_main_line(self):
        row = self.row({"uses": "./actions/lib"})

        self.assertEqual((row.kind, row.main.text, row.main.href), ("uses", "lib", "lib.html"))
        self.assertEqual((row.subs, row.where), ((), "action in this repo"))

    def test_a_named_use_step_moves_the_reference_below_its_name(self):
        row = self.row({"name": "Check out", "uses": "actions/checkout@v4"})

        self.assertEqual(row.main.text, "Check out")
        self.assertEqual(
            [(s.text, s.ref.text) for s in row.subs], [("uses", "actions/checkout@v4")]
        )
        self.assertEqual((row.where, row.where_external), ("external", True))

    def test_a_run_step_without_a_name_shows_its_first_line(self):
        row = self.row({"run": "make\nmake test"})

        self.assertEqual((row.kind, row.main.text, row.where), ("run", "make", "inline script"))

    def test_a_named_run_step_keeps_the_first_line_as_a_sub_line(self):
        row = self.row({"name": "Build", "run": "make\nmake test"})

        self.assertEqual((row.main.text, [s.text for s in row.subs]), ("Build", ["make"]))

    def test_a_condition_is_added_after_the_other_sub_lines(self):
        row = self.row({"name": "Build", "run": "make", "if": "always()"})

        self.assertEqual([s.text for s in row.subs], ["make", "if: always()"])

    def test_a_condition_of_false_is_listed(self):
        row = self.row({"run": "x", "if": False})

        self.assertEqual([s.text for s in row.subs], ["if: false"])

    def test_the_row_keeps_the_position_it_was_given(self):
        self.assertEqual(self.row({"run": "x"}, index=7).index, 7)

    def test_a_step_that_is_not_a_mapping_still_gives_a_row(self):
        row = self.row("oops")

        self.assertEqual((row.kind, row.main.text), ("run", ""))


class StepsBodyTests(SiteCase):
    def test_steps_are_numbered_from_one_in_order(self):
        ctx = self.context(FILES)

        body = steps_body(ctx, ctx.links("actions/user.html"), [{"run": "a"}, {"run": "b"}])

        self.assertEqual([(r.index, r.main.text) for r in body.rows], [(1, "a"), (2, "b")])


if __name__ == "__main__":
    unittest.main()
