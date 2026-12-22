import unittest

from docs import DocsError
from docs.checks import (
    check_action_inputs,
    check_anchors,
    check_command_options,
    check_site_links,
    is_complete,
    unfinished,
)
from docs.wiki import Anchor, Page

from helpers import RepoCase

PAGE = Page("Handoffs", "Handoffs", "Features", "features/handoffs.md")
SOURCE = "# Handoffs\n\n## The rules\n\nArtifacts travel between several jobs.\n"
BUILT = (
    '<html><article><h1 id="handoffs">Handoffs</h1><h2 id="the-rules">The rules</h2>'
    "<p>Artifacts travel between several jobs.</p></article></html>"
)
ACTION = "name: x\ninputs:\n  base:\n    required: false\n  token:\n\nruns:\n  using: composite\n"


class CompletenessTests(unittest.TestCase):
    def test_a_page_with_all_its_text_is_complete(self):
        self.assertTrue(is_complete(SOURCE, BUILT))

    def test_a_page_with_headings_and_no_body_is_not_complete(self):
        html = '<html><article><h1>Handoffs</h1><h2 id="the-rules">The rules</h2></article></html>'

        self.assertFalse(is_complete(SOURCE, html))

    def test_a_page_cut_short_is_not_complete(self):
        self.assertFalse(is_complete(SOURCE, BUILT.removesuffix("</html>")))


class BuiltSiteTests(RepoCase):
    def built(self, html=BUILT):
        self.write(
            {"pages/features/handoffs.md": SOURCE, "site/features/handoffs/index.html": html}
        )
        return self.root / "pages", self.root / "site"

    def test_a_page_the_site_does_not_hold_is_reported(self):
        sources, site = self.built(html="")

        self.assertEqual(unfinished(sources, site, [PAGE]), ["Handoffs"])

    def test_an_anchor_of_the_page_is_accepted(self):
        sources, site = self.built()

        check_anchors([Anchor(PAGE, PAGE, "the-rules")], sources, site)

    def test_an_anchor_the_page_does_not_have_is_refused(self):
        sources, site = self.built()

        with self.assertRaisesRegex(DocsError, "Handoffs#gone"):
            check_anchors([Anchor(PAGE, PAGE, "gone")], sources, site)

    def test_a_link_of_the_readme_to_a_page_of_the_site_is_accepted(self):
        _, site = self.built()
        self.write({"README.md": "[a](https://site.test/features/handoffs/#the-rules)\n"})

        check_site_links([self.root / "README.md"], "https://site.test/", site)

    def test_a_link_of_the_readme_to_a_missing_page_is_refused(self):
        _, site = self.built()
        self.write({"README.md": "[a](https://site.test/features/gone/)\n"})

        with self.assertRaisesRegex(DocsError, "features/gone"):
            check_site_links([self.root / "README.md"], "https://site.test/", site)


class CodeReferenceTests(unittest.TestCase):
    def test_an_option_table_that_differs_from_the_parser_is_refused(self):
        table = "\n| Option | What |\n|---|---|\n| `--gone` | x |\n"
        page = "".join(f"\n## {command}\n{table}" for command in ("inspect", "build", "flow"))

        with self.assertRaisesRegex(DocsError, "--gone"):
            check_command_options(page)

    def test_a_command_without_a_section_is_refused(self):
        with self.assertRaisesRegex(DocsError, "CLI.md has no"):
            check_command_options("# Command line\n")

    def test_an_inputs_table_in_the_order_of_the_action_is_accepted(self):
        page = "\n## Inputs\n\n| Input | What |\n|---|---|\n| `base` | x |\n| `token` | y |\n"

        check_action_inputs(page, ACTION)

    def test_an_inputs_table_that_lacks_an_input_is_refused(self):
        page = "\n## Inputs\n\n| Input | What |\n|---|---|\n| `base` | x |\n"

        with self.assertRaisesRegex(DocsError, "action.yml has"):
            check_action_inputs(page, ACTION)


if __name__ == "__main__":
    unittest.main()
