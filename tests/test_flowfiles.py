import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from actions_atlas import _flowfiles
from actions_atlas._flowfiles import (
    WorkflowFile,
    clean_name,
    drop_unchanged,
    file_name,
    read_side,
    within_limits,
    working_files,
)

OK = b"on: push\njobs:\n  a:\n    runs-on: x\n    steps: []\n"


class WorkingFilesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo = self.tmp / "repo"
        self.folder = self.repo / ".github" / "workflows"
        self.folder.mkdir(parents=True)

    def taken(self) -> dict[str, bytes | None]:
        return {file.name: file.content for file in working_files(self.repo)}

    def test_regular_yaml_files_directly_inside_the_folder_are_taken(self):
        (self.folder / "a.yml").write_bytes(OK)
        (self.folder / "b.yaml").write_bytes(OK)
        (self.folder / "c.txt").write_bytes(OK)
        (self.folder / "d.yml").mkdir()
        (self.repo / "e.yml").write_bytes(OK)

        self.assertEqual(self.taken(), {"a.yml": OK, "b.yaml": OK})

    def test_a_symlink_to_a_file_is_not_taken(self):
        target = self.tmp / "secret.yml"
        target.write_bytes(OK)
        (self.folder / "link.yml").symlink_to(target)

        self.assertEqual(self.taken(), {})

    def test_a_symlinked_workflows_folder_gives_nothing(self):
        real = self.tmp / "real"
        real.mkdir()
        (real / "w.yml").write_bytes(OK)
        self.folder.rmdir()
        self.folder.symlink_to(real)

        self.assertEqual(self.taken(), {})

    def test_a_symlinked_github_folder_gives_nothing(self):
        real = self.tmp / "real"
        (real / "workflows").mkdir(parents=True)
        (real / "workflows" / "w.yml").write_bytes(OK)
        self.folder.rmdir()
        self.folder.parent.rmdir()
        (self.repo / ".github").symlink_to(real)

        self.assertEqual(self.taken(), {})

    def test_a_missing_folder_gives_nothing(self):
        self.assertEqual(working_files(self.tmp), [])

    def test_a_file_over_the_cap_is_listed_without_content_like_the_base_side(self):
        (self.folder / "big.yml").write_bytes(b"a" * (_flowfiles.MAX_FILE_BYTES + 1))

        file = working_files(self.repo)[0]

        self.assertIsNone(file.content)
        self.assertIn("larger than", file.reason)

    def test_the_total_cap_applies_in_name_order(self):
        (self.folder / "a.yml").write_bytes(b"1234")
        (self.folder / "b.yml").write_bytes(b"1234")

        with mock.patch.object(_flowfiles, "MAX_TOTAL_BYTES", 7):
            files = {file.name: file for file in working_files(self.repo)}

        self.assertEqual(files["a.yml"].content, b"1234")
        self.assertIsNone(files["b.yml"].content)

    def test_more_files_than_the_cap_are_listed_without_content(self):
        for name in ("a.yml", "b.yml", "c.yml"):
            (self.folder / name).write_bytes(OK)

        with mock.patch.object(_flowfiles, "MAX_FILES", 2):
            files = {file.name: file for file in working_files(self.repo)}

        self.assertEqual(files["b.yml"].content, OK)
        self.assertIsNone(files["c.yml"].content)
        self.assertIn("more than 2", files["c.yml"].reason)

    def test_a_file_that_cannot_be_read_is_listed_with_the_reason(self):
        path = self.folder / "a.yml"
        path.write_bytes(OK)
        path.chmod(0)
        self.addCleanup(path.chmod, 0o644)

        file = working_files(self.repo)[0]

        self.assertIsNone(file.content)
        self.assertIn("unreadable", file.reason)


class WithinLimitsTests(unittest.TestCase):
    def test_files_beyond_the_count_cap_are_refused_in_name_order(self):
        sizes = [(f"w{n:03}.yml", 1) for n in range(_flowfiles.MAX_FILES + 2)]

        refused = within_limits(sizes)

        self.assertEqual(list(refused), ["w500.yml", "w501.yml"])
        self.assertIn("more than 500", refused["w500.yml"])

    def test_the_count_cap_reaches_both_sides_alike(self):
        with mock.patch.object(_flowfiles, "MAX_FILES", 1):
            self.assertEqual(list(within_limits([("a.yml", 1), ("b.yml", 1)])), ["b.yml"])

    def test_a_file_exactly_at_the_cap_is_taken_and_one_byte_more_is_not(self):
        refused = within_limits(
            [("a", _flowfiles.MAX_FILE_BYTES), ("b", _flowfiles.MAX_FILE_BYTES + 1)]
        )

        self.assertEqual(list(refused), ["b"])

    def test_the_total_may_reach_the_cap_exactly(self):
        with mock.patch.object(_flowfiles, "MAX_TOTAL_BYTES", 8):
            self.assertEqual(within_limits([("a", 4), ("b", 4)]), {})
            self.assertEqual(list(within_limits([("a", 4), ("b", 5)])), ["b"])


class CleanNameTests(unittest.TestCase):
    def test_a_surrogate_that_is_not_an_escaped_byte_is_still_printable(self):
        clean_name("a\ud800b.yml").encode("utf-8")

    def test_a_lone_surrogate_becomes_a_replacement_character(self):
        self.assertEqual(clean_name("a\udcffb.yml"), "a\ufffdb.yml")

    def test_a_plain_name_is_unchanged(self):
        self.assertEqual(clean_name("ci.yml"), "ci.yml")


class FileNameTests(unittest.TestCase):
    def test_a_name_gives_the_same_text_from_the_working_tree_and_from_git(self):
        from_working_tree = file_name(os.fsencode(os.fsdecode(b"a\xffb.yml")))

        self.assertEqual(from_working_tree, file_name(b"a\xffb.yml"))
        self.assertEqual(from_working_tree, "a\\xffb.yml")

    def test_names_that_differ_in_any_byte_stay_apart(self):
        raw = [b"\xff.yml", b"\xfe.yml", b"\\xff.yml", "\ufffd.yml".encode()]

        names = {file_name(name) for name in raw}

        self.assertEqual(len(names), len(raw))

    def test_a_utf8_name_is_unchanged(self):
        self.assertEqual(file_name("caf\u00e9.yml".encode()), "caf\u00e9.yml")


class DropUnchangedTests(unittest.TestCase):
    def test_a_broken_file_nobody_touched_is_left_out_and_a_changed_one_stays(self):
        old, new = WorkflowFile("b.yml", b"jobs: [\n"), WorkflowFile("b.yml", b"jobs: {\n")
        same = WorkflowFile("a.yml", b"jobs: [\n")

        self.assertEqual(drop_unchanged([same, old], [same, new]), ([old], [new]))

    def test_a_file_whose_content_is_unknown_is_never_taken_as_unchanged(self):
        large = WorkflowFile("a.yml", None, "larger than 5 bytes")

        self.assertEqual(drop_unchanged([large], [large]), ([large], [large]))


class ReadSideTests(unittest.TestCase):
    def test_workflows_are_keyed_by_the_whole_file_name(self):
        side = read_side([WorkflowFile("ci.yml", OK), WorkflowFile("rel.yaml", OK)])

        self.assertEqual(sorted(side.workflows), ["ci.yml", "rel.yaml"])
        self.assertEqual(side.workflows["ci.yml"].source, ".github/workflows/ci.yml")
        self.assertEqual(side.unreadable, {})

    def test_a_file_that_is_not_valid_yaml_is_unreadable_not_missing(self):
        side = read_side([WorkflowFile("a.yml", b"jobs: [\n")])

        self.assertEqual(side.workflows, {})
        self.assertIn("invalid YAML", side.unreadable["a.yml"])

    def test_a_file_that_is_not_a_mapping_is_unreadable(self):
        side = read_side([WorkflowFile("a.yml", b"- 1\n")])

        self.assertEqual(side.unreadable["a.yml"], "not a YAML mapping")

    def test_a_file_without_content_is_unreadable_with_its_reason(self):
        side = read_side([WorkflowFile("a.yml", None, "larger than 5 bytes")])

        self.assertEqual(side.unreadable, {"a.yml": "larger than 5 bytes"})

    def test_both_spellings_of_a_name_are_two_workflows(self):
        side = read_side([WorkflowFile("a.yaml", OK), WorkflowFile("a.yml", OK)])

        self.assertEqual(sorted(side.workflows), ["a.yaml", "a.yml"])
        self.assertEqual(side.unreadable, {})


if __name__ == "__main__":
    unittest.main()
