"""The workflow: its states and transitions from the running definition, and the way of a ticket through it."""

import pytest

from swarm_cafe.website.data import Missing, WorkflowPage
from swarm_cafe.website.pages import page
from swarm_cafe.workflow import MACHINES
from swarm_cafe.workflow.types import Level
from tests.site.conftest import looking
from tests.site.test_board import asks, built
from tests.site.test_history import takes
from tests.site.test_ticket import reviewed
from tests.site.test_writing import breaks
from tests.support.projects import Together


def workflow(there: Together, address: str) -> WorkflowPage:
    with looking(there) as read:
        found = page(read, f"/p/shop/workflow/{address}")
    assert isinstance(found, WorkflowPage), found
    return found


@pytest.mark.rule("R10.9-1")
@pytest.mark.parametrize("level", [level.value for level in Level])
def test_every_state_and_every_transition_of_the_running_definition_is_there(there: Together, level: str):
    found, machine = workflow(there, level), MACHINES[Level(level)]
    assert (found.project, found.level) == ("shop", level)
    assert [one.name for one in found.states] == [state.value for state in machine.states]
    assert {(level, one.source, one.name, one.target) for one in found.transitions} == machine.moves()
    assert len(found.transitions) == len(machine.moves())
    assert all(one.meaning for one in found.states) and all(one.title and one.applies for one in found.transitions)
    assert (found.ticket, found.at, found.since, found.way) == (None, None, None, ())


@pytest.mark.rule("R10.9-1")
def test_what_is_rare_leads_to_blocked_to_cancelled_or_out_of_order_to_done(there: Together):
    for level, last in (("epic", "release"), ("story", "product_review"), ("task", "release")):
        for one in workflow(there, level).transitions:
            out_of_order = one.target == "done" and one.source != last
            assert one.rare == (one.target in ("blocked", "cancelled") or out_of_order), one
    rare = {(one.source, one.name) for one in workflow(there, "task").transitions if one.rare}
    assert ("ready", "wait-over") in rare and ("release", "merged") not in rare and ("ci", "ci-failed") not in rare


def test_it_says_what_a_model_decides(there: Together):
    decided = {one.name: one.decided_by for one in workflow(there, "epic").transitions}
    assert (decided["agreed"], decided["built"]) == ("model", "swarm")


@pytest.mark.rule("R10.9-2")
def test_a_ticket_has_its_state_and_its_way(there: Together):
    shop = there["shop"]
    epic, story, (task, _) = built(shop)
    found = workflow(there, f"epic?ticket={epic}")
    assert (found.ticket, found.at, found.way) == (epic, "in_progress", ("backlog", "ready", "in_progress"))
    assert found.since == shop.one(
        "SELECT at FROM event WHERE id = (SELECT max(step) FROM move WHERE ticket = ?)", epic
    )
    assert workflow(there, f"story?ticket={story}").at == "in_progress"

    reviewed(shop, task)
    found = workflow(there, f"task?ticket={task}")
    assert found.way == ("ready", "in_progress", "code_review", "in_progress") and found.at == "in_progress"


@pytest.mark.rule("R10.9-2")
def test_a_rare_transition_is_part_of_the_way(there: Together):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    takes(shop, task, "coder", "Ada")
    asks(shop, task, "owner")
    found = workflow(there, f"task?ticket={task}")
    assert (found.at, found.way) == ("blocked", ("ready", "in_progress", "blocked"))


def test_you_can_choose_among_the_tickets_of_this_level(there: Together):
    shop = there["shop"]
    epic, story, tasks = built(shop)
    waits = shop.written()
    assert [(one.id, one.state) for one in workflow(there, "epic").tickets] == [
        (waits, "backlog"),
        (epic, "in_progress"),
    ]
    assert {one.id for one in workflow(there, "story").tickets} == {story, waits + 1}
    assert [(one.id, one.title) for one in workflow(there, "task").tickets] == [
        (tasks[1], "Task 1"),
        (tasks[0], "Task 0"),
    ]


def test_an_older_ticket_than_those_can_be_the_selected_one(there: Together, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("swarm_cafe.website.pages.workflow.TICKETS", 2)
    shop = there["shop"]
    epics = [shop.written() for _ in range(3)]
    assert [one.id for one in workflow(there, "epic").tickets] == [*reversed(epics[1:])]
    assert [one.id for one in workflow(there, f"epic?ticket={epics[0]}").tickets] == [*reversed(epics)]


def test_a_ticket_that_is_not_there_or_of_another_level_is_missing(there: Together):
    epic, _, _ = built(there["shop"])
    for address in (f"story?ticket={epic}", "epic?ticket=999", "epics"):
        with looking(there) as read:
            assert isinstance(page(read, f"/p/shop/workflow/{address}"), Missing), address


def test_a_project_that_does_not_run_has_its_workflow_too(there: Together):
    epic, _, _ = built(there["shop"])
    breaks(there)
    assert workflow(there, f"epic?ticket={epic}").at == "in_progress"
