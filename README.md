# Actions Atlas

![Language](https://img.shields.io/badge/language-Python-blue?logo=python)
[![License](https://img.shields.io/badge/license-Apache--2.0-brightgreen)](./LICENSE)

A Python command line tool that reads a GitHub Actions repository (its `action.yml` files and reusable
workflows) and generates a static reference documentation site.

`inspect` reads a repository into a JSON model; `build` renders that model as a static site: plain
HTML, one stylesheet and one script, relative links, no external requests.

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

# Build the reference site of a repository
actions-atlas build path/to/repo -o site

# Open it straight from disk (no server needed)
open site/index.html
```

## The `build` command

```bash
actions-atlas build <repo> -o <folder> [--repository owner/name] [--config rules.yml] [--ref REF]
                    [--coverage coverage.json] [--style NAME|FILE.css] [--embed] [--base-url URL]
```

| Option | Meaning |
|---|---|
| `-o`, `--output` | Folder to write the site into (required): missing, empty, or holding an earlier build; see "The output folder" below |
| `--repository`, `--config` | Same as `inspect` |
| `--ref` | Git ref written in the `uses:` snippets and "View source" links. Default: the moving major tag (`N` or `vN`, the release tag's own prefix first) when it exists, else the version tag, else the default branch of the clone, else `main`. "View source" links are written only when the remote is on github.com or unknown |
| `--coverage` | JSON file with test coverage per action; see below. A key that is not an action warns on stderr |
| `--style` | `default`, or the path of a CSS file loaded after the built-in sheet; see below |
| `--embed` | Pages without sidebar and theme toggle (content and "On this page" stay), for an iframe |
| `--base-url` | Make every link absolute under this URL. Relative links already work from `file://` and any sub-path, so leave it out unless a consumer needs absolute links |

The output is deterministic: the same repository and options give byte-identical files.

| Page | Path |
|---|---|
| Catalog with search | `index.html` |
| One per action | `actions/<key>.html` (the root action `.` is `actions/repository-root.html`) |
| One per workflow | `workflows/<key>.html` |

A section with no data is left out of the page and of its "On this page" list. "View source" is left out
when the repository name is unknown.

### The output folder

A build never deletes anything it did not write.

- The site is rendered in a temporary folder first. A page that fails to render, or a path the
  output refuses (see below), stops the build before anything in the output changes. After that the
  new files are copied over, the files of the earlier build that the new one no longer has are
  removed last, and the manifest is rewritten. A failure in the middle of the copy (a full disk, say)
  leaves old and new files side by side, and the manifest already lists both so that the next build
  cleans up. A page renamed only by letter case is the exception: on a disk that ignores case its
  old spelling is the new page, so it is removed just before the copy, and the new spelling is what
  ends up on disk.
- Every file, the manifest included, is written under the short name `.atlas-tmp` in its folder
  and then renamed onto its target, so a hard link to an old file is never written through and a
  failed write leaves the old file. A leftover from a killed build is listed in the manifest and
  removed by the next build; a `.atlas-tmp` of your own is refused, never touched.
- A file that is already in the output, is not listed in the manifest and sits where a new page
  would go is never overwritten: the build stops with exit code 2 and names it.
- The output may be a missing or empty folder, or one that holds an earlier build. A folder with other
  files and no `.actions-atlas.json` is refused (exit code 2): pick an empty folder.
- `.actions-atlas.json` lists every file the build wrote. A rebuild removes exactly those files, then
  the folders it leaves empty; other files in the folder (a `CNAME`, for example) stay. A listed path
  that leaves the folder, or a manifest that is a symbolic link, makes the build stop. A symbolic
  link is never followed: a link where the site needs a file or folder is reported, not written
  through.
- The output may not be the repository folder or one of its parents, nor a folder that holds a file
  the build reads (an action, a workflow, the rules file, the coverage file): exit code 2, nothing
  touched. A folder inside the repository that holds none of them, such as `docs/site`, is fine.

Files the reader leaves out (`skipped`) are listed on stderr, one `actions-atlas: skipped <path>: <reason>` line each.

### Coverage file

A JSON object mapping an action key to an integer percent. An action missing from the file shows no
"Test coverage" entry.

```json
{
  "build": 92,
  "git/tag": 100
}
```

### Styles

The look is a block of CSS custom properties (`--bg`, `--text`, `--accent`, the runner colors, the
fonts) at the top of `assets/site.css`, with a dark variant under `[data-theme="dark"]`.
`--style path/to/theme.css` copies the file to `assets/style.css` and links it after `site.css`, so it
only needs to override the properties it changes:

```css
:root { --accent: #0b6e4f; }
[data-theme="dark"] { --accent: #4fd1a1; }
```

## The `inspect` command

```bash
actions-atlas inspect <repo> [-o model.json] [--repository owner/name] [--config rules.yml]
```

| Option | Meaning |
|---|---|
| `-o`, `--output` | Write the JSON to a file instead of stdout |
| `--repository` | `owner/name` of the repository (exit code 2 for any other form); default is the `origin` remote of the folder, when the folder is the root of its git repository |
| `--config` | Handoff rules file; default is `actions-atlas.yml` or `.actions-atlas.yml` at the repo root |

Exit code 2 means a usage error (not a folder, invalid config, malformed `--repository`); exit code 1
means the output could not be written (a missing folder for `-o`, a closed pipe). A file that cannot be
read never fails the run: it is listed in `skipped` with the reason, which includes a file whose
processing failed unexpectedly.

YAML is read with the YAML 1.2 rules GitHub uses, not the YAML 1.1 of most libraries: `on`, `off`,
`yes` and `no` stay text, `0755` is the number 755, and only `true` and `false` (in the casings the
core schema allows) are booleans. A YAML anchor that refers to its own node, or aliases that expand into
more than 500,000 values, send the file to `skipped`; `.nan` and `.inf` become the text `.nan`,
`.inf`, `-.inf` since JSON has no such numbers.

### What is read

| Source | Key in the model |
|---|---|
| Every `action.yml` / `action.yaml`, except below `.git`, `node_modules`, `__tests__`, `fixtures`, `testdata` | `actions`, keyed as described below |
| Every `.yml` / `.yaml` directly in `.github/workflows/` | `workflows`, keyed by the file name without extension |

An action without `runs.using` and any file that is not valid YAML go to `skipped`. When a folder
holds both `action.yml` and `action.yaml`, or a workflows folder holds both `name.yml` and
`name.yaml`, the `.yml` one is read and the other goes to `skipped`.

Action keys: the short key is the folder below a top-level `actions/` or `.github/actions/`, else the
path from the repo root (`.` for a root action). A short key stays as is while it is unique. When two or
more actions would get the same short key (`actions/x` and `.github/actions/x`, or `actions/tools/x`
and `tools/x`), each of them takes its full repository-relative folder path instead, so adding a
same-named sibling turns a short key into a full path. An action whose key is still taken after that
goes to `skipped`. The keys do not depend on the order files are found in.

### Model

| Key | Content |
|---|---|
| `repository`, `version`, `ref` | `owner/name` or null; highest reachable `X.Y.Z` / `vX.Y.Z` tag or null; commit SHA or null. `version` and `ref` (and `repository` when not given) are null unless the folder is the root of its git repository, not a folder inside one |
| `actions.<key>` | `name`, `description`, `inputs`, `outputs`, `runs`, `type` (`composite`, `docker`, `node`, `unknown`), `using` (`runs.using`, trimmed; `runs` keeps it as written), `source` |
| `workflows.<key>` | `name`, `on` (raw), `triggers`, `reusable`, `os`, `permissions`, `concurrency`, `jobs`, `source`, `leading_comment`, `handoffs` |
| `workflows.<key>.jobs.<id>` | The job as written, plus `os` (derived; the model holds it apart from the raw job): `linux`, `windows`, `macos`, `expression`, `none` (calls a reusable workflow) or `unknown` (a label that names no system) |
| `workflows.<key>.handoffs` | `edges` (`from`, `to`, `files`, `values`), `exits` and `entries` (`job`, `kind`, `name`, `via`, and `if` for run artifacts) |
| `used_by` | `action:<key>` or `workflow:<key>` to the sorted list of workflows and actions of the same repository that use it |
| `skipped` | `path`, `kind` (`action` or `workflow`), `reason` |

Notes:

- `leading_comment` is the `#` block before the first key, or the one right after `name:`; license
  headers and editor directives are dropped. It is null when there is none.
- A reference is local when `uses` is `./path`, or `owner/repo/path@ref` with `owner/repo` equal to the
  repository name.
- `edges` link a job to a job it waits for when the consumer reads `needs.<job>.outputs.<name>` of a
  job it lists in `needs`, or downloads an artifact that job uploaded. For artifacts, the producer can
  be any job in the consumer's `needs` chain, direct or not; the edge starts at the job that uploads.
- Artifact names that hold `${{ ... }}` expressions are matched as patterns: each expression stands for
  any text, on both the upload and the `download-artifact` `name` or `pattern`. An upload with an
  expression is an `exit` only when no download in the workflow can match it, so a name that is only an
  expression matches every download.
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

Each rule sets exactly one of `action`, `uses`, `run`, plus `role`, `kind` and `name`; `uses` has no
`@ref`, and every field is text. A misspelt top-level key (the only one is `handoffs`), an unknown rule
field, a value of the wrong type or a file that is not valid UTF-8 is a usage error (exit code 2).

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
