# Output folder

A build never deletes or overwrites a file it did not write.

## Which folders are accepted

| Folder given to `-o` | Result |
|---|---|
| Missing or empty | Accepted |
| Holds an earlier build | Accepted and updated |
| Holds other files and no `.actions-atlas.json` | Refused |
| The repository folder or one of its parents | Refused |
| Holds a file the build reads (action, workflow, configuration, coverage) | Refused |
| Inside the repository, holding none of those (such as `docs/site`) | Accepted |

A refusal exits with code 2 and changes nothing.

## Rebuilding

`.actions-atlas.json` lists every file the build wrote.

| Case | What happens |
|---|---|
| A listed file the new build no longer has | Removed, then the folders left empty |
| A file that is not listed, such as `CNAME` | Stays |
| A file that is not listed where a new page would go | The build stops and names it |
| A symbolic link where the site needs a file or folder | Reported, never written through |
| A listed path that leaves the folder, or a manifest that is a symbolic link | The build stops |

## Failures

| Guarantee | Detail |
|---|---|
| A page that fails to render changes nothing | The site is rendered in a temporary folder first |
| A failed write leaves the old file | Each file is written as `.atlas-tmp` next to its target, then renamed onto it |
| An interrupted copy is cleaned up later | Old and new files may sit side by side, and the manifest lists both until the next build |

A `.atlas-tmp` file of your own is refused, never touched.

## Pages

| Page | Path |
|---|---|
| Catalog with search | `index.html` |
| One per action | `actions/<key>.html`; the root action is `actions/repository-root.html` |
| One per workflow | `workflows/<key>.html` |

Keys that would name the same file (they differ only in letter case, for example) get a numbered
path. The build also writes `assets/` and an empty `.nojekyll`. A section with no data is left out of
the page and of its "On this page" list.
