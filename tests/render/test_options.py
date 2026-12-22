import json
import tempfile
import unittest
from pathlib import Path

from actions_atlas.model import Model
from actions_atlas.render import OptionsError, SiteOptions, load_coverage, resolve_ref


def model(version: str | None) -> Model:
    return Model(repository="o/r", version=version, ref=None)


class ResolveRefTests(unittest.TestCase):
    def test_an_explicit_ref_wins(self):
        self.assertEqual(resolve_ref(model("v1.2.3"), SiteOptions(ref="v9")), "v9")

    def test_a_v_prefixed_version_gives_its_major_when_that_tag_exists(self):
        options = SiteOptions(tags=frozenset({"v2", "v2.50.1"}))

        self.assertEqual(resolve_ref(model("v2.50.1"), options), "v2")

    def test_a_v_prefixed_version_without_its_major_tag_is_used_as_it_is(self):
        options = SiteOptions(tags=frozenset({"v2.50.1"}))

        self.assertEqual(resolve_ref(model("v2.50.1"), options), "v2.50.1")

    def test_a_version_without_a_prefix_gives_a_v_major_when_only_that_exists(self):
        options = SiteOptions(tags=frozenset({"3.8.0", "v3"}))

        self.assertEqual(resolve_ref(model("3.8.0"), options), "v3")

    def test_a_v_prefixed_version_gives_an_unprefixed_major_when_only_that_exists(self):
        options = SiteOptions(tags=frozenset({"v2.50.1", "2"}))

        self.assertEqual(resolve_ref(model("v2.50.1"), options), "2")

    def test_the_prefix_of_the_release_tag_wins_when_both_majors_exist(self):
        options = SiteOptions(tags=frozenset({"3", "v3"}))

        self.assertEqual(resolve_ref(model("3.8.0"), options), "3")
        self.assertEqual(resolve_ref(model("v3.8.0"), options), "v3")

    def test_an_unprefixed_version_without_any_major_tag_is_used_as_it_is(self):
        options = SiteOptions(tags=frozenset({"3.8.0", "v4"}))

        self.assertEqual(resolve_ref(model("3.8.0"), options), "3.8.0")

    def test_a_version_is_used_as_it_is_when_the_tags_are_unknown(self):
        self.assertEqual(resolve_ref(model("v2.50.1"), SiteOptions()), "v2.50.1")

    def test_a_version_without_a_prefix_is_used_as_the_tag(self):
        self.assertEqual(resolve_ref(model("1.4.0"), SiteOptions()), "1.4.0")

    def test_without_a_version_the_default_branch_is_used(self):
        self.assertEqual(resolve_ref(model(None), SiteOptions(default_branch="trunk")), "trunk")

    def test_without_anything_the_ref_is_main(self):
        self.assertEqual(resolve_ref(model(None), SiteOptions()), "main")


class LoadCoverageTests(unittest.TestCase):
    def read(self, content: str) -> dict[str, int]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cov.json"
            path.write_text(content, encoding="utf-8")
            return load_coverage(path)

    def test_a_mapping_of_keys_to_percent_is_returned(self):
        self.assertEqual(
            self.read(json.dumps({"build": 90, "git/tag": 0})), {"build": 90, "git/tag": 0}
        )

    def test_a_value_above_100_is_refused(self):
        with self.assertRaises(OptionsError):
            self.read('{"build": 101}')

    def test_a_non_integer_value_is_refused(self):
        with self.assertRaises(OptionsError):
            self.read('{"build": "90"}')

    def test_a_file_that_is_not_an_object_is_refused(self):
        with self.assertRaises(OptionsError):
            self.read("[1]")

    def test_a_missing_file_is_refused(self):
        with self.assertRaises(OptionsError):
            load_coverage(Path("/nonexistent/cov.json"))


if __name__ == "__main__":
    unittest.main()
