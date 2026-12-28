import json
import unittest

from actions_atlas._rules import HostConfig
from actions_atlas.render._menu import (
    MenuClasses,
    MenuEntry,
    MenuGroup,
    menu_groups,
    menu_html,
    menu_json,
)
from render.support import FULL_FILES, SiteCase

GROUPS = (
    MenuGroup("Actions", "index.html#c-actions", (MenuEntry("a<b", "actions/a.html", True),)),
)


class MenuHtmlTests(unittest.TestCase):
    def test_the_default_is_a_nested_list_that_marks_the_current_page(self):
        html = menu_html(GROUPS, HostConfig())

        self.assertEqual(
            html,
            '<ul>\n<li><a href="index.html#c-actions">Actions</a>\n<ul>\n'
            '<li class="current"><a href="actions/a.html" aria-current="page">a&lt;b</a></li>\n'
            "</ul></li>\n</ul>\n",
        )

    def test_an_address_is_escaped_in_a_configured_template(self):
        groups = (MenuGroup("g", "g.html", (MenuEntry("e", 'a"&.html', False),)),)
        host = HostConfig(item='<a href="{href}">{label}</a>')

        html = menu_html(groups, host)

        self.assertIn('href="a&quot;&amp;.html"', html)

    def test_configured_templates_replace_the_markup(self):
        host = HostConfig(
            group="<h2>{label}</h2><div>{items}</div>",
            item='<a class="x {class}" href="{href}"{aria}>{label}</a>',
            current="on",
        )

        html = menu_html(GROUPS, host)

        self.assertIn('<a class="x on" href="actions/a.html" aria-current="page">a&lt;b</a>', html)
        self.assertNotIn("<ul", html)

    def test_classes_of_the_host_menu_are_copied_and_numbered_levels_grow(self):
        classes = MenuClasses(item=("toctree-l1",), link=("internal",), current_item=("current",))

        html = menu_html(GROUPS, HostConfig(), classes)

        self.assertIn('<li class="toctree-l2 current">', html)
        self.assertIn('<li class="toctree-l3 current">', html)
        self.assertIn('<a class="internal" href="actions/a.html" aria-current="page">', html)


class MenuDataTests(SiteCase):
    def test_the_groups_follow_the_catalog(self):
        ctx = self.context(FULL_FILES)

        groups = menu_groups(ctx, self.links(ctx), "index.html")

        self.assertEqual(
            [g.label for g in groups], ["Actions", "Shared workflows", "Repository workflows"]
        )
        self.assertEqual(groups[0].entries[0].label, "tools")

    def test_the_json_holds_links_relative_to_the_site_folder(self):
        data = json.loads(menu_json(self.context(FULL_FILES)))

        self.assertEqual(data["catalog"], "index.html")
        self.assertIn(
            {"label": "git/tag", "url": "actions/git/tag.html"}, data["groups"][0]["items"]
        )


if __name__ == "__main__":
    unittest.main()
