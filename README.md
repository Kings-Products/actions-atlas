# Actions Atlas

![Language](https://img.shields.io/badge/language-Python-blue?logo=python)
[![License](https://img.shields.io/badge/license-Apache--2.0-brightgreen)](./LICENSE)

A Python command line tool that reads a GitHub Actions repository (its `action.yml` files and reusable
workflows) and generates a static reference documentation site.

The project is at an early stage: `inspect` reads a repository into a JSON model, but the `build`
command is not implemented yet and exits with code 2.

## Requirements

| Item | Version |
|---|---|
| Python | 3.11 or newer |
| Dependencies | PyYAML, Jinja2 (installed with the package) |

## Usage

```bash
# Install from a clone of the repository
pip install .

# Print the installed version
actions-atlas --version

# Read a repository into a JSON model (stdout, or a file with -o)
actions-atlas inspect path/to/repo -o model.json

# Build the reference site of a repository (not implemented yet, exits with code 2)
actions-atlas build path/to/repo -o site
```

## The `inspect` command

```bash
actions-atlas inspect <repo> [-o model.json] [--repository owner/name] [--config rules.yml]
```

| Option | Meaning |
|---|---|
| `-o`, `--output` | Write the JSON to a file instead of stdout |
| `--repository` | `owner/name` of the repository; default is the `origin` remote of the folder |
| `--config` | Handoff rules file; default is `actions-atlas.yml` or `.actions-atlas.yml` at the repo root |

Exit code 2 means a usage error (not a folder, invalid config). A file that cannot be read never fails
the run: it is listed in `skipped` with the reason.

### What is read

| Source | Key in the model |
|---|---|
| Every `action.yml` / `action.yaml`, except below `.git`, `node_modules`, `__tests__`, `fixtures`, `testdata` | `actions`, keyed by the folder below a top-level `actions/` or `.github/actions/`, else the path from the repo root (`.` for a root action) |
| Every `.yml` / `.yaml` directly in `.github/workflows/` | `workflows`, keyed by the file name without extension |

An action without `runs.using` and any file that is not valid YAML go to `skipped`.

### Model

| Key | Content |
|---|---|
| `repository`, `version`, `ref` | `owner/name` or null; highest reachable `X.Y.Z` / `vX.Y.Z` tag or null; commit SHA or null |
| `actions.<key>` | `name`, `description`, `inputs`, `outputs`, `runs`, `type` (`composite`, `docker`, `node`, `unknown`), `using` (raw `runs.using`), `source` |
| `workflows.<key>` | `name`, `on` (raw), `triggers`, `reusable`, `os`, `permissions`, `concurrency`, `jobs`, `source`, `leading_comment`, `handoffs` |
| `workflows.<key>.jobs.<id>` | The job as written, plus `os`: `linux`, `windows`, `macos`, `expression`, `none` (calls a reusable workflow) or `unknown` (a label that names no system) |
| `workflows.<key>.handoffs` | `edges` (`from`, `to`, `files`, `values`), `exits` and `entries` (`job`, `kind`, `name`, `via`, and `if` for run artifacts) |
| `used_by` | `action:<key>` or `workflow:<key>` to the sorted list of workflows and actions of the same repository that use it |
| `skipped` | `path`, `kind` (`action` or `workflow`), `reason` |

Notes:

- `leading_comment` is the `#` block before the first key, or the one right after `name:`; license
  headers and editor directives are dropped. It is null when there is none.
- A reference is local when `uses` is `./path`, or `owner/repo/path@ref` with `owner/repo` equal to the
  repository name.
- `edges` link a job to each job it `needs` when the consumer reads `needs.<job>.outputs.<name>` or
  downloads an artifact the producer uploaded.
- An `exit` is a file leaving the run: an uploaded artifact no job downloads (`run-artifact`) or a step
  matched by a rule. An `entry` is a file brought into the run by a rule. `via` is `step`, the local
  action that holds the step, or `workflow <key>` for a called local workflow. Uploads inside local
  composite actions and called workflows are attributed to the calling job, with `${{ inputs.x }}`
  resolved from the caller's `with`, then the input default.

### Handoff rules

Built-in rules cover `gh release upload`, `actions/upload-pages-artifact`, `actions/deploy-pages` and
`softprops/action-gh-release` with `files`. A repository adds its own in `actions-atlas.yml` or
`.actions-atlas.yml` at its root (or with `--config`); they are added to the built-in ones.

```yaml
handoffs:
  - action: git/release-publish   # a local action, by its key
    input: asset-path             # optional: only when the step sets this input
    role: exit                    # exit or entry
    kind: release-asset           # free text shown in the docs
    name: release assets
  - uses: acme/fetch-release      # an external action, without @ref
    role: entry
    kind: release-asset
    name: previous release
  - run: curl                     # a substring of a step's run script
    role: entry
    kind: download
    name: downloaded file
```

Each rule sets exactly one of `action`, `uses`, `run`, plus `role`, `kind` and `name`.

## Development

| Task | Command |
|---|---|
| Install in editable mode | `pip install -e .` |
| Run the tests | `python -m unittest discover -s tests` |
| Lint | `ruff check .` |
| Check formatting | `ruff format --check .` |

```bash
# Create a virtual environment and install the package in editable mode
python -m venv .venv && . .venv/bin/activate && pip install -e . ruff

# Run the tests, the same way the CI does
python -m unittest discover -s tests

# Lint and check formatting
ruff check . && ruff format --check .
```

Pull requests target `main` or an `epic/**` branch. The title carries the release type, for example
`[MINOR] Add the parser`; the types in use are `[MINOR]`, `[PATCH]` and `[NONE]`. The version comes
from the git tag created by the release, so no file holds it.
