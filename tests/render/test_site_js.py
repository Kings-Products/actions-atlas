import os
import tempfile
import textwrap
import unittest
from pathlib import Path

from actions_atlas import read_repository
from actions_atlas.render import build_site
from render.chrome import find_chrome, run_page
from render.support import FULL_FILES

CHROME = find_chrome()

BUSY_WORKFLOW = """
name: busy
on: push
jobs:
  a:
    runs-on: ubuntu-latest
    outputs: {v1: "${{ steps.s.outputs.v1 }}", v2: "${{ steps.s.outputs.v2 }}"}
    steps:
      - id: s
        run: echo
      - {uses: actions/upload-artifact@v4, with: {name: one, path: o}}
      - {uses: actions/upload-artifact@v4, with: {name: two, path: o}}
      - {uses: actions/upload-artifact@v4, with: {name: three, path: o}}
  b:
    needs: a
    runs-on: ubuntu-latest
    steps:
      - {uses: actions/download-artifact@v4, with: {name: one}}
      - run: echo ${{ needs.a.outputs.v1 }}
  c:
    needs: a
    runs-on: ubuntu-latest
    steps:
      - {uses: actions/download-artifact@v4, with: {name: two}}
      - run: echo ${{ needs.a.outputs.v2 }}
  d:
    needs: a
    runs-on: ubuntu-latest
    steps:
      - {uses: actions/download-artifact@v4, with: {name: three}}
  e:
    needs: [b, c, d]
    runs-on: ubuntu-latest
    steps:
      - {uses: actions/download-artifact@v4, with: {name: one}}
      - {uses: actions/download-artifact@v4, with: {name: two}}
      - {uses: actions/download-artifact@v4, with: {name: three}}
"""

GUESS_WORKFLOW = """
name: guess
on: push
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - {uses: actions/upload-artifact@v4, with: {name: "x-${{ steps.s.outputs.v }}", path: o}}
      - {uses: actions/upload-artifact@v4, with: {name: "${{ matrix.t }}", path: o}}
  b:
    needs: a
    runs-on: ubuntu-latest
    steps:
      - {uses: actions/download-artifact@v4, with: {name: "x-${{ github.sha }}"}}
"""

CATALOG = r"""
const input = document.querySelector('.search-box input');
const visible = () => [...document.querySelectorAll('.cat-row:not([hidden])')].map((r) => r.dataset.name);
const type = (value) => { input.value = value; input.dispatchEvent(new Event('input', { bubbles: true })); };
out.all = visible();
type('git tag'); out.inOrder = visible();
type('tag git'); out.anyOrder = visible();
type('git-tag'); out.dash = visible();
type('git_tag'); out.underscore = visible();
type('git/tag'); out.slash = visible();
type('nothing-like-this'); out.none = visible();
out.emptyShown = !document.querySelector('.empty').hidden;
type('tag creates'); out.marked = [...document.querySelectorAll('.cat-row[data-name="git/tag"] mark')].map((m) => m.textContent);
type(''); out.cleared = visible();
"""

THEME = r"""
const button = document.querySelector('[data-theme-toggle]');
const before = document.documentElement.getAttribute('data-theme');
button.click();
out.before = before;
out.after = document.documentElement.getAttribute('data-theme');
out.pressed = button.getAttribute('aria-pressed');
out.name = button.textContent.trim();
button.click();
out.back = document.documentElement.getAttribute('data-theme');
"""

GRAPH = r"""
const graph = document.querySelector('.jgraph');
const heads = [...graph.querySelectorAll('button.jobc-head')];
const card = graph.querySelector('.jobc[data-job="b"]');
await wait(300);
out.edges = graph.querySelectorAll('.graph-edges path').length;
card.dispatchEvent(new MouseEvent('mouseover', { bubbles: true }));
out.hoverHighlight = graph.querySelectorAll('.graph-edges path.hl').length;
const head = card.querySelector('button.jobc-head');
out.closedBefore = head.getAttribute('aria-expanded');
head.click();
await wait(400);
out.opened = head.getAttribute('aria-expanded');
out.cardOpen = card.classList.contains('is-open');
out.highlightAfterOpen = graph.querySelectorAll('.graph-edges path.hl').length;
out.markersHighlighted = graph.querySelectorAll('.hmark.hl').length;
head.click();
await wait(300);
out.closedAgain = head.getAttribute('aria-expanded');

const marks = [...graph.querySelectorAll('.hmark')];
out.markers = marks.length;
out.unreachable = [];
out.overlaps = 0;
marks.forEach((mark, index) => {
  mark.scrollIntoView({ block: 'center', inline: 'center' });
  const box = mark.getBoundingClientRect();
  const top = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
  if (!(top === mark || mark.contains(top))) out.unreachable.push(mark.getAttribute('aria-label'));
  marks.slice(index + 1).forEach((other) => {
    const o = other.getBoundingClientRect();
    if (box.left < o.right && o.left < box.right && box.top < o.bottom && o.top < box.bottom) out.overlaps += 1;
  });
});
const pop = graph.closest('.graph-figure').querySelector('.gpop');
marks[0].click();
await wait(100);
out.popOpen = !pop.hidden;
const label = document.getElementById(pop.getAttribute('aria-labelledby') || '');
out.popName = label ? label.textContent : null;
out.popRole = pop.getAttribute('role');
document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
out.popClosed = pop.hidden;
"""

POSSIBLE = r"""
const graph = document.querySelector('.jgraph');
await wait(300);
const figure = graph.closest('.graph-figure');
const pop = figure.querySelector('.gpop');
const mark = graph.querySelector('.hmark');
out.markPossible = mark.classList.contains('possible');
out.markLabel = mark.getAttribute('aria-label');
mark.click();
await wait(100);
out.edgePopHeading = pop.querySelector('h3').textContent;
out.edgePopNote = pop.textContent.includes('Only a possibility');
document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
const term = graph.querySelector('.term');
out.terminals = graph.querySelectorAll('.term').length;
term.click();
await wait(100);
out.termPop = pop.textContent;
"""

SIDEBAR = r"""
const nav = document.querySelector('.sidebar');
const current = nav.querySelector('[aria-current]');
const shown = () => {
  const o = nav.getBoundingClientRect();
  const i = current.getBoundingClientRect();
  return i.top >= o.top && i.bottom <= o.bottom;
};
out.scrollable = nav.scrollHeight > nav.clientHeight;
out.scrollTop = nav.scrollTop;
out.shown = shown();
out.pageScroll = window.scrollY;
nav.scrollTop = nav.scrollTop + 7;
nav.dispatchEvent(new Event('scroll'));
out.keys = Object.keys(sessionStorage);
"""

STORE_TOP = """
sessionStorage.setItem('actions-atlas-sidebar-scroll:' + new URL(document.querySelector('.sb-repo').href).pathname, '0');
"""


@unittest.skipUnless(CHROME or os.environ.get("CI"), "no Chrome found; set CHROME to run")
class BrowserSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CHROME:
            raise AssertionError("CI is set but no Chrome was found")
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        root = Path(cls._tmp.name) / "repo"
        files = {
            **FULL_FILES,
            ".github/workflows/busy.yml": BUSY_WORKFLOW,
            ".github/workflows/guess.yml": GUESS_WORKFLOW,
        }
        for number in range(80):
            files[f"actions/many/a{number:02d}/action.yml"] = (
                f"name: a{number}\nruns: {{using: composite, steps: []}}\n"
            )
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(textwrap.dedent(text), encoding="utf-8")
        cls.site = Path(cls._tmp.name) / "site"
        build_site(read_repository(root, "acme/tools"), cls.site)
        cls.results: dict[tuple, dict] = {}

    def run_script(self, page: str, script: str, **options) -> dict:
        """What `script` reported on `page`; each distinct run happens once per class."""
        key = (page, script, tuple(sorted(options.items())))
        if key not in self.results:
            self.results[key] = run_page(CHROME, self.site / page, script, **options)
        result = self.results[key]
        self.assertNotIn("error", result)
        return result

    def test_the_catalog_search_matches_every_typed_word_in_any_order(self):
        result = self.run_script("index.html", CATALOG)

        self.assertEqual(result["anyOrder"], result["inOrder"])
        self.assertIn("git/tag", result["anyOrder"])
        self.assertNotIn("image", result["anyOrder"])

    def test_the_catalog_search_treats_dash_underscore_slash_and_space_alike(self):
        result = self.run_script("index.html", CATALOG)

        for form in ("dash", "underscore", "slash"):
            self.assertEqual(result[form], result["inOrder"], form)

    def test_the_catalog_search_shows_the_empty_state_and_the_full_list_again(self):
        result = self.run_script("index.html", CATALOG)

        self.assertEqual(result["none"], [])
        self.assertTrue(result["emptyShown"])
        self.assertEqual(result["cleared"], result["all"])

    def test_the_catalog_search_marks_each_typed_word(self):
        result = self.run_script("index.html", CATALOG)

        self.assertEqual(result["marked"], ["tag", "Creates", "tag"])

    def test_the_theme_button_flips_the_theme_and_only_its_pressed_state(self):
        result = self.run_script("actions/build.html", THEME)

        self.assertNotEqual(result["before"], result["after"])
        self.assertEqual(result["pressed"], str(result["after"] == "dark").lower())
        self.assertEqual(result["name"], "Dark")
        self.assertEqual(result["back"], result["before"])

    def test_opening_a_job_card_keeps_the_highlight_of_its_edges(self):
        result = self.run_script("workflows/busy.html", GRAPH)

        self.assertEqual(result["closedBefore"], "false")
        self.assertEqual(result["opened"], "true")
        self.assertTrue(result["cardOpen"])
        self.assertGreater(result["hoverHighlight"], 0)
        self.assertEqual(result["highlightAfterOpen"], result["hoverHighlight"])
        self.assertGreater(result["markersHighlighted"], 0)

    def test_a_job_card_closes_again(self):
        result = self.run_script("workflows/busy.html", GRAPH)

        self.assertEqual(result["closedAgain"], "false")

    def test_every_handoff_marker_is_on_top_and_none_overlaps_another(self):
        result = self.run_script("workflows/busy.html", GRAPH)

        self.assertGreaterEqual(result["markers"], 4)
        self.assertEqual(result["unreachable"], [])
        self.assertEqual(result["overlaps"], 0)

    def test_a_handoff_marker_opens_a_named_dialog_that_escape_closes(self):
        result = self.run_script("workflows/busy.html", GRAPH)

        self.assertTrue(result["popOpen"])
        self.assertEqual(result["popRole"], "dialog")
        self.assertIn("passes to", result["popName"])
        self.assertTrue(result["popClosed"])

    def test_a_possible_handoff_is_marked_on_its_marker_and_in_its_dialog(self):
        result = self.run_script("workflows/guess.html", POSSIBLE)

        self.assertTrue(result["markPossible"])
        self.assertIn("may pass", result["markLabel"])
        self.assertIn("may pass", result["edgePopHeading"])
        self.assertTrue(result["edgePopNote"])

    def test_a_possible_exit_says_so_in_its_dialog_and_the_carried_one_has_no_terminal(self):
        result = self.run_script("workflows/guess.html", POSSIBLE)

        self.assertEqual(result["terminals"], 1)
        self.assertIn("May be kept in the run", result["termPop"])

    def test_the_sidebar_brings_the_current_page_into_view_when_the_scroll_is_lost(self):
        result = self.run_script(
            "actions/many/a70.html", SIDEBAR, before_site_script=STORE_TOP, height=500
        )

        self.assertTrue(result["scrollable"])
        self.assertTrue(result["shown"])
        self.assertGreater(result["scrollTop"], 0)
        self.assertEqual(result["pageScroll"], 0)

    def test_the_sidebar_keeps_its_scroll_when_the_current_page_is_already_visible(self):
        keep = STORE_TOP.replace("'0'", "'40'")

        result = self.run_script(
            "actions/many/a00.html", SIDEBAR, before_site_script=keep, height=500
        )

        self.assertEqual(result["scrollTop"], 40)

    def test_the_sidebar_scroll_is_stored_under_a_key_of_this_site(self):
        result = self.run_script("actions/many/a70.html", SIDEBAR, height=500)

        self.assertEqual(len(result["keys"]), 1)
        self.assertTrue(result["keys"][0].startswith("actions-atlas-sidebar-scroll:/"))


if __name__ == "__main__":
    unittest.main()
