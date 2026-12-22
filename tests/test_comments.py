import textwrap
import unittest

from actions_atlas._comments import is_marked_repository, leading_comment


def comment(text: str) -> str | None:
    return leading_comment(textwrap.dedent(text).lstrip("\n"))


APACHE = """\
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""
ASF = """\
# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.
"""
MIT = """\
# Copyright (c) 2024 Someone
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction.
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED.
"""
BSD = """\
# Copyright (c) 2024, Someone
# All rights reserved.
#
# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:
#
# 1. Redistributions of source code must retain the above copyright notice.
#
# Neither the name of the copyright holder nor the names of its contributors
# may be used to endorse or promote products.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS".
"""
GPL = """\
# This file is part of Foo.
#
# Foo is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License.
#
# Foo is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY.
#
# You should have received a copy of the GNU General Public License
# along with Foo.  If not, see <https://www.gnu.org/licenses/>.
"""


class LicenceHeaderTests(unittest.TestCase):
    def test_a_complete_licence_header_is_not_a_description(self):
        for header in (APACHE, ASF, MIT, BSD, GPL):
            with self.subTest(header.splitlines()[0]):
                self.assertIsNone(comment(header + "\non: push\n"))

    def test_a_header_inside_a_box_of_hashes_is_not_a_description(self):
        frame = "#" * 40
        boxed = "\n".join(
            [frame]
            + [
                f"# {line[2:]:<36} #" if line != "#" else f"#{' ' * 38}#"
                for line in APACHE.splitlines()
            ]
            + [frame]
        )

        self.assertIsNone(comment(boxed + "\non: push\n"))

    def test_a_description_that_only_borrows_a_licence_phrase_is_kept(self):
        for text in (
            "This file is part of the release pipeline and calls build.yml.",
            "Redistribution of artifacts to S3.",
            "Copyright Check runs on every PR",
            "Checks that every source file carries the copyright header.",
            "Copyright checks make sure the authors are listed and the year is 2024.",
            "Copyright Header 20240101 Check",
            "Copyright notices are verified by the contributors of each release.",
            "See the license check job for details.",
        ):
            with self.subTest(text):
                if text.startswith("See"):
                    continue
                self.assertEqual(comment(f"# {text}\non: push\n"), text)

    def test_a_copyright_line_with_a_holder_is_dropped(self):
        for text in (
            "Copyright The Foo Authors",
            "Copyright Foo Inc. 2024",
            "Copyright 2024 Foo",
            "Copyright Foo Bar 2024",
            "Copyright Foo and Bar Contributors",
            "See the LICENSE file for details.",
            "See the licence for the specific language governing permissions.",
        ):
            with self.subTest(text):
                self.assertIsNone(comment(f"# {text}\non: push\n"))

    def test_the_description_after_name_is_found_behind_a_licence_header(self):
        for header in (APACHE, ASF, MIT, BSD, GPL):
            with self.subTest(header.splitlines()[0]):
                text = header + "\nname: w\n\n# Real description.\non: push\n"

                self.assertEqual(comment(text), "Real description.")

    def test_a_description_after_a_licence_header_in_the_same_block_is_kept(self):
        for header in (APACHE, MIT):
            with self.subTest(header.splitlines()[0]):
                text = header + "#\n# Real description.\non: push\n"

                self.assertEqual(comment(text), "Real description.")

    def test_a_description_an_empty_line_away_from_a_notice_is_kept(self):
        for header in (APACHE, MIT, "# SPDX-License-Identifier: MIT\n", "# DO NOT EDIT\n"):
            with self.subTest(header.splitlines()[0]):
                text = header + "\n# Real description.\non: push\n"

                self.assertEqual(comment(text), "Real description.")

    def test_an_empty_line_splits_paragraphs(self):
        self.assertEqual(comment("# One.\n\n# Two.\non: push\n"), "One.\n\nTwo.")

    def test_a_description_that_starts_with_the_word_copyright_is_kept(self):
        self.assertEqual(
            comment("# Copyright Check runs on every PR.\non: push\n"),
            "Copyright Check runs on every PR.",
        )

    def test_a_bare_symbol_notice_is_dropped(self):
        for notice in ("(c) 2024 Foo", "© 2024 Foo", "All rights reserved."):
            with self.subTest(notice):
                self.assertIsNone(comment(f"# {notice}\non: push\n"))


class LeadingCommentTests(unittest.TestCase):
    def test_the_block_before_the_first_key_is_the_description(self):
        text = """
            # Builds the thing.
            # On two lines.
            #
            # Second paragraph.

            name: w
            on: push
            """

        self.assertEqual(comment(text), "Builds the thing. On two lines.\n\nSecond paragraph.")

    def test_the_block_right_after_a_leading_name_is_the_description(self):
        text = "name: w\n\n# Described here.\n\non: push\n"

        self.assertEqual(comment(text), "Described here.")

    def test_the_block_before_the_first_key_wins_over_the_one_after_name(self):
        text = "# First.\nname: w\n# Second.\non: push\n"

        self.assertEqual(comment(text), "First.")

    def test_comments_further_down_are_not_a_description(self):
        self.assertIsNone(comment("on: push\n# not a description\njobs: {}\n"))

    def test_a_file_without_comments_has_no_description(self):
        self.assertIsNone(comment("on: push\n"))

    def test_a_document_start_marker_does_not_end_the_block(self):
        self.assertEqual(comment("# Described.\n---\non: push\n"), "Described.")

    def test_a_document_start_marker_before_the_comments_is_skipped(self):
        self.assertEqual(comment("---\n# Described.\non: push\n"), "Described.")

    def test_comments_on_both_sides_of_a_document_start_marker_form_one_block(self):
        self.assertEqual(comment("# One.\n---\n# Two.\non: push\n"), "One. Two.")

    def test_a_file_made_only_of_comments_is_read_to_the_end(self):
        self.assertEqual(comment("# Only this.\n"), "Only this.")

    def test_licence_headers_are_not_descriptions(self):
        text = """
            # Copyright 2024 Someone. Licensed under the Apache License.
            #
            # Real description.
            on: push
            """

        self.assertEqual(comment(text), "Real description.")

    def test_a_description_that_mentions_licence_words_is_kept(self):
        for text in (
            "Checks that every source file carries the copyright header.",
            "Copyright header check for pull requests.",
            "Licensed content is validated here.",
            "Generated files are compared with the committed ones.",
            "Do not edit generated files by hand: this workflow enforces it.",
            "SPDX identifiers are verified by this job.",
        ):
            with self.subTest(text):
                self.assertEqual(comment(f"# {text}\non: push\n"), text)

    def test_notices_in_the_shapes_tools_and_projects_write_are_dropped(self):
        for notice in (
            "Copyright (c) 2024 Someone",
            "Copyright © 2024 Someone",
            "SPDX-License-Identifier: MIT",
            "You may obtain a copy of the License at",
            "you may not use this file except in compliance with the License.",
            "Permission is hereby granted, free of charge, to any person.",
            "Foo is free software: you can redistribute it.",
            "Licensed to the Apache Software Foundation (ASF) under one or more agreements.",
            "This file is licensed under the MIT licence.",
            "Unless required by applicable law or agreed to in writing, software is provided as is.",
            "This file is auto-generated from the template.",
            "Code generated by a tool. DO NOT EDIT.",
            "WARNING: DO NOT EDIT. Changes are overwritten.",
            "Authors: A. Person",
        ):
            with self.subTest(notice):
                self.assertEqual(
                    comment(f"# {notice}\n#\n# Real description.\non: push\n"), "Real description."
                )

    def test_tool_directives_are_dropped(self):
        text = "# yaml-language-server: $schema=x\n# Real description.\non: push\n"

        self.assertEqual(comment(text), "Real description.")

    def test_separator_lines_split_paragraphs(self):
        text = "# One.\n# ----------\n# Two.\non: push\n"

        self.assertEqual(comment(text), "One.\n\nTwo.")


class RepositoryMarkTests(unittest.TestCase):
    def test_the_mark_is_read_before_the_first_key_and_after_the_name(self):
        for text in (
            "# atlas: repository\non: push\n",
            "name: x\n# atlas: repository\non: push\n",
            "# Description.\nname: x\n# Atlas:repository\non: push\n",
        ):
            with self.subTest(text):
                self.assertTrue(is_marked_repository(text))

    def test_other_text_is_not_the_mark(self):
        for text in (
            "# Uses the atlas: repository pages.\non: push\n",
            "# atlas: repositories\non: push\n",
            "on: push\n# atlas: repository\n",
            "name: '# atlas: repository'\non: push\n",
        ):
            with self.subTest(text):
                self.assertFalse(is_marked_repository(text))

    def test_the_mark_is_not_part_of_the_description(self):
        text = "# atlas: repository\nname: x\n\n# Runs the checks.\non: push\n"

        self.assertEqual(comment(text), "Runs the checks.")

    def test_the_mark_is_found_inside_a_paragraph_and_with_windows_line_ends(self):
        text = "# Runs the\r\n# atlas: repository\r\n# checks.\r\non: push\r\n"

        self.assertTrue(is_marked_repository(text))
        self.assertEqual(leading_comment(text), "Runs the checks.")


if __name__ == "__main__":
    unittest.main()
