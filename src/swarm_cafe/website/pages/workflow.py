"""The workflow of the epics, stories or tasks, from the machine that is running, and the way of a ticket through it."""

import tomllib
from collections.abc import Mapping
from functools import cache
from pathlib import Path
from sqlite3 import Connection
from typing import Any

import swarm_cafe.workflow
from swarm_cafe.website.data import (
    LevelName,
    StateName,
    StateShown,
    TicketInWorkflow,
    TransitionShown,
    WorkflowPage,
)
from swarm_cafe.website.pages.read import Read
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.types import FINAL, Level, Machine, State, Transition

MEANINGS = Path(swarm_cafe.workflow.__file__).with_name("meanings.toml")
TICKETS = 50  # so many can be chosen, the open ones first


def workflow_page(read: Read, project: str, level: LevelName, ticket: int | None) -> WorkflowPage | None:
    """`ticket`: whose way is marked. None: there is no such ticket on this level."""
    con = read.project(project)
    its = None if con is None or ticket is None else _ticket(con, level, ticket)
    if ticket is not None and its is None:
        return None
    tickets = [] if con is None else _tickets(con, level)
    if its is not None and its not in tickets:
        tickets.append(its)
    way, since = ((), None) if con is None or its is None else _way(con, its.id)
    states, transitions = definition(level)
    return WorkflowPage(
        page="workflow",
        project=project,
        level=level,
        states=states,
        transitions=transitions,
        tickets=tuple(tickets),
        ticket=ticket,
        at=None if its is None else its.state,
        since=since,
        way=way,
    )


@cache
def definition(level: LevelName) -> tuple[tuple[StateShown, ...], tuple[TransitionShown, ...]]:
    """What is the same for every project and every ticket."""
    machine, said = MACHINES[Level(level)], _meanings()[level]
    states = tuple(StateShown(state.value, said["states"][state.value]["meaning"]) for state in machine.states)
    working = [state for state in machine.states if state not in FINAL | {State.BLOCKED}]
    transitions = tuple(
        _shown(machine, one, target, said["transitions"][one.name])
        for one in machine.transitions
        for target in (working if one.target is None else [one.target])  # back to where the ticket came from
    )
    return states, transitions


def _shown(machine: Machine, one: Transition, target: State, said: Mapping[str, str]) -> TransitionShown:
    in_order = [state for state in machine.states if state not in (State.BLOCKED, State.CANCELLED)]
    last = in_order[in_order.index(State.DONE) - 1]
    return TransitionShown(
        name=one.name,
        source=one.source.value,
        target=target.value,
        title=said["title"],
        applies=said["applies"],
        rare=target in (State.BLOCKED, State.CANCELLED) or (target == State.DONE and one.source != last),
        decided_by="model" if one.kind == "llm" else "swarm",
    )


@cache
def _meanings() -> Mapping[str, Any]:
    return tomllib.loads(MEANINGS.read_text(encoding="utf-8"))


_TICKET = """SELECT t.id, t.state, (SELECT title FROM version WHERE ticket = t.id ORDER BY number DESC LIMIT 1) AS title
  FROM ticket t WHERE t.level = ?"""


def _ticket(con: Connection, level: LevelName, ticket: int) -> TicketInWorkflow | None:
    row = con.execute(f"{_TICKET} AND t.id = ?", (level, ticket)).fetchone()
    return None if row is None else TicketInWorkflow(row["id"], row["title"], row["state"])


def _tickets(con: Connection, level: LevelName) -> list[TicketInWorkflow]:
    query = f"{_TICKET} ORDER BY t.state IN ('done', 'cancelled'), t.id DESC LIMIT ?"
    return [TicketInWorkflow(row["id"], row["title"], row["state"]) for row in con.execute(query, (level, TICKETS))]


def _way(con: Connection, ticket: int) -> tuple[tuple[StateName, ...], str | None]:
    """The states that it was in, the first one first, and since when it's in the last one."""
    query = """SELECT m.from_state, m.to_state, v.at FROM move m JOIN event v ON v.id = m.step
      WHERE m.ticket = ? ORDER BY m.step"""
    rows = con.execute(query, (ticket,)).fetchall()
    came = [row["at"] for row in rows if row["from_state"] != row["to_state"]]
    return tuple(row["to_state"] for row in rows), came[-1] if came else None
