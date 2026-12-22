import re
import time
import unittest
from unittest import mock

from actions_atlas import _flowdraw
from actions_atlas._flowdiff import ChangeState, JobDiff
from actions_atlas._flowdraw import (
    MAX_STEP_NODES,
    escape,
    render_diagram,
    shorten,
)
from helpers import FlowCase

HOSTILE = (
    'x"]\nclick j1 href "http://evil.test"',
    "%%{init: {'securityLevel': 'loose'}}%%",
    "<img src=x onerror=alert(1)><script>1</script>",
    "[click me](http://evil.test) @octocat Fixes #123 `code` ```",
    'a --> b; subgraph z["q"]; end',
)
LINE = re.compile(
    r"^(flowchart TD|    classDef \w+ [^\"]+;|    t0\(\[\".*\"\]\)|    j\d+\[\".*\"\]"
    r"|    subgraph j\d+\[\".*\"\]|        direction TB|        j\d+s\d+\[\".*\"\]"
    r"|        j\d+(s\d+)? (-->|-\.->) j\d+s\d+|    end"
    r"|    (t0|j\d+) (-->|-\.->)(\|\".*\"\|)? j\d+|    class [\w,]+ \w+;)$"
)
LABEL_TEXT = re.compile(r"[\w .,/+=:'#;-]*")


def assert_safe(case: unittest.TestCase, diagram: str) -> None:
    for line in diagram.splitlines():
        case.assertRegex(line, LINE)
        for label in re.findall(r'"([^"]*)"', line):
            bare = label.replace("<b>", "").replace("</b>", "").replace("<br/>", "")
            case.assertRegex(bare, LABEL_TEXT)
            case.assertEqual(label.count("<b>"), label.count("</b>"))
    case.assertNotIn("```", diagram)


def workflow(job_name: str = "Build", condition: str = "", steps: str = "      - run: x") -> str:
    cond = f"    if: {condition}\n" if condition else ""
    return (
        f"on: push\njobs:\n  a:\n    name: {job_name}\n{cond}    runs-on: x\n    steps:\n{steps}\n"
    )


class EscapeTests(unittest.TestCase):
    def test_plain_text_is_kept(self):
        self.assertEqual(escape("deploy / tag v1.2"), "deploy / tag v1.2")

    def test_markup_and_quotes_become_entities(self):
        self.assertEqual(escape('a"<b>'), "a#34;#60;b#62;")

    def test_the_entity_marker_itself_is_escaped(self):
        self.assertEqual(escape("#35;"), "#35;35#59;")

    def test_line_breaks_and_control_characters_collapse_to_spaces(self):
        self.assertEqual(escape("a\n\r\tb\x00c"), "a b c")

    def test_shorten_cuts_with_an_ellipsis(self):
        self.assertEqual(shorten("abcdef", 4), "abc\u2026")


class RenderDiagramTests(FlowCase):
    def diagram(self, base: str, head: str) -> str:
        text = render_diagram(self.compare_one(base, head))
        assert text is not None
        return text

    def test_the_trigger_comes_first_and_a_job_without_needs_hangs_from_it(self):
        head = "on:\n  push:\n    branches: [main]\njobs:\n  a:\n    runs-on: x\n    steps: [{run: a}]\n"

        text = self.diagram("on:\n  push:\n    branches: [main]\njobs: {}\n", head)

        self.assertIn('t0(["push: main"])', text)
        self.assertIn("t0 --> j1", text)

    def test_jobs_follow_needs_order_and_edges_follow_needs(self):
        head = """
        on: push
        jobs:
          last:
            needs: [mid]
            runs-on: x
            steps: [{run: a}]
          first:
            runs-on: x
            steps: [{run: a}]
          mid:
            needs: first
            runs-on: x
            steps: [{run: a}]
        """

        text = render_diagram(self.compare({}, {"w.yml": head})[0])

        self.assertLess(text.index("<b>first"), text.index("<b>mid"))
        self.assertLess(text.index("<b>mid"), text.index("<b>last"))
        self.assertIn("j1 --> j2", text)
        self.assertIn("j2 --> j3", text)

    def test_the_second_line_is_the_called_workflow_the_single_action_or_the_step_count(self):
        head = """
        on: push
        jobs:
          a:
            uses: org/repo/.github/workflows/ci.yml@v1
          b:
            runs-on: x
            steps: [{uses: actions/checkout@v4}]
          c:
            runs-on: x
            steps: [{run: a}, {run: b}]
          d:
            runs-on: x
            steps: [{uses: ./.github/actions/local}]
        """

        text = render_diagram(self.compare({}, {"w.yml": head})[0])

        self.assertIn("<b>a</b><br/>ci.yml<br/>new", text)
        self.assertIn("<b>b</b><br/>actions/checkout<br/>new", text)
        self.assertIn("<b>c</b><br/>2 steps<br/>new", text)
        self.assertIn("<b>d</b><br/>local<br/>new", text)

    def test_an_edge_label_shows_the_target_condition_without_the_expression_markers(self):
        head = "on: push\njobs:\n  a:\n    runs-on: x\n    steps: [{run: a}]\n  b:\n    needs: a\n    if: ${{ github.ref == 'refs/heads/main' }}\n    runs-on: x\n    steps: [{run: a}]\n"

        text = render_diagram(self.compare({}, {"w.yml": head})[0])

        self.assertIn("j1 -->|\"if github.ref == 'refs/heads/main'\"| j2", text)
        self.assertNotIn("${{", text)

    def test_a_long_condition_is_shortened(self):
        text = self.diagram(workflow(), workflow(condition="a == '" + "x" * 200 + "'"))

        self.assertLess(len(max(text.splitlines(), key=len)), 200)

    def test_states_use_one_class_each_with_stroke_only(self):
        base = "on: push\njobs:\n  old:\n    runs-on: x\n    steps: [{run: a}]\n  keep:\n    runs-on: x\n    steps: [{run: a}]\n  chg:\n    runs-on: x\n    steps: [{run: a}]\n"
        head = base.replace("  old:", "  fresh:").replace(
            "runs-on: x\n    steps: [{run: a}]\n", "runs-on: x\n    steps: [{run: a}]\n", 1
        )
        head = head.replace("  chg:\n    runs-on: x", "  chg:\n    runs-on: y")

        text = self.diagram(base, head)

        self.assertIn("class j1 added;", text)
        self.assertRegex(text, r"class j\d changed;")
        self.assertIn("removed;", text)
        for line in text.splitlines():
            if "classDef" in line:
                self.assertNotRegex(line, r"fill|color:")
        self.assertIn("stroke-dasharray", text)

    def test_a_removed_job_stays_with_its_old_edges_dashed(self):
        base = "on: push\njobs:\n  a:\n    runs-on: x\n    steps: [{run: a}]\n  b:\n    needs: a\n    runs-on: x\n    steps: [{run: a}]\n"
        head = "on: push\njobs:\n  a:\n    runs-on: x\n    steps: [{run: a}]\n"

        text = self.diagram(base, head)

        self.assertIn("<b>b</b><br/>1 step<br/>removed", text)
        self.assertIn("j1 -.-> j2", text)

    def test_a_job_with_changed_steps_is_a_subgraph_and_edges_point_at_it(self):
        base = "on: push\njobs:\n  a:\n    runs-on: x\n    steps: [{run: a}]\n  b:\n    needs: a\n    runs-on: x\n    steps: [{name: p, run: 1}, {name: q, run: 2}]\n"
        head = base.replace("{name: q, run: 2}", "{name: q, run: 2}, {name: r, run: 3}")

        text = self.diagram(base, head)

        self.assertIn('subgraph j2["<b>b</b><br/>2 steps -#62; 3 steps"]', text)
        self.assertIn("j2s1", text)
        self.assertIn("j1 --> j2", text)
        self.assertNotRegex(text, r"j1 --> j2s")
        self.assertIn("<b>r</b><br/>new", text)
        self.assertIn("2 steps unchanged", text)
        self.assertIn("class j2 changed;", text)

    def test_a_removed_step_and_a_moved_step_are_worded(self):
        base = workflow(
            steps="      - {name: a, run: 1}\n      - {name: b, run: 2}\n      - {name: c, run: 3}"
        )
        head = workflow(steps="      - {name: c, run: 3}\n      - {name: a, run: 1}")

        text = self.diagram(base, head)

        self.assertIn("<b>b</b><br/>removed", text)
        self.assertIn("moved", text)
        self.assertRegex(text, r"j1s\d -\.-> j1s\d")

    def test_more_than_the_step_cap_shows_a_count_of_the_rest(self):
        many = "\n".join(f"      - {{name: s{n}, run: {n}}}" for n in range(30))
        head = workflow(steps=many)
        base = workflow(steps="      - {name: s0, run: 0}")

        text = self.diagram(base, head)

        self.assertEqual(len(re.findall(r"j1s\d+\[", text)), MAX_STEP_NODES + 1)
        self.assertIn('["+18 more"]', text)

    def test_a_step_is_named_by_name_then_action_then_script(self):
        head = workflow(
            steps="      - {name: Named, run: x}\n      - {uses: a/b@v1}\n      - run: |\n          echo hi\n          more"
        )
        base = workflow(steps="      - {run: other}")

        text = self.diagram(base, head)

        for expected in ("<b>Named</b>", "<b>a/b</b>", "<b>echo hi</b>"):
            self.assertIn(expected, text)

    def test_a_diagram_over_mermaids_edge_limit_is_refused(self):
        jobs = "".join(f"  j{n}:\n    runs-on: x\n    steps: [{{run: x}}]\n" for n in range(600))
        diff = self.compare({}, {"w.yml": "on: push\njobs:\n" + jobs})[0]

        self.assertIsNone(render_diagram(diff))

    def test_the_trigger_node_lists_events_and_caps_the_lines(self):
        head = "on: [push, pull_request, release, issues, watch, fork]\njobs:\n  a:\n    runs-on: x\n    steps: [{run: a}]\n"

        text = render_diagram(self.compare({}, {"w.yml": head})[0])

        self.assertIn("push<br/>pull_request<br/>release<br/>issues<br/>+2 more", text)

    def test_schedules_and_tags_show_their_detail(self):
        head = "on:\n  schedule:\n    - cron: '0 3 * * *'\n  push:\n    tags: ['v*']\njobs:\n  a:\n    runs-on: x\n    steps: [{run: a}]\n"

        text = render_diagram(self.compare({}, {"w.yml": head})[0])

        self.assertIn("schedule: 0 3 #42; #42; #42;<br/>push: tags v#42;", text)


class EdgeTests(FlowCase):
    def edges(self, jobs: str) -> list[str]:
        head = "on: push\njobs:\n" + jobs
        text = render_diagram(self.compare({}, {"w.yml": head})[0])
        return [line.strip() for line in text.splitlines() if "->" in line]

    def job(self, name: str, needs: str = "", extra: str = "") -> str:
        line = f"    needs: {needs}\n" if needs else ""
        return f"  {name}:\n{line}{extra}    runs-on: x\n    steps: [{{run: a}}]\n"

    def test_a_need_that_another_need_already_implies_is_not_drawn(self):
        jobs = self.job("a") + self.job("b", "a") + self.job("c", "[a, b]")

        self.assertEqual(self.edges(jobs), ["t0 --> j1", "j1 --> j2", "j2 --> j3"])

    def test_independent_needs_both_stay(self):
        jobs = self.job("a") + self.job("b") + self.job("c", "[a, b]")

        self.assertEqual(self.edges(jobs), ["t0 --> j1", "t0 --> j2", "j1 --> j3", "j2 --> j3"])

    def test_a_cycle_does_not_hang_and_keeps_its_edges(self):
        jobs = self.job("a", "b") + self.job("b", "a")

        self.assertEqual(len(self.edges(jobs)), 2)

    def test_a_long_chain_with_every_shortcut_stays_a_line(self):
        names = [f"n{n}" for n in range(60)]
        jobs = self.job("n0") + "".join(
            self.job(name, "[" + ", ".join(names[:n]) + "]") for n, name in enumerate(names) if n
        )

        self.assertEqual(len(self.edges(jobs)), 60)

    def test_the_condition_is_on_one_incoming_edge_only(self):
        jobs = (
            self.job("a") + self.job("b") + self.job("c", "[a, b]", "    if: github.ref == 'x'\n")
        )

        labelled = [edge for edge in self.edges(jobs) if "|" in edge]

        self.assertEqual(labelled, ["j1 -->|\"if github.ref == 'x'\"| j3"])

    def test_the_needs_output_prefix_is_dropped_from_the_condition(self):
        jobs = self.job("a") + self.job("b", "a", "    if: needs.a.outputs.released == 'true'\n")

        self.assertIn("j1 -->|\"if released == 'true'\"| j2", self.edges(jobs))


class ConditionTests(FlowCase):
    def label(self, condition: str) -> str:
        return _flowdraw._condition_label(condition)

    def test_a_single_expression_loses_its_markers(self):
        self.assertEqual(self.label("${{ github.ref == 'x' }}"), "if github.ref == 'x'")

    def test_two_expressions_stay_whole(self):
        label = self.label("${{ github.a }} && ${{ github.b }}")

        self.assertEqual(label.count("#36;#123;#123;"), 2)
        self.assertEqual(label.count("#125;#125;"), 2)

    def test_text_that_only_starts_or_ends_like_an_expression_stays_whole(self):
        self.assertIn("#36;#123;#123;", self.label("${{ a"))
        self.assertIn("#125;#125;", self.label("a }}"))

    def test_an_unterminated_expression_with_many_spaces_is_not_slow(self):
        started = time.monotonic()

        self.label("${{" + " " * 3000 + "x")

        self.assertLess(time.monotonic() - started, 1)

    def test_the_needs_output_prefix_and_a_leading_github_event_are_dropped(self):
        self.assertEqual(self.label("needs.a.outputs.x == 'y'"), "if x == 'y'")
        self.assertEqual(
            self.label("github.event.pull_request.draft != true"),
            "if pull_request.draft #33;= true",
        )

    def test_a_condition_of_sixty_characters_is_not_cut(self):
        condition = "a" * 57
        self.assertEqual(self.label(condition), f"if {condition}")

    def test_a_longer_condition_is_cut_with_an_ellipsis(self):
        self.assertTrue(self.label("a" * 58).endswith("#8230;"))


class LinkTests(unittest.TestCase):
    def test_a_colon_before_two_slashes_is_written_as_an_entity(self):
        self.assertEqual(escape("see https://evil.test/x"), "see https#58;//evil.test/x")

    def test_other_colons_stay(self):
        self.assertEqual(escape("push: main"), "push: main")


class SurrogateTests(unittest.TestCase):
    def test_a_lone_surrogate_cannot_reach_the_output(self):
        escape("a\udc80b").encode("utf-8")


class JobLimitTests(FlowCase):
    def jobs(self, count: int, extra: str = "") -> str:
        text = "on: push\njobs:\n  j0: {runs-on: x}\n"
        text += "".join(f"  j{n}: {{needs: j0, runs-on: x}}\n" for n in range(1, count))
        return text + extra

    def render(self, head: str):
        return render_diagram(self.compare({}, {"w.yml": head})[0])

    def test_exactly_the_edge_limit_is_drawn(self):
        text = self.render(self.jobs(500))

        self.assertEqual(text.count("->"), 500)

    def test_one_edge_more_than_the_limit_is_refused(self):
        extra = "  last: {needs: [j0, j1], runs-on: x}\n"

        self.assertIsNone(self.render(self.jobs(499, extra)))

    def test_more_jobs_than_the_edge_limit_are_refused_before_anything_is_ordered(self):
        diff = self.compare({}, {"w.yml": self.jobs(501)})[0]

        with mock.patch.object(_flowdraw, "_ordered", side_effect=AssertionError("ordered")):
            self.assertIsNone(render_diagram(diff))

    def test_the_order_of_a_long_reversed_chain_is_found_in_linear_time(self):
        jobs = tuple(
            JobDiff(f"a{n}", ChangeState.ADDED, ("new",), {"needs": f"a{n + 1}"})
            for n in range(20_000)
        )
        started = time.monotonic()

        ordered = _flowdraw._ordered(jobs)

        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual([job.job_id for job in ordered][:2], ["a19999", "a19998"])
        self.assertEqual(len(ordered), 20_000)

    def test_a_cycle_still_orders_every_job_once(self):
        jobs = tuple(
            JobDiff(name, ChangeState.ADDED, ("new",), {"needs": other})
            for name, other in (("a", "b"), ("b", "a"), ("c", "a"))
        )

        ordered = _flowdraw._ordered(jobs)

        self.assertEqual(sorted(job.job_id for job in ordered), ["a", "b", "c"])
        self.assertEqual(ordered[-1].job_id, "c")

    def test_a_job_that_needs_two_jobs_of_a_cycle_keeps_both_edges(self):
        head = "on: push\njobs:\n  a: {needs: b}\n  b: {needs: a}\n  c: {needs: [a, b]}\n"

        text = self.render(head)

        self.assertIn("j1 --> j3", text)
        self.assertIn("j2 --> j3", text)

    def test_above_the_reduction_limit_every_need_is_drawn(self):
        head = "on: push\njobs:\n  a: {runs-on: x}\n  b: {needs: a}\n  c: {needs: [a, b]}\n"

        with mock.patch.object(_flowdraw, "MAX_REDUCED_JOBS", 2):
            text = self.render(head)

        self.assertIn("j1 --> j3", text)

    def test_at_the_reduction_limit_a_shortcut_is_still_dropped(self):
        head = "on: push\njobs:\n  a: {runs-on: x}\n  b: {needs: a}\n  c: {needs: [a, b]}\n"

        with mock.patch.object(_flowdraw, "MAX_REDUCED_JOBS", 3):
            text = self.render(head)

        self.assertNotIn("j1 --> j3", text)


class UnknownNeedsTests(FlowCase):
    def test_a_job_that_needs_a_job_that_does_not_exist_says_so(self):
        head = "on: push\njobs:\n  a:\n    needs: ghost\n    runs-on: x\n    steps: []\n"

        text = render_diagram(self.compare({}, {"w.yml": head})[0])

        self.assertIn("<b>a</b><br/>0 steps<br/>new, needs unknown job", text)
        self.assertIn("t0 --> j1", text)

    def test_the_words_are_also_in_the_title_of_a_job_drawn_with_its_steps(self):
        base = "on: push\njobs:\n  a:\n    needs: ghost\n    steps: [{run: a}]\n"
        head = base.replace("{run: a}", "{run: a}, {run: b}")

        text = render_diagram(self.compare_one(base, head))

        self.assertIn("needs unknown job", text.split("subgraph")[1].splitlines()[0])

    def test_a_job_whose_needs_all_exist_has_no_such_words(self):
        head = "on: push\njobs:\n  a: {runs-on: x}\n  b: {needs: a}\n"

        self.assertNotIn("unknown", render_diagram(self.compare({}, {"w.yml": head})[0]))


class RemovedJobNeedsTests(FlowCase):
    def edges(self, text: str) -> list[str]:
        return [line.strip() for line in text.splitlines() if "->" in line]

    def test_a_job_that_still_needs_a_job_removed_since_has_no_edge_from_it(self):
        base = "on: push\njobs:\n  a: {runs-on: x}\n  b: {needs: a, runs-on: x}\n"
        head = "on: push\njobs:\n  b: {needs: a, runs-on: x}\n"

        text = render_diagram(self.compare_one(base, head))

        self.assertEqual(self.edges(text), ["t0 -.-> j1", "t0 --> j2"])
        self.assertIn(
            "<b>b</b><br/>1 step<br/>needs unknown job", text.replace("0 steps", "1 step")
        )

    def test_a_removed_job_keeps_its_needs_on_other_removed_jobs(self):
        base = "on: push\njobs:\n  a: {runs-on: x}\n  b: {needs: a, runs-on: x}\n"
        head = "on: push\njobs:\n  c: {runs-on: x}\n"

        text = render_diagram(self.compare_one(base, head))

        self.assertIn("j2 -.-> j3", self.edges(text))
        self.assertNotIn("unknown", text.split("<b>b</b>")[1].splitlines()[0])

    def test_a_removed_job_may_need_a_job_that_is_still_there(self):
        base = "on: push\njobs:\n  a: {runs-on: x}\n  b: {needs: a, runs-on: x}\n"
        head = "on: push\njobs:\n  a: {runs-on: x}\n"

        text = render_diagram(self.compare_one(base, head))

        self.assertIn("j1 -.-> j2", self.edges(text))
        self.assertNotIn("unknown", text)


class TriggerTextTests(FlowCase):
    def test_branches_written_as_plain_text_are_shown(self):
        head = "on: {push: {branches: main}}\njobs:\n  a: {runs-on: x}\n"

        self.assertIn('t0(["push: main"])', render_diagram(self.compare({}, {"w.yml": head})[0]))

    def test_tags_written_as_plain_text_are_shown(self):
        head = "on: {push: {tags: 'v*'}}\njobs:\n  a: {runs-on: x}\n"

        self.assertIn("push: tags v#42;", render_diagram(self.compare({}, {"w.yml": head})[0]))


class HostileTextTests(FlowCase):
    def quoted(self, text: str) -> str:
        return "'" + text.replace("'", "''") + "'"

    def test_hostile_job_names_stay_inside_their_label(self):
        for text in HOSTILE:
            with self.subTest(text):
                head = workflow(job_name=self.quoted(text))

                diagram = render_diagram(self.compare({}, {"w.yml": head})[0])

                assert_safe(self, diagram)

    def test_hostile_conditions_stay_inside_their_edge_label(self):
        for text in HOSTILE:
            with self.subTest(text):
                head = (
                    "on: push\njobs:\n  a:\n    runs-on: x\n    steps: [{run: a}]\n"
                    f"  b:\n    needs: a\n    if: {self.quoted(text)}\n    runs-on: x\n    steps: [{{run: a}}]\n"
                )

                diagram = render_diagram(self.compare({}, {"w.yml": head})[0])

                assert_safe(self, diagram)

    def test_hostile_step_names_and_scripts_stay_inside_their_node(self):
        for text in HOSTILE:
            with self.subTest(text):
                base = workflow(steps="      - {run: old}")
                head = workflow(
                    steps=f"      - {{name: {self.quoted(text)}, run: a}}\n      - run: {self.quoted(text)}"
                )

                diagram = render_diagram(self.compare_one_pair(base, head))

                assert_safe(self, diagram)

    def test_hostile_triggers_stay_inside_the_trigger_node(self):
        head = "on:\n  push:\n    branches: ['x\"]\\nclick j1 %%{init}%% <b>']\njobs:\n  a:\n    runs-on: x\n    steps: [{run: a}]\n"

        diagram = render_diagram(self.compare({}, {"w.yml": head})[0])

        assert_safe(self, diagram)

    def test_node_ids_never_come_from_the_input(self):
        head = "on: push\njobs:\n  'a b\"] click':\n    runs-on: x\n    steps: [{run: a}]\n"

        diagram = render_diagram(self.compare({}, {"w.yml": head})[0])

        self.assertIn("j1[", diagram)
        assert_safe(self, diagram)

    def compare_one_pair(self, base: str, head: str):
        return self.compare_one(base, head)


if __name__ == "__main__":
    unittest.main()
