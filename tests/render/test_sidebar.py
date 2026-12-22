import unittest

from actions_atlas.render._sidebar import build_sidebar
from render.support import FULL_FILES, SiteCase

MARKED = "# atlas: repository\nname: m\non: workflow_call\njobs: {}\n"
CALLABLE = "name: c\non: workflow_call\njobs: {}\n"
PUSH = "name: p\non: push\njobs: {}\n"


def workflow_items(sidebar):
    return [item for group in sidebar.workflow_groups for item in group.items]


def groups(sidebar):
    return [
        (group.title, [item.label for item in group.items]) for group in sidebar.workflow_groups
    ]


class SidebarTests(SiteCase):
    def sidebar(self, current, here="index.html", files=None, **options):
        ctx = self.context(files or FULL_FILES, **options)
        return build_sidebar(ctx, ctx.links(here), current)

    def test_actions_are_grouped_by_folder_and_top_level_actions_stay_apart(self):
        sidebar = self.sidebar(None)

        self.assertEqual([f.label for f in sidebar.folders], ["git/"])
        self.assertEqual(
            sorted(i.label for i in sidebar.root_actions), ["build", "image", "node", "tools"]
        )
        self.assertEqual([i.label for i in sidebar.folders[0].items], ["tag", "untag"])

    def test_the_root_action_is_shown_with_the_repository_name(self):
        sidebar = self.sidebar(None)

        self.assertIn("tools", [item.label for item in sidebar.root_actions])

    def test_every_entry_carries_its_full_name_for_a_label_cut_by_the_width(self):
        sidebar = self.sidebar(None)

        titles = {
            item.label: item.title for item in [*sidebar.folders[0].items, *sidebar.root_actions]
        }
        self.assertEqual(titles["tag"], "git/tag")
        self.assertEqual(titles["tools"], "tools")
        self.assertEqual([w.title for w in workflow_items(sidebar)], ["ci", "leaf", "push"])

    def test_the_counts_cover_every_action_and_workflow(self):
        sidebar = self.sidebar(None)

        self.assertEqual((sidebar.action_count, len(workflow_items(sidebar))), (6, 3))

    def test_workflows_are_listed_in_name_order_inside_each_group(self):
        files = {
            ".github/workflows/z.yml": CALLABLE,
            ".github/workflows/b.yml": PUSH,
            ".github/workflows/y.yml": CALLABLE,
            ".github/workflows/a.yml": MARKED,
        }

        sidebar = self.sidebar(None, files=files)

        self.assertEqual(
            groups(sidebar),
            [("Shared workflows", ["y", "z"]), ("Repository workflows", ["a", "b"])],
        )

    def test_a_repository_that_shares_no_workflow_keeps_one_plain_group(self):
        files = {".github/workflows/a.yml": MARKED, ".github/workflows/b.yml": PUSH}

        sidebar = self.sidebar(None, files=files)

        self.assertEqual(groups(sidebar), [("Workflows", ["a", "b"])])

    def test_a_group_without_workflows_is_left_out(self):
        sidebar = self.sidebar(None, files={".github/workflows/a.yml": CALLABLE})

        self.assertEqual(groups(sidebar), [("Shared workflows", ["a"])])

    def test_the_folder_of_the_current_action_starts_open(self):
        sidebar = self.sidebar(("action", "git/tag"), "actions/git/tag.html")

        self.assertEqual([(f.label, f.open) for f in sidebar.folders], [("git/", True)])

    def test_the_other_folders_start_closed_when_a_workflow_is_shown(self):
        sidebar = self.sidebar(("workflow", "ci"), "workflows/ci.html")

        self.assertEqual([f.open for f in sidebar.folders], [False])

    def test_the_current_page_is_marked_and_no_other(self):
        sidebar = self.sidebar(("workflow", "ci"), "workflows/ci.html")

        marked = [w.label for w in workflow_items(sidebar) if w.current]
        self.assertEqual(marked, ["ci"])
        self.assertFalse(any(i.current for i in sidebar.root_actions))

    def test_an_action_and_a_workflow_of_the_same_name_are_not_both_current(self):
        files = {
            "actions/ci/action.yml": "name: a\nruns: {using: composite, steps: []}\n",
            ".github/workflows/ci.yml": "name: ci\non: push\njobs: {a: {runs-on: x, steps: []}}\n",
        }

        sidebar = self.sidebar(("workflow", "ci"), "workflows/ci.html", files)

        self.assertEqual([i.current for i in sidebar.root_actions], [False])
        self.assertEqual([w.current for w in workflow_items(sidebar)], [True])

    def test_the_filter_is_offered_only_on_pages_other_than_the_catalog(self):
        self.assertFalse(self.sidebar(None).with_filter)
        self.assertTrue(self.sidebar(("action", "build"), "actions/build.html").with_filter)

    def test_a_deprecated_action_is_flagged(self):
        sidebar = self.sidebar(None)

        untag = next(i for f in sidebar.folders for i in f.items if i.label == "untag")
        self.assertTrue(untag.deprecated)

    def test_links_are_relative_to_the_page_that_shows_the_sidebar(self):
        sidebar = self.sidebar(("action", "git/tag"), "actions/git/tag.html")

        self.assertEqual(sidebar.home_href, "../../index.html")
        self.assertEqual(workflow_items(sidebar)[0].href, "../../workflows/ci.html")

    def test_the_names_used_by_the_filter_are_lower_case(self):
        files = {".github/workflows/Release.yml": "name: r\non: push\njobs: {}\n"}

        sidebar = self.sidebar(None, files=files)

        self.assertEqual(
            (workflow_items(sidebar)[0].label, workflow_items(sidebar)[0].name),
            ("Release", "release"),
        )

    def test_the_version_is_taken_from_the_model(self):
        sidebar = self.sidebar(None)

        self.assertEqual(sidebar.version, self.context(FULL_FILES).model.version)


if __name__ == "__main__":
    unittest.main()
