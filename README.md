# Actions Atlas

<p align="center"><img width="380" src="https://raw.githubusercontent.com/Kings-Products/actions-atlas/main/docs/logo.svg" alt="Actions Atlas"/></p>

![Language](https://img.shields.io/badge/language-Python-blue?logo=python)
[![License](https://img.shields.io/badge/license-Apache--2.0-brightgreen)](https://github.com/Kings-Products/actions-atlas/blob/main/LICENSE)

A Python command line tool that reads a GitHub Actions repository (its `action.yml` files and reusable
workflows) and generates a static reference documentation site. It also draws what a pull request
changes in the workflows.

## Install

Python 3.11 or newer.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install actions-atlas
```

## Quick start

```bash
# Build the reference site of a repository, then open site/index.html
actions-atlas build path/to/repo -o site

# The same repository as a JSON model
actions-atlas inspect path/to/repo -o model.json

# The workflows that changed since a git ref, as Mermaid in Markdown
actions-atlas flow path/to/repo --base origin/main
```

## Workflow changes on pull requests

The `flow-comment` action keeps a diagram of the changed workflows in one comment. It needs
`pull-requests: write` and a checkout with `fetch-depth: 0`. Pin it by commit SHA or release tag.

```yaml
- uses: Kings-Products/actions-atlas/actions/flow-comment@<commit-sha-or-tag>
```

## Documentation

| Page | Content |
|---|---|
| [Getting started](https://kings-products.github.io/actions-atlas/getting-started/) | Install, build, publish on GitHub Pages |
| [Features](https://kings-products.github.io/actions-atlas/features/) | What is read, workflow groups, requirements, handoffs, styles |
| [flow-comment](https://kings-products.github.io/actions-atlas/actions/flow-comment/) | Setup, inputs, security, limits |
| [Command line](https://kings-products.github.io/actions-atlas/reference/cli/) | Commands, options, exit codes |
| [Configuration](https://kings-products.github.io/actions-atlas/reference/configuration/) | `actions-atlas.yml` |
| [JSON model](https://kings-products.github.io/actions-atlas/reference/model/) | Output of `inspect` |

Examples: [KingsActions](https://kings-platform.github.io/KingsActions/) and
[Maria Cacau Actions](https://maria-cacau.github.io/Maria-Cacau-Actions/).

## Contributing

See [CONTRIBUTING.md](https://github.com/Kings-Products/actions-atlas/blob/main/CONTRIBUTING.md).

## License

[Apache-2.0](https://github.com/Kings-Products/actions-atlas/blob/main/LICENSE). See [NOTICE](https://github.com/Kings-Products/actions-atlas/blob/main/NOTICE).
