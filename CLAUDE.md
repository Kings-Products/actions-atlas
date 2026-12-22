# Actions Atlas

Python CLI (`actions-atlas`) that will read a GitHub Actions repository (`action.yml` files and
reusable workflows) and generate a static reference site. Package `actions_atlas` under `src/`;
`build` is still a stub that exits with code 2.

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
