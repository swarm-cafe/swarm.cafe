"""What happened to a ticket, in words: its own steps, those of what is below it, and the runs that worked on it."""

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from swarm_cafe.runner.commands import NAMES
from swarm_cafe.runner.record import CUT
from swarm_cafe.website.data import Happened
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.types import (
    CI_AGENT,
    CODER,
    COLLEAGUES,
    DEV_LEAD,
    OWNER,
    PRODUCT_MANAGER,
    QA_LEAD,
    SWARM,
    Level,
    State,
)

YOU = "You"
_FROM_A_MODEL = {
    (level, one.name) for level, machine in MACHINES.items() for one in machine.transitions if one.kind == "llm"
}


@dataclass(frozen=True)
class _Move:
    step: int
    name: str
    source: str
    target: str
    before: int  # the ticket's step before this one
    caused_by: str  # the transition that was taken
    caused_on: int  # and the ticket that took it


@dataclass(frozen=True)
class _Did:
    """Who did something, and in which run. Without a name, the text has to be a whole sentence."""

    who: str | None = None
    run: int | None = None


@dataclass(frozen=True)
class _Said:
    text: str
    by: _Did = _Did()
    note: str | None = None
    can_be_cut: bool = False  # only what /api/output finds again by its event


def history(con: sqlite3.Connection, ticket: int) -> list[Happened]:
    """The first one first. `run` is the run's number."""
    return _History(con, ticket).all()


def called(role: str | None) -> str:
    """An employee whose name isn't saved, or whoever else has this role."""
    if role == OWNER:
        return YOU
    name = NAMES.get(role or "", (role or "somebody").replace("_", " "))
    return name[0].upper() + name[1:]


def _whom(role: str) -> str:
    there = {OWNER: "you", COLLEAGUES: "your colleagues", SWARM: "the swarm"}
    return there.get(role) or f"the {NAMES.get(role, role.replace('_', ' '))}"


class _History:
    def __init__(self, con: sqlite3.Connection, ticket: int):
        self.con = con
        self.ticket = ticket
        row = con.execute("SELECT level, epic, parent FROM ticket WHERE id = ?", (ticket,)).fetchone()
        self.level, self.epic, self.parent = Level(row[0]), int(row[1]), row[2]

    def all(self) -> list[Happened]:
        found: list[tuple[int, _Said]] = []
        moves = self._moves()
        for move in moves:
            said = self._of(move)
            if said.by.run is None and (self.level, move.name) in _FROM_A_MODEL:
                said = replace(said, by=replace(said.by, run=self._model(move)))
            found.append((move.step, said))
        born = moves[0].step if moves else 0
        found += [
            *self._below({move.step for move in moves if move.target == State.CANCELLED}, born),
            *self._changes(born),
            *self._passed_on(),
            *self._notes(),
        ]
        times = {id: _time(at) for id, at in self._times([event for event, _ in found])}
        dated = [(times[event], event, said) for event, said in found]
        dated += self._runs({said.by.run for _, said in found})
        dated.sort(key=lambda one: one[:2])
        return [_happened(*one) for one in dated]

    def _times(self, events: list[int]) -> list[tuple[int, str]]:
        query = "SELECT id, at FROM event WHERE id IN (SELECT value FROM json_each(?))"
        return [(id, at) for id, at in self.con.execute(query, (json.dumps(events),))]

    def _one(self, query: str, *values: object) -> sqlite3.Row | None:
        return self.con.execute(query, values).fetchone()

    # ---- its own steps ----

    def _moves(self) -> list[_Move]:
        rows = self.con.execute(
            """SELECT m.step, m.name, m.from_state, m.to_state, s.name, s.ticket
              FROM move m JOIN step s ON s.id = m.step
              WHERE m.ticket = ? ORDER BY m.step""",
            (self.ticket,),
        ).fetchall()
        steps = [0, *(row[0] for row in rows)]
        return [
            _Move(row[0], row[1], row[2], row[3], before, row[4], row[5])
            for row, before in zip(rows, steps, strict=False)
        ]

    def _of(self, move: _Move) -> _Said:
        words: dict[str, Callable[[_Move], _Said]] = {
            "created": self._created,
            "cancel": self._cancelled,
            "ask": self._asked,
            "needs-approval": self._asked,
            "needs-explanation": self._asked,
            "interfered": self._asked,
            "answered": self._answered,
            "merged-by-hand": self._merged_by_hand,
            "take": self._taken,
        }
        if move.name in words:
            return words[move.name](move)
        name = move.name.removesuffix("-half-way").removesuffix("-while-waiting")
        by_role = _BY_A_ROLE.get((self.level, name)) or _BY_A_ROLE.get((None, name))
        if by_role is not None:
            role, text = by_role
            on = self.epic if self.level == Level.STORY else self.ticket
            return _Said(text, self._worker(on, role, move))
        if name in _BY_YOUR_ANSWER:
            return _Said(_BY_YOUR_ANSWER[name], self._replier(move))
        if name in _ON_THE_MERGE_REQUEST:
            return _Said("asked for a change on the merge request", self._colleague(move))
        if name == "ci-passed":  # whoever ran it only started the suite
            return _Said("CI passed", replace(self._worker(self.ticket, CI_AGENT, move), who=None))
        text = _WITHOUT_ANYBODY.get((self.level, name)) or _WITHOUT_ANYBODY.get((None, name))
        return _Said(text or f"It went on from {_state(move.source)} to {_state(move.target)}")

    def _created(self, move: _Move) -> _Said:
        if move.caused_by not in ("created", "cancel"):
            return _Said("It was planned for the release")
        if self.level == Level.TASK:
            return _Said("planned it", self._during(move.step, DEV_LEAD))
        return _Said("wrote it", self._during(move.step, PRODUCT_MANAGER))

    def _cancelled(self, move: _Move) -> _Said:
        if move.caused_by == "merged-by-hand":
            return _Said("It was cancelled, since somebody else merged the epic")
        if move.caused_on != self.ticket:
            query = "SELECT 1 FROM move WHERE step = ? AND ticket = ? AND to_state = 'cancelled'"
            if self._one(query, move.step, move.caused_on) is not None:
                return _Said(f"It was cancelled together with #{move.caused_on}")
            return _Said("It was cancelled, since the release was planned anew")  # by the dev lead or the swarm
        query = "SELECT role, id FROM result WHERE ticket = ? AND kind = 'cancel' AND id <= ? ORDER BY id DESC LIMIT 1"
        asked = self._one(query, self.ticket, move.step)
        if asked is None:
            return _Said("It was cancelled, since nothing of it is left")
        return _Said("cancelled it", _Did(YOU) if asked[0] == OWNER else self._during(asked[1], asked[0]))

    def _taken(self, move: _Move) -> _Said:
        row = self._one("SELECT id, employee FROM work WHERE id = ?", move.step)
        if row is None:
            return _Said("began to build it", self._worker(self.ticket, CODER, move))
        first = self._one("SELECT min(id) FROM run WHERE work = ?", row[0])
        return _Said("began to build it", _Did(row[1], None if first is None else first[0]))

    def _merged_by_hand(self, move: _Move) -> _Said:
        row = self._one("SELECT who FROM merged_by_hand WHERE epic = ?", self.epic)
        return _Said("merged it outside of the swarm", _Did("Somebody" if row is None else row[0]))

    # ---- questions ----

    def _asked(self, move: _Move) -> _Said:
        row = self._one(
            """SELECT role, employee, asked, text FROM result
              WHERE ticket = ? AND kind = 'question' AND late = 0 AND id <= ? ORDER BY id DESC LIMIT 1""",
            self.ticket,
            move.step,
        )
        if row is None:
            return _Said("It can't go on before a question is answered")
        role, employee, asked, text = row
        if role == SWARM:
            whom = _whom(asked)
            verb = "were" if asked in (OWNER, COLLEAGUES) else "was"
            return _Said(f"{whom[0].upper()}{whom[1:]} {verb} asked", note=text)
        by = self._worker(self.ticket, role, move)
        return _Said(f"asked {_whom(asked)}", by if employee is None else replace(by, who=employee), text)

    def _answered(self, move: _Move) -> _Said:
        row = self._reply(move)
        if row is None:
            return _Said("There is a reply, so it goes on")
        return _Said("replied", self._replier(move), row["text"])

    def _reply(self, move: _Move) -> sqlite3.Row | None:
        query = """SELECT id, role, employee, text FROM result
          WHERE ticket = ? AND kind = 'reply' AND late = 0 AND id BETWEEN ? AND ? ORDER BY id DESC LIMIT 1"""
        return self._one(query, self.ticket, move.before, move.step)

    def _replier(self, move: _Move) -> _Did:
        row = self._reply(move)
        if row is None or row["role"] == OWNER:
            return _Did(YOU)
        by = self._during(row["id"], row["role"])
        return by if row["employee"] is None else replace(by, who=row["employee"])

    def _colleague(self, move: _Move) -> _Did:
        query = "SELECT author FROM change_request WHERE epic = ? AND id <= ? ORDER BY id DESC LIMIT 1"
        row = self._one(query, self.epic, move.step)
        return _Did("Somebody" if row is None else row[0])

    # ---- who did it ----

    def _worker(self, ticket: int, role: str, move: _Move) -> _Did:
        """Whoever did the last work of this role on that ticket, since this one moved before."""
        row = self._one(
            """SELECT w.id, w.employee, (SELECT max(id) FROM run WHERE work = w.id) FROM work w
              WHERE w.ticket = ? AND w.role = ? AND w.id <= ? AND coalesce(w.ended, w.id) >= ?
              ORDER BY w.id DESC LIMIT 1""",
            ticket,
            role,
            move.step,
            move.before,
        )
        return _Did(called(role)) if row is None else _Did(row[1], row[2])

    def _during(self, event: int, role: str, employee: str | None = None) -> _Did:
        """Whoever worked in this role on something of the epic just then, or talked in the chat. `employee`: only that
        one, when it's saved who it was."""
        rows = self.con.execute(
            """SELECT w.employee, (SELECT max(id) FROM run WHERE work = w.id AND id <= :event) FROM work w
              JOIN ticket t ON t.id = w.ticket WHERE t.epic = :epic AND w.role = :role
                AND w.employee = coalesce(:employee, w.employee)
                AND w.id <= :event AND (w.ended IS NULL OR w.ended >= :event)""",
            {"epic": self.epic, "role": role, "event": event, "employee": employee},
        ).fetchall()
        rows = (
            rows
            or self.con.execute(
                """SELECT employee, id FROM run WHERE chat = 'session' AND role = :role AND id <= :event
              AND employee = coalesce(:employee, employee)
              AND (ended IS NULL OR ended >= (SELECT at FROM event WHERE id = :event))""",
                {"role": role, "event": event, "employee": employee},
            ).fetchall()
        )
        # of several, nobody knows which one
        return _Did(rows[0][0], rows[0][1]) if len(rows) == 1 else _Did(employee or called(role))

    def _model(self, move: _Move) -> int | None:
        query = "SELECT max(id) FROM run WHERE ticket = ? AND question IS NOT NULL AND id BETWEEN ? AND ?"
        row = self._one(query, self.ticket, move.before, move.step)
        return None if row is None else row[0]

    # ---- what is no step of its own ----

    def _below(self, cancelled: set[int], born: int) -> list[tuple[int, _Said]]:
        """`cancelled`: the steps in which the ticket itself was, with everything below it."""
        found: list[tuple[int, _Said]] = []
        rows = self.con.execute(
            """SELECT m.step, t.level, count(*), s.name FROM move m JOIN ticket t ON t.id = m.ticket
              JOIN step s ON s.id = m.step WHERE t.parent = ? AND m.from_state = '' AND m.step <> ?
              GROUP BY m.step, t.level ORDER BY m.step""",
            (self.ticket, born),
        ).fetchall()
        for step, level, count, name in rows:
            many = f"{count} {_many(level, count)}"
            if name not in ("created", "cancel"):
                found.append((step, _Said(f"{many} {'was' if count == 1 else 'were'} planned for the release")))
            elif level == Level.TASK:
                found.append((step, _Said(f"planned {many}", self._during(step, DEV_LEAD))))
            else:
                found.append((step, _Said(f"added {many}", self._during(step, PRODUCT_MANAGER))))
        rows = self.con.execute(
            """SELECT m.step, t.id, m.to_state,
                (SELECT title FROM version WHERE ticket = t.id ORDER BY number DESC LIMIT 1)
              FROM move m JOIN ticket t ON t.id = m.ticket
              WHERE t.parent = ? AND m.to_state IN ('done', 'cancelled') ORDER BY m.step, t.id""",
            (self.ticket,),
        ).fetchall()
        for step, ticket, state, title in rows:
            if step not in cancelled or state == "done":
                found.append((step, _Said(f"#{ticket} {title} {'is done' if state == 'done' else 'was cancelled'}")))
        return found

    def _changes(self, born: int) -> list[tuple[int, _Said]]:
        rows = self.con.execute("SELECT event FROM version WHERE ticket = ? AND number > 1", (self.ticket,)).fetchall()
        role = DEV_LEAD if self.level == Level.TASK else PRODUCT_MANAGER
        what = "changed the plan" if self.level == Level.TASK else "changed what it says"
        return [(event, _Said(what, self._during(event, role))) for (event,) in rows if event != born]

    def _passed_on(self) -> list[tuple[int, _Said]]:
        rows = self.con.execute(
            """SELECT p.id, p.by_role, p.to_role, p.text FROM passed_on p JOIN result q ON q.id = p.question
              WHERE q.ticket = ?""",
            (self.ticket,),
        ).fetchall()
        found: list[tuple[int, _Said]] = []
        for event, by, to, why in rows:
            if by == SWARM:
                found.append((event, _Said(f"The question went on to {_whom(to)}", note=why)))
            else:
                who = _Did(YOU) if by == OWNER else self._during(event, by)
                found.append((event, _Said(f"passed the question on to {_whom(to)}", who, why)))
        return found

    def _notes(self) -> list[tuple[int, _Said]]:
        rows = self.con.execute("SELECT id, role, employee, text FROM note WHERE ticket = ?", (self.ticket,)).fetchall()
        return [
            (event, _Said("attached a note", self._during(event, role, employee), text, can_be_cut=True))
            for event, role, employee, text in rows
        ]

    def _runs(self, linked: set[int | None]) -> list[tuple[datetime, int, _Said]]:
        """Those that no step is about, and each that didn't get to its end, with the reason."""
        rows = self.con.execute(
            """SELECT r.id, r.employee, r.role, r.started, r.ended, r.how, r.question,
                coalesce(r.why, (SELECT text FROM result WHERE id = w.ended AND kind = 'failure')) AS why
              FROM run r LEFT JOIN work w ON w.id = r.work WHERE r.ticket = ? ORDER BY r.id""",
            (self.ticket,),
        ).fetchall()
        found: list[tuple[datetime, int, _Said]] = []
        for row in rows:
            broke_off = row["how"] in ("failed", "interrupted")
            if row["id"] in linked and not broke_off:
                continue
            by = _Did(row["employee"], row["id"])
            why = f": {row['why']}" if row["why"] else ""
            if row["question"] is not None:
                by = replace(by, who=None)
                text = "A model reads what was written about it"
                if row["ended"] is not None:
                    text = (
                        f"A model couldn't decide what was meant{why}" if broke_off else "A model read what was written"
                    )
            elif row["ended"] is None:
                text = "is working on it"
            else:
                text = {"failed": f"couldn't finish{why}", "interrupted": f"was stopped{why}"}.get(
                    row["how"], "worked on it"
                )
            found.append((_time(row["ended"] or row["started"]), row["id"], _Said(text, by)))
        return found


def _happened(at: datetime, event: int, said: _Said) -> Happened:
    run = None if said.by.run is None else str(said.by.run)
    note, all_note = said.note, None
    if said.can_be_cut and note is not None and len(note) > CUT:
        note, all_note = note[:CUT], event
    return Happened(at.isoformat(), said.by.who, said.text, run, note, all_note)


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _state(name: str) -> str:
    return name.replace("_", " ") or "nowhere"


def _many(level: str, count: int) -> str:
    one, more = {Level.STORY: ("story", "stories")}.get(Level(level), ("task", "tasks"))
    return one if count == 1 else more


# A level of None stands for all of them
_BY_A_ROLE: dict[tuple[Level | None, str], tuple[str, str]] = {
    (Level.EPIC, "started"): (PRODUCT_MANAGER, "compared it with main, and the work on it began"),
    (Level.TASK, "built"): (CODER, "finished building it"),
    (None, "product-approved"): (PRODUCT_MANAGER, "approved it"),
    (None, "product-findings"): (PRODUCT_MANAGER, "asked for changes"),
    (None, "code-approved"): (DEV_LEAD, "approved the code"),
    (None, "code-findings"): (DEV_LEAD, "asked for changes"),
    (None, "qa-approved"): (QA_LEAD, "approved it"),
    (None, "qa-approved-to-ci"): (QA_LEAD, "approved it, and it's tested in CI next"),
    (None, "qa-findings"): (QA_LEAD, "asked for changes"),
    (None, "qa-findings-to-lead"): (QA_LEAD, "asked for changes that need a new plan"),
    (None, "ci-failed"): (CI_AGENT, "found something to fix in CI"),
}
_BY_YOUR_ANSWER = {
    "agreed": "said yes to it",
    "proposal-approved": "said yes to the improvement it comes from",
    "said-over": "said that it's there",
    "approved": "said yes to the merge",
    "changes-wanted": "asked for changes before the merge",
    "import-wanted": "said that the change is wanted",
    "drop-wanted": "said that the change isn't wanted",
    "reopen-wanted": "said that it goes on",
    "findings-accepted": "said that what is left can stay as it is",
}
_ON_THE_MERGE_REQUEST = ("mr-findings", "mr-changes-requested")
_WITHOUT_ANYBODY: dict[tuple[Level | None, str], str] = {
    (None, "ready-at-once"): "It can start at once, since it comes from an import",
    (Level.STORY, "started"): "The work on its epic began",
    (Level.EPIC, "built"): "Everything in it is finished, so it can be reviewed",
    (Level.STORY, "built"): "All its tasks are finished, so it can be reviewed",
    (None, "main-moved"): "It couldn't be merged like this, so CI runs again",
    (Level.EPIC, "merged"): "It's in main now",
    (Level.TASK, "merged"): "It's in the epic's branch now",
    (None, "repository-merged"): "It's in main now",
    (None, "merge-failed"): "It couldn't be merged like this, so it's built again",
    (None, "wait-over"): "What it waited for is there",
    (None, "mr-approved"): "It was approved on the merge request",
    (None, "review-withdrawn"): "The review that asked for changes was withdrawn",
    (None, "clash"): "Two things that don't fit together came at once, so the dev lead was asked how it goes on",
}
