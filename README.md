# Actions Atlas

![Language](https://img.shields.io/badge/language-Python-blue?logo=python)
[![License](https://img.shields.io/badge/license-Apache--2.0-brightgreen)](./LICENSE)

A Python command line tool that reads a GitHub Actions repository (its `action.yml` files and reusable
workflows) and generates a static reference documentation site.

The project is at an early stage: the package, the CI and the release flow are in place, but the
`build` command is not implemented yet and exits with code 2.

## Requirements

| Item | Version |
|---|---|
| Python | 3.11 or newer |
| Dependencies | PyYAML, Jinja2 (installed with the package) |

## Usage

```bash
# Install from a clone of the repository
pip install .

# Print the installed version
actions-atlas --version

# Build the reference site of a repository (not implemented yet, exits with code 2)
actions-atlas build path/to/repo -o site
```

## Development

| Task | Command |
|---|---|
| Install in editable mode | `pip install -e .` |
| Run the tests | `python -m unittest discover -s tests` |
| Lint | `ruff check .` |
| Check formatting | `ruff format --check .` |

```bash
# Create a virtual environment and install the package in editable mode
python -m venv .venv && . .venv/bin/activate && pip install -e . ruff

# Run the tests, the same way the CI does
python -m unittest discover -s tests

# Lint and check formatting
ruff check . && ruff format --check .
```

Pull requests target `main` or an `epic/**` branch. The title carries the release type, for example
`[MINOR] Add the parser`; the types in use are `[MINOR]`, `[PATCH]` and `[NONE]`. The version comes
from the git tag created by the release, so no file holds it.
