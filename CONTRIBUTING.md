# Contributing

## Set up

Python 3.11 or newer and git.

```bash
git clone https://github.com/Kings-Products/actions-atlas
cd actions-atlas
python3 -m venv .venv && . .venv/bin/activate
pip install -e . ruff==0.17.7
```

## Test

The tests use `unittest` from the standard library.

```bash
# Everything, serially, as CI does
python -m unittest discover -s tests

# One module
python -m unittest discover -s tests -p test_cli.py
```

The JavaScript tests run in headless Chrome. They are skipped when Chrome is missing, except in CI,
where that is a failure. CI runs the tests on Python 3.11 and 3.13.

## Lint

```bash
ruff check . && ruff format --check .
```

That is the ruff version CI uses, the default of `python-module-ci` in
[KingsActions](https://github.com/Kings-Platform/KingsActions).

## Code standards

| Topic | Rule |
|---|---|
| Language | Everything committed is in English |
| Docstrings | Google style on public modules, classes and functions; `ruff` checks it outside `tests/` |
| Comments | Only for a non-obvious why |
| Tests | `tests/` mirrors `src/`; Given / When / Then, one behaviour per test |
| Workflows | No inline script logic in workflow YAML |

The full standards, the module layout and the design rules are in
[CLAUDE.md](./CLAUDE.md#code-standards).

## Documentation

The site sources are the Markdown files in `docs/`, built with Zensical and configured in
`mkdocs.yml`. Each fact lives on one page: link to it instead of repeating it.

```bash
pip install -e '.[docs]'

# Preview at http://localhost:8000
zensical serve

# Build into build/docs-site, then check that no page came out empty
zensical build --clean --strict
python -m unittest discover -s tests -p test_docs.py
```

Zensical can exit successfully and leave a page empty, so run the check after the build.

## Pull requests

| Rule | Detail |
|---|---|
| Target | `main` or an `epic/**` branch |
| Scope | One change per pull request |
| Title | `[MINOR] Add the parser`: `[PATCH]`, `[MINOR]` or `[NONE]`, with an optional card bracket before it (`[KTK-1][PATCH] ...`) |
| `[MAJOR]` | Only when the maintainer asks: the project stays on 0.x |
| Drafts | CI runs only on pull requests that are ready for review |
| Checks | `Result` is the check that must pass |

## Releases

Merging into `main` releases, with the type taken from the pull request title: CI creates the tag and
a GitHub Release with the built wheel and sdist, and publishes the documentation site from that tag.
`[NONE]` releases nothing. The version comes from the git tag, so no file holds it. Nothing is
published to PyPI.
