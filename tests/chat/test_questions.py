"""Questions about tickets and their answers are messages on the ticket, and the ticket's own work goes on with them."""

from typing import Any

import pytest

from swarm_cafe.chat import questions
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.core.inputs import Ask, Interrupted, PassOn, Reply, TakeWork
from swarm_cafe.workflow.types import CODER, DEV_LEAD, PRODUCT_MANAGER
from tests.chat.conftest import CHANNELS, LEAD, PM, THE_CODER, Timed
from tests.support.running import Running
from tests.support.world import DEV, World, contents
from tests.support.world import PM as MANAGER

CODES: dict[str, Any] = {"role": CODER, "employee": THE_CODER}
LEADS: dict[str, Any] = {"role": DEV_LEAD, "employee": LEAD}


@pytest.fixture
def building(running: Running) -> tuple[Timed, int]:
    """A task that a coder works on."""
    world = World()
    task = world.task(world.story(world.epic()), "in_progress")
    chat = Timed(running, world=world)
    running.hand(TakeWork, task, **CODES)
    running.run()
    return chat, task


def said(chat: Timed, ticket: int) -> list[tuple[int, str, str]]:
    return [(one.id, one.author, one.text) for one in chat.messages(f"#{ticket}")]


def tags(chat: Timed, message: int) -> list[tuple[str, int]]:
    return chat.running.all("SELECT employee, wakes FROM chat_tag WHERE message = ?", message)


def wakes_nobody(chat: Timed) -> None:
    assert chat.awake() == [] and chat.call() is None


def test_each_is_one_message_on_the_ticket(building: tuple[Timed, int]):
    chat, task = building
    running = chat.running
    asked = running.hand(Ask, task, **CODES, asked=DEV, text="Which table?")
    assert said(chat, task) == [(asked, THE_CODER, "@dev-lead Which table?")]
    assert tags(chat, asked) == [(LEAD, 0)]
    wakes_nobody(chat)
    running.run()
    work = running.hand(TakeWork, task, **LEADS)
    passed = running.hand(PassOn, task, **LEADS, to=MANAGER, text="It changes the product", work=work)
    assert said(chat, task)[1:] == [(passed, LEAD, "@product-manager It changes the product")]
    assert tags(chat, passed) == [(PM, 0)]
    wakes_nobody(chat)
    answer = running.hand(Reply, task, role=PRODUCT_MANAGER, employee=PM, text="The old one, as @nobody said")
    assert said(chat, task)[2:] == [(answer, PM, "The old one, as @nobody said")] and tags(chat, answer) == []
    assert running.one("SELECT employee FROM result WHERE id = ?", answer) == PM
    running.run()
    assert running.state(task) == "in_progress"
    wakes_nobody(chat)
    assert len(said(chat, task)) == 3


def test_what_is_refused_leaves_no_message(building: tuple[Timed, int]):
    chat, task = building
    before = contents(chat.running.store)
    with pytest.raises(NotAllowed):
        chat.running.hand(Reply, task, **LEADS, text="Nobody has asked")
    assert contents(chat.running.store) == before


def test_a_question_that_comes_too_late_is_no_message(building: tuple[Timed, int]):
    """The ticket doesn't wait for an answer then."""
    chat, task = building
    work = chat.running.one("SELECT id FROM work")
    chat.running.hand(Interrupted, task, **CODES, work=work, reason="stopped")
    chat.running.hand(Ask, task, **CODES, work=work, asked="owner", text="Which table?")
    assert said(chat, task) == [] and chat.running.state(task) == "in_progress"


@pytest.mark.rule("R4.7-4", "R5.5-1", "R5.5-2")
def test_a_question_to_you_tags_you_and_your_answer_lets_it_go_on(building: tuple[Timed, int]):
    chat, task = building
    asked = chat.running.hand(Ask, task, **CODES, asked="owner", text="Which blue?")
    assert tags(chat, asked) == [(HUMAN, 0)] and said(chat, task)[0][2] == "@human Which blue?"
    chat.running.run()
    assert chat.running.state(task) == "blocked"
    wakes_nobody(chat)
    chat.you(f"#{task}", "Dark blue")
    chat.running.run()
    assert chat.running.state(task) == "in_progress"


def test_the_one_who_is_tagged_answers(building: tuple[Timed, int]):
    """With several of that role, the one with the fewest runs is tagged, and nobody else takes the question."""
    chat, task = building
    chat.team({LEAD: DEV_LEAD, "Lea": DEV_LEAD, PM: PRODUCT_MANAGER, THE_CODER: CODER}, CHANNELS)
    assert chat.chat.asked(task) is None
    chat.says(THE_CODER, "#general", "@dev-lead hello?")
    chat.session(LEAD)
    asked = chat.running.hand(Ask, task, **CODES, asked=DEV, text="Which table?")
    chat.running.run()
    assert tags(chat, asked) == [("Lea", 0)] and chat.chat.asked(task) == "Lea"
    chat.team({LEAD: DEV_LEAD, PM: PRODUCT_MANAGER, THE_CODER: CODER}, CHANNELS)
    assert chat.chat.asked(task) is None  # Lea has left, so any dev lead can


def test_when_nobody_has_that_role_nobody_is_tagged(building: tuple[Timed, int]):
    chat, task = building
    chat.team({LEAD: DEV_LEAD, THE_CODER: CODER}, {})
    asked = chat.running.hand(Ask, task, **CODES, asked=MANAGER, text="Which table?")
    chat.running.run()
    assert said(chat, task) == [(asked, THE_CODER, "Which table?")] and tags(chat, asked) == []
    wakes_nobody(chat)
    with chat.con() as con:
        assert questions.asked(con, chat.chat.team, task) is None
