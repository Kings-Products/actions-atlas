# Styles and embedding

## Styles

The look is a set of CSS custom properties (colours such as `--bg`, `--text` and `--accent`, the
runner colours, the fonts) at the top of `assets/site.css`, with a dark variant under
`[data-theme="dark"]`.

```bash
actions-atlas build path/to/repo -o site --style theme.css
```

The file is copied to `assets/style.css` and loaded after `site.css`, so it only overrides what it
changes.

```css title="theme.css"
:root { --accent: #0b6e4f; }
[data-theme="dark"] { --accent: #4fd1a1; }
```

`default` is the only built-in style.

## Embedding

| Option | Effect |
|---|---|
| `--embed` | Pages without sidebar and theme toggle, for an `iframe`. The content and "On this page" stay |
| `--base-url URL` | Every link and asset becomes absolute under this URL |

Relative links already work from `file://` and from any sub-path, so use `--base-url` only when a
consumer needs absolute links.
