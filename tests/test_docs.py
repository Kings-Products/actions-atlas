import re
import unittest
from pathlib import Path

from docs.checks import prose

ROOT = Path(__file__).resolve().parent.parent

_LINK = re.compile(r"\]\(([^)\s]+)\)")


def anchors(path):
    """The heading ids of a Markdown file, as GitHub spells them."""
    titles = re.findall(r"^#{1,6} +(.+)$", prose(path.read_text(encoding="utf-8")), re.M)
    return {re.sub(r"[^\w\s-]", "", title).strip().lower().replace(" ", "-") for title in titles}


class RepositoryLinkTests(unittest.TestCase):
    def test_links_between_the_files_of_the_repository_resolve(self):
        broken = []

        for source in (ROOT / "README.md", ROOT / "CONTRIBUTING.md"):
            for link in _LINK.findall(prose(source.read_text(encoding="utf-8"))):
                if "://" in link:
                    continue
                address, _, anchor = link.partition("#")
                path = ROOT / address if address else source
                if not path.is_file() or (anchor and anchor not in anchors(path)):
                    broken.append(f"{source.name}: {link}")

        self.assertEqual(broken, [])


class AssetTests(unittest.TestCase):
    def test_the_favicon_of_the_docs_is_the_one_of_the_product(self):
        product = ROOT / "src" / "actions_atlas" / "static" / "favicon.svg"

        self.assertEqual(
            (ROOT / "docs" / "assets" / "favicon.svg").read_bytes(), product.read_bytes()
        )


if __name__ == "__main__":
    unittest.main()
