"""What you can do on the website, a function for each. The outer loop does it, since only its thread may. Whatever has
to ask a remote does that in the thread of its request, so the loop never waits for one."""

import re
from collections.abc import Callable, Mapping
from dataclasses import asdict, fields, is_dataclass
from types import NoneType, UnionType
from typing import Any, Literal, Union, cast, get_args, get_origin, get_type_hints

from swarm_cafe.chat.chat import Place, Post, React, Seen
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.projects.adding import Asked
from swarm_cafe.projects.changing import WrongAt
from swarm_cafe.projects.commands import Yours
from swarm_cafe.projects.projects import Projects
from swarm_cafe.repo.git import Stopped
from swarm_cafe.runner.desk import Desk, NobodyThere
from swarm_cafe.settings import Wrong
from swarm_cafe.website.data import (
    AccountGiven,
    Added,
    AddGiven,
    AddRepositoryGiven,
    AdoptGiven,
    AnswerGiven,
    BackupGiven,
    BranchesFound,
    BranchesGiven,
    DeleteGiven,
    PlaceGiven,
    PostGiven,
    ProjectGiven,
    ReactGiven,
    RepositoryGiven,
    Saved,
    ScriptGiven,
    SeenGiven,
    SetGiven,
    SettingValue,
    SignInCodeGiven,
    SignInGiven,
)
from swarm_cafe.website.signing_in import SigningIn

PATIENCE = 10.0  # seconds until a request is refused that the loop hasn't begun with
_ID = re.compile(r"[0-9a-f-]{32,36}")  # as browsers make them. It can become a part of a file's name
_LARGEST = 2**63  # SQLite has no number from here on
_DEEPEST = 6  # no setting has more groups and lists in each other


class WrongField(WrongAt):
    """What the page sent isn't what it has to be there."""

    def __init__(self, field: str, why: str):
        super().__init__(field, f"{field}: {why}")


def write(
    projects: Desk[Projects], signing_in: SigningIn | None, what: str, given: Mapping[str, Any]
) -> Mapping[str, Any]:
    """Gives back the answer once it's saved. `signing_in`: None for a website on which nobody can. Raises
    `Refusal`, `NotAllowed`, `Wrong`, or `NobodyThere`."""
    if what in _OF_ACCOUNTS:
        if signing_in is None:
            raise NobodyThere
        _OF_ACCOUNTS[what](signing_in, given)
        return {}
    if what not in _WRITES:
        raise Wrong(f"The website can't do {what!r}")
    return _WRITES[what](projects, given)


def _post(projects: Desk[Projects], given: Mapping[str, Any]) -> Mapping[str, Any]:
    """`message`: its number. None: it waits until the project runs."""
    there = taken(PostGiven, given)
    post = Post(_id(there.id), HUMAN, _place(there.place), there.text, replaces=there.replaces)
    return {"message": projects.ask(lambda loop: loop.write(there.project, post), PATIENCE)}


def _react(projects: Desk[Projects], given: Mapping[str, Any]) -> Mapping[str, Any]:
    there = taken(ReactGiven, given)
    react = React(_id(there.id), HUMAN, there.message, there.emoji)
    projects.ask(lambda loop: loop.write(there.project, react), PATIENCE)
    return {}


def _seen(projects: Desk[Projects], given: Mapping[str, Any]) -> Mapping[str, Any]:
    there = taken(SeenGiven, given)
    seen = Seen(_id(there.id), _place(there.place), there.until)
    projects.ask(lambda loop: loop.write(there.project, seen), PATIENCE)
    return {}


def _branches(projects: Desk[Projects], given: Mapping[str, Any]) -> Mapping[str, Any]:
    there = taken(BranchesGiven, given)
    found = _yours(projects, lambda yours: yours.branches(_address(there.address)))
    return asdict(BranchesFound(found.names, found.usual))


def _add(projects: Desk[Projects], given: Mapping[str, Any]) -> Mapping[str, Any]:
    there = taken(AddGiven, given)
    asked = _asked(there.repositories)
    project, _ = _yours(projects, lambda yours: yours.add(asked, there.name))
    return asdict(Added(project))


def _answer_import(projects: Desk[Projects], given: Mapping[str, Any]) -> Mapping[str, Any]:
    there = taken(AnswerGiven, given)
    projects.ask(lambda loop: loop.answer_import(there.project, there.text), PATIENCE)
    return {}


# ---- the settings ---------------------------------------------------------------------------------------------------


def _set(projects: Desk[Projects], given: Mapping[str, Any]) -> Mapping[str, Any]:
    there = taken(SetGiven, given)
    if (there.file == "shared") != (there.project is None):
        raise WrongField("project", "only the shared settings are for no project")
    if there.file == "shared" and there.path[:1] == ("backup",):
        raise WrongField("path", "a backup is named with `backup`, which tries it")
    its = there.project, there.file, there.path, there.value, there.seen
    return asdict(Saved(projects.ask(lambda loop: loop.change(*its), PATIENCE)))


def _script(projects: Desk[Projects], given: Mapping[str, Any]) -> Mapping[str, Any]:
    there = taken(ScriptGiven, given)
    its = there.project, there.name, there.text, there.seen
    return asdict(Saved(projects.ask(lambda loop: loop.change_script(*its), PATIENCE)))


def _archive(projects: Desk[Projects], given: Mapping[str, Any]) -> Mapping[str, Any]:
    there = taken(ProjectGiven, given)
    _yours(projects, lambda yours: yours.archive(there.project))
    return {}


def _unarchive(projects: Desk[Projects], given: Mapping[str, Any]) -> Mapping[str, Any]:
    there = taken(ProjectGiven, given)
    _yours(projects, lambda yours: yours.unarchive(there.project))
    return {}


def _delete(projects: Desk[Projects], given: Mapping[str, Any]) -> Mapping[str, Any]:
    there = taken(DeleteGiven, given)
    _yours(projects, lambda yours: yours.delete(there.project, there.typed))
    return {}


def _backup(projects: Desk[Projects], given: Mapping[str, Any]) -> Mapping[str, Any]:
    address = taken(BackupGiven, given).address
    if address is None:
        projects.ask(lambda loop: loop.back_up_nowhere(), PATIENCE)
    else:
        _yours(projects, lambda yours: yours.back_up(_address(address)))
    return {}


def _add_repository(projects: Desk[Projects], given: Mapping[str, Any]) -> Mapping[str, Any]:
    there = taken(AddRepositoryGiven, given)
    asked = _asked(there.repositories)
    _yours(projects, lambda yours: yours.add_repository(there.project, asked))
    return asdict(Added(there.project))


def _adopt(projects: Desk[Projects], given: Mapping[str, Any]) -> Mapping[str, Any]:
    there = taken(AdoptGiven, given)
    _yours(projects, lambda yours: yours.adopt(there.project, there.repository))
    return {}


# ---- the accounts ---------------------------------------------------------------------------------------------------


def _sign_in(signing_in: SigningIn, given: Mapping[str, Any]) -> None:
    there = taken(SignInGiven, given)
    signing_in.begin(there.name, there.way, there.repository)


def _sign_in_code(signing_in: SigningIn, given: Mapping[str, Any]) -> None:
    there = taken(SignInCodeGiven, given)
    signing_in.code(there.name, there.code)


def _cancel_sign_in(signing_in: SigningIn, given: Mapping[str, Any]) -> None:
    signing_in.cancel(taken(AccountGiven, given).name)


def _sign_out(signing_in: SigningIn, given: Mapping[str, Any]) -> None:
    signing_in.sign_out(taken(AccountGiven, given).name)


# they have threads of their own, so the loop isn't asked
_OF_ACCOUNTS: Mapping[str, Callable[[SigningIn, Mapping[str, Any]], None]] = {
    "sign_in": _sign_in,
    "sign_in_code": _sign_in_code,
    "cancel_sign_in": _cancel_sign_in,
    "sign_out": _sign_out,
}
_WRITES: Mapping[str, Callable[[Desk[Projects], Mapping[str, Any]], Mapping[str, Any]]] = {
    "post": _post,
    "react": _react,
    "seen": _seen,
    "branches": _branches,
    "add": _add,
    "answer_import": _answer_import,
    "set": _set,
    "script": _script,
    "archive": _archive,
    "unarchive": _unarchive,
    "delete": _delete,
    "backup": _backup,
    "add_repository": _add_repository,
    "adopt": _adopt,
}


def _yours[T](projects: Desk[Projects], does: Callable[[Yours], T]) -> T:
    """In this thread, and only as long as the swarm runs."""
    yours = projects.ask(lambda loop: loop.yours(projects.closed), PATIENCE)
    try:
        return does(yours)
    except Stopped:
        raise NobodyThere from None


def _asked(given: tuple[RepositoryGiven, ...]) -> list[Asked]:
    if not given:
        raise WrongField("repositories", "give at least one")
    return [Asked(_address(one.address), one.branch) for one in given]


def _address(given: str) -> str:
    """As people write it, GitHub's often has nothing before its name."""
    address = given.strip()
    return f"https://{address}" if address.lower().startswith("github.com/") else address


def _place(given: PlaceGiven) -> Place:
    return Place(given.channel, given.thread, given.ticket)


def _id(given: str) -> str:
    if not _ID.fullmatch(given):
        raise WrongField("id", "it has to be a UUID")
    return given


# ---- from JSON ------------------------------------------------------------------------------------------------------


def taken[T](kind: type[T], given: Mapping[str, Any], within: str = "") -> T:
    """As this dataclass of data.py. What can be None may be left out. Raises `WrongField`."""
    assert is_dataclass(kind)
    hints = get_type_hints(kind)
    for name in given:
        if name not in hints:
            raise WrongField(f"{within}{name}", "nobody knows this")
    values = {one.name: _value(hints[one.name], given.get(one.name), f"{within}{one.name}") for one in fields(kind)}
    return cast(T, kind(**values))


def _value(kind: Any, value: object, field: str) -> object:
    if kind is SettingValue:
        return _any(value, field)
    kind = getattr(kind, "__value__", kind)  # of a type that has a name
    if get_origin(kind) in (Union, UnionType):
        if value is None and NoneType in get_args(kind):
            return None
        kinds = [one for one in get_args(kind) if one is not NoneType]
        kind = next((one for one in kinds if type(value) is one), kinds[0])
    if value is None:
        raise WrongField(field, "it's missing")
    if get_origin(kind) is Literal:
        if value in get_args(kind):
            return value
    elif get_origin(kind) is tuple:
        if isinstance(value, list):
            return tuple(_value(get_args(kind)[0], one, field) for one in cast(list[object], value))
    elif is_dataclass(kind):
        if isinstance(value, dict):
            return taken(cast(type[Any], kind), cast(dict[str, Any], value), f"{field}.")
    elif type(value) is kind and _can_be_saved(value):
        return value
    raise WrongField(field, "this can't be there")


def _any(value: object, field: str, depth: int = 0) -> object:
    """What JSON can have. The settings say what is right."""
    if depth < _DEEPEST:
        match value:
            case dict():
                group = cast(dict[str, object], value)
                if all(map(_can_be_saved, group)):
                    return {name: _any(one, field, depth + 1) for name, one in group.items()}
            case list():
                return [_any(one, field, depth + 1) for one in cast(list[object], value)]
            case _:
                if _can_be_saved(value):
                    return value
    raise WrongField(field, "this can't be there")


def _can_be_saved(value: object) -> bool:
    match value:
        case str():
            try:
                value.encode()
            except UnicodeEncodeError:  # half of a character
                return False
            return True
        case int():
            return -_LARGEST <= value < _LARGEST
        case _:
            return True
