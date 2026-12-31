# Actions Atlas

<p align="center"><img width="380" src="https://raw.githubusercontent.com/Kings-Products/actions-atlas/main/docs/logo.svg" alt="Actions Atlas"/></p>

[![Version](https://img.shields.io/pypi/v/actions-atlas?label=version&color=orange)](https://pypi.org/project/actions-atlas/)
[![CI](https://img.shields.io/github/actions/workflow/status/Kings-Products/actions-atlas/main.yml?branch=main&event=push&label=CI)](https://github.com/Kings-Products/actions-atlas/actions/workflows/main.yml?query=branch%3Amain)
![Python](https://img.shields.io/badge/python-3.11+-blue?logo=python)
[![Documentation](https://img.shields.io/badge/GitHub_Pages-documentation-8250df?logo=githubpages&logoColor=white)](https://kings-products.github.io/actions-atlas/)
[![License](https://img.shields.io/badge/license-Apache--2.0-brightgreen)](https://github.com/Kings-Products/actions-atlas/blob/main/LICENSE)

A Python command line tool that reads a GitHub Actions repository (its `action.yml` files and reusable
workflows) and generates a static reference documentation site. It also draws what a pull request
changes in the workflows.

See it live: [KingsActions](https://kings-platform.github.io/KingsActions/) and
[Maria Cacau Actions](https://maria-cacau.github.io/Maria-Cacau-Actions/).

<p align="center"><img width="97%" src="https://raw.githubusercontent.com/Kings-Products/actions-atlas/main/docs/assets/demo.gif" alt="Generated site in use: search, a workflow page, its usage and its graph of jobs"/></p>

## Requirements

| Tool | Version |
|---|---|
| Python | 3.11 or newer |

## Install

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

To get that drawing as a comment on every pull request, use the
[flow-comment](https://kings-products.github.io/actions-atlas/actions/flow-comment/) action.

## Documentation

> [!IMPORTANT]
> The [site](https://kings-products.github.io/actions-atlas/) has the complete documentation: getting started,
> features, commands and configuration.

To have an AI set the tool up, give it
[the documentation in one file](https://kings-products.github.io/actions-atlas/llms-full.txt).

## Third-party software

| Name | What for | Licence |
|---|---|---|
| [Jinja](https://github.com/pallets/jinja) | Python dependency: page templates | BSD-3-Clause |
| [PyYAML](https://github.com/yaml/pyyaml) | Python dependency: YAML | MIT |
| [yaml2flow](https://github.com/Kings-Products/yaml2flow) | Python dependency: the job graph of workflow pages; its sheet and script are part of a site | Apache-2.0 |

## Author

<table>
    <tr>
        <td align="center">
            <a href="https://github.com/Gui25Reis">
                <img src="https://avatars1.githubusercontent.com/u/48360732" width="100px;" alt="Gui Reis's profile picture at GitHub"/><br>
                <sub>
                    <b>Gui Reis</b>
                </sub>
            </a>
        </td>
    </tr>
</table>
