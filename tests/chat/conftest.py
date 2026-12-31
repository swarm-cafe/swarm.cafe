"""A chat with a small team, beside a core with an epic, a story and a task."""

import itertools
import sqlite3
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import pytest

from swarm_cafe.chat import reading
from swarm_cafe.chat.chat import Chat, Place, Post, React, RunFacts, Seen
from swarm_cafe.chat.reading import Message
from swarm_cafe.chat.team import HUMAN, THREAD_MESSAGES, Team
from swarm_cafe.chat.waking import Call, SessionWait
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import RunEnded
from swarm_cafe.workflow.types import CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD
from tests.support.running import Running
from tests.support.world import World

PM, LEAD, ADA, QA = "product manager", "dev lead", "Ada", "QA lead"
ROLES = {PM: PRODUCT_MANAGER, LEAD: DEV_LEAD, ADA: CODER, QA: QA_LEAD}
CHANNELS = {"product": [PM], "dev": [LEAD, ADA, QA]}


class Talk:
    """Who says what where. A place is `#dev`, `#12` for ticket 12, a message of a thread, or `ticket`."""

    def __init__(self, running: Running, world: World | None = None):
        """`world`: the tickets that are there instead of an epic, a story and a task."""
        self.running = running
        self._ids = itertools.count(1)
        if world is None:
            world = World()
            self.epic = world.epic()
            self.story = world.story(self.epic)
            self.task = world.task(self.story)
        running.save(world)
        self.team(ROLES, CHANNELS)

    def team(self, roles: dict[str, str], channels: dict[str, list[str]]) -> None:
        """The swarm starts again with this team."""
        there = self.running
        there.core = Core(there.store, there._clock, there.machines, Team.of(roles, channels))

    @property
    def chat(self) -> Chat:
        return self.running.core.chat

    def id(self) -> str:
        return f"chat-{next(self._ids)}"

    @contextmanager
    def con(self) -> Generator[sqlite3.Connection]:
        with self.running.store.transaction() as con:
            yield con

    def place(self, where: str | int) -> Place:
        if where == "ticket":
            return Place(ticket=self.task)
        if isinstance(where, str):
            name = where.removeprefix("#")
            return Place(ticket=int(name)) if name.isdecimal() else Place(channel=name)
        with self.con() as con:
            place = reading.place_of(con, where)
        assert place is not None
        return place

    def says(self, author: str, where: str | int, text: str, **more: Any) -> int:
        return self.chat.hand_in(Post(self.id(), author, self.place(where), text, **more))

    def you(self, where: str | int, text: str, **more: Any) -> int:
        return self.says(HUMAN, where, text, **more)

    def react(self, author: str, message: int, emoji: str) -> int:
        return self.chat.hand_in(React(self.id(), author, message, emoji))

    def seen(self, where: str | int, until: int) -> int:
        return self.chat.hand_in(Seen(self.id(), self.place(where), until))

    def messages(self, where: str | int) -> list[Message]:
        place = self.place(where)
        with self.con() as con:
            return reading.messages(con, place)

    def new(self) -> list[int]:
        """What you haven't read in the channels."""
        with self.con() as con:
            return [message for _, _, message in reading.unread(con)]


THE_CODER = "coder"
FACTS = RunFacts(provider="claude", model="sonnet", effort="low", file="run.ndjson")
type How = Literal["handed_in", "failed", "interrupted"]


@dataclass(frozen=True)
class Played:
    calls: int


class Timed(Talk):
    """A chat whose clock only moves when a test moves it, with the runs that wake up and answer."""

    def __init__(self, running: Running, limit: int = THREAD_MESSAGES, world: World | None = None):
        self.now = datetime(2026, 1, 1, 9, tzinfo=UTC)
        self.limit = limit
        super().__init__(running, world)
        self.team(
            {PM: PRODUCT_MANAGER, LEAD: DEV_LEAD, THE_CODER: CODER, QA: QA_LEAD}, CHANNELS | {"dev": [LEAD, THE_CODER]}
        )

    def team(self, roles: dict[str, str], channels: dict[str, list[str]]) -> None:
        there = self.running
        self._team = (roles, channels)
        there.core = Core(there.store, lambda: self.now, there.machines, Team.of(roles, channels, self.limit))

    def restart(self) -> None:
        """As after a crash: what was open is ended, and is no try."""
        self.team(*self._team)
        for run in self.running.core.open_runs():
            if run.chat is not None:
                self.ends(run.id, "interrupted")

    def later(self, **time: float) -> None:
        self.now += timedelta(**time)

    def call(self) -> Call | None:
        return self.chat.call()

    def call_starts(self) -> int:
        return self.chat.start_call(self.id(), FACTS)

    def ends(self, run: int, how: How = "handed_in", chosen: Mapping[int, Sequence[str]] | None = None) -> None:
        """A call or a session. A call that isn't told whom it chose chose nobody."""
        why = None if how == "handed_in" else "It broke"
        ending = RunEnded(id=self.id(), run=run, how=how, why=why)
        kind = self.running.one("SELECT chat FROM run WHERE id = ?", run)
        if kind == "session":
            self.chat.end_session(run, ending)
            return
        covered = self.running.all("SELECT message FROM chat_shown WHERE run = ?", run)
        everyone = {message: () for (message,) in covered} | dict(chosen or {})
        self.chat.end_call(run, ending, everyone if how == "handed_in" else None)

    def a_call_ends(self, how: How = "handed_in", chosen: Mapping[int, Sequence[str]] | None = None) -> int:
        if self.call() is None:
            self.says(QA, "#general", "Hello")
        run = self.call_starts()
        self.ends(run, how, chosen)
        return run

    def waits(self, employee: str) -> SessionWait | None:
        return next((one for one in self.chat.sessions() if one.employee == employee), None)

    def awake(self) -> list[str]:
        """Who could start a session."""
        return [one.employee for one in self.chat.sessions()]

    def session(self, employee: str) -> int:
        """Starts one with all that is new for it."""
        there = self.waits(employee)
        assert there is not None, f"{employee} has no reason to wake up"
        return self.chat.start_session(self.id(), FACTS, employee, [message.id for message in there.messages])

    def play(self, messages: int, minutes: int, restart_after: int) -> Played:
        """Untagged messages of employees over several threads, with a call whenever one may start."""
        threads = [self.says(THE_CODER, "#dev", f"Thread {number}") for number in range(8)]
        self.a_call_ends()
        self.later(minutes=1)
        before = self.running.one("SELECT count(*) FROM run WHERE chat = 'call'")
        for number in range(messages):
            self.says([THE_CODER, LEAD][number % 2], threads[number % len(threads)], f"Message {number}")
            if number + 1 == restart_after:
                self.restart()
            there = self.call()
            if there is not None and (there.not_before is None or there.not_before <= self.now):
                self.a_call_ends()
            self.later(seconds=minutes * 60 / messages)
        return Played(self.running.one("SELECT count(*) FROM run WHERE chat = 'call'") - before)


@pytest.fixture
def chat(running: Running) -> Timed:
    return Timed(running)


@pytest.fixture
def talk(running: Running) -> Talk:
    return Talk(running)


@pytest.fixture
def database(tmp_path: Path) -> Path:
    """The one that `running` has open."""
    return tmp_path / "swarm.db"
