import tempfile
import unittest
from pathlib import Path

from actions_atlas._gitsnapshot import MAX_FILE_BYTES, RefError, snapshot
from actions_atlas._gitsnapshot import _is_safe as is_safe
from test_gitinfo import git


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name, "repo")
        self.out = Path(tmp.name, "out")
        self.repo.mkdir()
        self.out.mkdir()
        git(self.repo, "init", "-q", "-b", "main")

    def commit(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "c")

    def written(self) -> list[str]:
        return sorted(
            p.relative_to(self.out).as_posix() for p in self.out.rglob("*") if p.is_file()
        )

    def test_yaml_files_of_the_ref_are_written_and_other_files_are_not(self):
        self.commit(
            {".github/workflows/a.yml": "on: push\n", "action.yaml": "x: 1\n", "src/x.py": "1"}
        )
        git(self.repo, "tag", "t")
        self.commit({".github/workflows/b.yml": "on: push\n"})

        snapshot(self.repo, "t", self.out)

        self.assertEqual(self.written(), [".github/workflows/a.yml", "action.yaml"])
        self.assertEqual((self.out / "action.yaml").read_text(), "x: 1\n")

    def test_the_same_content_under_two_paths_is_written_twice(self):
        self.commit({"a.yml": "same\n", "b.yml": "same\n"})

        snapshot(self.repo, "HEAD", self.out)

        self.assertEqual(self.written(), ["a.yml", "b.yml"])

    def test_a_symlink_is_never_written(self):
        outside = self.repo.parent / "secret.yml"
        outside.write_text("secret", encoding="utf-8")
        (self.repo / "link.yml").symlink_to(outside)
        self.commit({"a.yml": "x: 1\n"})

        snapshot(self.repo, "HEAD", self.out)

        self.assertEqual(self.written(), ["a.yml"])

    def test_a_large_file_is_skipped(self):
        self.commit({"big.yml": "a" * (MAX_FILE_BYTES + 1), "a.yml": "x: 1\n"})

        snapshot(self.repo, "HEAD", self.out)

        self.assertEqual(self.written(), ["a.yml"])

    def test_paths_that_could_leave_the_folder_are_unsafe(self):
        for path in (
            "../a.yml",
            "a/../../b.yml",
            "/abs.yml",
            ".git/hooks/x.yml",
            "a/.GIT/x.yml",
            "a\\b.yml",
        ):
            with self.subTest(path):
                self.assertFalse(is_safe(path))

    def test_ordinary_paths_are_safe(self):
        self.assertTrue(is_safe(".github/workflows/a.yml"))

    def test_nothing_from_the_repository_runs(self):
        marker = self.repo.parent / "ran"
        hook = self.repo / ".git" / "hooks" / "post-checkout"
        hook.write_text(f"#!/bin/sh\ntouch {marker}\n", encoding="utf-8")
        hook.chmod(0o755)
        self.commit({"a.yml": "x: 1\n"})
        git(self.repo, "config", "core.fsmonitor", f"touch {marker}")

        snapshot(self.repo, "HEAD", self.out)

        self.assertFalse(marker.exists())

    def test_an_unknown_ref_is_an_error(self):
        self.commit({"a.yml": "x: 1\n"})

        with self.assertRaisesRegex(RefError, "unknown git ref 'nope'"):
            snapshot(self.repo, "nope", self.out)

    def test_a_ref_that_looks_like_an_option_is_refused(self):
        self.commit({"a.yml": "x: 1\n"})

        with self.assertRaisesRegex(RefError, "unknown git ref"):
            snapshot(self.repo, "--output=/tmp/x", self.out)

    def test_a_folder_that_is_not_a_repository_root_is_an_error(self):
        plain = self.repo.parent / "plain"
        plain.mkdir()

        with self.assertRaisesRegex(RefError, "not the root of a git repository"):
            snapshot(plain, "HEAD", self.out)


if __name__ == "__main__":
    unittest.main()
