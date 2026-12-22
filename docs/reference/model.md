# JSON model

What [`inspect`](cli.md#inspect) prints and what the site is built from. There is no release yet, so
the format may still change.

| Key | Content |
|---|---|
| `repository` | `owner/name`, or null |
| `version` | Highest `X.Y.Z` or `vX.Y.Z` tag reachable from `HEAD`, or null |
| `ref` | Commit SHA, or null |
| `actions` | [Actions](#actions) by [key](../features/index.md#action-keys) |
| `workflows` | [Workflows](#workflows) by file name without extension |
| `used_by` | `action:<key>` or `workflow:<key>` to the sorted list of its users in the same repository, written the same way |
| `skipped` | `path`, `kind` (`action` or `workflow`), `reason` |

`version`, `ref` and a `repository` that was not given are null unless the folder is the root of its
git repository.

A reference is local when `uses` is `./path`, or `owner/repo/path@ref` with the repository's own name.

## Actions

| Key | Content |
|---|---|
| `name`, `description` | Text, or null |
| `inputs`, `outputs`, `runs` | As written |
| `type` | `composite`, `docker`, `node` or `unknown` |
| `using` | `runs.using`, trimmed |
| `source` | Path of the file from the repository root |
| `requirements` | `kind` (`env` or `permission`), `name`, `text`; see [Requirements](../features/requirements.md) |

## Workflows

| Key | Content |
|---|---|
| `name` | Text, or null |
| `on` | As written |
| `triggers` | Event names |
| `reusable` | Whether it declares `workflow_call` |
| `scope` | `shared` or `repository`, see [Shared and repository workflows](../features/shared-workflows.md) |
| `os` | Distinct [systems](#job-systems) of its jobs |
| `permissions`, `concurrency` | As written |
| `jobs` | Each job as written, plus `os` |
| `source` | Path of the file from the repository root |
| `leading_comment` | [Description from the comments](../features/index.md#descriptions-of-workflows), or null |
| `handoffs` | [Handoffs](#handoffs) |

### Job systems

| `os` | Meaning |
|---|---|
| `linux`, `windows`, `macos` | Read from the `runs-on` labels |
| `expression` | A label is a `${{ }}` expression |
| `none` | No `runs-on`, such as a job that calls a reusable workflow |
| `unknown` | No label names a system |

## Handoffs

See [Handoffs](../features/handoffs.md) for what each one means.

| Key | Fields |
|---|---|
| `edges` | `from`, `to`, `files`, `values`, and `uncertain` when true |
| `exits` | `job`, `kind`, `name`, `via`, `if` (run artifacts with a condition), and `uncertain` when true |
| `entries` | Same as `exits` |

| `kind` | What it is |
|---|---|
| `run-artifact` | An artifact of the run, or one read from another run |
| `release-asset`, `pages` | From the [built-in rules](../features/handoffs.md#rules), or a rule of your own |
| Any other text | From a rule of your own |

| `via` | Where the step is |
|---|---|
| `step` | Written in the job |
| A local action's key | Inside that composite action, or the action an `action:` rule names |
| `workflow <key>` | Inside a called local workflow |
