# Coverage file

Shows a **Test coverage** figure on action pages.

```bash
actions-atlas build path/to/repo -o site --coverage coverage.json
```

A JSON object that maps an [action key](../features/index.md#action-keys) to a whole percent from 0
to 100.

```json
{
  "build": 92,
  "git/tag": 100
}
```

| Case | Result |
|---|---|
| An action missing from the file | No coverage entry on its page |
| A key that is not an action | Warning on stderr |
| Unreadable file, not an object, or a value out of range | Usage error (exit code 2) |
