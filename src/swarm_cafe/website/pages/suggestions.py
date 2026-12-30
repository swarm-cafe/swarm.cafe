"""The tickets that are suggested while you type a `#`."""

from swarm_cafe.chat.text import folded
from swarm_cafe.website.data import Suggestions, TicketSuggested
from swarm_cafe.website.pages.read import Read

MOST = 8


def suggestions(read: Read, project: str, typed: str) -> Suggestions:
    """Those whose number begins with what is typed, and those that have it in their title. Raises `Refusal`."""
    con = read.project(project)
    if con is None:
        return Suggestions(())
    words = folded(typed)
    rows = con.execute(
        """SELECT t.id, t.level, v.title FROM ticket t JOIN version v ON v.ticket = t.id
          WHERE v.number = (SELECT max(number) FROM version WHERE ticket = t.id) ORDER BY t.id DESC"""
    )
    found = [
        TicketSuggested(id, level, title)
        for id, level, title in rows
        if str(id).startswith(words) or words in folded(title)
    ]
    found.sort(key=lambda one: (str(one.id) != words, not str(one.id).startswith(words)))
    return Suggestions(tuple(found[:MOST]))
