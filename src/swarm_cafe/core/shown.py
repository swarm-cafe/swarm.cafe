"""What is saved about tickets, for those who work on them."""

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from swarm_cafe.store.facts import import_first
from swarm_cafe.workflow.types import CODER, WORK, Level, State

PROJECT_CI = "the project's CI"  # as a gate, beside those of the settings. None of them can have such a name


@dataclass(frozen=True)
class FailedGate:
    id: int
    gate: str
    file: str


@dataclass(frozen=True)
class Task:
    id: int
    epic: int
    state: State
    title: str
    visit: int
    tries: int  # that failed in this visit
    passed: str | None  # the commit that may be merged now
    kind: str = WORK
    repository: str | None = None  # None: the project's first one, or none for one that waits
    command: str | None = None  # of one that waits


@dataclass(frozen=True)
class OpenEpic:
    id: int
    place: int  # in the order. Epics never share one
    needs_room: bool  # it's Ready, and nobody has said yet that there is room
    starting: bool  # it has room and hasn't started, or it has and a story still waits for its first plan


@dataclass(frozen=True)
class Place:
    """Where a ticket is."""

    epic: int
    level: Level
    state: State


@dataclass(frozen=True)
class Release:
    """An epic that may be merged now."""

    visit: int
    title: str
    sha: str  # the commit that passed
    base: str  # the version of main it passed on


@dataclass(frozen=True)
class Merges:
    """What an epic merges, one repository after the other. Their names are in that order."""

    alone: bool  # it's merged as a whole, since it changes only one, and nothing else is planned for its release
    half_way: bool  # at least one is merged
    left: tuple[str, ...]  # what isn't yet, or changes again
    again: tuple[str, ...]  # those of them that were merged before
    on_their_own: tuple[str, ...]  # those that need no other one of them


@dataclass(frozen=True)
class Sending:
    """Something for another service that was begun, and nobody knows yet whether it has arrived."""

    id: str
    ticket: int
    payload: Mapping[str, Any]


@dataclass(frozen=True)
class Conflict:
    """Main and the epic both changed protected files, and nobody has solved that yet."""

    finding: int
    base: str  # the version of main
    files: tuple[str, ...]
    protected: tuple[str, ...]  # those of them that only the product manager may change


@dataclass(frozen=True)
class MainToBring:
    """The version of main that a follow-up has to bring into its epic, since plain code couldn't."""

    base: str
    solution: str | None  # the commit in which the product manager solved the protected files
    solved: tuple[str, ...]  # those files


@dataclass(frozen=True)
class Found:
    what: str
    place: str
    fix: str
    id: int = field(default=0, compare=False)
    from_ci: bool = field(default=False, compare=False)


@dataclass(frozen=True)
class Reviewed:
    role: str
    sha: str  # the commit that was reviewed
    text: str | None
    findings: tuple[Found, ...]
    new: bool  # nothing was handed in since
    id: int = field(default=0, compare=False)


@dataclass(frozen=True)
class PassedOn:
    by: str  # the swarm itself, when whoever was asked failed too often
    to: str
    why: str


@dataclass(frozen=True)
class Asked:
    by: str
    role: str  # who has to answer it: the one it was passed on to last
    text: str
    replies: tuple[tuple[str, str], ...]  # who answered, and what
    passed_on: tuple[PassedOn, ...]  # in this order


@dataclass(frozen=True)
class Shown:
    """A ticket as an agent gets to see it."""

    id: int
    epic: int
    level: Level
    state: State
    title: str
    text: str
    rules: Mapping[int, str]  # its own, or those of its story that it covers
    below: tuple[tuple[int, str, State], ...]  # the tickets right below it, with their titles
    story: tuple[int, str, str] | None  # of a task that belongs to one: its number, title and text
    fixes: tuple[Found, ...]  # what a follow-up is for
    findings: tuple[Found, ...] = field(default=(), kw_only=True)  # on an epic or a story: those that no task fixes yet
    commit: str | None = field(default=None, kw_only=True)  # of a task: what passed check last. Else what the epic is
    protected_failed: str | None = field(default=None, kw_only=True)  # what check says since protected files changed
    small_fixes: tuple[str, ...] = field(default=(), kw_only=True)  # on an epic: what CI fixed itself
    reviews: tuple[Reviewed, ...]
    questions: tuple[Asked, ...]
    notes: tuple[tuple[str, str], ...]  # who found something out about it, and what
    reviewed: Mapping[str, str]  # by role: the commit of its last review
    failed: tuple[str, ...]  # since the last hand-in: what check, CI or the merge said when it failed
    last_run: str | None  # the file of the last coder's run
    repository: str | None = field(default=None, kw_only=True)  # of a task: where it works, if its plan says so


def task(con: sqlite3.Connection, ticket: int) -> Task | None:
    """None: it's no task."""
    row = con.execute(
        """SELECT t.epic, t.state, t.visit, v.title, m.sha, (
            SELECT count(*) FROM result r
            WHERE r.ticket = t.id AND r.visit = t.visit AND r.kind = 'failure' AND r.late = 0) AS tries,
            coalesce(p.kind, 'work') AS kind, p.repository, p.command
          FROM ticket t JOIN version v ON v.ticket = t.id LEFT JOIN mergeable m ON m.ticket = t.id
            LEFT JOIN current_place p ON p.task = t.id
          WHERE t.id = ? AND t.level = 'task' ORDER BY v.number DESC LIMIT 1""",
        (ticket,),
    ).fetchone()
    if row is None:
        return None
    place = row["kind"], row["repository"], row["command"]
    return Task(ticket, row["epic"], State(row["state"]), row["title"], row["visit"], row["tries"], row["sha"], *place)


def open_epics(con: sqlite3.Connection) -> list[OpenEpic]:
    """In their order. One that is Blocked, or a story that is, isn't being started: that can take days."""
    rows = con.execute(
        """SELECT e.id, e.priority, e.state = 'ready' AS ready,
            EXISTS (SELECT 1 FROM result
              WHERE ticket = e.id AND visit = e.visit AND kind = 'room' AND late = 0) AS room,
            e.state = 'in_progress' AND EXISTS (SELECT 1 FROM ticket s
              WHERE s.epic = e.id AND s.level = 'story' AND s.state = 'in_progress'
                AND NOT EXISTS (SELECT 1 FROM ticket WHERE parent = s.id)) AS unplanned
          FROM ticket e WHERE e.level = 'epic' AND e.state NOT IN ('done', 'cancelled') ORDER BY e.priority, e.id"""
    )
    first = import_first(con)
    return [
        OpenEpic(
            id=row["id"],
            place=row["priority"],
            needs_room=bool(row["ready"] and not row["room"] and first in (None, row["id"])),
            starting=bool(row["ready"] and row["room"] and first in (None, row["id"]) or row["unplanned"]),
        )
        for row in rows
    ]


def epic_commit(con: sqlite3.Connection, epic: int) -> str | None:
    """The commit that an epic is now: what came onto its branch last. None: nothing we know of."""
    row = con.execute(
        """SELECT sha FROM (
            SELECT id, sha FROM result WHERE ticket = :epic AND kind = 'main_in' AND ok = 1 AND late = 0
            UNION ALL SELECT id, sha FROM protected_change WHERE ticket = :epic
            UNION ALL SELECT r.id, r.merged FROM result r JOIN ticket t ON t.id = r.ticket
              WHERE t.epic = :epic AND t.level = 'task' AND r.kind = 'merge' AND r.ok = 1 AND r.late = 0
                AND r.merged IS NOT NULL
            -- CI can have moved the branch, to a new main or with a fix. A fix is there also when it came too late
            UNION ALL SELECT id, sha FROM result
              WHERE ticket = :epic AND kind = 'ci' AND (late = 0 OR json_array_length(small_fixes) > 0))
          ORDER BY id DESC LIMIT 1""",
        {"epic": epic},
    ).fetchone()
    return None if row is None else row[0]


def built(con: sqlite3.Connection, task: int) -> str | None:
    """Its last commit that passed check, which is what is reviewed."""
    query = (
        "SELECT sha FROM result WHERE ticket = ? AND kind = 'check' AND ok = 1 AND late = 0 ORDER BY id DESC LIMIT 1"
    )
    row = con.execute(query, (task,)).fetchone()
    return None if row is None else row[0]


def _protected_failed(con: sqlite3.Connection, epic: int) -> str | None:
    """Check fails since protected files changed, until a task is merged that could have put it right."""
    row = con.execute(
        """SELECT check_failed FROM protected_change p WHERE ticket = :epic
            AND id = (SELECT max(id) FROM protected_change WHERE ticket = :epic)
            AND NOT EXISTS (SELECT 1 FROM result r JOIN ticket t ON t.id = r.ticket
              WHERE t.epic = :epic AND t.level = 'task' AND r.id > p.id
                AND r.kind = 'merge' AND r.ok = 1 AND r.late = 0)
        """,
        {"epic": epic},
    ).fetchone()
    return None if row is None else row[0]


def place(con: sqlite3.Connection, ticket: int) -> Place | None:
    row = con.execute("SELECT epic, level, state FROM ticket WHERE id = ?", (ticket,)).fetchone()
    return None if row is None else Place(row["epic"], Level(row["level"]), State(row["state"]))


def conflict(con: sqlite3.Connection, epic: int) -> Conflict | None:
    row = con.execute(
        """SELECT f.id, r.base, f.conflicts, f.protected FROM open_finding f JOIN result r ON r.id = f.event
          WHERE f.ticket = ? AND f.protected <> '[]' AND f.solution IS NULL ORDER BY f.id LIMIT 1""",
        (epic,),
    ).fetchone()
    if row is None:
        return None
    return Conflict(row["id"], row["base"], tuple(json.loads(row["conflicts"])), tuple(json.loads(row["protected"])))


def main_to_bring(con: sqlite3.Connection, task: int) -> MainToBring | None:
    """None: this task doesn't fix a conflict with main. Of several, the one with the latest main counts."""
    row = con.execute(
        """SELECT r.base, f.solution, f.protected FROM finding f JOIN result r ON r.id = f.event
          WHERE f.id IN (SELECT finding FROM current_fixes WHERE task = ?)
            AND f.conflicts <> '[]' AND r.base IS NOT NULL ORDER BY f.id DESC LIMIT 1""",
        (task,),
    ).fetchone()
    if row is None:
        return None
    solved = () if row["solution"] is None else tuple(json.loads(row["protected"]))
    return MainToBring(row["base"], row["solution"], solved)


def main(con: sqlite3.Connection) -> str | None:
    """The latest version of main that we know of."""
    row = con.execute("SELECT sha FROM main_version ORDER BY id DESC LIMIT 1").fetchone()
    return None if row is None else row[0]


def release(con: sqlite3.Connection, epic: int) -> Release | None:
    row = con.execute(
        """SELECT t.visit, m.sha, m.base FROM ticket t JOIN mergeable m ON m.ticket = t.id
          WHERE t.id = ? AND t.level = 'epic' AND t.state = 'release'""",
        (epic,),
    ).fetchone()
    return None if row is None else Release(row["visit"], _text(con, epic)[0], row["sha"], row["base"])


def contents(con: sqlite3.Connection, epic: int) -> tuple[str, tuple[tuple[str, str | None], ...]]:
    """Its title, and those of the tasks that were built, each with its repository."""
    query = """SELECT t.id, p.repository FROM ticket t LEFT JOIN current_place p ON p.task = t.id
      WHERE t.epic = ? AND t.level = 'task' AND t.state = 'done' AND coalesce(p.kind, 'work') NOT IN ('merge', 'wait')
      ORDER BY t.id"""
    tasks = con.execute(query, (epic,)).fetchall()
    return title(con, epic), tuple((title(con, task["id"]), task["repository"]) for task in tasks)


def listed_fixes(con: sqlite3.Connection, epic: int) -> list[str]:
    """What CI said that it fixed itself in this epic, each time that its result was handed in."""
    rows = con.execute("SELECT small_fixes FROM result WHERE ticket = ? AND kind = 'ci' ORDER BY id", (epic,))
    return [fix for row in rows for fix in json.loads(row[0] or "[]")]


def failed_suite(con: sqlite3.Connection, epic: int, tree: str) -> FailedGate | None:
    """The last of check, the whole suite and the project's CI on exactly this content, if it failed. Before this visit
    of CI, or before main moved, it says nothing. Neither does it once the CI agent wants its failed jobs to run again.
    """
    row = con.execute(
        """SELECT g.id, g.gate, g.ok, g.file FROM gate_run g JOIN ticket t ON t.id = g.ticket
          WHERE g.ticket = ? AND g.gate IN ('check', 'verify', ?) AND g.tree = ? AND g.id > t.visit
            AND g.id > (SELECT coalesce(max(id), 0) FROM main_version) ORDER BY g.id DESC LIMIT 1""",
        (epic, PROJECT_CI, tree),
    ).fetchone()
    if row is None or row["ok"] or _is_saved(con, again_id(row["id"])):
        return None
    return FailedGate(row["id"], row["gate"], row["file"])


def failures_there(con: sqlite3.Connection, epic: int) -> int:
    """How often the project's CI has failed for it in this visit of CI."""
    query = """SELECT count(*) FROM gate_run g JOIN ticket t ON t.id = g.ticket
        WHERE g.ticket = ? AND g.gate = ? AND g.id > t.visit AND NOT g.ok"""
    return con.execute(query, (epic, PROJECT_CI)).fetchone()[0]


def again_id(failed: int) -> str:
    """Of the wish that the jobs behind this failure run again."""
    return f"gate-{failed}-again"


def _is_saved(con: sqlite3.Connection, id: str) -> bool:
    return con.execute("SELECT 1 FROM outbox WHERE id = ?", (id,)).fetchone() is not None


def sending(con: sqlite3.Connection, kind: str) -> list[Sending]:
    query = "SELECT id, payload FROM outbox WHERE kind = ? AND sent_at IS NULL AND given_up IS NULL ORDER BY event, id"
    found = [(row["id"], json.loads(row["payload"])) for row in con.execute(query, (kind,))]
    return [Sending(id, payload["ticket"], payload) for id, payload in found]


def is_final(con: sqlite3.Connection, ticket: int) -> bool:
    query = "SELECT 1 FROM ticket WHERE id = ? AND state IN ('done', 'cancelled')"
    return con.execute(query, (ticket,)).fetchone() is not None


def shown(con: sqlite3.Connection, ticket: int) -> Shown | None:
    """None: there is no such ticket."""
    me = con.execute("SELECT * FROM ticket WHERE id = ?", (ticket,)).fetchone()
    if me is None:
        return None
    title, text = _text(con, ticket)
    of_story, story = ticket, None
    if me["level"] == Level.TASK:
        of_story = me["parent"]
        if of_story != me["epic"]:
            story = (of_story, *_text(con, of_story))
    rules = {row[0]: row[1] for row in con.execute(_RULES, {"story": of_story, "task": ticket, "level": me["level"]})}
    handed_in = con.execute(
        "SELECT coalesce(max(id), 0) FROM result WHERE ticket = ? AND kind = 'commit' AND late = 0", (ticket,)
    ).fetchone()[0]
    below = con.execute("SELECT id, state FROM ticket WHERE parent = ? ORDER BY id", (ticket,)).fetchall()
    fixes = _found(con, "id IN (SELECT finding FROM current_fixes WHERE task = ?)", ticket)
    failed = con.execute(
        """SELECT kind, coalesce(output, text, '') FROM result
          WHERE ticket = ? AND id > ? AND late = 0 AND ok = 0 AND kind IN ('check', 'ci', 'merge') ORDER BY id""",
        (ticket, handed_in),
    )
    # Of several that failed since, only the last one says how it is now
    latest = {kind: output for kind, output in failed}
    last_run = con.execute(
        "SELECT file FROM run WHERE ticket = ? AND role = ? ORDER BY id DESC LIMIT 1", (ticket, CODER)
    ).fetchone()
    reviews = _reviews(con, ticket, handed_in)
    where = con.execute("SELECT repository FROM current_place WHERE task = ?", (ticket,)).fetchone()
    notes = con.execute("SELECT role, text FROM note WHERE ticket = ? ORDER BY id", (ticket,))
    return Shown(
        id=ticket,
        epic=me["epic"],
        level=Level(me["level"]),
        state=State(me["state"]),
        title=title,
        text=text,
        rules=rules,
        below=tuple((row["id"], _text(con, row["id"])[0], State(row["state"])) for row in below),
        story=story,
        fixes=fixes,
        findings=_found(con, "id IN (SELECT id FROM open_finding WHERE ticket = ?)", ticket),
        commit=built(con, ticket) if me["level"] == Level.TASK else epic_commit(con, me["epic"]),
        protected_failed=_protected_failed(con, me["epic"]),
        small_fixes=tuple(listed_fixes(con, ticket)) if me["level"] == Level.EPIC else (),
        reviews=reviews,
        questions=_questions(con, ticket),
        notes=tuple((row[0], row[1]) for row in notes),
        reviewed={review.role: review.sha for review in reviews},
        failed=tuple(latest.values()),
        last_run=None if last_run is None else last_run[0],
        repository=None if where is None else where[0],
    )


_RULES = """
SELECT r.number, r.text FROM rule r
WHERE r.story = :story AND r.version = (SELECT max(number) FROM version WHERE ticket = :story)
  AND (:level <> 'task' OR r.number IN (SELECT rule FROM current_covers WHERE task = :task))
ORDER BY r.number
"""


def title(con: sqlite3.Connection, ticket: int) -> str:
    return _text(con, ticket)[0]


def what_it_says(con: sqlite3.Connection, epic: int) -> str:
    """The epic and its stories, with their rules."""
    parts = ["\n\n".join(filter(None, _text(con, epic)))]
    stories = con.execute("SELECT id FROM ticket WHERE epic = ? AND level = 'story' AND state <> 'cancelled'", (epic,))
    for (story,) in stories.fetchall():
        rules = con.execute(_RULES, {"story": story, "task": story, "level": Level.STORY})
        listed = "\n".join(f"{number}. {text}" for number, text in rules)
        parts.append("\n\n".join(filter(None, [f"Story {story}: {title(con, story)}", _text(con, story)[1], listed])))
    return "\n\n".join(parts)


def what_it_waits_for(con: sqlite3.Connection, task: int) -> str:
    """What the dev lead wrote about it, without the point at its end."""
    return _text(con, task)[1].strip().removesuffix(".")


def _text(con: sqlite3.Connection, ticket: int) -> tuple[str, str]:
    query = "SELECT title, text FROM version WHERE ticket = ? ORDER BY number DESC LIMIT 1"
    row = con.execute(query, (ticket,)).fetchone()
    return row["title"], row["text"]


def _found(con: sqlite3.Connection, which: str, value: int) -> tuple[Found, ...]:
    query = f"""SELECT what, place, fix, id, EXISTS (SELECT 1 FROM result WHERE id = f.event AND kind = 'ci') AS from_ci
        FROM finding f WHERE {which} ORDER BY id"""
    return tuple(Found(*row[:4], from_ci=bool(row["from_ci"])) for row in con.execute(query, (value,)))


def _reviews(con: sqlite3.Connection, ticket: int, handed_in: int) -> tuple[Reviewed, ...]:
    rows = con.execute(
        "SELECT id, role, sha, text FROM result WHERE ticket = ? AND kind = 'review' AND late = 0 ORDER BY id",
        (ticket,),
    ).fetchall()
    found: list[Reviewed] = []
    for row in rows:
        said = _found(con, "event = ?", row["id"])
        found.append(Reviewed(row["role"], row["sha"], row["text"], said, row["id"] > handed_in, row["id"]))
    return tuple(found)


def _questions(con: sqlite3.Connection, ticket: int) -> tuple[Asked, ...]:
    rows = con.execute(
        "SELECT id, role, text, asked FROM result WHERE ticket = ? AND kind = 'question' AND late = 0 ORDER BY id",
        (ticket,),
    ).fetchall()
    found: list[Asked] = []
    for row in rows:
        replies = con.execute("SELECT role, text FROM result WHERE question = ? ORDER BY id", (row["id"],))
        said = tuple((one[0], one[1]) for one in replies)
        steps = passed_on(con, row["id"])
        asked = steps[-1].to if steps else row["asked"]
        found.append(Asked(row["role"], asked, row["text"], said, steps))
    return tuple(found)


def passed_on(con: sqlite3.Connection, question: int) -> tuple[PassedOn, ...]:
    query = "SELECT by_role, to_role, text FROM passed_on WHERE question = ? ORDER BY id"
    return tuple(PassedOn(*one) for one in con.execute(query, (question,)))


def as_time(at: datetime, now: datetime) -> str:
    """As a clock here shows it, with its day when that isn't today."""
    here = at.astimezone()
    same = here.date() == now.astimezone().date()
    return f"{here:%H:%M}" if same else f"{here:%Y-%m-%d %H:%M}"
