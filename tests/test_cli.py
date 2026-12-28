import argparse
import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from actions_atlas import __version__
from actions_atlas.cli import (
    USAGE_EXIT_CODE,
    WRITE_ERROR_EXIT_CODE,
    main,
    repository_name,
)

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


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
    )


class LlmsSwitchTests(unittest.TestCase):
    def build(self, config: str) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo, site = Path(tmp.name) / "repo", Path(tmp.name) / "site"
        shutil.copytree(FULL, repo)
        (repo / "actions-atlas.yml").write_text(config, encoding="utf-8")
        code, _, err = run("build", str(repo), "-o", str(site))
        self.assertEqual(code, 0, err)
        return site

    def test_a_build_publishes_the_text_files(self):
        site = self.build("")

        self.assertTrue((site / "llms.txt").is_file())

    def build_with(self, config: str) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        site = Path(tmp.name) / "site"
        code, _, err = run("build", str(FULL), "-o", str(site), "--config", config)
        self.assertEqual(code, 0, err)
        return site

    def test_a_config_file_given_by_option_turns_the_text_files_off(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = Path(tmp.name) / "c.yml"
        config.write_text("llms: false\n", encoding="utf-8")

        site = self.build_with(str(config))

        self.assertFalse((site / "llms.txt").exists())

    @unittest.skipUnless(Path("/dev/fd").is_dir(), "the system has no /dev/fd")
    def test_a_config_that_can_be_read_only_once_is_honoured(self):
        reader, writer = os.pipe()
        self.addCleanup(os.close, reader)
        os.write(writer, b"llms: false\n")
        os.close(writer)

        site = self.build_with(f"/dev/fd/{reader}")

        self.assertFalse((site / "llms.txt").exists())

    def test_the_config_file_turns_the_text_files_off(self):
        site = self.build("llms: false\n")

        self.assertFalse((site / "llms.txt").exists())


class FlowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        self.write("jobs:\n  a:\n    runs-on: x\n    steps: [{run: a}]\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")

    def write(self, jobs: str) -> None:
        path = self.repo / ".github" / "workflows" / "w.yml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("name: W\non: push\n" + jobs, encoding="utf-8")

    def test_flow_draws_the_job_added_to_the_working_tree(self):
        self.write(
            "jobs:\n  a:\n    runs-on: x\n    steps: [{run: a}]\n  b:\n    needs: a\n    runs-on: x\n    steps: [{run: a}]\n"
        )

        code, out, _ = run("flow", str(self.repo), "--base", "HEAD")

        self.assertEqual(code, 0)
        self.assertIn("```mermaid\nflowchart TD", out)
        self.assertIn("<b>b</b><br/>1 step<br/>new", out)

    def test_flow_writes_a_file_with_o(self):
        self.write("jobs:\n  b:\n    runs-on: x\n    steps: []\n")
        target = self.repo.parent / "flow.md"

        code, out, _ = run("flow", str(self.repo), "--base", "HEAD", "-o", str(target))

        self.assertEqual((code, out), (0, ""))
        self.assertIn("flowchart TD", target.read_text(encoding="utf-8"))

    def test_flow_with_no_change_prints_nothing_and_succeeds(self):
        code, out, err = run("flow", str(self.repo), "--base", "HEAD")

        self.assertEqual((code, out, err), (0, "", ""))

    def test_flow_with_an_unknown_ref_is_a_usage_error(self):
        code, out, err = run("flow", str(self.repo), "--base", "nope")

        self.assertEqual((code, out), (USAGE_EXIT_CODE, ""))
        self.assertIn("unknown git ref 'nope'", err)

    def test_flow_outside_a_git_repository_is_a_usage_error(self):
        plain = self.repo.parent / "plain"
        plain.mkdir()

        code, _, err = run("flow", str(plain), "--base", "HEAD")

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("not the root of a git repository", err)

    def test_flow_of_a_missing_folder_is_a_usage_error(self):
        code, _, err = run("flow", "/nonexistent/repo", "--base", "HEAD")

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("is not a folder", err)

    def test_flow_takes_neither_repository_nor_config(self):
        for option in ("--repository", "--config"):
            with self.subTest(option):
                code, _, err = run("flow", str(self.repo), "--base", "HEAD", option, "x")

                self.assertEqual(code, USAGE_EXIT_CODE)
                self.assertIn("unrecognized arguments", err)

    def test_flow_ignores_a_config_file_whoever_broke_it(self):
        (self.repo / "actions-atlas.yml").write_text("handoffs: [\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "broken config")
        (self.repo / "actions-atlas.yml").write_text("{}\n", encoding="utf-8")
        self.write("jobs:\n  b:\n    runs-on: x\n    steps: []\n")

        code, out, _ = run("flow", str(self.repo), "--base", "HEAD")

        self.assertEqual(code, 0)
        self.assertIn("flowchart TD", out)

    def test_flow_says_on_stderr_and_in_the_output_that_a_file_could_not_be_read(self):
        self.write("jobs:\n  b: [\n")

        code, out, err = run("flow", str(self.repo), "--base", "HEAD")

        self.assertEqual(code, 0)
        self.assertIn("could not be read", out)
        self.assertIn(
            "actions-atlas: could not read .github/workflows/w.yml: head: invalid YAML", err
        )

    def test_flow_reports_a_broken_replacement_as_unreadable_and_not_as_a_removal(self):
        (self.repo / ".github" / "workflows" / "w.yml").unlink()
        (self.repo / ".github" / "workflows" / "w.yaml").write_text("jobs: [\n", encoding="utf-8")

        code, out, _ = run("flow", str(self.repo), "--base", "HEAD")

        self.assertEqual(code, 0)
        self.assertIn("could not be read", out)
        self.assertIn("renamed from `.github/workflows/w.yml`", out)
        self.assertNotIn("removed", out)

    def test_every_command_takes_a_huge_integer_as_an_unreadable_file(self):
        huge = "0x" + "f" * 5000
        self.write(f"jobs:\n  b:\n    runs-on: x\n    timeout-minutes: {huge}\n")
        repo, site = str(self.repo), str(self.repo.parent / "site")

        for args in (
            ("flow", repo, "--base", "HEAD"),
            ("inspect", repo),
            ("build", repo, "-o", site),
        ):
            with self.subTest(args[0]):
                code, _, _ = run(*args)

                self.assertEqual(code, 0)

    def test_flow_reads_the_head_through_no_symlink(self):
        outside = self.repo.parent / "outside.yml"
        outside.write_text("on: push\njobs:\n  z: {runs-on: x}\n", encoding="utf-8")
        (self.repo / ".github" / "workflows" / "link.yml").symlink_to(outside)

        code, out, _ = run("flow", str(self.repo), "--base", "HEAD")

        self.assertEqual((code, out), (0, ""))

    def test_flow_never_lets_a_file_name_start_a_workflow_command(self):
        name = "x\n::error::boom\n::set-output name=a::b.yml"
        (self.repo / ".github" / "workflows" / name).write_text("jobs: [\n", encoding="utf-8")

        code, _, err = run("flow", str(self.repo), "--base", "HEAD")

        self.assertEqual(code, 0)
        self.assertTrue(err.strip())
        for line in err.splitlines():
            self.assertTrue(line.startswith("actions-atlas: "), line)

    def test_flow_requires_a_base(self):
        code, _, err = run("flow", str(self.repo))

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("--base", err)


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

    def test_build_into_a_folder_that_holds_the_coverage_file_is_refused(self):
        self.out.mkdir()
        coverage = self.out / "cov.json"
        coverage.write_text("{}", encoding="utf-8")

        code, _, err = run("build", str(FULL), "-o", str(self.out), "--coverage", str(coverage))

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("cov.json", err)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["cov.json"])

    def test_build_into_a_folder_that_holds_the_rules_file_is_refused(self):
        self.out.mkdir()
        rules = self.out / "rules.yml"
        rules.write_text("handoffs: []\n", encoding="utf-8")

        code, _, err = run("build", str(FULL), "-o", str(self.out), "--config", str(rules))

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("rules.yml", err)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["rules.yml"])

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

    def test_build_names_every_skipped_file_and_its_reason_on_stderr(self):
        code, _, err = run("build", str(FULL), "-o", str(self.out), "--repository", "fixture/repo")

        self.assertEqual(code, 0)
        self.assertIn("actions-atlas: skipped .github/workflows/bad.yml:", err)
        self.assertIn("actions-atlas: skipped actions/noruns/action.yml:", err)

    def page(self, path: str) -> str:
        return (self.out / path).read_text(encoding="utf-8")

    def repository_with_git(
        self, remote: str, *tags: str, default_branch: str | None = None
    ) -> Path:
        repo = self.copy_of_the_fixture()
        git(repo, "init", "-q")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "x")
        git(repo, "remote", "add", "origin", remote)
        for tag in tags:
            git(repo, "tag", tag)
        if default_branch:
            git(repo, "update-ref", f"refs/remotes/origin/{default_branch}", "HEAD")
            git(
                repo,
                "symbolic-ref",
                "refs/remotes/origin/HEAD",
                f"refs/remotes/origin/{default_branch}",
            )
        return repo

    def test_the_base_url_flag_makes_every_link_and_asset_absolute(self):
        run(
            "build",
            str(FULL),
            "-o",
            str(self.out),
            "--repository",
            "f/r",
            "--base-url",
            "https://docs.test/x",
        )

        index = self.page("index.html")
        self.assertIn('href="https://docs.test/x/assets/site.css"', index)
        self.assertIn('src="https://docs.test/x/assets/site.js"', index)
        self.assertIn('href="https://docs.test/x/actions/greet.html"', index)

    def test_the_coverage_flag_puts_the_percent_on_the_page_of_the_action(self):
        coverage = self.out.parent / "coverage.json"
        coverage.write_text('{"greet": 92}', encoding="utf-8")

        code, _, _ = run("build", str(FULL), "-o", str(self.out), "--coverage", str(coverage))

        self.assertEqual(code, 0)
        self.assertIn("92%", self.page("actions/greet.html"))
        self.assertNotIn("92%", self.page("actions/pack.html"))

    def test_a_coverage_key_that_is_not_an_action_is_reported_on_stderr(self):
        coverage = self.out.parent / "coverage.json"
        coverage.write_text('{"greet": 92, "ghost": 10}', encoding="utf-8")

        code, _, err = run("build", str(FULL), "-o", str(self.out), "--coverage", str(coverage))

        self.assertEqual(code, 0)
        self.assertIn("coverage file lists 'ghost', which is not an action", err)
        self.assertNotIn("'greet'", err)

    def test_the_style_flag_loads_the_file_after_the_default_sheet(self):
        css = self.out.parent / "theme.css"
        css.write_text(":root { --accent: red; }", encoding="utf-8")

        run("build", str(FULL), "-o", str(self.out), "--style", str(css))

        self.assertEqual(
            (self.out / "assets" / "style.css").read_text(), ":root { --accent: red; }"
        )
        index = self.page("index.html")
        self.assertLess(index.index("site.css"), index.index("style.css"))

    def test_a_style_that_does_not_exist_is_a_usage_error(self):
        code, _, err = run("build", str(FULL), "-o", str(self.out), "--style", "nope.css")

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("nope.css", err)

    def test_the_embed_flag_keeps_the_outline_and_drops_the_theme_button(self):
        run("build", str(FULL), "-o", str(self.out), "--embed")

        page = self.page("actions/greet.html")
        self.assertNotIn("data-theme-toggle", page)
        self.assertIn("On this page", page)

    def test_the_default_branch_of_the_origin_is_the_ref_without_a_version(self):
        repo = self.repository_with_git("https://github.com/own/repo.git", default_branch="trunk")

        run("build", str(repo), "-o", str(self.out))

        self.assertIn(
            "own/repo/.github/workflows/reusable.yml@trunk", self.page("workflows/reusable.html")
        )

    def test_the_major_tag_is_the_ref_when_it_exists(self):
        repo = self.repository_with_git("https://github.com/own/repo.git", "v1.2.3", "v1")

        run("build", str(repo), "-o", str(self.out))

        self.assertRegex(self.page("workflows/reusable.html"), r"reusable\.yml@v1\s")

    def test_the_exact_version_is_the_ref_when_the_major_tag_does_not_exist(self):
        repo = self.repository_with_git("https://github.com/own/repo.git", "v1.2.3")

        run("build", str(repo), "-o", str(self.out))

        self.assertIn("reusable.yml@v1.2.3", self.page("workflows/reusable.html"))

    def test_a_remote_on_another_host_gets_no_github_links(self):
        repo = self.repository_with_git("git@gitlab.example.com:own/repo.git")

        run("build", str(repo), "-o", str(self.out))

        self.assertNotIn("https://github.com/own/repo", self.page("actions/greet.html"))
        self.assertNotIn("View source", self.page("actions/greet.html"))

    def test_a_remote_on_github_gets_source_links(self):
        repo = self.repository_with_git("git@github.com:own/repo.git")

        run("build", str(repo), "-o", str(self.out))

        self.assertIn("https://github.com/own/repo/blob/", self.page("actions/greet.html"))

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


class HostPageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.site = Path(tmp.name) / "atlas"
        self.site.mkdir()
        self.page = self.site / "index.html"

    def build(self) -> tuple[int, str, str]:
        return run("build", str(FULL), "-o", str(self.site), "--host-page", str(self.page))

    def test_the_host_page_holds_the_catalog_without_a_sidebar(self):
        self.page.write_text(
            "<html><head></head><body><!-- actions-atlas:content --></body></html>",
            encoding="utf-8",
        )

        code, _, err = self.build()

        html = self.page.read_text(encoding="utf-8")
        self.assertEqual(code, 0, err)
        self.assertIn('class="site site-embed"', html)
        self.assertNotIn('class="sidebar"', html)
        self.assertIn("no menu added", err)

    def test_a_missing_host_page_is_a_usage_error(self):
        code, _, err = self.build()

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("was not found", err)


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
        for value in (
            "name",
            "a/b/c",
            "a/",
            "/b",
            "a b/c",
            "",
            "../..",
            "a/..",
            "a/.",
            "_a/b",
        ):
            with self.subTest(value):
                code, _, err = run("inspect", str(FULL), "--repository", value)

                self.assertEqual(code, USAGE_EXIT_CODE)
                self.assertIn("owner/name", err)

    def test_an_owner_cannot_start_with_a_dash(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            repository_name("-a/b")

    def test_names_that_github_allows_are_accepted(self):
        for value in (
            "Kings-Platform/KingsActions",
            "a_b/c.d",
            "a/.github",
            "a/b..c",
            "a1/x_y-z",
            "9a/b",
        ):
            with self.subTest(value):
                code, _, _ = run("inspect", str(FULL), "--repository", value)

                self.assertEqual(code, 0)

    def test_a_closed_pipe_leaves_stdout_able_to_flush_without_an_error(self):
        read_end, write_end = os.pipe()
        os.close(read_end)
        stdout = io.TextIOWrapper(os.fdopen(write_end, "wb"), encoding="utf-8")

        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
            code = main(["inspect", str(FULL)])
        stdout.buffer.flush()
        stdout.close()

        self.assertEqual(code, WRITE_ERROR_EXIT_CODE)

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
