"""What happened to a ticket, in words. Every transition of the machines has some."""

import re
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from swarm_cafe.core import inputs as i
from swarm_cafe.core.inputs import RunStarted
from swarm_cafe.website.data import Happened
from swarm_cafe.website.pages.history import history
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.types import State
from tests.core.test_release_tasks import changes_one_more, merge, released
from tests.site.conftest import looking
from tests.support.played import run
from tests.support.projects import OneOfThem, Together
from tests.support.running import opened
from tests.support.scripts import DETOURS, MAIN, half_way
from tests.support.team import ALWAYS, Do, Given, Here, Moment, Script, open_core

AT = "2026-01-05T09:00:00+00:00"
MOVES = sorted(
    {
        (level, one.name, one.source, one.target or State.IN_PROGRESS)
        for level, machine in MACHINES.items()
        for one in machine.transitions
    }
)
UNKNOWN = ("epic", "of-an-older-swarm", "ci", "release")
FORGED = [*MOVES, UNKNOWN]


def of(there: Together, ticket: int) -> list[Happened]:
    with looking(there) as read:
        con = read.project("shop")
        assert con is not None
        return history(con, ticket)


def said(found: list[Happened]) -> list[tuple[str | None, str]]:
    return [(one.who, one.text) for one in found]


def blames_only_what_was_cancelled_too(con: sqlite3.Connection, found: list[Happened]) -> bool:
    """A ticket is only cancelled together with one that was cancelled in the same step."""
    query = """SELECT count(*) FROM move JOIN event ON event.id = move.step
      WHERE ticket = ? AND to_state = 'cancelled' AND at = ?"""
    told = [(re.fullmatch(r"It was cancelled together with #(\d+)", one.text), one.at) for one in found]
    return all(con.execute(query, (other[1], at)).fetchone()[0] == 1 for other, at in told if other)


def is_a_sentence(one: Happened) -> bool:
    """It goes on after a name, or begins by itself."""
    return bool(one.text) and (one.who is not None or not one.text[0].islower())


@pytest.fixture(scope="module")
def forged(tmp_path_factory: pytest.TempPathFactory) -> sqlite3.Connection:
    """A database in which anything can be written, with a ticket for each transition that takes only that one.

    The last one's is a transition that no machine has."""
    file = tmp_path_factory.mktemp("forged") / "swarm.db"
    with open_core(file, MAIN):
        pass
    con = sqlite3.connect(file)
    con.row_factory = sqlite3.Row
    for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
        con.execute(f'DROP TRIGGER "{name}"')
    con.execute("PRAGMA foreign_keys = OFF")
    for at, (level, name, source, target) in enumerate(FORGED, 1):
        con.execute("INSERT INTO event (id, at) VALUES (?, ?)", (1000 + at, AT))
        con.execute("INSERT INTO move VALUES (?, ?, ?, ?, ?)", (1000 + at, at, name, source, target))
        con.execute("INSERT INTO step VALUES (?, ?, ?, ?, '{}')", (1000 + at, at, at, name))
        con.execute("INSERT INTO version VALUES (?, 1, ?, 'A title', '')", (at, 1000 + at))
        its = (at, level, None if level == "epic" else 1, at if level == "epic" else 1, "ready", 1000 + at, 1000 + at)
        columns, place = "id, level, parent, epic, state, visit, step, priority", at if level == "epic" else None
        con.execute(f"INSERT INTO ticket ({columns}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (*its, place))
    return con


@pytest.mark.parametrize("at", range(1, len(MOVES) + 1), ids=[f"{one[0]}-{one[1]}-{one[2]}" for one in MOVES])
def test_no_transition_is_without_words(forged: sqlite3.Connection, at: int):
    name = MOVES[at - 1][1]
    found = [one for one in history(forged, at) if not one.text.startswith("#")]
    assert found, name
    for one in found:
        assert is_a_sentence(one), one
        assert not re.search(rf"\b{name}\b", one.text), f"{name}: {one.text}"
        assert not one.text.startswith("It went on from"), f"{name} has no words of its own: {one.text}"


def test_a_transition_that_only_an_older_database_has_is_told_by_its_states(forged: sqlite3.Connection):
    assert (None, "It went on from ci to release") in said(history(forged, len(FORGED)))


def _wants_more_of_what_is_merged(here: Here) -> list[Given]:
    return [
        i.MrChangesRequested(id="", ticket=here.me.id, author="Eve", text="That too", size="small", repository="api")
    ]


def _planned_anew() -> Script:
    """What is merged already is merged again, so the swarm plans the merge of the other one anew."""
    script = DETOURS["a review requests changes half way"]
    (epic,) = script.epics
    merges = tuple(task for task in epic.shape.tasks if task.kind == "merge")
    shape = replace(epic.shape, tasks=(*epic.shape.tasks, *merges))  # with a place for the new ones
    turns = {Moment("epic", State.RELEASE): (half_way(Do(_wants_more_of_what_is_merged, ALWAYS)),)}
    return replace(script, epics=(replace(epic, shape=shape),), turns=turns)


PLAYED = {"the main epic": MAIN, **DETOURS, "merges are planned anew half way": _planned_anew()}


@pytest.mark.parametrize("name", PLAYED)
def test_the_history_of_every_ticket_that_was_played_can_be_read(tmp_path: Path, name: str):
    script = PLAYED[name]
    with open_core(tmp_path / "swarm.db", script) as core:
        played = run(core, script)
        with played.store.transaction() as con:
            for ticket, moves in con.execute("SELECT ticket, count(*) FROM move GROUP BY ticket").fetchall():
                found = history(con, ticket)
                assert len(found) >= moves and all(is_a_sentence(one) for one in found), found
                assert [one.at for one in found] == sorted(one.at for one in found)
                assert all("None" not in one.text and "_" not in f"{one.who}" for one in found), found
                assert blames_only_what_was_cancelled_too(con, found), found


@pytest.mark.parametrize("merged_one", [False, True], ids=["before-the-first-merge", "half-way"])
def test_merges_that_the_swarm_plans_anew_are_not_cancelled_with_their_epic(tmp_path: Path, merged_one: bool):
    needs = {"app": ["web", "api"], "web": [], "api": []}
    with opened(tmp_path / "swarm.db", repositories=("app", "web", "api"), needs=needs) as running:
        epic = released(running, "app", "web")
        old = running.one("SELECT id FROM release_task WHERE epic = ? AND repository = 'app'", epic)
        if merged_one:
            merge(running, epic, "web")
            running.hand(i.MrChangesRequested, epic, author="Eve", text="That too", repository="api")
            running.run()
        else:
            changes_one_more(running, epic, "api")
        assert (running.state(old), running.state(epic)) == ("cancelled", "release")
        with running.store.transaction() as con:
            title = con.execute("SELECT title FROM version WHERE ticket = ?", (old,)).fetchone()[0]
            assert (None, f"#{old} {title} was cancelled") in said(history(con, epic))
            found = history(con, old)
            assert said(found)[-1] == (None, "It was cancelled, since the release was planned anew")
            assert blames_only_what_was_cancelled_too(con, found)


def test_the_way_of_a_task_in_words(tmp_path: Path):
    with open_core(tmp_path / "swarm.db", MAIN) as core:
        played = run(core, MAIN)
        ((task,), *_) = played.all("SELECT id FROM ticket WHERE level = 'task' ORDER BY id")
        with played.store.transaction() as con:
            told = said(history(con, task))
    assert told[0][1] == "planned it"
    assert [text for _, text in told if text in ("began to build it", "finished building it", "approved the code")] == [
        "began to build it",
        "finished building it",
        "approved the code",
    ]
    assert told[-1] == (None, "It's in the epic's branch now")


# ---- of a swarm that runs -------------------------------------------------------------------------------------------


def takes(there: OneOfThem, ticket: int, role: str, employee: str) -> int:
    """Gives back the work."""
    there._hand(i.TakeWork, ticket=ticket, role=role, employee=employee)  # pyright: ignore[reportPrivateUsage]
    there.core.run_until_quiet()
    return there.one("SELECT max(id) FROM work WHERE ticket = ?", ticket)


def runs(there: OneOfThem, ticket: int, work: int) -> int:
    given = {"ticket": ticket, "work": work, "provider": "claude", "model": "opus", "effort": None, "file": "run.jsonl"}
    return there._hand(RunStarted, **given)  # pyright: ignore[reportPrivateUsage]


@pytest.mark.rule("R4.7-2")
def test_every_run_that_worked_on_a_ticket_is_in_its_history(there: Together):
    shop = there["shop"]
    epic = shop.agreed()
    story = epic + 1
    shop.start(epic)
    (task,) = shop.planned(story, i.TaskPlan("A task", "Build it", (1,)))
    work = takes(shop, task, "coder", "Ada")
    first = runs(shop, task, work)
    assert (("Ada", "began to build it")) in said(of(there, task))
    assert [one.run for one in of(there, task) if one.run] == [str(first)]

    then = i.FailedTry(id="", ticket=task, role="coder", text="the provider was gone")
    shop._hand(i.RunEnded, ticket=task, run=first, how="failed", then=then)  # pyright: ignore[reportPrivateUsage]
    shop.core.run_until_quiet()
    assert ("Ada", "couldn't finish: the provider was gone") in said(of(there, task))

    second = runs(shop, task, takes(shop, task, "coder", "Bo"))
    found = of(there, task)
    assert ("Bo", "is working on it") in said(found)
    assert {one.run for one in found if one.run} == {str(first), str(second)}


def test_what_happens_below_a_ticket_is_in_its_history(there: Together):
    shop = there["shop"]
    epic = shop.agreed()
    shop.start(epic)
    shop.planned(epic + 1, i.TaskPlan("One", "Build it", (1,)), i.TaskPlan("Two", "Build it", (1,)))
    assert "planned 2 tasks" in [text for _, text in said(of(there, epic + 1))]
    shop.cancel(epic + 1)
    shop.core.run_until_quiet()
    assert (None, f"#{epic + 1} A story was cancelled") in said(of(there, epic))
    assert ("You", "cancelled it") in said(of(there, epic + 1))
    assert (None, f"It was cancelled together with #{epic + 1}") in said(of(there, epic + 2))


def test_what_is_cancelled_together_with_a_ticket_is_not_told_there_again(there: Together):
    shop = there["shop"]
    epic = shop.agreed()
    shop.cancel(epic)
    shop.core.run_until_quiet()
    assert (shop.state(epic), shop.state(epic + 1)) == ("cancelled", "cancelled")
    assert not [text for _, text in said(of(there, epic)) if text.startswith("#")]


def test_what_you_did_is_yours(there: Together):
    epic = there["shop"].agreed()
    assert ("You", "said yes to it") in said(of(there, epic))
    assert ("You", "said yes to it") in said(of(there, epic + 1))


# ---- what was found out ---------------------------------------------------------------------------------------------


def _notes(here: Here) -> list[Given]:
    return [i.Note(id="", ticket=here.me.id, role="qa_lead", employee="Quinn", text=f"Found in {here.moment}")]


WITH_NOTES = replace(
    DETOURS["findings in every review of a task"],
    turns=DETOURS["findings in every review of a task"].turns
    | {
        Moment("epic", State.CI): (Do(_notes), Do(_notes)),
        Moment("story 1", State.IN_PROGRESS): (Do(_notes),),
        Moment("task 1", State.READY): (Do(_notes),),
    },
)


@pytest.mark.rule("R4.2-5")
def test_every_note_of_a_played_epic_is_in_the_history_of_its_ticket(tmp_path: Path):
    with open_core(tmp_path / "swarm.db", WITH_NOTES) as core:
        played = run(core, WITH_NOTES)
        saved = played.all("SELECT n.ticket, n.text, v.at FROM note n JOIN event v ON v.id = n.id ORDER BY n.id")
        assert len(saved) == 4
        with played.store.transaction() as con:
            for ticket in {one for one, _, _ in saved}:
                found = history(con, ticket)
                assert [one.at for one in found] == sorted(one.at for one in found)
                told = [(one.who, one.text, one.note, one.at) for one in found if one.note is not None]
                assert told == [("Quinn", "attached a note", text, at) for its, text, at in saved if its == ticket]


@pytest.mark.rule("R4.2-5")
def test_a_note_leads_to_the_run_of_whoever_wrote_it(there: Together):
    shop = there["shop"]
    epic = shop.agreed()
    shop.start(epic)
    (task,) = shop.planned(epic + 1, i.TaskPlan("One", "Build it", (1,)))
    ada = runs(shop, task, takes(shop, task, "coder", "Ada"))
    for role, employee, text in (
        ("coder", "Ada", "No **index**"),
        ("coder", "Bo", "Neither here"),
        ("dev_lead", None, "Nobody knows who"),
    ):
        shop.core.hand_in(i.Note(id=text, ticket=task, role=role, employee=employee, text=text))
    told = [(one.who, one.note, one.run) for one in of(there, task) if one.note is not None]
    assert told == [
        ("Ada", "No **index**", str(ada)),
        ("Bo", "Neither here", None),
        ("Dev lead", "Nobody knows who", None),
    ]


def test_a_question_why_it_went_on_and_its_reply_are_sent_as_they_were_written(there: Together):
    """They are Markdown, and so not a part of the sentence about them."""
    shop = there["shop"]
    epic = shop.agreed()
    shop.start(epic)
    (task,) = shop.planned(epic + 1, i.TaskPlan("One", "Build it", (1,)))
    ada = runs(shop, task, takes(shop, task, "coder", "Ada"))
    question, why, reply = "Ben says:\n\n> It's `wrong`\n\nIs it?", "Only **you** know", "Yes, as in #1"
    shop.core.hand_in(i.Ask(id="q", ticket=task, role="coder", asked="dev_lead", text=question, employee="Ada"))
    shop.core.run_until_quiet()
    shop.core.hand_in(i.PassOn(id="p", ticket=task, role="dev_lead", to="owner", text=why))
    shop.core.hand_in(i.Reply(id="r", ticket=task, role="owner", text=reply))
    shop.core.run_until_quiet()
    (asked,) = shop.core.questions()
    answers = {name: name == "answered" for name in asked.transitions}
    shop.core.hand_in(i.LlmAnswer(id="a", ticket=task, question=asked.id, answers=answers))
    shop.core.run_until_quiet()
    told = [(one.who, one.text, one.note, one.all_note) for one in of(there, task) if one.note is not None]
    assert told == [
        ("Ada", "asked the dev lead", question, None),
        ("Dev lead", "passed the question on to you", why, None),
        ("You", "replied", reply, None),
    ]
    assert str(ada) in [one.run for one in of(there, task) if one.note == question]
