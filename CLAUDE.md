# Actions Atlas

Python CLI (`actions-atlas`) that will read a GitHub Actions repository (`action.yml` files and
reusable workflows) and generate a static reference site. Package `actions_atlas` under `src/`;
`inspect` prints the JSON model, `build` is still a stub that exits with code 2.

## Layout

| Module | Role |
|---|---|
| `cli.py` | Argument parsing only |
| `reader.py` | `read_repository`: runs the steps below and returns a `Model` |
| `discovery.py` | Finds and parses action and workflow files; `skipped` reasons; runner `os` |
| `references.py` | Resolves `uses` to local actions and workflows; `used_by` |
| `handoffs.py` | Job edges, exits and entries (artifacts, composite actions, called workflows) |
| `rules.py` | Declarative rule table and the `actions-atlas.yml` config |
| `gitinfo.py` | `version`, `ref` and the repository name from git |
| `model.py` | The dataclasses behind the JSON |

Repository-specific knowledge never goes in the package: it belongs in the repo's `actions-atlas.yml`.
Test repositories live in `tests/fixtures/`; small cases are built in a temp folder by `tests/helpers.py`.

## Commands

- Install: `pip install -e . ruff`
- Tests (same as CI): `python -m unittest discover -s tests`
- Lint: `ruff check . && ruff format --check .` (the CI pins the ruff version)

## Rules

- Everything committed is in English.
- Workflow YAML never holds inline script logic: it only calls reusable workflows and actions. A step
  that needs multi-line shell is a stop-and-ask, not a `run:` block.
- One workflow per PR (`pr.yml`: Verify, Tests, Result). Automatic runs only on ready (non-draft) PRs.
  `title-recheck.yml` depends on the job name `Verify` and the step name `PR title`.
- CI runs on PRs to `main` and `epic/**`; the engine work goes through `epic/engine`, merged to `main`
  at the end.
- The version comes from git tags (hatch-vcs); never write it in a file.
- The release type is the PR title prefix: `[MAJOR]`, `[MINOR]`, `[PATCH]` or `[NONE]`. The project stays
  on 0.x until the owner decides on 1.0.0: never open a `[MAJOR]` PR without being asked.
- Third-party actions, if ever needed, are pinned by commit SHA with the version in a comment;
  `actions/*` and `Kings-Platform/*` use the tag.
- Comments explain only a non-obvious technical why.
