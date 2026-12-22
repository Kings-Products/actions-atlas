import tempfile
import textwrap
import unittest
from pathlib import Path

from actions_atlas import Model, Workflow, read_repository
from actions_atlas._discovery import Discovery, discover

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

    def read(
        self,
        files: dict[str, str] | None = None,
        repository: str | None = None,
        config: Path | None = None,
    ) -> Model:
        self.write(files or {})
        return read_repository(self.root, repository=repository, config=config)

    def discover(self, files: dict[str, str]) -> Discovery:
        self.write(files)
        return discover(self.root)

    def workflow(self, text: str) -> Workflow:
        return self.read({".github/workflows/w.yml": text}).workflows["w"]


def action(using: str = "composite", steps: str = "", extra: str = "") -> str:
    body = f"  steps:\n{textwrap.indent(textwrap.dedent(steps), '    ')}" if steps else ""
    return f"name: a\nruns:\n  using: {using}\n{body}\n{extra}"


class FlowCase(unittest.TestCase):
    """Reads two versions of a repository's workflows and compares them."""

    def side(self, files: dict[str, str | bytes]):
        from actions_atlas._flowfiles import WorkflowFile, read_side

        return read_side(
            [
                WorkflowFile(
                    name,
                    text.encode("utf-8") if isinstance(text, str) else text,
                )
                for name, text in files.items()
                for text in [textwrap.dedent(text).lstrip("\n") if isinstance(text, str) else text]
            ]
        )

    def compare(self, base: dict[str, str], head: dict[str, str]):
        from actions_atlas._flowdiff import diff_sides

        return diff_sides(self.side(base), self.side(head))

    def compare_one(self, base: str, head: str):
        diffs = self.compare({"w.yml": base}, {"w.yml": head})
        self.assertEqual(len(diffs), 1)
        return diffs[0]
