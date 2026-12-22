# Requirements

An action page lists what the caller must provide besides inputs: environment variables and
`GITHUB_TOKEN` permissions. They come only from the action's `description`, and only when a sentence
states the need. Anything doubtful is left out.

```yaml
description: >-
  Publishes the package. Requires the GH_TOKEN environment variable and contents: write.
```

## What is recognised

A sentence needs a need word: `needs`, `requires`, `expects` or `must have`.

| What follows the need word | Listed as |
|---|---|
| An `UPPER_SNAKE_CASE` name, when the same text also says `environment` or `env` | Environment variable |
| `scope: level`, with a real `GITHUB_TOKEN` scope and the level `read` or `write` (backticks optional) | Permission |

| Rule | Detail |
|---|---|
| Negation | The need word is ignored when `no`, `not`, `never`, `neither`, `without`, `nothing`, `none` or `n't` is among the three words before it or is the word after it |
| Where the text ends | At the end of the clause: `;`, `, not`, `but not`, `, then`, `and sets`, `and exports`, `and writes`, `that`, `which` or `who` |
| What is shown | The whole sentence, so "A or B" appears as its author wrote it |
