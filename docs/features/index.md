# What is read

| Source | Key in the model |
|---|---|
| Every `action.yml` or `action.yaml`, outside the [excluded folders](../reference/configuration.md#excluded-folders) | `actions`, see [Action keys](#action-keys) |
| Every `.yml` or `.yaml` directly in `.github/workflows/` | `workflows`, the file name without extension |

## Action keys

| Case | Key | Example |
|---|---|---|
| Below a top-level `actions/` or `.github/actions/` | The path below it | `actions/git/tag` is `git/tag` |
| Anywhere else | The path from the repository root | `tools/lint` is `tools/lint` |
| At the root of the repository | `.` | |
| Two or more actions would get the same short key | Each takes its full folder path | `actions/x` and `.github/actions/x` |

So adding a same-named sibling turns a short key into a full path. The keys do not depend on the order
the files are found in.

## Skipped files

A file that cannot be used never fails the run. It is listed in `skipped` with the reason.

| File | Why it is skipped |
|---|---|
| Not valid YAML, or not a mapping | It cannot be parsed |
| An action without `runs.using` | It cannot run |
| `action.yaml` next to `action.yml`, or `name.yaml` next to `name.yml` | The `.yml` one is read |
| An action whose key is still taken after using the full path | Keys are unique |
| Nested more than 200 levels deep | Limit |
| A YAML anchor that contains itself, or aliases that expand into more than 500,000 values | Limit |
| Anything that fails unexpectedly while being processed | The error is the reason |

## Descriptions of workflows

A workflow's description is the `#` comment block before the first key, or the one right after a
leading `name:`. These are left out of it:

| Dropped | Examples |
|---|---|
| Licence notices | A paragraph that opens with `Copyright (c)`, `SPDX-License-Identifier:`, `Licensed under` |
| Generated-file notices | A paragraph that opens with `This file is auto-generated`, or holds `DO NOT EDIT` |
| Editor and linter directives | `yaml-language-server`, `yamllint`, `zizmor`, `shellcheck`, `vim` |
| Separator lines and the [repository mark](shared-workflows.md#the-mark) | `# -----` |

A description that only mentions those words stays. A line with only `#`, or a separator line, ends a
paragraph; an empty line does not, so keep a `#` line between a licence notice and the description.

## How YAML is read

Files are read with the YAML 1.2 rules GitHub uses, not the YAML 1.1 of most libraries.

| Written | Read as |
|---|---|
| `on`, `off`, `yes`, `no` | Text |
| `true`, `false` | Booleans, only in the casings the core schema allows |
| `0755` | The number 755 |
| `=` | Text |
| `<<` | An ordinary key: GitHub does not enable merge keys |
| A `null` key | `null` |
| `.nan`, `.inf`, `-.inf` | Text, since JSON has no such numbers |

## Trust model

The folder is read, never run: files are parsed as data and nothing in them is executed.

The only program started is `git`, to read the remote, the tags and the commit. Every call:

- switches off `core.fsmonitor` and the hooks path,
- takes no optional lock,
- never fetches missing objects and allows no transport.

So a `.git/config` that names a program (a monitor, hooks, the ssh command of a partial clone's
remote) does not get it run. Tests cover the monitor setting and the partial clone case; other
configuration is not audited. Git's refusal to open a repository owned by another user stays on.
