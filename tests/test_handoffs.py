import textwrap
import unittest
from unittest import mock

from actions_atlas import ConfigError, Edge, Handoff, HandoffKind
from actions_atlas import _artifact_names as artifact_names
from actions_atlas import _flow as flow
from actions_atlas._handoffs import input_context, resolve_inputs
from actions_atlas._names import Matrix
from helpers import RepoCase, action

UPLOAD = "      - uses: actions/upload-artifact@v4\n        with:\n          name: {name}\n"
DOWNLOAD = "      - uses: actions/download-artifact@v4\n        with:\n          name: {name}\n"


def job(name: str, steps: str = "", head: str = "") -> str:
    return f"  {name}:\n    runs-on: ubuntu-latest\n{head}    steps:\n{steps}"


def wf(*jobs: str) -> str:
    return "on: push\njobs:\n" + "".join(jobs)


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


class TransitiveEdgeTests(RepoCase):
    def test_a_download_is_linked_to_the_uploader_through_an_intermediate_job(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin")),
                job("test", "", head="    needs: build\n"),
                job("deploy", DOWNLOAD.format(name="bin"), head="    needs: test\n"),
            )
        )

        self.assertEqual(w.handoffs.edges, [Edge("build", "deploy", ("bin",), ())])

    def test_a_transitive_download_is_no_exit(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin")),
                job("test", "", head="    needs: build\n"),
                job("deploy", DOWNLOAD.format(name="bin"), head="    needs: test\n"),
            )
        )

        self.assertEqual(w.handoffs.exits, [])

    def test_outputs_are_linked_only_for_a_direct_need(self):
        w = self.workflow(
            wf(
                job("a", "", head="    outputs: {v: x}\n"),
                job("b", "", head="    needs: a\n"),
                job("c", "      - run: echo ${{ needs.a.outputs.v }}\n", head="    needs: b\n"),
            )
        )

        self.assertEqual(w.handoffs.edges, [])

    def test_a_download_in_a_job_that_does_not_wait_for_the_uploader_has_no_edge(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin")),
                job("deploy", DOWNLOAD.format(name="bin")),
            )
        )

        self.assertEqual(w.handoffs.edges, [])

    def test_a_cycle_in_needs_ends(self):
        w = self.workflow(
            wf(
                job("a", UPLOAD.format(name="x"), head="    needs: b\n"),
                job("b", DOWNLOAD.format(name="x"), head="    needs: a\n"),
            )
        )

        self.assertEqual(w.handoffs.edges, [Edge("a", "b", ("x",), ())])


class NeedsTypeTests(RepoCase):
    def test_a_needs_of_the_wrong_type_is_ignored(self):
        for needs in ("5", "[a, 1]", "[{x: 1}]", "{a: 1}", "null", "true"):
            with self.subTest(needs):
                w = self.workflow(wf(job("a", ""), job("b", "", head=f"    needs: {needs}\n")))

                self.assertEqual(w.handoffs.edges, [])

    def test_only_the_names_of_a_mixed_needs_list_count(self):
        w = self.workflow(
            wf(
                job("a", UPLOAD.format(name="x")),
                job("b", DOWNLOAD.format(name="x"), head="    needs: [a, 1, {y: 2}]\n"),
            )
        )

        self.assertEqual(w.handoffs.edges, [Edge("a", "b", ("x",), ())])

    def test_a_job_named_on_can_need_another_job_named_on(self):
        w = self.workflow(wf(job("on", ""), job("off", "", head="    needs: on\n")))

        self.assertEqual(list(w.jobs), ["on", "off"])


class ExpressionNameTests(RepoCase):
    def test_an_upload_name_with_an_expression_matches_a_literal_download(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin-${{ matrix.os }}")),
                job("deploy", DOWNLOAD.format(name="bin-a"), head="    needs: build\n"),
            )
        )

        self.assertEqual(
            w.handoffs.edges, [Edge("build", "deploy", ("bin-${{ matrix.os }}",), (), True)]
        )

    def test_an_upload_name_with_an_expression_that_a_download_can_match_stays_an_uncertain_exit(
        self,
    ):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin-${{ matrix.os }}")),
                job("deploy", DOWNLOAD.format(name="bin-a"), head="    needs: build\n"),
            )
        )

        self.assertEqual(
            [(row.name, row.uncertain) for row in w.handoffs.exits],
            [("bin-${{ matrix.os }}", True)],
        )

    def test_an_upload_name_with_an_expression_that_no_download_matches_is_an_exit(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin-${{ matrix.os }}")),
                job("deploy", DOWNLOAD.format(name="logs"), head="    needs: build\n"),
            )
        )

        self.assertEqual([e.name for e in w.handoffs.exits], ["bin-${{ matrix.os }}"])

    def test_an_expression_in_the_download_name_matches_a_literal_upload(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin-linux")),
                job(
                    "deploy",
                    DOWNLOAD.format(name="bin-${{ matrix.os }}"),
                    head="    needs: build\n",
                ),
            )
        )

        self.assertEqual(w.handoffs.edges, [Edge("build", "deploy", ("bin-linux",), (), True)])

    def test_expressions_on_both_sides_match_when_their_literal_parts_can_agree(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin-${{ matrix.os }}")),
                job(
                    "deploy",
                    DOWNLOAD.format(name="bin-${{ matrix.arch }}"),
                    head="    needs: build\n",
                ),
            )
        )

        self.assertEqual(len(w.handoffs.edges), 1)

    def test_a_download_pattern_matches_an_upload_name_with_an_expression(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin-${{ matrix.os }}")),
                job(
                    "deploy",
                    "      - uses: actions/download-artifact@v4\n        with:\n          pattern: bin-*\n",
                    head="    needs: build\n",
                ),
            )
        )

        self.assertEqual(w.handoffs.exits, [])

    def test_a_download_pattern_that_cannot_match_an_expression_name_leaves_it_an_exit(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin-${{ matrix.os }}")),
                job(
                    "deploy",
                    "      - uses: actions/download-artifact@v4\n        with:\n          pattern: logs-*\n",
                    head="    needs: build\n",
                ),
            )
        )

        self.assertEqual(len(w.handoffs.exits), 1)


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
                job("c", DOWNLOAD.format(name="bin"), head="    needs: b\n"),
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

    def test_a_composite_nested_deeply_with_fan_out_is_scanned_once_per_inputs(self):
        depth = 40
        files = {
            f"actions/a{i}/action.yml": action(
                steps=f"- uses: ./actions/a{i + 1}\n- uses: ./actions/a{i + 1}\n"
            )
            for i in range(depth)
        }
        files[f"actions/a{depth}/action.yml"] = action(
            steps="- uses: actions/upload-artifact@v4\n  with:\n    name: deep\n"
        )
        files[".github/workflows/w.yml"] = wf(job("x", "      - uses: ./actions/a0\n"))

        model = self.read(files)

        self.assertEqual([e.name for e in model.workflows["w"].handoffs.exits], ["deep"])

    def test_the_steps_of_an_action_that_is_not_composite_are_not_scanned(self):
        model = self.read(
            {
                "actions/n/action.yml": action(
                    "node20", steps="- uses: actions/upload-artifact@v4\n  with:\n    name: z\n"
                ),
                ".github/workflows/w.yml": wf(job("x", "      - uses: ./actions/n\n")),
            }
        )

        self.assertEqual(model.workflows["w"].handoffs.exits, [])

    def test_the_same_composite_used_by_two_jobs_is_attributed_to_each(self):
        model = self.read(
            {
                "actions/u/action.yml": action(
                    steps="- uses: actions/upload-artifact@v4\n  with:\n    name: z\n"
                ),
                ".github/workflows/w.yml": wf(
                    job("one", "      - uses: ./actions/u\n"),
                    job("two", "      - uses: ./actions/u\n"),
                ),
            }
        )

        exits = model.workflows["w"].handoffs.exits
        self.assertEqual([(e.job, e.via) for e in exits], [("one", "u"), ("two", "u")])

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
            [("one", "out-dflt", "workflow callee"), ("two", "out-given", "workflow callee")],
        )

    def test_a_called_workflow_resolves_its_inputs_from_the_callers_with_then_default(self):
        model = self.read(self.callee_files())

        exits = model.workflows["w"].handoffs.exits

        self.assertEqual([e.name for e in exits], ["out-dflt", "out-given"])

    def test_an_artifact_the_called_workflow_downloads_itself_is_no_exit(self):
        model = self.read(self.callee_files())

        names = [e.name for e in model.workflows["w"].handoffs.exits]

        self.assertNotIn("internal", names)

    def test_the_called_workflow_keeps_its_own_inputs_unresolved(self):
        model = self.read(self.callee_files())

        names = [e.name for e in model.workflows["callee"].handoffs.exits]

        self.assertEqual(names, ["out-${{ inputs.n }}"])

    def test_recursive_workflow_calls_terminate(self):
        model = self.read(
            {
                ".github/workflows/a.yml": "on: workflow_call\njobs:\n  x:\n    uses: ./.github/workflows/b.yml\n",
                ".github/workflows/b.yml": "on: workflow_call\njobs:\n  x:\n    uses: ./.github/workflows/a.yml\n",
            }
        )

        self.assertEqual(model.workflows["a"].handoffs.exits, [])

    def test_a_workflow_that_calls_itself_through_another_is_not_expanded_again(self):
        model = self.read(
            {
                ".github/workflows/a.yml": "on: workflow_call\njobs:\n"
                "  u:\n    runs-on: x\n    steps:\n      - uses: actions/upload-artifact@v4\n"
                "        with:\n          name: x\n"
                "  c:\n    uses: ./.github/workflows/b.yml\n",
                ".github/workflows/b.yml": "on: workflow_call\njobs:\n  c:\n    uses: ./.github/workflows/a.yml\n",
            }
        )

        exits = model.workflows["a"].handoffs.exits

        self.assertEqual([(e.job, e.via) for e in exits], [("u", "step")])

    @staticmethod
    def callee_files() -> dict[str, str]:
        return {
            ".github/workflows/callee.yml": (
                "on:\n  workflow_call:\n    inputs:\n      n:\n        default: dflt\n"
                "jobs:\n  r:\n    runs-on: ubuntu-latest\n    steps:\n"
                "      - uses: actions/upload-artifact@v4\n        with:\n          name: out-${{ inputs.n }}\n"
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

    def test_an_identical_entry_is_reported_once(self):
        w = self.read(
            {
                "actions-atlas.yml": "handoffs:\n  - {run: curl, role: entry, kind: download, name: dl}\n",
                ".github/workflows/w.yml": wf(
                    job("a", "      - run: curl one\n      - run: curl two\n")
                ),
            }
        ).workflows["w"]

        self.assertEqual(len(w.handoffs.entries), 1)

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

    PUBLISH_RULE = "handoffs:\n  - {action: publish, role: exit, kind: k, name: n}\n"

    def publish_files(self, extra: dict[str, str]) -> dict[str, str]:
        return {
            "actions-atlas.yml": self.PUBLISH_RULE,
            "actions/publish/action.yml": action(),
            ".github/workflows/w.yml": wf(job("a", "      - uses: ./actions/publish\n")),
            **extra,
        }

    def test_an_action_rule_matches_the_action_by_its_name(self):
        exits = self.read(self.publish_files({})).workflows["w"].handoffs.exits

        self.assertEqual([(row.job, row.via) for row in exits], [("a", "publish")])

    def test_an_action_rule_that_a_same_named_action_makes_ambiguous_is_a_config_error(self):
        sibling = {".github/actions/publish/action.yml": action()}

        with self.assertRaisesRegex(ConfigError, "more than one action"):
            self.read(self.publish_files(sibling))

    def test_an_action_rule_by_folder_path_matches_one_of_two_same_named_actions(self):
        files = self.publish_files({".github/actions/publish/action.yml": action()})
        files["actions-atlas.yml"] = self.PUBLISH_RULE.replace("publish,", "actions/publish,")

        exits = self.read(files).workflows["w"].handoffs.exits

        self.assertEqual([(row.job, row.via) for row in exits], [("a", "actions/publish")])

    def test_an_action_rule_that_names_no_action_is_a_config_error(self):
        files = self.publish_files({})
        files["actions-atlas.yml"] = self.PUBLISH_RULE.replace("publish,", "ghost,")

        with self.assertRaisesRegex(ConfigError, "'ghost' matches no action"):
            self.read(files)

    def test_via_of_an_action_rule_is_the_action_the_step_runs(self):
        files = self.publish_files(
            {
                "actions/outer/action.yml": action(steps="- uses: ./actions/publish\n"),
                ".github/workflows/w.yml": wf(job("a", "      - uses: ./actions/outer\n")),
            }
        )

        exits = self.read(files).workflows["w"].handoffs.exits

        self.assertEqual([(row.job, row.via) for row in exits], [("a", "publish")])

    def test_there_are_no_repository_specific_rules_without_a_config(self):
        files = self.files()
        del files["actions-atlas.yml"]

        w = self.read(files).workflows["w"]

        self.assertEqual((w.handoffs.exits, w.handoffs.entries), ([], []))


def download(**inputs: str) -> str:
    lines = "".join(f"          {key}: {value}\n" for key, value in inputs.items())
    return f"      - uses: actions/download-artifact@v4\n        with:\n{lines}"


def entry_names(handoffs) -> list[tuple[str, str]]:
    return [(row.job, row.name) for row in handoffs.entries]


class JobOrderTests(RepoCase):
    def test_an_upload_in_a_job_that_runs_in_parallel_with_the_download_stays_an_exit(self):
        w = self.workflow(
            wf(job("a", UPLOAD.format(name="dist")), job("b", DOWNLOAD.format(name="dist")))
        )

        self.assertEqual([row.name for row in w.handoffs.exits], ["dist"])

    def test_a_download_in_a_parallel_job_makes_no_edge(self):
        w = self.workflow(
            wf(job("a", UPLOAD.format(name="dist")), job("b", DOWNLOAD.format(name="dist")))
        )

        self.assertEqual(w.handoffs.edges, [])

    def test_a_download_in_a_later_step_of_the_same_job_takes_the_upload(self):
        w = self.workflow(wf(job("a", UPLOAD.format(name="dist") + DOWNLOAD.format(name="dist"))))

        self.assertEqual((w.handoffs.exits, w.handoffs.edges), ([], []))

    def test_a_download_in_an_earlier_step_of_the_same_job_takes_nothing(self):
        w = self.workflow(wf(job("a", DOWNLOAD.format(name="dist") + UPLOAD.format(name="dist"))))

        self.assertEqual([row.name for row in w.handoffs.exits], ["dist"])

    def test_the_same_download_before_and_after_an_upload_still_takes_it(self):
        steps = DOWNLOAD.format(name="d") + UPLOAD.format(name="d") + DOWNLOAD.format(name="d")
        w = self.workflow(wf(job("a", steps)))

        self.assertEqual(w.handoffs.exits, [])

    def test_a_composite_that_downloads_before_it_uploads_takes_nothing(self):
        steps = DOWNLOAD.format(name="d") + UPLOAD.format(name="d")
        model = self.read(
            {
                "actions/x/action.yml": action(steps=textwrap.dedent(steps).replace("      ", "")),
                ".github/workflows/w.yml": wf(job("a", "      - uses: ./actions/x\n")),
            }
        )

        self.assertEqual([row.name for row in model.workflows["w"].handoffs.exits], ["d"])

    def test_a_download_in_a_called_workflow_does_not_take_what_a_parallel_job_of_it_uploads(self):
        model = self.read(
            {
                ".github/workflows/r.yml": "on: workflow_call\njobs:\n"
                + job("up", UPLOAD.format(name="d"))
                + job("down", DOWNLOAD.format(name="d")),
                ".github/workflows/w.yml": wf("  call:\n    uses: ./.github/workflows/r.yml\n"),
            }
        )

        exits = model.workflows["w"].handoffs.exits
        self.assertEqual([(row.job, row.name) for row in exits], [("call", "d")])


class NameThroughOutputTests(RepoCase):
    NAME = "${{ needs.meta.outputs.name }}"

    def meta_flow(self, upload: str, download_name: str, output: str):
        w = self.workflow(
            wf(
                job("meta", head=f"    outputs:\n      name: {output}\n"),
                job("build", UPLOAD.format(name=upload), head="    needs: meta\n"),
                job(
                    "deploy", DOWNLOAD.format(name=download_name), head="    needs: [meta, build]\n"
                ),
            )
        )
        return w.handoffs

    def test_the_same_output_expression_on_both_sides_is_one_certain_artifact(self):
        for output in ("${{ steps.x.outputs.name }}", "dist"):
            with self.subTest(output):
                handoffs = self.meta_flow(self.NAME, self.NAME, output)

                self.assertEqual(
                    (
                        [edge for edge in handoffs.edges if edge.producer == "build"],
                        handoffs.exits,
                    ),
                    ([Edge("build", "deploy", (self.NAME,), ())], []),
                )

    def test_the_same_output_inside_a_larger_name_is_one_certain_artifact(self):
        name = f"pkg-{self.NAME}"

        handoffs = self.meta_flow(name, name, "${{ steps.x.outputs.name }}")

        self.assertEqual(
            [edge for edge in handoffs.edges if edge.producer == "build"],
            [Edge("build", "deploy", (name,), ())],
        )

    def test_an_upload_named_by_an_output_meets_a_download_that_spells_the_output_value(self):
        handoffs = self.meta_flow(self.NAME, "dist", "dist")

        self.assertEqual(
            [(e.files, e.uncertain) for e in handoffs.edges if e.producer == "build"],
            [((self.NAME,), False)],
        )

    def test_an_output_that_is_a_called_workflow_output_is_an_uncertain_match_and_an_uncertain_exit(
        self,
    ):
        model = self.read(
            {
                ".github/workflows/w.yml": wf(
                    "  build:\n    uses: ./.github/workflows/c.yml\n",
                    job(
                        "deploy",
                        DOWNLOAD.format(name="${{ needs.build.outputs.a }}"),
                        head="    needs: build\n",
                    ),
                ),
                ".github/workflows/c.yml": (
                    "on:\n  workflow_call:\n    outputs:\n      a:\n"
                    "        value: ${{ jobs.j.outputs.a }}\n"
                    "jobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n"
                    + UPLOAD.format(name="dist")
                ),
            }
        )

        handoffs = model.workflows["w"].handoffs

        self.assertEqual(
            (handoffs.edges, [(row.name, row.uncertain) for row in handoffs.exits]),
            ([Edge("build", "deploy", ("dist",), ("a",), True)], [("dist", True)]),
        )

    def test_an_unfollowed_output_of_another_job_takes_nothing(self):
        w = self.workflow(
            wf(
                job("a", UPLOAD.format(name="dist")),
                job("other", head="    outputs:\n      n: ${{ steps.s.outputs.n }}\n"),
                job(
                    "deploy",
                    DOWNLOAD.format(name="${{ needs.other.outputs.n }}"),
                    head="    needs: [a, other]\n",
                ),
            )
        )

        self.assertEqual([edge.files for edge in w.handoffs.edges if edge.producer == "a"], [])

    def test_needs_inside_a_called_workflow_do_not_resolve_against_the_callers_jobs(self):
        model = self.read(
            {
                ".github/workflows/w.yml": wf(
                    job(
                        "build",
                        UPLOAD.format(name="app"),
                        head="    outputs:\n      name: app\n",
                    ),
                    "  call:\n    needs: build\n    uses: ./.github/workflows/c.yml\n",
                ),
                ".github/workflows/c.yml": (
                    "on: workflow_call\njobs:\n"
                    "  build:\n    runs-on: ubuntu-latest\n    outputs:\n      name: other\n"
                    "    steps:\n" + UPLOAD.format(name="other") + "  use:\n    needs: build\n"
                    "    runs-on: ubuntu-latest\n    steps:\n"
                    + DOWNLOAD.format(name="${{ needs.build.outputs.name }}")
                ),
            }
        )

        handoffs = model.workflows["w"].handoffs

        self.assertEqual(
            ([edge for edge in handoffs.edges if edge.files], [row.name for row in handoffs.exits]),
            ([], ["app"]),
        )


def matrix(**keys: str) -> str:
    """The head of a job whose matrix has these keys, each given as a YAML value."""
    rows = "".join(f"        {key}: {value}\n" for key, value in keys.items())
    return f"    strategy:\n      matrix:\n{rows}"


class MatchRuleTests(RepoCase):
    X = "${{ matrix.name }}"

    def two_jobs(self, upload: str, download_step: str, up_head: str = "", down_head: str = ""):
        return self.workflow(
            wf(
                job("build", UPLOAD.format(name=upload), head=up_head),
                job("deploy", download_step, head="    needs: build\n" + down_head),
            )
        ).handoffs

    def edges(self, handoffs):
        return [(edge.files, edge.uncertain) for edge in handoffs.edges]

    def test_the_same_matrix_expression_over_the_same_literal_values_is_certain(self):
        head = matrix(name="[a, b]")

        handoffs = self.two_jobs(self.X, DOWNLOAD.format(name=self.X), head, head)

        self.assertEqual((self.edges(handoffs), handoffs.exits), ([((self.X,), False)], []))

    def test_the_same_matrix_expression_over_different_values_matches_only_what_they_share(self):
        handoffs = self.two_jobs(
            "p-" + self.X,
            DOWNLOAD.format(name="p-" + self.X),
            matrix(name="[a, b]"),
            matrix(name="[b, c]"),
        )

        self.assertEqual(self.edges(handoffs), [(("p-" + self.X,), False)])

    def test_the_same_matrix_expression_over_values_that_share_nothing_matches_nothing(self):
        handoffs = self.two_jobs(
            "p-" + self.X,
            DOWNLOAD.format(name="p-" + self.X),
            matrix(name="[a]"),
            matrix(name="[c]"),
        )

        self.assertEqual(handoffs.edges, [])

    def test_an_empty_exclude_entry_removes_nothing(self):
        handoffs = self.two_jobs(
            self.X, DOWNLOAD.format(name="a"), matrix(name="[a]", exclude="[{}]")
        )

        self.assertEqual(self.edges(handoffs), [((self.X,), False)])

    def test_a_download_named_by_a_matrix_takes_the_literal_upload_its_values_name(self):
        handoffs = self.two_jobs("a", DOWNLOAD.format(name=self.X), "", matrix(name="[a, b]"))

        self.assertEqual((self.edges(handoffs), handoffs.exits), ([(("a",), False)], []))

    def test_a_download_named_by_a_matrix_whose_values_are_not_the_upload_takes_nothing(self):
        handoffs = self.two_jobs("z", DOWNLOAD.format(name=self.X), "", matrix(name="[a, b]"))

        self.assertEqual(self.edges(handoffs), [])

    def test_the_same_expression_without_known_values_is_a_guess(self):
        handoffs = self.two_jobs(self.X, DOWNLOAD.format(name=self.X))

        self.assertEqual(
            (self.edges(handoffs), [row.uncertain for row in handoffs.exits]),
            ([((self.X,), True)], [True]),
        )

    def test_the_same_expression_is_certain_only_when_its_value_is_the_same_for_the_run(self):
        for expression, certain in (
            ("${{ github.sha }}", True),
            ("${{ needs.build.outputs.x }}", True),
            ("${{ inputs.x }}", True),
            ("${{ vars.x }}", True),
            ("${{ format('{0}-{1}', github.sha, inputs.x) }}", True),
            ("${{ steps.s.outputs.x }}", False),
            ("${{ runner.os }}", False),
            ("${{ github.job }}", False),
            ("${{ github.action_path }}", False),
            ("${{ env.X }}", False),
            ("${{ format('{0}', github.sha, runner.os) }}", False),
            ("${{ hashFiles('a') }}", False),
            ("${{ github['job'] }}", False),
        ):
            with self.subTest(expression):
                handoffs = self.two_jobs("n-" + expression, DOWNLOAD.format(name="n-" + expression))

                self.assertEqual(self.edges(handoffs)[0][1], not certain)

    def test_an_env_variable_of_the_workflow_is_shared_unless_a_job_sets_it(self):
        text = "on: push\nenv:\n  X: v\njobs:\n" + "{build}{deploy}"
        up = UPLOAD.format(name="${{ env.X }}")
        down = DOWNLOAD.format(name="${{ env.X }}")
        for build_head, deploy_head, certain in (
            ("", "", True),
            ("    env:\n      x: w\n", "", False),
            ("", "    env:\n      X: w\n", False),
        ):
            with self.subTest((build_head, deploy_head)):
                w = self.workflow(
                    text.format(
                        build=job("build", up, head=build_head),
                        deploy=job("deploy", down, head="    needs: build\n" + deploy_head),
                    )
                )

                self.assertEqual(self.edges(w.handoffs)[0][1], not certain)

    def test_a_glob_that_covers_the_expression_is_certain_and_leaves_no_exit(self):
        for upload, pattern in (
            ("digests-${{ steps.p.outputs.n }}", "digests-*"),
            ("allure-results-${{ env.X }}", "allure-results*"),
            ("a-${{ env.X }}-b", "a-*-b"),
        ):
            with self.subTest(pattern):
                handoffs = self.two_jobs(upload, download(pattern=f"'{pattern}'"))

                self.assertEqual((self.edges(handoffs), handoffs.exits), ([((upload,), False)], []))

    def test_a_glob_that_only_some_values_satisfy_is_a_guess(self):
        for pattern in ("digests-a*", "digests-?", "digests-??*", "*-x", "digests-"):
            with self.subTest(pattern):
                handoffs = self.two_jobs("digests-${{ env.X }}", download(pattern=f"'{pattern}'"))

                self.assertEqual(self.edges(handoffs), [(("digests-${{ env.X }}",), True)])

    def test_a_matrix_key_that_is_an_expression_or_not_text_is_unknown(self):
        for value in (
            "${{ fromJson(vars.l) }}",
            "[a, '${{ vars.x }}']",
            "[a, [b]]",
            "[a, {k: v}]",
        ):
            with self.subTest(value):
                handoffs = self.two_jobs(self.X, DOWNLOAD.format(name="a"), matrix(name=value))

                self.assertEqual(self.edges(handoffs), [])
                self.assertEqual(
                    [(row.name, row.uncertain) for row in handoffs.exits], [(self.X, True)]
                )

    def test_an_include_that_is_an_expression_makes_every_key_unknown(self):
        head = matrix(name="[a]", include="${{ fromJson(vars.l) }}")

        handoffs = self.two_jobs(self.X, DOWNLOAD.format(name="a"), head)

        self.assertEqual(self.edges(handoffs), [])
        self.assertEqual([(row.name, row.uncertain) for row in handoffs.exits], [(self.X, True)])

    def test_include_adds_values_and_a_literal_exclude_removes_a_combination(self):
        head = matrix(name="[a, b]", include="[{name: c}]", exclude="[{name: a}]")
        for name, found in (("a", False), ("b", True), ("c", True)):
            with self.subTest(name):
                handoffs = self.two_jobs(self.X, DOWNLOAD.format(name=name), head)

                self.assertEqual(bool(handoffs.edges), found)

    def test_an_exclude_that_names_another_key_leaves_the_name_as_written(self):
        head = matrix(name="[a]", os="[x]", exclude="[{name: a, os: y}]")

        handoffs = self.two_jobs(self.X, DOWNLOAD.format(name="a"), head)

        self.assertEqual(self.edges(handoffs), [])

    def test_matrix_keys_and_references_ignore_case(self):
        handoffs = self.two_jobs(
            "${{ matrix.NAME }}", DOWNLOAD.format(name="a"), matrix(Name="[a]")
        )

        self.assertEqual(self.edges(handoffs), [(("${{ matrix.NAME }}",), False)])

    def test_a_matrix_of_many_combinations_is_not_expanded_and_costs_nothing(self):
        keys = {f"k{i}": f"[{', '.join(str(n) for n in range(60))}]" for i in range(6)}
        name = "-".join(f"${{{{ matrix.k{i} }}}}" for i in range(6))

        handoffs = self.two_jobs(name, DOWNLOAD.format(name="1-1-1-1-1-1"), matrix(**keys))

        self.assertEqual(self.edges(handoffs), [((name,), True)])

    def test_a_matrix_of_exactly_the_limit_is_expanded_and_one_more_is_not(self):
        for first, second, expanded in ((8, 8, True), (2, 32, True), (13, 5, False)):
            with self.subTest((first, second)):
                name = "${{ matrix.a }}-${{ matrix.b }}"

                handoffs = self.two_jobs(
                    name,
                    DOWNLOAD.format(name="1-1"),
                    matrix(
                        a=f"[{', '.join(map(str, range(first)))}]",
                        b=f"[{', '.join(map(str, range(second)))}]",
                    ),
                )

                self.assertEqual(self.edges(handoffs), [((name,), not expanded)])

    def test_the_same_expression_over_too_many_values_to_expand_is_certain_only_for_equal_values(
        self,
    ):
        name = "${{ matrix.a }}-${{ matrix.b }}"
        values = f"[{', '.join(map(str, range(10)))}]"
        other = f"[{', '.join(map(str, range(1, 11)))}]"
        for second, certain in ((values, True), (other, False)):
            with self.subTest(second):
                handoffs = self.two_jobs(
                    name,
                    DOWNLOAD.format(name=name),
                    matrix(a=values, b=values),
                    matrix(a=values, b=second),
                )

                self.assertEqual(self.edges(handoffs), [((name,), not certain)])

    def test_numbers_booleans_and_null_are_literal_matrix_values(self):
        head = matrix(name="[1, true, 2.5, null]")
        for download_name, found in (("1", True), ("true", True), ("2.5", True), ("x", False)):
            with self.subTest(download_name):
                handoffs = self.two_jobs(self.X, DOWNLOAD.format(name=f"'{download_name}'"), head)

                self.assertEqual(self.edges(handoffs), [((self.X,), False)] if found else [])

    def test_a_string_inside_an_expression_does_not_name_a_context(self):
        expression = "${{ format('runner.os-{0}', github.sha) }}"

        handoffs = self.two_jobs(expression, DOWNLOAD.format(name=expression))

        self.assertEqual(self.edges(handoffs), [((expression,), False)])

    def test_an_upload_renamed_by_a_called_workflow_meets_the_download_that_spells_it(self):
        model = self.read(
            {
                ".github/workflows/w.yml": wf(
                    "  build:\n    uses: ./.github/workflows/c.yml\n",
                    job("deploy", DOWNLOAD.format(name="dist"), head="    needs: build\n"),
                ),
                ".github/workflows/c.yml": (
                    "on: workflow_call\njobs:\n  meta:\n    runs-on: ubuntu-latest\n"
                    "    outputs:\n      n: dist\n    steps: []\n"
                    "  b:\n    needs: meta\n    runs-on: ubuntu-latest\n    steps:\n"
                    + UPLOAD.format(name="${{ needs.meta.outputs.n }}")
                ),
            }
        )

        handoffs = model.workflows["w"].handoffs

        self.assertEqual(
            ([(e.files, e.uncertain) for e in handoffs.edges], handoffs.exits),
            ([(("dist",), False)], []),
        )

    def test_an_exit_of_a_called_workflow_carries_the_name_the_upload_got(self):
        model = self.read(
            {
                ".github/workflows/w.yml": wf(
                    job("meta", head="    outputs:\n      n: zzz\n"),
                    "  build:\n    needs: meta\n    uses: ./.github/workflows/c.yml\n",
                ),
                ".github/workflows/c.yml": (
                    "on: workflow_call\njobs:\n  meta:\n    runs-on: ubuntu-latest\n"
                    "    outputs:\n      n: dist\n    steps: []\n"
                    "  b:\n    needs: meta\n    runs-on: ubuntu-latest\n    steps:\n"
                    + UPLOAD.format(name="${{ needs.meta.outputs.n }}")
                ),
            }
        )

        exits = model.workflows["w"].handoffs.exits

        self.assertEqual([(row.name, row.uncertain) for row in exits], [("dist", False)])

    def test_an_output_that_holds_other_text_around_an_expression_is_followed_not_guessed(self):
        w = self.workflow(
            wf(
                job(
                    "build",
                    UPLOAD.format(name="dist"),
                    head="    outputs:\n      n: web-${{ steps.s.outputs.v }}\n",
                ),
                job(
                    "deploy",
                    DOWNLOAD.format(name="${{ needs.build.outputs.n }}"),
                    head="    needs: build\n",
                ),
            )
        )

        self.assertEqual([edge.files for edge in w.handoffs.edges], [()])


class OpaqueUploadTests(RepoCase):
    X = "${{ matrix.t }}"

    def flow(self, steps_a: str, steps_b: str):
        return self.workflow(
            wf(job("a", steps_a), job("b", steps_b, head="    needs: a\n"))
        ).handoffs

    def files(self, handoffs):
        return [edge.files for edge in handoffs.edges if edge.files]

    def test_a_download_with_a_pattern_takes_the_upload_that_is_all_expression(self):
        handoffs = self.flow(UPLOAD.format(name=self.X), download(pattern="'doc*'"))

        self.assertEqual(self.files(handoffs), [(self.X,)])

    def test_a_download_with_a_plain_name_does_not(self):
        handoffs = self.flow(UPLOAD.format(name=self.X), DOWNLOAD.format(name="docs"))

        self.assertEqual(self.files(handoffs), [])

    def test_the_upload_nothing_takes_stays_an_uncertain_exit(self):
        handoffs = self.flow(UPLOAD.format(name=self.X), DOWNLOAD.format(name="docs"))

        self.assertEqual([(row.name, row.uncertain) for row in handoffs.exits], [(self.X, True)])

    def test_a_download_by_ids_does_not(self):
        handoffs = self.flow(UPLOAD.format(name=self.X), download(**{"artifact-ids": "'7'"}))

        self.assertEqual(self.files(handoffs), [])


class MatrixNameTests(RepoCase):
    def flow(self, matrix: str, download_name: str, extra_upload: str = ""):
        w = self.workflow(
            wf(
                job(
                    "build",
                    UPLOAD.format(name="${{ matrix.target }}") + extra_upload,
                    head=f"    strategy:\n      matrix:\n{matrix}",
                ),
                job("deploy", DOWNLOAD.format(name=download_name), head="    needs: build\n"),
            )
        )
        return w.handoffs

    def test_a_matrix_value_names_the_upload_a_literal_download_takes(self):
        handoffs = self.flow("        target: [dist, docs]\n", "docs")

        self.assertEqual(
            (handoffs.edges, handoffs.exits),
            ([Edge("build", "deploy", ("${{ matrix.target }}",), ())], []),
        )

    def test_a_value_added_by_include_names_the_upload_too(self):
        matrix = "        os: [a]\n        include:\n          - target: extra\n"

        handoffs = self.flow(matrix, "extra")

        self.assertEqual([edge.uncertain for edge in handoffs.edges], [False])

    def test_a_download_that_no_matrix_value_names_takes_nothing(self):
        handoffs = self.flow("        target: [dist]\n", "docs")

        self.assertEqual(handoffs.edges, [])

    def test_an_unknown_matrix_gives_an_uncertain_exit_and_no_edge_to_a_plain_download(self):
        handoffs = self.flow("        os: [a]\n", "docs")

        self.assertEqual(
            (handoffs.edges, [(row.name, row.uncertain) for row in handoffs.exits]),
            ([], [("${{ matrix.target }}", True)]),
        )

    def test_a_download_with_a_better_match_gets_no_uncertain_edge(self):
        handoffs = self.flow("        os: [a]\n", "docs", UPLOAD.format(name="docs"))

        self.assertEqual([edge.files for edge in handoffs.edges], [("docs",)])


class FileOrderAndSpellingTests(RepoCase):
    UP_ID = (
        "      - id: u\n        uses: actions/upload-artifact@v4\n        with: {name: report}\n"
    )
    OUTPUT = "    outputs:\n      rid: ${{ steps.u.outputs.artifact-id }}\n"

    def test_a_download_by_ids_of_a_called_workflow_does_not_read_the_callers_outputs(self):
        model = self.read(
            {
                ".github/workflows/w.yml": wf(
                    job("up", self.UP_ID, head=self.OUTPUT),
                    "  call:\n    needs: up\n    uses: ./.github/workflows/c.yml\n",
                ),
                ".github/workflows/c.yml": (
                    "on: workflow_call\njobs:\n  x:\n    runs-on: ubuntu-latest\n    steps:\n"
                    + download(**{"artifact-ids": "${{ needs.up.outputs.rid }}"})
                ),
            }
        )

        handoffs = model.workflows["w"].handoffs

        self.assertEqual(
            ([edge for edge in handoffs.edges if edge.files], [row.name for row in handoffs.exits]),
            ([], ["report"]),
        )

    def test_a_download_by_ids_inside_a_local_action_reads_the_outputs_of_the_workflow(self):
        model = self.read(
            {
                "actions/get/action.yml": action(
                    steps="- uses: actions/download-artifact@v4\n  with:\n"
                    "    artifact-ids: ${{ needs.up.outputs.rid }}\n"
                ),
                ".github/workflows/w.yml": wf(
                    job("up", self.UP_ID, head=self.OUTPUT),
                    job("use", "      - uses: ./actions/get\n", head="    needs: up\n"),
                ),
            }
        )

        self.assertEqual(
            [edge.files for edge in model.workflows["w"].handoffs.edges], [("report",)]
        )

    def test_an_empty_output_leaves_the_name_unfollowed_so_the_match_is_uncertain(self):
        w = self.workflow(
            wf(
                job("meta", UPLOAD.format(name="dist"), head="    outputs:\n      name: ''\n"),
                job(
                    "deploy",
                    DOWNLOAD.format(name="${{ needs.meta.outputs.name }}"),
                    head="    needs: meta\n",
                ),
            )
        )

        self.assertEqual(
            [(edge.files, edge.uncertain) for edge in w.handoffs.edges], [(("dist",), True)]
        )

    def test_one_edge_is_uncertain_when_any_of_its_files_is(self):
        w = self.workflow(
            wf(
                job(
                    "build",
                    UPLOAD.format(name="bin-${{ matrix.os }}") + UPLOAD.format(name="bin-a"),
                ),
                job("deploy", download(pattern="'bin-a*'"), head="    needs: build\n"),
            )
        )

        self.assertEqual(
            [(edge.files, edge.uncertain) for edge in w.handoffs.edges],
            [(("bin-${{ matrix.os }}", "bin-a"), True)],
        )

    def test_a_pattern_with_an_expression_makes_the_match_uncertain(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin-a-1")),
                job(
                    "deploy",
                    download(pattern="'bin-${{ matrix.os }}-*'"),
                    head="    needs: build\n",
                ),
            )
        )

        self.assertEqual([edge.uncertain for edge in w.handoffs.edges], [True])

    def test_the_id_of_an_upload_step_and_the_step_it_is_read_from_ignore_case(self):
        for written, read in (("Up", "up"), ("up", "UP")):
            with self.subTest(written):
                w = self.workflow(
                    wf(
                        job(
                            "a",
                            f"      - id: {written}\n        uses: actions/upload-artifact@v4\n"
                            "        with: {name: report}\n",
                            head=f"    outputs:\n      rid: ${{{{ steps.{read}.outputs.artifact-id }}}}\n",
                        ),
                        job(
                            "b",
                            download(**{"artifact-ids": "${{ needs.a.outputs.rid }}"}),
                            head="    needs: a\n",
                        ),
                    )
                )

                self.assertEqual([edge.files for edge in w.handoffs.edges], [("report",)])

    def test_ids_separated_by_commas_follow_each_output(self):
        w = self.workflow(
            wf(
                job("a", self.UP_ID, head=self.OUTPUT),
                job(
                    "c",
                    UPLOAD.format(name="second").replace(
                        "name: second", "name: second\n        id: v"
                    ),
                    head="    outputs:\n      rid: ${{ steps.v.outputs.artifact-id }}\n",
                ),
                job(
                    "b",
                    download(
                        **{
                            "artifact-ids": "'${{ needs.a.outputs.rid }}, ${{ needs.c.outputs.rid }}'"
                        }
                    ),
                    head="    needs: [a, c]\n",
                ),
            )
        )

        self.assertEqual(
            sorted((edge.producer, edge.files) for edge in w.handoffs.edges),
            [("a", ("report",)), ("c", ("second",))],
        )

    def test_a_name_with_spaces_around_it_is_the_name_without_them(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="dist")),
                job("deploy", download(name="'  dist '"), head="    needs: build\n"),
            )
        )

        self.assertEqual([edge.files for edge in w.handoffs.edges], [("dist",)])

    def test_an_entry_is_named_by_name_before_pattern(self):
        w = self.workflow(
            wf(
                job(
                    "use",
                    download(
                        name="dist", pattern="'bin-*'", **{"run-id": "123", "github-token": "t"}
                    ),
                )
            )
        )

        self.assertEqual([row.name for row in w.handoffs.entries], ["dist"])


class OtherRunTests(RepoCase):
    def read_job(self, download_step: str, repository: str | None = None):
        w = self.read(
            {
                ".github/workflows/w.yml": wf(
                    job("build", UPLOAD.format(name="dist")),
                    job("use", download_step, head="    needs: build\n"),
                )
            },
            repository=repository,
        ).workflows["w"]
        return w.handoffs

    def test_a_download_with_a_run_id_and_a_token_takes_nothing_from_this_run(self):
        handoffs = self.read_job(
            download(
                name="dist",
                **{"run-id": "${{ inputs.previous }}", "github-token": "${{ github.token }}"},
            )
        )

        self.assertEqual(([row.name for row in handoffs.exits], handoffs.edges), (["dist"], []))

    def test_a_download_of_another_run_is_an_entry_from_outside(self):
        handoffs = self.read_job(
            download(name="dist", **{"run-id": "123", "github-token": "${{ github.token }}"})
        )

        self.assertEqual(
            handoffs.entries, [Handoff("use", HandoffKind.RUN_ARTIFACT, "dist", "step")]
        )

    def test_an_entry_from_another_run_keeps_the_condition_of_its_step(self):
        step = download(name="dist", **{"run-id": "123", "github-token": "t"})
        handoffs = self.read_job(
            step.replace("        with:", "        if: always()\n        with:")
        )

        self.assertEqual(handoffs.entries[0].condition, "always()")

    def test_an_entry_from_another_run_is_named_by_pattern_then_ids_then_star(self):
        for inputs, label in (
            ({"pattern": "'bin-*'"}, "bin-*"),
            ({"artifact-ids": "'7'"}, "7"),
            ({}, "*"),
        ):
            with self.subTest(label):
                handoffs = self.read_job(
                    download(**inputs, **{"run-id": "123", "github-token": "t"})
                )

                self.assertEqual(entry_names(handoffs), [("use", label)])

    def test_an_entry_from_a_literal_run_or_repository_is_certain(self):
        for inputs in ({"run-id": "123"}, {"repository": "other/repo", "run-id": "${{ x.y }}"}):
            with self.subTest(inputs):
                handoffs = self.read_job(download(name="dist", **inputs, **{"github-token": "t"}))

                self.assertFalse(handoffs.entries[0].uncertain)

    def test_an_entry_from_a_run_known_only_at_run_time_is_uncertain(self):
        for inputs in (
            {"run-id": "${{ steps.find.outputs.id }}"},
            {"repository": "${{ inputs.r }}"},
        ):
            with self.subTest(inputs):
                handoffs = self.read_job(download(name="dist", **inputs, **{"github-token": "t"}))

                self.assertTrue(handoffs.entries[0].uncertain)

    def test_a_literal_run_id_is_certain_even_in_this_repository(self):
        for repository in ("${{ github.repository }}", "me/own"):
            with self.subTest(repository):
                handoffs = self.read_job(
                    download(
                        name="dist",
                        repository=repository,
                        **{"run-id": "123", "github-token": "t"},
                    ),
                    repository="me/own",
                )

                self.assertEqual(
                    [(row.name, row.uncertain) for row in handoffs.entries], [("dist", False)]
                )

    def test_the_run_that_triggered_this_one_is_certainly_another_run(self):
        step = download(
            name="dist", **{"run-id": "${{ github.event.workflow_run.id }}", "github-token": "t"}
        )

        handoffs = self.read_job(step)

        self.assertEqual([(row.name, row.uncertain) for row in handoffs.entries], [("dist", False)])

    def test_an_expression_run_id_in_this_repository_is_uncertain_and_takes_nothing_here(self):
        step = download(
            name="dist",
            repository="me/own",
            **{"run-id": "${{ steps.find.outputs.id }}", "github-token": "t"},
        )

        handoffs = self.read_job(step, repository="me/own")

        self.assertEqual(
            ([row.uncertain for row in handoffs.entries], handoffs.edges), ([True], [])
        )

    def test_a_run_id_that_is_the_current_run_reads_this_run(self):
        step = download(
            name="dist", **{"run-id": "${{ github.run_id }}", "github-token": "${{ github.token }}"}
        )

        handoffs = self.read_job(step)

        self.assertEqual(
            (handoffs.edges, handoffs.entries), ([Edge("build", "use", ("dist",), ())], [])
        )

    def test_the_current_run_is_recognised_whatever_the_spacing_and_case(self):
        step = download(name="dist", **{"run-id": "${{GITHUB.run_id}}", "github-token": "t"})

        self.assertEqual(self.read_job(step).entries, [])

    def test_a_repository_that_is_this_one_reads_this_run(self):
        step = download(name="dist", repository="Own/Repo", **{"github-token": "t"})

        self.assertEqual(self.read_job(step, repository="own/repo").entries, [])

    def test_the_repository_expression_of_the_current_one_reads_this_run(self):
        step = download(name="dist", repository="${{ github.repository }}", **{"github-token": "t"})

        self.assertEqual(self.read_job(step).entries, [])

    def test_another_repository_reads_another_run(self):
        step = download(name="dist", repository="other/repo", **{"github-token": "t"})

        handoffs = self.read_job(step, repository="own/repo")

        self.assertEqual(entry_names(handoffs), [("use", "dist")])

    def test_a_run_id_without_a_token_is_ignored_by_the_action_and_reads_this_run(self):
        step = download(name="dist", **{"run-id": "123"})

        handoffs = self.read_job(step)

        self.assertEqual((len(handoffs.edges), handoffs.entries), (1, []))

    def test_a_run_id_given_through_an_input_is_resolved_first(self):
        model = self.read(
            {
                "actions/get/action.yml": action(
                    steps="- uses: actions/download-artifact@v4\n  with:\n    name: dist\n"
                    "    github-token: t\n    run-id: ${{ inputs.run }}\n",
                    extra="inputs:\n  run:\n    default: ${{ github.run_id }}\n",
                ),
                ".github/workflows/w.yml": wf(job("a", "      - uses: ./actions/get\n")),
            }
        )

        self.assertEqual(model.workflows["w"].handoffs.entries, [])


class ArtifactIdsTests(RepoCase):
    PRODUCER = (
        "      - id: report\n        uses: actions/upload-artifact@v4\n        with: {name: report}\n"
        + UPLOAD.format(name="logs")
    )

    def flow(self, ids: str, extra_jobs: str = "", producer_outputs: str | None = None):
        outputs = (
            producer_outputs or "    outputs:\n      rid: ${{ steps.report.outputs.artifact-id }}\n"
        )
        return self.workflow(
            wf(
                job("a", self.PRODUCER, head=outputs),
                job("b", download(**{"artifact-ids": ids}), head="    needs: a\n"),
            )
            + extra_jobs
        ).handoffs

    def test_ids_read_from_a_needs_output_take_only_that_upload(self):
        handoffs = self.flow("${{ needs.a.outputs.rid }}")

        self.assertEqual(handoffs.edges, [Edge("a", "b", ("report",), ("rid",))])

    def test_the_uploads_the_ids_do_not_name_stay_exits(self):
        handoffs = self.flow("${{ needs.a.outputs.rid }}")

        self.assertEqual([row.name for row in handoffs.exits], ["logs"])

    def test_the_job_and_output_names_are_matched_without_regard_to_case(self):
        handoffs = self.flow("${{ needs.A.outputs.RID }}")

        self.assertEqual(handoffs.edges[0].files, ("report",))

    def test_ids_that_cannot_be_followed_take_no_file(self):
        for ids in (
            "'123'",
            "${{ steps.x.outputs.id }}",
            "${{ needs.a.outputs.other }}",
            "${{ inputs.ids }}",
        ):
            with self.subTest(ids):
                handoffs = self.flow(ids)

                self.assertEqual(handoffs.edges[0].files if handoffs.edges else (), ())
                self.assertEqual(sorted(row.name for row in handoffs.exits), ["logs", "report"])

    def test_an_output_that_is_not_the_id_of_an_upload_step_is_not_followed(self):
        handoffs = self.flow(
            "${{ needs.a.outputs.rid }}",
            producer_outputs="    outputs:\n      rid: ${{ steps.other.outputs.artifact-id }}\n",
        )

        self.assertEqual(sorted(row.name for row in handoffs.exits), ["logs", "report"])

    def test_ids_do_not_hide_the_uploads_of_unrelated_jobs(self):
        w = self.workflow(
            wf(
                job(
                    "a",
                    self.PRODUCER,
                    head="    outputs:\n      rid: ${{ steps.report.outputs.artifact-id }}\n",
                ),
                job("c", UPLOAD.format(name="elsewhere")),
                job(
                    "b",
                    download(**{"artifact-ids": "${{ needs.a.outputs.rid }}"}),
                    head="    needs: [a, c]\n",
                ),
            )
        )

        self.assertEqual(sorted(row.name for row in w.handoffs.exits), ["elsewhere", "logs"])


class MergeTests(RepoCase):
    MERGE = "      - uses: actions/upload-artifact/merge@v4\n"

    def test_a_merge_takes_every_artifact_by_default_and_uploads_merged_artifacts(self):
        w = self.workflow(
            wf(
                job("a", UPLOAD.format(name="x")),
                job("m", self.MERGE, head="    needs: a\n"),
                job("z", DOWNLOAD.format(name="merged-artifacts"), head="    needs: m\n"),
            )
        )

        self.assertEqual(
            (w.handoffs.edges, w.handoffs.exits),
            ([Edge("a", "m", ("x",), ()), Edge("m", "z", ("merged-artifacts",), ())], []),
        )

    def test_a_merge_takes_the_artifacts_that_match_its_pattern_into_its_name(self):
        merge = self.MERGE + "        with:\n          pattern: 'part-*'\n          name: all\n"
        w = self.workflow(
            wf(
                job("a", UPLOAD.format(name="part-1") + UPLOAD.format(name="other")),
                job("m", merge, head="    needs: a\n"),
            )
        )

        self.assertEqual(
            (w.handoffs.edges, [row.name for row in w.handoffs.exits]),
            ([Edge("a", "m", ("part-1",), ())], ["other", "all"]),
        )

    def test_a_merge_does_not_take_its_own_result(self):
        w = self.workflow(wf(job("m", self.MERGE)))

        self.assertEqual([row.name for row in w.handoffs.exits], ["merged-artifacts"])

    def test_a_merge_in_a_composite_action_counts_for_the_calling_job(self):
        model = self.read(
            {
                "actions/m/action.yml": action(steps="- uses: actions/upload-artifact/merge@v4\n"),
                ".github/workflows/w.yml": wf(
                    job("a", UPLOAD.format(name="x")),
                    job("m", "      - uses: ./actions/m\n", head="    needs: a\n"),
                ),
            }
        )

        self.assertEqual(model.workflows["w"].handoffs.edges, [Edge("a", "m", ("x",), ())])


class UncertainTests(RepoCase):
    def test_a_file_matched_through_an_expression_makes_an_uncertain_edge(self):
        w = self.workflow(
            wf(
                job("a", UPLOAD.format(name="bin-${{ matrix.os }}")),
                job("b", DOWNLOAD.format(name="bin-linux"), head="    needs: a\n"),
            )
        )

        self.assertTrue(w.handoffs.edges[0].uncertain)

    def test_a_file_matched_by_its_literal_name_makes_a_certain_edge(self):
        w = self.workflow(
            wf(
                job("a", UPLOAD.format(name="bin")),
                job("b", DOWNLOAD.format(name="bin"), head="    needs: a\n"),
            )
        )

        self.assertFalse(w.handoffs.edges[0].uncertain)

    def test_a_glob_pattern_over_literal_names_is_certain(self):
        w = self.workflow(
            wf(
                job("a", UPLOAD.format(name="bin-linux")),
                job("b", download(pattern="'bin-*'"), head="    needs: a\n"),
            )
        )

        self.assertFalse(w.handoffs.edges[0].uncertain)

    def test_an_expression_name_taken_by_a_download_of_everything_is_certain(self):
        w = self.workflow(
            wf(
                job("a", UPLOAD.format(name="bin-${{ matrix.os }}")),
                job("b", "      - uses: actions/download-artifact@v4\n", head="    needs: a\n"),
            )
        )

        self.assertFalse(w.handoffs.edges[0].uncertain)

    def test_an_edge_is_certain_when_one_download_takes_the_file_without_a_guess(self):
        w = self.workflow(
            wf(
                job("a", UPLOAD.format(name="bin-${{ matrix.os }}")),
                job(
                    "b",
                    DOWNLOAD.format(name="bin-linux")
                    + "      - uses: actions/download-artifact@v4\n",
                    head="    needs: a\n",
                ),
            )
        )

        self.assertFalse(w.handoffs.edges[0].uncertain)

    def test_an_exit_whose_name_holds_an_expression_is_uncertain(self):
        w = self.workflow(wf(job("a", UPLOAD.format(name="bin-${{ matrix.os }}"))))

        self.assertTrue(w.handoffs.exits[0].uncertain)

    def test_an_exit_with_a_literal_name_is_certain(self):
        w = self.workflow(wf(job("a", UPLOAD.format(name="bin"))))

        self.assertFalse(w.handoffs.exits[0].uncertain)

    def test_a_name_that_is_only_an_expression_is_not_taken_by_a_literal_download_that_has_a_match(
        self,
    ):
        w = self.workflow(
            wf(
                job("a", UPLOAD.format(name="${{ matrix.name }}") + UPLOAD.format(name="report")),
                job("b", DOWNLOAD.format(name="report"), head="    needs: a\n"),
            )
        )

        self.assertEqual(
            (w.handoffs.edges, [row.name for row in w.handoffs.exits]),
            ([Edge("a", "b", ("report",), (), False)], ["${{ matrix.name }}"]),
        )

    def test_a_name_that_is_only_an_expression_is_taken_by_the_same_expression(self):
        w = self.workflow(
            wf(
                job("a", UPLOAD.format(name="${{ inputs.name }}")),
                job("b", DOWNLOAD.format(name="${{inputs.name}}"), head="    needs: a\n"),
            )
        )

        self.assertEqual(w.handoffs.exits, [])

    def test_a_name_that_is_only_an_expression_is_taken_by_a_pattern_and_by_a_download_of_everything(
        self,
    ):
        for step in (download(pattern="'*'"), "      - uses: actions/download-artifact@v4\n"):
            with self.subTest(step):
                w = self.workflow(
                    wf(
                        job("a", UPLOAD.format(name="${{ matrix.name }}")),
                        job("b", step, head="    needs: a\n"),
                    )
                )

                self.assertEqual(w.handoffs.exits, [])

    def test_a_download_named_by_a_needs_output_takes_the_upload_the_output_names(self):
        w = self.workflow(
            wf(
                job(
                    "a",
                    "      - id: up\n        uses: actions/upload-artifact@v4\n"
                    "        with:\n          name: ${{ steps.up.outputs.label }}\n",
                    head="    outputs:\n      label: ${{ steps.up.outputs.label }}\n",
                ),
                job(
                    "b",
                    DOWNLOAD.format(name="${{ needs.A.outputs.LABEL }}"),
                    head="    needs: a\n",
                ),
            )
        )

        self.assertEqual(
            (w.handoffs.edges, w.handoffs.exits),
            ([Edge("a", "b", ("${{ steps.up.outputs.label }}",), ("label",), False)], []),
        )

    def test_a_download_named_by_a_needs_output_of_another_text_takes_nothing(self):
        w = self.workflow(
            wf(
                job(
                    "a",
                    UPLOAD.format(name="${{ matrix.x }}"),
                    head="    outputs:\n      label: other\n",
                ),
                job(
                    "b", DOWNLOAD.format(name="${{ needs.a.outputs.label }}"), head="    needs: a\n"
                ),
            )
        )

        self.assertEqual([row.name for row in w.handoffs.exits], ["${{ matrix.x }}"])

    def test_a_download_name_that_is_only_an_expression_does_not_take_every_upload(self):
        w = self.workflow(
            wf(
                job("a", UPLOAD.format(name="report")),
                job("b", DOWNLOAD.format(name="${{ inputs.which }}"), head="    needs: a\n"),
            )
        )

        self.assertEqual([row.name for row in w.handoffs.exits], ["report"])


class CaseInsensitiveNamesTests(RepoCase):
    def test_outputs_are_read_whatever_the_case_of_the_job_and_the_output(self):
        w = self.workflow(
            wf(
                job("Build", "", head="    outputs:\n      Version: x\n"),
                job(
                    "use",
                    "      - run: echo ${{ needs.BUILD.outputs.VERSION }}\n",
                    head="    needs: Build\n",
                ),
            )
        )

        self.assertEqual(w.handoffs.edges, [Edge("Build", "use", (), ("Version",))])

    def test_the_bracket_form_is_matched_without_regard_to_case_too(self):
        w = self.workflow(
            wf(
                job("build", "", head="    outputs:\n      v: x\n"),
                job(
                    "use",
                    "      - run: echo ${{ needs['BUILD'].outputs['V'] }}\n",
                    head="    needs: build\n",
                ),
            )
        )

        self.assertEqual(w.handoffs.edges[0].values, ("v",))

    def test_an_output_written_two_ways_is_listed_once(self):
        text = "      - run: echo ${{ needs.a.outputs.v }} ${{ needs.a.outputs.V }}\n"
        w = self.workflow(wf(job("a"), job("b", text, head="    needs: a\n")))

        self.assertEqual(w.handoffs.edges[0].values, ("v",))

    def test_needs_names_a_job_whatever_its_case(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin")),
                job("use", DOWNLOAD.format(name="bin"), head="    needs: [BUILD]\n"),
            )
        )

        self.assertEqual(w.handoffs.edges, [Edge("build", "use", ("bin",), ())])

    def test_inputs_are_resolved_in_the_bracket_form_and_whatever_the_case(self):
        for spelling in ("${{ inputs['n'] }}", "${{ Inputs.N }}", "${{ inputs[ 'N' ] }}"):
            with self.subTest(spelling):
                model = self.read(
                    {
                        "actions/up/action.yml": action(
                            steps=f'- uses: actions/upload-artifact@v4\n  with: {{name: "{spelling}"}}\n',
                            extra="inputs:\n  n: {}\n",
                        ),
                        ".github/workflows/w.yml": wf(
                            job("a", "      - uses: ./actions/up\n        with: {n: dist}\n")
                        ),
                    }
                )

                self.assertEqual(
                    [row.name for row in model.workflows["w"].handoffs.exits], ["dist"]
                )


class RuleInputTests(RepoCase):
    def exits(self, given: str) -> list[Handoff]:
        model = self.read(
            {
                "actions/rel/action.yml": action(
                    steps="- uses: softprops/action-gh-release@v2\n  with:\n    files: ${{ inputs.f }}\n",
                    extra="inputs:\n  f:\n    default: ''\n",
                ),
                ".github/workflows/w.yml": wf(job("a", f"      - uses: ./actions/rel\n{given}")),
            }
        )
        return model.workflows["w"].handoffs.exits

    def test_a_rule_input_that_resolves_to_nothing_does_not_match(self):
        self.assertEqual(self.exits(""), [])

    def test_a_rule_input_that_resolves_to_a_value_matches(self):
        self.assertEqual(len(self.exits("        with: {f: dist.zip}\n")), 1)


class SameJobTests(RepoCase):
    def exits(self, name: str, head: str = ""):
        steps = UPLOAD.format(name=name) + DOWNLOAD.format(name=name)
        return self.workflow(wf(job("a", steps, head=head))).handoffs.exits

    def test_the_same_expression_in_one_job_is_one_artifact_whatever_its_context(self):
        for expression in ("r-${{ steps.v.outputs.n }}", "r-${{ runner.os }}", "${{ env.N }}"):
            with self.subTest(expression):
                self.assertEqual(self.exits(expression, head="    env:\n      N: x\n"), [])

    def test_the_same_dynamic_matrix_expression_in_one_job_is_one_artifact(self):
        head = matrix(k="${{ fromJson(vars.L) }}")

        self.assertEqual(self.exits("r-${{ matrix.k }}", head), [])


class SharedExpressionTests(RepoCase):
    def edges(self, upload: str, download: str, up_head: str = "", down_head: str = ""):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name=upload), head=up_head),
                job(
                    "deploy", DOWNLOAD.format(name=download), head="    needs: build\n" + down_head
                ),
            )
        )
        return [(edge.files, edge.uncertain) for edge in w.handoffs.edges]

    def test_an_expression_with_no_reference_to_read_is_not_shared(self):
        name = "x-${{ toJSON(matrix) }}"

        edges = self.edges(name, name, matrix(k="[a]"), matrix(k="[b]"))

        self.assertEqual(edges, [((name,), True)])

    def test_the_same_dynamic_matrix_text_in_two_jobs_is_shared(self):
        head = matrix(k="${{ fromJson(needs.p.outputs.l) }}")

        edges = self.edges("bin-${{ matrix.k }}", "bin-${{ matrix.k }}", head, head)

        self.assertEqual(edges, [(("bin-${{ matrix.k }}",), False)])

    def test_different_dynamic_matrix_text_in_two_jobs_is_not_shared(self):
        edges = self.edges(
            "bin-${{ matrix.k }}",
            "bin-${{ matrix.k }}",
            matrix(k="${{ fromJson(needs.p.outputs.l) }}"),
            matrix(k="${{ fromJson(needs.q.outputs.l) }}"),
        )

        self.assertEqual(edges, [(("bin-${{ matrix.k }}",), True)])


class IncludeRowTests(RepoCase):
    def edges(self, download: str, head: str):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name=NAME), head=head),
                job("deploy", DOWNLOAD.format(name=download), head="    needs: build\n"),
            )
        )
        return [(edge.files, edge.uncertain) for edge in w.handoffs.edges]

    HEAD = matrix(include="[{os: linux, arch: arm}, {os: mac, arch: x64}]")

    def test_a_download_naming_one_include_row_takes_the_upload(self):
        self.assertEqual(self.edges("b-linux-arm", self.HEAD), [((NAME,), False)])

    def test_a_download_mixing_the_values_of_two_include_rows_takes_nothing(self):
        self.assertEqual(self.edges("b-linux-x64", self.HEAD), [])

    def test_an_include_row_with_an_expression_in_an_unused_key_still_names_the_upload(self):
        head = matrix(include="[{arch: amd64, on: ubuntu}, {arch: arm64, on: '${{ vars.R }}'}]")
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin-${{ matrix.arch }}"), head=head),
                job("deploy", DOWNLOAD.format(name="bin-arm64"), head="    needs: build\n"),
            )
        )

        self.assertEqual([edge.uncertain for edge in w.handoffs.edges], [False])

    def test_a_value_added_back_by_include_after_exclude_names_the_upload(self):
        head = matrix(k="[a, b]", exclude="[{k: a}]", include="[{k: a}]")

        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="p-${{ matrix.k }}"), head=head),
                job("deploy", DOWNLOAD.format(name="p-a"), head="    needs: build\n"),
            )
        )

        self.assertEqual([edge.uncertain for edge in w.handoffs.edges], [False])


NAME = "b-${{ matrix.os }}-${{ matrix.arch }}"


class CalledWorkflowNamesTests(RepoCase):
    CALLEE = (
        "on: workflow_call\njobs:\n  b:\n    runs-on: x\n"
        "    strategy:\n      matrix:\n        os: [linux, mac]\n    steps:\n"
    )

    def handoffs(self, upload: str, download: str, caller_head: str = ""):
        callee = self.CALLEE + UPLOAD.format(name=upload)
        return (
            self.read(
                {
                    ".github/workflows/c.yml": callee,
                    ".github/workflows/w.yml": (
                        "on: push\njobs:\n  build:\n"
                        + caller_head
                        + "    uses: ./.github/workflows/c.yml\n"
                        + job("deploy", DOWNLOAD.format(name=download), head="    needs: build\n")
                    ),
                }
            )
            .workflows["w"]
            .handoffs
        )

    def test_the_called_jobs_matrix_names_the_artifacts_the_caller_sees(self):
        handoffs = self.handoffs("bin-${{ matrix.os }}", "bin-linux")

        self.assertEqual(
            ([edge.files for edge in handoffs.edges], [row.name for row in handoffs.exits]),
            ([("bin-linux",)], ["bin-mac"]),
        )

    def test_the_callers_matrix_does_not_name_the_called_jobs_artifacts(self):
        handoffs = self.handoffs(
            "bin-${{ matrix.os }}",
            "bin-x86",
            caller_head="    strategy:\n      matrix:\n        os: [x86, arm]\n",
        )

        self.assertEqual(
            ([edge.files for edge in handoffs.edges], [row.name for row in handoffs.exits]),
            ([], ["bin-linux", "bin-mac"]),
        )

    def test_a_download_of_a_name_both_matrices_share_is_taken_once(self):
        handoffs = self.handoffs(
            "bin-${{ matrix.os }}",
            "bin-linux",
            caller_head="    strategy:\n      matrix:\n        os: [linux, mac]\n",
        )

        self.assertEqual([edge.files for edge in handoffs.edges], [("bin-linux",)])

    def test_the_called_workflows_env_names_its_artifacts(self):
        w = self.read(
            {
                ".github/workflows/c.yml": "on: workflow_call\nenv:\n  N: out\njobs:\n  b:\n"
                "    runs-on: x\n    steps:\n" + UPLOAD.format(name="${{ env.N }}"),
                ".github/workflows/w.yml": (
                    "on: push\nenv:\n  N: other\njobs:\n  build:\n"
                    "    uses: ./.github/workflows/c.yml\n"
                    + job("deploy", DOWNLOAD.format(name="out"), head="    needs: build\n")
                ),
            }
        ).workflows["w"]

        self.assertEqual([edge.files for edge in w.handoffs.edges], [("out",)])

    def test_a_glob_download_takes_every_expanded_name(self):
        w = self.read(
            {
                ".github/workflows/c.yml": self.CALLEE + UPLOAD.format(name="bin-${{ matrix.os }}"),
                ".github/workflows/w.yml": (
                    "on: push\njobs:\n  build:\n    uses: ./.github/workflows/c.yml\n"
                    + job(
                        "deploy",
                        "      - uses: actions/download-artifact@v4\n        with:\n          pattern: bin-*\n",
                        head="    needs: build\n",
                    )
                ),
            }
        ).workflows["w"]

        self.assertEqual([edge.files for edge in w.handoffs.edges], [("bin-linux", "bin-mac")])


class PairWorkTests(RepoCase):
    def overlap_calls(self, text: str) -> int:
        calls = []
        real = artifact_names._overlap

        def counting(*args):
            calls.append(args)
            return real(*args)

        with mock.patch.object(artifact_names, "_overlap", counting):
            self.workflow(text)
        return len(calls)

    def test_names_that_differ_in_their_literal_ends_are_not_compared_in_depth(self):
        head = matrix(os="[a, b, c, d, e, f]", python="[1, 2, 3, 4, 5, 6]")
        text = wf(
            job("build", UPLOAD.format(name="x-${{ matrix.os }}-${{ matrix.python }}"), head=head),
            job(
                "deploy",
                DOWNLOAD.format(name="y-${{ matrix.os }}-${{ matrix.python }}"),
                head=head + "    needs: build\n",
            ),
        )

        self.assertEqual(self.overlap_calls(text), 0)

    def test_a_matrix_of_thirty_six_names_in_each_of_several_jobs_needs_few_comparisons(self):
        os = "[ubuntu-24.04, ubuntu-22.04, macos-15, macos-14, windows-2025, windows-2022]"
        head = matrix(os=os, python="['3.9', '3.10', '3.11', '3.12', '3.13', '3.14']")
        name = "${{ github.sha }}-${{ matrix.os }}-py${{ matrix.python }}"
        text = wf(
            job("build", UPLOAD.format(name="wheel-" + name), head=head),
            *(
                job(
                    f"t{i}",
                    DOWNLOAD.format(name="wheel-" + name)
                    + UPLOAD.format(name=f"results-t{i}-" + name),
                    head=head + "    needs: build\n",
                )
                for i in range(6)
            ),
            job(
                "rep",
                "".join(DOWNLOAD.format(name=f"results-t{i}-" + name) for i in range(6)),
                head=head + "    needs: [t0, t1, t2, t3, t4, t5]\n",
            ),
        )

        self.assertLess(self.overlap_calls(text), 64)

    def test_the_pairs_of_expanded_names_compared_are_bounded(self):
        eight = "[v0, v1, v2, v3, v4, v5, v6, v7]"
        other = "[w0, w1, w2, w3, w4, w5, w6, w7]"
        text = wf(
            job(
                "build",
                UPLOAD.format(name="${{ matrix.a }}-${{ matrix.b }}"),
                head=matrix(a=eight, b=eight),
            ),
            job(
                "deploy",
                DOWNLOAD.format(name="${{ github.sha }}-${{ matrix.c }}-${{ matrix.d }}"),
                head=matrix(c=other, d=other) + "    needs: build\n",
            ),
        )
        calls = []
        real = flow._ends_agree

        def counting(*args):
            calls.append(args)
            return real(*args)

        with mock.patch.object(flow, "_ends_agree", counting):
            self.workflow(text)

        self.assertLessEqual(len(calls), 64)

    def test_a_pair_that_is_certain_by_the_same_expression_is_not_compared_again(self):
        head = matrix(os="[a, b, c, d, e, f]")
        name = "${{ github.sha }}-${{ matrix.os }}"
        text = wf(
            job("build", UPLOAD.format(name=name), head=head),
            job("deploy", DOWNLOAD.format(name=name), head=head + "    needs: build\n"),
        )

        self.assertEqual(self.overlap_calls(text), 0)

    def test_an_upload_taken_by_a_download_is_compared_once(self):
        text = wf(
            job("build", UPLOAD.format(name="x-${{ steps.s.outputs.v }}")),
            job("deploy", DOWNLOAD.format(name="x-${{ github.sha }}"), head="    needs: build\n"),
        )

        self.assertEqual(self.overlap_calls(text), 1)


class ExpansionCacheTests(RepoCase):
    def test_a_name_is_expanded_once_per_job_however_many_downloads_read_it(self):
        head = matrix(os="[a, b]")
        name = "x-${{ matrix.os }}"
        text = wf(
            job("build", UPLOAD.format(name=name), head=head),
            job(
                "deploy",
                "".join(DOWNLOAD.format(name=f"x-{n}") for n in "abcd"),
                head=head + "    needs: build\n",
            ),
        )
        calls = []
        real = Matrix.names

        def counting(matrix_, text_):
            calls.append(text_)
            return real(matrix_, text_)

        with mock.patch.object(Matrix, "names", counting):
            self.workflow(text)

        self.assertEqual(sorted(calls), sorted(set(calls)))


class OutputReadsTests(RepoCase):
    def test_outputs_are_read_only_between_jobs_that_list_each_other_in_needs(self):
        jobs = [job("j0")] + [job(f"j{i}", head=f"    needs: j{i - 1}\n") for i in range(1, 30)]
        calls = []
        real = flow._used_outputs

        def counting(*args):
            calls.append(args)
            return real(*args)

        with mock.patch.object(flow, "_used_outputs", counting):
            self.workflow(wf(*jobs))

        self.assertEqual(len(calls), 29)


class CalledWorkflowUnknownTests(RepoCase):
    def handoffs(self, callee: str, caller: str):
        return (
            self.read({".github/workflows/c.yml": callee, ".github/workflows/w.yml": caller})
            .workflows["w"]
            .handoffs
        )

    def test_an_entry_from_an_unknown_run_stays_uncertain_in_the_caller(self):
        callee = "on: workflow_call\njobs:\n  d:\n    runs-on: x\n    steps:\n" + download(
            name="dist", **{"run-id": "${{ inputs.previous }}", "github-token": "t"}
        )
        caller = "on: push\njobs:\n  build:\n    uses: ./.github/workflows/c.yml\n"

        entries = self.handoffs(callee, caller).entries

        self.assertEqual([(row.name, row.uncertain) for row in entries], [("dist", True)])

    def test_a_download_of_the_called_workflow_is_not_read_against_the_callers_outputs(self):
        name = "p-${{ needs.v.outputs.n }}"
        callee = (
            "on: workflow_call\njobs:\n  v:\n    runs-on: x\n    outputs:\n      n: '2'\n"
            "    steps:\n      - run: x\n  d:\n    runs-on: x\n    needs: v\n    steps:\n"
            + DOWNLOAD.format(name=name)
        )
        caller = (
            "on: push\njobs:\n  v:\n    runs-on: x\n    outputs:\n      n: '1'\n"
            "    steps:\n      - run: x\n"
            + job("build", UPLOAD.format(name=name), head="    needs: v\n")
            + "  use:\n    needs: build\n    uses: ./.github/workflows/c.yml\n"
        )

        handoffs = self.handoffs(callee, caller)

        self.assertEqual(
            [(e.consumer, e.uncertain) for e in handoffs.edges if e.files], [("use", True)]
        )

    def test_an_env_the_called_workflow_leaves_unresolved_is_not_the_callers(self):
        name = "p-${{ env.X }}"
        callee = (
            "on: workflow_call\njobs:\n  b:\n    runs-on: x\n    env:\n"
            "      X: ${{ github.ref_name }}\n    steps:\n" + UPLOAD.format(name=name)
        )
        caller = (
            "on: push\nenv:\n  X: caller\njobs:\n  build:\n    uses: ./.github/workflows/c.yml\n"
            + job("deploy", DOWNLOAD.format(name=name), head="    needs: build\n")
        )

        handoffs = self.handoffs(callee, caller)

        self.assertEqual([e.uncertain for e in handoffs.edges], [True])


class ExpandedNamesAgainstAnExpressionTests(RepoCase):
    def test_every_spelt_out_name_is_tried_against_a_name_with_an_expression(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="${{ matrix.a }}"), head=matrix(a="[p, q]")),
                job(
                    "deploy", DOWNLOAD.format(name="${{ github.sha }}p"), head="    needs: build\n"
                ),
            )
        )

        self.assertEqual([edge.uncertain for edge in w.handoffs.edges], [True])

    def test_plain_names_are_never_compared_in_depth(self):
        values = "[a0, a1, a2, a3, a4, a5, a6, a7]"
        other = "[b0, b1, b2, b3, b4, b5, b6, b7]"
        w = wf(
            job("build", UPLOAD.format(name="${{ matrix.a }}"), head=matrix(a=values)),
            job(
                "deploy",
                DOWNLOAD.format(name="${{ matrix.b }}"),
                head=matrix(b=other) + "    needs: build\n",
            ),
        )
        calls = []
        real = flow._ends_agree

        def counting(*args):
            calls.append(args)
            return real(*args)

        with mock.patch.object(flow, "_ends_agree", counting):
            self.workflow(w)

        self.assertEqual(calls, [])


class NameEndsTests(RepoCase):
    def edges(self, upload: str, download: str):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name=upload)),
                job("deploy", DOWNLOAD.format(name=download), head="    needs: build\n"),
            )
        )
        return [(edge.files, edge.uncertain) for edge in w.handoffs.edges]

    def test_names_that_differ_before_their_first_expression_do_not_match(self):
        self.assertEqual(self.edges("x-${{ github.sha }}", "y-${{ github.sha }}-z"), [])

    def test_names_that_differ_after_their_last_expression_do_not_match(self):
        self.assertEqual(self.edges("${{ github.sha }}-x", "${{ github.ref }}-y"), [])

    def test_names_that_differ_only_between_two_expressions_may_still_match(self):
        up = "x-${{ github.sha }}-m-${{ github.ref }}-z"
        down = "x-${{ github.sha }}-n-${{ github.ref }}-z"

        self.assertEqual(self.edges(up, down), [((up,), True)])

    def test_plain_names_that_differ_only_in_case_do_not_match(self):
        self.assertEqual(self.edges("Dist", "dist"), [])

    def test_a_start_that_is_a_prefix_of_the_other_may_match(self):
        self.assertEqual(
            self.edges("x-${{ github.sha }}", "x-y-${{ github.ref }}"),
            [(("x-${{ github.sha }}",), True)],
        )


class ReferenceBoundaryTests(RepoCase):
    def edges(self, expression: str):
        name = f"d-${{{{ {expression} }}}}"
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name=name)),
                job("deploy", DOWNLOAD.format(name=name), head="    needs: build\n"),
            )
        )
        return [(edge.files, edge.uncertain) for edge in w.handoffs.edges], w.handoffs.exits

    def test_a_context_word_after_a_dot_or_a_hyphen_is_not_a_reference_of_its_own(self):
        for expression in (
            "inputs.env",
            "github.event.inputs.version",
            "inputs.build-env",
            "needs.build.outputs.job",
            "vars.runner",
        ):
            with self.subTest(expression):
                edges, exits = self.edges(expression)

                self.assertEqual(([uncertain for _, uncertain in edges], exits), ([False], []))


class CachedMatchTests(RepoCase):
    def test_the_same_download_in_two_jobs_is_decided_for_each(self):
        same = DOWNLOAD.format(name="${{ matrix.os }}")
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="a")),
                job("one", same, head=matrix(os="[a]") + "    needs: build\n"),
                job("two", same, head=matrix(os="[b]") + "    needs: build\n"),
            )
        )

        self.assertEqual([edge.consumer for edge in w.handoffs.edges], ["one"])

    def test_the_same_upload_in_two_jobs_is_decided_for_each(self):
        same = UPLOAD.format(name="${{ matrix.os }}")
        w = self.workflow(
            wf(
                job("one", same, head=matrix(os="[a]")),
                job("two", same, head=matrix(os="[b]")),
                job("deploy", DOWNLOAD.format(name="a"), head="    needs: [one, two]\n"),
            )
        )

        self.assertEqual([edge.producer for edge in w.handoffs.edges], ["one"])


class UnknownMatrixRowTests(RepoCase):
    def edges(self, head: str):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="${{ matrix.k }}"), head=head),
                job("deploy", DOWNLOAD.format(name="a"), head="    needs: build\n"),
            )
        )
        return [(edge.files, edge.uncertain) for edge in w.handoffs.edges]

    def test_an_exclude_entry_that_is_an_expression_is_ignored(self):
        head = matrix(k="[a, b]", exclude="[{k: '${{ inputs.x }}'}]")

        self.assertEqual(self.edges(head), [(("${{ matrix.k }}",), False)])

    def test_an_include_row_that_is_not_a_mapping_leaves_the_name_as_written(self):
        self.assertEqual(self.edges(matrix(k="[a]", include="[3]")), [])

    def test_an_include_row_with_an_expression_for_the_used_key_leaves_the_name_as_written(self):
        head = matrix(k="[a]", include="[{k: '${{ inputs.x }}'}]")

        self.assertEqual(self.edges(head), [])

    def test_an_include_key_in_capitals_is_the_key_in_lower_case(self):
        head = matrix(k="[b]", include="[{K: a}]")

        self.assertEqual(self.edges(head), [(("${{ matrix.k }}",), False)])


class PlainNamesBeyondThePairLimitTests(RepoCase):
    def test_plain_names_are_compared_whatever_their_number(self):
        eight = "[v0, v1, v2, v3, v4, v5, v6, v7]"
        w = self.workflow(
            wf(
                job(
                    "build",
                    UPLOAD.format(name="${{ matrix.a }}-${{ matrix.b }}"),
                    head=matrix(a=eight, b=eight),
                ),
                job(
                    "deploy",
                    DOWNLOAD.format(name="${{ matrix.c }}-${{ matrix.d }}"),
                    head=matrix(c=eight, d=eight) + "    needs: build\n",
                ),
            )
        )

        self.assertEqual([edge.uncertain for edge in w.handoffs.edges], [False])


class CalledWorkflowInputTests(RepoCase):
    def handoffs(self, **files: str):
        sources = {f".github/workflows/{name}.yml": text for name, text in files.items()}
        return self.read(sources).workflows["w"].handoffs

    def edges(self, callee: str, caller: str, down: str, **more: str) -> list[bool]:
        """Return `uncertain` of each edge that carries a file, the download being `down`."""
        handoffs = self.handoffs(c=callee, w=caller.replace("{down}", down), **more)
        return [edge.uncertain for edge in handoffs.edges if edge.files]

    def test_a_callers_matrix_passed_through_with_is_read_against_its_matrix(self):
        callee = (
            "on:\n  workflow_call:\n    inputs:\n      n:\n        type: string\n"
            "jobs:\n  b:\n    runs-on: x\n    steps:\n" + UPLOAD.format(name="${{ inputs.n }}")
        )
        caller = (
            "on: push\njobs:\n  build:\n    uses: ./.github/workflows/c.yml\n"
            "    with:\n      n: bin-${{ matrix.os }}\n"
            "    strategy:\n      matrix:\n        os: [x86, arm]\n"
            + job("deploy", DOWNLOAD.format(name="{down}"), head="    needs: build\n")
        )

        self.assertEqual(self.edges(callee, caller, "bin-arm"), [False])
        self.assertEqual(self.edges(callee, caller, "bin-ppc"), [])

    def test_the_same_key_in_both_matrices_is_read_each_in_its_own_workflow(self):
        callee = (
            "on:\n  workflow_call:\n    inputs:\n      n:\n        type: string\n"
            "jobs:\n  b:\n    runs-on: x\n    strategy:\n      matrix:\n        os: [a, b]\n"
            "    steps:\n" + UPLOAD.format(name="${{ inputs.n }}-${{ matrix.os }}")
        )
        caller = (
            "on: push\njobs:\n  build:\n    uses: ./.github/workflows/c.yml\n"
            "    with:\n      n: ${{ matrix.os }}\n"
            "    strategy:\n      matrix:\n        os: [x, y]\n"
            + job("deploy", DOWNLOAD.format(name="{down}"), head="    needs: build\n")
        )

        self.assertEqual(self.edges(callee, caller, "y-b"), [False])
        self.assertEqual(self.edges(callee, caller, "a-a"), [])

    def test_a_value_passed_through_two_levels_of_calls_ends_up_in_the_outermost_matrix(self):
        inner = (
            "on:\n  workflow_call:\n    inputs:\n      n:\n        type: string\n"
            "jobs:\n  b:\n    runs-on: x\n    steps:\n" + UPLOAD.format(name="${{ inputs.n }}")
        )
        middle = (
            "on:\n  workflow_call:\n    inputs:\n      m:\n        type: string\n"
            "jobs:\n  c:\n    uses: ./.github/workflows/c.yml\n    with:\n"
            "      n: ${{ inputs.m }}-1\n    strategy:\n      matrix:\n        os: [p]\n"
        )
        caller = (
            "on: push\njobs:\n  build:\n    uses: ./.github/workflows/m.yml\n"
            "    with:\n      m: ${{ matrix.os }}\n"
            "    strategy:\n      matrix:\n        os: [x]\n"
            + job("deploy", DOWNLOAD.format(name="{down}"), head="    needs: build\n")
        )

        self.assertEqual(self.edges(inner, caller, "x-1", m=middle), [False])
        self.assertEqual(self.edges(inner, caller, "p-1", m=middle), [])

    def test_the_marks_that_keep_a_called_workflows_own_expressions_out_are_not_in_the_output(self):
        callee = (
            "on: workflow_call\njobs:\n  b:\n    runs-on: x\n    strategy:\n      matrix:\n"
            "        os: ${{ fromJson(inputs.l) }}\n    steps:\n"
            + UPLOAD.format(name="bin-${{ matrix.os }}")
        )
        caller = "on: push\njobs:\n  build:\n    uses: ./.github/workflows/c.yml\n"

        handoffs = self.handoffs(c=callee, w=caller)

        self.assertEqual([row.name for row in handoffs.exits], ["bin-${{ matrix.os }}"])


class CalledWorkflowCallerTextTests(RepoCase):
    """What the caller passes in `with:` is judged by the called workflow's steps as the caller's."""

    def callee(self, step_with: str, default: str | None = None) -> str:
        spec = "" if default is None else f"        default: '{default}'\n"
        return (
            "on:\n  workflow_call:\n    inputs:\n      v:\n        type: string\n"
            + spec
            + "jobs:\n  u:\n    runs-on: x\n    steps:\n"
            + UPLOAD.format(name="dist")
            + "  d:\n    runs-on: x\n    needs: u\n    steps:\n"
            "      - uses: actions/download-artifact@v4\n        with:\n" + step_with
        )

    def read(self, callee: str, passed: str | None, **more: str):
        given = "" if passed is None else f"    with:\n      v: '{passed}'\n"
        caller = "on: push\njobs:\n  build:\n    uses: ./.github/workflows/c.yml\n" + given
        files = {
            f".github/workflows/{n}.yml": t for n, t in {"c": callee, "w": caller, **more}.items()
        }
        return super().read(files, repository="o/r").workflows["w"].handoffs

    def rows(self, handoffs):
        return (
            [(row.name, row.uncertain) for row in handoffs.exits],
            [(row.name, row.uncertain) for row in handoffs.entries],
        )

    RUN = "          name: dist\n          github-token: t\n          run-id: ${{ inputs.v }}\n"

    def test_a_run_id_of_this_run_passed_through_with_reads_this_runs_artifacts(self):
        handoffs = self.read(self.callee(self.RUN), "${{ github.run_id }}")

        self.assertEqual(self.rows(handoffs), ([], []))

    def test_a_run_id_default_of_this_run_reads_this_runs_artifacts(self):
        handoffs = self.read(self.callee(self.RUN, "${{ github.run_id }}"), None)

        self.assertEqual(self.rows(handoffs), ([], []))

    def test_a_repository_of_this_run_passed_through_with_reads_this_runs_artifacts(self):
        step = "          name: dist\n          github-token: t\n          repository: ${{ inputs.v }}\n"

        handoffs = self.read(self.callee(step), "${{ github.repository }}")

        self.assertEqual(self.rows(handoffs), ([], []))

    def test_the_run_that_triggered_this_one_passed_through_with_is_a_sure_entry(self):
        handoffs = self.read(self.callee(self.RUN), "${{ github.event.workflow_run.id }}")

        self.assertEqual(self.rows(handoffs), ([("dist", False)], [("dist", False)]))

    def test_a_literal_pattern_passed_through_with_takes_what_it_names(self):
        step = "          pattern: ${{ inputs.v }}\n"

        handoffs = self.read(self.callee(step), "d*")

        self.assertEqual(self.rows(handoffs), ([], []))

    def test_a_pattern_with_an_expression_passed_through_with_stays_a_guess(self):
        step = "          pattern: ${{ inputs.v }}\n"

        handoffs = self.read(self.callee(step), "${{ github.sha }}*")

        self.assertEqual(self.rows(handoffs), ([("dist", True)], []))

    def test_a_run_id_passed_through_two_levels_of_calls_is_read_as_the_outermost_one(self):
        middle = (
            "on:\n  workflow_call:\n    inputs:\n      m:\n        type: string\njobs:\n  c:\n"
            "    uses: ./.github/workflows/c.yml\n    with:\n      v: ${{ inputs.m }}\n"
        )
        caller = (
            "on: push\njobs:\n  build:\n    uses: ./.github/workflows/m.yml\n"
            "    with:\n      m: ${{ github.run_id }}\n"
        )
        files = {
            ".github/workflows/c.yml": self.callee(self.RUN),
            ".github/workflows/m.yml": middle,
            ".github/workflows/w.yml": caller,
        }

        handoffs = RepoCase.read(self, files, repository="o/r").workflows["w"].handoffs

        self.assertEqual(self.rows(handoffs), ([], []))

    def test_an_input_of_the_middle_workflow_is_not_taken_for_the_same_name_in_the_inner_one(self):
        inner = (
            "on:\n  workflow_call:\n    inputs:\n      x:\n        type: string\n"
            "      w:\n        type: string\njobs:\n  u:\n    runs-on: x\n    steps:\n"
            + UPLOAD.format(name="${{ inputs.w }}")
        )
        middle = (
            "on:\n  workflow_call:\n    inputs:\n      x:\n        type: string\njobs:\n  c:\n"
            "    uses: ./.github/workflows/c.yml\n    with:\n      x: lit\n"
            "      w: ${{ inputs.x }}\n"
        )
        files = {
            ".github/workflows/c.yml": inner,
            ".github/workflows/m.yml": middle,
            ".github/workflows/w.yml": "on: push\njobs:\n  build:\n    uses: ./.github/workflows/m.yml\n"
            "    with:\n      x: ${{ matrix.os }}\n    strategy:\n      matrix:\n        os: [p]\n"
            "  deploy:\n    needs: build\n    runs-on: x\n    steps:\n"
            + DOWNLOAD.format(name="DOWN"),
        }

        def edges(down: str) -> list[bool]:
            sources = {
                **files,
                ".github/workflows/w.yml": files[".github/workflows/w.yml"].replace("DOWN", down),
            }
            found = RepoCase.read(self, sources).workflows["w"].handoffs
            return [edge.uncertain for edge in found.edges if edge.files]

        self.assertEqual(edges("p"), [False])
        self.assertEqual(edges("lit"), [])

    def test_two_call_jobs_naming_the_same_own_expression_do_not_share_it(self):
        def callee(step: str) -> str:
            return (
                "on: workflow_call\njobs:\n  v:\n    runs-on: x\n    steps:\n      - run: x\n"
                "  s:\n    runs-on: x\n    needs: v\n    steps:\n" + step
            )

        name = "p-${{ needs.v.outputs.n }}"
        files = {
            ".github/workflows/up.yml": callee(UPLOAD.format(name=name)),
            ".github/workflows/dn.yml": callee(DOWNLOAD.format(name=name)),
            ".github/workflows/w.yml": "on: push\njobs:\n  a:\n    uses: ./.github/workflows/up.yml\n"
            "  b:\n    needs: a\n    uses: ./.github/workflows/dn.yml\n",
        }

        handoffs = RepoCase.read(self, files).workflows["w"].handoffs

        self.assertEqual(
            [(e.files, e.uncertain) for e in handoffs.edges if e.files], [((name,), True)]
        )

    def test_the_names_of_entries_and_files_hold_no_mark(self):
        callee = (
            "on: workflow_call\njobs:\n  b:\n    runs-on: x\n    strategy:\n      matrix:\n"
            "        os: ${{ fromJson(inputs.l) }}\n    steps:\n"
            "      - uses: actions/download-artifact@v4\n        with:\n"
            "          name: in-${{ matrix.os }}\n          github-token: t\n          run-id: '1'\n"
        )

        handoffs = self.read(callee, None)

        self.assertEqual([row.name for row in handoffs.entries], ["in-${{ matrix.os }}"])

    def test_a_literal_mark_in_a_name_is_kept(self):
        name = "a\u2063b"
        callee = "on: workflow_call\njobs:\n  b:\n    runs-on: x\n    steps:\n" + UPLOAD.format(
            name=f"'{name}'"
        )

        handoffs = self.read(callee, None)

        self.assertEqual([row.name for row in handoffs.exits], [name])


class CalledWorkflowOpaqueTests(RepoCase):
    def handoffs(self, callee: str, caller: str):
        return (
            self.read({".github/workflows/c.yml": callee, ".github/workflows/w.yml": caller})
            .workflows["w"]
            .handoffs
        )

    def test_an_unresolved_matrix_key_is_not_read_against_the_callers_matrix(self):
        callee = (
            "on: workflow_call\njobs:\n  b:\n    runs-on: x\n    strategy:\n      matrix:\n"
            "        os: ${{ fromJson(inputs.l) }}\n    steps:\n"
            + UPLOAD.format(name="bin-${{ matrix.os }}")
        )
        caller = (
            "on: push\njobs:\n  build:\n    uses: ./.github/workflows/c.yml\n"
            "    strategy:\n      matrix:\n        os: [x86, arm]\n"
            + job("deploy", DOWNLOAD.format(name="bin-x86"), head="    needs: build\n")
        )

        handoffs = self.handoffs(callee, caller)

        self.assertEqual(
            [(e.files, e.uncertain) for e in handoffs.edges], [(("bin-${{ matrix.os }}",), True)]
        )

    def test_the_same_unresolved_matrix_expression_in_the_caller_is_not_the_same_artifact(self):
        name = "bin-${{ matrix.os }}"
        callee = (
            "on: workflow_call\njobs:\n  b:\n    runs-on: x\n    strategy:\n      matrix:\n"
            "        os: ${{ fromJson(inputs.l) }}\n    steps:\n" + UPLOAD.format(name=name)
        )
        caller = "on: push\njobs:\n  build:\n    uses: ./.github/workflows/c.yml\n" + job(
            "deploy",
            DOWNLOAD.format(name=name),
            head="    needs: build\n" + matrix(os="[x86]"),
        )

        handoffs = self.handoffs(callee, caller)

        self.assertEqual([edge.uncertain for edge in handoffs.edges], [True])

    def test_an_output_of_a_job_of_the_called_workflow_is_not_one_of_the_callers(self):
        name = "p-${{ needs.v.outputs.n }}"
        callee = (
            "on: workflow_call\njobs:\n  v:\n    runs-on: x\n    outputs:\n      n: '2'\n"
            "    steps:\n      - run: x\n  b:\n    runs-on: x\n    needs: v\n    steps:\n"
            + UPLOAD.format(name=name)
        )
        caller = (
            "on: push\njobs:\n  v:\n    runs-on: x\n    outputs:\n      n: '1'\n"
            "    steps:\n      - run: x\n  build:\n    needs: v\n"
            "    uses: ./.github/workflows/c.yml\n"
            + job("deploy", DOWNLOAD.format(name=name), head="    needs: [v, build]\n")
        )

        handoffs = self.handoffs(callee, caller)

        self.assertEqual(
            [(e.producer, e.uncertain) for e in handoffs.edges if e.files], [("build", True)]
        )

    def test_an_exit_an_uncertain_match_takes_stays_uncertain_once_its_name_is_spelt_out(self):
        callee = (
            "on: workflow_call\nenv:\n  N: out\njobs:\n  u:\n    runs-on: x\n    steps:\n"
            + UPLOAD.format(name="x-${{ env.N }}")
            + "  d:\n    runs-on: x\n    needs: u\n    steps:\n"
            + DOWNLOAD.format(name="x-${{ github.ref }}")
        )
        caller = "on: push\njobs:\n  build:\n    uses: ./.github/workflows/c.yml\n"

        handoffs = self.handoffs(callee, caller)

        self.assertEqual([(row.name, row.uncertain) for row in handoffs.exits], [("x-out", True)])

    def test_an_exit_that_was_uncertain_only_for_its_expression_is_certain_once_spelt_out(self):
        callee = (
            "on: workflow_call\nenv:\n  N: out\njobs:\n  u:\n    runs-on: x\n    steps:\n"
            + UPLOAD.format(name="${{ env.N }}")
        )
        caller = "on: push\njobs:\n  build:\n    uses: ./.github/workflows/c.yml\n"

        handoffs = self.handoffs(callee, caller)

        self.assertEqual([(row.name, row.uncertain) for row in handoffs.exits], [("out", False)])

    def test_an_exit_that_is_still_an_expression_stays_uncertain(self):
        callee = (
            "on: workflow_call\nenv:\n  N: out\njobs:\n  u:\n    runs-on: x\n    steps:\n"
            + UPLOAD.format(name="${{ env.N }}-${{ github.sha }}")
        )
        caller = "on: push\njobs:\n  build:\n    uses: ./.github/workflows/c.yml\n"

        handoffs = self.handoffs(callee, caller)

        self.assertEqual(
            [(row.name, row.uncertain) for row in handoffs.exits], [("out-${{ github.sha }}", True)]
        )


if __name__ == "__main__":
    unittest.main()
