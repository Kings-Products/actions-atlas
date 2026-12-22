import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from actions_atlas import __version__
from actions_atlas.cli import NOT_IMPLEMENTED_EXIT_CODE, USAGE_EXIT_CODE, main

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
    def test_prints_the_model_as_json(self):
        code, out, _ = run("inspect", str(FULL), "--repository", "fixture/repo")

        model = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(
            list(model),
            ["repository", "version", "ref", "actions", "workflows", "used_by", "skipped"],
        )
        self.assertEqual(model["repository"], "fixture/repo")
        self.assertIn("git/publish", model["actions"])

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
