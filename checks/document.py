"""Reads the ticket workflow, docs/implementation/workflow.md, and refuses one with gaps or contradictions."""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, get_args

Level = Literal["epic", "story", "task"]
Kind = Literal["fixed", "code", "llm"]

FINAL = {"done", "cancelled"}
SHARED = "Shared transitions"
SEVERAL = "what somebody else does to its merge request"  # the transitions that leave several states
BACK = "the state the ticket came from"

_ASSUMPTION = r"`([A-Z][a-z]+[A-Z]\w+)`"
_DECLARED = re.compile(rf"((?:{_ASSUMPTION}(?:, )?)+)( \(code\))?$")
_PARTS = {
    "applies when": "applies_when",
    "doesn't apply when": "not_when",
    "example, applies": "example_applies",
    "example, doesn't apply": "example_not",
}


class DocumentError(Exception):
    """Something in the ticket workflow is missing or contradicts something else."""


@dataclass(frozen=True)
class DocDefinition:
    """What a model reads to decide an LLM transition."""

    applies_when: str
    not_when: str
    example_applies: str
    example_not: str


@dataclass(frozen=True)
class DocTransition:
    name: str
    source: str
    target: str | None  # None: the state the ticket came from
    kind: Kind
    applies_when: str
    definition: DocDefinition | None


@dataclass(frozen=True)
class DocState:
    meaning: str  # the first paragraph
    assumptions: list[str]


@dataclass(frozen=True)
class DocMachine:
    states: dict[str, DocState]
    transitions: dict[tuple[str, str], DocTransition]  # by the state it leaves and its name
    priorities: dict[str, list[tuple[str, str]]]  # by state: the higher one, the lower one


@dataclass(frozen=True)
class Document:
    machines: dict[Level, DocMachine]
    assumptions: dict[str, bool]  # True: marked "(code)"


@dataclass(frozen=True)
class _Section:
    title: str
    lines: list[str] = field(default_factory=list[str])

    def blocks(self) -> Iterator[str]:
        """Its paragraphs and list items, each on one line. Tables and diagrams are left out."""
        block: list[str] = []
        fenced = False
        for line in [*self.lines, ""]:
            if line.startswith("```"):
                fenced = not fenced
            elif fenced or line.startswith("|"):
                continue
            if block and (not line.strip() or line.startswith(("- ", "```"))):
                yield " ".join(block)
                block = []
            if line.strip() and not line.startswith("```"):
                block.append(line.strip())

    def rows(self) -> Iterator[list[str]]:
        """The rows of its tables, without the headings."""
        table = [line for line in self.lines if line.startswith("|")]
        for line in table[2:]:
            yield [cell.strip() for cell in line.strip().strip("|").split("|")]


def read(path: Path) -> Document:
    sections = _sections(path.read_text())
    assumptions = _assumptions(sections)
    levels: tuple[Level, ...] = get_args(Level)
    return Document({level: _machine(level, sections) for level in levels}, assumptions)


def _sections(text: str) -> dict[str, _Section]:
    sections = {"": _Section("")}
    current = sections[""]
    for line in text.splitlines():
        heading = re.match(r"#+ (.*)", line)
        if heading is None:
            current.lines.append(line)
            continue
        if heading[1] in sections:
            raise DocumentError(f"there are two sections called {heading[1]}")
        current = sections[heading[1]] = _Section(heading[1])
    return sections


def _assumptions(sections: dict[str, _Section]) -> dict[str, bool]:
    found: dict[str, bool] = {}
    for section in sections.values():
        for name, by_code in _declared(section):
            if found.setdefault(name, by_code) != by_code:
                raise DocumentError(f"`{name}` is marked (code) in one place and not in another")
    for section in sections.values():
        for name in re.findall(_ASSUMPTION, "\n".join(section.lines)):
            if name not in found:
                raise DocumentError(f"`{name}` is used in {section.title}, but nothing says what it means")
    return found


def _declared(section: _Section) -> Iterator[tuple[str, bool]]:
    """The assumptions at the end of its list items."""
    for block in section.blocks():
        declared = _DECLARED.search(block) if block.startswith("- ") else None
        if declared:
            for name in re.findall(_ASSUMPTION, declared[1]):
                yield name, declared[3] is not None


def _machine(level: Level, sections: dict[str, _Section]) -> DocMachine:
    title = level.capitalize()
    states = {
        name.removeprefix(f"{title}: "): section
        for name, section in sections.items()
        if re.fullmatch(rf"{title}: [a-z_]+", name)
    }
    meanings: dict[str, str] = {}
    for state, section in states.items():
        others = ("- ", "Priority: ", "Always true here", "Leaves behind")
        meaning = next((block for block in section.blocks() if not block.startswith(others)), None)
        if meaning is None:
            raise DocumentError(f"{level}: nothing says what {state} is for")
        meanings[state] = meaning
    definitions = _definitions(title, sections)
    own = [_own(level, state, row, definitions) for state, section in states.items() for row in section.rows()]
    _same_as_the_diagram(level, own, sections.get(title), set(states))
    several = [title for title in (f"{title}: {SEVERAL}", SHARED) if title == SHARED or title in sections]
    shared = [
        t
        for title in several
        for row in _section(sections, title).rows()
        for t in _shared(title, level, row, set(states), definitions)
    ]
    transitions: dict[tuple[str, str], DocTransition] = {}
    for transition in own + shared:
        key = (transition.source, transition.name)
        if key in transitions:
            raise DocumentError(f"{level} {transition.source}: `{transition.name}` is defined twice")
        transitions[key] = transition
    for name in definitions:
        if not any(t.name == name and t.kind == "llm" for t in transitions.values()):
            raise DocumentError(f"{level}: `{name}` has a definition for a model, but is no llm transition")
    priorities: dict[str, list[tuple[str, str]]] = {}
    for state, section in states.items():
        names = [name for source, name in transitions if source == state]
        pairs = _priorities(section, f"{level} {state}", names, names)
        for where in several:  # what was said before wins over "everything else"
            everywhere = [row[0].strip("`") for row in sections[where].rows()]
            more = _priorities(sections[where], where, everywhere, names)
            pairs += [(a, b) for a, b in more if (b, a) not in pairs or b in everywhere]
        priorities[state] = list(dict.fromkeys(pairs))
    return DocMachine(
        {
            state: DocState(meanings[state], [name for name, _ in _declared(section)])
            for state, section in states.items()
        },
        transitions,
        priorities,
    )


def _section(sections: dict[str, _Section], title: str) -> _Section:
    if title not in sections:
        raise DocumentError(f"the section {title} is missing")
    return sections[title]


def _own(level: Level, state: str, row: list[str], definitions: dict[str, DocDefinition]) -> DocTransition:
    if len(row) != 4:
        raise DocumentError(f"{level} {state}: a transition needs a name, a target, a type and when it applies: {row}")
    name, target, kind, applies_when = row
    return _transition(level, name, state, target, kind, applies_when, definitions)


def _shared(
    where: str, level: Level, row: list[str], states: set[str], definitions: dict[str, DocDefinition]
) -> Iterator[DocTransition]:
    if len(row) != 5:
        raise DocumentError(f"{where}: a transition needs a name, from, to, a type and when it applies: {row}")
    name, source, to, kind, applies_when = row
    sources = {
        "every state but Done and Cancelled": states - FINAL,
        "every working state but Release": states - FINAL - {"blocked", "release"},
        "every working state but a task's Release": states
        - FINAL
        - {"blocked"}
        - ({"release"} if level == "task" else set()),
        "every state from In Progress to Release, and Blocked after that": states - FINAL - {"backlog", "ready"},
        "ci, and Blocked after that": {"ci", "blocked"},
        "blocked": {"blocked"},
    }
    if source not in sources:
        raise DocumentError(f"{where}: {name} comes from {source}, and it's not known which states that are")
    target = None if to == BACK else to
    if target is not None and target not in states:
        raise DocumentError(f"{where}: {name} leads to {to}, which is no state of a {level}")
    for state in sorted(sources[source]):
        yield _transition(level, name, state, target, kind, applies_when, definitions)


def _transition(
    level: Level,
    name: str,
    source: str,
    target: str | None,
    kind: str,
    applies_when: str,
    definitions: dict[str, DocDefinition],
) -> DocTransition:
    where = f"{level} {source}: {name}"
    if not re.fullmatch(r"`[a-z-]+`", name):
        raise DocumentError(f"{where} is no name of a transition")
    if not applies_when:
        raise DocumentError(f"{where} doesn't say when it applies")
    name = name.strip("`")
    if kind == "llm":
        if name not in definitions:
            raise DocumentError(f"{where} has no definition for the model that decides it")
        return DocTransition(name, source, target, "llm", applies_when, definitions[name])
    if kind == "fixed" or kind == "code":
        return DocTransition(name, source, target, kind, applies_when, None)
    raise DocumentError(f"{where} has the type {kind}, which doesn't exist")


def _definitions(title: str, sections: dict[str, _Section]) -> dict[str, DocDefinition]:
    found: dict[str, DocDefinition] = {}
    for name, section in sections.items():
        if re.match(rf"{title}: `|How `\S+` decides$", name):
            found |= dict.fromkeys(re.findall(r"`([^`]+)`", name), _definition(section))
    return found


def _definition(section: _Section) -> DocDefinition:
    parts: dict[str, str] = {}
    for block in section.blocks():
        part = re.match(r"- \*\*(.+?):?\*\* (.+)", block)
        if part and part[1].lower() in _PARTS:
            parts[_PARTS[part[1].lower()]] = part[2]
    for label, part in _PARTS.items():
        if part not in parts:
            raise DocumentError(f'the definition of {section.title} has no line "{label}"')
    return DocDefinition(**parts)


def _same_as_the_diagram(
    level: Level, transitions: list[DocTransition], section: _Section | None, states: set[str]
) -> None:
    if section is None:
        raise DocumentError(f"the section of the {level} is missing")
    drawn: set[tuple[str, str, str]] = set()
    for line in section.lines:
        arrow = re.fullmatch(r"\s+(\S+) --> (\S+)(?: : (.+))?", line)
        if arrow and arrow[3]:
            drawn |= {(arrow[1], arrow[2], name.strip()) for name in arrow[3].split(",")}
    written = {(t.source, str(t.target), t.name) for t in transitions}
    for source, target, name in sorted(drawn ^ written):
        there, missing = ("diagram", "table") if (source, target, name) in drawn else ("table", "diagram")
        raise DocumentError(f"{level} {source}: `{name}` to {target} is in the {there}, but not in the {missing}")
    for state in {state for source, target, _ in drawn for state in (source, target)} - states:
        raise DocumentError(f"{level}: {state} is in the diagram, but has no section")


def _priorities(section: _Section, where: str, known: list[str], here: list[str]) -> list[tuple[str, str]]:
    """The pairs of lines like "Priority: `a` before `b` and `c` before everything else", for the transitions `here`."""
    pairs: list[tuple[str, str]] = []
    for block in section.blocks():
        text = block.removeprefix("- ")
        if not text.startswith("Priority: "):
            continue
        rule = re.split(r"[,.]", text.removeprefix("Priority: "), maxsplit=1)[0]
        steps: list[list[str]] = []
        for step in rule.split(" before "):
            named = re.findall(r"`([^`]+)`", step)
            for name in named:
                if name not in known:
                    raise DocumentError(f"{where}: `{name}` has a priority, but doesn't leave this state")
            if step == "everything else":
                named = [name for name in here if all(name not in higher for higher in steps)]
            elif not named:
                raise DocumentError(f"{where}: this priority can't be read: {rule}")
            steps.append(named)
        for index, higher in enumerate(steps):
            lower = [name for step in steps[index + 1 :] for name in step]
            pairs += [(a, b) for a in higher for b in lower if a in here and b in here]
    return pairs
