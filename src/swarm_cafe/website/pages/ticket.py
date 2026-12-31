"""A ticket beside its board: what it says, what belongs to it, what happened, and what was written on it."""

from collections.abc import Mapping
from dataclasses import replace
from sqlite3 import Connection, Row

from swarm_cafe.chat import reading
from swarm_cafe.chat.reading import Place
from swarm_cafe.chat.saving import Seen
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.core.shown import Shown, shown
from swarm_cafe.runner.record import CUT, Cut
from swarm_cafe.website.data import (
    BoardPage,
    FailedLast,
    FindingShown,
    ReviewShown,
    RuleShown,
    TicketLine,
    TicketOpened,
    TicketShown,
    WorkingOn,
)
from swarm_cafe.website.pages.board import LEVELS, LevelOfBoard, Works, board, listed, works_of
from swarm_cafe.website.pages.chat import Talk, message_shown, message_waiting, nobody_reads, run_address, talk
from swarm_cafe.website.pages.history import called, history
from swarm_cafe.website.pages.read import Read
from swarm_cafe.workflow.types import CODER, FINAL, Level, State


def board_page(
    read: Read, project: str, level: LevelOfBoard | None, ticket: int | None, most: Mapping[str, int]
) -> BoardPage | None:
    """`ticket`: the opened one, whose own board it is without a `level`. None: there is no such ticket."""
    there = talk(read, project)
    works = works_of(there.con, read.now, runs=there.state == "ready")
    opened = None
    if ticket is not None:
        opened = None if there.con is None else _ticket(there, there.con, project, ticket, works)
        if opened is None:
            return None
    if level is None:
        assert opened is not None
        level = next(name for name, its in LEVELS.items() if its == opened.level)
    return board(there.con, project, level, works, opened, {State(state): count for state, count in most.items()})


def ticket_opened(read: Read, project: str, ticket: int) -> TicketOpened | None:
    """None: there is no such ticket."""
    there = talk(read, project)
    if there.con is None:
        return None
    works = works_of(there.con, read.now, runs=there.state == "ready")
    found = _ticket(there, there.con, project, ticket, works)
    return None if found is None else TicketOpened(project, found)


def _ticket(there: Talk, con: Connection, project: str, ticket: int, works: Works) -> TicketShown | None:
    about = shown(con, ticket)
    if about is None:
        return None
    wait = works.waits.get(ticket)
    said = reading.messages(con, Place(ticket=ticket))
    coming = [message_waiting(one, post) for one, post in there.posts() if post.place.ticket == ticket]
    why_not = nobody_reads(there)
    later = None if there.state == "ready" else f"What you write is read once {project} runs."
    talking = reading.answering(con, -ticket) if there.state == "ready" else []
    return TicketShown(
        id=ticket,
        level=about.level.value,
        title=about.title,
        state=about.state.value,
        who=works.who.get(ticket, ()),
        waits_for=None if wait is None else wait.text,
        waits_for_you=wait is not None and wait.for_you,
        failed=failed_last(con, project, ticket),
        repository=about.repository,
        text=about.text,
        rules=tuple(RuleShown(number, text) for number, text in about.rules.items()),
        parents=_parents(con, about, works),
        children=tuple(ticket_line(con, id, works) for id, _, _ in about.below),
        fixes=tuple(FindingShown(one.what, one.place, one.fix, None, False) for one in about.fixes),
        findings=_other_findings(con, ticket),
        reviews=reviews(con, project, ticket),
        small_fixes=about.small_fixes,
        history=tuple(
            replace(one, run=None if one.run is None else run_address(project, int(one.run)))
            for one in history(con, ticket)
        ),
        comments=(*(message_shown(there, one) for one in said), *coming),
        unread_to=_unread_to(there, con, ticket),
        working=tuple(WorkingOn(employee, run_address(project, run)) for employee, run in talking),
        can_write=why_not is None,
        note=why_not or later,
    )


def _parents(con: Connection, about: Shown, works: Works) -> tuple[TicketLine, ...]:
    above = [] if about.level == Level.EPIC else [about.epic]
    above += [] if about.story is None else [about.story[0]]
    return tuple(ticket_line(con, id, works) for id in above)


def ticket_line(con: Connection, ticket: int, works: Works) -> TicketLine:
    query = """SELECT t.level, v.title, t.state FROM ticket t JOIN version v ON v.ticket = t.id
      WHERE t.id = ? ORDER BY v.number DESC LIMIT 1"""
    level, title, state = con.execute(query, (ticket,)).fetchone()
    return TicketLine(ticket, level, title, state, works.who.get(ticket, ()))


def reviews(con: Connection, project: str, ticket: int) -> tuple[ReviewShown, ...]:
    """And each time that CI found something."""
    rows = con.execute(
        """SELECT r.id, r.kind, r.role, r.ok, r.text, v.at, coalesce(r.employee, w.employee) AS employee,
            (SELECT max(id) FROM run WHERE work = w.id) AS run
          FROM result r JOIN event v ON v.id = r.id
            LEFT JOIN work w ON w.ticket = r.ticket AND w.role = r.role AND w.ended = r.id
          WHERE r.ticket = ? AND r.late = 0
            AND (r.kind = 'review' OR r.kind = 'ci' AND EXISTS (SELECT 1 FROM finding WHERE event = r.id))
          ORDER BY r.id""",
        (ticket,),
    ).fetchall()
    return tuple(
        ReviewShown(
            id=row["id"],
            who=row["employee"] or called(row["role"]),
            at=row["at"],
            approved=bool(row["ok"]),
            from_ci=row["kind"] == "ci",
            text=row["text"],
            findings=_findings(con, row["id"]),
            run=None if row["run"] is None else run_address(project, row["run"]),
        )
        for row in rows
    )


def _findings(con: Connection, result: int) -> tuple[FindingShown, ...]:
    rows = con.execute(
        """SELECT f.id, f.what, f.place, f.fix, f.settled, f.covered_by, t.level, t.state
          FROM finding f JOIN ticket t ON t.id = f.ticket WHERE f.event = ? ORDER BY f.id""",
        (result,),
    ).fetchall()
    return tuple(FindingShown(row["what"], row["place"], row["fix"], *_how_it_stands(con, row)) for row in rows)


def _other_findings(con: Connection, ticket: int) -> tuple[FindingShown, ...]:
    """A conflict with main, or a change that somebody wants on the merge request. `reviews` has all the others."""
    rows = con.execute(
        """SELECT DISTINCT event FROM finding f WHERE ticket = ?
          AND NOT EXISTS (SELECT 1 FROM result WHERE id = f.event AND kind IN ('review', 'ci')) ORDER BY event""",
        (ticket,),
    ).fetchall()
    return tuple(one for row in rows for one in _findings(con, row["event"]) if one.is_open)


_SETTLED = {
    "accepted": "You said that it can stay as it is",
    "dropped": "It doesn't count any more",
    "solved": "The product manager solved it",
}


def _how_it_stands(con: Connection, finding: Row) -> tuple[str | None, bool]:
    """In words, and whether it's still open."""
    if finding["level"] == Level.TASK:  # its coder fixes it in the task itself
        return None, False
    if finding["settled"] == "covered":
        return f"Fixed in #{finding['covered_by']}", False
    if finding["settled"] is not None:
        return _SETTLED[finding["settled"]], False
    query = """SELECT t.id, t.state FROM current_fixes x JOIN ticket t ON t.id = x.task
      WHERE x.finding = ? AND t.state <> 'cancelled' ORDER BY t.id"""
    tasks = con.execute(query, (finding["id"],)).fetchall()
    if tasks and all(state == State.DONE for _, state in tasks):
        return f"Fixed in {listed([id for id, _ in tasks])}", False
    if finding["state"] in FINAL:
        return None, False
    if not tasks:
        return "Still open. No task fixes it yet", True
    left = [id for id, state in tasks if state != State.DONE]
    return f"Still open. {listed(left)} {'fixes' if len(left) == 1 else 'fix'} it", True


def failed_last(con: Connection, project: str, ticket: int) -> FailedLast | None:
    """None: something else has come since, so the ticket isn't about that any more."""
    row = con.execute(
        """SELECT r.id, r.visit, r.kind, r.role, r.ok, coalesce(r.output, r.text) AS output, v.at
          FROM result r JOIN event v ON v.id = r.id JOIN ticket t ON t.id = r.ticket
          WHERE r.ticket = ? AND r.late = 0 AND r.kind IN ('commit', 'check', 'ci', 'review', 'merge')
            AND t.state NOT IN ('done', 'cancelled')
          ORDER BY r.id DESC LIMIT 1""",
        (ticket,),
    ).fetchone()
    if row is None or row["kind"] not in ("check", "ci", "merge") or row["ok"] or not row["output"]:
        return None
    query = """SELECT max(r.id) FROM run r WHERE r.work = (SELECT max(id) FROM work
      WHERE ticket = ? AND visit = ? AND role = ? AND id < ?)"""
    role = CODER if row["kind"] == "check" else row["role"]
    run = con.execute(query, (ticket, row["visit"], role, row["id"])).fetchone()[0]
    output, is_long = row["output"], len(row["output"]) > CUT
    return FailedLast(
        kind=row["kind"],
        at=row["at"],
        output=f"…{output[-CUT:]}" if is_long else output,
        all_output=row["id"] if is_long else None,
        run=None if run is None else run_address(project, run),
    )


def whole(con: Connection, ticket: int, line: int, part: Cut) -> str | None:
    """All of what the page of this ticket has cut: a note as its text, or the output of what failed."""
    queries = {
        "text": "SELECT text FROM note WHERE ticket = ? AND id = ?",
        "output": """SELECT coalesce(output, text) FROM result
          WHERE ticket = ? AND id = ? AND ok = 0 AND kind IN ('check', 'ci', 'merge')""",
    }
    row = con.execute(queries[part], (ticket, line)).fetchone()
    return None if row is None else row[0]


def _unread_to(there: Talk, con: Connection, ticket: int) -> int | None:
    if there.state in ("archived", "deleting"):  # it couldn't be saved that you've read it
        return None
    here = Place(ticket=ticket)
    until = [one.given.until for one in there.coming if isinstance(one.given, Seen) and one.given.place == here]
    query = """SELECT max(id) FROM chat_message WHERE ticket = :ticket AND author <> :you
      AND id > max(:until, coalesce((SELECT until FROM chat_seen WHERE ticket = :ticket), 0))"""
    return con.execute(query, {"ticket": ticket, "you": HUMAN, "until": max(until, default=0)}).fetchone()[0]
