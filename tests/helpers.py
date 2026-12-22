import tempfile
import textwrap
import unittest
from pathlib import Path

from actions_atlas.model import Model
from actions_atlas.reader import read_repository

FIXTURES = Path(__file__).parent / "fixtures"


class RepoCase(unittest.TestCase):
    """Builds throwaway repositories from a {path: text} mapping and reads them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")

    def read(self, files: dict[str, str] | None = None, **options) -> Model:
        self.write(files or {})
        return read_repository(self.root, **options)

    def workflow(self, text: str, **options):
        model = self.read({".github/workflows/w.yml": text}, **options)
        return model.workflows["w"]


def action(using: str = "composite", steps: str = "", extra: str = "") -> str:
    body = f"  steps:\n{textwrap.indent(textwrap.dedent(steps), '    ')}" if steps else ""
    return f"name: a\nruns:\n  using: {using}\n{body}\n{extra}"
