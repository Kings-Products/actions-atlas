import json
import re
import tempfile
import unittest
from pathlib import Path

from actions_atlas import read_repository
from actions_atlas.render import build_site
from render.support import (
    FULL_FILES,
    SiteCase,
    broken_links,
    html_problems,
    iter_html,
    read_page,
)

FIXTURE = Path(__file__).parent.parent / "fixtures" / "full"
HOSTILE = '<script>alert("x")</script> & \'quotes\' "double"'


class PageSetTests(SiteCase):
    def test_every_action_and_workflow_gets_a_page_and_there_is_a_catalog(self):
        site = self.build(FULL_FILES)

        pages = sorted(str(p.relative_to(site)) for p in iter_html(site))

        self.assertEqual(
            pages,
            [
                "actions/build.html",
                "actions/git/tag.html",
                "actions/git/untag.html",
                "actions/image.html",
                "actions/node.html",
                "actions/repository-root.html",
                "index.html",
                "workflows/ci.html",
                "workflows/leaf.html",
                "workflows/push.html",
            ],
        )

    def test_the_site_ships_one_stylesheet_one_script_and_one_icon(self):
        site = self.build(FULL_FILES)

        assets = sorted(p.name for p in (site / "assets").iterdir())

        self.assertEqual(assets, ["favicon.svg", "site.css", "site.js"])

    def test_a_pages_marker_file_keeps_github_pages_from_ignoring_folders(self):
        site = self.build(FULL_FILES)

        self.assertTrue((site / ".nojekyll").is_file())

    def test_the_marker_file_is_empty_and_is_rewritten_when_a_build_replaces_it(self):
        site = self.build(FULL_FILES)
        (site / ".nojekyll").write_text("stale", encoding="utf-8")

        build_site(read_repository(self.root, "acme/tools"), site)

        self.assertEqual((site / ".nojekyll").read_bytes(), b"")

    def test_files_next_to_the_site_are_left_alone(self):
        site = self.build(FULL_FILES)
        (site / "CNAME").write_text("docs.example.test", encoding="utf-8")

        build_site(read_repository(self.root, "acme/tools"), site)

        self.assertTrue((site / "CNAME").exists())


class AccessibilityTests(SiteCase):
    def page(self, path: str):
        return read_page(self.build(FULL_FILES), path)

    def test_every_page_starts_with_a_skip_link_to_the_main_landmark(self):
        page = self.page("actions/build.html")

        link = page.find("a", cls="skip")[0]

        self.assertEqual(link.attrs["href"], "#main")
        self.assertEqual(page.find("main")[0].attrs["id"], "main")

    def test_the_theme_button_keeps_its_name_and_only_changes_its_pressed_state(self):
        button = self.page("actions/build.html").find("button", cls="theme-btn")[0]

        self.assertEqual(button.attrs["aria-pressed"], "false")
        self.assertNotIn("aria-label", button.attrs)

    def test_the_expand_all_button_has_no_pressed_state_because_its_label_changes(self):
        # The script of the drawing writes the label, which it changes as the cards open.
        button = self.page("workflows/ci.html").find("button", cls="yf-btn", data_yf_all=None)

        self.assertNotIn("aria-pressed", button[0].attrs)

    def test_the_popover_dialog_has_an_id_the_script_can_label_it_by(self):
        popover = self.page("workflows/ci.html").find("div", cls="yf-pop")[0]

        self.assertEqual((popover.attrs["role"], popover.attrs["id"]), ("dialog", "w-graph-pop"))


class PagePathTests(SiteCase):
    def colliding_model(self):
        model = self.read(FULL_FILES, repository="acme/tools")
        model.actions["Build"] = model.actions["build"]
        model.actions["a/b"] = model.actions["build"]
        model.actions["a_b"] = model.actions["build"]
        model.actions[".github/actions/a"] = model.actions["build"]
        model.workflows["CI"] = model.workflows["ci"]
        return model

    def test_no_two_pages_share_a_file_even_on_a_case_insensitive_file_system(self):
        model = self.colliding_model()

        with tempfile.TemporaryDirectory() as tmp:
            written = build_site(model, Path(tmp))

        self.assertEqual(len(written), len(model.actions) + len(model.workflows) + 1)
        self.assertEqual(len({path.casefold() for path in written}), len(written))

    def test_pages_without_a_collision_keep_their_url(self):
        site = self.build_model(self.colliding_model())

        for path in ("actions/a/b.html", "actions/a_b.html", "actions/.github/actions/a.html"):
            self.assertTrue((site / path).is_file(), path)

    def test_links_to_pages_with_colliding_keys_still_resolve(self):
        site = self.build_model(self.colliding_model())

        self.assertEqual(broken_links(site), [])


class DeterminismTests(SiteCase):
    def test_two_builds_of_the_same_repository_are_byte_identical(self):
        model = self.read(FULL_FILES, repository="acme/tools")

        first = self.tree(self.build_model(model))
        second = self.tree(self.build_model(model))

        self.assertEqual(first, second)

    def test_the_output_holds_no_timestamp_or_absolute_path(self):
        site = self.build(FULL_FILES)

        text = "".join(p.read_text(encoding="utf-8") for p in iter_html(site))

        self.assertNotIn(str(self.root), text)
        self.assertIsNone(re.search(r"20\d\d-\d\d-\d\d", text))


class LinkTests(SiteCase):
    def test_every_internal_link_resolves_to_a_generated_file_and_anchor(self):
        site = self.build(FULL_FILES)

        self.assertEqual(broken_links(site), [])

    def test_the_fixture_repository_has_no_broken_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            build_site(read_repository(FIXTURE, "fixture/repo"), Path(tmp))

            self.assertEqual(broken_links(Path(tmp)), [])

    def test_links_survive_a_site_moved_to_a_sub_path(self):
        site = self.build(FULL_FILES)

        hrefs = read_page(site, "actions/git/tag.html").hrefs()

        self.assertTrue(all(not h.startswith("/") for h in hrefs))

    def test_the_link_checker_reports_a_missing_file(self):
        site = self.build(FULL_FILES)
        (site / "workflows" / "leaf.html").unlink()

        self.assertTrue(any("leaf.html" in line for line in broken_links(site)))

    def test_the_link_checker_reports_a_missing_anchor(self):
        site = self.build(FULL_FILES)
        page = site / "index.html"
        page.write_text(
            page.read_text(encoding="utf-8").replace(
                "</body>", '<a href="actions/build.html#nope">x</a></body>'
            )
        )

        self.assertTrue(any("missing anchor" in line for line in broken_links(site)))


class EscapingTests(SiteCase):
    def hostile_site(self) -> Path:
        h = json.dumps(HOSTILE)
        return self.build(
            {
                "action.yml": f"name: n\ndescription: {h}\nruns: {{using: composite, steps: [{{name: {h}, run: x}}]}}\n",
                "actions/bx/action.yml": f"name: {h}\ndescription: {h}\ninputs:\n  {h}: {{description: {h}, default: {h}}}\nruns: {{using: composite, steps: []}}\n",
                ".github/workflows/w.yml": f"name: {h}\non:\n  workflow_call:\n    inputs:\n      {h}: {{description: {h}, type: string}}\njobs:\n  {h}:\n    runs-on: {h}\n    if: {h}\n    steps: [{{name: {h}, run: {h}, if: {h}}}]\n",
            }
        )

    def test_hostile_text_never_reaches_the_page_as_markup(self):
        site = self.hostile_site()

        for path in iter_html(site):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("<script>alert", text, path.name)
            self.assertNotIn("<b>x", text, path.name)

    def test_hostile_text_is_shown_as_text(self):
        site = self.hostile_site()

        self.assertIn(
            '<script>alert("x")</script>', read_page(site, "actions/repository-root.html").text()
        )

    def test_hostile_attribute_values_cannot_break_out_of_the_attribute(self):
        site = self.hostile_site()

        page = read_page(site, "index.html")

        self.assertEqual([e for e in page.elements if "onerror" in e.attrs], [])

    def test_the_catalog_still_parses_with_hostile_names_and_descriptions(self):
        site = self.hostile_site()

        rows = read_page(site, "index.html").find("a", cls="cat-row")

        self.assertEqual(len(rows), 3)


class SidebarTitleTests(SiteCase):
    def test_a_sidebar_link_and_folder_carry_their_full_name_as_a_title(self):
        site = self.build(FULL_FILES)

        page = read_page(site, "actions/build.html")

        links = [
            e for e in page.find("a", cls="sb-link") if e.attrs.get("href", "").endswith("tag.html")
        ]
        folders = page.find("span", cls="label")
        self.assertEqual([e.attrs.get("title") for e in links], ["git/tag", "git/untag"])
        self.assertIn("git/", [e.attrs.get("title") for e in folders])


class EveryPayloadSpotTests(SiteCase):
    """Repository text in the places the other hostile tests never reach."""

    BREAKOUT = "</script><img src=x onerror=alert(1)>\"'><b id=pwned>"

    def site(self) -> Path:
        h = json.dumps(self.BREAKOUT)
        return self.build(
            {
                "actions/a/action.yml": (
                    f"name: {h}\ndescription: {h}\nbranding: {{icon: {h}, color: {h}}}\n"
                    f"inputs:\n  old: {{description: {h}, deprecationMessage: {h}, required: true}}\n"
                    f"outputs:\n  {h}: {{description: {h}, value: {h}}}\n"
                    "runs: {using: composite, steps: [{id: s, run: x}]}\n"
                ),
                ".github/workflows/w.yml": (
                    f"name: {h}\non:\n  workflow_call:\n    secrets:\n      {h}: {{description: {h}}}\n"
                    f"    outputs:\n      {h}: {{description: {h}, value: {h}}}\n"
                    f"permissions: {{contents: {h}}}\nenv: {{{h}: {h}}}\n"
                    f"jobs:\n  first:\n    runs-on: {h}\n    environment: {h}\n"
                    f"    strategy: {{matrix: {{{h}: [{h}]}}}}\n"
                    f"    outputs: {{{h}: {h}}}\n    steps: [{{uses: {h}, with: {{{h}: {h}}}}}]\n"
                    f"  second:\n    needs: first\n    uses: {h}\n    with: {{{h}: {h}}}\n"
                    f"    secrets: {{{h}: {h}}}\n"
                ),
            }
        )

    def test_no_page_gains_an_element_from_repository_text(self):
        site = self.site()

        for path in iter_html(site):
            page = read_page(site, str(path.relative_to(site)))
            self.assertEqual([e for e in page.elements if e.attrs.get("id") == "pwned"], [], path)
            self.assertEqual([e for e in page.elements if e.tag == "img"], [], path)
            self.assertEqual([e for e in page.elements if "onerror" in e.attrs], [], path)

    def test_the_graph_data_cannot_close_its_script_element(self):
        site = self.site()

        text = (site / "workflows" / "w.html").read_text(encoding="utf-8")

        self.assertEqual(text.count("</script>"), text.count("<script"))

    def test_every_page_still_loads_exactly_the_one_site_script(self):
        site = self.site()

        for path in iter_html(site):
            page = read_page(site, str(path.relative_to(site)))
            self.assertEqual(
                len([e for e in page.elements if e.tag == "script" and "src" in e.attrs]), 1, path
            )


class UrlTests(SiteCase):
    def hostile_urls(self) -> Path:
        return self.build(
            {
                "actions/javascript:alert(1)/action.yml": (
                    "name: a\nruns: {using: composite, steps: [{uses: 'javascript:alert(1)'},"
                    " {uses: 'data:text/html,x'}, {uses: ' javascript:a/b'}]}\n"
                ),
                ".github/workflows/javascript:x.yml": (
                    "name: w\non: push\njobs:\n  j: {uses: 'javascript:alert(1)'}\n"
                ),
                "action.yml": "name: r\nruns: {using: composite, steps: []}\n",
            }
        )

    def test_a_link_from_repository_text_is_never_a_script_url(self):
        site = self.hostile_urls()

        for path in iter_html(site):
            for href in read_page(site, str(path.relative_to(site))).hrefs():
                self.assertNotRegex(href.strip().lower(), r"^(javascript|data|vbscript):", href)

    def test_a_link_is_relative_an_anchor_or_a_github_url(self):
        site = self.hostile_urls()

        for path in iter_html(site):
            for href in read_page(site, str(path.relative_to(site))).hrefs():
                relative = not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", href)
                self.assertTrue(relative or href.startswith("https://github.com/"), href)

    def test_a_page_named_like_a_scheme_is_reached_through_an_encoded_link(self):
        site = self.hostile_urls()

        hrefs = read_page(site, "index.html").hrefs()

        self.assertIn("workflows/javascript%3Ax.html", hrefs)
        self.assertEqual(broken_links(site), [])


class MarkupTests(SiteCase):
    def test_every_page_of_the_sample_repository_is_well_formed(self):
        site = self.build(FULL_FILES)

        for path in iter_html(site):
            self.assertEqual(html_problems(path.read_text(encoding="utf-8")), [], path.name)

    def test_every_page_of_the_fixture_repository_is_well_formed(self):
        with tempfile.TemporaryDirectory() as tmp:
            build_site(read_repository(FIXTURE, "fixture/repo"), Path(tmp))

            for path in iter_html(Path(tmp)):
                self.assertEqual(html_problems(path.read_text(encoding="utf-8")), [], path.name)

    def test_pages_with_hostile_text_stay_well_formed_in_every_mode(self):
        site = EscapingTests.hostile_site(self)
        embedded = self.build_model(self.read(FULL_FILES, repository="acme/tools"), embed=True)

        for folder in (site, embedded):
            for path in iter_html(folder):
                self.assertEqual(html_problems(path.read_text(encoding="utf-8")), [], path.name)


class TemplateLeftoverTests(SiteCase):
    def test_no_template_syntax_is_left_in_the_output(self):
        site = self.build(FULL_FILES)

        for path in iter_html(site):
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"\{%|%\}|(?<!\$)\{\{|(?<! )\}\}(?! \})", path.name)

    def test_workflow_expressions_from_the_repository_survive_as_text(self):
        site = self.build(FULL_FILES)

        self.assertIn("${{ steps.t.outputs.result }}", read_page(site, "workflows/ci.html").text())


class EmbedTests(SiteCase):
    def test_embed_pages_have_no_sidebar_and_no_theme_toggle(self):
        site = self.build(FULL_FILES, embed=True)

        for path in iter_html(site):
            page = read_page(site, str(path.relative_to(site)))
            self.assertEqual(page.find("nav", cls="sidebar"), [], path.name)
            self.assertEqual(page.find("button", cls="theme-btn"), [], path.name)

    def test_embed_pages_keep_the_content_and_the_outline(self):
        site = self.build(FULL_FILES, embed=True)

        page = read_page(site, "workflows/ci.html")

        self.assertIn("Graph", page.section_titles())
        self.assertEqual(len(page.find("nav", cls="toc")), 2)

    def test_embed_pages_still_link_to_each_other_with_relative_links(self):
        site = self.build(FULL_FILES, embed=True)

        self.assertEqual(broken_links(site), [])

    def test_normal_pages_have_a_sidebar_and_a_theme_toggle(self):
        site = self.build(FULL_FILES)

        page = read_page(site, "workflows/ci.html")

        self.assertEqual(len(page.find("nav", cls="sidebar")), 1)
        self.assertEqual(len(page.find("button", cls="theme-btn")), 1)


class BaseUrlTests(SiteCase):
    def test_a_base_url_prefixes_internal_links_and_assets(self):
        site = self.build(FULL_FILES, base_url="https://host.test/docs")

        hrefs = read_page(site, "actions/git/tag.html").hrefs()

        self.assertIn("https://host.test/docs/assets/site.css", hrefs)
        self.assertIn("https://host.test/docs/actions/build.html", hrefs)
        self.assertIn("https://host.test/docs/assets/favicon.svg", hrefs)

    def test_a_nested_page_links_the_icon_relatively_with_or_without_the_sidebar(self):
        for embed in (False, True):
            with self.subTest(embed=embed):
                site = self.build(FULL_FILES, embed=embed)

                icon = read_page(site, "actions/git/tag.html").find("link", rel="icon")[0]

                self.assertEqual(icon.attrs["href"], "../../assets/favicon.svg")

    def test_the_links_of_a_graph_keep_whatever_base_url_the_operator_gave(self):
        for base in ("//host.test/docs", "file:///srv/site docs", "https://host.test/my docs"):
            with self.subTest(base=base):
                site = self.build(FULL_FILES, base_url=base)

                page = read_page(site, "workflows/ci.html")
                links = [
                    a.attrs["href"]
                    for cls in ("yf-head", "yf-label")
                    for a in page.find("a", cls=cls)
                ]

                self.assertTrue(links)
                for href in links:
                    self.assertTrue(href.startswith((f"{base}/", "https://github.com/")), href)
                self.assertTrue([href for href in links if href.startswith(f"{base}/")])


class GraphOrderTests(SiteCase):
    def test_the_graph_lists_what_a_job_passes_on_in_the_order_of_the_markdown_copy(self):
        download = "- {uses: actions/download-artifact@v4, with: {name: pack}}"
        workflow = (
            "on: push\njobs:\n"
            "  build:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - {uses: actions/upload-artifact@v4, with: {name: pack, path: o}}\n"
            "  b:\n    needs: build\n    runs-on: ubuntu-latest\n    steps: []\n"
            f"  c:\n    needs: b\n    runs-on: ubuntu-latest\n    steps:\n      {download}\n"
            f"  d:\n    needs: build\n    runs-on: ubuntu-latest\n    steps:\n      {download}\n"
        )
        site = self.build({".github/workflows/w.yml": workflow})

        page = read_page(site, "workflows/w.html")
        passes = [e.text.strip() for e in page.find("span", cls="yf-who")]

        self.assertEqual([p for p in passes if p.startswith("to ")], ["to c", "to d"])

    def test_a_job_id_github_refuses_still_gets_a_drawing(self):
        workflow = "on: push\njobs:\n  a.b: {runs-on: x, steps: [{run: y}]}\n  a_b: {runs-on: x, steps: []}\n"
        site = self.build({".github/workflows/w.yml": workflow})

        heads = read_page(site, "workflows/w.html").find("button", cls="yf-head")

        self.assertEqual(len({h.attrs["aria-controls"] for h in heads}), 2)


class StyleTests(SiteCase):
    def test_the_default_style_loads_only_the_site_sheet(self):
        site = self.build(FULL_FILES)

        sheets = [h for h in read_page(site, "index.html").hrefs() if h.endswith(".css")]

        self.assertEqual(sheets, ["assets/site.css"])

    def test_a_custom_style_is_copied_and_loaded_after_the_site_sheet(self):
        css = self.root / "mine.css"
        css.parent.mkdir(parents=True, exist_ok=True)
        css.write_text(":root { --accent: red; }", encoding="utf-8")

        site = self.build(FULL_FILES, style=css)

        sheets = [h for h in read_page(site, "index.html").hrefs() if h.endswith(".css")]
        self.assertEqual(sheets, ["assets/site.css", "assets/style.css"])
        self.assertIn("--accent: red", (site / "assets" / "style.css").read_text(encoding="utf-8"))

    def test_the_stylesheet_declares_its_tokens_in_one_root_block(self):
        css = (Path(__file__).parents[2] / "src/actions_atlas/static/site.css").read_text(
            encoding="utf-8"
        )

        self.assertEqual(len(re.findall(r"^:root \{", css, re.M)), 1)
        self.assertIn("--accent:", css.split("/* ---------- 2. Base")[0])


class ExternalResourceTests(SiteCase):
    def test_no_page_loads_anything_from_another_origin(self):
        site = self.build(FULL_FILES)

        for path in iter_html(site):
            page = read_page(site, str(path.relative_to(site)))
            loaded = [
                h
                for h in page.hrefs()
                if h.startswith("http")
                and not any(e.tag == "a" and e.attrs.get("href") == h for e in page.elements)
            ]
            self.assertEqual(loaded, [], path.name)


if __name__ == "__main__":
    unittest.main()
