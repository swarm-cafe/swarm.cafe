"""The files with the settings: `shared.yaml`, and for each project a folder with `project.yaml` and `gates/`."""

import os
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import asdict, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from swarm_cafe.home import Home, ProjectHome, write_whole
from swarm_cafe.projects.editing import edited
from swarm_cafe.settings import NAME, PROJECT, SCRIPTS, Gate, Person, Reader, Repository, Settings, Shared, Tools, Wrong
from swarm_cafe.workflow.types import GATES

if TYPE_CHECKING:
    from swarm_cafe.providers import Provider


def read_shared(text: str, providers: Mapping[str, Provider]) -> Shared:
    """What a file leaves out has its default. Raises `Wrong`, as all of these do."""
    reader = Reader(providers)
    reader.file = "shared.yaml"
    shared = reader.shared(text)
    if shared is None or reader.problems:
        raise Wrong(*reader.problems)
    return shared


def read_project(
    name: str,
    project: str,
    gates: str | None,
    shared: Shared,
    providers: Mapping[str, Provider],
    *,
    adopted: Collection[str] | None = (),
    swarm: Path | None = None,
    folders: bool = False,
) -> Settings:
    """`project`: the text of `project.yaml`. `gates`: that of `gates.yaml`, and None when there is none.

    `adopted`: the names of its repositories that are, and None for all. `swarm`: the folder of all namespaces.
    `folders`: a repository can still be in one."""
    if wrong := wrong_name(name):
        raise Wrong(wrong)
    reader = Reader(providers, swarm, folders)
    reader.file = f"{name}/gates/gates.yaml"
    found = reader.gates(gates or "", shared.slots)
    reader.file = f"{name}/project.yaml"
    settings = reader.project(name, project, shared, *found, adopted)
    if settings is None or reader.problems:
        raise Wrong(*reader.problems)
    return settings


def read_gates(file: str, text: str, slots: Mapping[str, int], swarm: Path) -> tuple[Mapping[str, Gate], Tools]:
    """A `gates.yaml`, or the `swarm.yaml` of an adopted repository, which says the same."""
    reader = Reader({}, swarm)
    reader.file = file
    found = reader.gates(text, slots)
    if reader.problems:
        raise Wrong(*reader.problems)
    return found


def wrong_name(name: str) -> str | None:
    """Why no project can have this name."""
    if NAME.fullmatch(name) and name != GATES:
        return None
    how = f"Use lowercase letters, digits and single hyphens between them, but not {GATES!r}"
    return f"{name!r} can't be the name of a project. {how}"


def shared_of(home: Home, providers: Mapping[str, Provider]) -> Shared:
    return read_shared(_text(home, home.shared) or "", providers)


def settings_of(
    home: ProjectHome,
    providers: Mapping[str, Provider],
    *,
    folders: bool = False,
    adopted: Collection[str] | None = None,
) -> Settings:
    """As the files are now. `folders`: also those of a project that is still in one, which can only be read. `adopted`:
    the names of its repositories that are. None: that isn't known here, and what needs it isn't looked at."""
    problems: list[str] = []
    try:
        shared = shared_of(home.of, providers)
    except Wrong as wrong:
        problems += wrong.problems
        shared = read_shared("", providers)  # so that what's wrong with the project is told as well
    folder = home.settings
    project = _text(home.of, folder / "project.yaml") or ""
    gates = _text(home.of, folder / "gates" / "gates.yaml")
    try:
        settings = read_project(
            home.name, project, gates, shared, providers, adopted=adopted, swarm=home.of.root, folders=folders
        )
    except Wrong as wrong:
        raise Wrong(*problems, *wrong.problems) from None
    if problems:
        raise Wrong(*problems)
    scripts = {name: _text(home.of, folder / "gates" / name) for name in SCRIPTS}
    commands = {name: replace(settings.gates[name], command=text.strip()) for name, text in scripts.items() if text}
    return replace(settings, gates={**settings.gates, **commands})


def usual_tools() -> Tools:
    """For what belongs to no project."""
    return Reader({}).gates("", {name: 1 for name in SCRIPTS})[1]


def project_text(repositories: Sequence[Repository], author: Person | None = None) -> str:
    """The file of a new project: everything else has its default, with what it means beside it."""
    begins = "repositories: []", "author: null"
    given = {"repositories": repositories_of(repositories)}
    lines = [line for line in PROJECT.splitlines(keepends=True) if not line.startswith(begins)]
    who = {"author": None if author is None else asdict(author)}
    return "".join(yaml.safe_dump(part, sort_keys=False, allow_unicode=True) for part in (given, who)) + "".join(lines)


type Way = tuple[str | int, ...]  # to a setting, such as `limits`, `coders`, or `employees`, 0, `name`


def with_value_at(text: str, path: Way, value: object) -> str:
    """The text of any of the files where this setting is another one, or one more in a list. All other lines stay, also
    with your comments. The groups that it's in come with it. Raises `CannotBeEdited`."""

    def put(wanted: Any) -> None:
        *way, last = path
        there = wanted
        for part in way:
            if isinstance(part, str) and there.get(part) is None:
                there[part] = {}
            there = there[part]
        there[slice(last, last + 1) if isinstance(last, int) else last] = [value] if isinstance(last, int) else value

    return _edited(text, put)


def without(text: str, path: Way) -> str:
    """As `with_value_at`, but this setting isn't in it any more. When it wasn't, nothing changes."""

    def take(there: Any) -> None:
        *way, last = path
        try:
            for part in way:
                there = there[part]
            del there[last]
        except KeyError, IndexError, TypeError:
            pass

    return _edited(text, take)


def _edited(text: str, how: Callable[[Any], None]) -> str:
    wanted: Any = yaml.safe_load(text) or {}
    how(wanted)
    return edited(text, wanted)


def repositories_of(repositories: Sequence[Repository]) -> list[dict[str, Any]]:
    """As the settings have them. What a repository needs is only there when somebody has said it."""
    given = [asdict(one) | {"needs": None if one.needs is None else list(one.needs)} for one in repositories]
    return [{key: value for key, value in one.items() if value is not None} for one in given]


def repository_from(given: Mapping[str, Any]) -> Repository:
    """One of what `repositories_of` gives."""
    needs = given.get("needs")
    return replace(Repository(**given), needs=None if needs is None else tuple(needs))


def write_project(home: ProjectHome, project: str, gates: str | None = None, **scripts: str) -> None:
    """`scripts`: those of `SCRIPTS`, by their names."""
    folder = home.settings / "gates"
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in scripts.items():
        write_whole(folder / name, text if text.endswith("\n") else f"{text}\n", 0o755)
    if gates is not None:
        write_whole(folder / "gates.yaml", gates, 0o644)
    write_whole(home.settings / "project.yaml", project, 0o644)  # the last one, since it makes this a project


def _text(home: Home, file: Path) -> str | None:
    try:
        return file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except UnicodeDecodeError:
        raise Wrong(f"{os.path.relpath(file, home.settings)}: the file isn't text in UTF-8") from None
