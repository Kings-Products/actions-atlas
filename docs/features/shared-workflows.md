# Shared and repository workflows

The sidebar and the catalog list the workflows other repositories can call apart from the ones that
only serve their own repository.

| Workflow | Listed under | Usage example |
|---|---|---|
| Declares `workflow_call` | Shared workflows | Yes |
| Has other triggers only | Repository workflows | No |
| Declares `workflow_call` and carries the mark | Repository workflows | No |

A repository that shares no workflow keeps a single **Workflows** list.

## The mark

Use it for a workflow that is callable only so that the repository's own workflows can share it.

```yaml
# atlas: repository
name: pipeline
```

| Rule | Detail |
|---|---|
| Where | A comment line with no indentation, before the first key or right after a `name:` that is the first key |
| Text | `atlas: repository` alone on the line; letter case and the spaces around it do not matter |
| In the description | The mark never shows. A line with other text on it is not the mark, and does show |
