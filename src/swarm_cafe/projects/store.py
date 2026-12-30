"""The databases of a swarm: the shared one, with the projects and `#help`, and how that of a project is opened."""

import sqlite3
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import IO, Literal

from swarm_cafe.chat import saving, search
from swarm_cafe.chat.reading import Place
from swarm_cafe.chat.team import ASSISTANT, HELP, HUMAN
from swarm_cafe.core.steps import known, new_event
from swarm_cafe.core.told import TOLD
from swarm_cafe.home import Home, ProjectHome
from swarm_cafe.store.db import OlderSchema, Store, reading
from swarm_cafe.store.migrating import MigrationFailed, NoCopy, bring_up_to_date, latest_copy
from swarm_cafe.store.versions import SHARED_CHAIN, Chain, NewerSchema, OtherSchema, WithdrawnSchema

OUTAGE = "outage "  # how the key of what you're told about one begins
OVER = "over "  # and before that key, once it's over

type ProjectState = Literal["importing", "import_failed", "ready", "needs_remote", "wrong", "archived", "deleting"]


class Refusal(Exception):
    """What's wrong and what to do about it, a line for each problem."""


@dataclass(frozen=True)
class Known:
    """What is saved about a project."""

    name: str
    state: ProjectState
    why: str | None
    since: datetime


@dataclass(frozen=True)
class AccountRefused:
    """What is saved about a provider that can't be used now."""

    provider: str
    reason: Literal["usage_limit", "sign_in"]
    until: datetime | None  # None: until somebody signs in again, or nobody knows it
    since: datetime
    sign_in: str  # the SHA-256 of the one that was refused
    model: str | None = None  # that was refused
    effort: str | None = None
    told: bool = False  # you know it


# ---- the shared one -------------------------------------------------------------------------------------------------


class SharedStore:
    """Only the thread of the outer loop uses it."""

    def __init__(self, store: Store, clock: Callable[[], datetime]):
        self._store = store
        self._clock = clock

    @property
    def store(self) -> Store:
        """For the chat of `#help` (help.py)."""
        return self._store

    def close(self) -> None:
        self._store.close()

    # the projects

    def projects(self) -> dict[str, Known]:
        with self._store.transaction() as con:
            return projects(con)

    def comes_to(self, project: str, state: ProjectState, why: str | None = None) -> Known:
        """The same again changes nothing, so `since` stays too."""
        query = """INSERT INTO project (name, state, why, since) VALUES (?, ?, ?, ?) ON CONFLICT (name) DO UPDATE
            SET state = excluded.state, why = excluded.why, since = excluded.since
            WHERE state <> excluded.state OR why IS NOT excluded.why"""
        with self._store.transaction() as con:
            con.execute(query, (project, state, why, self._clock().isoformat()))
        return self.projects()[project]

    def forget(self, project: str) -> None:
        with self._store.transaction() as con:
            con.execute("DELETE FROM project WHERE name = ?", (project,))

    # what you've asked for on the website

    def begins(self, order: str) -> bool:
        """Whether it's the first time. When the swarm was killed in the middle of it, it comes again."""
        with self._store.transaction() as con:
            if known(con, f"order-{order}") is not None:
                return False
            new_event(con, self._clock().isoformat(), f"order-{order}")
        return True

    # the accounts

    def accounts(self) -> list[AccountRefused]:
        """Those that can't be used."""
        with self._store.transaction() as con:
            return accounts(con)

    def save_account(self, one: AccountRefused) -> None:
        until = None if one.until is None else one.until.isoformat()
        values = (one.provider, one.reason, until, one.since.isoformat(), one.sign_in, one.model, one.effort)
        with self._store.transaction() as con:
            con.execute(
                """INSERT OR REPLACE INTO account (provider, reason, until, since, sign_in, model, effort, told)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (*values, int(one.told)),
            )

    def forget_account(self, provider: str) -> None:
        """It can be used again."""
        with self._store.transaction() as con:
            con.execute("DELETE FROM account WHERE provider = ?", (provider,))

    # #help

    def tell(self, key: str, text: str) -> bool:
        """What you have to know about the swarm, once for each key. False: you were told already."""
        with self._store.transaction() as con:
            if known(con, f"{TOLD}{key}") is not None:
                return False
            event = new_event(con, self._clock().isoformat(), f"{TOLD}{key}")
            saving.add(con, event, ASSISTANT, Place(HELP), text, told=key)
        return True

    def told(self, key: str) -> int:
        """The number of the message with which you were told this."""
        with self._store.transaction() as con:
            message = told(con, key)
        assert message is not None
        return message

    def outages(self) -> dict[str, str]:
        with self._store.transaction() as con:
            return outages(con)

    def answers(self, key: str) -> list[str]:
        """What you wrote in the thread that began with telling you this."""
        with self._store.transaction() as con:
            query = """SELECT m.text FROM chat_message t JOIN chat_message m ON m.thread = t.thread
                WHERE t.told = ? AND m.author = ? ORDER BY m.id"""
            return [text for (text,) in con.execute(query, (key, HUMAN))]

    def talked(self, about: str, since: str) -> list[tuple[str, str]]:
        """Who wrote what in the threads whose key begins with `about`: the swarm and you, but nobody who answered.
        `since`: how the key begins after which they count."""
        with self._store.transaction() as con:
            query = """SELECT m.author, m.text FROM chat_message t JOIN chat_message m ON m.thread = t.thread
                WHERE substr(t.told, 1, ?) = ? AND (m.id = t.id OR m.author = ?) AND t.id > coalesce(
                  (SELECT max(id) FROM chat_message WHERE substr(told, 1, ?) = ?), 0) ORDER BY m.id"""
            return [tuple(row) for row in con.execute(query, (len(about), about, HUMAN, len(since), since))]

    def help(self) -> list[tuple[str, str]]:
        """Who wrote what there, the first message first."""
        with self._store.transaction() as con:
            query = "SELECT author, text FROM chat_message WHERE channel = ? ORDER BY id"
            return [tuple(row) for row in con.execute(query, (HELP,))]


def told(con: sqlite3.Connection, key: str) -> int | None:
    """None: you weren't."""
    row = con.execute("SELECT id FROM chat_message WHERE told = ?", (key,)).fetchone()
    return None if row is None else row["id"]


def projects(con: sqlite3.Connection) -> dict[str, Known]:
    rows = con.execute("SELECT name, state, why, since FROM project ORDER BY name")
    return {row["name"]: Known(row["name"], row["state"], row["why"], _time(row["since"])) for row in rows}


def accounts(con: sqlite3.Connection) -> list[AccountRefused]:
    query = "SELECT provider, reason, until, since, sign_in, model, effort, told FROM account ORDER BY provider"
    return [
        AccountRefused(
            *(row["provider"], row["reason"], None if row["until"] is None else _time(row["until"])),
            *(_time(row["since"]), row["sign_in"], row["model"], row["effort"], bool(row["told"])),
        )
        for row in con.execute(query)
    ]


def outages(con: sqlite3.Connection) -> dict[str, str]:
    """The keys of those that aren't over as far as you were told, and what you were told."""
    query = """SELECT told, text FROM chat_message m WHERE substr(told, 1, ?) = ?
        AND NOT EXISTS (SELECT 1 FROM chat_message WHERE told = ? || m.told) ORDER BY id"""
    return {key: text for key, text in con.execute(query, (len(OUTAGE), OUTAGE, OVER))}


def shared_store(
    home: Home,
    lock: IO[str],
    clock: Callable[[], datetime],
    say: Callable[[str], None],
    chain: Chain = SHARED_CHAIN,
    on_commit: Callable[[], None] = lambda: None,
) -> SharedStore:
    """Brought to the tables of this version first. The caller has its lock. `on_commit`: as for `Store.open`. Raises
    `Refusal`."""
    path = home.shared_database
    with usable(path, home.copies, home, chain):
        _bring(path, home.copies, clock(), say, search.refill_messages, chain, "The shared database")
        return SharedStore(Store.open(path, on_commit=on_commit, lock=lock, chain=chain), clock)


# ---- that of a project ----------------------------------------------------------------------------------------------


def migrated_store(
    home: ProjectHome,
    lock: IO[str],
    now: datetime,
    say: Callable[[str], None],
    chain: Chain,
    stop: threading.Event | None = None,
    on_commit: Callable[[], None] = lambda: None,
) -> Store:
    """The database of a project, brought to the tables of this version first. The caller has its lock. `stop`: once
    it's set, a migration that hasn't ended changes nothing. `on_commit`: as for `Store.open`."""

    def refill(con: sqlite3.Connection) -> None:
        search.refill(con)
        if stop is not None and stop.is_set():
            raise InterruptedError("the swarm was stopped")

    with usable(home.database, home.copies, home.of, chain):
        _bring(home.database, home.copies, now, say, refill, chain, "The database")
        return Store.open(home.database, on_commit=on_commit, lock=lock, chain=chain)


def _bring(
    path: Path,
    copies: Path,
    now: datetime,
    say: Callable[[str], None],
    refill: Callable[[sqlite3.Connection], None],
    chain: Chain,
    what: str,
) -> None:
    try:
        done = bring_up_to_date(path, copies, now, refill=refill, chain=chain)
    except NoCopy as none:
        raise Refusal(f"{none}. Make sure that there is room for a copy, and start it again") from None
    except MigrationFailed as failed:
        how = "If the disk is full, make room and start it again. Otherwise go on with the version you had before"
        raise Refusal(f"{failed}. {how}. The copy from before is {failed.copy}") from None
    if done is not None:
        say(
            f"{what} was brought from version {done.before} to {done.after}. "
            f"The copy from before is {done.copy}. It's kept until you remove it."
        )


@contextmanager
def usable(database: Path, copies: Path, home: Home, chain: Chain) -> Generator[None]:
    """What can be wrong with a database, and what to do about it."""
    try:
        yield
    except OtherSchema as other:
        raise Refusal(other_version(copies, home, other, chain)) from None
    except sqlite3.Error as error:
        how = put_back(database)
        raise Refusal(f"{database} can't be opened: {error}. {how[0].upper()}{how[1:]}") from None


@contextmanager
def only_reading(database: Path, copies: Path, home: Home, chain: Chain) -> Generator[sqlite3.Connection | None]:
    """What is saved there, without its lock. None: no swarm has made it yet. Raises `Refusal`."""
    if not database.exists():
        yield None
        return
    try:
        with reading(database, chain) as con:
            yield con
    except OtherSchema as other:
        raise Refusal(other_version(copies, home, other, chain)) from None
    except sqlite3.Error as error:
        how = f"Try it again, or {put_back(database)}"
        raise Refusal(f"{database} can't be read: {error}. {how}") from None


def other_version(copies: Path, home: Home, other: OtherSchema, chain: Chain) -> str:
    remove = f"remove the namespace and everything in it with `swarmcafe remove --namespace {home.namespace}`"
    match other:
        case OlderSchema():
            return f"{other} Run `swarmcafe serve{home.option}` first, which copies it and brings it up to date"
        case NewerSchema():
            return str(other)
        case WithdrawnSchema():
            copy = latest_copy(copies, chain.numbers())
            which = f"The copy is {copy}" if copy else f"There is none in {copies}. Without one, {remove}"
            return f"{other}. {which}"
        case _:
            return f"{other} Use the version that made it, or {remove}"


def put_back(database: Path) -> str:
    """SQLite would mix a copy with what these files have of the database before it."""
    return f"put back a copy that works, and remove {database}-wal and {database}-shm"


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text)
