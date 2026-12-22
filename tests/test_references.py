import unittest

from actions_atlas.references import local_path
from helpers import RepoCase, action


def workflow(*job_bodies: str) -> str:
    jobs = "".join(f"  j{i}:\n    runs-on: ubuntu-latest\n{b}" for i, b in enumerate(job_bodies))
    return f"on: push\njobs:\n{jobs}"


def steps(*uses: str) -> str:
    return "    steps:\n" + "".join(f"      - uses: {u}\n" for u in uses)


class LocalPathTests(unittest.TestCase):
    def test_relative_forms(self):
        self.assertEqual(local_path("./actions/x", None), "actions/x")
        self.assertEqual(local_path("./actions/x/", None), "actions/x")
        self.assertEqual(local_path("./.github/actions/x", None), ".github/actions/x")
        self.assertEqual(local_path("./", None), "")
        self.assertEqual(local_path(".", None), "")

    def test_own_repository_forms_ignore_case_and_ref(self):
        self.assertEqual(local_path("Own/Repo/actions/x@v1", "own/repo"), "actions/x")
        self.assertEqual(local_path("own/repo@v1", "own/repo"), "")
        self.assertEqual(local_path("own/repo/a@refs/heads/x", "own/repo"), "a")

    def test_other_repositories_and_unknown_repository_are_not_local(self):
        self.assertIsNone(local_path("other/repo/actions/x@v1", "own/repo"))
        self.assertIsNone(local_path("own/repo/actions/x@v1", None))
        self.assertIsNone(local_path("docker://alpine:3", "own/repo"))
        self.assertIsNone(local_path("actions/checkout@v4", "own/repo"))


class UsedByTests(RepoCase):
    def test_relative_and_owner_repo_references_are_both_local(self):
        model = self.read(
            {
                "actions/a/action.yml": action(),
                "actions/b/action.yml": action(
                    steps="- uses: ./actions/a\n- uses: own/repo/actions/a@v1\n"
                ),
                ".github/workflows/w.yml": workflow(steps("own/repo/actions/b@v2")),
            },
            repository="own/repo",
        )
        self.assertEqual(model.used_by["action:a"], ["action:b"])
        self.assertEqual(model.used_by["action:b"], ["workflow:w"])

    def test_without_a_repository_name_only_relative_references_count(self):
        model = self.read(
            {
                "actions/a/action.yml": action(),
                ".github/workflows/w.yml": workflow(steps("own/repo/actions/a@v1", "./actions/a")),
            }
        )
        self.assertEqual(model.used_by, {"action:a": ["workflow:w"]})

    def test_origin_remote_provides_the_repository_name(self):
        import subprocess

        self.write(
            {
                "actions/a/action.yml": action(),
                ".github/workflows/w.yml": workflow(steps("own/repo/actions/a@v1")),
            }
        )
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "remote", "add", "origin", "git@github.com:own/repo.git"],
            check=True,
        )
        from actions_atlas.reader import read_repository

        model = read_repository(self.root)
        self.assertEqual(model.repository, "own/repo")
        self.assertEqual(model.used_by, {"action:a": ["workflow:w"]})

    def test_job_level_uses_points_at_a_reusable_workflow(self):
        model = self.read(
            {
                ".github/workflows/callee.yml": "on: workflow_call\n",
                ".github/workflows/w.yml": workflow("    uses: ./.github/workflows/callee.yml\n"),
                ".github/workflows/v.yml": workflow(
                    "    uses: own/repo/.github/workflows/callee.yml@main\n"
                ),
            },
            repository="own/repo",
        )
        self.assertEqual(model.used_by, {"workflow:callee": ["workflow:v", "workflow:w"]})

    def test_root_action_and_external_or_missing_targets(self):
        model = self.read(
            {
                "action.yml": action(),
                ".github/workflows/w.yml": workflow(
                    steps("./", "actions/checkout@v4", "./missing", "docker://alpine")
                ),
            }
        )
        self.assertEqual(model.used_by, {"action:.": ["workflow:w"]})

    def test_malformed_steps_do_not_crash(self):
        model = self.read(
            {
                "actions/a/action.yml": action(),
                ".github/workflows/w.yml": "on: push\njobs:\n  a:\n    steps: [1, {uses: 3}]\n  b: 5\n",
            }
        )
        self.assertEqual(model.used_by, {})

    def test_an_action_using_itself_is_not_its_own_user(self):
        model = self.read({"actions/a/action.yml": action(steps="- uses: ./actions/a\n")})
        self.assertEqual(model.used_by, {})


if __name__ == "__main__":
    unittest.main()
