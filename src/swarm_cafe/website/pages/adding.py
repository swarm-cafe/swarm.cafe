"""What became of a project that you've added, and of repositories that come into one."""

from datetime import datetime
from sqlite3 import Connection
from typing import Literal

from swarm_cafe.chat import reading
from swarm_cafe.chat.reading import Place
from swarm_cafe.chat.team import HELP, HUMAN
from swarm_cafe.home import ImportHome, ProjectHome
from swarm_cafe.projects.commands import cannot_be_done, orders
from swarm_cafe.projects.importing import Reached, Step
from swarm_cafe.projects.projects import IMPORTED, NOT_ADDED, ORDER
from swarm_cafe.projects.store import told
from swarm_cafe.website.data import ImportPage, ImportStep, MessageShown
from swarm_cafe.website.pages.chat import message_shown, run_address, talk
from swarm_cafe.website.pages.read import IMPORTS, Read

_ACCESS, _COPY, _FIND_OUT, _RUN = range(4)
_WHAT = ("It can be used", "Copied", "Finding out how it's checked", "Running everything once")
_NOT_YET = {_ACCESS: "Asking for it", _COPY: "Copying it"}
_NOT = {_ACCESS: "It can't be added", _COPY: "It couldn't be copied"}
_AT: dict[Step, int] = {"copying": _COPY, "finding_out": _FIND_OUT, "running": _RUN, "saving": _RUN}


def import_page(read: Read, project: str) -> ImportPage | None:
    """None: there is no such project, and nobody has tried to add one."""
    waits = any(one.project == project and one.what in ("add", "add-repository") for one, _ in orders(read.home))
    con, known = read.shared(), read.known(project)
    if known is not None:
        its = read.home.project(project)
        if known.state in IMPORTS or its.importing.wanted.exists():
            return _going(read, its.importing, known.since if known.state == "importing" else None)
    if waits:
        return _page(project, _steps(_ACCESS))
    if known is not None and known.state == "deleting" and known.why is not None:
        return _page(project, _steps(_COPY, "failed"), failed=known.why)
    if con is not None and (last := _last_said(con, project)) is not None and not last[0].startswith(IMPORTED):
        at = _COPY if last[0].startswith(NOT_ADDED) else _ACCESS
        return _page(project, _steps(at, "failed"), failed=last[1])
    if known is None or known.state in ("archived", "deleting"):
        return None
    return _page(project, _steps(len(_WHAT)), run=_last_run(read.home.project(project)))


def _going(read: Read, importing: ImportHome, since: datetime | None) -> ImportPage:
    reached, question = Reached.read(importing.reached), _question(read, importing)
    detail = "Saving what was found" if reached.step == "saving" else reached.detail
    at = _AT[reached.step]
    return _page(
        importing.name,
        _steps(at, "now", detail) if question is None else _steps(at, "failed"),
        question=question,
        run=None if reached.run is None else run_address(importing.name, reached.run),
        since=since,
    )


def _page(
    project: str,
    steps: tuple[ImportStep, ...],
    *,
    question: MessageShown | None = None,
    failed: str | None = None,
    run: str | None = None,
    since: datetime | None = None,
) -> ImportPage:
    return ImportPage("import", project, steps, question, failed, run, None if since is None else since.isoformat())


def _steps(at: int, state: Literal["now", "failed"] = "now", detail: str | None = None) -> tuple[ImportStep, ...]:
    """`at`: the current one. All before it are done."""
    done = [ImportStep(what, "Reading and writing work" if one == _ACCESS else None, "done") for one, what in _all(at)]
    if at == len(_WHAT):
        return tuple(done)
    named = (_NOT if state == "failed" else _NOT_YET).get(at, _WHAT[at])
    later = [ImportStep(_NOT_YET.get(one, _WHAT[one]), None, "later") for one in range(at + 1, len(_WHAT))]
    return (*done, ImportStep(named, detail, state), *later)


def _all(before: int) -> list[tuple[int, str]]:
    return list(enumerate(_WHAT[:before]))


def _question(read: Read, importing: ImportHome) -> MessageShown | None:
    """The message in `#help` that you haven't answered."""
    try:
        key = importing.failed.read_text(encoding="utf-8").partition("\n")[0]
    except FileNotFoundError:
        return None
    help = talk(read, None)
    if help.con is None or (thread := told(help.con, key)) is None:
        return None
    said = reading.messages(help.con, Place(HELP, thread))
    return None if any(one.author == HUMAN for one in said) else message_shown(help, said[0])


def _last_said(con: Connection, project: str) -> tuple[str, str] | None:
    """With which key you were told last how it ended, and what."""
    ends = [f"{IMPORTED}{project} ", f"{NOT_ADDED}{project} since "]
    refused = cannot_be_done(f"add {project}, with ")
    more = cannot_be_done("add "), f" to {project}. That can't be done: "  # how it begins, and what comes after them
    row = con.execute(
        """SELECT told, text FROM chat_message
          WHERE substr(told, 1, length(?1)) = ?1 OR substr(told, 1, length(?2)) = ?2
          OR substr(told, 1, length(?3)) = ?3 AND (substr(text, 1, length(?4)) = ?4
            OR substr(text, 1, length(?5)) = ?5 AND instr(text, ?6)) ORDER BY id DESC LIMIT 1""",
        (*ends, ORDER, refused, *more),
    ).fetchone()
    return None if row is None else (row["told"], row["text"])


def _last_run(project: ProjectHome) -> str | None:
    """The address of the last agent that imported it."""
    numbers = [file.stem.removeprefix("import-") for file in project.runs.glob("import-*.jsonl")]
    last = max((int(one) for one in numbers if one.isdecimal()), default=None)
    return None if last is None else run_address(project.name, f"import-{last}")
