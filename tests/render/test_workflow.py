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

    def test_an_unknown_runner_keeps_its_raw_label_and_a_neutral_card(self):
        site = self.build({".github/workflows/callable.yml": CALLABLE})

        page = read_page(site, "workflows/callable.html")

        self.assertTrue(page.find(cls="os-unknown"))
        self.assertIn("unknown-box", page.text())

    def test_a_need_pointing_at_a_missing_job_does_not_break_the_page(self):
        site = self.build({".github/workflows/callable.yml": CALLABLE})

        self.assertIn("Graph", read_page(site, "workflows/callable.html").section_titles())

    def test_a_dependency_cycle_still_renders_every_job(self):
        site = self.build({".github/workflows/cycle.yml": CYCLE})

        page = read_page(site, "workflows/cycle.html")

        self.assertEqual(len(page.find(cls="jobc")), 2)


if __name__ == "__main__":
    unittest.main()
