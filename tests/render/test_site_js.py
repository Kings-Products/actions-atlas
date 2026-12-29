import os
import tempfile
import textwrap
import unittest
from pathlib import Path

from actions_atlas import read_repository
from actions_atlas.render import SiteOptions, build_site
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


def _crossing_workflow() -> str:
    """Two columns of three jobs whose hand-overs cross in the gap between them."""
    producers = "".join(
        f'  {name}:\n    runs-on: ubuntu-latest\n    outputs: {{v: "${{{{ steps.s.outputs.v }}}}"}}\n'
        "    steps:\n      - {id: s, run: echo}\n"
        for name in ("p1", "p2", "p3")
    )
    consumers = "".join(
        f"  {name}:\n    needs: [{', '.join(needs)}]\n    runs-on: ubuntu-latest\n    steps:\n"
        + "".join(f"      - run: echo ${{{{ needs.{n}.outputs.v }}}}\n" for n in needs)
        for name, needs in (("c1", ("p1",)), ("c2", ("p2",)), ("c3", ("p1", "p3")))
    )
    return "name: crossing\non: push\njobs:\n" + producers + consumers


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
type('git zzzzz'); out.oneWordMissing = visible();
type('nothing-like-this'); out.none = visible();
out.emptyShown = !document.querySelector('.empty').hidden;
type('tag creates'); out.marked = [...document.querySelectorAll('.cat-row[data-name="git/tag"] mark')].map((m) => m.textContent);
type(''); out.cleared = visible();
"""

SIDEBAR_FILTER = r"""
const input = document.querySelector('.sb-filter input');
const titles = () => [...document.querySelectorAll('.sb-title:not([hidden])')].map((t) => t.firstChild.textContent.trim());
const type = (value) => { input.value = value; input.dispatchEvent(new Event('input', { bubbles: true })); };
out.all = titles();
type('busy'); out.repositoryOnly = titles();
type('untag'); out.actionsOnly = titles();
type('nothing-like-this'); out.none = titles();
out.emptyShown = !document.querySelector('.sb-empty').hidden;
type(''); out.cleared = titles();
"""

THEME = r"""
const button = document.querySelector('[data-theme-toggle]');
const before = document.documentElement.getAttribute('data-theme');
out.pressedBefore = button.getAttribute('aria-pressed');
button.click();
out.before = before;
out.after = document.documentElement.getAttribute('data-theme');
out.pressed = button.getAttribute('aria-pressed');
out.name = button.textContent.trim();
button.click();
out.back = document.documentElement.getAttribute('data-theme');
"""

GRAPH = r"""
const graph = document.querySelector('.yf-graph');
const heads = [...graph.querySelectorAll('button.yf-head')];
const card = [...graph.querySelectorAll('.yf-card')].find((c) => c.querySelector('.yf-name').textContent === 'b');
await wait(300);
out.edges = graph.querySelectorAll('.yf-edges path').length;
out.padTop = parseFloat(getComputedStyle(graph).paddingTop);
const floor = graph.getBoundingClientRect().bottom;
out.below = [...graph.querySelectorAll('.yf-edges path')].filter((p) => p.getBoundingClientRect().bottom > floor).length;
const passing = [...graph.querySelectorAll('.yf-edges path.yf-dotted')];
out.passes = passing.length;
out.passesDashed = passing.every((p) => getComputedStyle(p).strokeDasharray !== 'none');
card.dispatchEvent(new MouseEvent('mouseover', { bubbles: true }));
out.hoverHighlight = graph.querySelectorAll('.yf-edges path.hl').length;
const head = card.querySelector('button.yf-head');
out.closedBefore = head.getAttribute('aria-expanded');
head.click();
await wait(400);
out.opened = head.getAttribute('aria-expanded');
out.cardOpen = card.classList.contains('is-open');
out.highlightAfterOpen = graph.querySelectorAll('.yf-edges path.hl').length;
out.markersHighlighted = graph.querySelectorAll('.yf-mark.hl').length;
head.click();
await wait(300);
out.closedAgain = head.getAttribute('aria-expanded');

const marks = [...graph.querySelectorAll('.yf-mark')];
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
const pop = graph.closest('.yf-figure').querySelector('.yf-pop');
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
const graph = document.querySelector('.yf-graph');
await wait(300);
const figure = graph.closest('.yf-figure');
const pop = figure.querySelector('.yf-pop');
const mark = graph.querySelector('.yf-mark');
out.markPossible = mark.classList.contains('yf-is-uncertain');
out.markLabel = mark.getAttribute('aria-label');
mark.click();
await wait(100);
out.edgePopHeading = pop.querySelector('h3').textContent;
out.edgePopNote = pop.textContent.includes('Only a possibility');
document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
const term = graph.querySelector('.yf-port');
out.terminals = graph.querySelectorAll('.yf-port').length;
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

COPY = r"""
const writes = [];
Object.defineProperty(navigator, 'clipboard', { value: { writeText: async (text) => { writes.push(text); } }, configurable: true });
const buttons = [...document.querySelectorAll('[data-copy]')];
out.buttons = buttons.length;
out.names = buttons.map((b) => b.getAttribute('aria-label'));
buttons[0].click();
await wait(100);
out.writes = writes;
out.label = buttons[0].querySelector('.label').textContent;
"""

HOST_PAGE = """<!DOCTYPE html>
<html><head><style>
ul li { list-style: square; margin-left: 30px; }
code { border: 3px solid red; }
input { box-shadow: 0 0 5px red; }
body { white-space: pre; font-family: Courier; color: rgb(1, 2, 3); }
</style></head>
<body><button data-copy="a-yaml" id="theirs">theirs</button><div><!-- actions-atlas:content --></div></body>
</html>
"""

HOSTED = r"""
const root = document.querySelector('[data-atlas]');
const style = (selector) => getComputedStyle(root.querySelector(selector));
out.space = style('.code-head').whiteSpace;
out.font = getComputedStyle(root).fontFamily;
out.boxShadow = style('.pdef, .prow').boxShadow;
out.codeBorder = style('pre code').borderTopWidth;
const theirs = document.getElementById('theirs');
theirs.click();
await wait(100);
out.theirs = theirs.textContent;
out.scheme = getComputedStyle(root).colorScheme;
document.body.setAttribute('data-md-color-scheme', 'slate');
await wait(600);
out.darkScheme = getComputedStyle(root).colorScheme;
"""

NARROW = r"""
const frame = document.createElement('iframe');
frame.style.cssText = 'width:__WIDTH__px;height:800px;border:0';
document.body.appendChild(frame);
await new Promise((resolve) => { frame.onload = resolve; frame.src = location.pathname.split('/').pop().replace(/^smoke-/, ''); });
await wait(400);
out.width = frame.clientWidth;
out.scroll = frame.contentDocument.documentElement.scrollWidth;
"""

OVERLAP = r"""
await wait(800);
const marks = [...document.querySelectorAll('button.yf-mark')];
out.markers = marks.length;
out.overlaps = 0;
marks.forEach((mark, index) => {
  const box = mark.getBoundingClientRect();
  marks.slice(index + 1).forEach((other) => {
    const o = other.getBoundingClientRect();
    if (box.left < o.right && o.left < box.right && box.top < o.bottom && o.top < box.bottom) out.overlaps += 1;
  });
});
"""

POPOVER_TEXT = r"""
await wait(800);
const mark = document.querySelector('button.yf-mark');
mark.click();
await wait(100);
const pop = document.querySelector('.yf-pop');
out.open = !pop.hidden;
out.images = pop.querySelectorAll('img').length;
out.pwned = window.pwned === 1;
out.text = pop.textContent;
"""

LAYOUT = r"""
const frame = document.createElement('iframe');
frame.style.cssText = 'width:__WIDTH__px;height:800px;border:0';
document.body.appendChild(frame);
await new Promise((resolve) => { frame.onload = resolve; frame.src = location.pathname.split('/').pop().replace(/^smoke-/, ''); });
await wait(400);
const doc = frame.contentDocument;
out.descriptions = [...doc.querySelectorAll('.cat-desc')].map((d) => d.getBoundingClientRect().width);
out.cut = [];
doc.querySelectorAll('.cat-marks .tag').forEach((tag) => {
  const style = frame.contentWindow.getComputedStyle(tag);
  const room = tag.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
  tag.textContent.trim().split(/\s+/).forEach((word) => {
    const probe = doc.createElement('span');
    probe.style.cssText = `position:absolute;visibility:hidden;white-space:nowrap;font:${style.font}`;
    probe.textContent = word;
    doc.body.appendChild(probe);
    if (probe.getBoundingClientRect().width > room + 1) out.cut.push(word);
    probe.remove();
  });
});
out.tags = doc.querySelectorAll('.cat-marks .tag').length;
"""

FACTS = r"""
const frame = document.createElement('iframe');
frame.style.cssText = 'width:390px;height:800px;border:0';
document.body.appendChild(frame);
await new Promise((resolve) => { frame.onload = resolve; frame.src = location.pathname.split('/').pop().replace(/^smoke-/, ''); });
await wait(600);
out.shown = [...frame.contentDocument.querySelectorAll('.yf-links')].map((list) => list.innerText);
"""

STORE_TOP = """
sessionStorage.setItem('actions-atlas-sidebar-scroll:' + new URL(document.querySelector('.sb-repo').href).pathname, '0');
"""


CONDITIONS_WORKFLOW = """
name: conditions
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - {if: always(), uses: ./actions/build}
      - {if: always(), run: make}
      - {if: always(), uses: actions/checkout@v4, name: Get the code}
      - uses: actions/upload-artifact@v4
        with: {name: pack, path: out}
  ship:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - {uses: actions/download-artifact@v4, with: {name: pack}}
"""

NUMBERS = r"""
document.querySelector('.yf-head').click();
await wait(500);
out.off = [...document.querySelectorAll('.yf-step')].filter((s) => s.querySelector('.yf-expand'))
  .map((step) => {
    const box = (css) => step.querySelector(css)?.getBoundingClientRect();
    const label = box('.yf-label'), last = box('.yf-uses') || label, number = box('.yf-ix');
    return Math.abs((number.top + number.bottom) / 2 - (label.top + last.bottom) / 2);
  });
"""

TAPPED = r"""
const card = document.querySelector('.yf-card');
card.classList.add('is-hl');
await wait(500);
out.ring = getComputedStyle(card).boxShadow;
const graph = document.querySelector('.yf-graph');
graph.style.paddingBottom = '60px';
out.below = getComputedStyle(graph).paddingBottom;
const [first, second] = [...document.querySelectorAll('.yf-card')].map((c) => c.getBoundingClientRect());
out.gap = Math.round(second.top - first.bottom);
"""

# What a theme tells apart by the hooks of the drawing: a file, a value and the rows of a port.
HOOKS = r"""
const style = (css) => getComputedStyle(document.querySelector(css));
out.sample = style('.yf-demo[data-icon="file"]').width;
document.querySelector('.yf-port').click();
await wait(300);
out.name = style('.yf-pop [data-row="name"] dd').fontFamily;
out.via = style('.yf-pop dl > div:nth-child(3) dd').fontFamily;
"""

STACKED_GRAPH = "out.display = getComputedStyle(document.querySelector('.yf-graph')).display;"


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
        files["actions/blk/action.yml"] = (
            "name: blk\ninputs:\n  script:\n    required: true\n    default: |\n"
            "      first\n      second\nruns: {using: composite, steps: []}\n"
        )
        files[".github/workflows/hostile.yml"] = (
            "on: push\njobs:\n"
            '  "x<img/src=1/onerror=window.pwned=1>":\n    runs-on: ubuntu-latest\n    steps:\n'
            "      - {uses: actions/upload-artifact@v4, with: {name: one, path: o}}\n"
            "  y:\n    needs: ['x<img/src=1/onerror=window.pwned=1>']\n    runs-on: ubuntu-latest\n"
            "    steps:\n      - {uses: actions/download-artifact@v4, with: {name: one}}\n"
        )
        files[".github/workflows/crossing.yml"] = _crossing_workflow()
        files[".github/workflows/conditions.yml"] = CONDITIONS_WORKFLOW
        url = "https://example.test/" + "a" * 200
        files["actions/narrow/action.yml"] = (
            f"name: narrow\ndescription: See {url}\n"
            f"inputs:\n  token:\n    description: Create one at {url}\n"
            f"  an-input-with-a-really-long-name-{'x' * 40}: {{description: d}}\n"
            "runs: {using: composite, steps: []}\n"
        )
        files[".github/workflows/narrow.yml"] = (
            f"name: narrow\non:\n  workflow_call:\n    inputs:\n      u: {{description: 'see {url}'}}\n"
            f"  workflow_dispatch:\n  pull_request_target:\njobs:\n  a: {{runs-on: ubuntu-latest, steps: []}}\n"
        )
        name = "${{ steps.s.outputs." + "z" * 150 + " }}"
        files[".github/workflows/flowlong.yml"] = (
            "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n"
            f'      - {{uses: actions/download-artifact@v4, with: {{name: "{name}", run-id: "${{{{ steps.s.outputs.prev }}}}", github-token: "${{{{ github.token }}}}"}}}}\n'
        )
        events = [
            "pull_request_target",
            "workflow_dispatch",
            "repository_dispatch",
            "pull_request_review_comment",
            "issue_comment",
            "workflow_run",
            "deployment_status",
            "check_suite",
        ]
        files[".github/workflows/triggers.yml"] = (
            "name: triggers\non: [" + ", ".join(events) + "]\n"
            "jobs:\n  a: {runs-on: ubuntu-latest, steps: []}\n"
        )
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

    def test_no_page_is_wider_than_the_window_on_a_phone_or_a_tablet(self):
        pages = (
            "index.html",
            "actions/narrow.html",
            "workflows/narrow.html",
            "workflows/triggers.html",
            "workflows/flowlong.html",
        )
        for width in (320, 390, 800, 900):
            for page in pages:
                with self.subTest(page=page, width=width):
                    result = self.run_script(page, NARROW.replace("__WIDTH__", str(width)))

                    self.assertEqual(result["width"], width)
                    self.assertLessEqual(result["scroll"], width)

    def test_a_job_name_in_the_handoff_dialog_is_text_and_never_markup(self):
        result = self.run_script("workflows/hostile.html", POPOVER_TEXT)

        self.assertTrue(result["open"])
        self.assertEqual(result["images"], 0)
        self.assertFalse(result["pwned"])
        self.assertIn("x<img/src=1/onerror=window.pwned=1>", result["text"])

    def test_catalog_rows_keep_a_usable_description_and_whole_event_names_at_tablet_widths(self):
        for width in (700, 800, 900, 1000, 1200):
            with self.subTest(width=width):
                result = self.run_script("index.html", LAYOUT.replace("__WIDTH__", str(width)))

                self.assertGreater(result["tags"], 0)
                self.assertGreaterEqual(min(result["descriptions"]), 150)
                self.assertEqual(result["cut"], [])

    def test_one_missing_word_is_enough_to_hide_a_row(self):
        result = self.run_script("index.html", CATALOG)

        self.assertEqual(result["oneWordMissing"], [])

    def test_the_copy_button_puts_the_snippet_with_a_final_newline_on_the_clipboard(self):
        result = self.run_script("actions/blk.html", COPY)

        self.assertGreaterEqual(result["buttons"], 1)
        self.assertEqual(len(result["writes"]), 1)
        self.assertIn("- uses: acme/tools/actions/blk@main", result["writes"][0])
        self.assertTrue(result["writes"][0].endswith("second\n"), result["writes"][0])
        self.assertFalse(result["writes"][0].endswith("\n\n"), result["writes"][0])
        self.assertEqual(result["label"], "Copied")

    def test_a_copy_button_has_a_name_that_says_what_it_copies(self):
        result = self.run_script("actions/blk.html", COPY)

        self.assertTrue(all(n and n.startswith("Copy ") for n in result["names"]))

    def test_the_theme_button_starts_with_the_state_of_the_theme(self):
        result = self.run_script("actions/build.html", THEME)

        self.assertEqual(result["pressedBefore"], str(result["before"] == "dark").lower())

    def test_a_handoff_past_a_job_in_between_is_drawn_dotted(self):
        result = self.run_script("workflows/busy.html", GRAPH)

        self.assertGreaterEqual(result["passes"], 1)
        self.assertTrue(result["passesDashed"])

    def test_the_theme_button_flips_the_theme_and_only_its_pressed_state(self):
        result = self.run_script("actions/build.html", THEME)

        self.assertNotEqual(result["before"], result["after"])
        self.assertEqual(result["pressed"], str(result["after"] == "dark").lower())
        self.assertEqual(result["name"], "Dark")
        self.assertEqual(result["back"], result["before"])

    def test_a_handoff_past_a_job_in_between_has_a_lane_above_the_cards(self):
        result = self.run_script("workflows/busy.html", GRAPH)

        self.assertEqual(result["padTop"], 40)

    def test_the_graph_is_tall_enough_for_the_lines_of_what_enters_and_leaves(self):
        result = self.run_script("workflows/busy.html", GRAPH)

        self.assertEqual(result["below"], 0)

    def test_a_stacked_card_says_what_it_needs_without_repeating_its_runner(self):
        shown = self.run_script("workflows/busy.html", FACTS)["shown"]

        self.assertIn("needs: a", " ".join(shown))
        self.assertNotIn("Linux:", " ".join(shown))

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

    def test_markers_of_hand_overs_that_cross_do_not_overlap(self):
        result = self.run_script("workflows/crossing.html", OVERLAP)

        self.assertGreaterEqual(result["markers"], 4)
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

    def test_the_sidebar_filter_hides_the_titles_left_without_a_match(self):
        result = self.run_script("workflows/busy.html", SIDEBAR_FILTER)

        self.assertEqual(result["all"], ["Actions", "Shared workflows", "Repository workflows"])
        self.assertEqual(result["repositoryOnly"], ["Repository workflows"])
        self.assertEqual(result["actionsOnly"], ["Actions"])
        self.assertEqual(result["none"], [])
        self.assertTrue(result["emptyShown"])
        self.assertEqual(result["cleared"], result["all"])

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

    def test_the_number_of_a_step_with_a_condition_stays_beside_its_label_on_a_phone(self):
        offsets = self.run_script("workflows/conditions.html", NUMBERS, width=390)["off"]

        self.assertEqual(len(offsets), 3)
        self.assertLess(max(offsets), 1.5, offsets)

    def test_a_narrow_page_has_no_ring_on_a_tapped_card_and_no_space_left_for_lines(self):
        result = self.run_script("workflows/busy.html", TAPPED, width=600)

        self.assertEqual(result["ring"], "none")
        self.assertEqual(result["below"], "0px")
        self.assertGreaterEqual(result["gap"], 12)

    def test_the_cards_stack_on_a_narrow_page_whatever_its_padding(self):
        padding = "document.documentElement.style.setProperty('--s4', '4px');"
        result = run_page(
            CHROME, self.site / "workflows/busy.html", STACKED_GRAPH, padding, width=755
        )

        self.assertEqual(result, {"display": "block"})

    def test_the_sheet_tells_files_and_the_rows_of_a_port_apart(self):
        result = self.run_script("workflows/guess.html", HOOKS)

        self.assertEqual(result["sample"], "24px")
        self.assertIn("mono", result["name"].lower())
        self.assertNotEqual(result["name"], result["via"])


@unittest.skipUnless(CHROME or os.environ.get("CI"), "no Chrome found; set CHROME to run")
class HostedPageBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CHROME:
            raise AssertionError("CI is set but no Chrome was found")
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo"
        for name, text in FULL_FILES.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
        cls.site = Path(tmp.name) / "site"
        cls.site.mkdir()
        page = cls.site / "index.html"
        page.write_text(HOST_PAGE, encoding="utf-8")
        model = read_repository(root, repository="acme/tools")
        build_site(model, cls.site, SiteOptions(host_page=page))
        cls.result = run_page(CHROME, cls.site / "actions/build.html", HOSTED)

    def test_the_rules_of_the_host_stay_out_of_the_container(self):
        self.assertEqual(self.result["space"], "normal", self.result)
        self.assertEqual(self.result["boxShadow"], "none")
        self.assertEqual(self.result["codeBorder"], "0px")

    def test_the_fonts_of_the_host_are_adopted(self):
        self.assertEqual(self.result["font"], "Courier")

    def test_a_control_of_the_host_is_not_touched_by_the_script(self):
        self.assertEqual(self.result["theirs"], "theirs")

    def test_the_theme_follows_the_mark_of_the_host(self):
        self.assertEqual(self.result["scheme"], "light")
        self.assertEqual(self.result["darkScheme"], "dark")


if __name__ == "__main__":
    unittest.main()
