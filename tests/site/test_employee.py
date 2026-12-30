"""The page of an employee: its role, its channels, and what it's doing now."""

import pytest

from swarm_cafe.chat.team import HUMAN
from swarm_cafe.core import inputs as i
from swarm_cafe.website.data import EmployeePage, Missing
from swarm_cafe.website.pages import page
from swarm_cafe.website.pages.employee import LATEST
from tests.site.conftest import looking
from tests.site.test_board import built
from tests.site.test_chat_pages import new_id, says
from tests.site.test_run import file_in, session, works
from tests.site.test_writing import breaks
from tests.support.projects import OneOfThem, Together


def employee(there: Together, name: str) -> EmployeePage:
    with looking(there) as read:
        found = page(read, f"/p/shop/employees/{name}")
    assert isinstance(found, EmployeePage), found
    return found


def ended(shop: OneOfThem, run: int, task: int) -> None:
    shop._hand(i.RunEnded, ticket=task, run=run, how="handed_in")  # pyright: ignore[reportPrivateUsage]


@pytest.mark.rule("R10.7-1")
def test_an_employee_has_its_role_its_channels_and_what_it_does_now(there: Together):
    shop = there["shop"]
    _, _, (first, _) = built(shop)
    found = employee(there, "Ada")
    assert (found.name, found.role, found.does) == ("Ada", "coder", "Builds the tasks")
    assert (found.model, found.effort) == ("one", "high")
    assert "general" in found.channels and "instructions" not in found.channels
    assert found.now == found.before == () and found.note is None

    run, _ = works(shop, first)
    (now,) = employee(there, "Ada").now
    assert (now.run, now.what, now.ended) == (f"/p/shop/runs/{run}", "builds", None)
    assert now.ticket is not None and (now.ticket.id, now.ticket.title) == (first, "Task 0")
    assert employee(there, "Quinn").now == ()

    ended(shop, run, first)
    found = employee(there, "Ada")
    assert found.now == () and [(one.what, one.how) for one in found.before] == [("worked on", "finished")]


def test_what_was_done_last_is_first_and_the_chat_is_there_too(there: Together):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    chat = shop.core.chat
    run, _ = works(shop, task, "coder", "Ada")
    ended(shop, run, task)
    says(there, HUMAN, "@ada is it done?")
    read = session(chat, file_in(shop))
    chat.end_session(read, i.RunEnded(id=new_id(), run=read, how="failed", why="the time was up"))
    assert [(one.what, one.how) for one in employee(there, "Ada").before] == [
        ("read #general", "failed"),
        ("worked on", "finished"),
    ]


def test_only_the_latest_runs_are_there(there: Together):
    shop = there["shop"]
    chat = shop.core.chat
    last = 0
    for _ in range(LATEST + 2):
        says(there, HUMAN, "@quinn and now?")
        last = session(chat, file_in(shop))
        chat.end_session(last, i.RunEnded(id=new_id(), run=last, how="handed_in"))
    found = employee(there, "Quinn").before
    assert len(found) == LATEST and found[0].run == f"/p/shop/runs/{last}"


def test_nobody_does_anything_in_a_project_that_does_not_run(there: Together):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    works(shop, task)
    breaks(there)
    found = employee(there, "Ada")
    assert found.now == () and [one.ended for one in found.before] == [None]


def test_who_has_left_the_team_still_has_its_runs(there: Together):
    shop = there["shop"]
    _, _, (task, _) = built(shop)
    works(shop, task)
    settings = shop.home.settings / "project.yaml"
    settings.write_text(settings.read_text().replace("Ada", "Eva"))
    found = employee(there, "Ada")
    assert found.role == "coder" and found.model is None and found.channels == ()
    assert found.note == "Ada isn't in the team any more."
    with looking(there) as read:
        assert isinstance(page(read, "/p/shop/employees/Nobody"), Missing)
        assert isinstance(page(read, "/p/shop/employees/swarm"), Missing)
