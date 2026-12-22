# Configuration file

`actions-atlas.yml` or `.actions-atlas.yml` at the root of the repository (the first one found), or
any file given with `--config`. It is optional. Used by `build` and `inspect`.

```yaml title="actions-atlas.yml"
handoffs:
  - uses: acme/fetch-release
    role: entry
    kind: release-asset
    name: previous release
exclude:
  - node_modules
  - examples/legacy
```

| Key | Content |
|---|---|
| `handoffs` | Rules added to the built-in ones, see [Handoff rules](../features/handoffs.md#add-your-own) |
| `exclude` | [Folders left out](#excluded-folders) of the search for actions |

Another top-level key, a value of the wrong type or a file that is not valid UTF-8 is a usage error
(exit code 2).

## Excluded folders

By default `node_modules`, `__tests__`, `fixtures` and `testdata` are skipped. `exclude` **replaces**
that list.

| Entry | Skips |
|---|---|
| `legacy` | Every folder named `legacy`, at any depth |
| `examples/legacy` | That path from the repository root |
| `./examples` or `examples/` | Only the top-level `examples` |
| An empty list | Nothing |

`.git` is always skipped. An entry that is empty, absolute, holds a backslash or has a `.` or `..`
part (other than a leading `./`) is a usage error. The list applies only to the search for
`action.yml` files: the workflows folder is always read.
