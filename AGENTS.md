# Actions Atlas

Python CLI (`actions-atlas`) that reads a GitHub Actions repository (`action.yml` files and reusable
workflows) and generates a static reference site. Package `actions_atlas` under `src/`; `inspect`
prints the JSON model, `build` renders the site.

## Layout

| Module | Role |
|---|---|
| `__init__.py` | The public API (`__all__`): `read_repository`, the model types and enums, `ConfigError` |
| `cli.py` | Argument parsing, the `inspect` command's JSON serialisation and its output (file or stdout) |
| `reader.py` | `read_repository`: runs the steps below and returns a `Model`; `read_with_config` for the CLI, which loads the config once |
| `model.py` | Dataclasses and `StrEnum`s behind the JSON (`RefKind` included); `YamlMapping` marks raw YAML kept as written |
| `_discovery.py` | Finds and parses action and workflow files; `skipped` reasons; runner `os` |
| `_yaml.py` | YAML 1.2 loading (`ParseError`) and conversion to JSON-safe values |
| `_comments.py` | The leading `#` comments of a workflow: its description and the `# atlas: repository` mark |
| `_references.py` | Resolves `uses` to local actions and workflows; `used_by` |
| `_handoffs.py` | Scans jobs, steps, composite actions and called workflows into per-job uploads, downloads, exits and entries |
| `_flow.py` | Decides which downloads take which uploads (`needs` order, tracing of names) and builds a workflow's edges, exits and entries |
| `_names.py` | Reads a job's `strategy.matrix`, `env` and output names into the literal names a name stands for |
| `_artifact_names.py` | Matching of artifact names that hold `${{ }}` expressions or globs |
| `_requirements.py` | What the caller must provide besides inputs: environment variables and token permissions, from the description |
| `_rules.py` | Declarative rule table and the `actions-atlas.yml` config (`host:` included) |
| `_gitinfo.py` | `version`, `ref`, the default branch and the repository name from git; `git_bytes`, the one hardened git call |
| `_flowfiles.py` | The workflow files of one side of `flow` (`working_files`, size and count caps, `drop_unchanged`, `read_side` through workflow discovery, one workflow per whole file name; `Side` holds the readable and the unreadable) |
| `_gitsnapshot.py` | `base_files`: the regular workflow blobs of a git ref, read in memory (no checkout, nothing written; a failed or missing read is a `RefError`) |
| `_flowdiff.py` | `diff_sides`: compares two sides per workflow, job and step (tables of tracked fields, ordered step matching, renames, unreadable files) |
| `_flowdraw.py` | `render_diagram`: one vertical Mermaid flowchart per workflow diff; `escape` is the only way text reaches a label |
| `_flowreport.py` | `render_comment`: headings, legend, size limits and the list fallbacks of the `flow` output |
| `render/__init__.py` | Renderer API: `build_site`, `SiteOptions`, `Style`, `HostConfig`, `HostTheme`, `resolve_ref`, `load_coverage`, `OptionsError` |
| `render/_site.py` | `build_site`: renders into a temporary folder, then publishes it |
| `render/_output.py` | Output-folder safety: refusals, the `.actions-atlas.json` manifest, publishing |
| `render/_yaml_text.py` | YAML text for the usage snippets (plain, quoted or block scalars, verified by a round trip) |
| `render/_options.py` | `SiteOptions`, `Style`, ref resolution and the coverage file |
| `render/_context.py` | `SiteContext`: what every page builder shares (model, links, prose, `uses` resolver) |
| `render/_action.py`, `_workflow.py`, `_catalog.py`, `_sidebar.py` | One builder per page type, returning the typed views |
| `render/_params.py` (inputs, outputs, secrets and requirements rows), `_usage.py`, `_refs.py`, `_steps.py`, `_jobs.py`, `_graph.py`, `_runners.py` | Section builders; `_graph.py` describes the jobs, their `needs` and hand-overs; the library `yaml2flow` draws the graph |
| `render/_views.py` | The dataclasses handed to the templates |
| `render/_llms.py` | `write_llms`: `llms.txt`, `llms-full.txt` and a Markdown copy of each page, written from the same views as the HTML |
| `render/_markdown.py` | Escaping, code spans and fences, and the Markdown forms of `Prose` and `PageLinks` |
| `render/_links.py`, `_names.py`, `_text.py` | Relative links, page names and key grouping, text and inline-code helpers |
| `render/_assets.py`, `_environment.py` | Copying `site.css`, `site.js` (each joined with the sheet and script of `yaml2flow`) and the chosen style (scoped and wrapped for a host page); the Jinja environment |
| `render/_host.py` | `HostPage`: a built page of an existing site used as the template (`--host-page`): reads it once, changes only markers, relative URLs, title, metadata and stylesheet links, finds its menu |
| `render/_menu.py` | The groups as a menu in the host's markup, and `menu.json` |
| `render/_scope.py` | `scope_css`: prefixes every selector with `.actions-atlas`; the dark theme follows the host's marks |
| `../actions/flow-comment/` | Composite action `flow-comment`: `action.yml` sets up Python and runs `flow_comment.py` with `python -I` (standard library only), which resolves the base from the pull request's merge commit, installs the engine from the action's checkout in a temporary folder, runs `flow` and keeps one comment per pull request (no token and no workspace folder for any child process); tested in `tests/test_flow_comment.py` with a fake API and real git repositories |
| `templates/` | `base.html` (a site of its own) and `fragment.html` (inside a host page), one template per page type, `partials/` (macros, sprite) and `sections/` (one per section kind) |
| `static/` | `site.css` (tokens first, labelled sections), `site.js` (small named functions) and `favicon.svg`; `host-reset.css`, `host.css` and `host.js` only reach a site built with `--host-page`: the reset goes before the scoped `site.css`, and `host.js` wraps `site.js` so it sees only the container |

A leading underscore marks a module that is not public API. Tests mirror `src/`: `tests/test_<module>.py`
(without the underscore) covers `src/actions_atlas/[_]<module>.py`, and `tests/render/test_<module>.py`
covers `render/`. `tests/render/support.py` holds the HTML parser, the link checker and `SiteCase`;
`tests/render/chrome.py` finds Chrome and runs a page headless for the browser smoke test.

Templates do presentation only: every value comes from a dataclass in `render/_views.py`. A section is
a `Section(kind, ...)` rendered by `templates/sections/<kind>.html`; a page lists its sections and the
"On this page" list is derived from the same list. Output must stay deterministic (sorted iteration,
no timestamps). Icons are defined once, as a sprite in `partials/icons.html`. Generated pages use no
inline `style=` except computed custom properties, and no inline script beyond the theme init.

Repository-specific knowledge never goes in the package: it belongs in the repo's `actions-atlas.yml`.
Test repositories live in `tests/fixtures/`; small cases are built in a temp folder by `tests/helpers.py`.

## Documentation

| Path | Holds |
|---|---|
| GitHub wiki | The pages of the documentation site, the one home of user documentation; `_Sidebar.md` picks, orders and names them |
| `docs/` | No pages: the program that builds the site (`python -m docs`), its Zensical settings (`config.yml`), `assets/` and `logo.svg`, also the README logo |
| `README.md` | Short entry point that links to the site |
| `CONTRIBUTING.md` | Setup, tests, docs build and publishing, pull requests and releases, for contributors |

| Module of `docs/` | Role |
|---|---|
| `__main__.py` | Gets the wiki (`DOCS_WIKI` or a clone), writes `build/pages` and `build/mkdocs.yml`, runs Zensical |
| `wiki.py` | The sidebar, the conversion of wiki links and the description of each page |
| `checks.py` | Built pages, anchors, links of the README to the site, the pages of the text files, the pointers to them, CLI options and `flow-comment` inputs against the code |
| `theme/main.html` | The line under each title that points an AI to the text of the page |

The site is also published as text ([llms.txt](https://llmstxt.org)) by the `llmstxt` plugin of
Zensical, which `python -m docs` configures from the sidebar: a Markdown copy of each page as
`index.md` beside its HTML, `llms.txt`, `llms-full.txt` and the `describedby` and `alternate` links
of each head. A page with no paragraph under its title fails the build: its first sentence describes
the page in `llms.txt`.

A change of behaviour updates its page in the wiki branch `pr-<number>` of the same PR. The artifact
matching rules of the `Handoffs` page mirror the docstring of `_flow.py` and are not checked. The
checks that need the wiki run in the build, not in the unit tests, which stay offline
(`tests/test_docs*.py`).

## Code standards

- Docstrings: Google style, English, on every public module, class, function and method (one-line
  summary; a discussion only when it adds a why; `Args:`/`Returns:`/`Raises:` when the signature does
  not say it). `ruff` rule group `D` enforces it outside `tests/`.
- A docstring or comment must make sense to someone who opens only that file. Comments only for a
  non-obvious why.
- Closed sets are `enum.StrEnum`s, never string literals: in `model.py` when they reach the JSON, in
  `render/_views.py` when they only drive the page views.
- Shapes we own are `@dataclass`es (frozen/slots where it fits) with `to_dict()`; raw YAML passed
  through untouched stays in plain mappings typed `YamlMapping`.
- YAML is read with YAML 1.2 core rules, as GitHub does: `on`, `off`, `yes` and `no` are text,
  `0755` is 755. Never load workflow or action files with `yaml.safe_load`; use `_yaml.load_yaml`.
- Action keys: the short key (the path below a top-level `actions/` or `.github/actions/`) when it
  is unique; when two or more actions share a short key, each takes its full repository-relative
  folder path. The result never depends on the order files are found in.
- Raw YAML is never edited: derived values (such as a job's `os`) live in typed model fields and are
  merged in `to_dict()`, which returns plain, copied values.
- Imports are relative inside the package. Modules that are not public API start with `_`; the public
  API is exported in `__init__.py` with `__all__`.
- One job per function, named by purpose, with type hints everywhere, `pathlib` for paths and explicit
  named parameters (no `**kwargs` bags). Split a function that mixes parsing, decision and assembly.
- Tests mirror `src/` (one module per source module), names state the behaviour, bodies run Given /
  When / Then separated by blank lines, one behaviour per test.
- JavaScript is tested in a real browser: `tests/render/test_site_js.py` loads built pages in headless
  Chrome with the standard library only (no npm). It is skipped when Chrome is missing, except when
  the `CI` environment variable is set, where a missing Chrome is a failure.
- Accessibility is tested, not assumed: text and control-border tokens keep their WCAG contrast
  (`ContrastTests`), a control changes its label or `aria-pressed` but never both, dialogs have a
  name, and every page keeps its skip link.
- The output folder is never cleaned by guesswork: a build deletes only the files its own manifest
  lists, refuses a folder that is not empty and has no manifest, and refuses the repository folder,
  its parents and any folder holding a file it read. Reproduce deletion bugs only on throwaway copies.

## Commands

- Install: `pip install -e . ruff`
- Tests (same as CI): `python -m unittest discover -s tests`
- Lint: `ruff check . && ruff format --check .` (the CI pins the ruff version)
- Docs: `pip install -e '.[docs]'`, then `DOCS_WIKI=<wiki folder> python -m docs` (output in
  `build/docs-site`)

## Rules

- Everything committed is in English.
- Workflow YAML never holds inline script logic: it only calls reusable workflows and actions. A step
  that needs multi-line shell is a stop-and-ask, not a `run:` block.
- One workflow per PR (`pr.yml`: Verify, Tests, Docs, Workflow flow, Result). Automatic runs only on ready (non-draft) PRs.
  `title-recheck.yml` depends on the job name `Verify` and the step name `PR title`.
- CI runs on PRs to `main` and `epic/**`: work that takes several PRs goes through an epic branch.
- The version comes from git tags (hatch-vcs); never write it in a file.
- The release type is the PR title prefix: `[MAJOR]`, `[MINOR]`, `[PATCH]` or `[NONE]`. The project stays
  on 0.x until the owner decides on 1.0.0: never open a `[MAJOR]` PR without being asked.
- Third-party actions, if ever needed, are pinned by commit SHA with the version in a comment;
  `actions/*` and `Kings-Platform/*` use the tag.
- Comments explain only a non-obvious technical why.
- The job graph is `yaml2flow`. Its ids take the prefix `<page id>-graph`, which the popover id
  depends on. Its theme is the graph section of `static/site.css`. A change to the drawing itself
  belongs in the library.
