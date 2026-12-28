import tempfile
from pathlib import Path

from actions_atlas._rules import HostConfig
from actions_atlas.render import OptionsError, SiteOptions, build_site
from actions_atlas.render._host import HostPage, PageContent
from render.support import FULL_FILES, SiteCase, broken_links, html_problems, read_page

HEAD = """<!DOCTYPE html>
<html lang="en" data-content_root="../">
<head>
<meta charset="utf-8">
<title>Atlas &mdash; Acme docs</title>
<meta name="description" content="Empty page">
<link rel="canonical" href="https://acme.test/docs/atlas/">
<link rel="alternate" type="text/markdown" href="index.md">
<link rel="stylesheet" href="../static/theme.css?v=1" media="screen">
<link rel="stylesheet" href="https://cdn.test/a.css">
<script id="__config" type="application/json">{"base":"..","search":"../static/s.js"}</script>
<style>body { background: url('../static/bg.png') }</style>
</head>
"""
BODY = """<body>
<nav><ul>
<li class="nav-l1"><a class="link" href="../index.html">Home</a></li>
<li class="nav-l1 is-current"><a class="link active" href="#">Atlas</a></li>
</ul></nav>
<img src="../static/logo.png" srcset="../static/a.png 1x, ../static/b.png 2x" alt="">
<div style="background:url(../static/bg.png)">&copy; 2026 <a href="/root">r</a> <a href="#top">t</a></div>
<!-- actions-atlas:content -->
</body>
</html>
"""
HOST = HEAD + BODY


class HostCase(SiteCase):
    def setUp(self):
        super().setUp()
        self.model = self.read(FULL_FILES, repository="acme/tools")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.web = Path(tmp.name).resolve()
        self.out = self.web / "atlas"
        self.page = self.out / "index.html"

    def host(self, text: str = HOST) -> None:
        self.page.parent.mkdir(parents=True, exist_ok=True)
        self.page.write_bytes(text.encode("utf-8"))

    def render(self, output: Path | None = None, **options) -> list[str]:
        self.notes: list[str] = []
        return build_site(
            self.model,
            output or self.out,
            SiteOptions(host_page=self.page, **options),
            source_root=self.root,
            notes=self.notes,
        )

    def read_text(self, path: str) -> str:
        return (self.out / path).read_bytes().decode("utf-8")


class HostPageTests(HostCase):
    def test_every_page_is_the_host_page_with_the_content_in_it(self):
        self.host()

        written = self.render()

        for path in written:
            html = self.read_text(path)
            self.assertIn("<nav><ul>", html)
            self.assertIn('<div class="actions-atlas" data-atlas>', html)
            self.assertNotIn("actions-atlas:content", html)
            self.assertEqual(html_problems(html), [], path)

    def test_the_sidebar_and_the_theme_toggle_are_left_out(self):
        self.host()

        self.render()

        page = read_page(self.out, "actions/build.html")
        self.assertEqual(page.find(cls="sidebar"), [])
        self.assertEqual(page.find(cls="theme-btn"), [])

    def test_relative_urls_are_rewritten_for_the_folder_of_each_page(self):
        self.host()

        self.render()

        html = self.read_text("actions/git/tag.html")
        for expected in (
            'data-content_root="../../../"',
            'href="../../../index.html"',
            'src="../../../static/logo.png"',
            'srcset="../../../static/a.png 1x, ../../../static/b.png 2x"',
            "url(../../../static/bg.png)",
            "url('../../../static/bg.png')",
            '{"base":"../../..","search":"../../../static/s.js"}',
        ):
            self.assertIn(expected, html)

    def test_other_bytes_stay_as_they_were(self):
        self.host(HOST.replace("\n", "\r\n"))

        self.render()

        html = self.read_text("index.html")
        for line in (
            '<a href="/root">r</a> <a href="#top">t</a></div>\r\n',
            "&copy; 2026",
            '<meta charset="utf-8">\r\n',
            '<li class="nav-l1"><a class="link" href="../index.html">Home</a></li>\r\n',
        ):
            self.assertIn(line, html)

    def test_the_title_and_the_metadata_describe_the_page(self):
        self.host()

        self.render()

        html = self.read_text("actions/build.html")
        self.assertIn("<title>build — Atlas — Acme docs</title>", html)
        self.assertIn('<meta name="description" content="Builds. Use git/tag after it.">', html)
        self.assertIn('href="https://acme.test/docs/atlas/actions/build.html"', html)
        catalog = self.read_text("index.html")
        self.assertIn("<title>Atlas &mdash; Acme docs</title>", catalog)
        self.assertIn('href="https://acme.test/docs/atlas/"', catalog)

    def test_the_sheets_of_the_host_load_in_a_layer(self):
        self.host()

        self.render()

        html = self.read_text("workflows/ci.html")
        self.assertIn(
            '<style media="screen">@import url("../../static/theme.css?v=1") '
            "layer(actions-atlas-host);</style>",
            html,
        )
        self.assertIn('@import url("https://cdn.test/a.css") layer(actions-atlas-host);', html)
        self.assertIn("<style>@layer actions-atlas-host {body { background:", html)
        self.assertIn('<link rel="stylesheet" href="../assets/site.css">\n</head>', html)

    def test_the_old_comment_guards_of_an_inline_sheet_stay_out_of_the_layer(self):
        self.host(
            "<html><head><style><!--\n.nav{padding:33px}\n--></style></head>"
            "<body><!-- actions-atlas:content --></body></html>"
        )

        self.render()

        self.assertIn(
            "<style>@layer actions-atlas-host {\n.nav{padding:33px}\n}</style>",
            self.read_text("workflows/ci.html"),
        )

    def test_the_text_copies_of_the_host_give_way_to_those_of_the_page(self):
        self.host()

        self.render()

        html = self.read_text("actions/build.html")
        self.assertNotIn('href="../index.md"\n', html)
        self.assertIn('<link rel="alternate" type="text/markdown" href="build.md">', html)
        self.assertTrue((self.out / "llms.txt").is_file())

    def test_every_link_of_the_reference_resolves(self):
        self.host()
        (self.web / "static").mkdir()
        for name in ("theme.css", "logo.png"):
            (self.web / "static" / name).write_text("", encoding="utf-8")
        (self.web / "index.html").write_text("<p>home</p>", encoding="utf-8")

        self.render()

        broken = [line for line in broken_links(self.web) if "/root" not in line]
        self.assertEqual([line for line in broken if "#top" not in line], [])

    def test_the_script_and_sheet_are_those_of_a_hosted_page(self):
        self.host()

        self.render()

        self.assertIn("atlasDocument", self.read_text("assets/site.js"))
        css = self.read_text("assets/site.css")
        self.assertIn("all: revert;", css)
        self.assertIn(".actions-atlas .cat-row {", css)
        self.assertNotIn("\nbody {", css)

    def test_a_custom_style_is_scoped_to_the_container(self):
        self.host()
        style = self.web / "theme.css"
        style.write_text(":root { --accent: red; }", encoding="utf-8")

        self.render(style=style)

        self.assertEqual(self.read_text("assets/style.css"), ".actions-atlas { --accent: red; }\n")


class HostRewriteTests(HostCase):
    def page_with(self, head: str = "", body: str = "", output: str = "actions/build.html") -> str:
        """Render a small host page that holds `head` and `body`, for one page of the output."""
        self.host(
            f"<html><head>{head}</head><body>{body}<!-- actions-atlas:content --></body></html>"
        )
        page = HostPage.read(self.page)
        content = PageContent(output, "", "a<b", 'say "x"', "")
        return page.render(content, self.out)

    def test_only_clicked_links_to_the_host_page_lead_to_the_catalog(self):
        self.page = self.web / "index.html"
        self.host(
            '<html data-content_root="./"><head><script id="__config">{"base":"."}</script></head>'
            '<body><a href="./">h</a><a href="index.html">i</a><!-- actions-atlas:content -->'
            "</body></html>"
        )

        self.render(self.web / "ref")

        html = (self.web / "ref" / "actions" / "build.html").read_text(encoding="utf-8")
        for expected in (
            'data-content_root="../../"',
            '{"base":"../.."}',
            '<a href="../">h</a>',
            '<a href="../index.html">i</a>',
        ):
            self.assertIn(expected, html)

    def test_addresses_of_every_form_of_css_are_rewritten(self):
        html = self.page_with(
            '<style>@import url("../x.css");@import url(../y.css) screen;@import "../z.css";'
            'a { b: url("../my img.png") }</style>'
        )

        for expected in (
            '@import url("../../x.css")',
            "@import url(../../y.css) screen",
            '@import "../../z.css"',
            'url("../../my img.png")',
        ):
            self.assertIn(expected, html)

    def test_scripts_of_material_and_mkdocs_learn_the_new_way_to_the_root(self):
        html = self.page_with('<script>s=new URL("..",location);var base_url = "..";</script>')

        self.assertIn('new URL("../..",location);var base_url = "../..";', html)

    def test_text_that_is_no_address_of_the_site_stays_in_a_script(self):
        script = (
            '<script>var o = {"search":"Search docs","base":"USD"};var base_url = "/";</script>'
        )

        html = self.page_with(script)

        self.assertIn(script, html)

    def test_a_malformed_address_stays_as_written(self):
        links = '<a href="http://[abc">a</a><a href="//[x]/y">b</a>'

        html = self.page_with(body=links)

        self.assertIn(links, html)

    def test_other_places_that_hold_addresses_are_rewritten(self):
        html = self.page_with(
            '<meta http-equiv="refresh" content="0; url=../x.html">'
            '<meta property="og:image" content="../a.png">'
            '<link rel="preload" as="image" imagesrcset="../b.png 1x">',
            '<img data-src="../c.png" alt="">',
        )

        for expected in (
            'content="0; url=../../x.html"',
            'content="../../a.png"',
            'imagesrcset="../../b.png 1x"',
            'data-src="../../c.png"',
        ):
            self.assertIn(expected, html)

    def test_a_rewritten_attribute_stays_escaped(self):
        html = self.page_with(body='<a href="../x?a=1&amp;b=&quot;">x</a>')

        self.assertIn('href="../../x?a=1&amp;b=&quot;"', html)

    def test_the_name_of_the_page_is_escaped_in_the_title(self):
        html = self.page_with("<title>Docs</title>")

        self.assertIn("<title>a&lt;b — Docs</title>", html)

    def test_the_title_of_a_drawing_is_left_alone(self):
        html = self.page_with(body="<svg><title>Logo</title></svg>")

        self.assertIn("<title>Logo</title>", html)

    def test_the_part_of_the_title_after_the_heading_names_the_site(self):
        html = self.page_with(
            "<title>CI - CD docs - Acme</title>",
            '<h1>CI - CD docs<a class="headerlink" href="#x">¶</a></h1>',
        )

        self.assertIn("<title>a&lt;b — Acme</title>", html)

    def test_a_title_that_does_not_start_with_the_heading_is_kept_whole(self):
        html = self.page_with("<title>CI - CD docs - Acme</title>", "<h1>Atlas</h1>")

        self.assertIn("<title>a&lt;b — CI - CD docs - Acme</title>", html)

    def test_an_alternate_style_sheet_stays_a_link_and_the_others_are_layered(self):
        alternate = '<link rel="alternate stylesheet" href="https://cdn.test/b.css" title="b">'

        html = self.page_with(alternate + '<link rel="stylesheet" href="a.css">')

        self.assertIn(alternate, html)
        self.assertIn("layer(actions-atlas-host)", html)


class HostLayerTests(HostCase):
    def test_one_sheet_that_cannot_be_layered_leaves_every_sheet_as_it_was(self):
        for sheet in (
            '<link rel="stylesheet" href="https://cdn.test/a.css" integrity="sha384-x">',
            '<link rel="preload" as="style" href="https://cdn.test/a.css" onload="x()">',
            "<style>@import url(https://cdn.test/a.css);</style>",
        ):
            with self.subTest(sheet=sheet):
                head = f'<head><link rel="stylesheet" href="https://cdn.test/b.css">{sheet}'
                self.host(HOST.replace("<head>", head))

                self.render()

                html = self.read_text("actions/build.html")
                self.assertNotIn("actions-atlas-host", html)
                self.assertIn("outside a cascade layer", " ".join(self.notes))

    def test_a_page_replaced_by_the_catalog_is_reported(self):
        self.host()

        self.render()

        self.assertIn("was replaced by the catalog", " ".join(self.notes))

    def test_a_page_that_stays_is_not_reported_as_replaced(self):
        self.host()

        self.render(self.out / "reference")

        self.assertNotIn("replaced", " ".join(self.notes))


class HostMenuTests(HostCase):
    def menu_of(self, nav: str) -> str:
        self.host(f"<html><head></head><body>{nav}<!-- actions-atlas:content --></body></html>")
        self.render()
        return self.read_text("index.html")

    def test_a_list_item_without_its_end_tag_takes_the_groups(self):
        html = self.menu_of('<ul><li><a href="./">Atlas</a><li><a href="b">b</a></ul>')

        self.assertLess(html.index("#c-actions"), html.index('<li><a href="b">'))

    def test_a_link_to_a_part_of_the_page_is_no_menu_entry(self):
        self.menu_of('<ul><li><a href="index.html#intro">Intro</a></li></ul>')

        self.assertIn("no menu added", " ".join(self.notes))

    def test_the_address_of_the_page_wins_over_an_empty_fragment(self):
        other = '<li class="current"><a href="#">Other</a></li>'

        html = self.menu_of(f'<ul>{other}<li></li></ul><ul><li><a href="./">Atlas</a></li></ul>')

        self.assertIn('<a href="./">Atlas</a><ul>', html)

    def test_a_link_that_opens_a_submenu_is_passed_over(self):
        for mark in ('class="dropdown-toggle active"', 'data-bs-toggle="x" class="active"'):
            with self.subTest(mark=mark):
                html = self.menu_of(f'<ul><li><a href="#" {mark}>More</a></li></ul>')

                self.assertNotIn("#c-actions", html.split('class="actions-atlas"')[0])

    def test_the_marker_takes_the_groups(self):
        self.host(HOST.replace("</ul></nav>", "</ul><!-- actions-atlas:menu --></nav>"))

        self.render()

        html = self.read_text("actions/build.html")
        self.assertNotIn("actions-atlas:menu", html)
        self.assertIn('<li class="current"><a href="build.html" aria-current="page">', html)
        self.assertNotIn("no menu added", " ".join(self.notes))

    def test_without_a_marker_the_groups_go_under_the_link_to_the_page(self):
        self.host()

        self.render()

        html = self.read_text("actions/build.html")
        self.assertIn('<a class="link active" href="../index.html">Atlas</a><ul>\n', html)
        self.assertIn('<li class="nav-l2 is-current"><a class="link" href="../index.html#', html)
        self.assertIn(
            '<li class="nav-l3 is-current"><a class="link active" href="build.html" '
            'aria-current="page">build</a></li>',
            html,
        )
        self.assertNotIn("no menu added", " ".join(self.notes))

    def test_the_sidebar_wins_over_a_row_of_tabs(self):
        tabs = '<ul class="tabs"><li><a href="./">Atlas</a></li></ul>'
        self.host(HOST.replace("<body>", f"<body>{tabs}").replace('href="#">', 'href="./">'))

        self.render()

        self.assertIn(f"<body>{tabs}", self.read_text("index.html"))

    def test_configured_templates_are_used(self):
        self.host()

        self.render(host=HostConfig(item='<li class="mine"><a href="{href}">{label}</a></li>'))

        self.assertIn('<li class="mine">', self.read_text("index.html"))

    def test_a_page_without_a_place_for_the_menu_is_reported(self):
        self.host("<html><head></head><body><!-- actions-atlas:content --></body></html>")

        self.render()

        self.assertIn("no menu added", " ".join(self.notes))
        self.assertTrue((self.out / "menu.json").is_file())


class HostOutputTests(HostCase):
    def test_a_rebuild_after_the_site_was_built_again_works(self):
        self.host()
        self.render()
        first = self.tree(self.out)
        self.host()

        self.render()

        self.assertEqual(self.tree(self.out), first)

    def test_a_rebuild_without_building_the_site_again_says_so(self):
        self.host()
        self.render()

        with self.assertRaisesRegex(OptionsError, "build your site again"):
            self.render()

    def test_the_output_may_be_a_folder_below_the_host_page(self):
        self.host()

        self.render(self.out / "reference")

        self.assertEqual(self.page.read_text(encoding="utf-8"), HOST)
        html = (self.out / "reference" / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="../../static/theme.css?v=1"', html.replace('url("', 'href="'))
        self.assertIn('<a class="link active" href="index.html">Atlas</a>', html)

    def test_a_missing_page_is_reported(self):
        with self.assertRaisesRegex(OptionsError, "was not found"):
            self.render()

    def test_a_page_without_the_marker_is_reported(self):
        self.host("<html><body></body></html>")

        with self.assertRaisesRegex(OptionsError, "has no <!-- actions-atlas:content -->"):
            self.render()

    def test_a_marker_given_twice_is_reported(self):
        self.host(HOST.replace("</body>", "<!-- actions-atlas:content --></body>"))

        with self.assertRaisesRegex(OptionsError, "2 times"):
            self.render()

    def test_a_base_element_is_refused(self):
        self.host(HOST.replace("<head>", '<head><base href="/x/">'))

        with self.assertRaisesRegex(OptionsError, "<base href>"):
            self.render()

    def test_an_output_outside_the_site_of_the_host_page_is_refused(self):
        self.host()

        with self.assertRaisesRegex(OptionsError, "is outside"):
            self.render(self.web.parent / f"{self.web.name}-elsewhere")

    def test_a_folder_with_another_file_of_the_site_is_refused(self):
        self.host()
        (self.out / "notes.md").write_text("# host\n", encoding="utf-8")

        with self.assertRaisesRegex(OptionsError, "was not made by actions-atlas"):
            self.render()

        self.assertEqual((self.out / "notes.md").read_text(encoding="utf-8"), "# host\n")
        self.assertEqual(self.page.read_text(encoding="utf-8"), HOST)
