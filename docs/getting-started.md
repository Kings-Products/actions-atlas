# Getting started

## Install

| Requirement | Version |
|---|---|
| Python | 3.11 or newer |
| git | Needed to install, and for the repository name, version, links and `flow` |

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install git+https://github.com/Kings-Products/actions-atlas
actions-atlas --version
```

PyYAML and Jinja2 are installed with the package. Actions Atlas has no release yet and is not on
PyPI, so it is installed from git.

## Build a site

Run it on the root of the repository you want to document.

```bash
actions-atlas build path/to/repo -o site
```

Open `site/index.html` in a browser. No server is needed.

| Page | Path |
|---|---|
| Catalog with search | `index.html` |
| One per action | `actions/<key>.html` |
| One per workflow | `workflows/<key>.html` |

Files that cannot be read do not fail the build: each one is listed on stderr. A build never deletes
a file it did not write, see [Output folder](reference/output.md).

## Publish on GitHub Pages

1. In the repository settings, under **Pages**, set the source to **GitHub Actions**.
2. Add this workflow.

```yaml title=".github/workflows/docs.yml"
name: Docs

on:
  push:
    branches: [main]

permissions:
  contents: read

concurrency:
  group: pages

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: actions/setup-python@v7
        with:
          python-version: '3.13'
      - run: pip install git+https://github.com/Kings-Products/actions-atlas
      - run: actions-atlas build . -o site --ref "$REF"
        env:
          REF: ${{ github.event.repository.default_branch }}
      - uses: actions/upload-pages-artifact@v5
        with:
          path: site

  deploy:
    needs: build
    runs-on: ubuntu-latest
    permissions:
      pages: write
      id-token: write
    environment:
      name: github-pages
      url: ${{ steps.deployment.outputs.page_url }}
    steps:
      - id: deployment
        uses: actions/deploy-pages@v5
```

| Line | Why |
|---|---|
| `fetch-depth: 0` | The version on the pages comes from the git tags |
| `--ref` | The ref written in `uses:` snippets and source links. Here the default branch; if you tag releases, drop the option and the [default](reference/cli.md#the-default-ref) picks the tag |

## Next

| To | Read |
|---|---|
| Add your own handoffs or skip folders | [Configuration file](reference/configuration.md) |
| Change colours or embed the pages | [Styles and embedding](features/styles.md) |
| Show test coverage per action | [Coverage file](reference/coverage.md) |
| Comment workflow changes on pull requests | [flow-comment](actions/flow-comment.md) |
