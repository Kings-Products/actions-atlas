import contextlib
import io
import os
import unittest
from unittest import mock

from docs import DocsError
from docs.__main__ import main, prepare

from helpers import RepoCase


class PrepareTests(RepoCase):
    def test_the_sources_and_the_configuration_of_the_site_are_written(self):
        self.write(
            {
                "wiki/_Sidebar.md": "- [[Home|Overview]]\n**Reference**\n- [[Command line|CLI]]\n",
                "wiki/Overview.md": "[cli](CLI)\n",
                "wiki/CLI.md": "# Command line\n\nThe options.\n",
            }
        )

        prepare(self.root / "wiki", self.root)

        index = (self.root / "pages" / "index.md").read_text(encoding="utf-8")
        config = (self.root / "mkdocs.yml").read_text(encoding="utf-8")
        self.assertEqual(index, "[cli](reference/cli.md)\n")
        self.assertIn('nav: [{"Home": "index.md"}, {"Reference": [{"Command line"', config)
        self.assertTrue((self.root / "pages" / "assets" / "docs.css").is_file())

    def test_a_page_without_text_is_refused(self):
        self.write({"wiki/_Sidebar.md": "- [[Home|Overview]]\n", "wiki/Overview.md": "# Home\n"})

        with self.assertRaisesRegex(DocsError, "Overview.md has no text"):
            prepare(self.root / "wiki", self.root)


class MainTests(RepoCase):
    def test_a_problem_of_the_wiki_fails_with_its_reason(self):
        errors = io.StringIO()

        with (
            mock.patch.dict(os.environ, {"DOCS_WIKI": str(self.root)}),
            mock.patch("docs.__main__._BUILD", self.root / "build"),
            contextlib.redirect_stderr(errors),
        ):
            code = main()

        self.assertEqual(code, 1)
        self.assertIn("docs: the wiki has no _Sidebar.md", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
