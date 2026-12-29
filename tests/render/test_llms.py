import re
import textwrap
import unittest
from pathlib import Path
from urllib.parse import unquote

from actions_atlas.render import SiteOptions, build_site
from render.support import FULL_FILES, SiteCase, read_page

_LINK = re.compile(r"(?<!\\)\[(?:\\.|[^\]\\])*\]\(([^)\s]*)\)")
_FENCED = re.compile(r"^(`{3,})[^\n]*\n.*?^\1$", re.MULTILINE | re.DOTALL)


def markdown_targets(path: Path) -> list[str]:
    """Targets of the links of a Markdown file that lead inside the site."""
    text = _FENCED.sub("", path.read_text(encoding="utf-8"))
    return [target for target in _LINK.findall(text) if "://" not in target]


FACT_FILES = {
    "actions/all/action.yml": """
        name: all
        description: >-
          Does it all. Needs the environment variable GH_TOKEN. Requires contents: write.
        inputs:
          who: {description: Who, required: true, default: me}
          old: {description: Gone soon, deprecationMessage: Use who instead, default: "  lead  two  "}
        outputs:
          result: {description: What came out, value: "${{ steps.a.outputs.result }}"}
        runs:
          using: composite
          steps:
            - name: Fetch
              id: a
              uses: actions/checkout@v4
              if: github.ref == 'x'
            - name: Upload it
              uses: actions/upload-artifact@v4
              with: {name: report, path: out}
            - run: make all
              shell: bash
        """,
    "actions/big/action.yml": "name: big\nruns: {using: composite, steps: [{run: echo, shell: bash}]}\ninputs:\n"
    + "".join(f"  plain{n}: {{description: P{n}}}\n" for n in range(9))
    + "".join(f"  app-k{n}: {{description: A{n}}}\n" for n in range(4))
    + "".join(f"  web-k{n}: {{description: W{n}}}\n" for n in range(4)),
    "actions/one/action.yml": """
        name: one
        description: One input
        inputs:
          only: {description: The only one}
        runs: {using: composite, steps: [{uses: ./actions/all, with: {who: x}}]}
        """,
    "actions/dock/action.yml": """
        name: dock
        runs: {using: docker, image: Dockerfile, args: [a, b], entrypoint: /go.sh}
        """,
    "actions/js/action.yml": """
        name: js
        runs: {using: node20, main: dist/index.js, post: dist/post.js}
        """,
    "actions/legacy/action.yml": """
        name: legacy
        description: Deprecated, use all instead
        runs: {using: composite, steps: [{run: echo, shell: bash}]}
        """,
    "actions/dead/action.yml": """
        name: dead
        description: Deprecated. Nothing takes its place.
        runs: {using: composite, steps: [{run: echo, shell: bash}]}
        """,
    "actions/git/tag/action.yml": """
        name: tag
        runs: {using: composite, steps: [{run: echo, shell: bash}]}
        """,
    ".github/workflows/call-me.yml": """
        name: call-me
        on:
          workflow_call:
            inputs:
              level: {type: number, required: true, description: How much}
            secrets:
              must: {required: true, description: Needed}
              may: {description: Not needed}
            outputs:
              made: {value: "${{ jobs.build.outputs.made }}", description: Made it}
        permissions: {contents: read}
        jobs:
          build:
            runs-on: [self-hosted, linux]
            permissions: {packages: write}
            strategy:
              fail-fast: false
              matrix: {os: [a, b]}
            environment: prod
            timeout-minutes: 7
            outputs: {made: "${{ steps.x.outputs.made }}"}
            steps:
              - id: x
                run: echo made=1 >> $GITHUB_OUTPUT
              - uses: actions/upload-artifact@v4
                if: failure()
                with: {name: "logs-${{ matrix.os }}", path: log}
              - uses: ./actions/all
                with: {who: x}
          ship:
            needs: build
            if: success()
            runs-on: windows-latest
            steps:
              - uses: actions/download-artifact@v4
                with: {pattern: "logs-*"}
              - run: gh release upload v1 file
          remote:
            needs: ship
            uses: other/repo/.github/workflows/x.yml@v1
            with: {a: b}
            secrets: inherit
          local:
            needs: ship
            uses: ./.github/workflows/leaf.yml
            secrets: {token: "${{ secrets.T }}"}
        """,
    ".github/workflows/leaf.yml": """
        name: leaf
        on: {workflow_call: {}}
        jobs:
          one:
            runs-on: macos-latest
            steps:
              - uses: actions/upload-artifact@v4
                with: {name: leafy, path: p}
        """,
    ".github/workflows/nightly.yml": """
        name: nightly
        on: [push, schedule]
        jobs:
          fetch:
            runs-on: ubuntu-latest
            strategy:
              matrix: "${{ fromJSON(inputs.m) }}"
            steps:
              - uses: actions/download-artifact@v4
                with: {name: seed, github-token: t, run-id: "123"}
              - uses: actions/download-artifact@v4
                with: {name: maybe, github-token: t, run-id: "${{ inputs.run }}"}
              - uses: actions/upload-artifact@v4
                if: always()
                with: {name: extra, path: p}
              - uses: actions/upload-artifact@v4
                with: {name: "x-${{ env.WHO }}", path: p}
              - name: Tag it
                uses: ./actions/git/tag
              - name: Away
                uses: actions/cache@v4
          build:
            needs: fetch
            runs-on: ubuntu-latest
            steps:
              - uses: actions/upload-artifact@v4
                with: {name: "pkg-${{ env.V }}", path: p}
          use:
            needs: build
            runs-on: ubuntu-latest
            steps:
              - uses: actions/download-artifact@v4
                with: {name: "pkg-${{ inputs.v }}"}
          go:
            uses: ./.github/workflows/call-me.yml
            with: {level: 1}
        """,
}

HOSTILE_FILES = {
    "actions/a-[b]*c/action.yml": """
        name: x
        description: D
        runs: {using: composite, steps: [{run: echo, shell: bash}]}
        """,
    "actions/user/action.yml": """
        name: user
        description: "Uses a-[b]*c, &amp; and ~~struck~~ & co."
        runs:
          using: composite
          steps:
            - {name: "# boom [l](u)", run: echo, shell: bash}
            - {name: "- item *x*", uses: "./actions/a-[b]*c"}
        """,
    ".github/workflows/w*[x]<y>.yml": """
        on: push
        jobs:
          "j*0":
            runs-on: x
            steps: [{run: echo}]
          "j*1 <b>":
            needs: "j*0"
            runs-on: x
            steps:
              - {name: "## H | ~~s~~ &amp;", run: echo}
              - {name: "*y* [z]", uses: "./actions/a-[b]*c"}
        """,
}


class LlmsSiteTests(SiteCase):
    def setUp(self):
        super().setUp()
        self.site = self.build(FULL_FILES)

    def read_text(self, path: str, site: Path | None = None) -> str:
        return ((site or self.site) / path).read_text(encoding="utf-8")

    def test_every_page_has_a_markdown_copy(self):
        pages = {p.relative_to(self.site).with_suffix("") for p in self.site.rglob("*.html")}
        copies = {p.relative_to(self.site).with_suffix("") for p in self.site.rglob("*.md")}

        self.assertEqual(copies, pages)

    def test_the_index_lists_every_page_under_its_group(self):
        index = self.read_text("llms.txt")

        self.assertTrue(index.startswith("# tools\n\n> "))
        self.assertIn("[All pages in one file](llms-full.txt)", index)
        self.assertIn("[Repository on GitHub](https://github.com/acme/tools)", index)
        headings = re.findall(r"^## (.+)$", index, re.MULTILINE)
        self.assertEqual(
            headings, ["Catalog", "Actions", "Shared workflows", "Repository workflows"]
        )
        self.assertIn("- [build](actions/build.md): Builds. Use git/tag after it.", index)
        listed = {t for t in markdown_targets(self.site / "llms.txt") if t.endswith(".md")}
        self.assertEqual(
            listed, {p.relative_to(self.site).as_posix() for p in self.site.rglob("*.md")}
        )

    def test_the_full_file_holds_the_pages_in_the_order_of_the_index(self):
        full = self.read_text("llms-full.txt")
        listed = [
            target for target in markdown_targets(self.site / "llms.txt") if target.endswith(".md")
        ]

        titles = [self.read_text(path).splitlines()[0] for path in dict.fromkeys(listed)]

        self.assertEqual(re.findall(r"^# .+$", _FENCED.sub("", full), re.MULTILINE), titles)

    def test_every_link_of_every_markdown_file_resolves(self):
        files = [*self.site.rglob("*.md"), *self.site.glob("llms*.txt")]

        broken = [
            f"{path.name} -> {target}"
            for path in files
            for target in markdown_targets(path)
            if not (path.parent / unquote(target)).is_file()
        ]

        self.assertEqual(broken, [])

    def test_an_action_page_tells_what_its_html_tells(self):
        page = self.read_text("actions/build.md")

        for expected in (
            "- `target` (required): Where to build",
            "- `mode` (optional, default `fast`): Build mode",
            "- `path` (value `${{ steps.b.outputs.path }}`): Built file",
            "```yaml\n- uses: acme/tools/actions/build@main\n  with:\n",
            "1. Compile (uses, external)\n    - uses [actions/checkout@v4](",
            "    - `if: always()`",
            "- Workflow: [ci](../workflows/ci.md)",
        ):
            with self.subTest(expected):
                self.assertIn(expected, page)

    def test_a_workflow_page_tells_each_job_once(self):
        page = self.read_text("workflows/ci.md")

        for expected in (
            "- `token` (required): A token",
            "- Workflow default: `contents: read`",
            "### test\n\n- Runs on: `windows-latest` (Windows)\n- Needs: build\n",
            "- Condition: `if: github.event_name == 'push'`",
            "Receives:\n\n- from build: file `dist`",
            "- Calls: reusable workflow [leaf](leaf.md)",
        ):
            with self.subTest(expected):
                self.assertIn(expected, page)
        self.assertEqual(page.count("### test\n"), 1)
        self.assertNotIn("<", page.replace("\\<", ""))

    def test_the_head_and_the_title_point_to_the_text(self):
        page = read_page(self.site, "actions/build.html")

        (index,) = page.find("link", rel="describedby")
        (copy,) = page.find("link", rel="alternate")
        self.assertEqual(index.attrs["href"], "../llms.txt")
        self.assertEqual(copy.attrs["href"], "build.md")
        self.assertIn(
            "Reading with an AI? This page as Markdown · All pages in one file", page.text()
        )

    def test_a_base_url_prefixes_the_links_of_the_text(self):
        site = self.build(FULL_FILES, base_url="https://host.test/docs")

        self.assertIn("(https://host.test/docs/actions/build.md)", self.read_text("llms.txt", site))
        page = read_page(site, "index.html")
        (index,) = page.find("link", rel="describedby")
        self.assertEqual(index.attrs["href"], "https://host.test/docs/llms.txt")

    def test_an_embedded_page_keeps_the_head_links_without_the_line(self):
        site = self.build(FULL_FILES, embed=True)

        page = read_page(site, "actions/build.html")

        self.assertTrue((site / "llms.txt").is_file())
        self.assertEqual(len(page.find("link", rel="describedby")), 1)
        self.assertNotIn("Reading with an AI?", page.text())

    def test_switched_off_there_is_no_text_file_line_or_head_link(self):
        site = self.build(FULL_FILES, llms=False)

        self.assertEqual([*site.rglob("*.md"), *site.rglob("*.txt")], [])
        page = read_page(site, "actions/build.html")
        self.assertEqual(page.find("link", rel="describedby"), [])
        self.assertNotIn("Reading with an AI?", page.text())

    def test_the_same_repository_gives_the_same_files(self):
        model = self.read(FULL_FILES, repository="acme/tools")

        self.assertEqual(self.tree(self.build_model(model)), self.tree(self.build_model(model)))

    def test_a_rebuild_without_an_action_removes_its_markdown_copy(self):
        model = self.read(FULL_FILES, repository="acme/tools")
        site = self.build_model(model)
        del model.actions["node"]

        build_site(model, site, SiteOptions(), self.root.name)

        self.assertFalse((site / "actions" / "node.md").exists())
        self.assertNotIn("node", self.read_text("llms.txt", site))

    def test_the_catalog_page_holds_the_line_too(self):
        page = read_page(self.site, "index.html")

        self.assertIn("Reading with an AI?", page.text())

    def test_repository_text_cannot_break_the_structure(self):
        site = self.build(
            {
                "actions/odd/action.yml": """
                    name: odd
                    description: "## Not a heading | <b>"
                    inputs:
                      "a|b": {description: "```", default: "`x`"}
                    runs: {using: composite, steps: [{run: "echo '```'", shell: bash}]}
                    """
            }
        )

        page = self.read_text("actions/odd.md", site)

        self.assertIn("\\## Not a heading \\| \\<b>", page)
        self.assertIn("- `a|b` (optional, default `` `x` ``): \\`\\`\\`", page)
        self.assertEqual(
            re.findall(r"^#+ .+$", _FENCED.sub("", page), re.MULTILINE),
            ["# odd", "## Usage", "## Inputs (1)", "## Steps (1)"],
        )


class LlmsSectionTests(SiteCase):
    def test_required_inputs_are_listed_before_optional_ones(self):
        site = self.build(
            {
                "actions/two/action.yml": """
                    name: two
                    inputs:
                      later: {description: L}
                      first: {description: F, required: true}
                    runs: {using: composite, steps: [{run: echo, shell: bash}]}
                    """
            }
        )

        page = (site / "actions/two.md").read_text(encoding="utf-8")

        self.assertIn("- `first` (required): F\n- `later` (optional): L\n", page)

    def test_the_things_one_job_passes_on_are_separated_by_commas(self):
        site = self.build(
            {
                ".github/workflows/w.yml": """
                    on: push
                    jobs:
                      a:
                        runs-on: ubuntu-latest
                        steps:
                          - uses: actions/upload-artifact@v4
                            with: {name: one, path: p}
                          - uses: actions/upload-artifact@v4
                            with: {name: two, path: p}
                      b:
                        needs: a
                        runs-on: ubuntu-latest
                        steps:
                          - uses: actions/download-artifact@v4
                            with: {name: one}
                          - uses: actions/download-artifact@v4
                            with: {name: two}
                    """
            }
        )

        page = (site / "workflows/w.md").read_text(encoding="utf-8")

        self.assertIn("- from a: file `one`, file `two`\n", page)


class LlmsFactTests(SiteCase):
    """One repository with every section and trait; each fact is one line of its Markdown."""

    def setUp(self):
        super().setUp()
        model = self.read(FACT_FILES, repository="acme/tools")
        model.version = "v1.2.0"
        self.site = self.build_model(model, coverage={"all": 80})

    def assert_lines(self, path: str, facts: str) -> None:
        lines = (self.site / path).read_text(encoding="utf-8").split("\n")
        for fact in textwrap.dedent(facts).strip("\n").split("\n"):
            with self.subTest(page=path, fact=fact):
                self.assertIn(fact, lines)

    def assert_block(self, path: str, block: str) -> None:
        text = (self.site / path).read_text(encoding="utf-8")
        self.assertIn(textwrap.dedent(block).strip("\n") + "\n", text)

    def test_the_catalog_tells_its_summary_folders_and_marks(self):
        self.assert_lines(
            "index.md",
            r"""
            # tools
            8 actions · 3 workflows (2 shared) · v1.2.0
            ## Actions (8)
            ### Top level
            ### git/
            - [all](actions/all.md): Does it all. Needs the environment variable GH_TOKEN. Requires contents: write. (2 inputs)
            - [big](actions/big.md) (17 inputs)
            - [dead](actions/dead.md): Deprecated. Nothing takes its place. (Deprecated)
            - [legacy](actions/legacy.md): Deprecated, use all instead (Deprecated, use all)
            - [one](actions/one.md): One input (1 input)
            - [git/tag](actions/git/tag.md)
            ## Shared workflows (2)
            - [call-me](workflows/call-me.md) (1 input)
            ## Repository workflows (1)
            - [nightly](workflows/nightly.md) (push, schedule)
            """,
        )

    def test_the_index_tells_its_summary_and_groups(self):
        self.assert_lines(
            "llms.txt",
            r"""
            > 8 actions · 3 workflows (2 shared) · v1.2.0
            [All pages in one file](llms-full.txt) · [Repository on GitHub](https://github.com/acme/tools)
            - [all](actions/all.md): Does it all. Needs the environment variable GH_TOKEN. Requires contents: write.
            - [git/tag](actions/git/tag.md)
            ## Shared workflows
            ## Repository workflows
            """,
        )

    def test_an_action_tells_its_header_parameters_and_requirements(self):
        self.assert_lines(
            "actions/all.md",
            r"""
            # all
            Action
            Does it all. Needs the environment variable GH_TOKEN. Requires contents: write.
            - Version: v1.2.0
            - Test coverage: 80%
            - Runs: composite
            - View source: [actions/all/action.yml](https://github.com/acme/tools/blob/v1.2.0/actions/all/action.yml)
            ## Usage
            Required inputs are filled; optional inputs are commented with their default.
            Workflow step:
                who: me  # required
                # old: '  lead  two  '
            ## Inputs (2)
            - `who` (required, default `me`): Who
            - `old` (optional, deprecated, default `   lead  two   `): Gone soon
              - Deprecated: Use who instead
            ## Outputs (1)
            - `result` (value `${{ steps.a.outputs.result }}`): What came out
            ## Requirements (2)
            Provided by the caller besides inputs.
            - `GH_TOKEN` (Environment variable): Needs the environment variable GH_TOKEN.
            - `contents: write` (Token permission): Requires contents: write.
            ## Used by (2)
            - Action: [one](one.md)
            - Workflow: [call-me](../workflows/call-me.md)
            """,
        )

    def test_an_action_tells_its_steps(self):
        self.assert_block(
            "actions/all.md",
            r"""
            ## Steps (3)

            1. Fetch (uses, external)
                - uses [actions/checkout@v4](https://github.com/actions/checkout)
                - `if: github.ref == 'x'`
            2. Upload it (uses, external)
                - uses [actions/upload-artifact@v4](https://github.com/actions/upload-artifact)
            3. make all (run, inline script)
            """,
        )

    def test_a_long_list_of_inputs_tells_every_group_and_folded_line(self):
        self.assert_lines(
            "actions/big.md",
            r"""
                # plain0:
                # web-k3:
            All inputs are optional.
            ### General (9)
            ### app-\* (4)
            ### web-\* (4)
            - `plain8` (optional): P8
            - `app-k3` (optional): A3
            - `web-k3` (optional): W3
            """,
        )

    def test_a_lone_input_and_a_local_step_are_told(self):
        self.assert_lines(
            "actions/one.md",
            r"""
            All inputs are optional.
            - `only` (optional): The only one
            1. [all](all.md) (uses, action in this repo)
            """,
        )

    def test_container_and_node_actions_tell_their_type_and_entry_point(self):
        self.assert_lines(
            "actions/dock.md",
            r"""
            Docker action
            ## Entry point
            - `image`: `Dockerfile`
            - `entrypoint`: `/go.sh`
            - `args`: `a, b`
            """,
        )
        self.assert_lines(
            "actions/js.md",
            r"""
            Node action
            - `main`: `dist/index.js`
            - `post`: `dist/post.js`
            """,
        )

    def test_a_deprecated_action_tells_its_replacement_or_message(self):
        self.assert_lines(
            "actions/legacy.md",
            r"""
            Action · Deprecated
            **Deprecated.** Use [all](all.md) instead.
            Same step with all:
            ## See Also
            - Action: [all](all.md)
            """,
        )
        dead = (self.site / "actions/dead.md").read_text(encoding="utf-8")
        # The banner and the description of the page both hold the message.
        self.assertEqual(dead.split("\n").count("Deprecated. Nothing takes its place."), 2)

    def test_a_shared_workflow_tells_its_header_interface_and_permissions(self):
        self.assert_lines(
            "workflows/call-me.md",
            r"""
            Shared workflow
            - Trigger: workflow_call
            - Jobs: 4
            - Runners: Linux: self-hosted, linux; Windows: windows-latest
            Required inputs and secrets are filled; optional ones are commented with their default. Permissions are the union of what the jobs declare.
            Caller job:
                  must: ${{ secrets.MUST }}  # required
            ## Inputs (1)
            - `level` (required, type `number`): How much
            ## Secrets (2)
            - `must` (required): Needed
            - `may` (optional): Not needed
            ## Outputs (1)
            - `made` (value `${{ jobs.build.outputs.made }}`): Made it
            ## Permissions
            Each job's own permissions are under Jobs.
            - Workflow default: `contents: read`
            - Caller grants: `contents: read`, `packages: write`
            - Workflow: [nightly](nightly.md)
            """,
        )

    def test_a_job_tells_every_setting(self):
        self.assert_block(
            "workflows/call-me.md",
            r"""
            ### build

            - Runs on: `self-hosted, linux` (Linux)
            - Needs: —
            - Permissions: `packages: write`
            - Matrix · os: `["a", "b"]`
            - Fail fast: `false`
            - Environment: `prod`
            - Timeout: `7 min`
            - Outputs · 1:
              - `made`: `${{ steps.x.outputs.made }}`

            Steps:

            1. echo made=1 >> $GITHUB_OUTPUT (run)
            2. actions/upload-artifact@v4 (`if: failure()`)
            3. [all](../actions/all.md)

            Passes on:

            - to ship: file `logs-${{ matrix.os }}`
            - out · kept in the run: `report`, via action [all](../actions/all.md)

            ### ship

            - Runs on: `windows-latest` (Windows)
            - Needs: build
            - Condition: `if: success()`
            """,
        )
        self.assert_block(
            "workflows/call-me.md",
            r"""
            Receives:

            - from build: file `logs-${{ matrix.os }}`

            Passes on:

            - out · attached to a release: `files attached to the release`, via a step of this job

            ### remote

            - Calls: reusable workflow [other/repo/.github/workflows/x.yml@v1](https://github.com/other/repo)
            - Needs: ship
            - With · 1:
              - `a`: `b`
            - Secrets: `inherit`

            ### local

            - Calls: reusable workflow [leaf](leaf.md)
            - Needs: ship
            - Secrets:
              - `token`: `${{ secrets.T }}`

            Passes on:

            - out · kept in the run: `leafy`, via workflow [leaf](leaf.md)
            """,
        )

    def test_a_repository_workflow_tells_what_enters_and_what_may_happen(self):
        self.assert_lines(
            "workflows/nightly.md",
            r"""
            Repository workflow
            - Trigger: push, schedule
            - Matrix: `${{ fromJSON(inputs.m) }}`
            3. actions/upload-artifact@v4 (`if: always()`)
            5. [Tag it](../actions/git/tag.md) (`git/tag`)
            6. Away (`actions/cache@v4`)
            - from outside · Run artifact: `seed`, via a step of this job
            - may come from outside · Run artifact (possible): `maybe`, via a step of this job
            - out · kept in the run: `extra`, via a step of this job, `if: always()`
            - out · may be kept in the run (possible): `x-${{ env.WHO }}`, via a step of this job
            - to use (possible): file `pkg-${{ env.V }}`
            - from build (possible): file `pkg-${{ env.V }}`
            - out · kept in the run: `report`, via workflow [call-me](call-me.md)
            """,
        )


class LlmsUnusualRepositoryTests(SiteCase):
    def read_text(self, path: str, site: Path) -> str:
        return (site / path).read_text(encoding="utf-8")

    def test_a_repository_on_another_host_has_no_github_link(self):
        site = self.build({}, source_links=False)

        self.assertNotIn("github.com", self.read_text("llms.txt", site))

    def test_an_empty_repository_says_there_is_nothing_to_list(self):
        site = self.build({})

        self.assertIn(
            "Nothing to list: no actions and no workflows were read.",
            self.read_text("index.md", site),
        )

    def test_a_copy_of_a_page_never_takes_the_folder_of_another(self):
        action = "name: a\nruns: {using: composite, steps: [{run: echo, shell: bash}]}\n"

        site = self.build({"actions/a/action.yml": action, "actions/a.md/b/action.yml": action})

        self.assertEqual(len(list(site.rglob("*.md"))), 3)


class LlmsHostileTextTests(SiteCase):
    """Names that try to open Markdown structures, in every place a name is written."""

    def setUp(self):
        super().setUp()
        self.site = self.build(HOSTILE_FILES)

    def assert_line(self, path: str, line: str) -> None:
        self.assertIn(line, (self.site / path).read_text(encoding="utf-8").split("\n"))

    def test_names_of_actions_and_workflows_are_escaped_wherever_they_are_linked(self):
        self.assert_line("llms.txt", r"- [a-\[b\]\*c](actions/a-%5Bb%5D%2Ac.md): D")
        self.assert_line("llms.txt", r"- [w\*\[x\]\<y>](workflows/w%2A%5Bx%5D%3Cy%3E.md)")
        self.assert_line(
            "actions/user.md", r"Uses [a-\[b\]\*c](a-%5Bb%5D%2Ac.md), \&amp; and \~~struck\~~ & co."
        )

    def test_step_names_cannot_open_blocks_or_links(self):
        self.assert_line("actions/user.md", r"1. \# boom \[l\](u) (run, inline script)")
        self.assert_line("actions/user.md", r"2. \- item \*x\* (uses, action in this repo)")

    def test_job_ids_and_job_step_names_are_escaped(self):
        page = "workflows/w*[x]<y>.md"

        self.assert_line(page, r"# w\*\[x\]\<y>")
        self.assert_line(page, r"### j\*1 \<b>")
        self.assert_line(page, r"- Needs: j\*0")
        self.assert_line(page, r"1. \## H \| \~~s\~~ \&amp; (run)")
        self.assert_line(page, r"2. [\*y\* \[z\]](../actions/a-%5Bb%5D%2Ac.md) (`a-[b]*c`)")


if __name__ == "__main__":
    unittest.main()
