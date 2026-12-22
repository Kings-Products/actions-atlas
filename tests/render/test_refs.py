import unittest

from actions_atlas.model import RefKind
from actions_atlas.render._refs import see_also_action, see_also_workflow, used_by
from render.support import SiteCase

COMPOSITE = "name: x\nruns: {{using: composite, steps: [{steps}]}}\n"


def action(uses: str = "", description: str = "") -> str:
    steps = f"{{uses: {uses}}}" if uses else "{run: echo, shell: bash}"
    text = COMPOSITE.format(steps=steps)
    return f"description: {description}\n{text}" if description else text


def workflow(uses: str = "") -> str:
    job = f"uses: {uses}" if uses else "runs-on: ubuntu-latest, steps: []"
    return f"name: w\non: {{workflow_call: {{}}}}\njobs:\n  j: {{{job}}}\n"


USED_BY_FILES = {
    "actions/lib/action.yml": action(),
    "actions/user/action.yml": action("./actions/lib"),
    ".github/workflows/ci.yml": workflow("./.github/workflows/leaf.yml"),
    ".github/workflows/leaf.yml": workflow(),
}


class UsedByTests(SiteCase):
    def test_an_action_lists_the_actions_that_use_it_with_a_link(self):
        ctx = self.context(USED_BY_FILES)

        users = used_by(ctx, ctx.links("actions/lib.html"), RefKind.ACTION, "lib")

        self.assertEqual(
            [(r.kind, r.name, r.href) for r in users.rows], [("Action", "user", "user.html")]
        )

    def test_a_workflow_lists_the_workflows_that_call_it(self):
        ctx = self.context(USED_BY_FILES)

        users = used_by(ctx, ctx.links("workflows/leaf.html"), RefKind.WORKFLOW, "leaf")

        self.assertEqual(
            [(r.kind, r.name, r.href) for r in users.rows], [("Workflow", "ci", "ci.html")]
        )

    def test_an_action_used_by_a_workflow_job_step_names_the_workflow(self):
        files = {
            "actions/lib/action.yml": action(),
            ".github/workflows/ci.yml": (
                "name: w\non: push\njobs:\n  j: {runs-on: x, steps: [{uses: ./actions/lib}]}\n"
            ),
        }
        ctx = self.context(files)

        users = used_by(ctx, ctx.links("actions/lib.html"), RefKind.ACTION, "lib")

        self.assertEqual([(r.kind, r.name) for r in users.rows], [("Workflow", "ci")])

    def test_nothing_that_uses_it_gives_no_list(self):
        ctx = self.context(USED_BY_FILES)

        self.assertIsNone(used_by(ctx, ctx.links("actions/user.html"), RefKind.ACTION, "user"))

    def test_an_action_and_a_workflow_with_the_same_key_are_told_apart(self):
        files = {
            "actions/ci/action.yml": action(),
            ".github/workflows/ci.yml": workflow(),
            ".github/workflows/top.yml": workflow("./.github/workflows/ci.yml"),
        }
        ctx = self.context(files)

        by_action = used_by(ctx, ctx.links("actions/ci.html"), RefKind.ACTION, "ci")
        by_workflow = used_by(ctx, ctx.links("workflows/ci.html"), RefKind.WORKFLOW, "ci")

        self.assertIsNone(by_action)
        self.assertEqual([r.name for r in by_workflow.rows], ["top"])

    def test_a_user_whose_key_contains_slashes_links_to_its_own_page(self):
        files = {
            "actions/lib/action.yml": action(),
            "actions/deep/er/action.yml": action("./actions/lib"),
        }
        ctx = self.context(files)

        users = used_by(ctx, ctx.links("actions/lib.html"), RefKind.ACTION, "lib")

        self.assertEqual([(r.name, r.href) for r in users.rows], [("deep/er", "deep/er.html")])


class SeeAlsoActionTests(SiteCase):
    def see_also(self, files, key):
        ctx = self.context(files)
        rows = see_also_action(ctx, ctx.links(f"actions/{key}.html"), key)
        return [r.name for r in rows.rows] if rows else None

    def test_actions_of_the_same_folder_are_siblings(self):
        files = {f"actions/git/{n}/action.yml": action() for n in ("tag", "untag", "pr")}

        self.assertEqual(self.see_also(files, "git/tag"), ["git/pr", "git/untag"])

    def test_top_level_actions_sharing_a_name_family_are_siblings(self):
        files = {f"actions/{n}/action.yml": action() for n in ("setup-node", "setup-go", "build")}

        self.assertEqual(self.see_also(files, "setup-node"), ["setup-go"])

    def test_an_action_without_siblings_has_no_list(self):
        self.assertIsNone(self.see_also({"actions/solo/action.yml": action()}, "solo"))

    def test_a_deprecated_action_lists_its_replacement_first(self):
        files = {
            "actions/git/new/action.yml": action(),
            "actions/git/old/action.yml": action(description="Deprecated, use git/new instead"),
            "actions/git/other/action.yml": action(),
        }

        self.assertEqual(self.see_also(files, "git/old"), ["git/new", "git/other"])

    def test_the_replacement_is_not_repeated_among_the_siblings(self):
        files = {
            "actions/git/new/action.yml": action(),
            "actions/git/old/action.yml": action(description="Deprecated, use git/new instead"),
        }

        self.assertEqual(self.see_also(files, "git/old"), ["git/new"])

    def test_the_root_action_has_no_siblings(self):
        files = {"action.yml": action(), "actions/a-b/action.yml": action()}

        ctx = self.context(files)

        self.assertIsNone(see_also_action(ctx, ctx.links("actions/repository-root.html"), "."))


class SeeAlsoWorkflowTests(SiteCase):
    def see_also(self, names, key):
        files = {f".github/workflows/{n}.yml": workflow() for n in names}
        ctx = self.context(files)
        rows = see_also_workflow(ctx, ctx.links(f"workflows/{key}.html"), key)
        return [r.name for r in rows.rows] if rows else None

    def test_workflows_sharing_the_first_word_are_listed_in_name_order(self):
        self.assertEqual(
            self.see_also(["pr-test", "pr-lint", "pr-build", "release"], "pr-test"),
            ["pr-build", "pr-lint"],
        )

    def test_a_name_without_a_dash_has_no_list(self):
        self.assertIsNone(self.see_also(["pr", "pr-test"], "pr"))

    def test_a_workflow_alone_in_its_family_has_no_list(self):
        self.assertIsNone(self.see_also(["pr-test", "release-x"], "pr-test"))


if __name__ == "__main__":
    unittest.main()
