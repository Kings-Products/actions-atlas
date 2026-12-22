import unittest

from actions_atlas.model import Requirement, RequirementKind
from actions_atlas.render._params import (
    GENERAL_GROUP,
    TABLE_LIMIT,
    inputs_body,
    outputs_body,
    requirements_body,
    secrets_body,
)
from render.support import SiteCase


class ParamsCase(SiteCase):
    def setUp(self):
        super().setUp()
        self.ctx = self.context(
            {"actions/build-it/action.yml": "name: b\nruns: {using: composite, steps: []}\n"}
        )
        self.links = self.ctx.links("actions/x.html")

    def inputs(self, specs, typed=False):
        return inputs_body(self.ctx, "p", specs, typed, self.links, "x")


class InputsBodyTests(ParamsCase):
    def test_one_input_is_shown_alone(self):
        body = self.inputs({"only": {"description": "d"}})

        self.assertEqual((body.mode, body.row.name), ("single", "only"))

    def test_a_few_inputs_split_into_required_and_optional_keeping_file_order(self):
        body = self.inputs({"b": {}, "a": {"required": True}, "c": {"required": True}})

        self.assertEqual(body.mode, "table")
        self.assertEqual([r.name for r in body.required], ["a", "c"])
        self.assertEqual([r.name for r in body.optional], ["b"])

    def test_the_type_and_default_are_read_from_the_spec(self):
        body = self.inputs({"a": {"type": "boolean", "default": False}, "b": {}}, typed=True)

        row = body.optional[0]
        self.assertEqual((row.type, row.default), ("boolean", "false"))
        self.assertEqual((body.optional[1].type, body.optional[1].default), (None, None))

    def test_a_description_links_the_names_of_the_repository(self):
        body = self.inputs({"a": {"description": "Run `build-it` first"}, "b": {}})

        self.assertIn('href="build-it.html"', str(body.optional[0].description))

    def test_a_description_is_escaped(self):
        body = self.inputs({"a": {"description": "<b>x</b>"}, "b": {}})

        self.assertEqual(str(body.optional[0].description), "&lt;b&gt;x&lt;/b&gt;")

    def test_an_input_marked_required_false_as_text_is_optional(self):
        body = self.inputs({"a": {"required": "false"}, "b": {"required": True}})

        self.assertEqual([r.name for r in body.required], ["b"])

    def test_a_default_that_starts_with_a_newline_shows_its_first_line(self):
        body = self.inputs({"only": {"default": "\nfoo\nbar"}})

        self.assertEqual(body.row.default, "foo …")

    def test_a_deprecation_message_is_kept_apart_from_the_description(self):
        body = self.inputs({"old": {"description": "d", "deprecationMessage": "Use `new-one`."}})

        self.assertEqual(str(body.row.description), "d")
        self.assertIn("new-one", str(body.row.deprecation))

    def test_an_input_without_a_deprecation_message_has_none(self):
        self.assertIsNone(self.inputs({"a": {}, "b": {}}).optional[0].deprecation)

    def test_an_input_whose_spec_is_not_a_mapping_still_gives_a_row(self):
        body = self.inputs({"a": None, "b": "text"})

        self.assertEqual([r.name for r in body.optional], ["a", "b"])

    def test_the_ids_of_odd_names_are_valid_and_distinct_per_kind(self):
        body = self.inputs({"my input": {}, "a/b": {}})

        self.assertEqual([r.id for r in body.optional], ["p-input-my_input", "p-input-a_b"])

    def test_many_inputs_are_filtered_and_grouped_by_the_prefix_before_the_dash(self):
        specs = {f"cache-{i}": {} for i in range(TABLE_LIMIT)} | {"plain": {}, "x-1": {}}

        body = self.inputs(specs)

        self.assertEqual(body.mode, "filtered")
        self.assertEqual(body.total, TABLE_LIMIT + 2)
        self.assertEqual([g.label for g in body.groups], [GENERAL_GROUP, "cache-*"])
        self.assertEqual([r.name for r in body.groups[0].rows], ["plain", "x-1"])

    def test_a_prefix_shared_by_fewer_than_three_inputs_stays_general(self):
        specs = {f"in{i}": {} for i in range(TABLE_LIMIT)} | {"a-1": {}, "a-2": {}}

        body = self.inputs(specs)

        self.assertEqual([g.label for g in body.groups], [GENERAL_GROUP])

    def test_the_types_of_a_filtered_list_are_counted_most_common_first(self):
        specs = {f"i{i}": {"type": "string"} for i in range(TABLE_LIMIT)} | {
            "a": {"type": "boolean"},
            "b": {"type": "boolean"},
            "c": {"type": "boolean"},
            "d": {},
        }
        specs |= {f"j{i}": {"type": "number"} for i in range(1)}

        body = self.inputs(specs, typed=True)

        self.assertEqual(body.types, (("string", TABLE_LIMIT), ("boolean", 3), ("number", 1)))

    def test_a_filtered_list_without_types_counts_none(self):
        body = self.inputs({f"i{i}": {"type": "string"} for i in range(TABLE_LIMIT + 1)})

        self.assertEqual(body.types, ())


class OutputsAndSecretsTests(ParamsCase):
    def test_an_output_shows_its_value_expression_and_description(self):
        body = outputs_body(
            self.ctx,
            "p",
            {"path": {"description": "The file", "value": "${{ steps.b.outputs.path }}"}},
            self.links,
            "x",
        )

        row = body.rows[0]
        self.assertEqual((row.name, row.value), ("path", "${{ steps.b.outputs.path }}"))
        self.assertEqual(str(row.description), "The file")
        self.assertEqual(row.id, "p-output-path")

    def test_an_output_without_a_value_or_description_keeps_both_empty(self):
        body = outputs_body(self.ctx, "p", {"path": {}}, self.links, "x")

        self.assertEqual((body.rows[0].value, body.rows[0].description), (None, None))

    def test_secrets_show_whether_they_are_required(self):
        body = secrets_body(
            self.ctx, "p", {"token": {"required": True}, "other": {}}, self.links, "x"
        )

        self.assertEqual(
            [(r.name, r.required) for r in body.rows], [("token", True), ("other", False)]
        )
        self.assertEqual(body.rows[0].id, "p-secret-token")


class RequirementsBodyTests(ParamsCase):
    def groups(self, *items):
        return requirements_body(self.ctx, "p", list(items), self.links, "x").groups

    def test_an_item_carries_its_name_its_kind_in_words_and_its_anchor(self):
        text = "Needs GH_TOKEN in env and actions: write."

        group = self.groups(
            Requirement(RequirementKind.ENV, "GH_TOKEN", text),
            Requirement(RequirementKind.PERMISSION, "actions: write", text),
        )[0]

        self.assertEqual(
            [(i.id, i.name, i.label) for i in group.items],
            [
                ("p-requirement-GH_TOKEN", "GH_TOKEN", "Environment variable"),
                ("p-requirement-actions_write", "actions: write", "Token permission"),
            ],
        )

    def test_items_of_one_sentence_share_a_group_and_the_others_do_not(self):
        groups = self.groups(
            Requirement(RequirementKind.PERMISSION, "contents: read", "Needs both."),
            Requirement(RequirementKind.PERMISSION, "pages: write", "Needs both."),
            Requirement(RequirementKind.PERMISSION, "issues: write", "Needs another."),
        )

        self.assertEqual(
            [([i.name for i in g.items], str(g.description)) for g in groups],
            [
                (["contents: read", "pages: write"], "Needs both."),
                (["issues: write"], "Needs another."),
            ],
        )

    def test_an_item_only_the_steps_show_says_where_it_comes_from(self):
        group = self.groups(Requirement(RequirementKind.ENV, "A_B", None))[0]

        self.assertEqual(
            str(group.description), "Read from the environment by the steps of the action."
        )

    def test_the_sentence_is_rendered_with_its_inline_code_and_escaped(self):
        item = Requirement(RequirementKind.ENV, "A_B", "Needs `A_B` <script>x</script> in the env.")

        description = str(self.groups(item)[0].description)

        self.assertIn("<code>A_B</code>", description)
        self.assertIn("&lt;script&gt;", description)
        self.assertNotIn("<script>", description)


if __name__ == "__main__":
    unittest.main()
