"""Moves the tickets: asks their transitions, takes one at a time, and asks again until nothing moves.

It never asks a model. What one has to decide is saved as a question, and the answer is handed in like all other work.
"""

import json
import sqlite3
from collections.abc import Callable, Collection, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime
from functools import partial
from typing import Any

from statemachine.exceptions import TransitionNotAllowed

from swarm_cafe.chat import questions, waking
from swarm_cafe.chat.chat import Chat, Post, React, Seen
from swarm_cafe.chat.team import NOBODY, Team
from swarm_cafe.core import handin, releasing, runs, shown, told, waiting
from swarm_cafe.core.inputs import GivenUp, Input, MainMoved, NotAllowed, ReadyFromImport, Reorder, WriteEpic
from swarm_cafe.core.runs import Halted, NextTry, Run, Work
from swarm_cafe.core.shown import (
    Conflict,
    FailedGate,
    MainToBring,
    Merges,
    OpenEpic,
    Place,
    Release,
    Sending,
    Shown,
    Task,
)
from swarm_cafe.core.steps import Step, changed, insert, known, new_event, take
from swarm_cafe.core.told import BUG, Told
from swarm_cafe.core.waiting import LlmQuestion, Waiting
from swarm_cafe.store import facts as stored
from swarm_cafe.store.db import Refused, Store
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.choose import Choice, choose
from swarm_cafe.workflow.epic import not_agreed, waits_outside
from swarm_cafe.workflow.order import Repositories
from swarm_cafe.workflow.shared import unbuilt
from swarm_cafe.workflow.types import FINAL, ON_MERGE_REQUEST, WAIT, Facts, Level, Machine, State

# Comments that can be answered, and no model has said yet whether they ask something. One that is asked alone already
# stays so, whatever its ticket does
_UNDECIDED = """r.kind = 'comment' AND r.news IS NOT NULL AND r.asks IS NULL
  AND NOT EXISTS (SELECT 1 FROM llm_question q WHERE q.comment = r.id AND q.transitions = '[]')"""


# Reviews of which a model has to say how much they want changed, before anything is done about them
_UNSORTED = """r.kind = 'review' AND r.state = 'open' AND r.text <> '' AND r.size IS NULL
  AND t.state NOT IN ('done', 'cancelled') AND NOT EXISTS (SELECT 1 FROM llm_question q WHERE q.comment = r.id)"""


class _OnlyAsked(Exception):
    """Takes back what was only tried."""


class Core:
    """The only one that moves tickets. A new one asks every open ticket again."""

    def __init__(
        self,
        store: Store,
        clock: Callable[[], datetime],
        machines: Mapping[Level, Machine] = MACHINES,
        team: Team = NOBODY,
        repositories: Sequence[str] = (),
        needs: Mapping[str, Collection[str]] | None = None,
    ):
        """`repositories`: those of the project by their names. `needs`: which others each of them needs, as far as that
        is known."""
        self._store = store
        self._repositories = Repositories(repositories, needs)
        self._clock = clock
        self._machines = machines
        self._refused: set[int] = set()  # tickets whose step the database refused; only changed code can help
        self._turn_is_free = False  # an epic gave it up, without a step of its own
        self._quiet: set[int] = set()  # epics where nothing moves until something new comes in
        # what a model still has to decide holds up whoever answers the message that it's about
        deciding = partial(waiting.questions, machines=machines, refused=self._refused)
        self.chat = Chat(store, clock, team, self._quiet.clear, deciding, self._recorded)
        store.allow(move for machine in machines.values() for move in machine.moves())
        self._began_after = self.last_event()  # what failed before that is tried again

    # ---- what comes in ----------------------------------------------------------------------------------------------

    def hand_in(self, given: Input) -> int:
        """Saves it and gives back its number. It moves nothing yet. `NotAllowed` says why something isn't taken."""
        with self._recorded(given, lambda _: _ticket_of(given)), self._store.transaction() as con:
            event = self._save(con, given)
        self._quiet.clear()
        return event

    def ready_at_once(self, epic: WriteEpic, *, holds_up: bool) -> int:
        """An epic that needs no yes, saved together with that. Gives back its number. Again, it's the same one."""
        with self._recorded(epic, lambda _: None), self._store.transaction() as con:
            number = self._created(con, self._save(con, epic))[0]
            self._save(con, ReadyFromImport(id=f"{epic.id}-ready", ticket=number, holds_up=holds_up))
        self._quiet.clear()
        return number

    def take_news(self, connector: str, number: int, given: Input | None) -> None:
        """Saves what a connector's news with this number led to, and that it was read, or neither.

        `NotAllowed` says why it isn't taken. It was read all the same, so it never counts later.
        """
        refused: NotAllowed | None = None
        with self._recorded(given, lambda _: _ticket_of(given)), self._store.transaction() as con:
            if given is not None:
                con.execute("SAVEPOINT news")
                try:
                    self._save(con, given)
                except NotAllowed as error:
                    con.execute("ROLLBACK TO news")
                    refused = error
                con.execute("RELEASE news")
            query = "INSERT INTO connector_position VALUES (?, ?) ON CONFLICT DO UPDATE SET number = excluded.number"
            con.execute(query, (connector, number))
        self._quiet.clear()
        if refused is not None:
            raise refused

    def read_until(self, connector: str) -> int:
        """The number of the last news of this connector that was dealt with. 0: there was none yet."""
        with self._store.transaction() as con:
            row = con.execute("SELECT number FROM connector_position WHERE connector = ?", (connector,)).fetchone()
        return 0 if row is None else row[0]

    def _save(self, con: sqlite3.Connection, given: Input) -> int:
        """Gives back its number, the first one when it's known already."""
        if (first := known(con, given.id)) is not None:
            return first
        event = new_event(con, self._now(), given.id)
        handin.save(con, event, given, self._machines, self._repositories)
        questions.write(con, event, self.chat.team, given)
        return event

    @contextmanager
    def _recorded(
        self, given: Input | Post | React | Seen | Told | None, about: Callable[[sqlite3.Connection], int | None]
    ) -> Generator[None]:
        """What the database refuses is a bug, and is saved with the ticket it was about, if there is one."""
        try:
            yield
        except (Refused, sqlite3.IntegrityError) as error:
            if given is not None:
                with self._store.transaction() as con:
                    ticket = about(con)
                    if con.execute("SELECT 1 FROM ticket WHERE id = ?", (ticket,)).fetchone():
                        assert ticket is not None
                        self._record(con, ticket, error, type(given).__name__, asdict(given))
            raise

    def refusals(self, given: Input) -> tuple[str, ...]:
        """Everything that `hand_in` wouldn't take this for. Nothing is saved."""
        try:
            with self._store.transaction() as con:
                handin.save(con, new_event(con, self._now(), given.id), given, self._machines, self._repositories)
                raise _OnlyAsked
        except NotAllowed as error:
            return error.problems
        except _OnlyAsked, Refused, sqlite3.IntegrityError:  # what the database refuses is said by `hand_in`
            return ()

    def created(self, event: int) -> list[int]:
        """The tickets that were created with what was handed in, in the order it named them."""
        with self._store.transaction() as con:
            return self._created(con, event)

    def _created(self, con: sqlite3.Connection, event: int) -> list[int]:
        query = "SELECT ticket FROM move WHERE step = ? AND name = 'created' ORDER BY ticket"
        return [row[0] for row in con.execute(query, (event,))]

    def _load(self, con: sqlite3.Connection, ticket: int) -> Facts:
        return stored.load(con, ticket, self._repositories)

    # ---- moving -----------------------------------------------------------------------------------------------------

    def step_once(self, ticket: int) -> Step | None:
        """Takes one step with this ticket, if one is possible. What a model has to decide is saved as a question."""
        if ticket in self._refused:
            return None
        facts: Facts | None = None
        choice: Choice | None = None
        try:
            with self._store.transaction() as con:
                self._give_turn(con, ticket)
                facts = self._load(con, ticket)
                if facts.ticket.state in FINAL:
                    return None
                machine = self._machines[facts.ticket.level]
                choice = choose(machine, facts)
                if choice.taken is None:
                    if choice.clash:
                        raise Refused("a-clash-has-a-way-out")
                    if choice.open:
                        self._save_question(con, facts, choice)
                    return None
                event = new_event(con, self._now())
                step = take(con, event, machine, facts, choice, repositories=self._repositories)
        except (Refused, sqlite3.IntegrityError, TransitionNotAllowed) as error:
            if facts is None or choice is None:
                raise
            self._refuse(ticket, error, choice, facts)
            return None
        self._quiet.discard(step.epic)
        if step.ticket == step.epic:  # it may have given up its turn
            self._quiet.clear()
        return step

    def run_until_quiet(self) -> list[Step]:
        """Asks all open tickets until nothing moves any more."""
        steps: list[Step] = []
        while (step := self._next()) is not None:
            steps.append(step)
        self._ask_about_comments()
        return steps

    def _next(self) -> Step | None:
        with self._store.transaction() as con:
            order = [(ticket, epic) for ticket, epic in self._order(con) if epic not in self._quiet]
        for ticket, _ in order:
            step = self.step_once(ticket)
            if step is not None:
                return step
        if self._turn_is_free:  # those that were asked before that can take it
            self._turn_is_free = False
            self._quiet.clear()
            return self._next()
        self._quiet |= {epic for _, epic in order}
        return None

    def _order(self, con: sqlite3.Connection) -> list[tuple[int, int]]:
        """The open tickets in the order they are asked, each with its epic.

        First the ticket where something happened last, then its parent, its children, the tasks that build on it, the
        other tasks of its epic, the other epics in CI, and then all others. It only depends on what is saved, so it's
        the same after a crash.
        """
        last = con.execute(
            "SELECT id, ticket FROM step UNION ALL SELECT id, ticket FROM result ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if last is None:
            return []
        rows = con.execute(
            """SELECT t.id, t.epic FROM ticket t JOIN ticket e ON e.id = t.epic JOIN ticket l ON l.id = :last
              WHERE t.state NOT IN ('done', 'cancelled')
              ORDER BY CASE
                WHEN t.id = l.id THEN 0
                WHEN t.id = l.parent THEN 1
                WHEN t.parent = l.id THEN 2
                WHEN EXISTS (SELECT 1 FROM current_builds_on WHERE task = t.id AND other = l.id) THEN 3
                WHEN t.epic = l.epic AND t.level = 'task' THEN 4
                WHEN t.level = 'epic' AND t.state = 'release' THEN 5
                WHEN t.level = 'epic' AND t.state = 'ci' THEN 6
                ELSE 7
              END, e.priority, e.id, t.id""",
            {"last": last["ticket"]},
        )
        return [(row[0], row[1]) for row in rows]

    def _give_turn(self, con: sqlite3.Connection, ticket: int) -> None:
        """An epic that waits in the middle of its release gives up its turn, and takes the next one that is free.

        Otherwise the first one in CI gets it, unless it changes what one that has merged a part still has to merge.
        """
        row = con.execute("SELECT level, state, turn FROM ticket WHERE id = ?", (ticket,)).fetchone()
        if row is None or row["level"] != "epic":
            return
        if row["turn"]:
            if row["state"] == "release" and waits_outside(self._load(con, ticket)) is not None:
                self._turn(con, ticket, has_it=False)
                self._turn_is_free = True
            return
        if con.execute("SELECT 1 FROM ticket WHERE turn = 1").fetchone() is None and self._next_turn(con) == ticket:
            self._turn(con, ticket, has_it=True)

    def _turn(self, con: sqlite3.Connection, epic: int, *, has_it: bool) -> None:
        insert(con, "turn", id=new_event(con, self._now()), epic=epic, gives_up=int(not has_it))
        con.execute("UPDATE ticket SET turn = ? WHERE id = ?", (int(has_it), epic))

    def _next_turn(self, con: sqlite3.Connection) -> int | None:
        query = "SELECT id FROM ticket WHERE level = 'epic' AND {} ORDER BY priority, id"
        for (epic,) in con.execute(query.format("state = 'release'")).fetchall():
            if epic not in self._refused and waits_outside(self._load(con, epic)) is None:
                return epic
        held = self._still_to_merge(con)
        for (epic,) in con.execute(query.format("state = 'ci'")).fetchall():
            others = {other: there for other, there in held.items() if other != epic}
            if not others or releasing.held_up(changed(self._load(con, epic), self._repositories), others) is None:
                return epic
        return None

    def _still_to_merge(self, con: sqlite3.Connection) -> dict[int, list[str]]:
        """The repositories that each epic of which a part is merged still has to merge."""
        query = """SELECT id FROM ticket WHERE level = 'epic' AND state NOT IN ('done', 'cancelled')
          AND id IN (SELECT epic FROM half_way) ORDER BY priority, id"""
        epics = [row[0] for row in con.execute(query)]
        return {epic: releasing.left(self._load(con, epic), self._repositories) for epic in epics}

    # ---- models -----------------------------------------------------------------------------------------------------

    def questions(self) -> list[LlmQuestion]:
        """What a model has to decide now, in the order of the epics. `LlmAnswer` hands in what it says.

        A question whose ticket has moved on, or that something newer was said about, isn't there any more.
        """
        with self._store.transaction() as con:
            return waiting.questions(con, self._machines, self._refused)

    def _save_question(self, con: sqlite3.Connection, facts: Facts, choice: Choice) -> None:
        """Saves what a model has to decide, unless the same question is open already."""
        me = facts.ticket
        names = json.dumps(choice.open)
        there = con.execute(
            """SELECT 1 FROM llm_question q WHERE ticket = ? AND visit = ? AND about = ? AND transitions = ?
              AND NOT EXISTS (SELECT 1 FROM llm_answer WHERE question = q.id)""",
            (me.id, me.visit, facts.about, names),
        ).fetchone()
        if there is not None:
            return
        given: dict[str, Any] = {
            "said": [result.text for result in facts.results if result.kind == "agreement"],
            "question": self._what_was_asked(con, facts),
            "replies": [{"from": reply.role, "text": reply.text} for reply in facts.replies],
            "merge_request": [text for _, text in facts.new_requests],
            "comments": [comment for comment, _ in facts.new_requests],  # their IDs, in the same order
            "small": [text for comment, text in facts.requests if comment in facts.small],  # that is decided
            "findings": [finding.text for finding in facts.findings],
        }
        if facts.requests and set(choice.open) & set(ON_MERGE_REQUEST):
            given["epic"] = shown.what_it_says(con, me.epic)
        what: dict[str, int | str | None] = {"about": facts.about, "transitions": names, "given": json.dumps(given)}
        what["comment"] = self._comment_to_ask_about(con, facts, choice.open)
        insert(con, "llm_question", id=new_event(con, self._now()), ticket=me.id, visit=me.visit, **what)

    def _what_was_asked(self, con: sqlite3.Connection, facts: Facts) -> str | None:
        """Without a question: what a task waits for, since you were told that."""
        if facts.ticket.kind == WAIT:
            what = f"{shown.title(con, facts.ticket.id)}. {shown.what_it_waits_for(con, facts.ticket.id)}"
            return f"A task waits until this is there. Is it?\n\n{what}"
        return facts.question.text if facts.question else None

    def _comment_to_ask_about(self, con: sqlite3.Connection, facts: Facts, names: Sequence[str]) -> int | None:
        """The last comment on the merge request, when it's asked now whether it wants a change. So the model also says
        whether it asks something, unless it was asked that before."""
        if not facts.new_requests or not set(names) & set(ON_MERGE_REQUEST):
            return None
        query = f"SELECT id FROM change_request r WHERE id = ? AND {_UNDECIDED}"
        row = con.execute(query, (facts.new_requests[-1][0],)).fetchone()
        return None if row is None else row[0]

    def _ask_about_comments(self) -> None:
        """Whether each comment on a merge request asks something, where that isn't asked together with other things.
        And how much each review wants changed."""
        with self._store.transaction() as con:
            query = f"""SELECT r.id, r.epic, r.author || ': ' || r.text AS text, r.kind, t.visit FROM change_request r
                JOIN ticket t ON t.id = r.epic WHERE {_UNDECIDED} OR {_UNSORTED} ORDER BY r.id"""
            there = con.execute(query).fetchall()
            if not there:
                return
            asked = {one.comment for one in waiting.questions(con, self._machines, self._refused)}
            for row in there:
                if row["id"] in asked:
                    continue
                given: dict[str, Any] = {"said": [], "question": None, "replies": [], "findings": []}
                given["merge_request"] = [row["text"]]
                if row["kind"] == "review":
                    given["epic"] = shown.what_it_says(con, row["epic"])
                what = {"about": row["id"], "transitions": "[]", "given": json.dumps(given), "comment": row["id"]}
                who = {"ticket": row["epic"], "visit": row["visit"]}
                insert(con, "llm_question", id=new_event(con, self._now()), **who, **what)

    # ---- refusals ---------------------------------------------------------------------------------------------------

    def _refuse(self, ticket: int, error: Exception, choice: Choice, facts: Facts) -> None:
        """A step that isn't possible is a bug in the core. The ticket stays where it is, and says so."""
        name = choice.taken.name if choice.taken is not None else "clash"
        with self._store.transaction() as con:
            event = self._record(con, ticket, error, name, asdict(facts))
            reason = f"{BUG}: {name} would break {_broken(error)}"
            con.execute("UPDATE ticket SET waits_for = ?, waits_since = ? WHERE id = ?", (reason, event, ticket))
        self._refused.add(ticket)

    def _record(self, con: sqlite3.Connection, ticket: int, error: Exception, name: str, facts: Any) -> int:
        event = new_event(con, self._now())
        written = json.dumps(facts, default=_plain)
        insert(con, "refusal", id=event, ticket=ticket, assumption=_broken(error), transition=name, facts=written)
        return event

    # ---- waiting ----------------------------------------------------------------------------------------------------

    def waiting(self) -> list[Waiting]:
        """What each open ticket waits for that nobody is working on, in the order of the epics."""
        with self._store.transaction() as con:
            return waiting.waiting(con, self._machines, self._refused)

    # ---- what you have to know --------------------------------------------------------------------------------------

    def told(self, pages: str = "") -> list[Told]:
        """What you have to know now. `pages`: the address of the project's pages on the website."""
        with self._store.transaction() as con:
            stopped = waking.stopped(con, self.chat.team)
            return told.told(con, self._machines, self._refused, pages, self.chat.team, stopped)

    def next_try(self, *, question: int) -> NextTry:
        """Of a model that has to decide this, after runs that failed."""
        with self._store.transaction() as con:
            return runs.next_try(runs.failed(con, question, since=self._began_after))

    def last_event(self) -> int:
        """While it's the same, nothing has changed."""
        with self._store.transaction() as con:
            return con.execute("SELECT coalesce(max(id), 0) FROM event").fetchone()[0]

    # ---- work and runs ----------------------------------------------------------------------------------------------

    def work(self, ticket: int) -> Work | None:
        """The work on this ticket that hasn't ended. `take` ends that of a Ready task, and starts the next one."""
        with self._store.transaction() as con:
            return runs.open_work(con, ticket)

    def open_work(self) -> list[Work]:
        with self._store.transaction() as con:
            return runs.all_open_work(con)

    def open_runs(self) -> list[Run]:
        with self._store.transaction() as con:
            return runs.open_runs(con)

    def passed(self, gate: str, command: str, tree: str) -> bool:
        """Whether this gate, with this command, has passed on exactly this content before."""
        with self._store.transaction() as con:
            return runs.passed(con, gate, command, tree)

    def halted(self) -> list[Halted]:
        """The runs whose sessions can go on, the first one that was halted first."""
        with self._store.transaction() as con:
            return runs.halted(con)

    # ---- what is saved about a ticket --------------------------------------------------------------------------------

    def task(self, ticket: int) -> Task | None:
        """None: it's no task."""
        with self._store.transaction() as con:
            return shown.task(con, ticket)

    def open_epics(self) -> list[OpenEpic]:
        """In their order, with what the scheduler has to know about them."""
        with self._store.transaction() as con:
            return shown.open_epics(con)

    def blocked_by(self, ticket: int) -> str | None:
        """The transition that blocked it. None: it isn't Blocked."""
        with self._store.transaction() as con:
            return self._load(con, ticket).ticket.blocked_by

    def counts_as(self, ticket: int) -> State:
        """Its state, or the one that it was in before it was blocked."""
        with self._store.transaction() as con:
            return self._load(con, ticket).ticket.counts_as

    def is_final(self, ticket: int) -> bool:
        with self._store.transaction() as con:
            return shown.is_final(con, ticket)

    def shown(self, ticket: int) -> Shown | None:
        """All that somebody who works on it gets to see. None: there is no such ticket."""
        with self._store.transaction() as con:
            return shown.shown(con, ticket)

    def place(self, ticket: int) -> Place | None:
        """Where a ticket is. None: there is no such ticket."""
        with self._store.transaction() as con:
            return shown.place(con, ticket)

    def not_agreed(self, epic: int) -> str | None:
        """What you haven't said yes to in this epic. It doesn't start before that."""
        with self._store.transaction() as con:
            return not_agreed(self._load(con, epic))

    def conflict(self, epic: int) -> Conflict | None:
        """The one with main that the product manager has to solve now."""
        with self._store.transaction() as con:
            return shown.conflict(con, epic)

    def agreed_changes(self, epic: int) -> dict[int, str]:
        """What somebody wants changed on the merge request, with who it is, by its number. You've agreed to it, and the
        stories don't say it yet."""
        with self._store.transaction() as con:
            return {one.id: f"{one.author}: {one.text}" for one in self._load(con, epic).to_write}

    def main_to_bring(self, task: int) -> MainToBring | None:
        """The version of main that comes in with this task. None: it's not for a conflict with main."""
        with self._store.transaction() as con:
            return shown.main_to_bring(con, task)

    def main(self) -> str | None:
        """The latest version of main that was handed in. None: there was none yet."""
        with self._store.transaction() as con:
            return shown.main(con)

    def main_can_come_in(self, epic: int, conflict: Conflict) -> bool:
        """Whether this conflict is all that is left, once its protected files are solved."""
        with self._store.transaction() as con:
            facts = self._load(con, epic)
        others = tuple(finding for finding in facts.findings if finding.id != conflict.finding)
        return set(conflict.files) == set(conflict.protected) and unbuilt(replace(facts, findings=others)) is None

    def epic_commit(self, epic: int) -> str | None:
        """The commit that an epic is now. None: nothing is on its branch yet."""
        with self._store.transaction() as con:
            return shown.epic_commit(con, epic)

    def release(self, epic: int) -> Release | None:
        """What may be merged of an epic in Release. None: it isn't there."""
        with self._store.transaction() as con:
            return shown.release(con, epic)

    def merges(self, epic: int) -> Merges:
        """What it still has to merge, and how."""
        with self._store.transaction() as con:
            facts = self._load(con, epic)
        left = releasing.left(facts, self._repositories)
        return Merges(
            alone=not facts.release_tasks and len(changed(facts, self._repositories)) < 2,
            half_way=facts.half_way,
            left=tuple(left),
            again=tuple(name for name in left if name in facts.ever_merged),
            on_their_own=tuple(releasing.on_their_own(facts, self._repositories)),
        )

    def approved_there(self, epic: int) -> tuple[str, bool] | None:
        """What was said last about the approvals on its merge requests: for which commit, and whether they are there.
        None: nothing that still counts."""
        with self._store.transaction() as con:
            last = self._load(con, epic).on_merge_request
        return None if last is None or last.sha is None else (last.sha, bool(last.ok))

    def visit(self, ticket: int) -> int:
        """Since when it's in its state. The number is another one each time that it comes there."""
        with self._store.transaction() as con:
            return con.execute("SELECT visit FROM ticket WHERE id = ?", (ticket,)).fetchone()[0]

    def built_since(self, epic: int) -> int:
        """The step that brought it to In Progress last. The number is another one each time that it goes back there."""
        with self._store.transaction() as con:
            query = "SELECT coalesce(max(step), 0) FROM move WHERE ticket = ? AND to_state = 'in_progress'"
            return con.execute(query, (epic,)).fetchone()[0]

    def waits_for_colleagues(self, epic: int) -> bool:
        """Whether it isn't merged without an approval on its merge request."""
        with self._store.transaction() as con:
            return con.execute("SELECT approval FROM ticket WHERE id = ?", (epic,)).fetchone()[0] == "merge_request"

    def contents(self, epic: int) -> tuple[str, tuple[tuple[str, str | None], ...]]:
        """The epic's title, and those of its tasks that were built, each with its repository. None: the first one."""
        with self._store.transaction() as con:
            return shown.contents(con, epic)

    def listed_fixes(self, epic: int) -> list[str]:
        """What CI fixed itself in this epic, as far as a result says so."""
        with self._store.transaction() as con:
            return shown.listed_fixes(con, epic)

    def passed_ci(self, epic: int, commit: str) -> bool:
        """Whether this commit has ever passed CI for the epic."""
        with self._store.transaction() as con:
            query = "SELECT 1 FROM result WHERE ticket = ? AND kind = 'ci' AND ok = 1 AND sha = ?"
            return con.execute(query, (epic, commit)).fetchone() is not None

    def failed_suite(self, epic: int, tree: str) -> FailedGate | None:
        """What failed last in this visit of CI, if it was on exactly this content."""
        with self._store.transaction() as con:
            return shown.failed_suite(con, epic, tree)

    def failures_there(self, epic: int) -> int:
        """How often the project's CI has failed in this visit."""
        with self._store.transaction() as con:
            return shown.failures_there(con, epic)

    def wrong_tests(self, ticket: int, tests: Mapping[int, tuple[str, ...]]) -> list[str]:
        """Why a commit that names these tests, by their rules, would be refused."""
        with self._store.transaction() as con:
            return handin.wrong_tests(con, self._load(con, ticket), tests)

    # ---- what is sent to other services -----------------------------------------------------------------------------

    def send(self, id: str, kind: str, ticket: int, *, again: bool = False, **values: Any) -> Mapping[str, Any]:
        """Saves what is about to be sent, and gives it back. `sent` follows once it has arrived.

        What was saved with this ID before counts, so that it's the same after a crash. With `again` the new values do.
        """
        with self._store.transaction() as con:
            row = con.execute("SELECT payload FROM outbox WHERE id = ?", (id,)).fetchone()
            payload = {"ticket": ticket, **values}
            if row is None:
                event = new_event(con, self._now())
                insert(con, "outbox", id=id, event=event, kind=kind, payload=json.dumps(payload))
            elif not again:
                return json.loads(row["payload"])
            else:
                query = "UPDATE outbox SET payload = ?, sent_at = NULL, given_up = NULL WHERE id = ?"
                con.execute(query, (json.dumps(payload), id))
            return payload

    def saved(self, id: str) -> Mapping[str, Any] | None:
        """What was saved with this ID, whether it has arrived or not."""
        with self._store.transaction() as con:
            row = con.execute("SELECT payload FROM outbox WHERE id = ?", (id,)).fetchone()
        return None if row is None else json.loads(row["payload"])

    def sent(self, id: str) -> None:
        """It has arrived, even if it was given up meanwhile."""
        with self._store.transaction() as con:
            query = "UPDATE outbox SET sent_at = ?, given_up = NULL WHERE id = ? AND sent_at IS NULL"
            con.execute(query, (self._now(), id))

    def not_sent(self, id: str) -> None:
        """The answer was no, so nothing has arrived. It can be sent again, with new values."""
        with self._store.transaction() as con:
            query = "UPDATE outbox SET given_up = ? WHERE id = ? AND sent_at IS NULL AND given_up IS NULL"
            con.execute(query, (new_event(con, self._now()), id))

    def is_known(self, id: str) -> bool:
        """Whether something with this ID was handed in."""
        with self._store.transaction() as con:
            return known(con, id) is not None

    def sending(self, kind: str) -> list[Sending]:
        """What was saved, wasn't given up, and hasn't arrived as far as anybody knows."""
        with self._store.transaction() as con:
            return shown.sending(con, kind)

    def _now(self) -> str:
        return self._clock().isoformat()


def _ticket_of(given: Input | None) -> int | None:
    if given is None or isinstance(given, MainMoved | Reorder | GivenUp):
        return None
    return given.ticket


def _broken(error: Exception) -> str:
    """The assumption that a refused step would have broken."""
    return error.assumption if isinstance(error, Refused) else str(error)


def _plain(value: object) -> object:
    if isinstance(value, frozenset | set):
        return sorted(value)  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"{value!r} can't be saved")
