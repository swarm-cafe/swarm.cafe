"""What you have to know, and in words what somebody has handed in. It only reads, so it works beside the swarm."""

import json
import sqlite3
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from urllib.parse import quote

from swarm_cafe.chat.reading import Place
from swarm_cafe.chat.team import GENERAL, HUMAN, Team, for_wishes, tag_of
from swarm_cafe.core import runs, shown
from swarm_cafe.core.waiting import questions, waits_for_you
from swarm_cafe.store import facts as stored
from swarm_cafe.workflow.epic import not_agreed, unwritten
from swarm_cafe.workflow.shared import TRIES, change_left
from swarm_cafe.workflow.types import (
    ENGINEERING_MANAGER,
    MERGE,
    PRODUCT_MANAGER,
    SWARM,
    WAIT,
    Facts,
    Level,
    Machine,
    State,
)

MERGED = 5  # so many epics are told as merged, the last ones
TOLD = "told-"  # how the ID begins of what is written in the chat, before its key
BUG = "swarm.cafe has a bug"  # how the reason begins of a ticket whose step the database refused


@dataclass(frozen=True)
class Told:
    """Something you have to know, for as long as it holds. The key is another one when it happens again."""

    key: str
    text: str
    line: str | None = None  # what the outbox has for it, when it's only said once. It's sent when you were told
    said: bool = False  # already, when it's only said once
    place: Place | None = None  # where it's written in the chat. None: whoever asks you says it there
    author: str = PRODUCT_MANAGER  # the role of who says it there
    wakes: str | None = None  # the role of somebody who has to do something about it


def refused(con: sqlite3.Connection) -> list[int]:
    """The tickets whose step the database refused. Only the swarm that runs knows them, but it has saved why."""
    return [row[0] for row in con.execute("SELECT id FROM ticket WHERE waits_for GLOB ?", (f"{BUG}*",))]


def told(
    con: sqlite3.Connection,
    machines: Mapping[Level, Machine],
    refused: Collection[int],
    pages: str,
    team: Team,
    stopped: Sequence[Place] = (),
) -> list[Told]:
    """`pages`: the address of the project's pages on the website, where a thread is found. `stopped`: where employees
    have reached the limit."""
    return [
        *_merged(con, team),
        *_cancelled(con),
        *_asked(con, machines, refused),
        *_undecided(con, machines, refused),
        *_nobody_woke_up(con, pages),
        *_nobody_answered(con, pages, team),
        *_stopped(con, stopped, pages),
    ]


def _merged(con: sqlite3.Connection, team: Team) -> list[Told]:
    query = """SELECT t.id, o.id, o.sent_at IS NOT NULL FROM ticket t
      LEFT JOIN outbox o ON o.id = 'moved-' || t.step || '-' || t.id
      WHERE t.level = 'epic' AND t.state = 'done' ORDER BY t.step DESC LIMIT ?"""
    epics = [tuple(row) for row in con.execute(query, (MERGED,))][::-1]
    how = f"What you want next is a new epic: write it in #{for_wishes(team)}."
    return [
        Told(
            f"merged-{epic}",
            " ".join([f"{_named(con, epic)} is merged into main.", *_how_it_was_merged(con, epic), how]),
            line,
            bool(said),
            _home(con, epic),
        )
        for epic, line, said in epics
    ]


def _cancelled(con: sqlite3.Connection) -> list[Told]:
    """What stays in main of an epic, when that came after it was asked to be cancelled, so nobody was told first."""
    query = """SELECT t.id, o.id, o.sent_at IS NOT NULL FROM ticket t
      LEFT JOIN outbox o ON o.id = 'moved-' || t.step || '-' || t.id
      WHERE t.level = 'epic' AND t.state = 'cancelled' AND (SELECT max(id) FROM repository_merged WHERE epic = t.id)
        > (SELECT coalesce(max(id), 0) FROM result WHERE ticket = t.id AND kind = 'cancel')
      ORDER BY t.step DESC LIMIT ?"""
    found: list[Told] = []
    for epic, line, said in con.execute(query, (MERGED,)).fetchall()[::-1]:
        there = sorted(stored.load(con, epic).ever_merged)
        stays = "stays" if len(there) == 1 else "stay"
        what = f"{' and '.join(there)} {_are(there)} in main already, and {stays} so"
        text = f"{_named(con, epic)} is cancelled, but {what}."
        found.append(Told(f"stays-{epic}", text, line, bool(said), _home(con, epic)))
    return found


def _how_it_was_merged(con: sqlite3.Connection, epic: int) -> list[str]:
    """What is unusual about it."""
    row = con.execute("SELECT who, passed_ci FROM merged_by_hand WHERE epic = ?", (epic,)).fetchone()
    if row is not None:
        said = [f"{row['who']} merged it, and not the swarm. It {'had' if row['passed_ci'] else "hadn't"} passed CI."]
        query = """SELECT m.ticket FROM move m JOIN ticket t ON t.id = :epic AND t.step = m.step
          WHERE m.ticket <> :epic ORDER BY m.ticket"""
        with_it = [_named(con, ticket).removesuffix(",") for (ticket,) in con.execute(query, {"epic": epic})]
        return [*said, f"What was still open is cancelled: {'; '.join(with_it)}."] if with_it else said
    query = "SELECT 1 FROM result WHERE ticket = ? AND kind = 'merge' AND ok = 1 AND late = 0 AND other_main = 1"
    if con.execute(query, (epic,)).fetchone() is None:
        query = "SELECT repository FROM repository_merged WHERE epic = ? AND other_main = 1 ORDER BY id"
        there = " and ".join(row[0] for row in con.execute(query, (epic,)))
        if not there:
            return []
        return [f"Something else came into main of {there} in the same moment, so that isn't exactly what was tested."]
    return ["Something else came into main in the same moment, so main isn't exactly what was tested."]


def _home(con: sqlite3.Connection, epic: int) -> Place:
    """Where it comes from, or else the epic itself."""
    query = "SELECT m.* FROM chat_epic e JOIN chat_message m ON m.id = e.message WHERE e.epic = ?"
    row = con.execute(query, (epic,)).fetchone()
    return Place(ticket=epic) if row is None else _place(row)


def _place(row: sqlite3.Row) -> Place:
    return Place(row["channel"], row["thread"], row["ticket"])


def _asked(con: sqlite3.Connection, machines: Mapping[Level, Machine], refused: Collection[int]) -> list[Told]:
    """What waits for you, unless you've said something about it that is still being decided."""
    deciding = {question.ticket for question in questions(con, machines, refused) if question.transitions}
    rows = con.execute(
        """SELECT t.id, t.waits_for FROM ticket t JOIN ticket e ON e.id = t.epic
          WHERE t.state NOT IN ('done', 'cancelled') ORDER BY e.priority, e.id, t.id"""
    ).fetchall()
    found: list[Told] = []
    for ticket, reason in rows:
        if ticket in refused or (reason or "").startswith(BUG):
            how = "It stays as it is until swarm.cafe is started again, with a version that doesn't have this bug."
            text = f"{_named(con, ticket)} can't go on: {reason}. {how}"
            found.append(Told(f"bug-{ticket}-{reason}", text, place=Place(ticket=ticket)))
        elif ticket not in deciding:
            found += _asks_you(con, stored.load(con, ticket))
    return found


def _asks_you(con: sqlite3.Connection, facts: Facts) -> list[Told]:
    me = facts.ticket
    name, how = _named(con, me.id), f"answer in #{me.id}"
    missing = not_agreed(facts) if me.level == Level.EPIC and unwritten(facts) is None else None
    if missing is not None and me.state in (State.BACKLOG, State.READY, State.PRODUCT_REVIEW):
        query = (
            "SELECT max(v.event) FROM version v JOIN ticket t ON t.id = v.ticket WHERE t.epic = ? AND level <> 'task'"
        )
        written = con.execute(query, (me.id,)).fetchone()[0]
        what = "is written" if me.state == State.BACKLOG else "was changed"
        say = f"Yes, or what should be different: {how}."
        return [Told(f"agree-{me.id}-{written}", f"{name} {what}, and it waits until you agree to it. {say}")]
    waits = waits_for_you(facts)
    if waits not in ("approval", "answer"):
        return []
    if me.kind == WAIT:
        return [_wait(con, me.id, name)] if facts.epic.state == State.RELEASE else []
    assert facts.question is not None
    key, here = f"question-{facts.question.id}", Place(ticket=me.id)
    if waits == "approval":
        what = "has passed everything, and waits for your approval before it's merged"
        text = f"{name} {what}. Yes, or what should be different first: {how}.{_half_way(facts)}"
        return [Told(key, text, place=here)]
    by = "the swarm" if facts.question.role == SWARM else f"the {(facts.question.role or '').replace('_', ' ')}"
    there = shown.passed_on(con, facts.question.id)
    why = f" The {there[-1].by.replace('_', ' ')} passed it on to you: {there[-1].why}." if there else ""
    if there and there[-1].by == SWARM:
        why = f" Whoever was asked first couldn't answer: {there[-1].why}."
    text = f"{name} waits for your answer. It's {by} who asks: {facts.question.text}{why} {how.capitalize()}."
    text += _half_way(facts) if me.level == Level.EPIC else ""
    by_the_swarm = SWARM in (facts.question.role, *(one.by for one in there[-1:]))  # else an employee wrote it there
    # you can pass it on, and be asked again
    return [Told(f"{key}-{len(there)}", text, place=here if by_the_swarm else None)]


def _wait(con: sqlite3.Connection, task: int, name: str) -> Told:
    """Once, when it begins. It ends when you say so, also when it has a command that looks for it."""
    command = con.execute("SELECT command FROM current_place WHERE task = ?", (task,)).fetchone()[0]
    looks = "" if command is None else f" The swarm goes on by itself once `{command}` succeeds."
    text = f"{name} waits for something outside of the swarm: {shown.what_it_waits_for(con, task)}.{looks}"
    text += f" When it's there, say so in #{task}."
    return Told(f"wait-{task}", text, place=Place(ticket=task))


def _half_way(facts: Facts) -> str:
    """What of an epic is merged and what isn't, once a part of it is."""
    done = sorted(facts.ever_merged)
    if not done:
        return ""
    merges = sorted(facts.tasks, key=lambda task: task.kind != MERGE)  # they come first, since they have an order
    there = dict.fromkeys(t.repository for t in merges if t.repository and t.state != State.CANCELLED)
    left = [name for name in there if name not in facts.ever_merged]
    again = [name for name in done if name not in facts.in_main or change_left(facts, name) is not None]
    said = [f"{' and '.join(done)} {_are(done)} merged already, and {'stays' if len(done) == 1 else 'stay'} so."]
    if left:
        said.append(f"{' and '.join(left)} {_are(left)}n't yet.")
    if again:
        what = f"what changed in {' and '.join(again)} since then"
        said.append(f"Neither is {what}." if left else f"But {what} isn't yet.")
    return " " + " ".join(said)


def _are(names: Sequence[str]) -> str:
    return "is" if len(names) == 1 else "are"


def _undecided(con: sqlite3.Connection, machines: Mapping[Level, Machine], refused: Collection[int]) -> list[Told]:
    found: list[Told] = []
    for question in questions(con, machines, refused):
        if question.review:
            continue  # after so many tries you're asked what to do with it
        failed = runs.failed(con, question.id)
        if len(failed) >= TRIES and not question.transitions:
            what = f"A model couldn't say {TRIES} times whether a comment on GitHub asks something: {failed[-1].why}"
            said = "\n".join(question.given["merge_request"])
            how = "If it does, answer it there. Or start the swarm again, which tries it again."
            text = f"{what}. It's about {_named(con, question.ticket).removesuffix(',')}:\n{said}\n{how}"
            found.append(Told(f"undecided-{question.id}", text, place=Place(ticket=question.ticket)))
        elif len(failed) >= TRIES:
            what = f"The model couldn't decide {TRIES} times what was said about it: {failed[-1].why}"
            how = f"say it in other words in #{question.ticket}"
            text = f"{_named(con, question.ticket)} waits. {what}. To go on, {how}. Or start the swarm again"
            here = Place(ticket=question.ticket)
            found.append(Told(f"undecided-{question.id}", f"{text}, which tries it again.", place=here))
    return found


def _nobody_woke_up(con: sqlite3.Connection, pages: str) -> list[Told]:
    """The last call to a model failed, and so did all others about each of its messages, too often."""
    last = "SELECT max(id) FROM run WHERE chat = 'call' AND how IN ('handed_in', 'failed')"
    rows = con.execute(
        f"""SELECT m.id, m.channel, m.thread, m.ticket, m.text, r.why,
            (SELECT count(*) FROM chat_shown o JOIN run f ON f.id = o.run
            WHERE o.message = m.id AND f.chat = 'call' AND f.how = 'failed') AS failed
          FROM run r JOIN chat_shown s ON s.run = r.id JOIN chat_message m ON m.id = s.message
          WHERE r.id = ({last}) AND r.how = 'failed' ORDER BY m.id"""
    ).fetchall()
    if not rows or min(row["failed"] for row in rows) < TRIES:
        return []
    what = f"A model couldn't say {TRIES} times who has to wake up for new messages in the chat: {rows[-1]['why']}"
    waits = "\n".join(f"- {row['text']}" for row in rows)
    how = f"start the swarm again, or write something new, such as in {_where(_place(rows[-1]), pages)}"
    text = f"{what}. Nobody answers these until then:\n{waits}\nTo try it again, {how}."
    return [_about_the_swarm(f"nobody-woke-up-{rows[-1]['id']}", text)]


def _about_the_swarm(key: str, text: str) -> Told:
    """And about no ticket."""
    return Told(key, text, place=Place(GENERAL), author=ENGINEERING_MANAGER)


def _nobody_answered(con: sqlite3.Connection, pages: str, team: Team) -> list[Told]:
    """All sessions of an employee about these messages failed, and too often. It's told in each of their threads.

    Who isn't in the team any more is left out, since nobody can write to it.
    """
    every = con.execute(
        """SELECT w.employee, m.id, m.channel, m.thread, m.ticket, m.text, count(*) AS failed, max(r.id) AS last
          FROM chat_wake w JOIN chat_message m ON m.id = w.message JOIN chat_shown s ON s.message = m.id
            JOIN run r ON r.id = s.run AND r.chat = 'session' AND r.employee = w.employee AND r.how = 'failed'
          WHERE w.dropped IS NULL
            AND NOT EXISTS (SELECT 1 FROM chat_handled WHERE employee = w.employee AND message = m.id)
          GROUP BY w.employee, m.id ORDER BY m.id"""
    ).fetchall()
    rows = [row for row in every if team.named(row["employee"])]
    found: list[Told] = []
    for last, place in sorted({(row["last"], _place(row)) for row in rows}, key=lambda one: one[0]):
        there = [row for row in rows if (row["last"], _place(row)) == (last, place)]
        if min(row["failed"] for row in there) < TRIES:
            continue
        name, why = there[0]["employee"], con.execute("SELECT why FROM run WHERE id = ?", (last,)).fetchone()[0]
        waits = "\n".join(f"- {row['text']}" for row in there)
        text = f"{name} couldn't answer {_in(place)} {TRIES} times: {why}. These messages wait until then:\n{waits}"
        again = f"write to `@{tag_of(name)}` again in {_where(place, pages)}"  # as code, so it's no tag here
        how = f"To try it again, start the swarm again, or {again}."
        # without the run, since each start of the swarm tries it again, and it's still the same problem
        key = f"nobody-answered-{tag_of(name)}-{there[-1]['id']}"
        found.append(Told(key, f"{text}\n{how}", place=place))
    return found


def _stopped(con: sqlite3.Connection, places: Sequence[Place], pages: str) -> list[Told]:
    """Once for each time that you've written nothing there for so long."""
    found: list[Told] = []
    for place in places:
        which, number = ("thread", place.thread) if place.ticket is None else ("ticket", place.ticket)
        query = f"SELECT coalesce(max(id), 0) FROM chat_message WHERE {which} = ? AND author = ?"
        key = f"limit-{which}-{number}-{con.execute(query, (number, HUMAN)).fetchone()[0]}"
        said = con.execute("SELECT 1 FROM event WHERE input = ?", (f"{TOLD}{key}",)).fetchone() is not None
        what = f"The employees have written so much {_in(place)} without a word from you that nobody wakes up any more"
        how = f"To let them go on, write something in {_where(place, pages)}"
        text = f"{what}. The work on tickets goes on. {how}."
        found.append(Told(key, text, said=said, place=place, author=ENGINEERING_MANAGER))
    return found


def _named(con: sqlite3.Connection, ticket: int) -> str:
    there = shown.place(con, ticket)
    assert there is not None
    return f"{there.level} #{ticket}, {shown.title(con, ticket)},"


def _in(place: Place) -> str:
    return str(place) if place.ticket is None else f"on #{place.ticket}"


def _where(place: Place, pages: str) -> str:
    """As the website makes a link of it: the number of a ticket, or the address of a thread."""
    if place.ticket is not None:
        return f"#{place.ticket}"
    return f"{pages}/channels/{quote(place.channel or '', safe='')}/{place.thread}"


# ---- what somebody has done -----------------------------------------------------------------------------------------


def done_by(con: sqlite3.Connection, begins: str) -> list[str]:
    """In words, all that was handed in with an ID that begins like this."""
    events = con.execute("SELECT id FROM event WHERE input GLOB ? ORDER BY id", (f"{begins}*",)).fetchall()
    return [one for (event,) in events for one in _done_with(con, event)]


def _done_with(con: sqlite3.Connection, event: int) -> list[str]:
    """What was handed in there, in words."""
    query = """SELECT t.id, t.level, v.title, v.number FROM version v JOIN ticket t ON t.id = v.ticket
        WHERE v.event = ? ORDER BY t.id"""
    written = con.execute(query, (event,)).fetchall()
    if written and (written[0]["level"], written[0]["number"]) == (Level.EPIC, 1):
        return [f"wrote epic {written[0]['id']}: {written[0]['title']}"]
    done = [f"wrote a new version of {row['level']} {row['id']}: {row['title']}" for row in written]
    for table, what in (("result", "kind"), ("note", "'note'")):
        for ticket, kind, text in con.execute(f"SELECT ticket, {what}, text FROM {table} WHERE id = ?", (event,)):
            said = {"cancel": "cancelled ticket", "agreement": "handed in the owner's yes to epic"}
            done.append(f"{said.get(kind, 'left a note on ticket')} {ticket}: {text}")
    for (order,) in con.execute("SELECT new_order FROM reorder WHERE id = ?", (event,)):
        done.append(f"put these epics in this order: {', '.join(map(str, json.loads(order)))}")
    query = "SELECT channel, thread, ticket, text FROM chat_message WHERE id = ?"
    for channel, thread, ticket, text in con.execute(query, (event,)):
        where = f"on ticket {ticket}" if channel is None else f"in thread {thread} of #{channel}"
        done.append(f"wrote message {event}, {f'in #{channel}' if thread == event else where}: {text}")
    return done
