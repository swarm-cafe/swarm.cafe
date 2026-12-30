"""A channel with its threads, and the opened one. `#help` is one too, but it belongs to no project."""

import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from sqlite3 import Connection
from urllib.parse import quote

from swarm_cafe import letters
from swarm_cafe.chat import reading
from swarm_cafe.chat.reading import Message, Place
from swarm_cafe.chat.saving import Post, React, Seen
from swarm_cafe.chat.team import HUMAN, INSTRUCTIONS, Team
from swarm_cafe.chat.text import tags
from swarm_cafe.projects.store import ProjectState
from swarm_cafe.website.data import (
    ChannelPage,
    MessageShown,
    ReactionShown,
    ThreadLine,
    ThreadOpened,
    ThreadShown,
    WorkingOn,
)
from swarm_cafe.website.pages.read import Read

MOST = 100  # so many threads are sent, and so many more each time you want to see older ones


@dataclass(frozen=True)
class Coming:
    """What you wrote and the project hasn't taken in, since it doesn't run."""

    id: int  # below zero, as it has no number yet
    at: datetime
    given: Post | React | Seen


@dataclass(frozen=True)
class Talk:
    """The chat of a project, or `#help`."""

    project: str | None
    con: Connection | None  # None: nothing is saved yet
    team: Team
    state: ProjectState
    coming: Sequence[Coming] = ()

    def unread(self) -> list[tuple[str, int, int]]:
        """The channel, the thread and the number of each message that you haven't read. Nothing is new where nobody
        works any more, since it couldn't be saved that you've read it."""
        if self.state in ("archived", "deleting"):
            return []
        until: defaultdict[Place, int] = defaultdict(int)
        for one in self.coming:
            if isinstance(one.given, Seen):
                until[one.given.place] = max(until[one.given.place], one.given.until)
        return [
            (channel, thread, message)
            for channel, thread, message in ([] if self.con is None else reading.unread(self.con))
            if message > until[Place(channel, thread)] and not (message == thread and message <= until[Place(channel)])
        ]

    def posts(self) -> list[tuple[Coming, Post]]:
        return [(one, one.given) for one in self.coming if isinstance(one.given, Post)]


def talk(read: Read, project: str | None) -> Talk:
    """Of a project that is `known`. What you write in `#help` is taken in at once, so nothing waits there."""
    if project is None:
        return Talk(None, read.shared(), Team.in_help(), "ready")
    known = read.known(project)
    assert known is not None
    con, left = coming(read, project)
    return Talk(project, con, read.team(project), known.state, left)


def coming(read: Read, project: str) -> tuple[Connection | None, list[Coming]]:
    """Its database, and what isn't in there yet."""
    waiting = letters.read(read.home.project(project).chat)  # first, so nothing is missed that is taken in meanwhile
    con = read.project(project)
    taken = set[str]()
    if con is not None and waiting:
        query = "SELECT input FROM event WHERE input IN (SELECT value FROM json_each(?))"
        taken = {id for (id,) in con.execute(query, (json.dumps([one.id for one in waiting]),))}
    left = [one for one in waiting if one.id not in taken]
    return con, [Coming(-at, one.written, letters.unpacked(one)) for at, one in enumerate(left, 1)]


def channel_page(
    read: Read, project: str | None, channel: str, thread: int | None, before: int | None
) -> ChannelPage | None:
    """`thread`: the opened one. `before`: also so many threads from before this message. None: there is no such channel
    or thread."""
    there = talk(read, project)
    first, more = ([], False) if there.con is None else reading.beginnings(there.con, channel, MOST, before)
    if channel not in there.team.channels and not first:
        return None
    opened = None
    if thread is not None and (opened := _thread(there, channel, thread)) is None:
        return None
    unread = there.unread()
    own = [message for its, first_one, message in unread if its == channel and message == first_one]
    can_write, note = _writing(there, channel)
    return ChannelPage(
        page="channel",
        project=project,
        channel=channel,
        threads=_lines(there, channel, first, unread),
        more=more,
        unread_to=max(own, default=None),
        thread=opened,
        can_write=can_write,
        note=note,
    )


def thread_opened(read: Read, project: str | None, channel: str, thread: int) -> ThreadOpened | None:
    """None: there is no such thread."""
    there = talk(read, project)
    if (found := _thread(there, channel, thread)) is None:
        return None
    return ThreadOpened(project, channel, found, *_writing(there, channel))


def nobody_reads(there: Talk) -> str | None:
    """Why you can't write anywhere in this project. None: you can."""
    if there.state in ("archived", "deleting"):
        return f"Nobody works in {there.project} any more, so you can only read here."
    return None


def _writing(there: Talk, channel: str) -> tuple[bool, str | None]:
    """Whether you can write there, and what to know about it."""
    if (why := nobody_reads(there)) is not None:
        return False, why
    if channel not in there.team.channels and not there.team.unknown:
        return False, f"#{channel} isn't in the settings any more, so it can only be read."
    notes = ["What you write here holds for every employee."] if channel == INSTRUCTIONS else []
    if there.state != "ready":
        notes.append(f"{'It' if notes else 'What you write'} is read once {there.project} runs.")
    return True, " ".join(notes) or None


def _lines(
    there: Talk, channel: str, first: Sequence[Message], unread: Sequence[tuple[str, int, int]]
) -> tuple[ThreadLine, ...]:
    replies = {} if there.con is None else reading.replies(there.con, [one.id for one in first])
    new: defaultdict[int, int] = defaultdict(int)
    for _, thread, message in unread:
        new[thread] += message != thread
    waiting: defaultdict[int | None, list[MessageShown]] = defaultdict(list)
    for one, post in there.posts():
        if post.place.channel == channel:
            waiting[post.place.thread].append(message_waiting(one, post))
    lines: list[ThreadLine] = []
    for message in first:
        known, own = replies.get(message.id), waiting[message.id]
        who = () if known is None else known.who
        last = own[-1].at if own else None if known is None else known.last.isoformat()
        lines.append(
            ThreadLine(
                first=message_shown(there, message),
                replies=(0 if known is None else known.count) + len(own),
                unread=new[message.id],
                last=last,
                who=(HUMAN, *(one for one in who if one != HUMAN)) if own else who,
            )
        )
    return (*lines, *(ThreadLine(one, 0, 0, None, ()) for one in waiting[None]))


def _thread(there: Talk, channel: str, thread: int) -> ThreadShown | None:
    if there.con is None or not (said := reading.messages(there.con, Place(channel, thread))):
        return None
    if said[0].place.channel != channel:
        return None
    new = [message for _, its, message in there.unread() if its == thread]
    works = reading.answering(there.con, thread) if there.state == "ready" else []
    waiting = [message_waiting(one, post) for one, post in there.posts() if post.place.thread == thread]
    return ThreadShown(
        first=message_shown(there, said[0]),
        replies=(*(message_shown(there, one) for one in said[1:]), *waiting),
        unread_from=min((message for message in new if message != thread), default=None),
        unread_to=max(new, default=None),
        working=tuple(WorkingOn(employee, run_address(there.project, run)) for employee, run in works),
    )


def message_shown(there: Talk, message: Message) -> MessageShown:
    who: defaultdict[str, list[str]] = defaultdict(list)
    for author, emoji in message.reactions:
        who[emoji].append(author)
    for one in there.coming:
        if isinstance(one.given, React) and one.given.message == message.id and HUMAN not in who[one.given.emoji]:
            who[one.given.emoji].append(HUMAN)
    return MessageShown(
        id=message.id,
        author=message.author,
        you=message.author == HUMAN,
        at=message.at.isoformat(),
        text=message.text,
        reactions=tuple(ReactionShown(emoji, tuple(names), HUMAN in names) for emoji, names in who.items()),
        replaces=message.replaces,
        replaced_by=message.replaced_by,
        run=None if message.run is None else run_address(there.project, message.run),
        tags_you=message.author != HUMAN and HUMAN in tags(message.text),
        waits=False,
    )


def message_waiting(one: Coming, post: Post) -> MessageShown:
    return MessageShown(
        id=one.id,
        author=HUMAN,
        you=True,
        at=one.at.isoformat(),
        text=post.text,
        reactions=(),
        replaces=post.replaces,
        replaced_by=None,
        run=None,
        tags_you=False,
        waits=True,
    )


def run_address(project: str | None, run: int | str) -> str:
    """Its address."""
    return f"/runs/{run}" if project is None else f"/p/{quote(project, safe='')}/runs/{run}"
