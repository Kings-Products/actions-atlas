# Handoffs

A handoff is work that moves between jobs, or in and out of a run. Workflow pages show them, and the
[JSON model](../reference/model.md#handoffs) lists them.

| Handoff | Meaning |
|---|---|
| Edge | A job takes an artifact or an output of a job it waits for |
| Exit | Something leaves the run: an artifact no job downloads, or a step matched by a [rule](#rules) |
| Entry | Something comes into the run: a step matched by a rule, or a download from another run |

## Edges

An edge exists when a job:

- reads `needs.<job>.outputs.<name>` of a job it lists in `needs`, or
- downloads an artifact that a job in its `needs` chain (direct or not) uploaded.

Job ids, output names and input names match without regard to case, in the dotted and the
`['bracket']` forms.

A download takes an upload only when it can run after it: the uploading job is in the downloading
job's `needs` chain, or it is the same job and the download step comes later. Jobs that run in
parallel hand nothing to each other, so the upload stays an exit.

Uploads inside local composite actions and called workflows count for the calling job, with
`${{ inputs.x }}` resolved from the caller's `with`, then from the input's default.

`actions/upload-artifact/merge` is a download of its `pattern` (default `*`) followed by an upload of
its `name` (default `merged-artifacts`).

## Downloads from another run

A `download-artifact` step reads another run when it gets a `github-token` and one of the values
below. It then takes none of this run's artifacts, makes no edge and is listed as an entry.

| Given | Another run |
|---|---|
| `repository` | A literal name of another repository |
| `run-id` | A literal number, or `${{ github.event.workflow_run.id }}` |
| `run-id` or `repository` as another expression | Possibly: the entry is uncertain. `${{ github.run_id }}` and `${{ github.repository }}` are this run |

Without a `github-token` the action ignores `run-id` and `repository`, so the step reads this run. The
entry is named by the step's `name`, else `pattern`, else `artifact-ids`, else `*`.

## Matching artifact names

Names that hold `${{ ... }}` are matched by these rules. The first one that applies answers.

| # | Case | Match |
|---|---|---|
| 1 | `artifact-ids` | Only the upload an id traces to. An item must be `${{ needs.<job>.outputs.<x> }}`, and that output exactly `${{ steps.<id>.outputs.artifact-id }}` of an upload step of that job |
| 2 | A download with no `name` and no `pattern` | Every upload |
| 3 | Job outputs and matrix values in a name | Replaced by their text first, then compared ([how](#how-names-are-expanded)) |
| 4 | The same expression on both sides | One artifact (globs are not covered). Certain when the value is the [same for the whole run](#values-shared-by-the-whole-run), and always inside one job; uncertain otherwise |
| 5 | Names with no expression | Equal names match; a `pattern` follows glob rules |
| 6 | Any other expression | It stands for any text: uncertain, unless a `*` of the pattern covers it (`digests-*` takes `digests-${{ x }}` for certain). A name made only of expressions matches nothing else |
| 7 | A name from an output that cannot be read (the job calls a workflow, or a local action sets it) | All uploads of that job, uncertain |

### How names are expanded

- A name that is exactly `${{ needs.<job>.outputs.<x> }}` is read as the text of that output, on both
  sides.
- Each `${{ matrix.<k> }}` then becomes the value of `k` in every combination of the job's
  `strategy.matrix`, with `include` and a literal `exclude` applied.
- It is left as written when a key holds an expression or a non-text value, when `include` or
  `exclude` cannot be applied, or past 64 combinations.
- A `pattern` is neither traced nor expanded.
- A name written in a called workflow is read with that workflow's own matrix and `env`. What stays
  unresolved there is never read against the caller, so it matches only as uncertain. Text the caller
  passes in `with:` is read in the caller.

### Values shared by the whole run

| Same for the whole run | Not |
|---|---|
| `github.*` except `job` and `action*`, `needs.*`, `inputs.*`, `vars.*` | `github.job`, `steps.*`, `runner.*` |
| An `env` key of the workflow that no job redefines | A job's `env` |
| A `matrix` key defined the same way in both jobs | An expression with no reference to read, such as `toJSON(matrix)` |

### Uncertain

A handoff marked `uncertain` rests on a guess about a value known only when the workflow runs.

| Marked | When |
|---|---|
| An edge | Its files matched only by rule 4 (value not shared), 6 or 7 |
| A run artifact exit | Its name holds an expression, or only such a match takes it. It stays an exit, so the guess never hides it |
| An entry from another run | The run is only known at run time |

## Rules

A rule says that a step sends something out of the run or brings something in.

| Built in | Role | Kind |
|---|---|---|
| A `run` script with `gh release upload` | Exit | `release-asset` |
| `actions/upload-pages-artifact` | Exit | `pages` |
| `actions/deploy-pages` | Exit | `pages` |
| `softprops/action-gh-release` with `files` | Exit | `release-asset` |

### Add your own

Declare them in the [configuration file](../reference/configuration.md). They are added to the
built-in ones.

```yaml title="actions-atlas.yml"
handoffs:
  - action: git/release-publish   # a local action: key, short name or folder path
    input: asset-path             # optional: only when the step sets this input
    role: exit                    # exit or entry
    kind: release-asset           # free text shown on the pages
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

| Field | Required | Meaning |
|---|---|---|
| `action`, `uses`, `run` | Exactly one | What the step is matched by |
| `role` | Yes | `exit` or `entry` |
| `kind` | Yes | Any text |
| `name` | Yes | What is handed over |
| `input` | No | A `with` input the step must set |

Every field is text. An unknown field or a wrong type is a usage error.

### Naming a local action

| Rule | Detail |
|---|---|
| Accepted names | The key, the short name (the folder below a top-level `actions/` or `.github/actions/`) or the folder path |
| Precedence | A key or folder path wins over a short name |
| Two actions match, or none | Usage error that lists the candidates |
| The action's file could not be read | The rule is ignored: the file is already in `skipped` |
