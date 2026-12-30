"""Saves messages, reactions and what you have read, and refuses what isn't right with the reason."""

import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from swarm_cafe.chat import reading, search, settling, waking
from swarm_cafe.chat.reading import Place
from swarm_cafe.chat.team import GENERAL, HUMAN, INSTRUCTIONS, Team, without_tags
from swarm_cafe.chat.text import tags as tags_in
from swarm_cafe.core import handin
from swarm_cafe.core.inputs import NotAllowed, need
from swarm_cafe.core.steps import insert
from swarm_cafe.core.waiting import UsedAs
from swarm_cafe.store.db import empty


@dataclass(frozen=True)
class Post:
    id: str
    author: str  # `human` or the name of an employee
    place: Place
    text: str
    replaces: int | None = None  # the message it corrects
    run: int | None = None  # the one that writes it
    answers: int | None = None  # this message and no other one, as far as somebody outside of the swarm has asked it


@dataclass(frozen=True)
class React:
    id: str
    author: str
    message: int
    emoji: str


@dataclass(frozen=True)
class Seen:
    """You have read a thread, a ticket's comments, or what begins the threads of a channel, up to this message."""

    id: str
    place: Place
    until: int


def save(
    con: sqlite3.Connection, event: int, team: Team, given: Post | React | Seen, tagged: Sequence[str] = ()
) -> None:
    """Raises `NotAllowed` when what was read can't be taken. All others were seen by `check` before, which gave back
    who is `tagged`.
    """
    match given:
        case Post():
            quiet = (HUMAN, given.author)
            silent = given.place.channel == INSTRUCTIONS  # what you write there wakes nobody
            called = {name: name not in quiet and not silent for name in tagged}
            # what a ticket waits for is saved with it
            use = settling.settle(con, event, given.place, given.text, given.id) if given.author == HUMAN else None
            add(
                con,
                event,
                given.author,
                given.place,
                given.text,
                tags=called,
                used_as=None if use is None else use.used_as,
                replaces=given.replaces,
                run=given.run,
            )
            waking.wake(con, team, event, called, [name for name, wakes in called.items() if wakes])
            if given.run is not None:
                _answer_there(con, event, team, given, given.run)
        case React():
            con.execute(
                "INSERT INTO chat_reaction VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                (given.message, given.author, given.emoji),
            )
        case Seen():
            _seen(con, given)


def add(
    con: sqlite3.Connection,
    event: int,
    author: str,
    place: Place,
    text: str,
    *,
    tags: Mapping[str, bool] = {},
    told: str | None = None,
    used_as: UsedAs | None = None,
    replaces: int | None = None,
    run: int | None = None,
    news: int | None = None,
) -> None:
    """The message alone, whatever it leads to. `tags`: whom, and whether that wakes them up. `told`: its key.
    `news`: its number, when it comes from a merge request."""
    thread = event if place.channel is not None and place.thread is None else place.thread
    where = {"channel": place.channel, "thread": thread, "ticket": place.ticket}
    what = {"author": author, "text": text, "replaces": replaces, "run": run, "used_as": used_as, "told": told}
    what["news"] = news
    insert(con, "chat_message", id=event, **where, **what)
    for name, wakes in tags.items():
        insert(con, "chat_tag", message=event, employee=name, wakes=int(wakes))
    search.index_message(con, event, text)


def _answer_there(con: sqlite3.Connection, event: int, team: Team, given: Post, run: int) -> None:
    """What a session writes on an epic also answers what it was asked there from outside, each question once."""
    for asked in waking.unanswered(con, run):
        if asked.news is None or asked.place != given.place or given.answers not in (None, asked.id):
            continue
        assert given.place.ticket is not None
        text = without_tags(given.text, team)
        handin.reply(con, event, waking.answer_id(asked.news), given.place.ticket, asked.news, text)


def _seen(con: sqlite3.Connection, given: Seen) -> None:
    place = given.place
    need(place != Place(), "only a channel, a thread or a ticket is read up to a message")
    there = reading.place_of(con, given.until)
    if place.channel is not None and place.thread is None:
        need(there == Place(place.channel, given.until), f"message {given.until} begins no thread {place}")
        con.execute(
            """INSERT INTO chat_seen (thread, until) SELECT id, id FROM chat_message
              WHERE channel = ? AND thread = id AND id <= ? ON CONFLICT DO NOTHING""",
            (place.channel, given.until),
        )
        return
    need(there == place, f"message {given.until} isn't {place}")
    which = "thread" if place.ticket is None else "ticket"
    con.execute(
        f"""INSERT INTO chat_seen ({which}, until) VALUES (?, ?)
          ON CONFLICT ({which}) DO UPDATE SET until = max(until, excluded.until)""",
        (place.thread if place.ticket is None else place.ticket, given.until),
    )


# ---- what is refused ------------------------------------------------------------------------------------------------


def refusal(con: sqlite3.Connection | None, team: Team, given: Post | React) -> str | None:
    """Why this can't be taken, for who only reads. None: it can. Without a connection, nothing is saved yet."""
    if con is None:
        with empty() as con:
            return refusal(con, team, given)
    try:
        check(con, team, given)
    except NotAllowed as error:
        return str(error)
    return None


def check(con: sqlite3.Connection, team: Team, given: Post | React) -> list[str]:
    """Gives back the names of all who are tagged. Raises `NotAllowed` when this can't be taken."""
    _known(team, given.author)
    if isinstance(given, React):
        need(reading.place_of(con, given.message), f"there is no message {given.message} to react to")
        need(_is_emoji(given.emoji), f"{given.emoji!r} isn't an emoji, such as 👍")
        return []
    need(given.text.strip(), "the message is empty. It needs a text")
    place = given.place
    whole = (place.channel is None) != (place.ticket is None) and (place.thread is None or place.channel is not None)
    need(whole, "a message is in a channel, in a thread of one, or on a ticket")
    if place.ticket is not None:
        last = con.execute("SELECT max(id) FROM ticket").fetchone()[0]
        there = con.execute("SELECT 1 FROM ticket WHERE id = ?", (place.ticket,)).fetchone()
        need(there, f"there is no ticket {place.ticket}, {f'the last one is {last}' if last else 'there are none yet'}")
    else:
        _channel(con, team, given.author, place)
    if given.replaces is not None:
        _correction(con, given, given.replaces)
    tagged = _tagged(team, given.text)
    if given.run is not None:
        query = "SELECT 1 FROM run WHERE id = ? AND employee = ? AND ended IS NULL"
        mine = con.execute(query, (given.run, given.author)).fetchone()
        need(mine, f"{given.author} has no run {given.run} that is still going on")
    return tagged


def _known(team: Team, author: str) -> None:
    names = ", ".join(member.name for member in team.members)
    need(author == HUMAN or team.named(author), f"there is no employee {author}, only {names or 'you'}")


def _channel(con: sqlite3.Connection, team: Team, author: str, place: Place) -> None:
    channel, thread = place.channel, place.thread
    every = _listed(team.channels)
    own = _listed(name for name, there in team.channels.items() if author in there or name == GENERAL)
    if channel not in team.channels:
        old = con.execute("SELECT 1 FROM chat_message WHERE channel = ?", (channel,)).fetchone()
        gone = f"#{channel} isn't in the settings any more, so it can only be read and searched"
        need(not old, f"{gone}. You can write in {every}")
        starts = f"only {every}" if author == HUMAN else f"and {author} starts threads only in {own}"
        need(False, f"there is no channel #{channel}, {starts}")
    mine = author == HUMAN or channel != INSTRUCTIONS
    need(mine, f"only the {HUMAN} writes in #{INSTRUCTIONS}. {author} starts threads only in {own}")
    if thread is not None:
        there = reading.place_of(con, thread)
        need(there, f"there is no thread {thread}. A new one starts in a channel")
        need(there == place, f"message {thread} is {there}")
        return
    may = author == HUMAN or channel == GENERAL or author in team.channels[channel or ""]
    need(may, f"{author} isn't in #{channel}, and starts threads only in {own}. It can answer in any thread")


def _correction(con: sqlite3.Connection, given: Post, replaces: int) -> None:
    row = con.execute("SELECT author FROM chat_message WHERE id = ?", (replaces,)).fetchone()
    need(row, f"there is no message {replaces} to correct. Without it, this is a new message")
    author, there = row["author"], reading.place_of(con, replaces)
    need(author == given.author, f"message {replaces} is from {author}, and only {author} can correct it")
    need(there == given.place, f"message {replaces} is {there}, and is only corrected there")


def _is_emoji(text: str) -> bool:
    """Close enough: one piece, not plain ASCII and without letters. To Unicode, the emoji ℹ is a letter."""
    return not text.isascii() and text.split() == [text] and not any(c.isalpha() and c != "ℹ" for c in text)


def _tagged(team: Team, text: str) -> list[str]:
    """The names of all who are tagged."""
    found: list[str] = []
    for tag in tags_in(text):
        member = team.tagged(tag)
        if team.of_help and tag != HUMAN and member is None:  # such as an employee of a project, who isn't there
            continue
        every = ", ".join(f"@{one}" for one in (HUMAN, *(member.tag for member in team.members)))
        how = f"When it isn't meant as one, write it as code: `@{tag}`"
        need(tag == HUMAN or member, f"nobody has the tag @{tag}, only {every}. {how}")
        found.append(HUMAN if member is None else member.name)
    return found


def _listed(channels: Iterable[str]) -> str:
    return ", ".join(f"#{channel}" for channel in channels)
