# Contributing

## From an idea to a merge

| Step | What to do |
|---|---|
| 1. Issue | [Open one](https://github.com/Kings-Products/actions-atlas/issues/new/choose) and wait for a maintainer to agree before writing code. A typo or another small fix can go straight to a pull request |
| 2. Fork | Fork the repository and work in a branch of your fork: only maintainers push here |
| 3. Pull request | Open it from your fork into `main`, with `Fixes #<issue>` in the text. [Pull requests](#pull-requests) has the rules |
| 4. CI | On your first pull request, CI starts after a maintainer allows it |
| 5. Review | A maintainer reviews it and merges it |

A security problem never goes in an issue: see [SECURITY.md](./SECURITY.md).

## Set up

Python 3.11 or newer and git. If you are not a maintainer, clone your fork instead of the address below.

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
[AGENTS.md](./AGENTS.md#code-standards).

## Documentation

The pages of the site are in the
[wiki](https://github.com/Kings-Products/actions-atlas/wiki), not in this repository. `_Sidebar.md`
of the wiki says which pages go to the site, their order, sections and names. `docs/` holds the theme
and the program that builds the site from the wiki with Zensical.

| To change | Do |
|---|---|
| A text | Commit it in the wiki branch `pr-<number>` of your pull request, never in `master`; merging the pull request publishes it into the wiki |
| The theme or the build | Edit `docs/` in the pull request |

Each fact lives on one page: link to it instead of repeating it. Link to another page by its wiki
name, without `.md` and without a link title, plus `#heading` for a section. Images need an `https://`
address.

```bash
pip install -e '.[docs]'
git clone https://github.com/Kings-Products/actions-atlas.wiki.git ../actions-atlas.wiki

# The wiki branch of your pull request
git -C ../actions-atlas.wiki switch -c pr-<number>

# Build into build/docs-site with the pages of that folder; without DOCS_WIKI, the published wiki
DOCS_WIKI=../actions-atlas.wiki python -m docs

# Look at it at http://localhost:8000
python -m http.server -d build/docs-site

# Commit the text in the wiki folder, then
git -C ../actions-atlas.wiki push -u origin pr-<number>
```

From a fork you cannot push to the wiki: put the text in the pull request description. A maintainer
creates the branch, and merges it into the wiki by hand after the merge, because the automatic sync
cannot write from a fork.

The build also checks the links, the CLI options and the `flow-comment` inputs against the code. The
wiki has a single published version, so when a merge into an `epic/**` branch publishes a new option,
the `Docs` job of a pull request into `main` and the site build from `main` fail until the epic is
merged.

Each release publishes the site and keeps its own copy as the asset `site.zip`. The site shows the five
newest versions (X.Y, each with its last patch); the repository variables `SITE_VERSIONS` and
`SITE_PINNED_VERSIONS` change how many and keep older ones. Without a new release, run the `site-publish`
workflow from `main` (Actions tab):

| To | Run it with |
|---|---|
| Publish a text or site fix | `tag`: the latest release; `ref`: `main` |
| Apply a change of those variables | Nothing filled in |

## Pull requests

| Rule | Detail |
|---|---|
| Target | `main` or an `epic/**` branch |
| Scope | One change per pull request |
| Title | `[MINOR] Add the parser`: `[PATCH]`, `[MINOR]` or `[NONE]`, with an optional card bracket before it (`[KTK-1][PATCH] ...`). The maintainer fixes it when it is wrong and re-runs the check |
| `[MAJOR]` | Only when the maintainer asks: the project stays on 0.x |
| Drafts | CI runs only on pull requests that are ready for review |
| Checks | `Result` is the check that must pass |
| Secrets | [gitleaks](https://github.com/gitleaks/gitleaks) scans every commit of the pull request. Revoke and replace a real secret: removing the commit is not enough. A fake value takes a `gitleaks:allow` comment on its line, or its fingerprint (shown in the annotation) in `.gitleaksignore` when an earlier commit already has the line |
| Dependencies | [dependency-review-action](https://github.com/actions/dependency-review-action) reads only what the pull request adds or changes; only high and critical vulnerabilities fail. What it catches, what it misses and what to do when it is red are in the [KingsActions wiki](https://github.com/Kings-Platform/KingsActions/wiki/Dependency-review) |

## Releases

Merging into `main` releases, with the type taken from the pull request title: CI creates the tag and
a GitHub Release with the built wheel and sdist, publishes them on PyPI and publishes the documentation
site. `[NONE]` releases nothing. The version comes from the git tag, so no file holds it. PyPI trusts
`main.yml` and the `pypi` environment: renaming either one breaks the publishing, and the environment must
only accept deployments from `main`. The `README.md` is also the PyPI page, so its links are absolute.
