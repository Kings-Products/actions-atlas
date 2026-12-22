import unittest

from helpers import RepoCase, action

UPLOAD = "      - uses: actions/upload-artifact@v4\n        with:\n          name: {name}\n"
DOWNLOAD = "      - uses: actions/download-artifact@v4\n        with:\n          name: {name}\n"


def job(name: str, steps: str = "", head: str = "") -> str:
    return f"  {name}:\n    runs-on: ubuntu-latest\n{head}    steps:\n{steps}"


def wf(*jobs: str) -> str:
    return "on: push\njobs:\n" + "".join(jobs)


class EdgeTests(RepoCase):
    def test_values_come_from_needs_outputs_anywhere_in_the_consumer(self):
        w = self.workflow(
            wf(
                job("a"),
                job("b"),
                job(
                    "c",
                    "      - run: echo ${{ needs.a.outputs.x }} ${{ needs['b'].outputs['y'] }}\n",
                    head="    needs: [b, a]\n    if: needs.a.outputs.z == '1'\n",
                ),
            )
        )
        self.assertEqual(
            w.handoffs["edges"],
            [
                {"from": "a", "to": "c", "files": [], "values": ["x", "z"]},
                {"from": "b", "to": "c", "files": [], "values": ["y"]},
            ],
        )

    def test_needs_without_a_handoff_makes_no_edge(self):
        w = self.workflow(wf(job("a"), job("b", head="    needs: a\n")))
        self.assertEqual(w.handoffs["edges"], [])

    def test_files_need_an_upload_by_the_producer_and_the_same_name_downloaded(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin") + UPLOAD.format(name="other")),
                job("test", DOWNLOAD.format(name="bin"), head="    needs: build\n"),
                job("lint", DOWNLOAD.format(name="bin")),
            )
        )
        self.assertEqual(
            w.handoffs["edges"], [{"from": "build", "to": "test", "files": ["bin"], "values": []}]
        )

    def test_a_download_without_a_name_takes_every_artifact_and_a_pattern_filters(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="a-1") + UPLOAD.format(name="b-1")),
                job(
                    "all",
                    "      - uses: actions/download-artifact@v4\n",
                    head="    needs: build\n",
                ),
                job(
                    "some",
                    "      - uses: actions/download-artifact@v4\n        with:\n          pattern: a-*\n",
                    head="    needs: build\n",
                ),
            )
        )
        files = {e["to"]: e["files"] for e in w.handoffs["edges"]}
        self.assertEqual(files, {"all": ["a-1", "b-1"], "some": ["a-1"]})

    def test_uploads_inside_a_local_action_count_for_the_edge(self):
        model = self.read(
            {
                "actions/pack/action.yml": action(
                    steps=(
                        "- uses: actions/upload-artifact@v4\n  with:\n    name: ${{ inputs.n }}\n"
                    ),
                    extra="inputs:\n  n:\n    default: packed\n",
                ),
                ".github/workflows/w.yml": wf(
                    job("a", "      - uses: ./actions/pack\n"),
                    job("b", DOWNLOAD.format(name="packed"), head="    needs: a\n"),
                ),
            }
        )
        self.assertEqual(model.workflows["w"].handoffs["edges"][0]["files"], ["packed"])


class ExitTests(RepoCase):
    def test_an_upload_nobody_downloads_is_a_run_artifact_exit(self):
        w = self.workflow(
            wf(
                job(
                    "a",
                    "      - uses: actions/upload-artifact@v4\n        if: always()\n"
                    "        with:\n          name: report\n",
                ),
                job("b", UPLOAD.format(name="bin")),
                job("c", DOWNLOAD.format(name="bin")),
            )
        )
        self.assertEqual(
            w.handoffs["exits"],
            [
                {
                    "job": "a",
                    "kind": "run-artifact",
                    "name": "report",
                    "via": "step",
                    "if": "always()",
                }
            ],
        )

    def test_an_upload_without_a_name_is_called_artifact(self):
        w = self.workflow(wf(job("a", "      - uses: actions/upload-artifact@v4\n")))
        self.assertEqual(w.handoffs["exits"][0]["name"], "artifact")

    def test_default_rules(self):
        w = self.workflow(
            wf(
                job(
                    "a",
                    "      - run: gh release upload v1 dist/*\n"
                    "      - uses: actions/upload-pages-artifact@v3\n"
                    "      - uses: actions/deploy-pages@v4\n"
                    "      - uses: softprops/action-gh-release@v2\n"
                    "        with:\n          files: dist/*\n"
                    "      - uses: softprops/action-gh-release@v2\n",
                )
            )
        )
        # The softprops step repeats the `gh release upload` row, which is reported once.
        got = [(e["kind"], e["name"], e["via"]) for e in w.handoffs["exits"]]
        self.assertEqual(
            got,
            [
                ("release-asset", "files attached to the release", "step"),
                ("pages", "GitHub Pages artifact", "step"),
                ("pages", "GitHub Pages deployment", "step"),
            ],
        )

    def test_rule_matches_inside_a_composite_action_are_attributed_to_it(self):
        model = self.read(
            {
                "actions/site/action.yml": action(
                    steps="- uses: actions/deploy-pages@v4\n- run: gh release upload a b\n"
                ),
                ".github/workflows/w.yml": wf(job("a", "      - uses: ./actions/site\n")),
            }
        )
        self.assertEqual(
            model.workflows["w"].handoffs["exits"],
            [
                {"job": "a", "kind": "pages", "name": "GitHub Pages deployment", "via": "site"},
                {
                    "job": "a",
                    "kind": "release-asset",
                    "name": "files attached to the release",
                    "via": "site",
                },
            ],
        )

    def test_an_upload_in_a_composite_resolves_inputs_from_with_then_default(self):
        model = self.read(
            {
                "actions/pack/action.yml": action(
                    steps=(
                        "- uses: actions/upload-artifact@v4\n"
                        "  if: inputs.on\n"
                        "  with:\n    name: ${{ inputs.n }}-${{ inputs.suffix }}\n"
                    ),
                    extra="inputs:\n  n:\n    default: packed\n  suffix:\n    default: ''\n  on: {}\n",
                ),
                ".github/workflows/w.yml": wf(
                    job("a", "      - uses: ./actions/pack\n        with:\n          suffix: v1\n"),
                    job("b", "      - uses: ./actions/pack\n        with:\n          n: custom\n"),
                ),
            }
        )
        names = [(e["job"], e["name"], e["via"]) for e in model.workflows["w"].handoffs["exits"]]
        self.assertEqual(names, [("a", "packed-v1", "pack"), ("b", "custom-", "pack")])
        self.assertEqual(model.workflows["w"].handoffs["exits"][0]["if"], "inputs.on")

    def test_an_upload_whose_name_input_is_left_unset_does_not_run(self):
        model = self.read(
            {
                "actions/pack/action.yml": action(
                    steps="- uses: actions/upload-artifact@v4\n  with:\n    name: ${{ inputs.n }}\n",
                    extra="inputs:\n  n:\n    default: ''\n",
                ),
                ".github/workflows/w.yml": wf(job("a", "      - uses: ./actions/pack\n")),
            }
        )
        self.assertEqual(model.workflows["w"].handoffs["exits"], [])

    def test_nested_composites_resolve_through_every_level(self):
        model = self.read(
            {
                "actions/inner/action.yml": action(
                    steps="- uses: actions/upload-artifact@v4\n  with:\n    name: ${{ inputs.n }}\n",
                    extra="inputs:\n  n:\n    default: inner-default\n",
                ),
                "actions/outer/action.yml": action(
                    steps="- uses: ./actions/inner\n  with:\n    n: ${{ inputs.x }}\n",
                    extra="inputs:\n  x:\n    default: outer-default\n",
                ),
                ".github/workflows/w.yml": wf(job("a", "      - uses: ./actions/outer\n")),
            }
        )
        (row,) = model.workflows["w"].handoffs["exits"]
        self.assertEqual((row["name"], row["via"]), ("outer-default", "inner"))

    def test_recursive_actions_terminate(self):
        model = self.read(
            {
                "actions/a/action.yml": action(steps="- uses: ./actions/b\n"),
                "actions/b/action.yml": action(steps="- uses: ./actions/a\n"),
                ".github/workflows/w.yml": wf(job("x", "      - uses: ./actions/a\n")),
            }
        )
        self.assertEqual(model.workflows["w"].handoffs["exits"], [])

    def test_called_workflow_exits_resolve_inputs_and_carry_the_workflow_name(self):
        model = self.read(
            {
                ".github/workflows/callee.yml": (
                    "on:\n  workflow_call:\n    inputs:\n      n:\n        default: dflt\n"
                    "jobs:\n  r:\n    runs-on: ubuntu-latest\n    steps:\n"
                    "      - uses: actions/upload-artifact@v4\n        with:\n          name: ${{ inputs.n }}\n"
                    "      - uses: actions/upload-artifact@v4\n        with:\n          name: internal\n"
                    "  s:\n    needs: r\n    runs-on: ubuntu-latest\n    steps:\n"
                    "      - uses: actions/download-artifact@v4\n        with:\n          name: internal\n"
                ),
                ".github/workflows/w.yml": (
                    "on: push\njobs:\n  one:\n    uses: ./.github/workflows/callee.yml\n"
                    "  two:\n    uses: ./.github/workflows/callee.yml\n    with:\n      n: given\n"
                ),
            }
        )
        got = [(e["job"], e["name"], e["via"]) for e in model.workflows["w"].handoffs["exits"]]
        self.assertEqual(
            got, [("one", "dflt", "workflow callee"), ("two", "given", "workflow callee")]
        )
        callee = model.workflows["callee"].handoffs
        self.assertEqual([e["name"] for e in callee["exits"]], ["${{ inputs.n }}"])

    def test_a_download_in_the_caller_consumes_a_called_workflows_artifact(self):
        model = self.read(
            {
                ".github/workflows/callee.yml": (
                    "on: workflow_call\njobs:\n  r:\n    runs-on: ubuntu-latest\n    steps:\n"
                    + UPLOAD.format(name="made")
                ),
                ".github/workflows/w.yml": (
                    "on: push\njobs:\n  one:\n    uses: ./.github/workflows/callee.yml\n"
                    + job("two", DOWNLOAD.format(name="made"), head="    needs: one\n")
                ),
            }
        )
        w = model.workflows["w"].handoffs
        self.assertEqual(w["exits"], [])
        self.assertEqual(
            w["edges"], [{"from": "one", "to": "two", "files": ["made"], "values": []}]
        )

    def test_recursive_workflow_calls_terminate(self):
        model = self.read(
            {
                ".github/workflows/a.yml": "on: workflow_call\njobs:\n  x:\n    uses: ./.github/workflows/b.yml\n",
                ".github/workflows/b.yml": "on: workflow_call\njobs:\n  x:\n    uses: ./.github/workflows/a.yml\n",
            }
        )
        self.assertEqual(model.workflows["a"].handoffs["exits"], [])


class EntryAndConfigTests(RepoCase):
    CONFIG = """
        handoffs:
          - action: git/publish
            input: asset-path
            role: exit
            kind: release-asset
            name: assets
          - action: fetch
            role: entry
            kind: release-asset
            name: previous release
          - uses: acme/tool
            role: entry
            kind: other
            name: tool input
          - run: curl
            role: entry
            kind: download
            name: downloaded
    """

    def files(self, config_name: str = "actions-atlas.yml") -> dict[str, str]:
        return {
            config_name: self.CONFIG,
            "actions/git/publish/action.yml": action(
                extra="inputs:\n  asset-path:\n    default: ''\n"
            ),
            "actions/fetch/action.yml": action(),
            ".github/workflows/w.yml": wf(
                job(
                    "a",
                    "      - uses: ./actions/git/publish\n"
                    "      - uses: ./actions/fetch\n"
                    "      - uses: acme/tool@v1\n"
                    "      - run: curl x\n",
                ),
                job(
                    "b",
                    "      - uses: ./actions/git/publish\n        with:\n          asset-path: x.zip\n"
                    "      - uses: ./actions/git/publish\n        with:\n          asset-path: ''\n",
                ),
            ),
        }

    def test_config_rules_extend_the_defaults(self):
        w = self.read(self.files()).workflows["w"]
        self.assertEqual(
            w.handoffs["exits"],
            [{"job": "b", "kind": "release-asset", "name": "assets", "via": "git/publish"}],
        )
        self.assertEqual(
            [(e["job"], e["name"], e["via"]) for e in w.handoffs["entries"]],
            [
                ("a", "previous release", "fetch"),
                ("a", "tool input", "step"),
                ("a", "downloaded", "step"),
            ],
        )

    def test_the_dotted_config_name_is_found_too(self):
        w = self.read(self.files(".actions-atlas.yml")).workflows["w"]
        self.assertEqual(len(w.handoffs["entries"]), 3)

    def test_an_explicit_config_path_wins(self):
        files = self.files()
        files["other.yml"] = "handoffs: []\n"
        model = self.read(files, config=self.root / "other.yml")
        self.assertEqual(model.workflows["w"].handoffs["entries"], [])

    def test_no_repository_specific_rules_without_a_config(self):
        files = self.files()
        del files["actions-atlas.yml"]
        w = self.read(files).workflows["w"]
        self.assertEqual((w.handoffs["exits"], w.handoffs["entries"]), ([], []))


if __name__ == "__main__":
    unittest.main()
