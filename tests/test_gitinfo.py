import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from actions_atlas import _gitinfo as gitinfo


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
    )


class ParseRemoteHostTests(unittest.TestCase):
    def test_the_host_is_found_in_https_ssh_and_scp_remotes(self):
        for url, host in (
            ("https://GitHub.com/own/repo.git", "github.com"),
            ("https://user:token@git.example.org/own/repo", "git.example.org"),
            ("git@gitlab.com:own/repo.git", "gitlab.com"),
            ("ssh://git@host.test:2222/own/repo", "host.test"),
        ):
            with self.subTest(url):
                self.assertEqual(gitinfo.parse_remote_host(url), host)


class ParseRemoteTests(unittest.TestCase):
    def test_https_ssh_and_scp_remotes_give_owner_and_name(self):
        for url in (
            "https://github.com/own/repo.git",
            "https://github.com/own/repo",
            "https://user:token@github.com/own/repo.git/",
            "git@github.com:own/repo.git",
            "ssh://git@github.com/own/repo",
        ):
            with self.subTest(url):
                self.assertEqual(gitinfo.parse_remote(url), "own/repo")

    def test_an_unrecognised_url_gives_none(self):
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
        facts = (
            gitinfo.repository_name(self.repo),
            gitinfo.commit_sha(self.repo),
            gitinfo.latest_version(self.repo),
        )

        self.assertEqual(facts, (None, None, None))

    def test_a_folder_inside_a_repository_has_no_facts(self):
        git(self.repo, "init", "-q")
        self.commit()
        git(self.repo, "tag", "1.0.0")
        git(self.repo, "remote", "add", "origin", "https://github.com/own/repo.git")
        inner = self.repo / "inner"
        inner.mkdir()

        facts = (
            gitinfo.repository_name(inner),
            gitinfo.commit_sha(inner),
            gitinfo.latest_version(inner),
        )

        self.assertEqual(facts, (None, None, None))

    def test_a_repository_reached_through_a_symlink_still_has_its_facts(self):
        git(self.repo, "init", "-q")
        self.commit()
        link = self.repo.parent / f"{self.repo.name}-link"
        link.symlink_to(self.repo)
        self.addCleanup(link.unlink)

        self.assertEqual(len(gitinfo.commit_sha(link) or ""), 40)

    def test_the_default_branch_comes_from_the_origin_head(self):
        git(self.repo, "init", "-q")
        self.commit()
        git(self.repo, "update-ref", "refs/remotes/origin/trunk", "HEAD")
        git(self.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")

        self.assertEqual(gitinfo.default_branch(self.repo), "trunk")

    def test_a_folder_inside_a_repository_has_no_default_branch(self):
        git(self.repo, "init", "-q")
        self.commit()
        git(self.repo, "update-ref", "refs/remotes/origin/trunk", "HEAD")
        git(self.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
        inner = self.repo / "inner"
        inner.mkdir()

        self.assertIsNone(gitinfo.default_branch(inner))

    def test_a_repository_without_a_remote_has_no_default_branch(self):
        git(self.repo, "init", "-q")

        self.assertIsNone(gitinfo.default_branch(self.repo))

    def test_a_repository_without_commits_has_no_ref(self):
        git(self.repo, "init", "-q")

        self.assertIsNone(gitinfo.commit_sha(self.repo))

    def test_a_repository_without_tags_has_no_version(self):
        git(self.repo, "init", "-q")

        self.assertIsNone(gitinfo.latest_version(self.repo))

    def test_the_version_is_the_highest_tag_reachable_from_head(self):
        git(self.repo, "init", "-q")
        self.commit("a")
        for tag in ("0.5.0", "v1.2.0", "1.10.0", "v1.9.9", "v2", "v3.0.0-dev.1", "release"):
            git(self.repo, "tag", tag)
        self.commit("b")
        git(self.repo, "tag", "v9.0.0")
        git(self.repo, "checkout", "-q", "HEAD~1")

        self.assertEqual(gitinfo.latest_version(self.repo), "1.10.0")

    def test_the_ref_is_the_full_commit_sha(self):
        git(self.repo, "init", "-q")
        self.commit()

        self.assertEqual(len(gitinfo.commit_sha(self.repo) or ""), 40)

    def test_tags_that_are_not_versions_are_ignored(self):
        git(self.repo, "init", "-q")
        self.commit()
        git(self.repo, "tag", "nightly")

        self.assertIsNone(gitinfo.latest_version(self.repo))

    def test_the_repository_name_comes_from_the_origin_remote(self):
        git(self.repo, "init", "-q")
        git(self.repo, "remote", "add", "origin", "https://github.com/own/repo.git")

        self.assertEqual(gitinfo.repository_name(self.repo), "own/repo")

    def test_every_call_switches_off_the_config_that_can_run_programs(self):
        git(self.repo, "init", "-q")
        calls = []
        real = subprocess.run

        def spy(command, **options):
            calls.append(command)
            return real(command, **options)

        with mock.patch("subprocess.run", side_effect=spy):
            gitinfo.repository_name(self.repo)
            gitinfo.commit_sha(self.repo)
            gitinfo.latest_version(self.repo)
            gitinfo.default_branch(self.repo)
            gitinfo.tag_names(self.repo)
            gitinfo.remote_host(self.repo)

        self.assertEqual(len(calls), 6)
        for command in calls:
            self.assertEqual(command[:2], ["git", "--no-optional-locks"])
            self.assertIn("core.fsmonitor=false", command)
            self.assertIn(f"core.hooksPath={os.devnull}", command)

    def test_a_partial_clone_missing_its_commit_runs_no_program_of_its_config(self):
        git(self.repo, "init", "-q")
        self.commit()
        git(self.repo, "tag", "1.0.0")
        sha = gitinfo.commit_sha(self.repo) or ""
        marker = self.repo / "ran"
        script = self.repo / "ssh.sh"
        script.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n", encoding="utf-8")
        script.chmod(0o755)
        for key, value in (
            ("core.repositoryformatversion", "1"),
            ("extensions.partialClone", "origin"),
            ("remote.origin.promisor", "true"),
            ("remote.origin.url", "ssh://host/repo"),
            ("core.sshCommand", str(script)),
        ):
            git(self.repo, "config", key, value)
        (self.repo / ".git" / "objects" / sha[:2] / sha[2:]).unlink()

        gitinfo.latest_version(self.repo)
        gitinfo.commit_sha(self.repo)
        gitinfo.repository_name(self.repo)

        self.assertFalse(marker.exists())

    def test_the_remote_host_comes_from_the_origin_remote(self):
        git(self.repo, "init", "-q")
        git(self.repo, "remote", "add", "origin", "git@gitlab.example.com:own/repo.git")

        self.assertEqual(gitinfo.remote_host(self.repo), "gitlab.example.com")

    def test_tags_are_listed_by_name(self):
        git(self.repo, "init", "-q")
        self.commit()
        for tag in ("v1", "v1.2.3", "nightly"):
            git(self.repo, "tag", tag)

        self.assertEqual(gitinfo.tag_names(self.repo), {"v1", "v1.2.3", "nightly"})

    def test_a_folder_that_is_not_a_repository_has_no_tags_and_no_host(self):
        self.assertEqual(gitinfo.tag_names(self.repo), frozenset())
        self.assertIsNone(gitinfo.remote_host(self.repo))

    def test_a_missing_git_executable_is_tolerated(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError):
            self.assertIsNone(gitinfo.commit_sha(self.repo))


if __name__ == "__main__":
    unittest.main()


class GitBytesTests(unittest.TestCase):
    def test_a_folder_with_dot_git_is_a_repository_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.assertFalse(gitinfo.is_repository_root(repo))
            git(repo, "init", "-q")

            self.assertTrue(gitinfo.is_repository_root(repo))

    def test_failing_git_gives_none_and_success_gives_raw_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git(repo, "init", "-q")

            self.assertIsNone(gitinfo.git_bytes(repo, "rev-parse", "--verify", "nope"))
            self.assertIsInstance(gitinfo.git_bytes(repo, "status", "--porcelain"), bytes)


class HardenedCallTests(unittest.TestCase):
    def test_every_call_switches_off_programs_hooks_fetches_and_locks(self):
        done = subprocess.CompletedProcess([], 0, stdout=b"x")
        with mock.patch.object(subprocess, "run", return_value=done) as run:
            gitinfo.git_bytes(Path("/repo"), "status", stdin=b"in")

        args, kwargs = run.call_args.args[0], run.call_args.kwargs
        self.assertEqual(args[:2], ["git", "--no-optional-locks"])
        for option in (
            "core.fsmonitor=false",
            f"core.hooksPath={os.devnull}",
            "protocol.allow=never",
        ):
            self.assertIn(option, args)
        self.assertEqual(args[-3:], ["-C", "/repo", "status"])
        self.assertEqual(
            {
                k: kwargs["env"][k]
                for k in ("GIT_NO_LAZY_FETCH", "GIT_ALLOW_PROTOCOL", "GIT_TERMINAL_PROMPT")
            },
            {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "none", "GIT_TERMINAL_PROMPT": "0"},
        )
        self.assertEqual(kwargs["input"], b"in")
        self.assertEqual(kwargs["timeout"], 30)
