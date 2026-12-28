"""Typed data handed to the templates; templates only present what these hold."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TypeAlias

from markupsafe import Markup


class SectionKind(StrEnum):
    """What a page section holds; the value is the name of its template."""

    USAGE = "usage"
    GRAPH = "graph"
    JOBS = "jobs"
    INPUTS = "inputs"
    OUTPUTS = "outputs"
    REQUIREMENTS = "requirements"
    SECRETS = "secrets"
    PERMISSIONS = "permissions"
    REFS = "refs"
    STEPS = "steps"
    ENTRY_POINT = "entrypoint"


class InputsMode(StrEnum):
    """How the inputs of a page are presented."""

    SINGLE = "single"
    TABLE = "table"
    FILTERED = "filtered"


class LegendKind(StrEnum):
    """The sample drawn for an entry of the graph legend."""

    SWATCH = "swatch"
    MARK = "mark"
    LINE = "line"
    HANDOFF = "hmark"


class LineStyle(StrEnum):
    """How a line of the graph, and its legend sample, is drawn."""

    SOLID = "solid"
    DASHED = "dashed"
    DOTTED = "dotted"


class TerminalSide(StrEnum):
    """Which end of the graph a terminal sits at."""

    IN = "in"
    OUT = "out"


class FactKind(StrEnum):
    """How the value of a job fact is shown."""

    TEXT = "text"
    RUNNER = "runner"
    EXPRESSION = "expr"
    PAIRS = "pairs"


@dataclass(frozen=True)
class Link:
    """A text with a target."""

    text: str
    href: str
    external: bool = False


@dataclass(frozen=True)
class TocItem:
    """An entry of the "On this page" outline."""

    id: str
    title: str
    count: int | None = None


@dataclass(frozen=True)
class SidebarItem:
    """A link in the sidebar tree; `title` is the full name, for a label cut by the width."""

    name: str
    label: str
    title: str
    href: str
    current: bool = False
    deprecated: bool = False


@dataclass(frozen=True)
class SidebarFolder:
    """A folder of actions in the sidebar tree."""

    id: str
    label: str
    open: bool
    items: tuple[SidebarItem, ...]


@dataclass(frozen=True)
class SidebarGroup:
    """A titled list of workflows in the sidebar."""

    title: str
    items: tuple[SidebarItem, ...]


@dataclass(frozen=True)
class Sidebar:
    """The navigation column."""

    site_name: str
    home_href: str
    version: str | None
    with_filter: bool
    folders: tuple[SidebarFolder, ...]
    root_actions: tuple[SidebarItem, ...]
    action_count: int
    workflow_groups: tuple[SidebarGroup, ...]


@dataclass(frozen=True)
class CodeBlock:
    """A highlighted snippet with a copy button; `hidden_count` optional inputs start collapsed."""

    id: str
    title: str
    html: Markup
    text: str
    """The snippet as plain text, folded lines included."""
    hidden_count: int = 0


@dataclass(frozen=True)
class ParamRow:
    """One input, output or secret."""

    id: str
    name: str
    required: bool = False
    type: str | None = None
    default: str | None = None
    value: str | None = None
    description: Markup | None = None
    deprecation: Markup | None = None


@dataclass(frozen=True)
class InputsTable:
    """Up to 15 inputs in a plain table."""

    typed: bool
    required: tuple[ParamRow, ...]
    optional: tuple[ParamRow, ...]
    mode: InputsMode = InputsMode.TABLE


@dataclass(frozen=True)
class InputsSingle:
    """A lone input, shown as a definition."""

    row: ParamRow
    mode: InputsMode = InputsMode.SINGLE


@dataclass(frozen=True)
class InputGroup:
    """Inputs that share a name prefix."""

    id: str
    label: str
    rows: tuple[ParamRow, ...]


@dataclass(frozen=True)
class InputsFiltered:
    """A long list of inputs with a name filter, optional type filter and prefix groups."""

    id: str
    typed: bool
    total: int
    groups: tuple[InputGroup, ...]
    types: tuple[tuple[str, int], ...]
    mode: InputsMode = InputsMode.FILTERED


@dataclass(frozen=True)
class OutputsBody:
    """Outputs of an action or workflow."""

    rows: tuple[ParamRow, ...]


@dataclass(frozen=True)
class RequirementItem:
    """One variable or permission the caller of an action provides."""

    id: str
    name: str
    label: str
    """What kind of thing it is, in words."""


@dataclass(frozen=True)
class RequirementGroup:
    """The requirements one sentence states, with that sentence."""

    items: tuple[RequirementItem, ...]
    description: Markup


@dataclass(frozen=True)
class RequirementsBody:
    """What the caller of an action provides besides inputs."""

    groups: tuple[RequirementGroup, ...]


@dataclass(frozen=True)
class SecretsBody:
    """Secrets of a reusable workflow."""

    rows: tuple[ParamRow, ...]


@dataclass(frozen=True)
class PermissionsBody:
    """Permission tags, as `scope: level`."""

    workflow: tuple[str, ...]
    caller: tuple[str, ...]


@dataclass(frozen=True)
class RefRow:
    """A link to another page with the kind of page it is."""

    kind: str
    name: str
    href: str


@dataclass(frozen=True)
class RefList:
    """Used by, or See also."""

    rows: tuple[RefRow, ...]


@dataclass(frozen=True)
class StepRef:
    """The target of a step: plain text, or a link (internal or external)."""

    text: str
    href: str | None = None
    external: bool = False


@dataclass(frozen=True)
class StepSub:
    """A secondary line of a step."""

    text: str
    ref: StepRef | None = None


@dataclass(frozen=True)
class StepRow:
    """A step of a composite action."""

    index: int
    kind: str
    main: StepRef
    subs: tuple[StepSub, ...]
    where: str
    where_external: bool = False


@dataclass(frozen=True)
class StepsBody:
    """Steps of a composite action."""

    rows: tuple[StepRow, ...]


@dataclass(frozen=True)
class EntryPointBody:
    """Entry point of a docker or node action: label and value pairs."""

    rows: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class UsageBody:
    """One or more snippets."""

    blocks: tuple[CodeBlock, ...]


SectionBody: TypeAlias = (
    "InputsSingle | InputsTable | InputsFiltered | OutputsBody | RequirementsBody | SecretsBody"
    " | PermissionsBody"
    " | RefList | StepsBody | EntryPointBody | UsageBody | GraphBody | JobsBody"
)


@dataclass(frozen=True)
class Section:
    """A titled section of a page; `kind` picks the template of its body."""

    id: str
    title: str
    kind: SectionKind
    body: SectionBody
    count: int | None = None
    note: str | None = None
    wide: bool = False

    @property
    def toc(self) -> TocItem:
        """Its entry in the outline."""
        return TocItem(self.id, self.title, self.count)


@dataclass(frozen=True)
class RunnerIcon:
    """An operating system icon with the labels that use it."""

    os: str
    label: str
    title: str


@dataclass(frozen=True)
class MetaItem:
    """An entry of the header's metadata list; one of text, link or runners is set."""

    label: str
    text: str | None = None
    link: Link | None = None
    runners: tuple[RunnerIcon, ...] = ()


@dataclass(frozen=True)
class Header:
    """Title block of an action or workflow page."""

    eyebrow: str
    title: str
    prefix: str = ""
    deprecated: bool = False
    abstract: Markup | None = None
    meta: tuple[MetaItem, ...] = ()


@dataclass(frozen=True)
class Banner:
    """Notice on a deprecated action: a link to its replacement, or the message alone."""

    target: str | None = None
    href: str | None = None
    message: Markup | None = None


@dataclass(frozen=True)
class DocPage:
    """An action or a workflow page."""

    title: str
    header: Header
    sections: tuple[Section, ...]
    banner: Banner | None = None

    @property
    def toc(self) -> tuple[TocItem, ...]:
        """The outline of the page."""
        return tuple(section.toc for section in self.sections)


@dataclass(frozen=True)
class CatalogMark:
    """A tag on a catalog row."""

    text: str
    deprecated_target: str | None = None
    mono: bool = True


@dataclass(frozen=True)
class CatalogRow:
    """A row of the catalog."""

    href: str
    key: str
    prefix: str
    short: str
    description: str
    inputs: str
    marks: tuple[CatalogMark, ...]
    deprecated: bool = False


@dataclass(frozen=True)
class CatalogGroup:
    """Rows listed under one heading; `label` is empty for a list without a heading."""

    label: str
    rows: tuple[CatalogRow, ...]


@dataclass(frozen=True)
class CatalogSection:
    """Actions, or workflows."""

    id: str
    title: str
    groups: tuple[CatalogGroup, ...]
    count: int


@dataclass(frozen=True)
class CatalogPage:
    """The catalog."""

    title: str
    summary: str
    sections: tuple[CatalogSection, ...]
    item_count: int = 0


@dataclass(frozen=True)
class Runner:
    """What a job runs on, as shown in a card."""

    label: str
    title: str
    icon: str | None
    href: str | None = None
    noun: str = ""


@dataclass(frozen=True)
class JobMark:
    """A small tag on a job card."""

    text: str
    title: str | None = None
    axes: bool = False


@dataclass(frozen=True)
class JobStep:
    """A step listed inside an opened card."""

    index: int
    label: str
    href: str | None
    sub: str | None
    kind: str | None
    condition: str | None
    condition_id: str | None


@dataclass(frozen=True)
class FlowPart:
    """An icon with the name of a file, value or handoff."""

    icon: str
    text: str
    mono: bool = True


@dataclass(frozen=True)
class FlowItem:
    """A line of the phone view of a card: where it comes from or goes to, and what moves."""

    who: str
    parts: tuple[FlowPart, ...]
    via: Markup | None = None
    condition: str | None = None
    possible: bool = False


@dataclass(frozen=True)
class FlowLists:
    """What a card receives and what it passes on."""

    receives: tuple[FlowItem, ...]
    passes_on: tuple[FlowItem, ...]


@dataclass(frozen=True)
class JobCard:
    """A job of the graph."""

    id: str
    column: int
    needs: tuple[str, ...]
    drawn_needs: tuple[str, ...]
    indirect_needs: tuple[str, ...]
    os_class: str
    runner: Runner | None
    marks: tuple[JobMark, ...]
    steps: tuple[JobStep, ...] = ()
    calls: Link | None = None
    open: bool = False
    steps_id: str = ""
    step_count: str = ""
    flow: FlowLists | None = None

    @property
    def is_call(self) -> bool:
        """Whether the job calls a reusable workflow instead of running steps."""
        return self.os_class == "call"

    @property
    def needs_text(self) -> str:
        """Dependencies as listed on the card."""
        return ", ".join(self.needs)


@dataclass(frozen=True)
class Terminal:
    """A dashed entry or exit of the graph."""

    side: TerminalSide
    index: int
    job: str
    kind_label: str
    icon: str
    name: str
    possible: str = ""
    """What the file may do when it is only a possibility, such as "may be kept in the run"."""


@dataclass(frozen=True)
class LegendItem:
    """An entry of the graph legend."""

    kind: LegendKind
    label: str
    icon: str | None = None
    os_class: str | None = None
    line: LineStyle = LineStyle.SOLID
    mark: str | None = None


@dataclass(frozen=True)
class GraphColumn:
    """A column of the graph: the cards of a depth, or the terminals at one side."""

    cards: tuple[JobCard, ...] = ()
    terminals: tuple[Terminal, ...] = ()


@dataclass(frozen=True)
class GraphBody:
    """The job graph of a workflow."""

    legend: tuple[LegendItem, ...]
    columns: tuple[GraphColumn, ...]
    columns_css: str
    job_width: int
    pad_top: int
    pad_bottom: int
    expand_all: bool
    caption: Markup
    geometry: str
    order_label: str
    data_json: Markup


@dataclass(frozen=True)
class JobFact:
    """A labelled fact of the Jobs section: `text`, `runner`, `expr` or `pairs`."""

    label: str
    kind: FactKind = FactKind.TEXT
    text: str = ""
    runner: Runner | None = None
    pairs: tuple[tuple[str, str], ...] = ()
    wide: bool = False


@dataclass(frozen=True)
class JobInfo:
    """What the graph does not show about one job."""

    id: str
    anchor: str
    facts: tuple[JobFact, ...]


@dataclass(frozen=True)
class JobsBody:
    """The Jobs section."""

    jobs: tuple[JobInfo, ...]


@dataclass(frozen=True)
class LlmsLinks:
    """Links of a page to the Markdown files of the site."""

    index: str
    full: str
    page: str


@dataclass
class PageShell:
    """Everything around the body of a page, shared by all page types."""

    title: str
    stylesheets: list[str] = field(default_factory=list)
    script: str = ""
    icon: str = ""
    sidebar: Sidebar | None = None
    embed: bool = False
    llms: LlmsLinks | None = None
    layout: str = "base.html"
