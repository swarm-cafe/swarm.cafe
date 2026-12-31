"""A run: who did what in it, and its record, also while that grows."""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from sqlite3 import Connection, Row
from typing import Literal

from swarm_cafe.runner.commands import listed
from swarm_cafe.runner.record import Cut, Said, joined, said, whole
from swarm_cafe.website.data import RunPage, RunShown, SaidShown
from swarm_cafe.website.pages.board import Works
from swarm_cafe.website.pages.chat import run_address
from swarm_cafe.website.pages.read import Read, number, way
from swarm_cafe.website.pages.ticket import ticket_line
from swarm_cafe.website.pages.ticket import whole as whole_on_ticket
from swarm_cafe.workflow.types import CODER, SWARM

MOST = 500  # so many texts and tools are sent, and so many more each time you want to see earlier ones
_IMPORT = "import-"
_HOW: dict[str, Literal["finished", "failed", "stopped"]] = {
    "handed_in": "finished",
    "asked": "finished",
    "failed": "failed",
    "interrupted": "stopped",
}


@dataclass
class Follows:
    """What an open page has read of a record, so that each look only reads what is new."""

    file: Path | None = None  # None: the page shows no run
    said: Sequence[Said] = ()
    more: bool = False  # there is something before these
    _most: int = 0
    _end: int = 0
    _size: int = 0

    def read(self, file: Path, most: int) -> None:
        """Raises `FileNotFoundError`."""
        if (file, most) != (self.file, self._most):
            self.file, self._most, self.said, self.more, self._end = file, most, (), False, 0
        self._size = _size(file)
        part = said(file, self._end, most)
        is_all = part.begin <= self._end
        there = joined(self.said if is_all else (), part.said)
        self.more = self.more or not is_all or len(there) > 2 * most
        # it doesn't grow without end, and what you read doesn't move with each line
        self.said, self._end = there if len(there) <= 2 * most else there[-most:], part.end

    def has_more(self) -> bool:
        return self.file is not None and _size(self.file) != self._size


def _size(file: Path) -> int:
    try:
        return file.stat().st_size
    except OSError:
        return 0


@dataclass(frozen=True)
class _Run:
    file: Path
    who: str
    employee: bool
    its: RunShown
    goes_on: bool | None  # None: only its record says it
    model: str | None = None
    effort: str | None = None
    did: str | None = None  # what `its` says once it has ended, when only its record says that
    name: str = field(kw_only=True)  # of a file with something from it


def run_page(read: Read, project: str | None, run: str, most: int | None, follows: Follows) -> RunPage | None:
    """`most`: so many texts and tools at least. None: there is no such run."""
    if (its := _find(read, project, run)) is None:
        return None
    note, most = None, max(MOST, most or 0)
    try:
        follows.read(its.file, most)
    except FileNotFoundError:
        if not its.goes_on:  # else it has just begun
            note = f"The record of this run is gone. It was in {its.file}"
    goes_on = its.goes_on if its.goes_on is not None else not _has_ended(follows.said)
    return RunPage(
        page="run",
        project=project,
        who=its.who,
        employee=its.employee,
        its=its.its if goes_on or its.did is None else replace(its.its, what=its.did),
        goes_on=goes_on,
        model=its.model,
        effort=its.effort,
        said=tuple(_shown(one) for one in follows.said),
        more=follows.more,
        most=most,
        note=note,
    )


def output(read: Read, address: str, line: int, part: Cut) -> tuple[str, str] | None:
    """The name of a file and what is in it: all of what the page at this address has cut. None: there is nothing."""
    match way(address):
        case ["p", project, "tickets", ticket] if (
            read.known(project) is not None and (its_number := number(ticket)) is not None
        ):
            con = read.project(project)
            text = None if con is None else whole_on_ticket(con, its_number, line, part)
            return None if text is None else (f"ticket-{its_number}.txt", text)
        case ["p", project, "runs", run] if read.known(project) is not None:
            its = _find(read, project, run)
        case ["runs", run]:
            its = _find(read, None, run)
        case _:
            its = None
    try:
        text = None if its is None else whole(its.file, line, part)
    except FileNotFoundError:
        text = None
    return None if its is None or text is None else (its.name, text)


def _shown(one: Said) -> SaidShown:
    return SaidShown(
        kind=one.kind,
        line=one.line,
        text=one.text,
        at=one.at,
        all_text=one.all_text,
        tool=one.tool,
        output=one.output,
        all_output=one.all_output,
        output_below=one.output_below,
        failed=one.failed,
    )


def _has_ended(said: Sequence[Said]) -> bool:
    """An agent that was halted has an end too, but goes on after it."""
    return next((one.kind == "end" for one in reversed(said) if one.kind in ("end", "again")), False)


# ---- which one it is -------------------------------------------------------------------------------------------------


def _find(read: Read, project: str | None, run: str) -> _Run | None:
    """The name in an address is only ever a number, and never a path."""
    if project is not None and run.startswith(_IMPORT):
        its = number(run.removeprefix(_IMPORT))
        return None if its is None else _import(read, project, its)
    if (its := number(run)) is None:
        return None
    con = read.shared() if project is None else read.project(project)
    row = None if con is None else con.execute(f"{RUNS} WHERE r.id = ?", (its,)).fetchone()
    if con is None or row is None:
        return None
    works = project is None or _works(read, project)
    is_model = row["role"] == SWARM
    return _Run(
        Path(row["file"]),
        "A model" if is_model else row["employee"],
        project is not None and not is_model,
        run_shown(con, project, row, works=works),
        works and row["ended"] is None,
        row["model"],
        row["effort"],
        name=f"run-{its}.txt",
    )


def _works(read: Read, project: str) -> bool:
    known = read.known(project)
    return known is not None and known.state == "ready"


def _import(read: Read, project: str, its: int) -> _Run | None:
    """No database has it. Another one only begins when this one doesn't go on any more."""
    runs = read.home.project(project).runs
    file = runs / f"{_IMPORT}{its}.jsonl"
    if not file.exists():
        return None
    is_last = not (runs / f"{_IMPORT}{its + 1}.jsonl").exists()
    address = run_address(project, f"{_IMPORT}{its}")
    shown = RunShown(address, f"imports {project}", None, None, None, None)
    goes_on = None if is_last else False
    return _Run(file, "An agent", False, shown, goes_on, did=f"imported {project}", name=f"{_IMPORT}{its}.txt")


# ---- what it was for -------------------------------------------------------------------------------------------------


RUNS = """SELECT r.id, r.question, r.chat, r.ticket, r.employee, r.role, r.model, r.effort, r.file, r.started, r.ended,
  r.how FROM run r"""


def run_shown(con: Connection, project: str | None, row: Row, *, works: bool) -> RunShown:
    """`row`: of `RUNS`. `works`: whether the project runs. Otherwise nothing goes on, whatever is saved."""
    now = works and row["ended"] is None
    ticket: int | None = row["ticket"]
    if row["question"] is not None:
        what = "reads what was written about" if now else "read what was written about"
    elif row["chat"] == "call":
        what = "chooses who answers" if now else "chose who answers"
    elif row["chat"] == "session":
        what, ticket = _in_chat(con, row["id"], now)
    else:
        what = "worked on" if not now else "builds" if row["role"] == CODER else "works on"
    return RunShown(
        run=run_address(project, row["id"]),
        what=what,
        ticket=None if ticket is None else ticket_line(con, ticket, Works({}, {})),
        started=row["started"],
        ended=row["ended"],
        how=None if row["how"] is None else _HOW[row["how"]],
    )


def _in_chat(con: Connection, run: int, now: bool) -> tuple[str, int | None]:
    """And the ticket, when it's about the comments on a single one."""
    places = con.execute(
        """SELECT m.channel, m.ticket FROM chat_shown s JOIN chat_message m ON m.id = s.message WHERE s.run = ?
          GROUP BY m.channel, m.ticket ORDER BY min(m.id)""",
        (run,),
    ).fetchall()
    wrote = con.execute("SELECT 1 FROM chat_message WHERE run = ? LIMIT 1", (run,)).fetchone() is not None
    does = "answers" if now else "answered" if wrote else "read"
    if len(places) == 1 and places[0]["ticket"] is not None:
        return "read the comments on" if does == "read" else f"{does} on", places[0]["ticket"]
    names = [f"#{one['ticket'] if one['channel'] is None else one['channel']}" for one in places]
    return f"{does}{'' if does == 'read' else ' in'} {listed(names)}", None
