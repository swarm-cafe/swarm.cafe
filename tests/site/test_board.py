"""The board: which columns it has, what a card says, and in which order they are."""

import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.chat.chat import Place, Post
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.core import inputs as i
from swarm_cafe.core.core import Core
from swarm_cafe.website.data import BoardPage, Card, Missing
from swarm_cafe.website.pages import page
from swarm_cafe.website.pages.board import LATEST, works_of
from tests.site.conftest import Site, looking, until
from tests.site.test_chat_pages import new_id
from tests.site.test_history import runs, takes
from tests.site.test_writing import breaks
from tests.support.played import run
from tests.support.projects import OneOfThem, Together
from tests.support.scripts import DETOURS, MAIN
from tests.support.team import open_core
from tests.support.world import World

EPICS, STORIES, TASKS = (f"/p/shop/board/{level}" for level in ("epics", "stories", "tasks"))


def board(there: Together, address: str = EPICS) -> BoardPage:
    with looking(there) as read:
        found = page(read, address)
    assert isinstance(found, BoardPage), found
    return found


def cards(there: Together, address: str = EPICS) -> dict[str, list[int]]:
    return {one.state: [card.id for card in one.cards] for one in board(there, address).columns}


def card(there: Together, ticket: int, address: str = EPICS) -> Card:
    return next(one for column in board(there, address).columns for one in column.cards if one.id == ticket)


def built(shop: OneOfThem, tasks: int = 2) -> tuple[int, int, list[int]]:
    """An epic in progress, its story, and that one's tasks, each after the one before."""
    epic = shop.agreed()
    shop.start(epic)
    plans = [i.TaskPlan(f"Task {n}", "Build it", (1,), after=(n - 1,) if n else ()) for n in range(tasks)]
    return epic, epic + 1, shop.planned(epic + 1, *plans)


def asks(shop: OneOfThem, ticket: int, asked: str, text: str = "Which one?") -> None:
    given = i.Ask(id=new_id(), ticket=ticket, role="coder", asked=asked, text=text)
    shop.core.hand_in(given)
    shop.core.run_until_quiet()


@pytest.mark.rule("R10.5-1")
def test_only_states_with_tickets_are_columns(there: Together):
    shop = there["shop"]
    waits = shop.written()
    epic, story, tasks = built(shop)
    assert cards(there) == {"backlog": [waits], "in_progress": [epic]}
    assert cards(there, STORIES) == {"backlog": [waits + 1], "in_progress": [story]}
    assert cards(there, TASKS) == {"ready": tasks}
    everything = ("backlog", "ready", "blocked", "in_progress", "product_review")
    assert board(there).empty == (
        *(state for state in everything if state not in ("backlog", "in_progress")),
        *("code_review", "qa_review", "ci", "release", "done", "cancelled"),
    )
    # a level only has the states that its tickets can have
    assert board(there, STORIES).empty == ("ready", "blocked", "product_review", "done", "cancelled")
    assert board(there, TASKS).level == "tasks" and "backlog" not in board(there, TASKS).empty


def test_a_board_without_a_ticket_is_empty(there: Together):
    found = board(there)
    assert found.columns == () and len(found.empty) == 11 and found.ticket is None


@pytest.mark.rule("R10.5-2")
def test_a_card_says_what_it_is_who_works_on_it_and_what_it_waits_for(there: Together):
    shop = there["shop"]
    waits = shop.written(title="Gift cards")
    found = card(there, waits)
    assert (found.title, found.who, found.waits_for, found.waits_for_you) == (
        "Gift cards",
        (),
        "Waits for your yes",
        True,
    )

    epic, story, (first, second) = built(shop)
    assert card(there, first, TASKS).waits_for == "Waits for a free coder"
    assert card(there, second, TASKS).waits_for == f"Waits for #{first}"
    assert not card(there, second, TASKS).waits_for_you

    takes(shop, first, "coder", "Ada")
    for ticket, address in ((first, TASKS), (story, STORIES), (epic, EPICS)):
        found = card(there, ticket, address)
        assert (found.who, found.waits_for, found.waits_for_you) == (("Ada",), None, False)
    assert (card(there, epic).done, card(there, epic).children) == (0, 1)
    assert (card(there, story, STORIES).done, card(there, story, STORIES).children) == (0, 2)

    asks(shop, first, "owner")
    assert (card(there, first, TASKS).waits_for, card(there, first, TASKS).waits_for_you) == (
        "Waits for your answer",
        True,
    )
    for ticket, address in ((story, STORIES), (epic, EPICS)):
        found = card(there, ticket, address)
        assert (found.waits_for, found.waits_for_you) == (f"Waits for your answer on #{first}", True)


@pytest.mark.parametrize("name", ["main", *DETOURS])
def test_what_a_ticket_waits_for_is_said_in_a_few_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str):
    """At every moment of a script."""
    script = MAIN if name == "main" else DETOURS[name]
    before = Core.run_until_quiet

    def looks(core: Core, *given: Any, **more: Any) -> Any:
        done = before(core, *given, **more)
        with core._store.transaction() as con:  # pyright: ignore[reportPrivateUsage]
            waits = works_of(con, datetime(2026, 1, 1, tzinfo=UTC), runs=True).waits
            for (ticket,) in con.execute("SELECT ticket FROM work WHERE employee = 'swarm' AND ended IS NULL"):
                assert waits[ticket].text == "The swarm works on it", ticket
            for wait in waits.values():
                assert (
                    re.match("(Waits for:?|Tries again at|The swarm works on) ", wait.text) and ";" not in wait.text
                ), wait
                assert len(wait.text) < 60, wait
        return done

    monkeypatch.setattr(Core, "run_until_quiet", looks)
    with open_core(tmp_path / "swarm.db", script) as core:
        run(core, script)


def halts(shop: OneOfThem, ticket: int, role: str, employee: str) -> int:
    """Its account is used up in the middle. Gives back the run."""
    run = runs(shop, ticket, takes(shop, ticket, role, employee))
    shop.core.hand_in(i.RunEnded(id=new_id(), ticket=ticket, run=run, how="interrupted", halted=f"halted/{run}"))
    shop.core.run_until_quiet()
    return run


def two_stories(shop: OneOfThem, task: str) -> tuple[int, int, int, int]:
    """An epic, a story with a task in this state, that one, and a story without a plan."""
    world = World()
    epic = world.epic("in_progress")
    story = world.story(epic, "in_progress")
    first, other = world.task(story, task), world.story(epic, "in_progress")
    world.save(shop.store)
    return epic, story, first, other


@pytest.mark.rule("R10.5-2")
def test_a_card_says_when_the_swarm_itself_works_on_it(there: Together):
    shop = there["shop"]
    epic, story, task, other = two_stories(shop, "release")
    takes(shop, task, "swarm", "swarm")
    found = card(there, task, TASKS)
    assert (found.who, found.waits_for, found.waits_for_you) == ((), "The swarm works on it", False)
    for ticket, address in ((story, STORIES), (epic, EPICS)):
        assert card(there, ticket, address).waits_for == f"The swarm works on #{task}"
    takes(shop, other, "dev_lead", "Dan")
    assert (card(there, epic).who, card(there, epic).waits_for) == (("Dan",), f"The swarm works on #{task}")
    assert (card(there, other, STORIES).who, card(there, other, STORIES).waits_for) == (("Dan",), None)


@pytest.mark.rule("R10.5-2")
def test_a_card_says_that_its_work_is_halted_and_on_what(there: Together):
    shop = there["shop"]
    epic, story, task, other = two_stories(shop, "in_progress")
    run = halts(shop, task, "coder", "Ada")
    found = card(there, task, TASKS)
    assert (found.who, found.waits_for, found.waits_for_you) == (("Ada",), "Ada is halted on it", False)
    for ticket, address in ((story, STORIES), (epic, EPICS)):
        assert card(there, ticket, address).waits_for == f"Ada is halted on #{task}"
    halts(shop, other, "dev_lead", "Dan")
    assert card(there, epic).waits_for == f"Work is halted on #{task} and #{other}"

    # the session goes on in another run
    work = shop.one("SELECT work FROM run WHERE id = ?", run)
    given: dict[str, Any] = {"provider": "claude", "model": "opus", "effort": None, "file": "again.jsonl"}
    shop.core.hand_in(i.RunStarted(id=new_id(), ticket=task, work=work, continues=run, **given))
    assert card(there, task, TASKS).waits_for is None
    assert card(there, epic).waits_for == f"Dan is halted on #{other}"


def test_what_is_halted_is_said_in_a_project_that_does_not_run_too(there: Together):
    shop = there["shop"]
    _, _, task, _ = two_stories(shop, "in_progress")
    halts(shop, task, "coder", "Ada")
    breaks(there)
    assert (card(there, task, TASKS).who, card(there, task, TASKS).waits_for) == ((), "Ada is halted on it")


def test_a_card_counts_the_comments(there: Together):
    shop = there["shop"]
    epic = shop.written()
    for text in ("One", "Two"):
        shop.core.chat.hand_in(Post(new_id(), HUMAN, Place(ticket=epic), text))
    assert card(there, epic).comments == 2


def test_a_question_for_somebody_else_does_not_wait_for_you(there: Together):
    shop = there["shop"]
    _, _, (first, _) = built(shop)
    takes(shop, first, "coder", "Ada")
    asks(shop, first, "dev_lead")
    found = card(there, first, TASKS)
    assert (found.waits_for, found.waits_for_you) == ("Waits for the dev lead", False)


@pytest.mark.rule("R10.5-3")
def test_cards_are_in_the_order_of_the_epics(there: Together):
    shop = there["shop"]
    first, second, third = (shop.written() for _ in range(3))
    assert cards(there) == {"backlog": [first, second, third]}
    shop.reorder(third, first, second)
    assert cards(there) == {"backlog": [third, first, second]}
    assert cards(there, STORIES) == {"backlog": [third + 1, first + 1, second + 1]}


@pytest.mark.rule("R10.5-4")
def test_a_card_moves_when_its_ticket_does(there: Together, its_site: Site):
    shop = there["shop"]
    epic = shop.agreed()

    def column(sent: object) -> str:
        assert isinstance(sent, dict)
        return next(one["state"] for one in sent["page"]["columns"] if one["cards"][0]["id"] == epic)  # pyright: ignore

    with its_site.live(EPICS) as live:
        assert column(live.until(1)) == "ready"
        shop.start(epic)
        until(lambda: column(live.sent[-1]) == "in_progress")


def test_finished_columns_have_the_latest_and_more_on_demand(there: Together):
    shop = there["shop"]
    epics = [shop.written() for _ in range(LATEST + 3)]
    for epic in epics:
        shop.cancel(epic)
        shop.core.run_until_quiet()
    (column,) = board(there).columns
    assert [one.id for one in column.cards] == epics[: -LATEST - 1 : -1] and column.more == 3
    (column,) = board(there, f"{EPICS}?cancelled={LATEST + 2}").columns
    assert [one.id for one in column.cards] == epics[:0:-1] and column.more == 1
    (column,) = board(there, f"{EPICS}?cancelled=1000&done=7").columns
    assert len(column.cards) == LATEST + 3 and column.more == 0
    assert column.cards[0].waits_for is None


@pytest.mark.parametrize("address", [EPICS, f"{EPICS}/1", "/p/shop/tickets/1"])
def test_a_project_in_its_first_import_has_no_board(there: Together, address: str):
    there.shared.comes_to("shop", "importing")
    with looking(there) as read:
        assert page(read, address) == Missing("missing", None, None)


def test_there_is_no_other_board(there: Together):
    with looking(there) as read:
        for address in ("/p/shop/board", "/p/shop/board/ideas", "/p/nothing/board/epics", f"{EPICS}/77", f"{EPICS}/x"):
            assert isinstance(page(read, address), Missing), address


def test_a_board_with_many_tickets_is_there_at_once(there: Together):
    shop = there["shop"]
    for _ in range(60):
        shop.written()
    began = time.monotonic()
    assert len(board(there).columns[0].cards) == 60
    assert time.monotonic() - began < 2
