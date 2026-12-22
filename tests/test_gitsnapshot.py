import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from actions_atlas import _flowfiles, _gitinfo, _gitsnapshot
from actions_atlas._gitsnapshot import RefError, base_files
from test_gitinfo import git

WORKFLOWS = ".github/workflows"


class BaseFilesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")

    def commit(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "c")

    def names(self, ref: str = "HEAD") -> dict[str, bytes | None]:
        return {file.name: file.content for file in base_files(self.repo, ref)}

    def test_only_yaml_files_directly_inside_the_workflows_folder_are_taken(self):
        self.commit(
            {
                f"{WORKFLOWS}/a.yml": "on: push\n",
                f"{WORKFLOWS}/b.yaml": "x: 1\n",
                f"{WORKFLOWS}/c.txt": "no",
                f"{WORKFLOWS}/sub/d.yml": "no",
                "action.yml": "no",
                "other/e.yml": "no",
            }
        )

        self.assertEqual(self.names(), {"a.yml": b"on: push\n", "b.yaml": b"x: 1\n"})

    def test_the_files_of_the_ref_are_taken_not_those_of_a_later_commit(self):
        self.commit({f"{WORKFLOWS}/a.yml": "one\n"})
        git(self.repo, "tag", "t")
        self.commit({f"{WORKFLOWS}/a.yml": "two\n", f"{WORKFLOWS}/b.yml": "x\n"})

        self.assertEqual(self.names("t"), {"a.yml": b"one\n"})

    def test_the_same_content_under_two_names_is_read_for_both(self):
        self.commit({f"{WORKFLOWS}/a.yml": "same\n", f"{WORKFLOWS}/b.yml": "same\n"})

        self.assertEqual(self.names(), {"a.yml": b"same\n", "b.yml": b"same\n"})

    def test_a_symlink_is_never_read(self):
        outside = self.tmp / "secret.yml"
        outside.write_text("secret", encoding="utf-8")
        (self.repo / WORKFLOWS).mkdir(parents=True)
        (self.repo / WORKFLOWS / "link.yml").symlink_to(outside)
        self.commit({f"{WORKFLOWS}/a.yml": "x: 1\n"})

        self.assertEqual(self.names(), {"a.yml": b"x: 1\n"})

    def test_a_workflows_folder_reached_through_a_symlink_has_no_files(self):
        (self.repo / "real").mkdir()
        (self.repo / "real" / "w.yml").write_text("x: 1\n", encoding="utf-8")
        (self.repo / ".github").symlink_to("real")
        self.commit({"readme": "x"})

        self.assertEqual(self.names(), {})

    def test_a_repository_without_workflows_gives_no_files(self):
        self.commit({"readme": "x"})

        self.assertEqual(self.names(), {})

    def test_a_file_over_the_size_cap_is_listed_without_content_and_with_the_reason(self):
        self.commit(
            {
                f"{WORKFLOWS}/big.yml": "a" * (_flowfiles.MAX_FILE_BYTES + 1),
                f"{WORKFLOWS}/a.yml": "x: 1\n",
            }
        )

        files = {file.name: file for file in base_files(self.repo, "HEAD")}

        self.assertIsNone(files["big.yml"].content)
        self.assertIn("larger than", files["big.yml"].reason)
        self.assertEqual(files["a.yml"].content, b"x: 1\n")

    def test_the_files_together_are_capped_in_name_order(self):
        self.commit({f"{WORKFLOWS}/a.yml": "1234", f"{WORKFLOWS}/b.yml": "1234"})

        with mock.patch.object(_flowfiles, "MAX_TOTAL_BYTES", 7):
            files = {file.name: file for file in base_files(self.repo, "HEAD")}

        self.assertEqual(files["a.yml"].content, b"1234")
        self.assertIsNone(files["b.yml"].content)
        self.assertIn("together exceed", files["b.yml"].reason)

    def test_a_name_that_is_not_utf8_is_made_printable(self):
        self.commit({f"{WORKFLOWS}/a.yml": "x: 1\n"})
        blob = git_out(self.repo, "rev-parse", "HEAD:.github/workflows/a.yml")
        subprocess.run(
            [
                "git",
                "-C",
                str(self.repo),
                "update-index",
                "--add",
                "--cacheinfo",
                b"100644," + blob.encode() + b",.github/workflows/\xff.yml",
            ],
            check=True,
            capture_output=True,
        )
        git(self.repo, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "odd")

        names = list(self.names())

        self.assertIn("\\xff.yml", names)
        for name in names:
            name.encode("utf-8")

    def add_names(self, *raw_names: bytes) -> None:
        """Commit a blob under names the file system of this machine may refuse."""
        self.commit({f"{WORKFLOWS}/a.yml": "x: 1\n"})
        blob = git_out(self.repo, "rev-parse", f"HEAD:{WORKFLOWS}/a.yml").encode()
        for name in raw_names:
            entry = b"100644," + blob + b"," + WORKFLOWS.encode() + b"/" + name
            git(self.repo, "update-index", "--add", "--cacheinfo", entry)
        git(self.repo, "commit", "-q", "-m", "odd")

    def test_names_that_differ_only_in_bytes_that_are_not_utf8_stay_apart(self):
        self.add_names(b"\xfe.yml", b"\xff.yml")

        names = sorted(self.names())

        self.assertEqual(names, ["\\xfe.yml", "\\xff.yml", "a.yml"])

    def test_names_are_read_as_utf8_whatever_the_file_system_encoding_is(self):
        self.add_names("\u00e9.yml".encode())

        with mock.patch.object(os, "fsdecode", lambda raw: raw.decode("cp1252")):
            names = sorted(self.names())

        self.assertEqual(names, ["a.yml", "\u00e9.yml"])

    def test_nothing_from_the_repository_runs(self):
        marker = self.tmp / "ran"
        hook = self.repo / ".git" / "hooks" / "post-checkout"
        hook.write_text(f"#!/bin/sh\ntouch {marker}\n", encoding="utf-8")
        hook.chmod(0o755)
        self.commit({f"{WORKFLOWS}/a.yml": "x: 1\n"})
        git(self.repo, "config", "core.fsmonitor", f"touch {marker}")

        base_files(self.repo, "HEAD")

        self.assertFalse(marker.exists())

    def test_an_unknown_ref_is_an_error(self):
        self.commit({f"{WORKFLOWS}/a.yml": "x: 1\n"})

        with self.assertRaisesRegex(RefError, "unknown git ref 'nope'"):
            base_files(self.repo, "nope")

    def test_a_ref_that_looks_like_an_option_is_refused(self):
        self.commit({f"{WORKFLOWS}/a.yml": "x: 1\n"})

        with self.assertRaisesRegex(RefError, "unknown git ref"):
            base_files(self.repo, "--output=/tmp/x")

    def test_a_folder_that_is_not_a_repository_root_is_an_error(self):
        plain = self.tmp / "plain"
        plain.mkdir()

        with self.assertRaisesRegex(RefError, "not the root of a git repository"):
            base_files(plain, "HEAD")

    def failing(self, command: str):
        real = _gitinfo.git_bytes

        def run(repo, *args, **kwargs):
            return None if args[0] == command else real(repo, *args, **kwargs)

        return mock.patch.object(_gitinfo, "git_bytes", run)

    def test_a_cat_file_that_fails_is_an_error_not_an_empty_version(self):
        self.commit({f"{WORKFLOWS}/a.yml": "x: 1\n"})

        with self.failing("cat-file"), self.assertRaisesRegex(RefError, "cat-file failed"):
            base_files(self.repo, "HEAD")

    def test_a_listing_that_fails_is_an_error(self):
        self.commit({f"{WORKFLOWS}/a.yml": "x: 1\n"})

        with self.failing("ls-tree"), self.assertRaisesRegex(RefError, "cannot read the files"):
            base_files(self.repo, "HEAD")

    def test_a_blob_that_is_missing_is_an_error_not_a_removed_workflow(self):
        self.commit({f"{WORKFLOWS}/a.yml": "unique content\n"})
        oid = git_out(self.repo, "rev-parse", "HEAD:.github/workflows/a.yml")
        (self.repo / ".git" / "objects" / oid[:2] / oid[2:]).chmod(0o644)
        (self.repo / ".git" / "objects" / oid[:2] / oid[2:]).unlink()

        with self.assertRaisesRegex(RefError, "object is missing"):
            base_files(self.repo, "HEAD")


def git_out(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


class ModuleTests(unittest.TestCase):
    def test_the_module_writes_nothing_to_disk(self):
        source = Path(_gitsnapshot.__file__).read_text(encoding="utf-8")

        self.assertNotIn("write_bytes", source)
        self.assertNotIn("mkdir", source)


if __name__ == "__main__":
    unittest.main()
