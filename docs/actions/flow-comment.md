# flow-comment

An action that draws the workflows a pull request changes and keeps the drawing in one comment. It
runs [`actions-atlas flow`](flow.md), reads only the YAML and involves no AI model.

## What the comment looks like

A pull request bumps `actions/checkout` in one job and adds a `publish` job:

**`release`, changed**<br>
<small>`.github/workflows/release.yml`</small>

```mermaid
flowchart TD
    classDef changed stroke:#bf8700,stroke-width:3px;
    classDef added stroke:#2da44e,stroke-width:3px;
    t0(["push: main"])
    subgraph j1["<b>test</b><br/>steps changed"]
        direction TB
        j1s1["<b>actions/checkout</b><br/>version v6 -#62; v7"]
        j1s2["1 step unchanged"]
        j1s1 --> j1s2
    end
    j2["<b>build</b><br/>2 steps"]
    j3["<b>publish</b><br/>1 step<br/>new"]
    t0 --> j1
    j1 --> j2
    j2 -->|"if github.ref == 'refs/heads/main'"| j3
    class j3 added;
    class j1s1,j1 changed;
```

Legend: green = new, amber = changed.<br>
<small>Drawn for commit `1a2b3c4`</small>

## Set up

```yaml title=".github/workflows/flow.yml"
name: Workflow flow
on: pull_request

permissions:
  contents: read
  pull-requests: write

# A newer push replaces the run in progress,
# so two runs never race to create the comment.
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
      - uses: Kings-Products/actions-atlas/actions/flow-comment@<commit-sha>
```

The action has no tag yet: pin it by commit SHA until the first release.

The engine is installed from the action's own checkout, so the action and the engine are always the
same version. Your job's Python and `PATH` are not changed.

## Inputs

| Input | Default | Meaning |
|---|---|---|
| `base` | See [The base](#the-base) | Git ref to compare against |
| `github-token` | `${{ github.token }}` | Token that writes the comment |
| `python-version` | `3.13` | Python that runs the engine |

## Permissions

| Permission | For |
|---|---|
| `contents: read` | Checking out the repository |
| `pull-requests: write` | Writing the comment |

## The comment

| Situation | What happens |
|---|---|
| First workflow change | The comment is created |
| Later push, different drawing | The comment is updated |
| Later push, same drawing | Nothing is written; the commit line at the bottom is ignored in the comparison |
| The changes are gone | The comment says "No workflow changes." |
| There never was a change | Nothing is posted |
| Two runs raced and left two comments | The oldest is updated, the others are deleted |
| A run fails before drawing | An existing comment gets a warning on top, removed by the next good run. A failed run never creates a comment |
| The drawing does not fit in a comment | A note points to the job summary, which holds the full Markdown |
| Pull request from a fork | The token is read-only: the Markdown goes to the job summary only, and the job stays green |
| The token is refused (401, or 403 that is not a rate limit) | The Markdown is in the job summary, and the job stays green |
| Rate limit, server error or network failure | Reads, updates and deletes are tried 3 times; creating is never repeated. Then the job fails |

Only a comment written by the token's own login counts, so a marker pasted by someone else is
ignored. When GitHub does not say who the token is, the default token is taken as
`github-actions[bot]`; with any other token the job fails instead of guessing.

## The base

| Checked out | Base |
|---|---|
| The merge commit of the pull request (what `pull_request` checks out) | Its first parent: the base branch when GitHub made the merge |
| The head of the pull request (`github.event.pull_request.head.sha`) | The merge base with `origin/<base branch>`, or with the base commit of the event when that branch is not there |
| The head, when the base branch already holds it | No comparison: a notice, and the comment stays as it is |
| Anything else | The job fails, instead of reporting no changes |

The `base` input replaces all of this when it names a commit of the checkout. A shallow clone works
when it holds the commit needed; otherwise the job fails and asks for `fetch-depth: 0`.

## Security

| Guarantee | How |
|---|---|
| Nothing from the pull request runs with the token | git, pip and the engine start in a temporary folder, without the token in their environment |
| A `pip.py` or `sitecustomize.py` in the workspace is never imported | Python runs isolated (`-I`), the action's own script included |
| Only the variables git, venv and pip need reach them | `PIP_*` passes whole (index, proxy, certificates); anything else of the job stays out |
| git configuration cannot start a program | git is called by absolute path with fsmonitor, hooks and protocols off |
| Log output cannot issue workflow commands | A child's errors are printed with workflow commands stopped; the error annotation carries one escaped line |
| Names in the drawing cannot inject anything | See [Untrusted text](flow.md#untrusted-text) |

These rules prevent accidental leaks. They are not a sandbox: a malicious build dependency could still
read the memory or environment of the job.

## Limits

| Limit | Detail |
|---|---|
| git settings given only through `GIT_CONFIG_COUNT` | Not passed on. Set `safe.directory` in the global git configuration instead |
| Events | Only `pull_request`. `pull_request_target` is refused: it checks out the base branch and runs with a write token, so there is nothing safe to draw |
| Forks | No comment, job summary only |
| Size | See [the limits of `flow`](flow.md#limits) |
