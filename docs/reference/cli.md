# Command line

```bash
actions-atlas [--version] <command> <repo> [options]
```

| Command | Does |
|---|---|
| [`build`](#build) | Builds the reference site |
| [`inspect`](#inspect) | Prints the repository as a [JSON model](model.md) |
| [`flow`](#flow) | Draws the workflows that changed since a git ref |

`<repo>` is the folder of the repository. Run `actions-atlas <command> --help` for the built-in help.

## build

```bash
actions-atlas build path/to/repo -o site
```

| Option | Meaning |
|---|---|
| `-o`, `--output` | Folder of the site (required), see [Output folder](output.md) |
| `--repository` | As in [`inspect`](#inspect) |
| `--config` | As in [`inspect`](#inspect) |
| `--ref` | Git ref written in `uses:` snippets and "View source" links, see [the default ref](#the-default-ref) |
| `--coverage` | JSON file with test coverage per action, see [Coverage file](coverage.md) |
| `--style` | `default`, or a CSS file loaded after the built-in one, see [Styles](../features/styles.md#styles) |
| `--embed` | Pages without sidebar and theme toggle, see [Embedding](../features/styles.md#embedding) |
| `--base-url` | Makes every link absolute under this URL |

### The default ref

Without `--ref`, the first that exists wins:

1. The moving major tag of the highest version (`N` or `vN`, the version tag's own prefix first).
2. The highest version tag (`X.Y.Z` or `vX.Y.Z`) reachable from `HEAD`.
3. The default branch recorded in the clone (`origin/HEAD`).
4. `main`.

"View source" links are written only when the repository name is known and the `origin` remote is on
github.com or absent. Without a repository name, snippets use `./` paths.

## inspect

```bash
actions-atlas inspect path/to/repo -o model.json
```

| Option | Meaning |
|---|---|
| `-o`, `--output` | Write the JSON to a file instead of stdout |
| `--repository` | `owner/name`, used to recognise the repository's own references. Default: the `origin` remote, when `<repo>` is the root of its git repository |
| `--config` | [Configuration file](configuration.md). Default: the one at the repository root |

## flow

```bash
actions-atlas flow path/to/repo --base origin/main
```

| Option | Meaning |
|---|---|
| `--base` | Git ref to compare against (required) |
| `-o`, `--output` | Write the Markdown to a file instead of stdout |

`<repo>` must be the root of a git repository. See [The flow command](../actions/flow.md).

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success, also when some files were skipped |
| 1 | The output could not be written (a missing folder for a file, a full disk, a closed pipe) |
| 2 | Usage error: not a folder, invalid configuration, malformed `--repository`, unusable output folder, style or coverage file, unknown git ref |

A file that cannot be read never fails the run, see [Skipped files](../features/index.md#skipped-files).
