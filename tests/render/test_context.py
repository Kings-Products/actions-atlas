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

    def test_there_is_no_url_when_the_remote_is_not_on_github(self):
        ctx = self.context({}, source_links=False)

        self.assertIsNone(ctx.source_url("a/b.yml"))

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


class ReplacementTests(SiteCase):
    def replacement(self, description: str, extra: dict[str, str] | None = None):
        files = {
            "actions/old/action.yml": f"name: o\ndescription: {description}\n"
            "runs: {using: composite, steps: []}\n",
            "actions/new/action.yml": "name: n\nruns: {using: composite, steps: []}\n",
            "actions/other/action.yml": "name: n\nruns: {using: composite, steps: []}\n",
            **(extra or {}),
        }
        ctx = self.context(files)
        return ctx.replacement_of("old")

    def test_a_code_span_with_a_known_key_is_the_replacement(self):
        self.assertEqual(self.replacement("'Deprecated, use `new` instead.'"), "new")

    def test_in_favour_of_followed_by_a_code_span_is_the_replacement(self):
        self.assertEqual(self.replacement("'Deprecated in favour of `other`.'"), "other")
        self.assertEqual(self.replacement("'Deprecated in favor of other.'"), "other")

    def test_the_article_and_a_trailing_word_do_not_hide_the_replacement(self):
        self.assertEqual(self.replacement("'Deprecated, use the `new` action instead.'"), "new")
        self.assertEqual(self.replacement("'Deprecated: use the other action.'"), "other")

    def test_migrate_to_and_switch_to_name_a_replacement(self):
        self.assertEqual(self.replacement("'Deprecated: migrate to `new`.'"), "new")
        self.assertEqual(self.replacement("'Deprecated, switch to other'"), "other")

    def test_a_curly_apostrophe_negates_like_a_straight_one(self):
        self.assertIsNone(self.replacement('"Deprecated: don\u2019t use `new`."'))

    def test_no_longer_use_is_not_a_replacement(self):
        self.assertIsNone(self.replacement("'Deprecated: we no longer use `new` here.'"))

    def test_a_code_span_without_a_phrase_before_it_is_not_a_replacement(self):
        self.assertIsNone(self.replacement("'Deprecated. See `new`.'"))

    def test_a_negated_code_span_is_not_a_replacement(self):
        self.assertIsNone(self.replacement("'Deprecated: do not use `new`, never use `other`.'"))
        self.assertIsNone(self.replacement('"Deprecated: don\'t use `new`."'))

    def test_use_followed_by_a_known_key_is_the_replacement(self):
        self.assertEqual(self.replacement("'Deprecated, use new instead'"), "new")

    def test_replaced_by_followed_by_a_known_key_is_the_replacement(self):
        self.assertEqual(self.replacement("'Deprecated: replaced by other.'"), "other")

    def test_a_key_that_only_appears_in_the_text_is_not_a_replacement(self):
        self.assertIsNone(self.replacement("'Deprecated. It used to wrap new for the other team.'"))

    def test_a_negated_use_is_not_a_replacement(self):
        self.assertIsNone(self.replacement("'Deprecated: do not use new here'"))

    def test_the_root_action_is_never_the_replacement(self):
        root = {"action.yml": "name: r\nruns: {using: composite, steps: []}\n"}

        self.assertIsNone(self.replacement("'Deprecated. Gone.'", root))

    def test_a_code_span_with_an_unknown_name_is_not_a_replacement(self):
        self.assertIsNone(self.replacement("'Deprecated, use `ghost`.'"))
