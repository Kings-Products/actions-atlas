import unittest

from render.support import SiteCase

ACTION = "name: a\nruns: {using: composite, steps: []}\n"


class SourceUrlTests(SiteCase):
    def test_the_url_points_at_the_file_on_the_ref(self):
        ctx = self.context({"a/action.yml": ACTION}, ref="v2")

        self.assertEqual(
            ctx.source_url("a/action.yml"), "https://github.com/acme/tools/blob/v2/a/action.yml"
        )

    def test_characters_of_a_path_that_would_end_the_url_early_are_encoded(self):
        ctx = self.context({"a/action.yml": ACTION}, ref="v2")

        url = ctx.source_url("odd #1/a?b/action.yml")

        self.assertEqual(url, "https://github.com/acme/tools/blob/v2/odd%20%231/a%3Fb/action.yml")

    def test_a_ref_with_a_slash_keeps_its_slash(self):
        ctx = self.context({"a/action.yml": ACTION}, ref="release/1.x")

        self.assertIn("/blob/release/1.x/", ctx.source_url("a/action.yml"))

    def test_there_is_no_url_when_the_repository_is_unknown(self):
        ctx = self.context({"a/action.yml": ACTION}, repository=None)

        self.assertIsNone(ctx.source_url("a/action.yml"))


class ResolveUsesTests(SiteCase):
    def test_an_external_reference_becomes_the_github_url_of_its_repository(self):
        ctx = self.context({"a/action.yml": ACTION})

        found = ctx.resolve_uses("actions/checkout@v4")

        self.assertEqual(
            (found.kind, found.target), ("external", "https://github.com/actions/checkout")
        )

    def test_a_scheme_in_the_value_never_becomes_a_url(self):
        ctx = self.context({"a/action.yml": ACTION})

        for uses in ("javascript:alert(1)", "data:text/html,x", "docker://x/y", "javascript:a/b"):
            target = ctx.resolve_uses(uses).target
            self.assertTrue(target is None or target.startswith("https://github.com/"), uses)

    def test_a_value_that_is_not_text_is_not_a_reference(self):
        ctx = self.context({"a/action.yml": ACTION})

        self.assertIsNone(ctx.resolve_uses(["x/y"]).target)


if __name__ == "__main__":
    unittest.main()
