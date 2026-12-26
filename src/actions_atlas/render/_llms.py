"""The site as text for AI readers (https://llmstxt.org).

`llms.txt` lists the pages, each page has a Markdown copy beside its HTML and `llms-full.txt`
holds all of them. The text is written from the same page views the HTML templates read.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

from ._action import build_action_page
from ._catalog import build_catalog
from ._context import SiteContext
from ._links import INDEX_PATH, PageLinks, markdown_path
from ._markdown import (
    MarkdownLinks,
    MarkdownProse,
    code_fence,
    code_span,
    escape_start,
    escape_text,
    link,
)
from ._views import (
    CatalogPage,
    CatalogRow,
    DocPage,
    EntryPointBody,
    FactKind,
    FlowItem,
    GraphBody,
    InputsFiltered,
    InputsSingle,
    InputsTable,
    JobCard,
    JobFact,
    JobsBody,
    OutputsBody,
    ParamRow,
    PermissionsBody,
    RefList,
    RequirementsBody,
    SecretsBody,
    Section,
    SectionKind,
    StepRef,
    StepsBody,
    UsageBody,
)
from ._workflow import build_workflow_page

INDEX_TEXT_PATH = "llms.txt"
FULL_PATH = "llms-full.txt"
_MOVED = ("file", "value")


def write_llms(ctx: SiteContext, staged: Path) -> None:
    """Write `llms.txt`, `llms-full.txt` and the Markdown copy of every page into `staged`."""
    prose = MarkdownProse(ctx.pages, [*ctx.model.actions, *ctx.model.workflows])
    ctx = replace(ctx, prose=prose)
    base_url = ctx.options.base_url
    full = []
    for path, build in _pages(ctx):
        target = markdown_path(path)
        text = _page_text(build(MarkdownLinks(ctx.pages, target, base_url)))
        _write(staged / target, text)
        # Relative links depend on the file that holds them, and the full file is at the top.
        if base_url is None and "/" in target:
            text = _page_text(build(MarkdownLinks(ctx.pages, FULL_PATH, base_url)))
        full.append(text)
    _write(staged / FULL_PATH, "\n".join(full))
    links = MarkdownLinks(ctx.pages, INDEX_TEXT_PATH, base_url)
    _write(staged / INDEX_TEXT_PATH, _index_text(ctx, links))


def _write(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")


def _pages(
    ctx: SiteContext,
) -> Iterator[tuple[str, Callable[[PageLinks], CatalogPage | DocPage]]]:
    """Every page with its builder, in the order the catalog lists them."""
    yield INDEX_PATH, lambda links: build_catalog(ctx, links)
    for key in [*ctx.top_level, *(key for keys in ctx.folders.values() for key in keys)]:
        yield ctx.pages.action(key), lambda links, key=key: build_action_page(ctx, links, key)
    for group in ctx.workflow_groups:
        for key in group.keys:
            yield (
                ctx.pages.workflow(key),
                lambda links, key=key: build_workflow_page(ctx, links, key),
            )


def _join(blocks: list[str]) -> str:
    return "\n\n".join(block for block in blocks if block) + "\n"


def _page_text(page: CatalogPage | DocPage) -> str:
    return _catalog_text(page) if isinstance(page, CatalogPage) else _doc_text(page)


def _index_text(ctx: SiteContext, links: PageLinks) -> str:
    catalog = build_catalog(ctx, links)
    reference = [link("All pages in one file", links.to(FULL_PATH))]
    if ctx.model.repository and ctx.options.source_links:
        url = f"https://github.com/{ctx.model.repository}"
        reference.append(link("Repository on GitHub", url))
    blocks = [f"# {escape_text(catalog.title)}"]
    if catalog.summary:
        blocks.append(f"> {escape_text(catalog.summary)}")
    blocks.append(" · ".join(reference))
    home = link("Catalog", links.index())
    blocks += ["## Catalog", f"- {home}: every action and workflow, with what each one does"]
    for section in catalog.sections:
        blocks.append(f"## {section.title}")
        rows = (row for group in section.groups for row in group.rows)
        blocks.append("\n".join(_catalog_item(row) for row in rows))
    return _join(blocks)


def _catalog_item(row: CatalogRow, marks: bool = False) -> str:
    item = f"- {link(escape_text(row.prefix + row.short), row.href)}"
    if row.description:
        item += f": {escape_text(row.description)}"
    if marks and row.marks:
        texts = (
            f"Deprecated, use {escape_text(mark.deprecated_target)}"
            if mark.deprecated_target
            else escape_text(mark.text)
            for mark in row.marks
        )
        item += f" ({'; '.join(texts)})"
    return item


def _catalog_text(page: CatalogPage) -> str:
    blocks = [f"# {escape_text(page.title)}"]
    if page.summary:
        blocks.append(escape_text(page.summary))
    for section in page.sections:
        blocks.append(f"## {section.title} ({section.count})")
        for group in section.groups:
            if group.label:
                blocks.append(f"### {escape_text(group.label)}")
            blocks.append("\n".join(_catalog_item(row, marks=True) for row in group.rows))
    if not page.sections:
        blocks.append("Nothing to list: no actions and no workflows were read.")
    return _join(blocks)


def _doc_text(page: DocPage) -> str:
    header = page.header
    blocks = [f"# {escape_text(page.title)}", header.eyebrow]
    if page.banner:
        if page.banner.target:
            target = link(escape_text(page.banner.target), page.banner.href)
            blocks.append(f"**Deprecated.** Use {target} instead.")
        else:
            blocks.append(str(page.banner.message))
    blocks.append(str(header.abstract or ""))
    meta = []
    for entry in header.meta:
        if entry.link:
            value = link(escape_text(entry.link.text), entry.link.href)
        elif entry.runners:
            value = "; ".join(escape_text(runner.title) for runner in entry.runners)
        else:
            value = escape_text(entry.text)
        meta.append(f"- {entry.label}: {value}")
    blocks.append("\n".join(meta))
    # The graph and the Jobs section describe the same jobs: the text tells each job once.
    cards = {
        card.id: card
        for section in page.sections
        if isinstance(section.body, GraphBody)
        for column in section.body.columns
        for card in column.cards
    }
    for section in page.sections:
        if section.kind is not SectionKind.GRAPH:
            blocks += _section_blocks(section, cards)
    return _join(blocks)


def _section_blocks(section: Section, cards: dict[str, JobCard]) -> list[str]:
    title = f"## {section.title}"
    if section.count is not None:
        title += f" ({section.count})"
    if isinstance(section.body, JobsBody):
        return [title, *_jobs(section.body, cards)]
    return [title, escape_start(escape_text(section.note or "")), *_body_blocks(section)]


def _body_blocks(section: Section) -> list[str]:
    body = section.body
    match body:
        case UsageBody():
            return [
                f"{escape_text(block.title)}:\n\n{code_fence(block.text, 'yaml')}"
                for block in body.blocks
            ]
        case InputsSingle():
            return [_param(body.row)]
        case InputsTable():
            return ["\n".join(_param(row) for row in (*body.required, *body.optional))]
        case InputsFiltered():
            blocks = []
            for group in body.groups:
                blocks.append(f"### {escape_text(group.label)} ({len(group.rows)})")
                blocks.append("\n".join(_param(row) for row in group.rows))
            return blocks
        case OutputsBody():
            return ["\n".join(_param(row, requirable=False) for row in body.rows)]
        case SecretsBody():
            return ["\n".join(map(_param, body.rows))]
        case RequirementsBody():
            return [
                "\n".join(
                    "- "
                    + ", ".join(f"{code_span(item.name)} ({item.label})" for item in group.items)
                    + f": {group.description}"
                    for group in body.groups
                )
            ]
        case PermissionsBody():
            rows = (("Workflow default", body.workflow), ("Caller grants", body.caller))
            return [
                "\n".join(
                    f"- {label}: {', '.join(map(code_span, tags))}" for label, tags in rows if tags
                )
            ]
        case RefList():
            return [
                "\n".join(
                    f"- {row.kind}: {link(escape_text(row.name), row.href)}" for row in body.rows
                )
            ]
        case StepsBody():
            return [_steps(body)]
        case EntryPointBody():
            return [
                "\n".join(f"- {code_span(name)}: {code_span(value)}" for name, value in body.rows)
            ]
    raise TypeError(f"no Markdown for the section {section.id}")


def _param(row: ParamRow, requirable: bool = True) -> str:
    """One input, output or secret; `requirable` is off for an output."""
    traits = ["required" if row.required else "optional"] if requirable else []
    if row.deprecation is not None:
        traits.append("deprecated")
    if row.type:
        traits.append(f"type {code_span(row.type)}")
    if row.default is not None:
        traits.append(f"default {code_span(row.default)}")
    if row.value:
        traits.append(f"value {code_span(row.value)}")
    item = f"- {code_span(row.name)}"
    if traits:
        item += f" ({', '.join(traits)})"
    if row.description:
        item += f": {row.description}"
    if row.deprecation:
        item += f"\n  - Deprecated: {row.deprecation}"
    return item


def _target(ref: StepRef) -> str:
    return link(escape_text(ref.text), ref.href) if ref.href else code_span(ref.text)


def _name(text: str, href: str | None) -> str:
    """What a step is called, linked when it has a page."""
    return link(escape_text(text), href) if href else escape_start(escape_text(text))


def _steps(body: StepsBody) -> str:
    items = []
    for step in body.rows:
        where = ", ".join(filter(None, (step.kind, step.where)))
        lines = [f"{step.index}. {_name(step.main.text, step.main.href)} ({where})"]
        for sub in step.subs:
            text = f"{escape_text(sub.text)} {_target(sub.ref)}" if sub.ref else code_span(sub.text)
            lines.append(f"    - {text}")
        items.append("\n".join(lines))
    return "\n".join(items)


def _jobs(body: JobsBody, cards: dict[str, JobCard]) -> list[str]:
    blocks = []
    for job in body.jobs:
        card = cards[job.id]
        blocks.append(f"### {escape_text(job.id)}")
        blocks.append("\n".join(_fact(fact, card) for fact in job.facts))
        if card.steps:
            blocks.append(f"Steps:\n\n{_job_steps(card)}")
        if card.flow:
            for label, flow in (
                ("Receives", card.flow.receives),
                ("Passes on", card.flow.passes_on),
            ):
                if flow:
                    blocks.append(f"{label}:\n\n" + "\n".join(map(_flow_item, flow)))
    return blocks


def _fact(fact: JobFact, card: JobCard) -> str:
    label = escape_text(fact.label)
    if fact.kind is FactKind.PAIRS:
        pairs = (f"  - {code_span(key)}: {code_span(value)}" for key, value in fact.pairs)
        return "\n".join([f"- {label}:", *pairs])
    if fact.kind is FactKind.RUNNER:
        runner = fact.runner
        if card.is_call:
            name = escape_text(runner.label)
            target = link(name, runner.href) if runner.href else code_span(runner.label)
            return f"- {label}: {runner.noun} {target}"
        system = runner.title.removesuffix(f": {runner.label}")
        return f"- {label}: {code_span(runner.label)} ({escape_text(system)})"
    if fact.label == "Needs":
        return f"- {label}: {escape_text(fact.text)}"
    return f"- {label}: {code_span(fact.text)}"


def _job_steps(card: JobCard) -> str:
    items = []
    for step in card.steps:
        text = _name(step.label, step.href)
        details = []
        if step.sub:
            details.append(code_span(step.sub))
        if step.kind:
            details.append(step.kind)
        if step.condition:
            details.append(code_span(f"if: {step.condition}"))
        if details:
            text += f" ({', '.join(details)})"
        items.append(f"{step.index}. {text}")
    return "\n".join(items)


def _flow_item(item: FlowItem) -> str:
    # Only an edge says what moves by its icon; elsewhere `who` already tells the kind.
    parts = ", ".join(
        f"{part.icon} {code_span(part.text)}" if part.icon in _MOVED else code_span(part.text)
        for part in item.parts
    )
    text = f"- {escape_text(item.who)}{' (possible)' if item.possible else ''}: {parts}"
    if item.via:
        text += f", via {item.via}"
    if item.condition:
        text += f", {code_span(f'if: {item.condition}')}"
    return text
