import contextlib
import io
import json
import os
import re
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
                "wiki/Overview.md": "Read [cli](CLI). More.\n",
                "wiki/CLI.md": "# Command line\n\nThe options.\n",
            }
        )

        prepare(self.root / "wiki", self.root)

        index = (self.root / "pages" / "index.md").read_text(encoding="utf-8")
        config = (self.root / "mkdocs.yml").read_text(encoding="utf-8")
        self.assertEqual(index, "Read [cli](reference/cli.md). More.\n")
        self.assertIn('nav: [{"Home": "index.md"}, {"Reference": [{"Command line"', config)
        self.assertTrue((self.root / "pages" / "assets" / "docs.css").is_file())
        self.assertIn("custom_dir: theme\n", config)
        plugins = json.loads(config.split("\nplugins: ")[1])
        llmstxt = plugins[1]["llmstxt"]
        self.assertEqual(llmstxt["full_output"], "llms-full.txt")
        self.assertEqual(llmstxt["sections"]["Docs"], [{"index.md": "Read cli."}])
        self.assertIn(
            "/llms-full.txt), [GitHub repository](https://github.com/",
            llmstxt["markdown_description"],
        )
        self.assertTrue((self.root / "theme" / "main.html").is_file())

    def test_a_version_has_its_own_address_and_the_selector(self):
        self.write(
            {
                "wiki/_Sidebar.md": "- [[Home|Overview]]\n",
                "wiki/Overview.md": "Text.\n",
            }
        )
        url = "https://site.test/docs/1.2/"

        with mock.patch.dict(os.environ, {"SITE_URL": url, "SITE_VERSION": "1.2"}):
            prepare(self.root / "wiki", self.root)

        config = (self.root / "mkdocs.yml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^site_url: (.+)$", config, re.M), [url])
        self.assertIn("\nextra:\n  version:\n    provider: mike\n", config)
        self.assertIn(f"({url}llms-full.txt)", config)

    def test_a_site_without_versions_has_no_selector(self):
        self.write(
            {
                "wiki/_Sidebar.md": "- [[Home|Overview]]\n",
                "wiki/Overview.md": "Text.\n",
            }
        )

        with mock.patch.dict(os.environ):
            os.environ.pop("SITE_URL", None)
            os.environ.pop("SITE_VERSION", None)
            prepare(self.root / "wiki", self.root)

        config = (self.root / "mkdocs.yml").read_text(encoding="utf-8")
        self.assertNotIn("provider: mike", config)

    def test_a_page_without_text_is_refused(self):
        self.write({"wiki/_Sidebar.md": "- [[Home|Overview]]\n", "wiki/Overview.md": "# Home\n"})

        with self.assertRaisesRegex(DocsError, "Overview.md has no text"):
            prepare(self.root / "wiki", self.root)


class MainTests(RepoCase):
    def test_every_build_checks_the_text_files_and_the_pointers_to_them(self):
        self.write(
            {
                "wiki/_Sidebar.md": "- [[CLI]]\n- [[flow-comment]]\n",
                "wiki/CLI.md": "# Command line\n\nThe options.\n",
                "wiki/flow-comment.md": "# flow-comment\n\nThe inputs.\n",
            }
        )
        build = self.root / "build"
        url = "https://site.test/docs/1.2/"
        version = {"SITE_URL": url, "SITE_VERSION": "1.2"}

        with (
            mock.patch.dict(os.environ, {"DOCS_WIKI": str(self.root / "wiki"), **version}),
            mock.patch("docs.__main__._BUILD", build),
            mock.patch("docs.__main__._build_site"),
            mock.patch("docs.__main__.checks.check_command_options"),
            mock.patch("docs.__main__.checks.check_action_inputs"),
            mock.patch("docs.__main__.checks.check_site_links") as links,
            mock.patch("docs.__main__.checks.check_text_copies") as check,
            mock.patch("docs.__main__.checks.check_text_pointers") as pointers,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            code = main()

        self.assertEqual(code, 0)
        check.assert_called_once()
        pointers.assert_called_once()
        self.assertEqual(check.call_args.args[1], url)
        self.assertEqual(pointers.call_args.args[1], url)
        # The files of the repository link to the address without a version.
        self.assertEqual(links.call_args.args[1], "https://kings-products.github.io/actions-atlas/")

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
