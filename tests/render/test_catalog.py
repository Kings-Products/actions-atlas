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


if __name__ == "__main__":
    unittest.main()
