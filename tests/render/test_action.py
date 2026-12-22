import unittest

from render.support import SiteCase, read_page

DOCKER = """
name: dock
description: Runs a container
runs: {using: docker, image: Dockerfile, args: [a]}
"""
NODE = """
name: nod
description: Runs node
runs: {using: node20, main: dist/index.js, post: dist/post.js}
"""
COMPOSITE = """
name: comp
description: Composite
runs: {using: composite, steps: [{run: echo, shell: bash}]}
"""


class ActionPageTests(SiteCase):
    def test_a_docker_action_shows_its_type_and_entry_point_instead_of_steps(self):
        site = self.build({"actions/dock/action.yml": DOCKER})

        page = read_page(site, "actions/dock.html")

        self.assertIn("Docker action", page.text())
        self.assertIn("Entry point", page.section_titles())
        self.assertNotIn("Steps", page.section_titles())
        self.assertIn("Dockerfile", page.text())

    def test_a_node_action_lists_main_and_post_scripts(self):
        site = self.build({"actions/nod/action.yml": NODE})

        page = read_page(site, "actions/nod.html")

        self.assertIn("Node action", page.text())
        self.assertIn("dist/index.js", page.text())
        self.assertIn("dist/post.js", page.text())

    def test_a_composite_action_shows_steps_and_no_entry_point(self):
        site = self.build({"actions/comp/action.yml": COMPOSITE})

        titles = read_page(site, "actions/comp.html").section_titles()

        self.assertIn("Steps", titles)
        self.assertNotIn("Entry point", titles)

    def test_the_root_action_is_shown_with_the_repository_name(self):
        site = self.build({"action.yml": COMPOSITE})

        page = read_page(site, "actions/repository-root.html")

        self.assertIn("tools", page.text())

    def test_a_very_long_name_gets_its_own_page_and_link(self):
        name = "x" * 200
        site = self.build({f"actions/{name}/action.yml": COMPOSITE})

        self.assertTrue((site / "actions" / f"{name}.html").is_file())

    def test_a_deprecated_action_gets_a_banner_naming_its_replacement(self):
        files = {
            "actions/old/action.yml": COMPOSITE.replace(
                "Composite", "'Deprecated: use new instead'"
            ),
            "actions/new/action.yml": COMPOSITE,
        }
        site = self.build(files)

        page = read_page(site, "actions/old.html")

        self.assertIn("Deprecated", page.text())
        self.assertTrue(any(h.endswith("new.html") for h in page.hrefs()))

    def test_a_deprecated_action_without_a_named_replacement_shows_its_message_alone(self):
        files = {
            "actions/old/action.yml": COMPOSITE.replace(
                "Composite", "'Deprecated: it moved to another team.'"
            ),
            "actions/new/action.yml": COMPOSITE,
        }

        page = read_page(self.build(files), "actions/old.html")

        self.assertEqual(len(page.find("div", cls="banner")), 1)
        self.assertIn("moved to another team", page.text())
        self.assertNotIn("Use new", page.text())
        self.assertNotIn("Same step with", page.text())

    def test_a_deprecated_input_shows_its_message_on_the_page(self):
        text = (
            COMPOSITE
            + "inputs:\n  old: {description: d, deprecationMessage: 'Removed in v3, use fresh.'}\n"
            "  fresh: {description: e}\n"
        )

        page = read_page(self.build({"actions/comp/action.yml": text}), "actions/comp.html")

        self.assertIn("Removed in v3, use fresh.", page.text())
        self.assertEqual(
            len([t for t in page.find("span", cls="tag") if t.text == "Deprecated"]), 1
        )

    def test_sections_without_data_are_omitted(self):
        site = self.build({"actions/comp/action.yml": COMPOSITE})

        titles = read_page(site, "actions/comp.html").section_titles()

        for absent in ("Inputs", "Outputs", "Secrets", "Permissions", "Used by"):
            self.assertNotIn(absent, titles)


class RequirementsSectionTests(SiteCase):
    def page(self, text: str):
        return read_page(self.build({"actions/comp/action.yml": text}), "actions/comp.html")

    def test_the_section_sits_between_outputs_and_steps_and_is_in_the_outline(self):
        text = (
            "name: c\ndescription: 'Needs `contents: read`.'\noutputs: {o: {value: x}}\n"
            "runs: {using: composite, steps: [{run: echo, shell: bash}]}\n"
        )

        page = self.page(text)

        titles = page.section_titles()
        self.assertLess(titles.index("Outputs"), titles.index("Requirements"))
        self.assertLess(titles.index("Requirements"), titles.index("Steps"))
        toc = [e for e in page.find("a") if e.attrs.get("href") == "#a-requirements"]
        self.assertTrue(toc)

    def test_the_section_shows_the_item_kind_and_sentence(self):
        text = "name: c\ndescription: Needs GH_TOKEN in the environment.\nruns: {using: node20}\n"

        page = self.page(text)

        self.assertIn("Requirements", page.section_titles())
        self.assertIn("GH_TOKEN", page.text())
        self.assertIn("Environment variable", page.text())

    def test_a_hostile_description_is_escaped_in_the_section(self):
        text = (
            "name: c\ndescription: 'Needs `contents: read` <img src=x onerror=alert(1)> in env.'\n"
            "runs: {using: node20}\n"
        )

        site = self.build({"actions/comp/action.yml": text})

        html = (site / "actions/comp.html").read_text(encoding="utf-8")
        self.assertNotIn("<img src=x", html)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html)

    def test_the_section_counts_the_items(self):
        text = (
            "name: c\ndescription: 'Needs `contents: read` and `pages: write`.'\n"
            "runs: {using: node20}\n"
        )

        page = self.page(text)

        entry = next(e for e in page.find("a") if e.attrs.get("href") == "#a-requirements")
        self.assertTrue(entry.text.endswith("2"))

    def test_an_action_without_requirements_has_no_section(self):
        self.assertNotIn("Requirements", self.page(COMPOSITE).section_titles())


class CoverageTests(SiteCase):
    def test_a_listed_action_shows_its_coverage(self):
        site = self.build({"actions/comp/action.yml": COMPOSITE}, coverage={"comp": 87})

        self.assertIn("87%", read_page(site, "actions/comp.html").text())

    def test_an_action_missing_from_the_file_omits_the_entry(self):
        site = self.build({"actions/comp/action.yml": COMPOSITE}, coverage={"other": 50})

        self.assertNotIn("Test coverage", read_page(site, "actions/comp.html").text())

    def test_no_coverage_file_omits_the_entry(self):
        site = self.build({"actions/comp/action.yml": COMPOSITE})

        self.assertNotIn("Test coverage", read_page(site, "actions/comp.html").text())


class SourceLinkTests(SiteCase):
    def test_view_source_points_at_the_github_blob_of_the_ref(self):
        site = self.build({"actions/comp/action.yml": COMPOSITE}, ref="v2")

        links = read_page(site, "actions/comp.html").hrefs()

        self.assertIn("https://github.com/acme/tools/blob/v2/actions/comp/action.yml", links)

    def test_view_source_is_omitted_when_the_repository_is_unknown(self):
        site = self.build({"actions/comp/action.yml": COMPOSITE}, repository=None)

        self.assertNotIn("View source", read_page(site, "actions/comp.html").text())


if __name__ == "__main__":
    unittest.main()
