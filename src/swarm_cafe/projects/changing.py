"""Changing one setting: what the files say now, what is wrong with it, and the text with the change.

Nothing is written here. The outer loop does that (projects.py), and the pages of the website show what is here.
"""

import copy
import hashlib
from collections.abc import Callable, Collection, Iterator, Mapping
from itertools import takewhile
from pathlib import Path
from typing import Any, Literal, cast

import yaml

from swarm_cafe.home import Home
from swarm_cafe.projects.editing import CannotBeEdited
from swarm_cafe.projects.outages import LastRefused
from swarm_cafe.projects.secrets import FOUND, has_a_known_secret
from swarm_cafe.projects.settings import Way, read_shared, with_value_at, without
from swarm_cafe.projects.store import ProjectState, Refusal
from swarm_cafe.providers import Provider
from swarm_cafe.runner.commands import NAMES
from swarm_cafe.settings import GATES_YAML, PROJECT, SCRIPTS, SHARED, Problem, Reader, Settings, Wrong
from swarm_cafe.workflow.types import GATES

type FileName = Literal["shared", "project", "gates"]
type ScriptName = Literal["check", "verify", "requirements"]

USUAL: Mapping[FileName, Mapping[str, Any]] = {
    "shared": yaml.safe_load(SHARED),
    "project": yaml.safe_load(PROJECT),
    "gates": yaml.safe_load(GATES_YAML),
}
_NOTHING_CHANGES: Mapping[ProjectState, str] = {
    "importing": "it's still being imported, which writes them",
    "archived": "it's archived. Unarchive it first",
    "deleting": "it's being deleted",
}
# a file can say only a part of these, and the rest has its default. Of all others, it says everything or nothing
GROUPS = ("limits", "slots", "check", "verify", "tools")

NOT_HERE = "The file says this in a way that can't be changed here, such as with & and *. Change it in the file"


class WrongAt(Wrong):
    """What you gave for this setting can't be there."""

    def __init__(self, field: str, why: str):
        super().__init__(why)
        self.field = field


class FileChanged(Refusal):
    def __init__(self) -> None:
        super().__init__("The file was changed meanwhile. This is how it is now")


# ---- the files ------------------------------------------------------------------------------------------------------


def path_of(home: Home, project: str | None, file: FileName | ScriptName) -> Path:
    if project is None:
        return home.shared
    folder = home.settings / project
    match file:
        case "requirements":
            return home.project(project).requirements
        case "check" | "verify":
            return folder / GATES / file
        case _:
            return folder / GATES / "gates.yaml" if file == "gates" else folder / "project.yaml"


def content(file: Path) -> bytes:
    """Empty when there is none, which says the same."""
    try:
        return file.read_bytes()
    except FileNotFoundError:
        return b""


def seen(there: bytes) -> str:
    """Tells whether the file is still the one that a page has shown."""
    return hashlib.sha256(there).hexdigest()


def text_of(there: bytes) -> str:
    """Raises `Wrong`."""
    try:
        return there.decode()
    except UnicodeDecodeError:
        raise Wrong("the file isn't text in UTF-8") from None


def nothing_changes(project: str, state: ProjectState) -> str | None:
    """Why the settings of a project can't be changed now. None: they can."""
    why = _NOTHING_CHANGES.get(state)
    return None if why is None else f"The settings of {project} can't be changed, since {why}"


# ---- what they say --------------------------------------------------------------------------------------------------


def says(file: FileName, text: str) -> dict[str, Any] | None:
    """All settings of the file, with the default of what it leaves out. It can also be something wrong. None: nothing
    in it can be read."""
    usual = USUAL[file]
    if (parsed := Reader({}).parsed(text, usual)) is None:
        return None
    try:
        given = cast(dict[Any, Any], yaml.safe_load(text) or {})
    except yaml.YAMLError, ValueError:
        return None
    found = copy.deepcopy(parsed[0])
    for name in GROUPS:
        if name in usual:
            found[name] = _with_default(given.get(name), usual[name])
    if isinstance(providers := found.get("providers"), dict):
        its = cast(dict[Any, Any], providers)
        found["providers"] = {name: _with_default(one, usual["providers"].get(name, {})) for name, one in its.items()}
    return found


def _with_default(given: Any, usual: Mapping[str, Any]) -> Any:
    if given is None:
        return copy.deepcopy(dict(usual))
    if not isinstance(given, dict):
        return given
    there = cast(dict[Any, Any], given)
    # an empty group or list has its default, as the reader sees it
    left_out = {name for name, one in usual.items() if there.get(name) is None and isinstance(one, dict | list)}
    left_out |= usual.keys() - there.keys()
    return copy.deepcopy(there | {name: usual[name] for name in left_out})


def problems(
    home: Home,
    project: str | None,
    file: FileName,
    text: str,
    providers: Mapping[str, Provider],
    adopted: Collection[str] | None,
) -> tuple[list[Problem], Settings | None]:
    """All that is wrong in this file, and for `project.yaml` what it says. `adopted`: the names of its repositories
    that are. None: nobody knows it."""
    reader = Reader(providers, home.root)
    if project is None:
        reader.shared(text)
        return reader.found, None
    try:
        shared = read_shared(text_of(content(home.shared)), providers)
    except Wrong:  # which is said on its own pages
        shared = read_shared("", providers)
    if file == "gates":
        reader.gates(text, shared.slots)
        return reader.found, None
    gates = Reader(providers, home.root).gates("", shared.slots)
    settings = reader.project(project, text, shared, *gates, adopted)
    return reader.found, settings


# ---- a change -------------------------------------------------------------------------------------------------------


def name_of(path: Way) -> str:
    """As the reader names a setting."""
    return "".join(f"[{one}]" if isinstance(one, int) else f".{one}" for one in path).removeprefix(".")


def told(path: Way) -> str:
    """The same for an answer or a commit. It ends before a name that is a secret, which may be in neither."""
    return name_of(tuple(takewhile(lambda one: not has_a_known_secret(str(one)), path)))


def changed(file: FileName, text: str, path: Way, value: Any) -> str:
    """The text with this value. A group only changes what is in `value`, and None takes something away, so what has a
    default gets that. Raises `Wrong`."""
    there = says(file, text)
    if there is None:
        raise Wrong("Nothing in this file can be changed here, since it can't be read. Correct it there first")
    if not path or path[0] not in there:
        raise WrongAt(told(path), "there is no such setting")
    wanted, default = _patched(there, path, value), USUAL[file][str(path[0])]
    whole: Way = path[:2] if path[0] in GROUPS else path[:1]
    its: Any = wanted
    for part in whole:
        its = cast(dict[Any, Any], its).get(part) if isinstance(its, dict) else None
    try:
        if its is None and not (len(whole) == 1 and default is None):
            return without(text, whole)
        text = with_value_at(text, whole, its)
        for other, names in _follows(there, wanted, path):
            text = with_value_at(text, other, names)
        return text
    except CannotBeEdited:
        raise WrongAt(told(path), NOT_HERE) from None


def _follows(before: Mapping[str, Any], after: Mapping[str, Any], path: Way) -> Iterator[tuple[Way, Any]]:
    """Who gets another name, or goes, is named in other settings too: an employee in its channels, and a repository in
    what the others need and in the protected files."""
    if (names := _renamed(before, after, path)) is None:
        return
    was, now = names

    def follow(names: Any) -> Any:
        if not isinstance(names, list):
            return names
        them = (now if one == was else one for one in cast(list[Any], names))
        return [one for one in them if one is not None]

    if path[0] == "repositories":
        new = cast(list[Any], after["repositories"])
        for n, one in enumerate(new):
            needs = cast(dict[Any, Any], one).get("needs") if isinstance(one, dict) else None
            if (its := follow(needs)) != needs:
                yield ("repositories", n, "needs"), its
        if now is not None and len(new) > 1 and isinstance(globs := after["protected"], list):  # one alone isn't named
            its = [_begins_with(now, one, was) for one in cast(list[Any], globs)]
            if its != globs:
                yield ("protected",), its
    elif isinstance(channels := after["channels"], dict):
        there = {name: follow(names) for name, names in cast(dict[Any, Any], channels).items()}
        if there != channels:
            yield ("channels",), there


def _renamed(before: Mapping[str, Any], after: Mapping[str, Any], path: Way) -> tuple[str, str | None] | None:
    """The old name of an employee or a repository that has another one now, and the new one. That is None when it's
    gone."""
    if path[0] not in ("employees", "repositories") or len(path) < 2 or not isinstance(at := path[1], int):
        return None
    old, new = (cast(list[Any], one[path[0]]) for one in (before, after))
    if at >= len(old) or (was := _name(old[at])) is None or was in map(_name, new):
        return None
    return was, _name(new[at]) if len(new) == len(old) else None


def _begins_with(now: str, glob: Any, was: str) -> Any:
    return f"{now}/{glob.removeprefix(f'{was}/')}" if isinstance(glob, str) and glob.startswith(f"{was}/") else glob


def _name(one: Any) -> str | None:
    name = cast(dict[Any, Any], one).get("name") if isinstance(one, dict) else None
    return name if isinstance(name, str) else None


def _patched(there: Any, path: Way, value: Any) -> Any:
    wanted = copy.deepcopy(there)
    its = wanted
    *way, last = path
    try:
        for part in way:
            its = its[part]
        if isinstance(its, list):
            items = cast(list[Any], its)
            if not isinstance(last, int) or not 0 <= last <= len(items):
                raise LookupError
            if last == len(items):
                items.append(_merged(None, value))
            elif value is None:
                del items[last]
            else:
                items[last] = _merged(items[last], value)
        elif isinstance(its, dict):
            group = cast(dict[Any, Any], its)
            if value is None:
                group.pop(last, None)
            else:
                group[last] = _merged(group.get(last), value)
        else:
            raise LookupError
    except LookupError, TypeError:
        raise WrongAt(told(path), "there is no such setting") from None
    return wanted


def _merged(there: Any, value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    found = dict(cast(dict[Any, Any], there)) if isinstance(there, dict) else {}
    for name, one in cast(dict[Any, Any], value).items():
        if one is None:
            found.pop(name, None)
        else:
            found[name] = _merged(found.get(name), one)
    return found


def setting(
    home: Home,
    project: str | None,
    file: FileName,
    path: Way,
    value: Any,
    providers: Mapping[str, Provider],
    adopted: Collection[str] | None,
) -> Callable[[str], str]:
    """Makes the new text of the file, or raises `WrongAt`. What was wrong with it before doesn't keep you from putting
    something else right."""

    def how(text: str) -> str:
        if value is not None:  # a name that is one can be taken out
            _nothing_secret(told(path), *map(str, path), str(value))
        new, name = changed(file, text, path, value), name_of(path)
        before, was = problems(home, project, file, text, providers, adopted)
        after, now = problems(home, project, file, new, providers, _still_adopted(file, text, new, path, adopted))
        known = [one.why for one in before]
        for one in after:
            if one.why not in known or _is_in(one.place, name):
                raise WrongAt(one.place, one.why)
            known.remove(one.why)  # the places of others can be different ones now
        if now is not None and (gone := set(now.missing_roles()) - set((was or now).missing_roles())):
            them = " and no ".join(NAMES[role] for role in sorted(gone))
            raise WrongAt(name, f"Then there would be no {them} any more, and no epic would get to its end")
        return new

    return how


def _still_adopted(
    file: FileName, text: str, new: str, path: Way, adopted: Collection[str] | None
) -> Collection[str] | None:
    """With the new name of a repository that has got one."""
    before, after = says(file, text), says(file, new)
    if adopted is None or path[0] != "repositories" or before is None or after is None:
        return adopted
    was, now = _renamed(before, after, path) or (None, None)
    return adopted if now is None or was not in adopted else {*adopted, now}


def script(name: ScriptName, new: str) -> Callable[[str], str]:
    def how(_: str) -> str:
        _nothing_secret(name, new)
        if name in SCRIPTS and not new.strip():
            raise WrongAt(name, "Say what it runs. An empty one would let everything pass")
        return new if not new or new.endswith("\n") else f"{new}\n"

    return how


def _nothing_secret(name: str, *given: str) -> None:
    """The settings can have a backup, and agents read the scripts."""
    if any(map(has_a_known_secret, given)):
        raise WrongAt(name, FOUND)


def _is_in(place: str, name: str) -> bool:
    return place == name or place.startswith((f"{name}.", f"{name}["))


# ---- what the running swarm knows -----------------------------------------------------------------------------------


class InUse:
    """What the running swarm has read of its settings when it, or a project, started, and which sign-ins are refused
    now. Any thread uses it."""

    def __init__(self, providers: Mapping[str, Provider]):
        self.providers = providers
        self.refused: tuple[LastRefused, ...] = ()  # only replaced as a whole, by the outer loop
        self._read: dict[tuple[str | None, FileName], str] = {}

    def reads(self, home: Home, project: str | None) -> None:
        """From now on it works with what the files say now."""
        files: tuple[FileName, ...] = ("shared",) if project is None else ("project", "gates")
        for file in files:
            self._read[project, file] = content(path_of(home, project, file)).decode(errors="replace")

    def said(self, project: str | None, file: FileName) -> dict[str, Any] | None:
        """All settings of the file, as it works with them. None: it hasn't read it, or couldn't."""
        used = self._read.get((project, file))
        return None if used is None else says(file, used)

    def later(self, project: str | None, file: FileName, now: Mapping[str, Any], used: str | None = None) -> list[str]:
        """The names of the settings that only count from the next start. `now`: what `says` gives. `used`: the text
        that is in use, when somebody knows it better."""
        was = self.said(project, file) if used is None else says(file, used)
        return [] if was is None else sorted(set(_different(was, now, ())))


def _different(was: Any, now: Any, path: Way) -> list[str]:
    if isinstance(was, dict) and isinstance(now, dict):
        its, others = cast(dict[Any, Any], was), cast(dict[Any, Any], now)
        found = [name for key in its.keys() & others.keys() for name in _different(its[key], others[key], (*path, key))]
        found += [name_of((*path, key)) for key in others.keys() - its.keys()]
        return [*found, *([name_of(path)] if its.keys() - others.keys() else [])]  # and what is gone has no name now
    if isinstance(was, list) and isinstance(now, list) and _has_groups(cast(list[Any], was), cast(list[Any], now)):
        items, them = cast(list[Any], was), cast(list[Any], now)
        found = [
            name
            for at, (one, other) in enumerate(zip(items, them, strict=False))
            for name in _different(one, other, (*path, at))
        ]
        found += [name_of((*path, at)) for at in range(len(items), len(them))]
        return [*found, *([name_of(path)] if len(items) > len(them) else [])]
    return [] if was == now else [name_of(path)]


def _has_groups(*lists: list[Any]) -> bool:
    return any(isinstance(one, dict) for those in lists for one in those)
