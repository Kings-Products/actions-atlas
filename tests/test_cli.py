import argparse
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from actions_atlas import __version__
from actions_atlas.cli import (
    NOT_IMPLEMENTED_EXIT_CODE,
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


class BuildStubTests(unittest.TestCase):
    def test_build_exits_with_the_not_implemented_code(self):
        code, _, err = run("build", "some/repo", "-o", "out")

        self.assertEqual(code, NOT_IMPLEMENTED_EXIT_CODE)
        self.assertIn("not implemented yet", err)

    def test_build_requires_an_output_folder(self):
        code, _, err = run("build", "some/repo")

        self.assertEqual(code, USAGE_EXIT_CODE)
        self.assertIn("--output", err)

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
