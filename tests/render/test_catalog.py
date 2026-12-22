import unittest

from render.support import SiteCase, read_page

ACTION = "name: a\ndescription: d\nruns: {using: composite, steps: [{run: x, shell: bash}]}\n"
WORKFLOW = "name: W\non: push\njobs:\n  a: {runs-on: ubuntu-latest, steps: [{run: x}]}\n"


def catalog_titles(site):
    page = read_page(site, "index.html")
    return [h.text.split()[0] for h in page.find("h2", cls="cat-h2")]


class CatalogTests(SiteCase):
    def test_a_repository_without_workflows_omits_the_workflows_section(self):
        site = self.build({"actions/a/action.yml": ACTION})

        titles = catalog_titles(site)

        self.assertIn("Actions", titles)
        self.assertNotIn("Workflows", titles)

    def test_a_repository_without_actions_omits_the_actions_section(self):
        site = self.build({".github/workflows/w.yml": WORKFLOW})

        titles = catalog_titles(site)

        self.assertIn("Workflows", titles)
        self.assertNotIn("Actions", titles)

    def test_shared_and_repository_workflows_have_their_own_sections(self):
        call = WORKFLOW.replace("push", "workflow_call")
        site = self.build(
            {
                ".github/workflows/lint.yml": call,
                ".github/workflows/main.yml": WORKFLOW,
                ".github/workflows/pipeline.yml": f"# atlas: repository\n{call}",
            }
        )

        page = read_page(site, "index.html")
        rows = {e.attrs["href"]: e.text.split() for e in page.find("a", cls="cat-row")}
        self.assertEqual(
            [" ".join(h.text.split()) for h in page.find("h2", cls="cat-h2")],
            ["Shared workflows 1", "Repository workflows 2"],
        )
        self.assertIn("3 workflows (1 shared)", page.text())
        self.assertEqual(rows["workflows/lint.html"], ["lint"])
        self.assertEqual(rows["workflows/pipeline.html"], ["pipeline", "workflow_call"])

    def test_the_sidebar_omits_the_group_that_has_no_pages(self):
        site = self.build({"actions/a/action.yml": ACTION})

        text = read_page(site, "actions/a.html").text()

        self.assertNotIn("Workflows", text)

    def test_a_repository_with_nothing_to_list_says_so_and_has_no_search(self):
        site = self.build({"README.md": "x"})

        page = read_page(site, "index.html")

        self.assertIn("Nothing to list", page.text())
        self.assertEqual(page.find("input"), [])
        self.assertEqual(page.find("div", cls="empty")[0].attrs.get("hidden"), None)

    def test_the_catalog_lists_every_page_once(self):
        site = self.build({"actions/a/action.yml": ACTION, ".github/workflows/w.yml": WORKFLOW})

        rows = [
            h
            for h in read_page(site, "index.html").hrefs()
            if h.startswith(("actions/", "workflows/"))
        ]

        self.assertEqual(sorted(set(rows)), ["actions/a.html", "workflows/w.html"])

    def test_a_row_carries_the_input_names_of_its_page_for_the_search(self):
        site = self.build(
            {
                "actions/a/action.yml": ACTION.replace(
                    "runs:", "inputs: {token: {}, dry-run: {}}\nruns:"
                ),
                ".github/workflows/w.yml": (
                    "name: W\non:\n  workflow_call:\n    inputs: {channel: {type: string}}\n"
                    "jobs:\n  a: {runs-on: ubuntu-latest, steps: [{run: x}]}\n"
                ),
            }
        )

        rows = {
            e.attrs["href"]: e.attrs["data-inputs"]
            for e in read_page(site, "index.html").find("a", cls="cat-row")
        }

        self.assertEqual(rows, {"actions/a.html": "token dry-run", "workflows/w.html": "channel"})

    @staticmethod
    def struck(page):
        return [
            e.attrs["data-name"]
            for e in page.find("a", cls="cat-row")
            if "is-dep" in e.attrs["class"]
        ]

    def deprecated_page(self, description: str):
        site = self.build(
            {
                "actions/old/action.yml": f"name: o\ndescription: {description}\nruns: {{using: composite, steps: []}}\n",
                "actions/new/action.yml": ACTION,
            }
        )
        return read_page(site, "index.html")

    def test_a_deprecated_action_with_a_replacement_shows_the_arrow_and_its_name(self):
        page = self.deprecated_page("'Deprecated, use `new`.'")

        self.assertEqual([t.text for t in page.find("span", cls="tag")], ["Deprecated → new"])
        self.assertEqual(self.struck(page), ["old"])

    def test_a_deprecated_action_without_a_replacement_shows_a_plain_mark(self):
        page = self.deprecated_page("'Deprecated. Gone for good.'")

        self.assertEqual([t.text for t in page.find("span", cls="tag")], ["Deprecated"])
        self.assertEqual(self.struck(page), ["old"])


if __name__ == "__main__":
    unittest.main()
