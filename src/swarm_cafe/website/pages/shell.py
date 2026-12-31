"""What is around every page: the projects, and the channels and employees of the selected one."""

import sqlite3
from dataclasses import replace

from swarm_cafe.projects.store import Known, Refusal, projects
from swarm_cafe.website.data import ChannelInSidebar, EmployeeInSidebar, LeadsTo, ProjectInMenu, Shell
from swarm_cafe.website.pages.activity import count_new
from swarm_cafe.website.pages.chat import Talk, talk
from swarm_cafe.website.pages.read import IMPORTS, Read, way


def only(version: str, swarm: str) -> Shell:
    """When nothing is known about the projects."""
    return Shell(version, swarm, None, (), 0, 0, (), (), None, None)


def shell(read: Read, address: str, selected: str | None, around: Shell) -> Shell:
    """`selected`: counts when the page belongs to no project. `around`: what `only` gave."""
    if (shared := read.shared()) is None:
        return around
    there = projects(shared)
    listed = [one for one in there.values() if one.state not in ("archived", "deleting")]
    its = there.get(project_in(address) or "")
    if its is None:
        its = next((one for one in listed if one.name == selected), listed[0] if listed else None)
    new = {one.name: _new(read, one.name) for one in listed}
    around = replace(
        around,
        project=None if its is None else its.name,
        projects=tuple(_menu(read, one, new[one.name]) for one in listed),
        new=sum(new.values()) + count_new(read, None),
        help_unread=sum(message == thread for _, thread, message in talk(read, None).unread()),
    )
    return around if its is None else _with_project(read, its, around)


def _menu(read: Read, its: Known, new: int) -> ProjectInMenu:
    return ProjectInMenu(its.name, len(read.team(its.name).members), new, _in_menu(its))


def _new(read: Read, project: str) -> int:
    try:
        return count_new(read, project)
    except Refusal, sqlite3.Error:  # its pages say why
        return 0


def project_in(address: str) -> str | None:
    """The one that the page belongs to. Whether it exists, only the database knows."""
    match way(address):
        case ["p", project, *_] | ["settings", "p", project, *_] | ["activity", project, *_]:
            return project
        case _:
            return None


def _with_project(read: Read, its: Known, around: Shell) -> Shell:
    team = read.team(its.name)
    unread, works = dict.fromkeys(team.channels, 0), set[str]()
    try:
        there = talk(read, its.name)
        for channel, thread, message in there.unread():
            if message == thread and channel in unread:
                unread[channel] += 1
        works = _working(there)
    except Refusal, sqlite3.Error:  # its pages say why
        pass
    return replace(
        around,
        channels=tuple(ChannelInSidebar(name, count) for name, count in unread.items()),
        employees=tuple(EmployeeInSidebar(one.name, one.tag, one.name in works) for one in team.members),
        note=_why(its),
        note_leads_to=_leads_to(its),
    )


def _working(there: Talk) -> set[str]:
    """What a killed swarm left open doesn't count: no loop has ended it yet when the project can't start."""
    if there.con is None or there.state != "ready":
        return set()
    return {name for (name,) in there.con.execute("SELECT DISTINCT employee FROM run WHERE ended IS NULL")}


def _leads_to(its: Known) -> LeadsTo | None:
    if its.state == "ready":
        return None
    return "import" if its.state in IMPORTS else "settings"


def _in_menu(its: Known) -> str | None:
    match its.state:
        case "importing":
            return "is being imported"
        case "import_failed":
            return "needs your answer"
        case "needs_remote" | "wrong":
            return "doesn't run"
        case _:
            return None


def _why(its: Known) -> str | None:
    match its.state:
        case "importing":
            return f"{its.name} is being imported. {its.why or '#help says how it went.'}"
        case "import_failed":
            return f"The import of {its.name} needs your answer in #help. {its.why}"
        case "needs_remote" | "wrong":
            return f"{its.name} doesn't run. {its.why}"
        case "archived":
            return f"{its.name} is archived. You can still read everything."
        case "deleting":
            return f"{its.name} is being deleted."
        case "ready":
            return None
