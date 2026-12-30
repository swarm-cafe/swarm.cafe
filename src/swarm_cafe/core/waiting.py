"""What every open ticket waits for, what you can settle there, and what a model has to decide.

It only reads, so it works beside the swarm.
"""

import json
import sqlite3
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from swarm_cafe.store import facts as stored
from swarm_cafe.workflow.choose import choose
from swarm_cafe.workflow.epic import unwritten
from swarm_cafe.workflow.shared import builds_on_done, has_to_act
from swarm_cafe.workflow.types import OWNER, WAIT, Facts, Level, Machine, State

type UsedAs = Literal["agreement", "approval", "answer"]


@dataclass(frozen=True)
class LlmQuestion:
    """All transitions of a ticket that a model has to decide at this moment, whether a comment asks something, or how
    much a review wants changed."""

    id: int
    ticket: int
    visit: int
    about: int  # the newest thing it's about. Once there is a newer one, the answer comes too late
    transitions: tuple[str, ...]
    given: Mapping[str, Any]  # what the model gets to read
    since: datetime
    comment: int | None = None  # on the merge request: does it ask something? Without transitions, that is all
    review: bool = False  # it's no comment but a review, and the only question is how much it wants changed


@dataclass(frozen=True)
class Waiting:
    ticket: int
    role: str | None  # who has to act; None: it waits for other tickets, or for a model
    reason: str
    since: datetime
    not_before: datetime | None = None  # after a failed try: when the next one may start
    facts: Facts | None = field(default=None, compare=False, repr=False)  # it was found in. None: a model is asked


@dataclass(frozen=True)
class Use:
    """What a message of yours counts as, and for which ticket."""

    used_as: UsedAs
    ticket: int


# ---- what you can settle --------------------------------------------------------------------------------------------


def use(con: sqlite3.Connection, ticket: int) -> Use | None:
    """What a message on this ticket settles now, once a model has looked at it. None: nothing."""
    facts = stored.load(con, ticket)
    own = waits_for_you(facts)
    if own is not None:
        return Use(own, ticket)
    below = _asks_you_below(con, facts)
    return Use("answer", below[0][0]) if len(below) == 1 else None


def several(con: sqlite3.Connection, ticket: int) -> list[tuple[int, str]]:
    """The tickets below an epic that ask you something, when nobody can know which one a message to it is for."""
    facts = stored.load(con, ticket)
    below = _asks_you_below(con, facts)
    return below if waits_for_you(facts) is None and len(below) > 1 else []


def waits_for_you(facts: Facts) -> UsedAs | None:
    me = facts.ticket
    if me.state == State.BLOCKED:
        if me.blocked_by == "needs-approval":
            return "approval" if facts.epic.approval == "owner" else None
        asked = facts.question.asked if facts.question is not None else None
        return "answer" if asked == OWNER and me.id not in facts.answered else None
    if me.kind == WAIT:  # you can say that it's there at any time once it has begun, also while the epic is blocked
        begun = me.state == State.READY and builds_on_done(facts)
        return "answer" if begun and facts.latest("waited") is None else None
    # once it's Ready, a yes to what changed counts at once. So the product manager judges it, and not a model
    backlog = me.level == Level.EPIC and me.state == State.BACKLOG and not me.from_improvement
    return "agreement" if backlog and unwritten(facts) is None else None


def _asks_you_below(con: sqlite3.Connection, facts: Facts) -> list[tuple[int, str]]:
    if facts.ticket.level != Level.EPIC:
        return []
    found: list[tuple[int, str]] = []
    for one in facts.tickets.values():
        if one.id == facts.ticket.id or one.state != State.BLOCKED:
            continue
        there = stored.load(con, one.id)
        if waits_for_you(there) == "answer":
            assert there.question is not None
            found.append((one.id, there.question.text or ""))
    return found


# ---- what is open ---------------------------------------------------------------------------------------------------


def questions(
    con: sqlite3.Connection, machines: Mapping[Level, Machine], refused: Collection[int]
) -> list[LlmQuestion]:
    """`refused`: tickets whose step the database refused, so nothing moves them.

    First what tickets wait for. Whether a comment asks something is decided whatever its ticket does.
    """
    rows = con.execute(
        """SELECT q.*, v.at FROM llm_question q JOIN event v ON v.id = q.id
          JOIN ticket t ON t.id = q.ticket AND t.visit = q.visit JOIN ticket e ON e.id = t.epic
          WHERE t.state NOT IN ('done', 'cancelled') AND q.transitions <> '[]'
            AND NOT EXISTS (SELECT 1 FROM llm_answer WHERE question = q.id)
          ORDER BY e.priority, e.id, t.id, q.id"""
    ).fetchall()
    found: list[LlmQuestion] = []
    for row in rows:
        if row["ticket"] in refused:
            continue
        facts = stored.load(con, row["ticket"])
        transitions = tuple(json.loads(row["transitions"]))
        still_open = choose(machines[facts.ticket.level], facts).open
        if (row["about"], transitions) == (facts.about, still_open):
            found.append(_question(row, transitions))
    alone = con.execute(
        """SELECT q.*, v.at, r.kind FROM llm_question q JOIN event v ON v.id = q.id
          JOIN change_request r ON r.id = q.comment
          WHERE q.transitions = '[]' AND iif(r.kind = 'review', r.size IS NULL AND r.state = 'open', r.asks IS NULL)
          ORDER BY q.id"""
    )
    return found + [_question(row, (), review=row["kind"] == "review") for row in alone]


def _question(row: sqlite3.Row, transitions: tuple[str, ...], *, review: bool = False) -> LlmQuestion:
    there = (row["id"], row["ticket"], row["visit"], row["about"], transitions, json.loads(row["given"]))
    return LlmQuestion(*there, datetime.fromisoformat(row["at"]), row["comment"], review)


def can_wait_for_you(con: sqlite3.Connection) -> set[int]:
    """Without a look at the facts of each: no other ticket is one that `waits_for_you`. Blocked ones are all there."""
    query = """SELECT t.id FROM ticket t LEFT JOIN current_place p ON p.task = t.id
      WHERE t.state = 'blocked' OR t.level = 'epic' AND t.state = 'backlog' OR p.kind = 'wait' AND t.state = 'ready'"""
    return {ticket for (ticket,) in con.execute(query)}


def waiting(
    con: sqlite3.Connection,
    machines: Mapping[Level, Machine],
    refused: Collection[int],
    among: Collection[int] | None = None,
) -> list[Waiting]:
    """What each open ticket waits for that nobody is working on, in the order of the epics. `among`: only of these."""
    found: list[Waiting] = []
    asked = {question.ticket: question for question in questions(con, machines, refused) if question.transitions}
    rows = con.execute(
        """SELECT t.id, t.waits_for, v.at, p.until FROM ticket t LEFT JOIN pause p ON p.ticket = t.id
          JOIN ticket e ON e.id = t.epic JOIN event v ON v.id = t.waits_since
          WHERE t.state NOT IN ('done', 'cancelled')
            AND NOT EXISTS (SELECT 1 FROM work WHERE ticket = t.id AND ended IS NULL)
          ORDER BY e.priority, e.id, t.id"""
    ).fetchall()
    for ticket, reason, at, until in rows:
        if among is not None and ticket not in among:
            continue
        not_before = None if until is None else datetime.fromisoformat(until)
        if ticket in asked:
            names = " and ".join(asked[ticket].transitions)
            found.append(Waiting(ticket, None, f"a model to decide {names}", asked[ticket].since, not_before))
            continue
        facts = stored.load(con, ticket)
        role = None if ticket in refused else has_to_act(facts)
        if ticket not in refused:
            choice = choose(machines[facts.ticket.level], facts)
            if facts.ticket.state != State.BLOCKED:
                reason = choice.waits_for or reason
            elif ticket in facts.answered:
                reason = choice.asked["answered"].reason
        found.append(Waiting(ticket, role, reason, datetime.fromisoformat(at), not_before, facts))
    return found
