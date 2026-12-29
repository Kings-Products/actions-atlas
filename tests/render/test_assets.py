import re
import tempfile
import unittest
from importlib.resources import files
from pathlib import Path

from yaml2flow import stylesheet

from actions_atlas._rules import HostTheme
from actions_atlas.render._assets import resolve_style, write_assets
from actions_atlas.render._options import OptionsError, Style


def _tokens(block: str) -> dict[str, str]:
    return dict(re.findall(r"(--[\w-]+):\s*(#[0-9A-Fa-f]{6})", block))


def _luminance(color: str) -> float:
    channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(first: str, second: str) -> float:
    high, low = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class ContrastTests(unittest.TestCase):
    BACKGROUNDS = ("--bg", "--bg-subtle", "--bg-muted", "--accent-subtle", "--code-bg")

    def setUp(self):
        css = files("actions_atlas").joinpath("static", "site.css").read_text(encoding="utf-8")
        light = _tokens(css[css.index(":root") : css.index('[data-theme="dark"]')])
        dark = _tokens(css[css.index('[data-theme="dark"]') : css.index("/* ---------- 2.")])
        self.themes = {"light": light, "dark": {**light, **dark}}

    def worst(self, theme: str, foreground: str) -> float:
        tokens = self.themes[theme]
        return min(contrast(tokens[foreground], tokens[bg]) for bg in self.BACKGROUNDS)

    def test_the_faint_text_color_reaches_4_5_on_every_background_in_both_themes(self):
        for theme in self.themes:
            self.assertGreaterEqual(self.worst(theme, "--text-3"), 4.5, theme)

    def test_the_border_of_controls_reaches_3_on_every_background_in_both_themes(self):
        for theme in self.themes:
            self.assertGreaterEqual(self.worst(theme, "--border-control"), 3.0, theme)

    def test_every_control_draws_its_border_with_the_control_token(self):
        css = files("actions_atlas").joinpath("static", "site.css").read_text(encoding="utf-8")

        for selector in (
            ".btn",
            ".input",
            ".seg",
            ".search-box",
            ".graph .yf button.yf-expand",
            ".mtoc",
        ):
            rule = re.search(rf"^\s*{re.escape(selector)} \{{[^}}]*\}}", css, re.MULTILINE)
            self.assertIsNotNone(rule, selector)
            self.assertIn("var(--border-control)", rule.group(), selector)

    def test_the_contrast_formula_matches_the_known_extremes(self):
        self.assertAlmostEqual(contrast("#000000", "#FFFFFF"), 21.0)
        self.assertAlmostEqual(contrast("#FFFFFF", "#FFFFFF"), 1.0)


class ResolveStyleTests(unittest.TestCase):
    def test_the_default_style_needs_no_extra_file(self):
        self.assertIsNone(resolve_style(Style.DEFAULT))

    def test_a_file_is_returned_as_a_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            css = Path(tmp) / "mine.css"
            css.write_text("a {}", encoding="utf-8")

            self.assertEqual(resolve_style(str(css)), css)

    def test_a_name_that_is_not_a_style_or_a_file_is_refused_with_the_built_in_names(self):
        with self.assertRaises(OptionsError) as raised:
            resolve_style("nope")

        self.assertIn("'nope'", str(raised.exception))
        self.assertIn(Style.DEFAULT, str(raised.exception))

    def test_a_folder_is_not_a_style(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(OptionsError):
            resolve_style(tmp)


class WriteAssetsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output = Path(tmp.name) / "site"

    def test_the_script_the_sheet_and_the_icon_are_written_into_a_new_assets_folder(self):
        sheets = write_assets(self.output, None)

        self.assertEqual(sheets, ["site.css"])
        self.assertEqual(
            sorted(p.name for p in (self.output / "assets").iterdir()),
            ["favicon.svg", "site.css", "site.js"],
        )

    def test_the_default_sheet_is_the_graph_sheet_then_the_packaged_one(self):
        write_assets(self.output, None)

        packaged = Path(__file__).parents[2] / "src/actions_atlas/static/site.css"
        expected = f"{stylesheet(stack_at=760)}\n{packaged.read_text(encoding='utf-8')}"
        self.assertEqual((self.output / "assets/site.css").read_bytes(), expected.encode("utf-8"))

    def test_a_custom_sheet_is_copied_and_listed_after_the_default_one(self):
        custom = self.output.parent / "mine.css"
        custom.write_text(":root { --accent: red; }", encoding="utf-8")

        sheets = write_assets(self.output, custom)

        self.assertEqual(sheets, ["site.css", "style.css"])
        self.assertEqual(
            (self.output / "assets/style.css").read_text(encoding="utf-8"), custom.read_text()
        )

    def test_a_hosted_sheet_is_scoped_and_lets_the_host_lend_its_tokens(self):
        write_assets(self.output, None, HostTheme.AUTO)

        css = (self.output / "assets/site.css").read_text(encoding="utf-8")
        self.assertIn("--accent: var(--aa-accent, #0A6C76);", css)
        self.assertIn("@container site (max-width: 600px)", css)
        self.assertNotIn(":root", css)

    def test_a_configured_theme_decides_what_the_browser_draws(self):
        for theme, last in ((HostTheme.LIGHT, "light"), (HostTheme.DARK, "dark")):
            with self.subTest(theme=theme):
                write_assets(self.output, None, theme)

                css = (self.output / "assets" / "site.css").read_text(encoding="utf-8")
                rules = re.findall(r"(\.actions-atlas(?::not\(\*\))?) \{ color-scheme: (\w+)", css)
                self.assertEqual([s for rule, s in rules if ":not" not in rule][-1], last)

    def test_the_margin_above_an_anchor_is_left_to_the_host(self):
        for layered, expected in (
            (True, ".actions-atlas [id]:target { scroll-margin-top: revert-layer; }"),
            (False, ":where(.actions-atlas) [id] {"),
        ):
            with self.subTest(layered=layered):
                write_assets(self.output, None, HostTheme.AUTO, layered)

                css = (self.output / "assets" / "site.css").read_text(encoding="utf-8")
                self.assertIn(expected, css)

    def test_a_hosted_script_is_the_packaged_one_wrapped(self):
        write_assets(self.output, None, HostTheme.AUTO)

        packaged = Path(__file__).parents[2] / "src/actions_atlas/static/site.js"
        script = (self.output / "assets/site.js").read_text(encoding="utf-8")
        self.assertIn(packaged.read_text(encoding="utf-8"), script)
        self.assertIn("((document) => {", script)

    def test_a_custom_sheet_of_a_hosted_site_that_is_not_text_is_refused(self):
        custom = self.output.parent / "mine.css"
        custom.write_bytes(b"\xff\xfe\x00")

        with self.assertRaisesRegex(OptionsError, "mine.css"):
            write_assets(self.output, custom, HostTheme.AUTO)

    def test_writing_again_replaces_the_files_of_the_first_run(self):
        write_assets(self.output, None)
        (self.output / "assets/site.js").write_text("old", encoding="utf-8")

        write_assets(self.output, None)

        self.assertNotEqual((self.output / "assets/site.js").read_text(encoding="utf-8"), "old")


if __name__ == "__main__":
    unittest.main()
