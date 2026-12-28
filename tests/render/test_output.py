import json
import os
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from actions_atlas.render import OptionsError, SiteOptions, build_site
from actions_atlas.render._output import MANIFEST_NAME
from render.support import FULL_FILES, SiteCase


class OutputFolderTests(SiteCase):
    def setUp(self):
        super().setUp()
        self.model = self.read(FULL_FILES, repository="acme/tools")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "site"

    def render(self, output: Path | None = None, **options) -> list[str]:
        return build_site(
            self.model, output or self.out, SiteOptions(**options), source_root=self.root
        )

    def drop(self, *actions: str) -> None:
        for key in actions:
            (self.root / "actions" / key / "action.yml").unlink()
        self.model = self.read(repository="acme/tools")

    def listed(self, output: Path | None = None) -> list[str]:
        manifest = (output or self.out) / MANIFEST_NAME
        return json.loads(manifest.read_text(encoding="utf-8"))["files"]

    def snapshot(self, folder: Path) -> dict[str, bytes]:
        return {
            str(p.relative_to(folder)): p.read_bytes()
            for p in sorted(folder.rglob("*"))
            if p.is_file() and not p.is_symlink()
        }

    def host(self, name: str = "index.html") -> Path:
        self.out.mkdir(parents=True, exist_ok=True)
        page = self.out / name
        page.write_text("<body><!-- actions-atlas:content --></body>", encoding="utf-8")
        return page

    def test_a_folder_that_holds_only_the_host_page_receives_the_site_over_it(self):
        page = self.host()

        self.render(host_page=page)

        self.assertIn("data-atlas", page.read_text(encoding="utf-8"))
        self.assertIn("index.html", self.listed())

    def test_a_host_page_that_no_page_replaces_is_kept_by_later_builds(self):
        page = self.host("frame.html")
        self.render(host_page=page)
        before = page.read_bytes()

        self.render(host_page=page)

        self.assertEqual(page.read_bytes(), before)
        self.assertNotIn("frame.html", self.listed())

    def test_a_template_page_is_not_removed_as_a_file_of_an_earlier_build(self):
        self.render()
        (self.root / "actions" / "git" / "tag" / "action.yml").unlink()
        page = self.host("actions/git/tag.html")

        self.render(host_page=page)

        self.assertTrue(page.is_file())

    def test_the_markdown_copy_of_the_host_page_gives_way_to_that_of_the_catalog(self):
        page = self.host()
        (self.out / "index.md").write_text("host copy", encoding="utf-8")

        self.render(host_page=page)

        self.assertNotEqual((self.out / "index.md").read_text(encoding="utf-8"), "host copy")
        self.assertIn("index.md", self.listed())

    def test_the_markdown_copy_is_left_alone_when_the_site_writes_no_text(self):
        page = self.host()
        (self.out / "index.md").write_text("host copy", encoding="utf-8")

        self.render(host_page=page, llms=False)

        self.assertEqual((self.out / "index.md").read_text(encoding="utf-8"), "host copy")
        self.assertNotIn("index.md", self.listed())

    def test_a_later_build_without_text_keeps_a_copy_the_generator_wrote_again(self):
        page = self.host()
        self.render(host_page=page)
        self.host()
        (self.out / "index.md").write_text("host copy", encoding="utf-8")

        self.render(host_page=page, llms=False)

        self.assertEqual((self.out / "index.md").read_text(encoding="utf-8"), "host copy")

    def test_a_later_build_replaces_an_unlisted_markdown_copy_again(self):
        page = self.host()
        self.render(host_page=page, llms=False)
        self.host()
        (self.out / "index.md").write_text("host copy", encoding="utf-8")

        self.render(host_page=page)

        self.assertNotEqual((self.out / "index.md").read_text(encoding="utf-8"), "host copy")

    def test_a_linked_markdown_copy_is_refused(self):
        page = self.host()
        target = self.out.parent / "elsewhere.md"
        target.write_text("host copy", encoding="utf-8")
        (self.out / "index.md").symlink_to(target)

        with self.assertRaisesRegex(OptionsError, "was not made by actions-atlas"):
            self.render(host_page=page)

        self.assertEqual(target.read_text(encoding="utf-8"), "host copy")

    def test_the_markdown_copy_of_another_page_is_refused(self):
        page = self.host("frame.html")
        (self.out / "index.md").write_text("host copy", encoding="utf-8")

        with self.assertRaisesRegex(OptionsError, "was not made by actions-atlas"):
            self.render(host_page=page)

    def test_a_folder_with_more_than_the_host_page_is_still_refused(self):
        page = self.host()
        (self.out / "CNAME").write_text("x", encoding="utf-8")

        with self.assertRaisesRegex(OptionsError, "was not made by actions-atlas"):
            self.render(host_page=page)

    def test_the_repository_folder_is_refused_and_left_untouched(self):
        before = self.snapshot(self.root)

        with self.assertRaisesRegex(OptionsError, "repository folder"):
            self.render(self.root)

        self.assertEqual(self.snapshot(self.root), before)

    def test_a_parent_of_the_repository_is_refused(self):
        with self.assertRaisesRegex(OptionsError, "one of its parents"):
            self.render(self.root.parent)

    def test_a_folder_that_holds_a_source_file_is_refused(self):
        before = self.snapshot(self.root)

        with self.assertRaisesRegex(OptionsError, "action.yml"):
            self.render(self.root / "actions")

        self.assertEqual(self.snapshot(self.root), before)

    def test_a_folder_that_holds_a_workflow_is_refused(self):
        with self.assertRaisesRegex(OptionsError, "ci.yml"):
            self.render(self.root / ".github")

    def test_a_folder_that_holds_a_skipped_file_is_refused(self):
        self.write({"tools/broken/action.yml": "name: broken\n"})
        self.model = self.read(repository="acme/tools")

        with self.assertRaisesRegex(OptionsError, "tools"):
            self.render(self.root / "tools")

    def test_a_folder_that_holds_a_file_read_besides_the_sources_is_refused(self):
        rules = self.root / "site" / "rules.yml"
        rules.parent.mkdir()
        rules.write_text("handoffs: []\n", encoding="utf-8")

        with self.assertRaisesRegex(OptionsError, "rules.yml"):
            build_site(self.model, rules.parent, source_root=self.root, read_files=[rules])

    def test_a_folder_inside_the_repository_that_holds_no_source_is_accepted(self):
        self.render(self.root / "docs" / "site")

        self.assertTrue((self.root / "docs" / "site" / "index.html").is_file())

    def test_a_missing_folder_is_created(self):
        self.render(self.out / "deep" / "er")

        self.assertTrue((self.out / "deep" / "er" / "index.html").is_file())

    def test_an_empty_folder_is_accepted(self):
        self.out.mkdir()

        self.render()

        self.assertTrue((self.out / "index.html").is_file())

    def test_a_folder_with_files_and_no_manifest_is_refused_and_left_untouched(self):
        self.out.mkdir()
        (self.out / "index.html").write_text("mine", encoding="utf-8")

        with self.assertRaisesRegex(OptionsError, "pick an empty folder"):
            self.render()

        self.assertEqual(self.snapshot(self.out), {"index.html": b"mine"})

    def test_the_manifest_lists_every_generated_file_sorted_and_not_itself(self):
        self.render()

        written = sorted(
            p.relative_to(self.out).as_posix()
            for p in self.out.rglob("*")
            if p.is_file() and p.name != MANIFEST_NAME
        )
        self.assertEqual(self.listed(), written)

    def test_a_rebuild_removes_a_page_that_no_longer_exists(self):
        self.render()
        self.drop("image")

        self.render()

        self.assertFalse((self.out / "actions" / "image.html").exists())

    def test_a_rebuild_removes_the_folders_it_leaves_empty(self):
        self.render()
        self.drop("git/tag", "git/untag")

        self.render()

        self.assertFalse((self.out / "actions" / "git").exists())

    def test_a_rebuild_keeps_a_file_it_did_not_write(self):
        self.render()
        (self.out / "CNAME").write_text("docs.example.test", encoding="utf-8")
        (self.out / "actions" / "mine.html").write_text("mine", encoding="utf-8")

        self.render()

        self.assertEqual((self.out / "CNAME").read_text(encoding="utf-8"), "docs.example.test")
        self.assertTrue((self.out / "actions" / "mine.html").is_file())

    def test_a_rebuild_keeps_a_folder_that_still_holds_a_foreign_file(self):
        self.render()
        (self.out / "actions" / "git" / "mine.txt").write_text("mine", encoding="utf-8")
        self.drop("git/tag", "git/untag")

        self.render()

        self.assertTrue((self.out / "actions" / "git" / "mine.txt").is_file())

    def test_a_manifest_entry_outside_the_folder_is_refused_before_anything_is_deleted(self):
        self.render()
        victim = self.out.parent / "victim.txt"
        victim.write_text("keep", encoding="utf-8")
        manifest = self.out / MANIFEST_NAME
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["files"] += ["../victim.txt", "index.html"]
        manifest.write_text(json.dumps(data), encoding="utf-8")

        with self.assertRaisesRegex(OptionsError, "outside"):
            self.render()

        self.assertTrue(victim.is_file())
        self.assertTrue((self.out / "index.html").is_file())

    def test_an_absolute_manifest_entry_is_refused(self):
        self.render()
        victim = self.out.parent / "victim.txt"
        victim.write_text("keep", encoding="utf-8")
        manifest = self.out / MANIFEST_NAME
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["files"].append(str(victim))
        manifest.write_text(json.dumps(data), encoding="utf-8")

        with self.assertRaisesRegex(OptionsError, "outside"):
            self.render()

        self.assertTrue(victim.is_file())

    def test_an_unreadable_manifest_is_refused(self):
        self.render()
        (self.out / MANIFEST_NAME).write_text("{not json", encoding="utf-8")

        with self.assertRaisesRegex(OptionsError, "pick an empty folder"):
            self.render()

    def test_a_listed_file_that_is_a_link_is_unlinked_and_its_target_kept(self):
        self.render()
        target = self.out.parent / "target.txt"
        target.write_text("keep", encoding="utf-8")
        page = self.out / "actions" / "image.html"
        page.unlink()
        page.symlink_to(target)
        self.drop("image")

        self.render()

        self.assertFalse(page.is_symlink())
        self.assertEqual(target.read_text(encoding="utf-8"), "keep")

    def test_a_listed_file_below_a_linked_folder_is_not_followed(self):
        self.render()
        elsewhere = self.out.parent / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "tag.html").write_text("keep", encoding="utf-8")
        for page in (self.out / "actions" / "git").iterdir():
            page.unlink()
        (self.out / "actions" / "git").rmdir()
        (self.out / "actions" / "git").symlink_to(elsewhere)
        self.drop("git/tag")

        with self.assertRaisesRegex(OptionsError, "symbolic link"):
            self.render()

        self.assertEqual((elsewhere / "tag.html").read_text(encoding="utf-8"), "keep")

    def test_a_link_where_the_site_needs_a_folder_is_reported_before_anything_changes(self):
        self.render()
        before = self.snapshot(self.out)
        (self.out / "assets").rename(self.out / "assets-real")
        (self.out / "assets").symlink_to(self.out / "assets-real")
        after_link = self.snapshot(self.out)

        with self.assertRaisesRegex(OptionsError, "assets is a symbolic link"):
            self.render()

        self.assertEqual(self.snapshot(self.out), after_link)
        self.assertNotEqual(before, after_link)

    def test_a_failure_while_rendering_leaves_the_earlier_site_intact(self):
        self.render()
        before = self.snapshot(self.out)

        with (
            mock.patch("actions_atlas.render._site.build_action_page", side_effect=KeyError("x")),
            self.assertRaises(KeyError),
        ):
            self.render()

        self.assertEqual(self.snapshot(self.out), before)

    def test_a_failure_while_rendering_into_a_new_folder_leaves_nothing(self):
        with (
            mock.patch("actions_atlas.render._site.build_catalog", side_effect=KeyError("x")),
            self.assertRaises(KeyError),
        ):
            self.render()

        self.assertFalse(self.out.exists())

    def test_a_style_file_from_the_previous_build_is_read_before_it_is_removed(self):
        css = self.root / "theme.css"
        css.write_text(":root { --accent: red; }", encoding="utf-8")
        self.render(style=css)

        self.render(style=self.out / "assets" / "style.css")

        self.assertIn("--accent: red", (self.out / "assets" / "style.css").read_text())

    def test_a_file_of_the_user_where_a_new_page_goes_is_refused_and_kept(self):
        source = self.root / "actions" / "image" / "action.yml"
        text = source.read_text(encoding="utf-8")
        self.drop("image")
        self.render()
        mine = self.out / "actions" / "image.html"
        mine.write_text("mine", encoding="utf-8")
        listed = self.listed()
        source.write_text(text, encoding="utf-8")
        self.model = self.read(repository="acme/tools")

        with self.assertRaisesRegex(OptionsError, "actions/image.html"):
            self.render()

        self.assertEqual(mine.read_text(encoding="utf-8"), "mine")
        self.assertEqual(self.listed(), listed)

    def test_a_refused_rebuild_changes_nothing_in_the_folder(self):
        source = self.root / "actions" / "image" / "action.yml"
        text = source.read_text(encoding="utf-8")
        self.drop("image")
        self.render()
        (self.out / "actions" / "image.html").write_text("mine", encoding="utf-8")
        before = self.snapshot(self.out)
        source.write_text(text, encoding="utf-8")
        self.model = self.read(repository="acme/tools")

        with self.assertRaises(OptionsError):
            self.render()

        self.assertEqual(self.snapshot(self.out), before)

    def test_a_manifest_that_is_a_link_is_refused_and_its_target_kept(self):
        self.render()
        target = self.out.parent / "elsewhere.json"
        shutil.move(self.out / MANIFEST_NAME, target)
        (self.out / MANIFEST_NAME).symlink_to(target)
        before = target.read_bytes()
        site = self.snapshot(self.out)

        with self.assertRaisesRegex(OptionsError, "symbolic link"):
            self.render()

        self.assertEqual(target.read_bytes(), before)
        self.assertEqual(self.snapshot(self.out), site)

    def test_a_listed_file_below_a_linked_folder_is_left_alone_when_nothing_replaces_it(self):
        self.render()
        elsewhere = self.out.parent / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "tag.html").write_text("keep", encoding="utf-8")
        for page in (self.out / "actions" / "git").iterdir():
            page.unlink()
        (self.out / "actions" / "git").rmdir()
        (self.out / "actions" / "git").symlink_to(elsewhere)
        self.drop("git/tag", "git/untag")

        self.render()

        self.assertEqual((elsewhere / "tag.html").read_text(encoding="utf-8"), "keep")

    def test_the_manifest_lists_every_file_even_when_the_copy_stops_halfway(self):
        calls = []
        real = shutil.copyfile

        def stop_on_the_third(source, target):
            calls.append(target)
            if len(calls) == 3:
                raise OSError("disk full")
            return real(source, target)

        with (
            mock.patch("shutil.copyfile", side_effect=stop_on_the_third),
            self.assertRaises(OSError),
        ):
            self.render()

        on_disk = {
            p.relative_to(self.out).as_posix()
            for p in self.out.rglob("*")
            if p.is_file() and p.name != MANIFEST_NAME
        }
        self.assertTrue(on_disk)
        self.assertLessEqual(on_disk, set(self.listed()))

    def test_a_file_read_through_a_link_that_sits_in_the_folder_makes_it_refused(self):
        elsewhere = self.out.parent / "elsewhere"
        elsewhere.mkdir()
        rules = elsewhere / "rules.yml"
        rules.write_text("handoffs: []\n", encoding="utf-8")
        self.out.mkdir()
        link = self.out / "rules.yml"
        link.symlink_to(rules)

        with self.assertRaisesRegex(OptionsError, "rules.yml"):
            build_site(
                self.model,
                self.out,
                source_root=self.root,
                read_files=[self.out.resolve() / "rules.yml"],
            )

    def test_a_manifest_entry_with_a_drive_letter_is_refused(self):
        self.render()
        manifest = self.out / MANIFEST_NAME
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["files"].append("C:/Windows/win.ini")
        manifest.write_text(json.dumps(data), encoding="utf-8")

        with self.assertRaisesRegex(OptionsError, "outside"):
            self.render()

    def test_a_manifest_written_by_another_tool_is_refused(self):
        self.render()
        manifest = self.out / MANIFEST_NAME
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["tool"] = "something-else"
        manifest.write_text(json.dumps(data), encoding="utf-8")
        before = self.snapshot(self.out)

        with self.assertRaisesRegex(OptionsError, "not a manifest"):
            self.render()

        self.assertEqual(self.snapshot(self.out), before)

    ACTION = "name: a\nruns: {using: composite, steps: []}\n"

    def move(self, before: str, after: str) -> None:
        """Rename an action folder of the repository and read the model again."""
        (self.root / "actions" / after).parent.mkdir(parents=True, exist_ok=True)
        (self.root / "actions" / before).rename(self.root / "actions" / after)
        self.model = self.read(repository="acme/tools")

    def names(self, folder: Path) -> list[str]:
        return sorted(p.name for p in folder.iterdir())

    def ignores_case(self) -> bool:
        probe = self.out.parent / "CaseProbe"
        probe.write_text("x", encoding="utf-8")
        return (self.out.parent / "caseprobe").exists()

    def test_a_rebuild_does_not_write_through_a_hard_link_to_a_page(self):
        self.render()
        snapshot = self.out.parent / "snapshot"
        snapshot.mkdir()
        for path in self.out.rglob("*"):
            target = snapshot / path.relative_to(self.out)
            if path.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                os.link(path, target)
        before = self.snapshot(snapshot)

        self.render(ref="v9")

        self.assertEqual(self.snapshot(snapshot), before)
        self.assertIn(b"@v9", (self.out / "actions" / "build.html").read_bytes())

    def test_a_listed_file_that_is_read_only_is_replaced(self):
        self.render()
        page = self.out / "index.html"
        page.chmod(0o444)
        self.addCleanup(page.chmod, 0o644)

        self.render(ref="v9")

        self.assertIn(b"v9", (self.out / "actions" / "build.html").read_bytes())

    def test_a_copy_that_fails_leaves_no_temporary_file_behind(self):
        real = shutil.copyfile

        def fail_after_writing(source, target):
            real(source, target)
            raise OSError("disk full")

        with (
            mock.patch("shutil.copyfile", side_effect=fail_after_writing),
            self.assertRaises(OSError),
        ):
            self.render()

        leftovers = [p.name for p in self.out.rglob("*") if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_a_new_path_that_is_the_same_file_as_a_listed_one_counts_as_listed(self):
        (self.root / "actions" / "aaa").mkdir()
        (self.root / "actions" / "aaa" / "action.yml").write_text(self.ACTION, encoding="utf-8")
        self.model = self.read(repository="acme/tools")
        self.render()
        self.move("aaa", "bbb")
        os.link(self.out / "actions" / "aaa.html", self.out / "actions" / "bbb.html")

        self.render()

        self.assertIn("bbb.html", self.names(self.out / "actions"))
        self.assertNotIn("aaa.html", self.names(self.out / "actions"))
        self.assertIn("bbb.html", [Path(n).name for n in self.listed()])

    def test_renaming_an_action_to_other_letter_case_keeps_the_page_in_the_new_spelling(self):
        if not self.ignores_case():
            self.skipTest("the disk tells letter case apart")
        (self.root / "actions" / "Foo").mkdir()
        (self.root / "actions" / "Foo" / "action.yml").write_text(self.ACTION, encoding="utf-8")
        self.model = self.read(repository="acme/tools")
        self.render()
        self.move("Foo", "foo-tmp")
        self.move("foo-tmp", "foo")

        self.render()

        pages = self.names(self.out / "actions")
        self.assertIn("foo.html", pages)
        self.assertNotIn("Foo.html", pages)
        self.assertIn("actions/foo.html", self.listed())
        self.assertTrue((self.out / "actions" / "foo.html").read_text(encoding="utf-8"))

    def test_renaming_a_folder_of_actions_to_other_letter_case_uses_the_new_spelling(self):
        if not self.ignores_case():
            self.skipTest("the disk tells letter case apart")
        self.move("git", "Git")
        self.render()
        self.move("Git", "git-tmp")
        self.move("git-tmp", "git")

        self.render()

        listing = self.names(self.out / "actions")
        self.assertIn("git", listing)
        self.assertNotIn("Git", listing)
        self.assertEqual(
            self.names(self.out / "actions" / "git"),
            ["tag.html", "tag.md", "untag.html", "untag.md"],
        )

    def test_the_final_manifest_equals_the_files_on_disk_after_a_page_is_dropped(self):
        self.render()
        self.drop("image")

        self.render()

        on_disk = sorted(
            p.relative_to(self.out).as_posix()
            for p in self.out.rglob("*")
            if p.is_file() and p.name != MANIFEST_NAME
        )
        self.assertEqual(self.listed(), on_disk)

    def test_a_rebuild_does_not_write_through_a_hard_link_to_the_manifest(self):
        self.render()
        linked = self.out.parent / "manifest-copy.json"
        os.link(self.out / MANIFEST_NAME, linked)
        before = linked.read_bytes()
        self.drop("image")

        self.render()

        self.assertEqual(linked.read_bytes(), before)
        self.assertNotIn("actions/image.html", self.listed())

    def test_a_failure_while_writing_the_manifest_leaves_the_old_one_and_the_pages(self):
        self.render()
        before = self.snapshot(self.out)
        self.drop("image")
        real = Path.replace

        def fail_for_the_manifest(path, target):
            if Path(target).name == MANIFEST_NAME:
                raise OSError("disk full")
            return real(path, target)

        with mock.patch.object(Path, "replace", fail_for_the_manifest), self.assertRaises(OSError):
            self.render()

        self.assertEqual(self.snapshot(self.out), before)

    def test_a_page_with_a_very_long_name_is_written(self):
        name = "x" * 245
        (self.root / "actions" / name).mkdir()
        (self.root / "actions" / name / "action.yml").write_text(self.ACTION, encoding="utf-8")
        self.model = self.read(repository="acme/tools")

        self.render()

        self.assertEqual(len(f"{name}.html"), 250)
        self.assertTrue((self.out / "actions" / f"{name}.html").is_file())

    def test_a_temporary_file_left_by_a_killed_build_is_removed_by_the_next_one(self):
        self.render()
        manifest = self.out / MANIFEST_NAME
        data = json.loads(manifest.read_text(encoding="utf-8"))
        for name in (".atlas-tmp", "actions/.atlas-tmp"):
            (self.out / name).write_text("half", encoding="utf-8")
            data["files"].append(name)
        manifest.write_text(json.dumps(data), encoding="utf-8")

        self.render()

        self.assertFalse((self.out / ".atlas-tmp").exists())
        self.assertFalse((self.out / "actions" / ".atlas-tmp").exists())
        self.assertNotIn(".atlas-tmp", " ".join(self.listed()))

    def test_a_file_of_the_user_with_the_temporary_name_is_refused_and_kept(self):
        self.render()
        mine = self.out / "actions" / ".atlas-tmp"
        mine.write_text("mine", encoding="utf-8")
        before = self.snapshot(self.out)

        with self.assertRaisesRegex(OptionsError, r"actions/\.atlas-tmp"):
            self.render()

        self.assertEqual(self.snapshot(self.out), before)

    def test_no_temporary_file_is_left_after_a_build(self):
        self.render()

        leftovers = [p.name for p in self.out.rglob(".atlas-tmp")]
        self.assertEqual(leftovers, [])
