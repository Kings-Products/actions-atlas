import unittest

from actions_atlas import Edge, Handoff, HandoffKind
from actions_atlas._handoffs import input_context, iter_strings, resolve_inputs, to_str
from helpers import RepoCase, action

UPLOAD = "      - uses: actions/upload-artifact@v4\n        with:\n          name: {name}\n"
DOWNLOAD = "      - uses: actions/download-artifact@v4\n        with:\n          name: {name}\n"


def job(name: str, steps: str = "", head: str = "") -> str:
    return f"  {name}:\n    runs-on: ubuntu-latest\n{head}    steps:\n{steps}"


def wf(*jobs: str) -> str:
    return "on: push\njobs:\n" + "".join(jobs)


class ToStrTests(unittest.TestCase):
    def test_no_value_is_empty(self):
        self.assertEqual(to_str(None), "")

    def test_booleans_are_lower_case(self):
        self.assertEqual((to_str(True), to_str(False)), ("true", "false"))

    def test_other_values_are_their_text(self):
        self.assertEqual((to_str(3), to_str("x")), ("3", "x"))


class ResolveInputsTests(unittest.TestCase):
    def test_without_a_context_the_text_is_left_as_written(self):
        self.assertEqual(resolve_inputs("${{ inputs.a }}", None), "${{ inputs.a }}")

    def test_a_known_input_is_replaced_whatever_its_case_and_spacing(self):
        self.assertEqual(resolve_inputs("${{inputs.Name}}-x", {"name": "v"}), "v-x")

    def test_an_unknown_input_is_left_as_written(self):
        self.assertEqual(resolve_inputs("${{ inputs.b }}", {"a": "1"}), "${{ inputs.b }}")


class InputContextTests(unittest.TestCase):
    def test_a_given_value_wins_over_the_default(self):
        context = input_context({"n": {"default": "d"}}, {"n": "given"}, None)

        self.assertEqual(context, {"n": "given"})

    def test_the_default_is_used_when_nothing_is_given(self):
        self.assertEqual(input_context({"n": {"default": 1}}, None, None), {"n": "1"})

    def test_an_input_without_a_default_is_empty(self):
        self.assertEqual(input_context({"n": {}, "m": None}, {}, None), {"n": "", "m": ""})

    def test_a_given_value_is_resolved_against_the_callers_inputs(self):
        context = input_context({"n": {}}, {"n": "${{ inputs.x }}"}, {"x": "outer"})

        self.assertEqual(context, {"n": "outer"})

    def test_names_are_lower_case(self):
        self.assertEqual(input_context({"Name": {}}, {}, None), {"name": ""})

    def test_malformed_specs_give_no_inputs(self):
        self.assertEqual(input_context("x", {"a": 1}, None), {})


class IterStringsTests(unittest.TestCase):
    def test_strings_are_found_at_any_depth(self):
        value = {"a": "1", "b": ["2", {"c": "3"}], "d": 4}

        self.assertEqual(list(iter_strings(value)), ["1", "2", "3"])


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
            w.handoffs.edges,
            [Edge("a", "c", (), ("x", "z")), Edge("b", "c", (), ("y",))],
        )

    def test_a_need_without_a_handoff_makes_no_edge(self):
        w = self.workflow(wf(job("a"), job("b", head="    needs: a\n")))

        self.assertEqual(w.handoffs.edges, [])

    def test_a_need_that_is_not_a_job_makes_no_edge(self):
        w = self.workflow(wf(job("a", head="    needs: ghost\n")))

        self.assertEqual(w.handoffs.edges, [])

    def test_a_file_needs_an_upload_by_the_producer_and_the_same_name_downloaded(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin") + UPLOAD.format(name="other")),
                job("test", DOWNLOAD.format(name="bin"), head="    needs: build\n"),
                job("lint", DOWNLOAD.format(name="bin")),
            )
        )

        self.assertEqual(w.handoffs.edges, [Edge("build", "test", ("bin",), ())])

    def test_a_download_without_a_name_takes_every_artifact(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="a-1") + UPLOAD.format(name="b-1")),
                job(
                    "all",
                    "      - uses: actions/download-artifact@v4\n",
                    head="    needs: build\n",
                ),
            )
        )

        self.assertEqual(w.handoffs.edges, [Edge("build", "all", ("a-1", "b-1"), ())])

    def test_a_download_pattern_filters_the_artifacts(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="a-1") + UPLOAD.format(name="b-1")),
                job(
                    "some",
                    "      - uses: actions/download-artifact@v4\n        with:\n          pattern: a-*\n",
                    head="    needs: build\n",
                ),
            )
        )

        self.assertEqual(w.handoffs.edges, [Edge("build", "some", ("a-1",), ())])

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

        self.assertEqual(model.workflows["w"].handoffs.edges[0].files, ("packed",))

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

        handoffs = model.workflows["w"].handoffs

        self.assertEqual(handoffs.exits, [])
        self.assertEqual(handoffs.edges, [Edge("one", "two", ("made",), ())])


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
            w.handoffs.exits,
            [Handoff("a", HandoffKind.RUN_ARTIFACT, "report", "step", "always()")],
        )

    def test_an_upload_without_a_name_is_called_artifact(self):
        w = self.workflow(wf(job("a", "      - uses: actions/upload-artifact@v4\n")))

        self.assertEqual(w.handoffs.exits[0].name, "artifact")

    def test_the_default_rules_mark_release_and_pages_steps(self):
        w = self.workflow(
            wf(
                job(
                    "a",
                    "      - run: gh release upload v1 dist/*\n"
                    "      - uses: actions/upload-pages-artifact@v3\n"
                    "      - uses: actions/deploy-pages@v4\n",
                )
            )
        )

        self.assertEqual(
            [(e.kind, e.name, e.via) for e in w.handoffs.exits],
            [
                (HandoffKind.RELEASE_ASSET, "files attached to the release", "step"),
                (HandoffKind.PAGES, "GitHub Pages artifact", "step"),
                (HandoffKind.PAGES, "GitHub Pages deployment", "step"),
            ],
        )

    def test_a_release_action_matches_only_when_it_sets_files(self):
        w = self.workflow(
            wf(
                job(
                    "a",
                    "      - uses: softprops/action-gh-release@v2\n"
                    "      - uses: softprops/action-gh-release@v2\n"
                    "        with:\n          files: dist/*\n",
                )
            )
        )

        self.assertEqual(len(w.handoffs.exits), 1)

    def test_an_identical_row_is_reported_once(self):
        w = self.workflow(
            wf(
                job(
                    "a",
                    "      - run: gh release upload v1 a\n      - run: gh release upload v1 b\n",
                )
            )
        )

        self.assertEqual(len(w.handoffs.exits), 1)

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
            model.workflows["w"].handoffs.exits,
            [
                Handoff("a", HandoffKind.PAGES, "GitHub Pages deployment", "site"),
                Handoff("a", HandoffKind.RELEASE_ASSET, "files attached to the release", "site"),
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

        exits = model.workflows["w"].handoffs.exits

        self.assertEqual(
            [(e.job, e.name, e.via) for e in exits],
            [("a", "packed-v1", "pack"), ("b", "custom-", "pack")],
        )

    def test_the_condition_of_an_upload_in_a_composite_is_kept(self):
        model = self.read(
            {
                "actions/pack/action.yml": action(
                    steps="- uses: actions/upload-artifact@v4\n  if: inputs.on\n",
                ),
                ".github/workflows/w.yml": wf(job("a", "      - uses: ./actions/pack\n")),
            }
        )

        self.assertEqual(model.workflows["w"].handoffs.exits[0].condition, "inputs.on")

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

        self.assertEqual(model.workflows["w"].handoffs.exits, [])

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

        (row,) = model.workflows["w"].handoffs.exits

        self.assertEqual((row.name, row.via), ("outer-default", "inner"))

    def test_recursive_actions_terminate(self):
        model = self.read(
            {
                "actions/a/action.yml": action(steps="- uses: ./actions/b\n"),
                "actions/b/action.yml": action(steps="- uses: ./actions/a\n"),
                ".github/workflows/w.yml": wf(job("x", "      - uses: ./actions/a\n")),
            }
        )

        self.assertEqual(model.workflows["w"].handoffs.exits, [])

    def test_called_workflow_exits_are_attributed_to_the_calling_job(self):
        model = self.read(self.callee_files())

        exits = model.workflows["w"].handoffs.exits

        self.assertEqual(
            [(e.job, e.name, e.via) for e in exits],
            [("one", "dflt", "workflow callee"), ("two", "given", "workflow callee")],
        )

    def test_a_called_workflow_resolves_its_inputs_from_the_callers_with_then_default(self):
        model = self.read(self.callee_files())

        exits = model.workflows["w"].handoffs.exits

        self.assertEqual([e.name for e in exits], ["dflt", "given"])

    def test_an_artifact_the_called_workflow_downloads_itself_is_no_exit(self):
        model = self.read(self.callee_files())

        names = [e.name for e in model.workflows["w"].handoffs.exits]

        self.assertNotIn("internal", names)

    def test_the_called_workflow_keeps_its_own_inputs_unresolved(self):
        model = self.read(self.callee_files())

        names = [e.name for e in model.workflows["callee"].handoffs.exits]

        self.assertEqual(names, ["${{ inputs.n }}"])

    def test_recursive_workflow_calls_terminate(self):
        model = self.read(
            {
                ".github/workflows/a.yml": "on: workflow_call\njobs:\n  x:\n    uses: ./.github/workflows/b.yml\n",
                ".github/workflows/b.yml": "on: workflow_call\njobs:\n  x:\n    uses: ./.github/workflows/a.yml\n",
            }
        )

        self.assertEqual(model.workflows["a"].handoffs.exits, [])

    @staticmethod
    def callee_files() -> dict[str, str]:
        return {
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

    def test_a_configured_exit_rule_needs_its_input_to_be_set(self):
        w = self.read(self.files()).workflows["w"]

        self.assertEqual(
            w.handoffs.exits,
            [Handoff("b", HandoffKind.RELEASE_ASSET, "assets", "git/publish")],
        )

    def test_configured_entry_rules_match_a_local_action_an_external_action_and_a_script(self):
        w = self.read(self.files()).workflows["w"]

        self.assertEqual(
            [(e.job, e.name, e.via) for e in w.handoffs.entries],
            [
                ("a", "previous release", "fetch"),
                ("a", "tool input", "step"),
                ("a", "downloaded", "step"),
            ],
        )

    def test_a_configured_kind_may_be_any_text(self):
        w = self.read(self.files()).workflows["w"]

        self.assertEqual([e.kind for e in w.handoffs.entries][1:], ["other", "download"])

    def test_the_dotted_config_name_is_found_too(self):
        w = self.read(self.files(".actions-atlas.yml")).workflows["w"]

        self.assertEqual(len(w.handoffs.entries), 3)

    def test_an_explicit_config_path_wins(self):
        files = self.files()
        files["other.yml"] = "handoffs: []\n"

        model = self.read(files, config=self.root / "other.yml")

        self.assertEqual(model.workflows["w"].handoffs.entries, [])

    def test_there_are_no_repository_specific_rules_without_a_config(self):
        files = self.files()
        del files["actions-atlas.yml"]

        w = self.read(files).workflows["w"]

        self.assertEqual((w.handoffs.exits, w.handoffs.entries), ([], []))


if __name__ == "__main__":
    unittest.main()
