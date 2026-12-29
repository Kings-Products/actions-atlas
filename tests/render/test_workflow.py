import unittest

from render.support import SiteCase, read_page

CALLABLE = """
name: Callable
on: {workflow_call: {}}
jobs:
  a: {runs-on: ubuntu-latest, steps: [{run: x}]}
  b: {runs-on: unknown-box, needs: [a, ghost], steps: [{run: x}]}
"""
PLAIN = """
name: Plain
on: push
jobs:
  a: {runs-on: ubuntu-latest, steps: [{run: x}]}
"""
CYCLE = """
name: Cycle
on: push
jobs:
  a: {runs-on: ubuntu-latest, needs: b, steps: [{run: x}]}
  b: {runs-on: ubuntu-latest, needs: a, steps: [{run: x}]}
"""


class WorkflowPageTests(SiteCase):
    def test_a_reusable_workflow_shows_its_usage_snippet_with_the_ref(self):
        site = self.build({".github/workflows/callable.yml": CALLABLE}, ref="v3")

        text = read_page(site, "workflows/callable.html").text()

        self.assertIn("acme/tools/.github/workflows/callable.yml@v3", text)

    def test_a_workflow_that_is_not_reusable_has_no_usage_section(self):
        site = self.build({".github/workflows/plain.yml": PLAIN})

        self.assertNotIn("Usage", read_page(site, "workflows/plain.html").section_titles())

    def test_a_callable_workflow_kept_to_its_repository_shows_no_usage_section(self):
        site = self.build({".github/workflows/own.yml": f"# atlas: repository{CALLABLE}"})

        page = read_page(site, "workflows/own.html")

        self.assertNotIn("Usage", page.section_titles())
        self.assertNotIn("atlas: repository", page.text())

    def test_the_label_above_the_title_says_who_the_workflow_is_for(self):
        site = self.build(
            {".github/workflows/callable.yml": CALLABLE, ".github/workflows/plain.yml": PLAIN}
        )

        labels = [
            read_page(site, f"workflows/{name}.html").find("p", cls="eyebrow")[0].text
            for name in ("callable", "plain")
        ]

        self.assertEqual(labels, ["Shared workflow", "Repository workflow"])

    def test_an_unknown_runner_keeps_its_raw_label_and_a_neutral_card(self):
        site = self.build({".github/workflows/callable.yml": CALLABLE})

        page = read_page(site, "workflows/callable.html")

        self.assertTrue(page.find("article", cls="yf-tone-plain"))
        self.assertIn("unknown-box", page.text())

    def test_a_need_pointing_at_a_missing_job_does_not_break_the_page(self):
        site = self.build({".github/workflows/callable.yml": CALLABLE})

        self.assertIn("Graph", read_page(site, "workflows/callable.html").section_titles())

    def test_a_workflow_with_one_job_does_not_name_two_sections_almost_the_same(self):
        yaml = "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: x\n"
        site = self.build({".github/workflows/one.yml": yaml})

        titles = read_page(site, "workflows/one.html").section_titles()

        self.assertIn("Graph", titles)
        self.assertNotIn("Job", titles)

    def test_a_dependency_cycle_still_renders_every_job(self):
        site = self.build({".github/workflows/cycle.yml": CYCLE})

        page = read_page(site, "workflows/cycle.html")

        self.assertEqual(len(page.find(cls="yf-card")), 2)


REUSABLE = """
name: Reusable
on:
  workflow_call:
    inputs:
      target: {description: Where to deploy, type: string, required: true}
    secrets:
      token: {description: Deploy token, required: true}
    outputs:
      url: {description: Address of the site, value: "${{ jobs.a.outputs.url }}"}
permissions: {contents: read, id-token: write}
jobs:
  a:
    runs-on: ubuntu-latest
    outputs: {url: x}
    steps: [{run: x}]
"""


class WorkflowSectionTests(SiteCase):
    def page(self):
        site = self.build({".github/workflows/r.yml": REUSABLE})
        return read_page(site, "workflows/r.html")

    def test_a_reusable_workflow_has_a_section_for_each_kind_of_parameter(self):
        titles = self.page().section_titles()

        for title in ("Inputs", "Secrets", "Outputs", "Permissions"):
            self.assertIn(title, titles)

    def test_the_parameter_sections_list_the_names_and_descriptions(self):
        text = self.page().text()

        for expected in (
            "target",
            "Where to deploy",
            "token",
            "Deploy token",
            "url",
            "Address of the site",
        ):
            self.assertIn(expected, text)

    def test_the_permissions_section_lists_every_scope_with_its_level(self):
        text = self.page().text()

        self.assertIn("contents", text)
        self.assertIn("id-token", text)

    def test_a_workflow_without_permissions_has_no_permissions_section(self):
        site = self.build({".github/workflows/plain.yml": PLAIN})

        self.assertNotIn("Permissions", read_page(site, "workflows/plain.html").section_titles())


if __name__ == "__main__":
    unittest.main()
