import unittest
from unittest import mock

from actions_atlas import _flowdraw, _flowreport
from actions_atlas._flowreport import MAX_COMMENT_CHARS, code_span, render_comment
from helpers import FlowCase

JOB = "    runs-on: x\n    steps: [{run: a}]\n"


def workflow(jobs: str = "a") -> str:
    return "name: W\non: push\njobs:\n" + "".join(f"  {name}:\n{JOB}" for name in jobs.split())


class CodeSpanTests(unittest.TestCase):
    def test_a_lone_surrogate_can_be_written_as_utf8(self):
        code_span("a\udc80b").encode("utf-8")

    def test_a_backtick_run_gets_a_longer_fence(self):
        self.assertEqual(code_span("a``b"), "```a``b```")

    def test_a_leading_backtick_is_padded(self):
        self.assertEqual(code_span("`a"), "`` `a ``")

    def test_line_breaks_collapse(self):
        self.assertEqual(code_span("a\nb"), "`a b`")

    def test_a_direction_override_does_not_reach_the_comment(self):
        self.assertEqual(code_span("a\u202egnp.yml"), "`a gnp.yml`")

    def test_empty_text_still_makes_a_span(self):
        self.assertEqual(code_span(""), "`-`")


class RenderCommentTests(FlowCase):
    def test_nothing_changed_gives_an_empty_string(self):
        self.assertEqual(
            render_comment(self.compare({"w.yml": workflow()}, {"w.yml": workflow()})), ""
        )

    def test_a_changed_workflow_has_a_heading_a_fence_and_a_legend(self):
        text = render_comment(self.compare({"w.yml": workflow("a")}, {"w.yml": workflow("a b")}))

        self.assertIn("### `W`, changed\n<sub>`.github/workflows/w.yml`</sub>", text)
        self.assertEqual(text.count("```mermaid"), 1)
        self.assertEqual(text.count("```"), 2)
        self.assertIn("Legend: green = new.", text)

    def test_the_legend_lists_only_the_states_used(self):
        text = render_comment(self.compare({"w.yml": workflow("a b")}, {"w.yml": workflow("a")}))

        self.assertIn("Legend: red dashed = removed.", text)
        self.assertNotIn("green", text)

    def test_hostile_names_reach_the_heading_only_inside_code_spans(self):
        hostile = "[x](http://e.test) @octocat #12 <img src=x> `` ```"
        head = f"name: '{hostile}'\non: push\njobs:\n  a:\n{JOB}"

        text = render_comment(self.compare({}, {"w.yml": head}))
        heading = text.splitlines()[0]

        self.assertTrue(heading.startswith("### ```` "))
        self.assertIn(" ````, new workflow", heading)

    def test_a_renamed_file_is_one_entry_that_names_the_old_file(self):
        base = {"old.yml": workflow("a b")}
        head = {"new.yml": workflow("a b")}

        text = render_comment(self.compare(base, head))

        self.assertIn("### `W`, renamed", text)
        self.assertIn("`.github/workflows/new.yml`, renamed from `.github/workflows/old.yml`", text)
        self.assertNotIn("removed", text)
        self.assertNotIn("Legend", text)

    def test_a_trigger_change_makes_the_workflow_changed_with_an_amber_trigger(self):
        base = {"w.yml": workflow()}
        head = {"w.yml": workflow().replace("on: push", "on: pull_request")}

        text = render_comment(self.compare(base, head))

        self.assertIn("pull_request<br/>trigger changed", text)
        self.assertIn("class t0 changed;", text)
        self.assertIn("Legend: amber = changed.", text)

    def test_a_file_that_cannot_be_read_is_reported_not_compared(self):
        bad = workflow() + "  b: [\n"

        text = render_comment(self.compare({"w.yml": workflow()}, {"w.yml": bad}))

        self.assertIn("### `w.yml`, could not be read", text)
        self.assertIn("Not compared, it could not be read: `head: invalid YAML", text)
        self.assertNotIn("```mermaid", text)
        self.assertNotIn("removed", text)

    def test_workflow_level_changes_are_worded_under_the_heading(self):
        head = workflow().replace(
            "on: push", "on: pull_request\npermissions: write-all\nenv: {A: 1}"
        )

        text = render_comment(self.compare({"w.yml": workflow()}, {"w.yml": head}))

        self.assertIn(
            "Workflow-level changes: trigger, permissions, env.", text.split("```mermaid")[0]
        )

    def test_the_not_drawn_list_says_renamed(self):
        base = {f"z{n}.yml": workflow().replace("a:", f"a{n}:") for n in range(6)}
        head = {f"y{n}.yml": workflow().replace("a:", f"a{n}:") for n in range(6)}

        text = render_comment(self.compare(base, head))

        self.assertEqual(text.count("```mermaid"), 5)
        self.assertIn("`.github/workflows/y5.yml`), renamed", text.split("<details>")[1])

    def render_with_limit(self, limit: int, head: dict[str, str]) -> str:
        with mock.patch.object(_flowreport, "MAX_COMMENT_CHARS", limit):
            return render_comment(self.compare({}, head))

    def test_a_diagram_that_does_not_fit_the_room_becomes_a_list(self):
        text = self.render_with_limit(1400, {"a.yml": workflow("a b c d e f g h")})

        self.assertIn("The diagram is too large to render", text)
        self.assertNotIn("not drawn", text)
        self.assertLessEqual(len(text), 1400)

    def test_a_list_that_does_not_fit_either_goes_to_the_not_drawn_list(self):
        text = self.render_with_limit(1100, {"a.yml": workflow("a b c d e f g h")})

        self.assertIn("1 more changed workflows, not drawn", text)
        self.assertNotIn("The diagram is too large", text)
        self.assertLessEqual(len(text), 1100)

    def test_the_not_drawn_list_stops_before_the_limit(self):
        head = {f"w{n:02}.yml": workflow() for n in range(30)}

        text = self.render_with_limit(2400, head)

        self.assertLessEqual(len(text), 2400)
        self.assertRegex(text, r"- \.\.\. and \d+ more")
        self.assertEqual(text.count("```mermaid"), 5)

    def test_more_than_five_workflows_draw_five_and_list_the_rest(self):
        names = [f"w{n}.yml" for n in range(8)]
        head = {name: workflow() for name in names}

        text = render_comment(self.compare({}, head))

        self.assertEqual(text.count("```mermaid"), 5)
        self.assertIn("<details>", text)
        self.assertIn("3 more changed workflows, not drawn", text)
        self.assertIn("`.github/workflows/w7.yml`", text.split("<details>")[1])

    def test_a_diagram_too_large_for_mermaid_becomes_a_list(self):
        with mock.patch.object(_flowdraw, "MAX_DIAGRAM_CHARS", 50):
            text = render_comment(self.compare({}, {"w.yml": workflow("a b")}))

        self.assertNotIn("```mermaid", text)
        self.assertIn("The diagram is too large to render", text)
        self.assertIn("- `a` (`a`): new", text)

    def test_the_comment_never_passes_githubs_limit(self):
        head = {f"w{n}.yml": workflow(" ".join(f"job{m}" for m in range(120))) for n in range(5)}
        head |= {f"x{n}.yml": workflow() for n in range(300)}

        text = render_comment(self.compare({}, head))

        self.assertLessEqual(len(text), MAX_COMMENT_CHARS)
        self.assertIn("<details>", text)


if __name__ == "__main__":
    unittest.main()
