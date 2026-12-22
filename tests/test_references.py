import subprocess
import unittest

from actions_atlas import RefKind, read_repository
from actions_atlas._references import Reference, Resolver, iter_uses, local_path
from helpers import RepoCase, action


def workflow(*job_bodies: str) -> str:
    jobs = "".join(f"  j{i}:\n    runs-on: ubuntu-latest\n{b}" for i, b in enumerate(job_bodies))
    return f"on: push\njobs:\n{jobs}"


def steps(*uses: str) -> str:
    return "    steps:\n" + "".join(f"      - uses: {u}\n" for u in uses)


class LocalPathTests(unittest.TestCase):
    def test_a_reference_is_read_back_from_its_text(self):
        for reference in (
            Reference(RefKind.ACTION, "git/publish"),
            Reference(RefKind.WORKFLOW, "a:b"),
        ):
            with self.subTest(reference):
                self.assertEqual(Reference.parse(str(reference)), reference)

    def test_text_with_an_unknown_kind_is_not_a_reference(self):
        with self.assertRaises(ValueError):
            Reference.parse("job:x")

    def test_relative_forms_are_normalised(self):
        self.assertEqual(local_path("./actions/x", None), "actions/x")
        self.assertEqual(local_path("./actions/x/", None), "actions/x")
        self.assertEqual(local_path("./.github/actions/x", None), ".github/actions/x")

    def test_the_repository_root_is_empty(self):
        self.assertEqual(local_path("./", None), "")
        self.assertEqual(local_path(".", None), "")

    def test_own_repository_references_ignore_case_and_ref(self):
        self.assertEqual(local_path("Own/Repo/actions/x@v1", "own/repo"), "actions/x")
        self.assertEqual(local_path("own/repo@v1", "own/repo"), "")
        self.assertEqual(local_path("own/repo/a@refs/heads/x", "own/repo"), "a")

    def test_another_repository_is_not_local(self):
        self.assertIsNone(local_path("other/repo/actions/x@v1", "own/repo"))
        self.assertIsNone(local_path("actions/checkout@v4", "own/repo"))

    def test_an_owner_repository_reference_is_not_local_while_the_repository_is_unknown(self):
        self.assertIsNone(local_path("own/repo/actions/x@v1", None))

    def test_a_docker_image_is_not_local(self):
        self.assertIsNone(local_path("docker://alpine:3", "own/repo"))


class ResolverTests(unittest.TestCase):
    def setUp(self):
        self.resolver = Resolver("own/repo", {"actions/a": "a", "": "."}, {"ci"})

    def test_a_relative_path_resolves_to_the_action_in_that_folder(self):
        self.assertEqual(self.resolver.resolve("./actions/a"), Reference(RefKind.ACTION, "a"))

    def test_the_repository_root_resolves_to_the_root_action(self):
        self.assertEqual(self.resolver.resolve("./"), Reference(RefKind.ACTION, "."))

    def test_an_owner_repository_reference_resolves_like_a_relative_one(self):
        self.assertEqual(
            self.resolver.resolve("own/repo/actions/a@v1"), Reference(RefKind.ACTION, "a")
        )

    def test_a_workflow_file_resolves_to_the_workflow(self):
        found = self.resolver.resolve("./.github/workflows/ci.yml")

        self.assertEqual(found, Reference(RefKind.WORKFLOW, "ci"))

    def test_a_workflow_that_was_not_read_does_not_resolve(self):
        self.assertIsNone(self.resolver.resolve("./.github/workflows/other.yml"))

    def test_an_unknown_folder_does_not_resolve(self):
        self.assertIsNone(self.resolver.resolve("./actions/missing"))

    def test_a_value_that_is_not_text_does_not_resolve(self):
        self.assertIsNone(self.resolver.resolve(3))

    def test_a_reference_is_spelled_with_its_kind_and_key(self):
        self.assertEqual(str(Reference(RefKind.ACTION, "git/publish")), "action:git/publish")


class IterUsesTests(unittest.TestCase):
    def test_a_job_gives_its_own_uses_then_its_steps(self):
        job = {"uses": "./w.yml", "steps": [{"uses": "a"}, {"run": "x"}, {"uses": "b"}]}

        self.assertEqual(list(iter_uses(job)), ["./w.yml", "a", "b"])

    def test_malformed_content_gives_nothing(self):
        self.assertEqual(list(iter_uses(5)), [])
        self.assertEqual(list(iter_uses({"steps": [1, "x"]})), [])


class UsedByTests(RepoCase):
    def test_relative_and_owner_repository_references_are_both_local(self):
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

    def test_the_origin_remote_provides_the_repository_name(self):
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

        model = read_repository(self.root)

        self.assertEqual(model.repository, "own/repo")
        self.assertEqual(model.used_by, {"action:a": ["workflow:w"]})

    def test_a_job_level_uses_points_at_a_reusable_workflow(self):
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

    def test_a_root_action_is_found_and_external_or_missing_targets_are_not(self):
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

    def test_targets_and_users_are_sorted(self):
        model = self.read(
            {
                "actions/b/action.yml": action(),
                "actions/a/action.yml": action(),
                ".github/workflows/z.yml": workflow(steps("./actions/b", "./actions/a")),
                ".github/workflows/y.yml": workflow(steps("./actions/b")),
            }
        )

        self.assertEqual(list(model.used_by), ["action:a", "action:b"])
        self.assertEqual(model.used_by["action:b"], ["workflow:y", "workflow:z"])


if __name__ == "__main__":
    unittest.main()
