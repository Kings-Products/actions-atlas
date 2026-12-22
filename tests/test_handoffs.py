import unittest

from actions_atlas import ConfigError, Edge, Handoff, HandoffKind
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

        self.assertEqual(w.handoffs.edges, [Edge("build", "deploy", ("bin-${{ matrix.os }}",), ())])

    def test_an_upload_name_with_an_expression_that_a_download_can_match_is_no_exit(self):
        w = self.workflow(
            wf(
                job("build", UPLOAD.format(name="bin-${{ matrix.os }}")),
                job("deploy", DOWNLOAD.format(name="bin-a"), head="    needs: build\n"),
            )
        )

        self.assertEqual(w.handoffs.exits, [])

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

        self.assertEqual(w.handoffs.edges, [Edge("build", "deploy", ("bin-linux",), ())])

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


if __name__ == "__main__":
    unittest.main()
