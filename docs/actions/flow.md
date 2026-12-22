# The flow command

Compares the working tree with a git ref and draws the workflows that changed as vertical Mermaid
flowcharts, in Markdown that is ready for a pull request comment.

```bash
actions-atlas flow path/to/repo --base origin/main
```

The output is empty when no workflow changed. Options and exit codes are in the
[command line reference](../reference/cli.md#flow).

## What is compared

Only `.github/workflows` is read, on both sides: no `action.yml`, no configuration file, no handoffs.

| Rule | Detail |
|---|---|
| Files | Regular files only; a symlink is never read |
| Caps | 500 files, 1 MiB per file, 8 MiB in all. A file beyond a cap is reported as unreadable on every run |
| Names | `a.yml` and `a.yaml` are two workflows |
| Ignored | Formatting and comments. `true`, `1` and `"1"` are different values |

## How changes are shown

| What changed | How it is shown |
|---|---|
| A workflow added or removed | Every job drawn as new or removed |
| A job added or removed | One box labelled `new` or `removed`; a removed job keeps its old edges, dashed |
| A job's display name, `needs`, `if`, `runs-on`, `uses`, `with`, `secrets`, `permissions`, `strategy` or `environment` | An amber box labelled `renamed`, `needs`, `condition`, `runner`, `called workflow`, `inputs`, `secrets`, `permissions`, `matrix` or `environment` |
| Any other key of a job (`env`, `timeout-minutes`, `container`, `outputs`, ...) | The same box, labelled `settings` |
| A job's steps | An amber box holding the [steps](#steps) |
| A workflow's `on` | An amber trigger node labelled `trigger changed`, and "Workflow-level changes: trigger." under the heading |
| A workflow's `name`, `permissions`, `env`, `concurrency`, `defaults` or another top-level key | A line under the heading: "Workflow-level changes: permissions, env." |
| A file renamed with the same content | One entry, "renamed from" the old file |
| A file whose extension changed along with its content (`w.yml` to `w.yaml`) | One renamed workflow |
| A file that cannot be read on either side | "could not be read" with the reason, also on stderr; never shown as new or removed. When it replaces a file of the same name with the other extension, "renamed from" the old file is added. Not reported when identical on both sides |

`needs: a` and `needs: [a]` are equal.

## Steps

| Step | Label |
|---|---|
| Added or removed | `new`, `removed` |
| Changed | `name`, `version v3 -> v4`, `action`, `inputs`, `condition`, `script`, `env`, `settings` |
| Reordered | `moved` |
| Unchanged | Runs of unchanged steps collapse into one node |

Steps are paired between the two versions by identical content first, then by `id`, `name`, action
without its version, and last by position among steps of the same kind. So a version bump is a change,
not a removal plus an addition. A version label shortens only a 40-character commit SHA.

## Reading a diagram

| Element | Meaning |
|---|---|
| Top node | The trigger |
| Box | A job: name, what it does (called workflow, the action of a single step, or the step count) and the change |
| Order | Jobs follow `needs` |
| Edge | A `needs`. One that other edges already imply is not drawn (up to 300 jobs) |
| Edge label | The job's `if`, on its first incoming edge, without a leading `github.event.` and the `needs.<job>.outputs.` prefixes, cut at 60 characters |
| `needs unknown job` | A `needs` that names no job of that file |
| Green, amber, red dashed | New, changed, removed. The state is always written in words too |

## Limits

| Limit | Then |
|---|---|
| More than 5 changed workflows | The rest are listed by name in a collapsed block |
| A workflow with more than 500 jobs, or a diagram over 50,000 characters or 500 edges | A list of its changed jobs |
| More than 12 step nodes in a job | The first 12 and `+N more` |
| Size of the output | Stays under GitHub's 65,536-character comment limit |

## Untrusted text

Names, conditions and refs come from the pull request and are treated as hostile.

| Where | Protection |
|---|---|
| Diagrams | Node ids are generated; text appears only in quoted labels, with everything but letters, digits, spaces and `.,/+=:'-` written as numeric entities. No quote, bracket, tag, directive, link, mention or issue reference survives |
| Headings and lists | Code spans |
| The base version | Read as git objects, never checked out or written to disk. Symlinks and submodules are skipped. A ref that cannot be read completely is an error, never an empty version |

Nothing from the repository is run.
