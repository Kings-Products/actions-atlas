import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from actions_atlas import __version__
from actions_atlas.cli import USAGE_EXIT_CODE, WRITE_ERROR_EXIT_CODE, main

FULL = Path(__file__).parent / "fixtures" / "full"


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(argv))
        except SystemExit as exit_:
            code = exit_.code
    return code, out.getvalue(), err.getvalue()


class VersionTests(unittest.TestCase):
    def test_the_version_flag_prints_the_package_version(self):
        code, out, _ = run("--version")

        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), f"actions-atlas {__version__}")


class BuildTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "site"

    def test_build_writes_the_catalog_and_a_page_per_action_and_workflow(self):
        code, _, _ = run("build", str(FULL), "-o", str(self.out), "--repository", "fixture/repo")

        self.assertEqual(code, 0)
        self.assertTrue((self.out / "index.html").is_file())
        self.assertTrue((self.out / "assets" / "site.css").is_file())
        self.assertTrue((self.out / "workflows" / "ci.html").is_file())

    def test_build_requires_an_output_folder(self):
        code, _, err = run("build", "some/repo")

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("--output", err)

    def test_build_of_a_missing_folder_is_a_usage_error(self):
        code, _, err = run("build", "/nonexistent/repo", "-o", str(self.out))

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("is not a folder", err)

    def test_build_with_an_unknown_style_is_a_usage_error(self):
        code, _, err = run("build", str(FULL), "-o", str(self.out), "--style", "nope")

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("nope", err)

    def test_build_with_a_bad_coverage_file_is_a_usage_error(self):
        code, _, err = run(
            "build", str(FULL), "-o", str(self.out), "--coverage", "/nonexistent.json"
        )

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("nonexistent.json", err)

    def test_build_with_a_malformed_repository_is_a_usage_error(self):
        code, _, err = run("build", str(FULL), "-o", str(self.out), "--repository", "nope")

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("owner/name", err)

    def test_build_into_an_output_that_is_a_file_exits_with_the_write_error_code(self):
        blocker = self.out / "blocker"
        self.out.mkdir()
        blocker.write_text("x", encoding="utf-8")

        code, _, err = run("build", str(FULL), "-o", str(blocker), "--repository", "fixture/repo")

        self.assertEqual(code, WRITE_ERROR_EXIT_CODE)
        self.assertIn("cannot write", err)

    def copy_of_the_fixture(self) -> Path:
        copy = self.out.parent / "repo"
        shutil.copytree(FULL, copy)
        return copy

    def tree(self, folder: Path) -> dict[str, bytes]:
        return {
            str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()
        }

    def test_build_into_the_repository_folder_is_refused_and_deletes_nothing(self):
        repo = self.copy_of_the_fixture()
        before = self.tree(repo)

        code, _, err = run("build", str(repo), "-o", str(repo), "--repository", "fixture/repo")

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("repository folder", err)
        self.assertEqual(self.tree(repo), before)

    def test_build_into_a_dot_inside_the_repository_is_refused_and_deletes_nothing(self):
        repo = self.copy_of_the_fixture()
        before = self.tree(repo)

        with contextlib.chdir(repo):
            code, _, _ = run("build", ".", "-o", ".", "--repository", "fixture/repo")

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertEqual(self.tree(repo), before)

    def test_build_into_the_parent_of_the_repository_is_refused(self):
        repo = self.copy_of_the_fixture()

        code, _, err = run("build", str(repo), "-o", str(repo.parent))

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("parents", err)

    def test_build_into_a_folder_with_other_files_asks_for_an_empty_folder(self):
        self.out.mkdir()
        (self.out / "notes.txt").write_text("mine", encoding="utf-8")

        code, _, err = run("build", str(FULL), "-o", str(self.out), "--repository", "fixture/repo")

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("pick an empty folder", err)
        self.assertEqual(self.tree(self.out), {"notes.txt": b"mine"})

    def test_build_into_a_folder_with_a_link_where_the_site_needs_a_folder_says_so(self):
        self.out.mkdir()
        run("build", str(FULL), "-o", str(self.out), "--repository", "fixture/repo")
        shutil.rmtree(self.out / "assets")
        (self.out / "assets").symlink_to(self.out.parent)

        code, _, err = run("build", str(FULL), "-o", str(self.out), "--repository", "fixture/repo")

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("assets is a symbolic link", err)

    def test_the_embed_flag_leaves_out_the_sidebar(self):
        run("build", str(FULL), "-o", str(self.out), "--embed")

        self.assertNotIn('class="sidebar"', (self.out / "index.html").read_text(encoding="utf-8"))

    def test_the_ref_flag_sets_the_ref_of_usage_snippets(self):
        run("build", str(FULL), "-o", str(self.out), "--repository", "fixture/repo", "--ref", "v7")

        page = (self.out / "workflows" / "reusable.html").read_text(encoding="utf-8")
        self.assertIn("@v7", page)

    def test_a_subcommand_is_required(self):
        code, _, _ = run()

        self.assertEqual(code, USAGE_EXIT_CODE)


class InspectTests(unittest.TestCase):
    def test_prints_the_model_as_json_and_exits_with_zero(self):
        code, out, _ = run("inspect", str(FULL), "--repository", "fixture/repo")

        self.assertEqual(code, 0)
        self.assertIn("git/publish", json.loads(out)["actions"])

    def test_the_model_keeps_its_documented_key_order(self):
        _, out, _ = run("inspect", str(FULL), "--repository", "fixture/repo")

        self.assertEqual(
            list(json.loads(out)),
            ["repository", "version", "ref", "actions", "workflows", "used_by", "skipped"],
        )

    def test_the_given_repository_name_is_in_the_model(self):
        _, out, _ = run("inspect", str(FULL), "--repository", "fixture/repo")

        self.assertEqual(json.loads(out)["repository"], "fixture/repo")

    def test_a_folder_inside_another_repository_reports_no_git_facts(self):
        _, out, _ = run("inspect", str(FULL))

        model = json.loads(out)
        self.assertEqual((model["repository"], model["version"], model["ref"]), (None, None, None))

    def test_indents_the_json_by_one_space(self):
        _, out, _ = run("inspect", str(FULL), "--repository", "fixture/repo")

        self.assertEqual(out.splitlines()[1], ' "repository": "fixture/repo",')

    def test_writes_a_utf8_file_when_given_an_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "model.json"

            code, out, _ = run("inspect", str(FULL), "-o", str(target))

            self.assertEqual((code, out), (0, ""))
            self.assertIn("workflows", json.loads(target.read_text(encoding="utf-8")))

    def test_keeps_non_ascii_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "action.yml").write_text(
                "name: café\nruns: {using: composite}\n", encoding="utf-8"
            )

            _, out, _ = run("inspect", tmp)

            self.assertIn("café", out)

    def test_the_same_input_gives_the_same_bytes(self):
        first = run("inspect", str(FULL))[1]

        second = run("inspect", str(FULL))[1]

        self.assertEqual(first, second)

    def test_utf8_bytes_are_written_when_the_terminal_encoding_is_ascii(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "action.yml").write_text(
                "name: café\nruns: {using: composite}\n", encoding="utf-8"
            )
            raw = io.BytesIO()
            stdout = io.TextIOWrapper(raw, encoding="ascii")

            with contextlib.redirect_stdout(stdout):
                code = main(["inspect", tmp])

        self.assertEqual(code, 0)
        self.assertIn("café".encode(), raw.getvalue())

    def test_an_output_folder_that_does_not_exist_is_a_write_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, err = run("inspect", str(FULL), "-o", str(Path(tmp) / "no" / "x.json"))

        self.assertEqual((code, out), (WRITE_ERROR_EXIT_CODE, ""))
        self.assertIn("cannot write", err)
        self.assertNotIn("Traceback", err)

    def test_a_closed_pipe_ends_quietly_with_a_failure_code(self):
        class ClosedPipe(io.RawIOBase):
            closed_by_reader = True

            def writable(self):
                return True

            def write(self, data):
                if self.closed_by_reader:
                    raise BrokenPipeError
                return len(data)

        pipe = ClosedPipe()
        stdout = io.TextIOWrapper(io.BufferedWriter(pipe), encoding="utf-8")
        err = io.StringIO()

        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(err):
            code = main(["inspect", str(FULL)])
        pipe.closed_by_reader = False

        self.assertEqual((code, err.getvalue()), (WRITE_ERROR_EXIT_CODE, ""))

    def test_a_repository_that_is_not_owner_and_name_is_a_usage_error(self):
        for value in ("name", "a/b/c", "a/", "/b", "a b/c", ""):
            with self.subTest(value):
                code, _, err = run("inspect", str(FULL), "--repository", value)

                self.assertEqual(code, USAGE_EXIT_CODE)
                self.assertIn("owner/name", err)

    def test_a_missing_folder_is_a_usage_error(self):
        code, _, err = run("inspect", "/no/such/folder")

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("not a folder", err)

    def test_an_invalid_config_is_a_usage_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "c.yml"
            config.write_text("handoffs: 3\n", encoding="utf-8")

            code, _, err = run("inspect", str(FULL), "--config", str(config))

            self.assertEqual(code, USAGE_EXIT_CODE)
            self.assertIn("handoffs must be a list", err)


if __name__ == "__main__":
    unittest.main()
