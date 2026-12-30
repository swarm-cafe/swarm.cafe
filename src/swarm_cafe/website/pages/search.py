"""Finds messages and tickets by their words, in one project and `#help` or everywhere."""

import sqlite3
from bisect import bisect_right
from datetime import datetime
from urllib.parse import quote

from swarm_cafe.chat.reading import Message
from swarm_cafe.chat.search import FoundTicket, find
from swarm_cafe.chat.team import HELP
from swarm_cafe.chat.text import folded, without_signs
from swarm_cafe.projects.store import Refusal, projects
from swarm_cafe.website.data import Hit, Hits
from swarm_cafe.website.pages.read import Read

MOST = 50  # so many are sent, the newest ones
_BEFORE = 60  # characters of a message that are shown before the first of the words
_LONG = 240


def search(read: Read, words: str, project: str | None) -> Hits:
    """`project`: only there and in `#help`. None: everywhere. What is archived is never searched."""
    if (shared := read.shared()) is None:
        return Hits((), ())
    found = _hits(shared, None, words)
    left_out: list[str] = []
    for one in projects(shared).values():
        if project not in (None, one.name) or one.state in ("archived", "deleting"):
            continue
        try:
            con = read.project(one.name)
            found += [] if con is None else _hits(con, one.name, words)
        except Refusal, sqlite3.Error:
            left_out.append(one.name)
    found.sort(key=lambda one: datetime.fromisoformat(one.at), reverse=True)
    return Hits(tuple(found[:MOST]), tuple(left_out))


def _hits(con: sqlite3.Connection, project: str | None, words: str) -> list[Hit]:
    hits: list[Hit] = []
    for one in find(con, words, MOST):
        if isinstance(one, FoundTicket):
            assert project is not None
            hits.append(_ticket(con, project, one))
        else:
            hits.append(_message(project, one, words))
    return hits


def _ticket(con: sqlite3.Connection, project: str, one: FoundTicket) -> Hit:
    query = "SELECT v.at FROM event v WHERE v.id = (SELECT max(event) FROM version WHERE ticket = ?)"
    at = con.execute(query, (one.id,)).fetchone()[0]
    text, opens = " ".join(without_signs(one.text).split()), f"/p/{quote(project, safe='')}/tickets/{one.id}"
    return Hit(project, "ticket", at, f"#{one.id} {one.title}", None, text, opens)


def _message(project: str | None, one: Message, words: str) -> Hit:
    place, its = one.place, "" if project is None else f"/p/{quote(project, safe='')}"
    if place.ticket is not None:
        where, title = f"{its}/tickets/{place.ticket}", f"Comment on #{place.ticket}"
    else:
        channel = quote(place.channel or "", safe="")
        where = f"/{HELP}/{place.thread}" if project is None else f"{its}/channels/{channel}/{place.thread}"
        title = f"#{place.channel}" if one.id == place.thread else f"Thread in #{place.channel}"
    text = _part(one.text, words)
    return Hit(project, "message", one.at.isoformat(), title, one.author, text, f"{where}?message={one.id}")


def _part(text: str, words: str) -> str:
    """Where the first of the words is. When it's written in another way there, such as without its accent, it's the
    beginning."""
    line = " ".join(without_signs(text).split())
    all_of_it = folded(line)
    places = [at for word in words.split() if (at := all_of_it.find(folded(word))) >= 0]
    begin = max(0, _in_the_original(line, min(places, default=0)) - _BEFORE)
    begin = 0 if begin == 0 else line.find(" ", begin) + 1  # 0 when there is no space
    end = begin + _LONG
    return f"{'…' if begin else ''}{line[begin:end]}{'…' if end < len(line) else ''}"


def _in_the_original(line: str, at: int) -> int:
    """Where this place of the folded line is in the line itself, since `ß` becomes `ss`."""
    return bisect_right(range(len(line) + 1), at, key=lambda end: len(folded(line[:end]))) - 1
