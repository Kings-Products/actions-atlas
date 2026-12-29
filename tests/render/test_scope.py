import unittest

from actions_atlas._rules import HostTheme
from actions_atlas.render._scope import scope_css

MARKS = ':is([data-theme="dark"], [data-md-color-scheme="slate"], .dark)'
DARK = f"body:is(html{MARKS} > body, body{MARKS})"


class ScopeCssTests(unittest.TestCase):
    def test_every_selector_is_prefixed_with_the_container(self):
        css = "a, .tag > b::after { color: red; }"

        scoped = scope_css(css)

        self.assertEqual(
            scoped, ".actions-atlas a, .actions-atlas .tag > b::after { color: red; }\n"
        )

    def test_the_document_elements_become_the_container(self):
        css = ":root{--a:1} html { x: 1 } body {y:2} html body .z {z:3} body > p {q:4}"

        scoped = scope_css(css).splitlines()

        self.assertEqual(
            scoped,
            [
                ".actions-atlas {--a:1}",
                ".actions-atlas { x: 1 }",
                ".actions-atlas {y:2}",
                ".actions-atlas .z {z:3}",
                ".actions-atlas > p {q:4}",
            ],
        )

    def test_a_dark_selector_follows_the_marks_of_the_host(self):
        css = '[data-theme="dark"] { --bg: #000; } :root.dark .x { c: d }'

        scoped = scope_css(css)

        self.assertIn(f"{DARK} .actions-atlas {{ --bg: #000; }}", scoped)
        self.assertIn(f"{DARK} .actions-atlas .x {{ c: d }}", scoped)

    def test_a_host_that_follows_the_system_is_dark_when_the_system_is(self):
        scoped = scope_css('[data-theme="dark"] { a: b }')

        self.assertIn(
            '@media (prefers-color-scheme: dark) { body[data-theme="auto"] .actions-atlas { a: b } }',
            scoped,
        )

    def test_a_configured_theme_overrides_the_marks(self):
        css = '[data-theme="dark"] { a: b }'

        self.assertEqual(scope_css(css, HostTheme.DARK), ".actions-atlas { a: b }\n")
        self.assertEqual(scope_css(css, HostTheme.LIGHT), ".actions-atlas:not(*) { a: b }\n")

    def test_rules_inside_media_and_container_queries_are_scoped(self):
        css = "@container site (max-width: 9px) { .a { b: c } @media print { p { d: e } } }"

        scoped = scope_css(css)

        self.assertIn("@container site (max-width: 9px) {", scoped)
        self.assertIn(".actions-atlas .a { b: c }", scoped)
        self.assertIn(".actions-atlas p { d: e }", scoped)

    def test_keyframes_font_faces_and_imports_are_kept(self):
        css = '@import url("x.css"); @keyframes k { from { a: b } } @font-face { font-family: f }'

        scoped = scope_css(css)

        self.assertIn('@import url("x.css");', scoped)
        self.assertIn("@keyframes k { from { a: b } }", scoped)
        self.assertIn("@font-face { font-family: f }", scoped)

    def test_braces_and_commas_inside_strings_comments_and_functions_do_not_split(self):
        css = '/* a, { */ a[title="x,{y"] , b:is(c, d) { content: "}"; }'

        scoped = scope_css(css)

        self.assertEqual(
            scoped, '.actions-atlas a[title="x,{y"], .actions-atlas b:is(c, d) { content: "}"; }\n'
        )

    def test_a_mark_that_must_be_absent_is_absent_from_both_elements(self):
        scoped = scope_css(':root:not([data-theme="light"]) { a: b }')

        self.assertEqual(
            scoped,
            'body:not([data-theme="light"]):is(html:not([data-theme="light"]) > body) '
            ".actions-atlas { a: b }\n",
        )

    def test_another_mark_of_the_document_is_kept_as_a_condition(self):
        scoped = scope_css("body.wide .x { a: b }")

        self.assertEqual(
            scoped, "body:is(html.wide > body, body.wide) .actions-atlas .x { a: b }\n"
        )

    def test_a_list_of_the_document_elements_is_the_container(self):
        for selector in (":is(html, body) .x", ":where(:root) .x"):
            with self.subTest(selector=selector):
                self.assertEqual(scope_css(f"{selector} {{}}"), ".actions-atlas .x {}\n")

    def test_a_root_wrapped_to_weigh_nothing_keeps_its_condition(self):
        scoped = scope_css(':where(:root:not([data-theme="light"])) { x: 1 }')

        mark = ':not([data-theme="light"])'
        self.assertEqual(scoped, f"body{mark}:is(html{mark} > body) .actions-atlas {{ x: 1 }}\n")

    def test_an_escaped_class_name_is_not_a_theme_mark(self):
        self.assertEqual(scope_css(".dark\\:x {}"), ".actions-atlas .dark\\:x {}\n")

    def test_a_semicolon_in_an_address_without_quotes_does_not_end_a_statement(self):
        css = "@import url(https://fonts.test/css2?w=400;500);"

        self.assertEqual(scope_css(css), f"{css}\n")

    def test_a_selector_that_names_the_container_is_kept(self):
        self.assertEqual(scope_css(".actions-atlas a { b: c }"), ".actions-atlas a { b: c }\n")


if __name__ == "__main__":
    unittest.main()
