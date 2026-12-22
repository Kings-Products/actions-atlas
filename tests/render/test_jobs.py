import unittest

from actions_atlas.render._jobs import jobs_body, permissions_text
from render.support import SiteCase

WORKFLOW = """
name: w
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    needs: []
    permissions: {contents: read, id-token: write}
    timeout-minutes: 30
    environment: {name: prod}
    if: github.ref == 'refs/heads/main'
    outputs: {digest: "${{ steps.s.outputs.d }}"}
    strategy:
      fail-fast: false
      matrix:
        os: [linux, mac]
        node: 20
    steps: [{id: s, run: echo}]
  deploy:
    needs: build
    uses: ./.github/workflows/leaf.yml
    with: {target: prod}
    secrets: inherit
"""
LEAF = "name: l\non: {workflow_call: {}}\njobs: {}\n"


class PermissionsTextTests(unittest.TestCase):
    def test_a_keyword_is_shown_as_written(self):
        self.assertEqual(permissions_text("read-all"), "read-all")

    def test_scopes_are_listed_with_their_level(self):
        self.assertEqual(
            permissions_text({"contents": "read", "id-token": "write"}),
            "contents: read, id-token: write",
        )

    def test_an_empty_mapping_says_that_no_permission_is_granted(self):
        self.assertEqual(permissions_text({}), "none ({})")

    def test_missing_permissions_give_nothing(self):
        self.assertIsNone(permissions_text(None))


class JobsBodyTests(SiteCase):
    def setUp(self):
        super().setUp()
        self.ctx = self.context(
            {".github/workflows/w.yml": WORKFLOW, ".github/workflows/leaf.yml": LEAF}
        )
        self.workflow = self.ctx.model.workflows["w"]
        body = jobs_body(
            self.ctx,
            self.ctx.links("workflows/w.html"),
            "wf",
            self.workflow.jobs,
            self.workflow.job_os,
        )
        self.jobs = {job.id: job for job in body.jobs}

    def facts(self, job_id):
        return {fact.label: fact for fact in self.jobs[job_id].facts}

    def test_there_is_one_block_per_job_in_file_order_with_an_anchor(self):
        self.assertEqual(list(self.jobs), ["build", "deploy"])
        self.assertEqual(self.jobs["build"].anchor, "wf-job-build")

    def test_a_machine_job_lists_its_runner_and_its_dependencies(self):
        facts = self.facts("build")

        self.assertEqual(facts["Runs on"].runner.label, "ubuntu-latest")
        self.assertEqual(facts["Needs"].text, "—")

    def test_a_job_that_calls_a_workflow_says_calls_and_links_to_it(self):
        facts = self.facts("deploy")

        self.assertNotIn("Runs on", facts)
        self.assertEqual(
            (facts["Calls"].runner.label, facts["Calls"].runner.href), ("leaf", "leaf.html")
        )
        self.assertEqual(facts["Needs"].text, "build")

    def test_permissions_timeout_environment_and_condition_are_listed(self):
        facts = self.facts("build")

        self.assertEqual(facts["Permissions"].text, "contents: read, id-token: write")
        self.assertEqual(facts["Timeout"].text, "30 min")
        self.assertEqual(facts["Environment"].text, "prod")
        self.assertEqual(facts["Condition"].text, "if: github.ref == 'refs/heads/main'")

    def test_each_matrix_axis_gets_a_fact_and_fail_fast_is_shown_when_set(self):
        facts = self.facts("build")

        self.assertEqual(facts["Matrix · os"].text, '["linux", "mac"]')
        self.assertEqual(facts["Matrix · node"].text, "20")
        self.assertEqual(facts["Fail fast"].text, "false")

    def test_with_secrets_and_outputs_are_shown_as_pairs(self):
        self.assertEqual(self.facts("deploy")["With · 1"].pairs, (("target", "prod"),))
        self.assertEqual(self.facts("deploy")["Secrets"].text, "inherit")
        self.assertEqual(
            self.facts("build")["Outputs · 1"].pairs, (("digest", "${{ steps.s.outputs.d }}"),)
        )

    def test_facts_the_job_does_not_have_are_left_out(self):
        self.assertNotIn("Timeout", self.facts("deploy"))
        self.assertNotIn("Matrix", self.facts("deploy"))


if __name__ == "__main__":
    unittest.main()


class MalformedJobTests(SiteCase):
    def facts(self, job: str):
        ctx = self.context(
            {".github/workflows/w.yml": f"on: push\njobs:\n  j:\n    runs-on: x\n{job}"}
        )
        workflow = ctx.model.workflows["w"]
        body = jobs_body(ctx, ctx.links("workflows/w.html"), "wf", workflow.jobs, workflow.job_os)
        return {fact.label: fact for fact in body.jobs[0].facts}

    def test_a_with_that_is_not_a_mapping_is_shown_as_text(self):
        facts = self.facts("    with: 5\n")

        self.assertEqual(facts["With"].text, "5")

    def test_outputs_that_are_not_a_mapping_are_shown_as_text(self):
        facts = self.facts("    outputs: true\n")

        self.assertEqual(facts["Outputs"].text, "true")

    def test_a_condition_of_false_is_listed(self):
        facts = self.facts("    if: false\n")

        self.assertEqual(facts["Condition"].text, "if: false")

    def test_a_permission_level_that_is_a_list_does_not_stop_the_build(self):
        facts = self.facts("    permissions: {contents: [read]}\n")

        self.assertIn("contents", facts["Permissions"].text)
