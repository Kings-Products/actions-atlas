import contextlib
import io
import unittest

from actions_atlas import __version__
from actions_atlas.cli import NOT_IMPLEMENTED_EXIT_CODE, main


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(argv))
        except SystemExit as exit_:
            code = exit_.code
    return code, out.getvalue(), err.getvalue()


class VersionTests(unittest.TestCase):
    def test_version_flag_prints_the_package_version(self):
        code, out, _ = run("--version")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), f"actions-atlas {__version__}")


class BuildStubTests(unittest.TestCase):
    def test_build_exits_with_not_implemented_code(self):
        code, _, err = run("build", "some/repo", "-o", "out")
        self.assertEqual(code, NOT_IMPLEMENTED_EXIT_CODE)
        self.assertIn("not implemented yet", err)

    def test_build_requires_an_output_folder(self):
        code, _, err = run("build", "some/repo")
        self.assertEqual(code, 2)
        self.assertIn("--output", err)

    def test_a_subcommand_is_required(self):
        code, _, _ = run()
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
