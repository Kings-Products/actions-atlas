# Actions Atlas

<p align="center"><img width="380" src="./docs/logo.svg" alt="Actions Atlas"/></p>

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

# Draw the workflows that changed since a git ref, as Mermaid in Markdown
actions-atlas flow path/to/repo --base origin/main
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
| `--repository` | `owner/name` of the repository, in GitHub's shape: an owner starting with a letter or digit, a repository other than `.` and `..` (exit code 2 for any other form); default is the `origin` remote of the folder, when the folder is the root of its git repository |
| `--config` | Config file, with handoff rules and the `exclude` list; default is `actions-atlas.yml` or `.actions-atlas.yml` at the repo root |

Exit code 2 means a usage error (not a folder, invalid config, malformed `--repository`); exit code 1
means the output could not be written (a missing folder for `-o`, a closed pipe). A file that cannot be
read never fails the run: it is listed in `skipped` with the reason, which includes a file nested
more than 200 levels deep and a file whose processing failed unexpectedly.

YAML is read with the YAML 1.2 rules GitHub uses, not the YAML 1.1 of most libraries: `on`, `off`,
`yes` and `no` stay text, `0755` is the number 755, and only `true` and `false` (in the casings the
core schema allows) are booleans. A plain `=` is text, a `<<` key is an ordinary key (merge keys are
not part of YAML 1.2 and GitHub's parser does not enable them), and a `null` key is spelt `null`. A YAML anchor that refers to its own node, or aliases that expand into
more than 500,000 values, send the file to `skipped`; `.nan` and `.inf` become the text `.nan`,
`.inf`, `-.inf` since JSON has no such numbers.

Trust model: the folder is read, never run. The files are parsed as data and nothing in them is
executed. The only program started is `git`, to read the remote, the tags and the commit. Each call
switches off `core.fsmonitor` and the hooks path, takes no optional lock, never fetches missing objects
(`GIT_NO_LAZY_FETCH`) and allows no transport, so a `.git/config` that names a program (a monitor, hooks,
the ssh command of a partial clone's remote) does not get it run. Tests cover the monitor setting and
the partial clone case; other configuration is not audited. Git's refusal to open a repository owned by
another user stays on.

### What is read

| Source | Key in the model |
|---|---|
| Every `action.yml` / `action.yaml`, except below `.git`, `node_modules`, `__tests__`, `fixtures`, `testdata` (the `exclude` key of the config replaces that list, see below; `.git` is always left out) | `actions`, keyed as described below |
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
| `actions.<key>` | `name`, `description`, `inputs`, `outputs`, `runs`, `type` (`composite`, `docker`, `node`, `unknown`), `using` (`runs.using`, trimmed; `runs` keeps it as written), `source`, `requirements` (`kind` `env` or `permission`, `name`, `text`, see Requirements below) |
| `workflows.<key>` | `name`, `on` (raw), `triggers`, `reusable`, `scope` (`shared` or `repository`, see Shared and repository workflows below), `os`, `permissions`, `concurrency`, `jobs`, `source`, `leading_comment`, `handoffs` |
| `workflows.<key>.jobs.<id>` | The job as written, plus `os` (derived; the model holds it apart from the raw job): `linux`, `windows`, `macos`, `expression`, `none` (calls a reusable workflow) or `unknown` (a label that names no system) |
| `workflows.<key>.handoffs` | `edges` (`from`, `to`, `files`, `values`, and `uncertain` when true), `exits` and `entries` (`job`, `kind`, `name`, `via`, `if` for run artifacts, and `uncertain` when true) |
| `used_by` | `action:<key>` or `workflow:<key>` to the sorted list of workflows and actions of the same repository that use it |
| `skipped` | `path`, `kind` (`action` or `workflow`), `reason` |

Notes:

- `leading_comment` is the `#` block before the first key, or the one right after `name:`. A paragraph
  that opens like a licence notice (`Copyright (c) ...`, `SPDX-License-Identifier:`, `Licensed under ...`)
  or a generated-file notice (`This file is auto-generated`, `DO NOT EDIT`), and editor directives, are
  dropped; a description that merely mentions those words stays. It is null when there is none.
- A reference is local when `uses` is `./path`, or `owner/repo/path@ref` with `owner/repo` equal to the
  repository name.
- `edges` link a job to a job it waits for when the consumer reads `needs.<job>.outputs.<name>` of a
  job it lists in `needs`, or downloads an artifact that job uploaded. For artifacts, the producer can
  be any job in the consumer's `needs` chain, direct or not; the edge starts at the job that uploads.
  Job ids and output names match without regard to case, as GitHub contexts do, in the dotted and the
  `['bracket']` forms; so do `inputs.x` and `inputs['x']`.
- A download takes an upload only when it can run after it: the uploading job is in the downloading
  job's `needs` chain, or it is the same job and the download step comes later. Jobs that run in
  parallel hand nothing to each other, so the upload stays an exit.
- A `download-artifact` step that reads another run (it gets a `github-token` and a `run-id` other
  than `${{ github.run_id }}`, or a `repository` other than this one or `${{ github.repository }}`;
  a literal `run-id` or `${{ github.event.workflow_run.id }}` is another run even in this repository)
  takes none of this run's artifacts and makes no edge. It is an `entry` of kind `run-artifact`, named
  by its `name`, else its `pattern`, else its `artifact-ids`, else `*`. The action reads `run-id` and
  `repository` only together with a `github-token`, so without one the step reads this run. The entry
  is `uncertain` when the run is only known at run time (a `run-id` or `repository` that is an
  expression, such as a step output, which may well be the current run).
- `artifact-ids` takes only what it can be traced to: an item `${{ needs.<job>.outputs.<x> }}`
  whose output is exactly `${{ steps.<id>.outputs.artifact-id }}` of an upload step with that `id` in
  that job. Any other id takes no file, and an upload nothing else downloads stays an exit.
- `actions/upload-artifact/merge` is a download of its `pattern` (default `*`) followed by an upload of
  its `name` (default `merged-artifacts`).
- Artifact names that hold `${{ ... }}` expressions are matched by these rules, in this order (the
  same list heads `_flow.py`):
  1. `artifact-ids` takes the upload an id traces to, and nothing else.
  2. A download with no `name` and no `pattern` takes every upload.
  3. A name that is exactly `${{ needs.<job>.outputs.<x> }}` is read as the text that job output
     holds, on both sides (in the called workflow's own jobs when it is written there). Then each
     `${{ matrix.<k> }}` becomes the value of `k` in every combination of that job's
     `strategy.matrix`: an `include` row extends the combinations it agrees with, or is one more
     combination, and a literal `exclude` removes the ones it matches. A key with any expression or
     non-text value, an `include` that is an expression, an `include` or `exclude` that names a
     matrix key the name does not use, or more than 64 combinations is left as written, and so is a
     `pattern`, which is neither traced nor expanded. A name written in a called workflow is read
     there, with that workflow's own matrix and `env` (a job `env` key that is not plain text hides
     the workflow's), before the caller sees it; what it leaves unresolved is never read against the
     caller and matches only as `uncertain`. The text the caller passes through `with:` is the
     caller's own, and is read there.
  4. The same expression on both sides is one artifact; it does not cover globs. It is certain when
     its value is the same for the whole run (`github.*` except `job` and `action*`, `needs.*`,
     `inputs.*`, `vars.*`, an `env` key of the workflow that no job redefines, a `matrix` key defined
     in the same way in both jobs) and always inside one job, and `uncertain` otherwise (`steps.*`,
     `runner.*`, `github.job`, job `env`, an expression with no reference to read such as
     `toJSON(matrix)`).
  5. Names without an expression match when equal; a `pattern` follows glob rules.
  6. Otherwise an expression stands for any text, so a name or pattern that some text could satisfy is
     an `uncertain` match, unless a `*` of the pattern covers the expression (`digests-*` takes
     `digests-${{ x }}` for certain). A name that is only expressions matches nothing else.
  7. A download named by an output of the uploading job that cannot be read (the job calls a
     workflow, or sets the output from a local action) takes that job's uploads, `uncertain`.
  Rare patterns are left as a guess instead of being traced further.
- `uncertain` is `true` (and absent otherwise) on an edge when a file was matched only by rules 4 (not
  shared), 6 or 7, on a `run-artifact` exit whose name holds an expression or that such a match takes
  (it stays an exit, so the guess never hides it), and on an entry from another run that is only known
  at run time: each rests on a guess about a value known only when the workflow runs.
- An `exit` is a file leaving the run: an uploaded artifact no job downloads (`run-artifact`) or a step
  matched by a rule. An `entry` is a file brought into the run by a rule, or by a download of another run. `via` is the local action a
  rule names (`action:` rules, whether the step is in a job or inside another action), else `step` for
  a step written in the job, else the local composite action that holds the step; `workflow <key>` for a
  called local workflow. Uploads inside local composite actions and called workflows are attributed to
  the calling job, with `${{ inputs.x }}` resolved from the caller's `with`, then the input default.

### Shared and repository workflows

The site lists the workflows other repositories can call apart from the ones that only serve the
repository itself, in the sidebar and in the catalog:

| Workflow | Listed under | Usage example |
|---|---|---|
| Declares `workflow_call` | Shared workflows | Yes |
| Any other trigger only | Repository workflows | No |
| Marked with `# atlas: repository` | Repository workflows, even with `workflow_call` | No |

The mark is for a workflow that is callable only so that the repository's own workflows can share it.
It is written exactly like this, alone on an unindented line, before the first key or right after a
one-line `name:`. It never shows in the description; a mark with other text on its line is not
recognised and does show there:

```yaml
# atlas: repository
name: pipeline
```

A repository that shares no workflow keeps a single "Workflows" list.

### Requirements

`actions.<key>.requirements` lists what the caller must provide besides inputs: environment variables
and `GITHUB_TOKEN` permissions. Precision comes before recall, so they come only from the description:
a sentence with a need word (`needs`, `requires`, `expects` or `must have`, whole words) that is not
negated by `no`, `not`, `never`, `neither`, `without`, `nothing`, `none` or `n't` among the three words
before it or the word after it. What follows the need word, up to the end of its clause (`;`, `, not`,
`but not`, `, then`, `and sets`, `and exports`, `and writes`, or `that`, `which`, `who`), is read for:

- an `UPPER_SNAKE_CASE` variable, when the same text also has the word `environment` or `env`;
- a permission written as `scope: level` (a real `GITHUB_TOKEN` scope, level `read` or `write`,
  backticks optional).

Each item keeps its whole sentence as `text`, so "A or B" is shown as the author wrote it.

### Handoff rules

Built-in rules cover `gh release upload`, `actions/upload-pages-artifact`, `actions/deploy-pages` and
`softprops/action-gh-release` with `files`. A repository adds its own in `actions-atlas.yml` or
`.actions-atlas.yml` at its root (or with `--config`); they are added to the built-in ones.

```yaml
handoffs:
  - action: git/release-publish   # a local action: its key, short name or folder path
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

A rule names a local action by its key, by its short name (the folder below a top-level `actions/` or
`.github/actions/`) or by its folder path, so it keeps matching when a same-named sibling turns every
key into a full path. A key or a folder path wins over a short name, so a root `publish/` and an
`actions/publish/` are each named by their own path. A rule that names an action whose file could not be
read is ignored: that file is already in `skipped`. A name that matches two actions (`publish` when both `actions/publish` and
`.github/actions/publish` exist) or none is a usage error that lists the candidates; spell the folder
path to pick one.

Each rule sets exactly one of `action`, `uses`, `run`, plus `role`, `kind` and `name`; `uses` has no
`@ref`, and every field is text. A misspelt top-level key (they are `handoffs` and `exclude`), an unknown rule
field, a value of the wrong type or a file that is not valid UTF-8 is a usage error (exit code 2).

### Excluded folders

```yaml
exclude:          # replaces the default list: node_modules, __tests__, fixtures, testdata
  - node_modules
  - examples/legacy
```

Each entry is a folder name, which is skipped at any depth, or a path from the repository root
(`examples/legacy`), which is skipped only there. A single name written `./examples` or `examples/`
is also a path from the root, so only the top-level `examples` is skipped. An empty list excludes nothing, `.git` is always left
out, and an entry that is empty, absolute or holds `.` or `..` is a usage error. Only the search for
`action.yml` files uses the list; the workflows folder is always read.

## The `flow` command

```bash
actions-atlas flow <repo> --base <git ref> [-o FILE]
```

Compares the working tree of `<repo>` with the version at `--base` and draws the workflows that changed
as vertical Mermaid flowcharts in Markdown, ready for a pull request comment. Everything comes from
the YAML; no model is involved. The output is empty (exit code 0) when no workflow changed. An unknown
ref, or a folder that is not the root of a git repository, is a usage error (exit code 2).

Only `.github/workflows` is read, on both sides, with workflow discovery alone: no `action.yml`, no
config file, no handoffs (so `--repository` and `--config` do not exist here). Both sides follow the
same rules: regular files only (a symlink is never read), at most 500 files, 1 MiB per file and 8 MiB
in all, nothing written to disk. A file beyond a cap is reported as unreadable on every run, even when
it did not change: its content is not read, so it cannot be compared. Each file is a workflow of its
own, keyed by its whole name: `a.yml` and `a.yaml` are two workflows.

| What changed | How it is shown |
|---|---|
| A workflow added or removed | Every job is drawn as new or removed |
| A job added or removed | One box, labelled `new` or `removed`; a removed job keeps its old edges, dashed |
| A job's display name, `needs`, `if`, `runs-on`, called workflow, `with`, `secrets`, `permissions`, `strategy` or environment | One amber box labelled `renamed`, `needs`, `condition`, `runner`, `called workflow`, `inputs`, `secrets`, `permissions`, `matrix`, `environment` (`needs: a` and `needs: [a]` are equal) |
| Any other key of a job (`env`, `timeout-minutes`, `container`, `services`, `concurrency`, `defaults`, `outputs`, `continue-on-error`, ...) | The same box, labelled `settings` |
| A workflow's `on` | The workflow is changed and its trigger node is amber, labelled `trigger changed` |
| A workflow's `name`, `permissions`, `env`, `concurrency`, `defaults` or any other top-level key | A line under the heading: "Workflow-level changes: permissions, env." |
| A workflow file renamed with the same name, jobs, triggers and workflow-level keys | One entry, "renamed from `<old file>`", not a removal plus an addition |
| A file whose extension changed together with its content (`w.yml` to `w.yaml`) | One renamed workflow, compared as such |
| A workflow file that cannot be read on either side (invalid YAML, over a cap, ...) | Never shown as removed or new: "could not be read" with the reason in the Markdown and on stderr; a file that is identical on both sides is not reported |
| A job's steps | An amber box holding the steps, top to bottom: `new`, `removed`, `moved`, or what changed (`name`, `version v3 -> v4`, `action`, `inputs`, `condition`, `script`, `env`, `settings`); runs of unchanged steps collapse into one node, and a job with more than 12 step nodes shows the first 12 and `+N more` |

Formatting and comments are not changes. Values are compared by a fingerprint that tells `true` from `1`
and `1` from `"1"`. It feeds a hash value by value, without rendering the whole tree as text, and a text
over 64 characters is hashed once per fingerprint however many aliases repeat it, so the work follows the
number of values, which the YAML reader caps at 500,000.
Steps are paired between the two versions by identical content first (in order: the common start and
end, then the longest common run, then a greedy pairing past a size cap), then by `id`, `name`, action
without its version, and last by position among what is left (only between steps of the same kind), so
a version bump is a change and not a removal plus an addition, and removing the first of two identical
steps removes the first. A version label shortens only a 40-character commit SHA; when the two texts
would read the same it says just `version`.

Each diagram starts with the trigger, then one node per job in `needs` order: the name in bold, what it
does (the called workflow file, the action of a single-step job, or the step count) and the change. A
`needs` that names no job of the file the job is written in (a job removed since is not one) is
written `needs unknown job` on that job. An edge into a job
that needs several others is drawn only from those the others do not already imply (A, B, B needs A:
only B), and carries a label only when its target has an `if`: `if released == 'true'` (the
`needs.<job>.outputs.` and `github.event.` prefixes are dropped, the markers only when the text is one
single expression, 60 characters at most), on the first incoming edge only. A state is always written
in words as well as drawn: green stroke for new, amber for changed, red dashed for removed; only strokes
are set, so the colours read in GitHub's light and dark themes.

Limits: at most 5 workflows are drawn, the rest are listed by name in a `<details>`; a workflow with
more than 500 jobs, or a diagram over Mermaid's 50,000 characters or 500 edges, becomes a list of its
changed jobs; the whole output stays under GitHub's 65,536-character comment limit.

Trust model: names, conditions and refs are untrusted text. Node ids are generated (`j1`, `j2s1`), text
only appears inside quoted labels after every character other than letters, digits, spaces and
`.,/+=:'-` is written as a numeric entity, and a colon before `//` too (so no quote, bracket, tag,
`%%{` directive, `scheme://` link, mention or issue reference survives), and headings use Markdown code
spans. The base version is read as git objects with the same hardened calls as above: never checked out
and never written to disk; only regular files directly inside `.github/workflows` are taken, symlinks and
submodules are skipped, a ref that git cannot read completely (a failed read, a missing object) is a usage
error and never an empty version, and nothing from the repository is run.

### Comment on pull requests

The `flow-comment` action runs `flow` on a pull request and keeps the result in one comment.

```yaml
name: Workflow flow
on: pull_request

permissions:
  contents: read
  pull-requests: write

# One run per pull request: a newer push replaces the one in progress, so two runs never race to
# create the comment.
concurrency:
  group: workflow-flow-${{ github.event.pull_request.number }}
  cancel-in-progress: true

jobs:
  flow:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: Kings-Products/actions-atlas/actions/flow-comment@<ref>
```

| Input | Meaning |
|---|---|
| `base` | Git ref to compare against; default: see "The base" below |
| `github-token` | Token that writes the comment; default `${{ github.token }}` |
| `python-version` | Python that runs the engine; default `3.13` (installed without changing the job's own Python) |

- Only the `pull_request` event is supported. `pull_request_target` is refused with an error: it checks out the
  base branch, not the pull request, and runs with a write token, so there is nothing safe to draw.
- One comment per pull request. It starts with a hidden marker and is only recognised when the token's own
  login wrote it (`GITHUB_TOKEN`, a personal token or a GitHub App token), so a marker pasted by someone else is
  ignored. It is created on the first change, updated only when its text differs, and rewritten to
  "No workflow changes." when the flow disappears; nothing is posted when there never was a change. If several
  comments of ours exist (two runs raced), the oldest is updated and the others are deleted.
- The comment ends with a small line saying which commit it was drawn for. That line is ignored when deciding
  whether the text changed, so a push that changes no workflow writes nothing. When a run fails before drawing,
  the existing comment gets one line on top saying that the last run failed for that commit and the drawing
  below may be out of date; the next good run removes it. A failed run never creates a comment.
- A body that would pass GitHub's 65,536 characters (marker, flow and footer together) is replaced by a note
  pointing to the job summary, which always holds the full Markdown.
- On a pull request from a fork the token is read-only: the Markdown goes to the job summary only, with a
  notice, and the job stays green. A token refused with 401, or with 403 that is not a rate limit, is treated
  the same way. A rate limit, a server error or a network failure is retried (3 attempts, a short wait between
  them) for reads, updates and deletes, never for the request that creates the comment; if it still fails the
  job fails.
- The identity of the token is asked of GraphQL. When it does not answer, only the workflow's own token (the
  default `github-token`) falls back to `github-actions[bot]`; any other token fails the job instead of guessing
  whose comments to edit.

### The base

- When HEAD is a merge commit whose second parent is the pull request head (what `pull_request` checks out by
  default), the base is its first parent: the base branch as it was when GitHub made the merge.
- When HEAD is the pull request head itself (a checkout of `github.event.pull_request.head.sha`), the base is the
  merge base of HEAD with `origin/<base branch>`, or with the base commit the event reports when that branch is not
  in the checkout.
- Any other HEAD fails with a message instead of drawing "No workflow changes.".
- The `base` input replaces all of this when it resolves to a commit of the checkout. A shallow clone is fine as
  long as the commit needed is in it; otherwise the job fails and asks for `fetch-depth: 0`.

### Security

The workspace is the pull request's, so nothing in it may run with the token at hand: every child process (git,
pip, the engine) starts in a temporary folder (under `RUNNER_TEMP` when set), with no `GH_TOKEN` in its
environment, and Python runs isolated (`-I`), the script itself included, so a `pip.py` or `sitecustomize.py`
in the workspace is never imported. git is called by its absolute path with fsmonitor, hooks and protocols off.
A child's stderr goes to the log between `::stop-commands::` lines with a random token, so nothing a pull request
wrote in it can issue a workflow command; the `::error::` annotation carries only one escaped line of it.

### How it runs

- The engine is installed from the action's own checkout, in a virtual environment under the temporary folder,
  so the action and the engine are always the same version and the caller's repository is not touched. That
  checkout has no git history, which hatch-vcs needs to compute the version, so the install sets
  `SETUPTOOLS_SCM_PRETEND_VERSION` (the reported version is `0.0.0+flowcomment`).
- The logic is in `actions/flow-comment/flow_comment.py` (standard library only); `action.yml` only sets up Python
  (`update-environment: false`, the step's `python-path` is passed to the script) and calls it.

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
