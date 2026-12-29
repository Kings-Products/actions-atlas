import re
import unittest

from actions_atlas.model import Edge, Handoff, HandoffKind, Handoffs
from actions_atlas.render._graph import (
    _possible_edges,
    column_depths,
    existing_needs,
    shown_handoffs,
)
from render.support import SiteCase, broken_links, read_page

WORKFLOW = """
name: w
on: push
jobs:
{jobs}
"""


def jobs(**needs):
    return {name: {"needs": value} if value else {} for name, value in needs.items()}


class ColumnDepthsTests(unittest.TestCase):
    def test_a_job_sits_one_column_after_its_deepest_dependency(self):
        depth = column_depths(jobs(a=None, b="a", c=["a", "b"]))

        self.assertEqual(depth, {"a": 0, "b": 1, "c": 2})

    def test_a_dependency_on_a_missing_job_is_ignored(self):
        self.assertEqual(column_depths(jobs(a="ghost")), {"a": 0})

    def test_a_cycle_still_gets_a_layout(self):
        depth = column_depths(jobs(a="b", b="a"))

        self.assertEqual(set(depth), {"a", "b"})

    def test_a_job_that_needs_itself_gets_a_layout(self):
        self.assertEqual(column_depths(jobs(a="a")), {"a": 0})

    def test_a_long_chain_does_not_exhaust_the_recursion_limit(self):
        chain = {f"j{i}": {"needs": f"j{i - 1}"} if i else {} for i in range(3000)}

        self.assertEqual(column_depths(chain)["j2999"], 2999)

    def test_needs_that_name_existing_jobs_are_listed_in_order(self):
        self.assertEqual(existing_needs(jobs(a=None, b=["a", "x"]), "b"), ["a"])


def cards(page):
    """The cards of the drawing, by job id."""
    names = [e.text for e in page.find("span", cls="yf-name")]
    return dict(zip(names, page.find("article", cls="yf-card"), strict=True))


def edges(page):
    """The edges the script draws, as (from, to, style) with job ids."""
    names = {card.attrs["data-card"]: name for name, card in cards(page).items()}
    return [
        (names[e.attrs["data-from"]], names[e.attrs["data-to"]], e.attrs["data-line"])
        for e in page.find("template", cls="yf-edge")
    ]


class JobWidthTests(SiteCase):
    def width(self, *names: str) -> str:
        jobs = "".join(f"  {name}: {{runs-on: ubuntu-latest, steps: []}}\n" for name in names)
        site = self.build({".github/workflows/w.yml": "on: push\njobs:\n" + jobs})
        style = read_page(site, "workflows/w.html").find("div", cls="yf-graph")[0].attrs["style"]
        return re.search(r"--yf-w: (\d+)px", style).group(1)

    def test_a_single_job_gets_the_wide_card(self):
        self.assertEqual(self.width("only"), "420")

    def test_the_width_follows_the_longest_job_id_within_limits(self):
        self.assertEqual(self.width("a", "b"), "200")
        self.assertEqual(self.width("a", "x" * 100), "320")


def exit_row(name: str, job: str = "a", uncertain: bool = True, kind=HandoffKind.RUN_ARTIFACT):
    return Handoff(job, kind, name, "step", uncertain=uncertain)


class ShownHandoffsTests(unittest.TestCase):
    def test_an_uncertain_exit_an_edge_already_carries_is_not_drawn(self):
        handoffs = Handoffs([Edge("a", "b", ("x",), (), True)], [exit_row("x")], [])

        self.assertEqual(shown_handoffs(handoffs).exits, [])

    def test_an_uncertain_exit_no_edge_carries_is_drawn(self):
        handoffs = Handoffs([Edge("a", "b", ("y",), (), True)], [exit_row("x")], [])

        self.assertEqual(len(shown_handoffs(handoffs).exits), 1)

    def test_an_edge_from_another_job_does_not_hide_the_exit(self):
        handoffs = Handoffs([Edge("c", "b", ("x",), (), True)], [exit_row("x")], [])

        self.assertEqual(len(shown_handoffs(handoffs).exits), 1)

    def test_a_certain_exit_is_drawn_even_when_an_edge_carries_the_name(self):
        handoffs = Handoffs([Edge("a", "b", ("x",), ())], [exit_row("x", uncertain=False)], [])

        self.assertEqual(len(shown_handoffs(handoffs).exits), 1)

    def test_an_uncertain_exit_of_another_kind_is_drawn(self):
        row = exit_row("x", kind=HandoffKind.RELEASE_ASSET)
        handoffs = Handoffs([Edge("a", "b", ("x",), (), True)], [row], [])

        self.assertEqual(len(shown_handoffs(handoffs).exits), 1)

    def test_the_edges_and_entries_are_kept(self):
        entry = Handoff("a", HandoffKind.RUN_ARTIFACT, "in", "step", uncertain=True)
        edge = Edge("a", "b", ("x",), (), True)

        shown = shown_handoffs(Handoffs([edge], [], [entry]))

        self.assertEqual((shown.edges, shown.entries), ([edge], [entry]))


class PossibleEdgesTests(unittest.TestCase):
    def test_an_uncertain_edge_that_carries_nothing_is_not_counted(self):
        handoffs = Handoffs([Edge("a", "b", (), (), True), Edge("a", "c", ("x",), (), True)])

        self.assertEqual(_possible_edges(handoffs), 1)

    def test_a_value_alone_makes_an_uncertain_edge_count(self):
        handoffs = Handoffs([Edge("a", "b", (), ("v",), True), Edge("a", "c", ("x",), ())])

        self.assertEqual(_possible_edges(handoffs), 1)


class PossibleHandoffPageTests(SiteCase):
    UPLOAD = "{uses: actions/upload-artifact@v4, with: {name: '%s', path: o}}"
    DOWNLOAD = "{uses: actions/download-artifact@v4, with: {name: '%s'}}"

    def graph(self, jobs: str):
        site = self.build({".github/workflows/w.yml": "on: push\njobs:\n" + jobs})
        return read_page(site, "workflows/w.html")

    def unmatched(self):
        up = self.UPLOAD % "${{ matrix.t }}"
        return self.graph(f"  a: {{runs-on: ubuntu-latest, steps: [{up}]}}\n")

    def matched(self):
        up = self.UPLOAD % "x-${{ steps.s.outputs.v }}"
        down = self.DOWNLOAD % "x-${{ github.sha }}"
        return self.graph(
            f"  a: {{runs-on: ubuntu-latest, steps: [{up}]}}\n"
            f"  b: {{runs-on: ubuntu-latest, needs: a, steps: [{down}]}}\n"
        )

    def certain(self):
        up = self.UPLOAD % "dist"
        return self.graph(f"  a: {{runs-on: ubuntu-latest, steps: [{up}]}}\n")

    def test_a_possible_exit_is_marked_in_its_terminal_label_and_title(self):
        page = self.unmatched()
        terminal = page.find("button", cls="yf-port")[0]

        self.assertIn("may be kept in the run", terminal.attrs["aria-label"])
        self.assertIn("may be kept in the run", terminal.attrs["title"])
        self.assertIn("possible", [m.text for m in page.find("span", cls="yf-uncertain")])

    def test_a_possible_exit_is_listed_as_possible_in_its_job_card(self):
        page = self.unmatched()

        lists = [e for e in page.find("ul") if "may be kept in the run" in e.text]

        self.assertIn("possible", lists[0].text)

    def test_the_legend_explains_the_mark_once(self):
        page = self.unmatched()

        self.assertEqual(page.text().count("only a possibility"), 1)

    def test_the_caption_counts_the_possible_exit_apart(self):
        page = self.unmatched()

        self.assertIn(
            "1 output that may be kept in the run", page.find("p", cls="graph-caption")[0].text
        )

    def test_a_certain_exit_has_no_mark_and_no_legend_item(self):
        page = self.certain()

        self.assertNotIn("possible", page.text())
        self.assertIn("1 output leaving the workflow", page.find("p", cls="graph-caption")[0].text)

    def test_an_exit_an_uncertain_edge_carries_is_not_drawn_as_an_exit(self):
        page = self.matched()

        self.assertEqual(page.find("button", cls="yf-port"), [])
        self.assertNotIn("leaving the workflow", page.text())

    def test_a_possible_edge_is_marked_in_the_lists_of_both_jobs_and_the_caption(self):
        page = self.matched()

        items = [e for e in page.find("li") if e.text.strip().startswith(("from a", "to b"))]

        self.assertEqual(len(items), 2)
        self.assertTrue(all("possible" in item.text for item in items))
        self.assertIn(
            "1 hand-over that may not happen", page.find("p", cls="graph-caption")[0].text
        )

    def test_a_possible_edge_is_flagged_in_the_data_for_the_script(self):
        site = self.build(
            {
                ".github/workflows/w.yml": "on: push\njobs:\n"
                f"  a: {{runs-on: ubuntu-latest, steps: [{self.UPLOAD % 'x-${{ steps.s.outputs.v }}'}]}}\n"
                f"  b: {{runs-on: ubuntu-latest, needs: a, steps: [{self.DOWNLOAD % 'x-${{ github.sha }}'}]}}\n"
            }
        )

        edge = read_page(site, "workflows/w.html").find("template", cls="yf-edge")[0]

        self.assertIn("data-uncertain", edge.attrs)

    def mixed(self):
        token = "github-token: t"
        up = lambda name: self.UPLOAD % name  # noqa: E731
        return self.graph(
            f"  a: {{runs-on: ubuntu-latest, steps: [{up('dist')}, {up('${{ matrix.t }}')}]}}\n"
            f"  b: {{runs-on: ubuntu-latest, steps: [{up('p')}]}}\n"
            f"  c: {{runs-on: ubuntu-latest, needs: b, steps: [{self.DOWNLOAD % 'p'}]}}\n"
            f"  d: {{runs-on: ubuntu-latest, steps: [{up('x-${{ steps.s.outputs.v }}')}]}}\n"
            f"  e: {{runs-on: ubuntu-latest, needs: d, steps: [{self.DOWNLOAD % 'x-${{ github.sha }}'}]}}\n"
            "  f: {runs-on: ubuntu-latest, steps: [{uses: actions/download-artifact@v4, "
            f"with: {{name: out, run-id: 123, {token}}}}}]}}\n"
            "  g: {runs-on: ubuntu-latest, steps: [{uses: actions/download-artifact@v4, "
            f"with: {{name: any, run-id: '${{{{ steps.s.outputs.id }}}}', {token}}}}}]}}\n"
        )

    def test_the_caption_counts_the_sure_and_the_possible_ones_apart(self):
        text = self.mixed().find("p", cls="graph-caption")[0].text

        self.assertIn("1 file from outside the run,", text)
        self.assertIn("1 file that may come from outside the run", text)
        self.assertIn("1 output leaving the workflow", text)
        self.assertIn("1 output that may be kept in the run", text)
        self.assertIn("1 hand-over that may not happen", text)

    def test_only_the_guessed_rows_are_marked_in_the_job_cards(self):
        # The first line of each entry: whom it is about and, when guessed, its mark.
        rows = [" ".join(e.text.split()) for e in self.mixed().find("span", cls="yf-who")]

        marked = {text.removesuffix(" possible") for text in rows if text.endswith("possible")}
        plain = {text for text in rows if not text.endswith("possible")}

        self.assertEqual(
            marked,
            {
                "out · may be kept in the run",
                "to e",
                "may come from outside · Run artifact",
                "from d",
            },
        )
        self.assertEqual(
            plain, {"out · kept in the run", "to c", "from outside · Run artifact", "from b"}
        )


class GraphPageTests(SiteCase):
    def graph(self, text: str):
        site = self.build({".github/workflows/w.yml": text})
        return read_page(site, "workflows/w.html")

    @staticmethod
    def expand_buttons(page):
        return [b for b in page.find("button", cls="yf-btn") if "data-yf-all" in b.attrs]

    def test_each_job_is_a_card_in_the_column_of_its_depth(self):
        page = self.graph(
            "on: push\njobs:\n  a: {runs-on: ubuntu-latest, steps: []}\n"
            "  b: {runs-on: ubuntu-latest, needs: a, steps: []}\n"
        )

        columns = {name: card.attrs["data-col"] for name, card in cards(page).items()}

        self.assertEqual(columns, {"a": "0", "b": "1"})

    def test_a_card_records_the_jobs_it_needs_for_the_edge_script(self):
        page = self.graph(
            "on: push\njobs:\n  a: {runs-on: ubuntu-latest, steps: []}\n"
            "  b: {runs-on: ubuntu-latest, needs: [a, ghost], steps: []}\n"
        )

        self.assertEqual(edges(page), [("a", "b", "solid")])

    def test_a_workflow_with_a_cycle_renders_without_drawing_the_back_edge(self):
        page = self.graph(
            "on: push\njobs:\n  a: {runs-on: ubuntu-latest, needs: b, steps: []}\n"
            "  b: {runs-on: ubuntu-latest, needs: a, steps: []}\n"
        )

        self.assertEqual(len(cards(page)), 2)
        self.assertEqual(edges(page), [("b", "a", "solid")])

    def test_a_single_job_starts_open_and_has_no_expand_all(self):
        page = self.graph("on: push\njobs:\n  a: {runs-on: ubuntu-latest, steps: [{run: x}]}\n")

        self.assertEqual(page.find("button", cls="yf-head")[0].attrs["aria-expanded"], "true")
        self.assertNotIn("data-closed", cards(page)["a"].attrs)
        self.assertEqual(self.expand_buttons(page), [])

    def test_several_jobs_start_collapsed_with_an_expand_all_button(self):
        page = self.graph(
            "on: push\njobs:\n  a: {runs-on: ubuntu-latest, steps: [{run: x}]}\n"
            "  b: {runs-on: ubuntu-latest, steps: [{run: x}]}\n"
        )

        # The script closes the cards the markup marks, so that without it every step shows.
        self.assertTrue(all("data-closed" in card.attrs for card in cards(page).values()))
        self.assertEqual(len(self.expand_buttons(page)), 1)

    def test_a_card_border_class_follows_the_operating_system(self):
        page = self.graph(
            "on: push\njobs:\n  l: {runs-on: ubuntu-latest, steps: []}\n  w: {runs-on: windows-2022, steps: []}\n"
            "  m: {runs-on: macos-14, steps: []}\n  e: {runs-on: '${{ matrix.os }}', steps: []}\n"
            "  u: {runs-on: [self-hosted, gpu], steps: []}\n"
        )

        tones = {
            "yf-tone-amber",
            "yf-tone-blue",
            "yf-tone-slate",
            "yf-tone-dashed",
            "yf-tone-plain",
        }
        classes = {name: card.classes & tones for name, card in cards(page).items()}

        self.assertEqual(
            classes,
            {
                "l": {"yf-tone-amber"},
                "w": {"yf-tone-blue"},
                "m": {"yf-tone-slate"},
                "e": {"yf-tone-dashed"},
                "u": {"yf-tone-plain"},
            },
        )

    def test_an_unknown_runner_shows_its_raw_label_without_an_icon(self):
        page = self.graph("on: push\njobs:\n  u: {runs-on: [self-hosted, gpu], steps: []}\n")

        runner = page.find("span", cls="yf-line")[0]

        self.assertEqual(runner.text.strip(), "self-hosted, gpu")
        self.assertEqual(runner.attrs["title"], "Runner: self-hosted, gpu")
        self.assertEqual(
            [u for u in page.find("use") if u.attrs["href"].endswith(("-i-linux", "-i-variable"))],
            [],
        )

    def test_a_job_calling_a_workflow_links_to_it(self):
        site = self.build(
            {
                ".github/workflows/w.yml": "on: push\njobs:\n  c: {uses: ./.github/workflows/leaf.yml}\n",
                ".github/workflows/leaf.yml": "on: workflow_call\njobs:\n  x: {runs-on: ubuntu-latest, steps: []}\n",
            }
        )

        page = read_page(site, "workflows/w.html")

        self.assertIn("leaf.html", page.find("a", cls="yf-head")[0].attrs["href"])

    def test_a_call_to_an_external_workflow_links_to_its_repository(self):
        page = self.graph("on: push\njobs:\n  c: {uses: other/repo/.github/workflows/x.yml@v1}\n")

        self.assertEqual(
            page.find("a", cls="yf-head")[0].attrs["href"], "https://github.com/other/repo"
        )

    def test_a_step_condition_sits_behind_a_toggle(self):
        page = self.graph(
            "on: push\njobs:\n  a: {runs-on: ubuntu-latest, steps: [{run: x, if: always()}]}\n"
        )

        toggle = page.find("button", cls="yf-expand")[0]

        self.assertEqual(toggle.attrs["aria-expanded"], "false")
        self.assertIn(toggle.attrs["aria-controls"], page.ids())

    def test_artifact_handoffs_become_markers_data_and_terminals(self):
        site = self.build(
            {
                ".github/workflows/w.yml": "on: push\njobs:\n"
                "  a: {runs-on: ubuntu-latest, steps: [{uses: actions/upload-artifact@v4, with: {name: dist, path: o}}]}\n"
                "  b: {runs-on: ubuntu-latest, needs: a, steps: [{uses: actions/download-artifact@v4, with: {name: dist}}]}\n"
                "  c: {runs-on: ubuntu-latest, steps: [{uses: actions/upload-artifact@v4, with: {name: left, path: o}}]}\n"
            }
        )

        page = read_page(site, "workflows/w.html")

        self.assertEqual(len(page.find("button", cls="yf-port")), 1)
        marker = page.find("template", cls="yf-edge")[0]
        self.assertEqual(
            (marker.attrs["data-icon"], marker.attrs["data-label"]),
            ("file", "a passes to b: file dist"),
        )

    def test_a_terminal_shows_its_full_name_on_hover(self):
        name = "installer-of-the-latest-release-asset-with-a-long-name"
        site = self.build(
            {
                ".github/workflows/w.yml": "on: push\njobs:\n"
                "  c: {runs-on: ubuntu-latest, steps: [{uses: actions/upload-artifact@v4,"
                f" with: {{name: {name}, path: o}}}}]}}\n"
            }
        )

        terminal = read_page(site, "workflows/w.html").find("button", cls="yf-port")[0]

        self.assertIn(name, terminal.attrs["title"])

    def test_the_graph_data_cannot_close_its_script_element(self):
        site = self.build(
            {
                ".github/workflows/w.yml": "on: push\njobs:\n"
                "  a: {runs-on: ubuntu-latest, steps: [{uses: actions/upload-artifact@v4, with: {name: '</script><b>', path: o}}]}\n"
            }
        )

        html = (site / "workflows/w.html").read_text(encoding="utf-8")

        self.assertNotIn("</script><b>", html)

    INDIRECT = (
        "on: push\njobs:\n"
        "  a: {runs-on: ubuntu-latest, steps: [{uses: actions/upload-artifact@v4, with: {name: dist, path: o}}]}\n"
        "  b: {runs-on: ubuntu-latest, needs: a, steps: [{run: x}]}\n"
        "  c: {runs-on: ubuntu-latest, needs: b, steps: [{uses: actions/download-artifact@v4, with: {name: dist}}]}\n"
    )

    def test_a_handoff_past_a_job_in_between_is_listed_for_the_edge_script(self):
        page = self.graph(self.INDIRECT)

        into_c = [(source, line) for source, target, line in edges(page) if target == "c"]

        self.assertEqual(into_c, [("b", "solid"), ("a", "dotted")])

    def test_the_caption_counts_several_outputs_in_the_plural(self):
        upload = "      - uses: actions/upload-artifact@v4\n        with: {name: %s, path: x}\n"
        page = self.graph(
            "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n"
            + upload % "one"
            + upload % "two"
        )

        caption = page.find("p", cls="graph-caption")[0].text
        self.assertIn("2 outputs leaving the workflow", caption)

    def test_a_job_with_only_direct_needs_has_no_passes(self):
        page = self.graph(self.INDIRECT)

        self.assertEqual([line for _, target, line in edges(page) if target == "b"], ["solid"])

    def test_the_legend_and_caption_tell_about_a_handoff_past_a_job_in_between(self):
        page = self.graph(self.INDIRECT)

        self.assertIn("passed on past a job in between", page.text())
        self.assertIn("1 hand-over past a job in between", page.text())

    def test_a_job_that_uses_a_local_action_has_a_link_that_resolves(self):
        site = self.build(
            {
                "actions/build/action.yml": "name: b\nruns: {using: composite, steps: []}\n",
                ".github/workflows/w.yml": "on: push\njobs:\n  j: {uses: ./actions/build}\n",
            }
        )

        self.assertEqual(broken_links(site), [])
        head = read_page(site, "workflows/w.html").find("a", cls="yf-head")[0]
        self.assertEqual(head.attrs["href"], "../actions/build.html")

    ARTIFACTS = (
        "on: push\njobs:\n"
        "  a:\n    runs-on: ubuntu-latest\n    steps:\n"
        "      - {uses: actions/upload-artifact@v4, with: {name: made, path: o}}\n"
        "      - {uses: actions/upload-artifact@v4, with: {name: lost, path: o}}\n"
        "  b:\n    needs: a\n    runs-on: ubuntu-latest\n    steps:\n"
        "      - {uses: actions/download-artifact@v4, with: {name: made}}\n"
        "      - run: curl https://example.test/file\n"
    )
    OUTSIDE = "handoffs:\n  - {run: curl, role: entry, kind: download, name: fetched}\n"

    def test_the_legend_names_files_that_come_from_outside_and_leave_the_workflow(self):
        site = self.build(
            {".github/workflows/w.yml": self.ARTIFACTS, "actions-atlas.yml": self.OUTSIDE}
        )

        text = read_page(site, "workflows/w.html").text()

        self.assertIn("comes from outside the run", text)
        self.assertIn("leaves the workflow", text)

    def test_the_legend_omits_outside_and_leaving_files_when_there_are_none(self):
        text = self.graph("on: push\njobs:\n  a: {runs-on: ubuntu-latest, steps: []}\n").text()

        self.assertNotIn("comes from outside the run", text)
        self.assertNotIn("leaves the workflow", text)

    def test_a_card_lists_what_it_receives_and_what_it_passes_on(self):
        text = self.graph(self.ARTIFACTS).text()

        self.assertIn("passes on to b made", text)
        self.assertIn("receives from a made", text)

    def test_a_card_that_calls_a_workflow_lists_what_it_receives_too(self):
        site = self.build(
            {
                ".github/workflows/leaf.yml": (
                    "on: workflow_call\njobs:\n  x:\n    runs-on: ubuntu-latest\n    steps:\n"
                    "      - {uses: actions/download-artifact@v4, with: {name: made}}\n"
                ),
                ".github/workflows/w.yml": (
                    "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n"
                    "      - {uses: actions/upload-artifact@v4, with: {name: made, path: o}}\n"
                    "  b: {needs: a, uses: ./.github/workflows/leaf.yml}\n"
                ),
            }
        )

        text = read_page(site, "workflows/w.html").text()

        self.assertIn("receives from a made", text)

    def test_a_job_that_uses_a_local_action_is_announced_as_an_action(self):
        site = self.build(
            {
                "actions/build/action.yml": "name: b\nruns: {using: composite, steps: []}\n",
                ".github/workflows/w.yml": "on: push\njobs:\n  j: {uses: ./actions/build}\n",
            }
        )

        page = read_page(site, "workflows/w.html")

        head = page.find("a", cls="yf-head")[0]
        self.assertEqual(head.attrs["aria-label"], "Job j: opens the action build")
        self.assertIn("calls action", page.text())
        self.assertNotIn("calls workflow", page.text())

    def test_a_job_that_calls_a_reusable_workflow_is_announced_as_a_workflow(self):
        site = self.build(
            {
                ".github/workflows/leaf.yml": "on: workflow_call\njobs:\n  x: {runs-on: ubuntu-latest, steps: []}\n",
                ".github/workflows/w.yml": "on: push\njobs:\n  j: {uses: ./.github/workflows/leaf.yml}\n",
            }
        )

        page = read_page(site, "workflows/w.html")

        head = page.find("a", cls="yf-head")[0]
        self.assertEqual(head.attrs["aria-label"], "Job j: opens the reusable workflow leaf")
        self.assertIn("calls workflow", page.text())

    def test_a_job_condition_of_false_still_marks_the_card(self):
        page = self.graph("on: push\njobs:\n  a: {runs-on: ubuntu-latest, if: false, steps: []}\n")

        titles = [m.attrs.get("title") for m in page.find("span", cls="yf-tag")]

        self.assertIn("if: false", titles)
        self.assertIn("conditional", page.text())

    def test_a_step_condition_of_false_gets_its_toggle(self):
        page = self.graph(
            "on: push\njobs:\n  a: {runs-on: ubuntu-latest, steps: [{run: x, if: false}]}\n"
        )

        self.assertEqual(len(page.find("button", cls="yf-expand")), 1)
        self.assertIn(
            "if: false", page.text() + " ".join(e.text for e in page.find("span", cls="yf-expr"))
        )

    def test_a_workflow_without_jobs_has_no_graph_and_no_jobs_section(self):
        page = self.graph("on: workflow_dispatch\n")

        self.assertEqual(page.section_titles(), [])


if __name__ == "__main__":
    unittest.main()
