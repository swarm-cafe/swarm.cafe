"""The settings: what the files say, what is wrong in them, and what only applies from the next start.

They're read from the files at each look, so a page is right even when somebody has changed them by hand.
"""

import sqlite3
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal, cast

from swarm_cafe.projects.adding import hidden
from swarm_cafe.projects.changing import (
    FileName,
    ScriptName,
    content,
    nothing_changes,
    path_of,
    problems,
    says,
    seen,
    text_of,
)
from swarm_cafe.projects.commands import COMES_BACK, Order, What, adopted_of, adopted_since, orders
from swarm_cafe.projects.store import Refusal, projects
from swarm_cafe.projects.takeover import OLD
from swarm_cafe.repo.central import Central
from swarm_cafe.repo.settings_repository import MAIN
from swarm_cafe.runner.commands import NAMES
from swarm_cafe.settings import ROLES, Repository, Wrong, has_secret
from swarm_cafe.website.data import (
    ArchivedProject,
    ArchivedShown,
    BackupShown,
    CacheSet,
    ChannelSet,
    ChannelsShown,
    ChecksShown,
    DifficultiesSet,
    DifficultySet,
    EmployeeSet,
    GeneralShown,
    LimitsShown,
    ModelSet,
    ModelsShown,
    ProviderOffered,
    RepositoriesShown,
    RepositorySet,
    RoleOffered,
    ScriptShown,
    SettingsFile,
    SettingsPage,
    SettingsShown,
    TeamShown,
    TicketLine,
    WrongSetting,
)
from swarm_cafe.website.pages.accounts import accounts_shown
from swarm_cafe.website.pages.board import works_of
from swarm_cafe.website.pages.employee import DOES
from swarm_cafe.website.pages.read import Read
from swarm_cafe.website.pages.ticket import ticket_line
from swarm_cafe.workflow.types import State

_GATES: tuple[ScriptName, ...] = ("check", "verify")


def settings_page(read: Read, project: str | None, name: str) -> SettingsPage | None:
    """`project`: is there. None: there is no such page."""
    if project is None and name == "archived":
        return SettingsPage("settings", None, "Archived projects", None, None, _archived(read))
    if project is None and name == "accounts":
        return SettingsPage("settings", None, "Accounts", None, None, accounts_shown(read))
    if name not in (pages := _SHARED if project is None else _OF_PROJECT):
        return None
    title, file, shown = pages[name]
    known = None if project is None else read.known(project)
    fixed = None if known is None else nothing_changes(known.name, known.state)
    path = path_of(read.home, project, file)
    there = content(path)
    try:
        text = text_of(there)
    except Wrong as wrong:
        about = SettingsFile(file, str(path), seen(there), (WrongSetting("", str(wrong)),), ())
        return SettingsPage("settings", project, title, fixed, about, None)
    given = says(file, text)
    adopted = None if project is None else _adopted(read, project, given if file == "project" else None)
    found, _ = problems(read.home, project, file, text, read.in_use.providers, adopted)
    used = None if project is None or file != "gates" else _in_main(read, project, "gates.yaml")
    later = [] if given is None else read.in_use.later(project, file, given, used)
    about = SettingsFile(
        file=file,
        path=str(path),
        seen=seen(there),
        wrong=tuple(WrongSetting(one.place, one.why) for one in found),
        later=tuple(one for one in later if one != "backup"),  # which counts at once
    )
    its = None if given is None else shown(_Look(read, project or "", given, adopted or ()))
    return SettingsPage("settings", project, title, fixed, about, its)


class _Look:
    """At what a file says."""

    def __init__(self, read: Read, project: str, given: Mapping[str, Any], adopted: Sequence[str]):
        self.read = read
        self.project = project
        self.given = given
        self.adopted = adopted

    def offered(self) -> tuple[ProviderOffered, ...]:
        there = self.read.in_use.providers.items()
        return tuple(ProviderOffered(name, one.models, one.efforts) for name, one in there)


# ---- of all projects ------------------------------------------------------------------------------------------------


def _limits(look: _Look) -> LimitsShown:
    limits, slots = _group(look.given["limits"]), _group(look.given["slots"])
    return LimitsShown(
        name="limits",
        coders=_number(limits.get("coders")),
        coder_minutes=_number(limits.get("coder_minutes")),
        answer_minutes=_number(limits.get("answer_minutes")),
        plan_minutes=_number(limits.get("plan_minutes")),
        ci_minutes=_number(limits.get("ci_minutes")),
        thread_messages=_number(limits.get("thread_messages")),
        check=_number(slots.get("check")),
        verify=_number(slots.get("verify")),
        port=_number(look.given["port"]),
    )


def _models(look: _Look) -> ModelsShown:
    assistant, importer = (_group(look.given[name]) for name in ("assistant", "importer"))
    return ModelsShown("models", _model(assistant), _model(importer), look.offered())


def _model(given: Mapping[str, Any]) -> ModelSet:
    return ModelSet(_text(given.get("provider")), _text(given.get("model")))


def _backup(look: _Look) -> BackupShown:
    address = _text(look.given["backup"])
    return BackupShown("backup", None if address is None else _shown_address(address))


def _archived(read: Read) -> ArchivedShown:
    con = read.shared()
    found: list[ArchivedProject] = []
    for one in () if con is None else projects(con).values():
        state: Literal["archived", "comes_back", "deleting"] | None = None
        if one.state == "deleting":
            state = "deleting"
        elif one.state == "archived":
            state = "comes_back" if one.why == COMES_BACK else "archived"
        if state is not None:
            found.append(
                ArchivedProject(one.name, one.since.isoformat(), state, one.why if state == "archived" else None)
            )
    return ArchivedShown("archived", tuple(found))


# ---- of a project ---------------------------------------------------------------------------------------------------


def _general(look: _Look) -> GeneralShown:
    given, author = look.given, _group(look.given["author"])
    return GeneralShown(
        name="general",
        approval=_text(given["approval"]),
        where=_text(given["where"]),
        protected=_texts(given["protected"]),
        has_adopted=bool(look.adopted),
        author_name=_text(author.get("name")),
        author_address=_text(author.get("address")),
        branch_prefix=_text(given["branch_prefix"]),
        archives=[one.what for one in _asked(look, "archive", "unarchive")][-1:] == ["archive"],
    )


def _asked(look: _Look, *what: What) -> list[Order]:
    """What you've asked for with this project, and the swarm hasn't done yet. The last thing you've said comes last."""
    return [one for one, _ in orders(look.read.home) if one.project == look.project and one.what in what]


def _team(look: _Look) -> TeamShown:
    given = look.given
    return TeamShown(
        name="team",
        employees=tuple(
            EmployeeSet(
                name=_text(one.get("name")) or "",
                role=_text(one.get("role")) or "",
                difficulty=_text(one.get("difficulty")),
                provider=_text(one.get("provider")),
                model=_text(one.get("model")),
                personality=_text(one.get("personality")) or "",
            )
            for one in map(_group, _list(given["employees"]))
        ),
        roles=tuple(RoleOffered(role, NAMES[role], DOES[role]) for role in ROLES),
        default_provider=_text(given["default_provider"]),
        providers=tuple(
            DifficultiesSet(
                provider,
                tuple(
                    DifficultySet(name, _text(model) or "")
                    for name, model in _group(_group(its).get("difficulties")).items()
                ),
            )
            for provider, its in _group(given["providers"]).items()
        ),
        transitions=_text(given["transitions"]),
        offered=look.offered(),
    )


def _channels(look: _Look) -> ChannelsShown:
    channels = tuple(ChannelSet(name, _texts(members)) for name, members in _group(look.given["channels"]).items())
    names = (_text(_group(one).get("name")) for one in _list(look.given["employees"]))
    return ChannelsShown("channels", channels, tuple(name for name in names if name is not None))


def _repositories(look: _Look) -> RepositoriesShown:
    found: list[RepositorySet] = []
    asked = {one.repository for one in _asked(look, "adopt")}
    for one in map(_group, _list(look.given["repositories"])):
        name, needs = _text(one.get("name")) or "", one.get("needs")
        found.append(
            RepositorySet(
                name=name,
                address=_shown_address(_text(one.get("address")) or ""),
                branch=_text(one.get("branch", "main")) or "",
                merge=_text(one.get("merge", "rebase")) or "",
                needs=None if needs is None else _texts(needs),
                adopted=name in look.adopted,
                waits=name in asked or None in asked,
                adopting=None if name in look.adopted else _adopting(look, one),
            )
        )
    adds = look.read.home.project(look.project).importing.wanted.exists()
    return RepositoriesShown("repositories", tuple(found), adds)


def _adopting(look: _Look, repository: Mapping[str, Any]) -> TicketLine | None:
    """The epic that adopts it, while that is open. It's named after what the repository is called in the running swarm,
    which is something else until the next start when you've given it another name."""
    read = look.read
    try:
        if (con := read.project(look.project)) is None:
            return None
        said = read.in_use.said(look.project, "project")
        used = [] if said is None else [_group(one) for one in _list(said["repositories"])]
        its = next((one for one in used if _where(one) == _where(repository)), repository)
        ticket = _adopting_epic(con, _text(its.get("name")) or "")
        return None if ticket is None else ticket_line(con, ticket, works_of(con, read.now, runs=True))
    except Refusal, sqlite3.Error:  # its other pages say why
        return None


def _where(repository: Mapping[str, Any]) -> tuple[str | None, str | None]:
    return _text(repository.get("address")), _text(repository.get("branch", "main"))


def _adopting_epic(con: sqlite3.Connection, repository: str) -> int | None:
    begins = f"adopt-{repository}-"
    rows = con.execute(
        """SELECT s.ticket, e.input FROM event e JOIN step s ON s.id = e.id JOIN ticket t ON t.id = s.ticket
          WHERE substr(e.input, 1, ?) = ? AND t.state NOT IN (?, ?) ORDER BY e.id DESC""",
        (len(begins), begins, State.DONE, State.CANCELLED),
    )
    return next((row["ticket"] for row in rows if row["input"].removeprefix(begins).isdecimal()), None)


def _checks(look: _Look) -> ChecksShown:
    read, given = look.read, look.given
    project = read.home.project(look.project)
    its = says("project", content(path_of(read.home, look.project, "project")).decode(errors="replace"))
    names = {_text(_group(one).get("name")) for one in _list((its or {}).get("repositories"))}
    own = bool(names) and names <= set(look.adopted)
    there: list[ScriptName] = [one for one in _GATES if not own or path_of(read.home, look.project, one).exists()]
    tools = _group(given["tools"])
    return ChecksShown(
        name="checks",
        requirements=_script(read, look.project, "requirements", None),  # whoever starts to work reads it anew
        scripts=tuple(_script(read, look.project, name, _in_main(read, project.name, name)) for name in there),
        adopted=tuple(look.adopted),
        check_minutes=_number(_group(given["check"]).get("silence_minutes")),
        verify_minutes=_number(_group(given["verify"]).get("silence_minutes")),
        base=_text(tools.get("base")),
        setup=_texts(tools.get("setup")),
        caches=tuple(
            CacheSet(variable, _text(folder) or "") for variable, folder in _group(tools.get("caches")).items()
        ),
    )


def _script(read: Read, project: str, name: ScriptName, used: str | None) -> ScriptShown:
    there, text, wrong = content(path_of(read.home, project, name)), "", None
    try:
        text = text_of(there)
    except Wrong as error:
        wrong = str(error)
    return ScriptShown(name, text, seen(there), wrong, used is not None and used != text)


def _in_main(read: Read, project: str, file: str) -> str | None:
    """As the epics get it: the gates are like a repository of the project. None: it isn't there, or has none of it."""
    copy = Central(read.home.project(project).gates_copy, "", MAIN, "")
    return copy.text(copy.main, file) if copy.git.repo.exists() and copy.commit(copy.main) is not None else None


def _adopted(read: Read, project: str, given: Mapping[str, Any] | None) -> list[str] | None:
    """Which of its repositories are. None: nobody knows it, or it doesn't matter."""
    its = read.home.project(project)
    if given is None:
        given = says("project", content(path_of(read.home, project, "project")).decode(errors="replace"))
    if given is None or (its.settings / OLD).exists():
        return None
    now = _all_repositories(given)
    said = read.in_use.said(project, "project")
    used = now if said is None else _all_repositories(said)  # whose names their clones have
    adopted = adopted_since(adopted_of(its, used), used, now)
    return [one.name for one in now if one.name in adopted]


def _all_repositories(given: Mapping[str, Any]) -> list[Repository]:
    return [
        Repository(
            _text(one.get("name")) or "",
            _text(one.get("address")) or "",
            _text(one.get("branch", "main")) or "",
            "rebase",
        )
        for one in map(_group, _list(given["repositories"]))
    ]


_SHARED: Mapping[str, tuple[str, FileName, Callable[[_Look], SettingsShown]]] = {
    "limits": ("Limits", "shared", _limits),
    "models": ("Models", "shared", _models),
    "backup": ("Backup", "shared", _backup),
}
_OF_PROJECT: Mapping[str, tuple[str, FileName, Callable[[_Look], SettingsShown]]] = {
    "general": ("General", "project", _general),
    "team": ("Team", "project", _team),
    "channels": ("Channels", "project", _channels),
    "repositories": ("Repositories", "project", _repositories),
    "checks": ("Checks", "gates", _checks),
}


# ---- what can be anything -------------------------------------------------------------------------------------------


def _group(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    return {name: one for name, one in cast(dict[object, Any], value).items() if isinstance(name, str)}


def _list(value: object) -> list[Any]:
    return cast(list[Any], value) if isinstance(value, list) else []


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _texts(value: object) -> tuple[str, ...]:
    return tuple(_text(one) or "" for one in _list(value))


def _number(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _shown_address(address: str) -> str:
    """Somebody can have written a password into the file, although that is refused."""
    try:
        return hidden(address) if has_secret(address) else address
    except ValueError:
        return hidden(address)
