import tempfile
import unittest
from pathlib import Path

from actions_atlas.render._assets import resolve_style, write_assets
from actions_atlas.render._options import OptionsError, Style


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

    def test_the_script_and_the_sheet_are_written_into_a_new_assets_folder(self):
        sheets = write_assets(self.output, None)

        self.assertEqual(sheets, ["site.css"])
        self.assertEqual(
            sorted(p.name for p in (self.output / "assets").iterdir()), ["site.css", "site.js"]
        )

    def test_the_default_sheet_is_the_packaged_one_byte_for_byte(self):
        write_assets(self.output, None)

        packaged = Path(__file__).parents[2] / "src/actions_atlas/static/site.css"
        self.assertEqual((self.output / "assets/site.css").read_bytes(), packaged.read_bytes())

    def test_a_custom_sheet_is_copied_and_listed_after_the_default_one(self):
        custom = self.output.parent / "mine.css"
        custom.write_text(":root { --accent: red; }", encoding="utf-8")

        sheets = write_assets(self.output, custom)

        self.assertEqual(sheets, ["site.css", "style.css"])
        self.assertEqual(
            (self.output / "assets/style.css").read_text(encoding="utf-8"), custom.read_text()
        )

    def test_writing_again_replaces_the_files_of_the_first_run(self):
        write_assets(self.output, None)
        (self.output / "assets/site.js").write_text("old", encoding="utf-8")

        write_assets(self.output, None)

        self.assertNotEqual((self.output / "assets/site.js").read_text(encoding="utf-8"), "old")


if __name__ == "__main__":
    unittest.main()
