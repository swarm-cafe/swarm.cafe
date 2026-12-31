"""The board of a project: its tickets of one level by their state, and the opened one."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from sqlite3 import Connection, Row
from typing import Literal

from swarm_cafe.core import shown
from swarm_cafe.core.told import BUG, refused
from swarm_cafe.core.waiting import Waiting, waiting, waits_for_you
from swarm_cafe.runner.commands import NAMES
from swarm_cafe.runner.commands import listed as in_words
from swarm_cafe.website.data import BoardPage, Card, Column, StateName, TicketShown
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.shared import builds_on_done
from swarm_cafe.workflow.types import (
    CODER,
    CODING,
    COLLEAGUES,
    FINAL,
    MERGE,
    PRODUCT_MANAGER,
    SWARM,
    WAIT,
    Facts,
    Level,
    State,
)

type LevelOfBoard = Literal["epics", "stories", "tasks"]

MOST_NAMES = 3  # so many tickets are named on a card
LATEST = 20  # so many finished tickets are sent, and more on demand
LEVELS: Mapping[LevelOfBoard, Level] = {"epics": Level.EPIC, "stories": Level.STORY, "tasks": Level.TASK}
# As a ticket goes through them. Blocked is where something has to be done, so it isn't behind everything else
ORDER = (
    State.BACKLOG,
    State.READY,
    State.BLOCKED,
    State.IN_PROGRESS,
    State.PRODUCT_REVIEW,
    State.CODE_REVIEW,
    State.QA_REVIEW,
    State.CI,
    State.RELEASE,
    State.DONE,
    State.CANCELLED,
)
_FINISHED = (State.DONE, State.CANCELLED)


@dataclass(frozen=True)
class Wait:
    text: str
    for_you: bool = False


@dataclass(frozen=True)
class Works:
    """Who works on what, and what waits for what, at one moment."""

    who: Mapping[int, tuple[str, ...]]  # by ticket, also through those below it
    # of those that nobody works on, and of those that wait for you. And where the swarm itself works, or work is halted
    waits: Mapping[int, Wait]


def board(
    con: Connection | None,
    project: str,
    level: LevelOfBoard,
    works: Works,
    ticket: TicketShown | None,
    most: Mapping[State, int],
) -> BoardPage:
    """`con`: None while the project has no database yet. `most`: so many finished ones at least."""
    known = MACHINES[LEVELS[level]].states
    columns = () if con is None else _columns(con, LEVELS[level], works, most)
    there = {column.state for column in columns}
    states: list[StateName] = [state.value for state in ORDER if state in known]
    empty: tuple[StateName, ...] = tuple(state for state in states if state not in there)
    return BoardPage("board", project, level, columns, empty, ticket)


def _columns(con: Connection, level: Level, works: Works, most: Mapping[State, int]) -> tuple[Column, ...]:
    found: defaultdict[State, list[Card]] = defaultdict(list)
    more: dict[State, int] = {}
    open_ = con.execute(f"{_CARDS} WHERE t.level = ? AND t.state NOT IN ('done', 'cancelled') {_IN_ORDER}", (level,))
    for row in open_:
        found[State(row["state"])].append(_card(row, works))
    for state in _FINISHED:
        shown_ = max(LATEST, most.get(state, 0))
        rows = con.execute(f"{_CARDS} WHERE t.level = ? AND t.state = ? {_LATEST_FIRST}", (level, state, shown_))
        found[state] = [_card(row, works) for row in rows]
        query = "SELECT count(*) FROM ticket WHERE level = ? AND state = ?"
        more[state] = con.execute(query, (level, state)).fetchone()[0] - len(found[state])
    return tuple(Column(state.value, tuple(found[state]), more.get(state, 0)) for state in ORDER if found[state])


_CARDS = """
SELECT t.id, t.state, (SELECT title FROM version WHERE ticket = t.id ORDER BY number DESC LIMIT 1) AS title,
  (SELECT count(*) FROM ticket WHERE parent = t.id AND state = 'done') AS done,
  (SELECT count(*) FROM ticket WHERE parent = t.id AND state <> 'cancelled') AS children,
  (SELECT count(*) FROM chat_message WHERE ticket = t.id) AS comments
FROM ticket t JOIN ticket e ON e.id = t.epic
"""
_IN_ORDER = "ORDER BY e.priority, e.id, t.id"
_LATEST_FIRST = "ORDER BY t.step DESC, t.id LIMIT ?"


def _card(row: Row, works: Works) -> Card:
    ticket: int = row["id"]
    wait = works.waits.get(ticket)
    return Card(
        id=ticket,
        title=row["title"],
        state=row["state"],
        who=works.who.get(ticket, ()),
        waits_for=None if wait is None else wait.text,
        waits_for_you=wait is not None and wait.for_you,
        done=row["done"],
        children=row["children"],
        comments=row["comments"],
    )


# ---- who works, and what waits ---------------------------------------------------------------------------------------


def works_of(con: Connection | None, now: datetime, *, runs: bool) -> Works:
    """`runs`: whether the project does. Otherwise nobody works, whatever is saved. What is halted still is."""
    if con is None:
        return Works({}, {})
    above = {id: (parent, epic) for id, parent, epic in con.execute(_OPEN)}
    who: defaultdict[int, list[str]] = defaultdict(list)
    by_the_swarm: defaultdict[int, list[int]] = defaultdict(list)  # on what, by that and by what is above it
    halted: defaultdict[int, list[tuple[str, int]]] = defaultdict(list)  # who, and on what
    for ticket, employee, is_halted in con.execute(_WORKS):
        for one in dict.fromkeys((ticket, *(id for id in above[ticket] if id is not None))):
            if is_halted:
                halted[one].append((employee, ticket))
            if employee == SWARM and runs:
                by_the_swarm[one].append(ticket)
            elif employee != SWARM and runs and employee not in who[one]:
                who[one].append(employee)
    waits: dict[int, Wait] = {}
    asks: defaultdict[int, list[int]] = defaultdict(list)  # by what is above them
    for one in waiting(con, MACHINES, refused(con)):
        waits[one.ticket] = found = wait_of(con, one, now)
        if found.for_you:
            for id in {id for id in above[one.ticket] if id not in (None, one.ticket)}:
                asks[id].append(one.ticket)
    for ticket in above:
        if ticket in asks and not (ticket in waits and waits[ticket].for_you):
            waits[ticket] = Wait(f"Waits for your answer on {listed(asks[ticket])}", True)
        elif ticket in waits and waits[ticket].for_you:
            pass
        elif ticket in halted:
            names, on = {name for name, _ in halted[ticket]}, [one for _, one in halted[ticket]]
            what = f"{names.pop()} is" if len(names) == 1 else "Work is"
            waits[ticket] = Wait(f"{what} halted on {listed(on, ticket)}")
        elif ticket in by_the_swarm:
            waits[ticket] = Wait(f"The swarm works on {listed(by_the_swarm[ticket], ticket)}")
        elif ticket in who:
            waits.pop(ticket, None)
    return Works({ticket: tuple(names) for ticket, names in who.items()}, waits)


_OPEN = "SELECT id, parent, epic FROM ticket WHERE state NOT IN ('done', 'cancelled')"
_WORKS = """SELECT w.ticket, w.employee,
    EXISTS (SELECT 1 FROM halted h JOIN run r ON r.id = h.run WHERE r.work = w.id AND h.ended IS NULL) AS halted
  FROM work w JOIN ticket t ON t.id = w.ticket
  WHERE w.ended IS NULL AND t.state NOT IN ('done', 'cancelled') ORDER BY w.id"""


def wait_of(con: Connection, one: Waiting, now: datetime) -> Wait:
    if one.reason.startswith(BUG):
        return Wait(one.reason)
    if one.facts is None:
        return Wait("Waits for a model")
    facts, me = one.facts, one.facts.ticket
    yours = waits_for_you(facts)
    if me.kind == WAIT and yours is not None:
        command = con.execute("SELECT command FROM current_place WHERE task = ?", (me.id,)).fetchone()[0]
        return Wait(f"Waits for: {shown.what_it_waits_for(con, me.id)}", command is None)  # else it's looked for
    if yours is not None:
        return Wait(f"Waits for your {'yes' if yours == 'agreement' else yours}", True)
    if one.not_before is not None and one.not_before > now:
        return Wait(f"Tries again at {shown.as_time(one.not_before, now)}")
    if me.state == State.BLOCKED and one.role == COLLEAGUES:
        what = "an approval" if me.blocked_by == "needs-approval" else "an answer"
        return Wait(f"Waits for {what} on the merge request")
    return Wait(_for_whom(facts, one))


def _for_whom(facts: Facts, one: Waiting) -> str:
    me = facts.ticket
    if one.role == CODER or one.role == SWARM and (me.level, me.state) == (Level.EPIC, State.READY):
        return "Waits for a free coder"
    if one.role == SWARM:
        return "Waits for the swarm"
    if one.role in NAMES:
        return f"Waits for the {NAMES[one.role]}"
    others = {Level.TASK: _of_task, Level.STORY: _of_story, Level.EPIC: _of_epic}[me.level](facts)
    return others or f"Waits: {one.reason.partition(';')[0]}"


def _of_task(facts: Facts) -> str | None:
    me = facts.ticket
    if me.state == State.READY and not builds_on_done(facts):
        return _for([on for on in sorted(me.builds_on) if facts.tickets[on].state != State.DONE])
    if me.in_release and facts.epic.state != State.RELEASE:
        return f"Waits for the release of #{me.epic}"
    if me.kind == MERGE:
        return "Waits for its turn in the release"
    busy = [task.id for task in facts.tasks if task.state in CODING]
    first = min(facts.answered, default=me.id)
    return _for(busy) or (None if first == me.id else _for([first]))


def _of_story(facts: Facts) -> str | None:
    me = facts.ticket
    if me.state == State.PRODUCT_REVIEW:  # the epic is reviewed as a whole
        return f"Waits for the {NAMES[PRODUCT_MANAGER]}"
    if me.state in (State.BACKLOG, State.READY):
        return _for([me.epic])
    return _for([task.id for task in facts.tasks_of(me.id) if task.state not in FINAL])


def _of_epic(facts: Facts) -> str | None:
    me = facts.ticket
    if me.state in (State.CI, State.RELEASE) and not me.turn:
        return f"Waits for its turn in {'CI' if me.state == State.CI else 'the release'}"
    below = [one for one in facts.tickets.values() if one.parent == me.id and one.state not in FINAL]
    return _for([one.id for one in below if one.in_release == (me.state == State.RELEASE)])


def _for(tickets: list[int]) -> str | None:
    return f"Waits for {listed(tickets)}" if tickets else None


def listed(tickets: Sequence[int], itself: int | None = None) -> str:
    """`itself`: the ticket on whose page or card this is."""
    names = ["it" if ticket == itself else f"#{ticket}" for ticket in tickets[:MOST_NAMES]]
    if len(tickets) > MOST_NAMES:
        names[MOST_NAMES - 1 :] = [f"{len(tickets) - MOST_NAMES + 1} more"]
    return in_words(names)
