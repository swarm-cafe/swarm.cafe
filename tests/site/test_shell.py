"""What is around every page: the swarm, its projects, and the channels and employees of the selected one."""

import uuid
from pathlib import Path

import pytest

from swarm_cafe.chat.chat import Place, Post, RunFacts, Seen
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.home import Home
from swarm_cafe.runner.desk import Desk
from swarm_cafe.website.changes import Changes
from swarm_cafe.website.data import ChannelPage, Shell
from swarm_cafe.website.pages import page
from swarm_cafe.website.pages.shell import only, shell
from tests.site.conftest import Site, looking, website
from tests.support.projects import Together, together

GENERAL = "/p/shop/channels/general"


def around(there: Together, address: str = GENERAL, selected: str | None = None) -> Shell:
    with looking(there) as read:
        return shell(read, address, selected, only("1", "default"))


@pytest.mark.rule("R10.1-3")
def test_it_names_the_swarm(tmp_path: Path, files: Path):
    for name in ("default", "second"):
        home = Home(tmp_path / "home", name)
        with website(home, Desk(None), Changes(), files) as site, site.live("/help") as live:  # pyright: ignore[reportArgumentType]
            assert live.until(1)["shell"]["swarm"] == name


@pytest.mark.rule("R10.1-7")
def test_without_a_project_there_is_help(tmp_path: Path, files: Path):
    with together(tmp_path) as there, website(there.home, there.outer.asks, there.changes, files) as site:
        there.shared.tell("one", "Hello")
        with site.live("/help") as live:
            found = live.until(1)
    assert found["page"]["can_write"] and found["page"]["threads"][-1]["first"]["text"] == "Hello"
    assert (found["shell"]["project"], found["shell"]["projects"], found["shell"]["channels"]) == (None, [], [])
    assert found["shell"]["help_unread"] >= 1


def test_it_has_the_channels_and_employees_of_the_project(there: Together):
    found = around(there)
    assert (found.project, [one.name for one in found.projects], found.note) == ("shop", ["shop"], None)
    assert found.projects[0].employees == len(found.employees) > 1
    assert found.note_leads_to is None
    assert [one.name for one in found.channels] == ["general", "product", "dev", "instructions"]
    assert found.employees[0].name == "Ada" and not found.employees[0].working
    assert ("Quinn", "quinn") in [(one.name, one.tag) for one in found.employees]


def test_an_employee_that_works_is_marked(there: Together):
    chat = there["shop"].core.chat
    chat.hand_in(Post(uuid.uuid4().hex, HUMAN, Place("general"), "@quinn is it tested?"))
    (wait,) = chat.sessions()
    facts = RunFacts(provider="scripted", model="one", effort=None, file="run.jsonl")
    chat.start_session(uuid.uuid4().hex, facts, wait.employee, [one.id for one in wait.messages])
    assert [one.name for one in around(there).employees if one.working] == ["Quinn"]
    there.shared.comes_to("shop", "wrong", "It ended with an error")
    assert not [one.name for one in around(there).employees if one.working]


def test_a_page_of_no_project_keeps_the_selected_one(tmp_path: Path):
    with together(tmp_path, "blog", "shop") as there:
        assert around(there, "/help", "shop").project == "shop"
        assert around(there, "/help").project == "blog"
        assert around(there, "/help", "gone").project == "blog"
        assert around(there, GENERAL, "blog").project == "shop"
        there.shared.comes_to("blog", "archived")
        assert around(there, "/help", "blog").project == "shop"
        assert [one.name for one in around(there).projects] == ["shop"]
        found = around(there, "/p/blog/channels/general")  # it can still be opened from the settings
        assert found.project == "blog" and found.note is not None and "archived" in found.note
        assert found.note_leads_to == "settings"


@pytest.mark.parametrize(
    ("state", "in_menu", "says", "leads_to"),
    [
        ("importing", "is being imported", "is being imported", "import"),
        ("import_failed", "needs your answer", "Because of this", "import"),
        ("wrong", "doesn't run", "shop doesn't run. Because of this", "settings"),
        ("needs_remote", "doesn't run", "shop doesn't run. Because of this", "settings"),
    ],
)
def test_a_project_that_does_not_work_says_why_and_where_to_go(
    there: Together, state: str, in_menu: str, says: str, leads_to: str
):
    there.shared.comes_to("shop", state, "Because of this")  # pyright: ignore[reportArgumentType]
    found = around(there)
    assert found.projects[0].note == in_menu and found.note is not None and says in found.note
    assert found.note_leads_to == leads_to


def test_help_counts_its_own_messages(there: Together):
    before = around(there).help_unread
    there.shared.tell("one", "Hello")
    assert around(there).help_unread == before + 1
    with looking(there) as read:
        found = page(read, "/help")
    assert isinstance(found, ChannelPage) and found.unread_to is not None
    there.outer.help.write(Seen(uuid.uuid4().hex, Place("help"), found.unread_to))
    assert around(there).help_unread == 0


def test_settings_that_cannot_be_read_leave_what_every_project_has(there: Together):
    (there.home.project("shop").settings / "project.yaml").write_text("employees: [")
    found = around(there)
    assert [one.name for one in found.channels] == ["general", "instructions"] and found.employees == ()
    assert found.projects[0].employees == 0


def test_a_project_whose_database_is_damaged_is_still_in_the_menu(there: Together, its_site: Site):
    there.close()
    there.home.project("shop").database.write_text("no database" * 100)
    try:
        with its_site.live(GENERAL) as live:
            found = live.until(1)
            assert found["page"]["page"] == "missing" and found["shell"]["projects"][0]["name"] == "shop"
            assert found["page"]["leads_to"] == "settings"
        with its_site.live("/p/other/channels/general") as live:
            assert live.until(1)["page"]["leads_to"] is None
    finally:
        for file in there.home.project("shop").folder.glob("swarm.db*"):
            file.unlink()
        there.open()
