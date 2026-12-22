import subprocess
import tempfile
import unittest
from pathlib import Path

from actions_atlas import gitinfo


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
    )


class ParseRemoteTests(unittest.TestCase):
    def test_remote_forms(self):
        for url in (
            "https://github.com/own/repo.git",
            "https://github.com/own/repo",
            "https://user:token@github.com/own/repo.git/",
            "git@github.com:own/repo.git",
            "ssh://git@github.com/own/repo",
        ):
            with self.subTest(url):
                self.assertEqual(gitinfo.parse_remote(url), "own/repo")

    def test_unrecognised_url(self):
        self.assertIsNone(gitinfo.parse_remote("repo"))


class GitFactsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)

    def commit(self, name: str = "f") -> None:
        (self.repo / name).write_text(name, encoding="utf-8")
        git(self.repo, "add", name)
        git(self.repo, "commit", "-q", "-m", name)

    def test_a_folder_that_is_not_a_repository_has_no_facts(self):
        self.assertEqual(
            (
                gitinfo.repository_name(self.repo),
                gitinfo.commit_sha(self.repo),
                gitinfo.latest_version(self.repo),
            ),
            (None, None, None),
        )

    def test_a_repository_without_commits_or_tags(self):
        git(self.repo, "init", "-q")
        self.assertIsNone(gitinfo.commit_sha(self.repo))
        self.assertIsNone(gitinfo.latest_version(self.repo))

    def test_ref_and_the_highest_reachable_version_tag(self):
        git(self.repo, "init", "-q")
        self.commit("a")
        for tag in ("v1.2.0", "1.10.0", "v1.9.9", "v2", "v3.0.0-dev.1", "release"):
            git(self.repo, "tag", tag)
        self.commit("b")
        git(self.repo, "tag", "v9.0.0")
        git(self.repo, "checkout", "-q", "HEAD~1")
        self.assertEqual(gitinfo.latest_version(self.repo), "1.10.0")
        self.assertEqual(len(gitinfo.commit_sha(self.repo) or ""), 40)

    def test_no_version_tag(self):
        git(self.repo, "init", "-q")
        self.commit()
        git(self.repo, "tag", "nightly")
        self.assertIsNone(gitinfo.latest_version(self.repo))

    def test_origin_remote(self):
        git(self.repo, "init", "-q")
        git(self.repo, "remote", "add", "origin", "https://github.com/own/repo.git")
        self.assertEqual(gitinfo.repository_name(self.repo), "own/repo")

    def test_a_missing_git_executable_is_tolerated(self):
        from unittest import mock

        with mock.patch("subprocess.run", side_effect=FileNotFoundError):
            self.assertIsNone(gitinfo.commit_sha(self.repo))


if __name__ == "__main__":
    unittest.main()
