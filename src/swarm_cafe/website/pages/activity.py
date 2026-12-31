"""Everything that is for you, in all projects and in #help: messages, and tickets that wait for you.

Each message is an item of its own. That of a ticket that waits is the one with which you were asked, so it stays where
it is in the list once you have answered. What is new comes only from what you have read, as in the channels.
"""

import re
import sqlite3
from collections import Counter
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal
from urllib.parse import quote

from swarm_cafe.chat import reading
from swarm_cafe.chat.reading import Place
from swarm_cafe.chat.saving import Post, React, Seen
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.chat.text import without_signs
from swarm_cafe.core import shown
from swarm_cafe.core.told import refused
from swarm_cafe.core.waiting import can_wait_for_you, waiting
from swarm_cafe.projects.store import OUTAGE, Refusal, accounts, outages, projects
from swarm_cafe.website.data import ActivityPage, Item, ThreadOpened, TicketOpened
from swarm_cafe.website.pages.board import Wait, wait_of
from swarm_cafe.website.pages.chat import Coming, coming, thread_opened
from swarm_cafe.website.pages.read import IMPORTS, Read, number
from swarm_cafe.website.pages.ticket import ticket_opened
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.types import PRODUCT_MANAGER, WAIT, Level, State

MOST = 100  # so many items are sent, and more on demand. What waits for you is always sent
LONG = 300  # characters of a message
TICKET = "ticket-"  # before the number of a ticket in an address, where a message has only its number
IN_HELP = "-"  # stands for #help where a project would be. One can be called `help`, and none can be called this
_NOBODY_WORKS = ("archived", "deleting")
_IMPORT_FAILED = re.compile(r"import_failed (.+) since \S+", re.DOTALL)
_ACCOUNT = re.compile(r"account (\S+) (\S+) since (\S+)")
_NOT_SIGNED_IN = re.compile(r"(?:no account for \S+ since|no provider since|damaged sign-ins) (.*)")


def activity_page(read: Read, project: str | None, what: str | None, most: int | None) -> ActivityPage | None:
    """`what`: the opened item, a message or a ticket of this project, or of `#help`. `most`: so many items at least.
    None: there is no such item."""
    thread, ticket, message = None, None, None
    if what is not None:
        if what.startswith(TICKET):
            its = number(what.removeprefix(TICKET))
            ticket = None if project is None or its is None else ticket_opened(read, project, its)
        elif (message := number(what)) is not None:
            thread, ticket = _where(read, project, message)
        if thread is None and ticket is None:
            return None
    most = max(MOST, most or 0)
    every = items(read, most)
    sent = tuple(one for at, one in enumerate(every) if at < most or one.waits_for_you)
    opened = None if what is None else _address(project, what)["id"]
    more = len(sent) < len(every) or _are_older(every, most)
    return ActivityPage("activity", sent, more, opened, message, thread, ticket)


def _are_older(every: Sequence[Item], most: int) -> bool:
    """Whether a database has more messages for you than it was asked for."""
    messages = (one for one in every if not one.id.rpartition("/")[2].startswith(TICKET))
    return any(count > most for count in Counter(one.project for one in messages).values())


def _where(read: Read, project: str | None, message: int) -> tuple[ThreadOpened | None, TicketOpened | None]:
    con = read.shared() if project is None else read.project(project)
    place = None if con is None else reading.place_of(con, message)
    if place is None:
        return None, None
    if place.ticket is not None:
        return None, None if project is None else ticket_opened(read, project, place.ticket)
    assert place.channel is not None and place.thread is not None
    return thread_opened(read, project, place.channel, place.thread), None


def items(read: Read, most: int = MOST) -> list[Item]:
    """Of all projects and `#help`, the newest first: at least the latest `most`, and all that wait for you."""
    if (shared := read.shared()) is None:
        return []
    found = _of_help(read, shared, most)
    for one in projects(shared).values():
        if one.state in _NOBODY_WORKS:
            continue
        try:
            found += _of_project(read, one.name, most)
        except Refusal, sqlite3.Error:  # its own pages say why
            pass
    return sorted(found, key=lambda one: datetime.fromisoformat(one.at), reverse=True)


# ---- how much is new ------------------------------------------------------------------------------------------------


def count_new(read: Read, project: str | None) -> int:
    """So many items of this project are new, or of `#help`. This is asked for all projects with every page, so it
    looks at no ticket. It needs none: what is new is always a message."""
    if project is None:
        con, left = read.shared(), list[Coming]()
    else:
        known = read.known(project)
        if known is None or known.state in (*_NOBODY_WORKS, *IMPORTS):
            return 0
        con, left = coming(read, project)
    if con is None:
        return 0
    until = _read_up_to(left)
    if not until:
        return con.execute(f"SELECT count(*) {_FOR_YOU} AND {_UNREAD}").fetchone()[0]
    rows = con.execute(f"SELECT m.id, m.channel, m.thread, m.ticket {_FOR_YOU} AND {_UNREAD}")
    return sum(not _is_read(until, message, Place(*place)) for message, *place in rows)


type _Until = dict[Place, int]


def _read_up_to(left: Sequence[Coming]) -> _Until:
    """What you have read, as far as the project hasn't taken that in."""
    until: _Until = {}
    for one in left:
        if isinstance(one.given, Seen):
            until[one.given.place] = max(until.get(one.given.place, 0), one.given.until)
    return until


def _is_read(until: _Until, message: int, place: Place) -> bool:
    begins = message == place.thread
    return message <= until.get(place, 0) or begins and message <= until.get(Place(place.channel), 0)


# Messages of others that tag you, that answer in a thread after you've written there, that are on a ticket, or with
# which code tells you something. Of one that was corrected, only the correction.
_FOR_YOU = f"""FROM chat_message m
  LEFT JOIN (SELECT thread, min(id) AS first, max(id) AS last FROM chat_message
    WHERE author = '{HUMAN}' AND thread IS NOT NULL GROUP BY thread) w ON w.thread = m.thread
  LEFT JOIN chat_seen s ON s.thread = m.thread
  LEFT JOIN chat_seen c ON c.ticket = m.ticket
  WHERE m.author <> '{HUMAN}' AND (m.ticket IS NOT NULL OR m.told IS NOT NULL OR m.id <> m.thread AND m.id > w.first
      OR EXISTS (SELECT 1 FROM chat_tag WHERE message = m.id AND employee = '{HUMAN}'))
    AND NOT EXISTS (SELECT 1 FROM chat_message WHERE replaces = m.id)"""
_UNREAD = "m.id > coalesce(s.until, c.until, 0)"


# ---- the messages ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Message:
    id: int
    place: Place
    author: str
    text: str
    told: str | None
    at: str
    new: bool
    tags_you: bool
    answered: bool  # you have written there since, or reacted to it


_MESSAGE = f"""SELECT m.id, m.channel, m.thread, m.ticket, m.author, m.text, m.told, {_UNREAD} AS new,
    (SELECT at FROM event WHERE id = m.id) AS at,
    EXISTS (SELECT 1 FROM chat_tag WHERE message = m.id AND employee = '{HUMAN}') AS tags_you,
    m.id < coalesce(w.last, (SELECT max(id) FROM chat_message WHERE ticket = m.ticket AND author = '{HUMAN}'), 0)
      OR EXISTS (SELECT 1 FROM chat_reaction WHERE message = m.id AND author = '{HUMAN}') AS answered
  {_FOR_YOU}"""


def _messages(
    con: sqlite3.Connection, left: Sequence[Coming], which: str, values: Mapping[str, object]
) -> list[_Message]:
    until = _read_up_to(left)
    wrote = {one.given.place for one in left if isinstance(one.given, Post)}
    reacted = {one.given.message for one in left if isinstance(one.given, React)}
    found: list[_Message] = []
    for row in con.execute(f"{_MESSAGE} {which}", values):
        id, place = row["id"], Place(row["channel"], row["thread"], row["ticket"])
        new = bool(row["new"]) and not _is_read(until, id, place)
        answered = bool(row["answered"]) or place in wrote or id in reacted
        what = (row["author"], row["text"], row["told"], row["at"])
        found.append(_Message(id, place, *what, new, bool(row["tags_you"]), answered))
    return found


def _latest(con: sqlite3.Connection, left: Sequence[Coming], most: int) -> dict[int, _Message]:
    """And one more, to know whether there are older ones."""
    return {one.id: one for one in _messages(con, left, "ORDER BY m.id DESC LIMIT :most", {"most": most + 1})}


def _tags(con: sqlite3.Connection, left: Sequence[Coming]) -> dict[int, _Message]:
    """Those that you haven't answered, however old they are."""
    which = f"AND m.id IN (SELECT message FROM chat_tag WHERE employee = '{HUMAN}') AND NOT answered"
    return {one.id: one for one in _messages(con, left, which, {}) if not one.answered}


def _item(project: str | None, one: _Message) -> Item:
    """As it is without anything that is known about its ticket."""
    return Item(
        **_address(project, str(one.id)),
        project=project,
        kind="message",
        at=one.at,
        title=_title(one),
        who=one.author,
        text=beginning(one.text),
        new=one.new,
        waits_for=None,
        waits_for_you=one.tags_you and not one.answered,
    )


def _address(project: str | None, what: str) -> dict[str, str]:
    its = project or IN_HELP
    return {"id": f"{its}/{what}", "opens": f"/activity/{quote(its, safe='')}/{what}"}


def _title(one: _Message) -> str:
    place = one.place
    if place.ticket is not None:
        return f"{'Mentioned you' if one.tags_you else 'Comment'} on #{place.ticket}"
    if one.tags_you:
        return f"Mentioned you in #{place.channel}"
    return f"{'Message' if one.id == place.thread else 'Thread'} in #{place.channel}"


def beginning(text: str) -> str:
    """On one line, without the signs of its formatting."""
    line = " ".join(without_signs(text[: 2 * LONG]).split())
    return line if len(line) <= LONG and len(text) <= 2 * LONG else f"{line[:LONG].rstrip()}…"


# ---- a project ------------------------------------------------------------------------------------------------------


def _of_project(read: Read, project: str, most: int) -> list[Item]:
    con, left = coming(read, project)
    if con is None:
        return []
    messages = _latest(con, left, most) | _tags(con, left)
    asked = _asked(con, read.now)
    others = {one.name for one in read.team(project).members if one.role != PRODUCT_MANAGER}
    about: dict[int, _Asked] = {}  # by the message
    alone: list[Item] = []
    for one in asked:
        message = next((it for it in _asking(con, left, one, others) if it.id not in about), None)
        if message is None:
            alone.append(_ticket_alone(con, project, one))
        else:
            messages[message.id] = message
            about[message.id] = one
    wrote = {one.given.place for one in left if isinstance(one.given, Post)}
    settled = _questions(con)
    found: list[Item] = []
    for id, message in messages.items():
        item = _item(project, message)
        if (its := about.get(id)) is not None:
            for_you = its.wait.for_you and not wrote & {message.place, Place(ticket=its.ticket)}
            title = item.title if message.place.ticket is None else f"{_ON[its.kind]} #{its.ticket}"
            item = replace(item, kind="ticket", title=title, waits_for=its.wait.text, waits_for_you=for_you)
        elif id in settled:  # somebody else has answered it, or it was passed on
            item = replace(item, waits_for_you=False)
        if message.told is not None and message.told.startswith("merged-"):
            item = _merged(con, item, int(message.told.removeprefix("merged-")))
        found.append(item)
    return [*found, *alone, *_merged_just_now(con, project)]


@dataclass(frozen=True)
class _Asked:
    """What you're asked about a ticket, or somebody else about an epic that is blocked."""

    ticket: int
    kind: Literal["agreement", "question", "approval", "wait"]
    question: int | None
    wait: Wait
    at: str


_ON = {"agreement": "Epic", "question": "Question on", "approval": "Release of", "wait": "Task"}
_ALONE = {"agreement": "Epic", "question": "Blocked", "approval": "Release", "wait": "Task"}


def _asked(con: sqlite3.Connection, now: datetime) -> list[_Asked]:
    found: list[_Asked] = []
    for one in waiting(con, MACHINES, refused(con), can_wait_for_you(con)):
        if one.facts is None:  # a model decides what you said
            continue
        me, wait = one.facts.ticket, wait_of(con, one, now)
        blocked = me.state == State.BLOCKED
        if wait.for_you or blocked and me.level == Level.EPIC:
            kind = "wait" if me.kind == WAIT else "agreement"
            if blocked:
                kind = "approval" if me.blocked_by == "needs-approval" else "question"
            question = None if one.facts.question is None or not blocked else one.facts.question.id
            found.append(_Asked(one.ticket, kind, question, wait, one.since.isoformat()))
    return found


def _asking(con: sqlite3.Connection, left: Sequence[Coming], one: _Asked, others: Set[str]) -> list[_Message]:
    """The messages with which it was asked, the best one first. `others`: whoever doesn't write epics."""
    if one.kind == "wait":
        return _messages(con, left, "AND m.told = :told", {"told": f"wait-{one.ticket}"})
    if one.kind != "agreement":
        which = """AND m.ticket = :ticket AND (m.id = :question OR m.told = :told OR m.told GLOB :told || '-*'
            OR m.id IN (SELECT id FROM passed_on WHERE question = :question)) ORDER BY m.id DESC"""
        given = {"ticket": one.ticket, "question": one.question, "told": f"question-{one.question}"}
        return _messages(con, left, which, given)
    # whoever wrote it asks for your yes in words of its own, where the epic comes from or on the epic itself
    which = """AND (m.ticket = :ticket OR m.thread = (SELECT h.thread FROM chat_epic e
          JOIN chat_message h ON h.id = e.message WHERE e.epic = :ticket))
        AND m.id > (SELECT max(v.event) FROM version v JOIN ticket t ON t.id = v.ticket
          WHERE t.epic = :ticket AND t.level <> 'task')
      ORDER BY tags_you DESC, m.id DESC"""
    return [its for its in _messages(con, left, which, {"ticket": one.ticket}) if its.author not in others]


def _questions(con: sqlite3.Connection) -> set[int]:
    """All that were ever asked. They wait for you as long as their ticket does, and not because they tag you."""
    rows = con.execute("SELECT id FROM result WHERE kind = 'question' UNION ALL SELECT id FROM passed_on")
    return {id for (id,) in rows}


def _ticket_alone(con: sqlite3.Connection, project: str, one: _Asked) -> Item:
    return _of_ticket(con, project, one.ticket, one.at, _ALONE[one.kind], one.wait)


def _of_ticket(con: sqlite3.Connection, project: str, ticket: int, at: str, title: str, wait: Wait | None) -> Item:
    """Nothing about it can be new, since only a message can be saved as read."""
    return Item(
        **_address(project, f"{TICKET}{ticket}"),
        project=project,
        kind="ticket",
        at=at,
        title=title,
        who=None,
        text=f"#{ticket} {shown.title(con, ticket)}",
        new=False,
        waits_for=None if wait is None else wait.text,
        waits_for_you=wait is not None and wait.for_you,
    )


def _merged(con: sqlite3.Connection, item: Item, epic: int) -> Item:
    return replace(item, kind="merged", title="Merged", who=None, text=f"#{epic} {shown.title(con, epic)}")


def _merged_just_now(con: sqlite3.Connection, project: str) -> list[Item]:
    """You're told in the next moment."""
    rows = con.execute(
        """SELECT t.id, v.at FROM ticket t JOIN event v ON v.id = t.step WHERE t.level = 'epic' AND t.state = 'done'
          AND NOT EXISTS (SELECT 1 FROM chat_message WHERE told = 'merged-' || t.id)"""
    )
    alone = [_of_ticket(con, project, epic, at, "Merged", None) for epic, at in rows]
    return [replace(one, kind="merged") for one in alone]


# ---- #help ----------------------------------------------------------------------------------------------------------


def _of_help(read: Read, con: sqlite3.Connection, most: int) -> list[Item]:
    """Only code tells you there about an import or an account, and it says with which key."""
    left: list[Coming] = []
    waits = _waits_in_help(read, con)
    messages = _latest(con, left, most) | _tags(con, left)
    messages |= {one.id: one for told in waits for one in _messages(con, left, "AND m.told = :told", {"told": told})}
    found: list[Item] = []
    for message in messages.values():
        item, told = _item(None, message), message.told or ""
        if (failed := _IMPORT_FAILED.fullmatch(told)) is not None:
            item = replace(item, kind="import", title=f"Import of {failed[1]}")
        elif _is_about_an_account(told):
            item = replace(item, kind="account", title="Account")
        if told in waits:
            item = replace(item, waits_for=waits[told], waits_for_you=True)
        found.append(item)
    return found


def _is_about_an_account(told: str) -> bool:
    return bool(_ACCOUNT.fullmatch(told) or _NOT_SIGNED_IN.fullmatch(told)) or told.startswith(f"{OUTAGE}sign-in ")


def _waits_in_help(read: Read, con: sqlite3.Connection) -> dict[str, str]:
    """What you were told and have to do something about, by its key. A limit that is used up resets by itself."""
    there = {name for name, one in projects(con).items() if one.state not in _NOBODY_WORKS}
    refuses = {(one.provider, one.reason, one.since.isoformat()) for one in accounts(con)}
    saved, out = str(read.home.sign_ins_saved()), outages(con)
    imports = {key for name in there if (key := _asks(read, name)) is not None}
    found: dict[str, str] = {}
    query = """SELECT m.told, EXISTS (SELECT 1 FROM chat_message WHERE thread = m.thread AND author = ?)
      FROM chat_message m WHERE m.told IS NOT NULL ORDER BY m.id"""
    for told, answered in con.execute(query, (HUMAN,)):
        if told in imports:
            if not answered:
                found[told] = "Waits for your answer"
        elif (account := _ACCOUNT.fullmatch(told)) is not None:
            if account[2] == "sign_in" and account.groups() in refuses:
                found[told] = "Waits for a new sign-in"
        elif (lacks := _NOT_SIGNED_IN.fullmatch(told)) is not None:
            if lacks[1] == saved:
                found[told] = "Waits for a sign-in"
        elif told in out and _is_about_an_account(told):
            found[told] = "Waits for a new sign-in"
    return found


def _asks(read: Read, project: str) -> str | None:
    """The key of what you were told about its import that failed, as long as that waits for your answer."""
    try:
        with read.home.project(project).importing.failed.open(encoding="utf-8") as file:
            return file.readline().rstrip("\n")
    except FileNotFoundError:  # none has failed, or it began again
        return None
