"""Reads what was written: threads, channels, the comments on tickets, and what is new for you.

It only needs a connection, so it also works beside the swarm.
"""

import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from swarm_cafe.chat.team import HUMAN, INSTRUCTIONS
from swarm_cafe.core.waiting import UsedAs


@dataclass(frozen=True)
class Place:
    """A new thread has only `channel`, a thread `channel` and `thread`, and the comments on a ticket `ticket`."""

    channel: str | None = None
    thread: int | None = None  # its first message
    ticket: int | None = None

    def __str__(self) -> str:
        if self.ticket is not None:
            return f"on ticket {self.ticket}"
        return f"in #{self.channel}" if self.thread is None else f"in thread {self.thread} of #{self.channel}"


@dataclass(frozen=True)
class Message:
    id: int
    author: str
    place: Place
    text: str
    replaces: int | None
    replaced_by: int | None  # the latest correction of it
    reactions: tuple[tuple[str, str], ...]  # who, and the emoji
    woken: tuple[str, ...]  # the employees that had to wake up for it, by a tag or for another reason
    at: datetime
    used_as: UsedAs | None = None  # what a ticket waited for
    used_for: int | None = None  # that ticket. It can be one below the epic that the message is on
    news: int | None = None  # the number of the news it's from, when it was asked on the epic's merge request
    run: int | None = None  # the one that wrote it


def place_of(con: sqlite3.Connection, message: int) -> Place | None:
    """The thread or the ticket it's in. None: there is no such message."""
    row = con.execute("SELECT channel, thread, ticket FROM chat_message WHERE id = ?", (message,)).fetchone()
    return None if row is None else Place(row["channel"], row["thread"], row["ticket"])


def messages(con: sqlite3.Connection, place: Place) -> list[Message]:
    """All of a thread, of a ticket's comments, or of a whole channel, the first one first."""
    if place.ticket is not None:
        return _messages(con, "WHERE m.ticket = ?", place.ticket)
    if place.thread is not None:
        return _messages(con, "WHERE m.thread = ?", place.thread)
    return _messages(con, "WHERE m.channel = ?", place.channel)


def written_on(con: sqlite3.Connection, ticket: int, after: int, reader: str) -> list[Message]:
    """What others have written on a ticket since this event, but for what you're told."""
    return _messages(con, "WHERE m.ticket = ? AND m.id > ? AND m.author <> ? AND m.told IS NULL", ticket, after, reader)


@dataclass(frozen=True)
class Replies:
    """To the first message of a thread."""

    count: int
    last: datetime
    who: tuple[str, ...]  # whoever wrote last first


def beginnings(con: sqlite3.Connection, channel: str, most: int, before: int | None) -> tuple[list[Message], bool]:
    """The messages that begin the latest threads of a channel, the first one first, and whether there are older ones.
    `before`: it's so many more than those from this one on."""
    older = "FROM chat_message WHERE channel = ? AND id = thread AND id < ?"
    end = _LAST if before is None else before
    query = f"SELECT min(id) FROM (SELECT id {older} ORDER BY id DESC LIMIT ?)"
    first = con.execute(query, (channel, end, most)).fetchone()[0]
    first = end if first is None else first
    more = con.execute(f"SELECT 1 {older} LIMIT 1", (channel, first)).fetchone() is not None
    return _messages(con, "WHERE m.channel = ? AND m.id = m.thread AND m.id >= ?", channel, first), more


def replies(con: sqlite3.Connection, threads: list[int]) -> dict[int, Replies]:
    """Of those that have some."""
    query = f"""SELECT m.thread, m.author, count(*), max(m.id) AS latest, v.at FROM chat_message m
      JOIN event v ON v.id = m.id WHERE m.thread {_IN} AND m.id <> m.thread
      GROUP BY m.thread, m.author ORDER BY latest DESC"""
    found: dict[int, Replies] = {}
    for thread, author, count, _, at in con.execute(query, (json.dumps(threads),)):  # `at` is that of the latest one
        known = found.get(thread, Replies(0, datetime.fromisoformat(at), ()))
        found[thread] = Replies(known.count + count, known.last, (*known.who, author))
    return found


def unread(con: sqlite3.Connection) -> list[tuple[str, int, int]]:
    """The channel, the thread and the number of each message in a channel that others wrote and you haven't
    read."""
    query = """SELECT m.channel, m.thread, m.id FROM chat_message m LEFT JOIN chat_seen s ON s.thread = m.thread
      WHERE m.channel IS NOT NULL AND m.author <> ? AND m.id > coalesce(s.until, 0) ORDER BY m.id"""
    return [(channel, thread, message) for channel, thread, message in con.execute(query, (HUMAN,))]


def answering(con: sqlite3.Connection, thread: int) -> list[tuple[str, int]]:
    """Who is working on an answer in this thread now, each with the number of the run."""
    query = """SELECT h.employee, h.run FROM chat_holds h JOIN run r ON r.id = h.run
      WHERE h.place = ? AND r.ended IS NULL ORDER BY h.run"""
    return [(employee, run) for employee, run in con.execute(query, (thread,))]


def linked_epics(con: sqlite3.Connection, place: Place) -> list[int]:
    """Those that come from this thread or from this ticket, the first one first."""
    rows = con.execute(
        """SELECT e.epic FROM chat_epic e JOIN chat_message m ON m.id = e.message
          WHERE m.thread = ? OR m.ticket = ? ORDER BY e.epic""",
        (place.thread, place.ticket),
    )
    return [epic for (epic,) in rows]


def instructions(con: sqlite3.Connection) -> list[str]:
    """What applies to every employee, the first one first. Of one that was corrected only the latest version."""
    first: dict[int, int] = {}  # of each message the one that its corrections began with
    latest: dict[int, str] = {}  # by that one
    query = "SELECT id, replaces, text FROM chat_message WHERE channel = ? ORDER BY id"
    for number, replaces, text in con.execute(query, (INSTRUCTIONS,)):
        first[number] = number if replaces is None else first[replaces]
        latest.pop(first[number], None)  # so the order is that of the latest versions
        latest[first[number]] = text
    return [*latest.values()]


def by_number(con: sqlite3.Connection, numbers: list[int]) -> dict[int, Message]:
    """Those of them that are there."""
    which = f"WHERE m.id {_IN}"
    return {message.id: message for message in _messages(con, which, json.dumps(numbers))}


_LAST = 2**63 - 1  # no message has this number
_IN = "IN (SELECT value FROM json_each(?))"  # there can be more numbers than a query may have values


def _messages(con: sqlite3.Connection, which: str, *values: object) -> list[Message]:
    query = f"""SELECT m.*, v.at, r.ticket AS used_for,
        (SELECT max(id) FROM chat_message WHERE replaces = m.id) AS replaced_by
      FROM chat_message m JOIN event v ON v.id = m.id LEFT JOIN result r ON r.id = m.id {which} ORDER BY m.id"""
    rows = con.execute(query, values).fetchall()
    numbers = (json.dumps([row["id"] for row in rows]),)
    reactions: defaultdict[int, list[tuple[str, str]]] = defaultdict(list)
    for message, author, emoji in con.execute(f"SELECT * FROM chat_reaction WHERE message {_IN}", numbers):
        reactions[message].append((author, emoji))
    woken: defaultdict[int, list[str]] = defaultdict(list)
    for message, employee in con.execute(
        f"SELECT message, employee FROM chat_wake WHERE dropped IS NULL AND message {_IN}", numbers
    ):
        woken[message].append(employee)
    return [
        Message(
            id=row["id"],
            author=row["author"],
            place=Place(row["channel"], row["thread"], row["ticket"]),
            text=row["text"],
            replaces=row["replaces"],
            replaced_by=row["replaced_by"],
            reactions=tuple(reactions[row["id"]]),
            woken=tuple(woken[row["id"]]),
            at=datetime.fromisoformat(row["at"]),
            used_as=row["used_as"],
            used_for=row["used_for"],
            news=row["news"],
            run=row["run"],
        )
        for row in rows
    ]
