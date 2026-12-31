"""Activity: what is in it, what waits for you, and what is new."""

import sqlite3
import time
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.chat.chat import Place, Post, React, Seen
from swarm_cafe.chat.team import HELP, HUMAN
from swarm_cafe.core import inputs as i
from swarm_cafe.core.core import Core
from swarm_cafe.core.waiting import can_wait_for_you, waiting, waits_for_you
from swarm_cafe.home import Home, write_whole
from swarm_cafe.projects.store import AccountRefused
from swarm_cafe.store.db import Store
from swarm_cafe.website.data import ActivityPage, Item, Missing
from swarm_cafe.website.pages import activity as its
from swarm_cafe.website.pages import page
from swarm_cafe.website.pages.activity import LONG, MOST, beginning, count_new, items
from swarm_cafe.website.pages.shell import only, shell
from swarm_cafe.workflow import MACHINES
from tests.projects.test_importing import project, tries
from tests.site.conftest import looking
from tests.site.test_board import built
from tests.site.test_chat_pages import leaves, new_id
from tests.site.test_history import takes
from tests.site.test_writing import breaks
from tests.support.played import run
from tests.support.projects import OneOfThem, Together, together
from tests.support.scripts import DETOURS, MAIN
from tests.support.team import open_core
from tests.support.world import World


def activity(there: Together, address: str = "/activity") -> ActivityPage:
    with looking(there) as read:
        found = page(read, address)
    assert isinstance(found, ActivityPage), found
    return found


def everything(there: Together) -> list[Item]:
    """But what the swarm itself tells you in `#help`."""
    return [one for one in activity(there).items if one.project is not None]


def only_one(there: Together) -> Item:
    (one,) = everything(there)
    return one


def new(there: Together, project: str | None = "shop") -> int:
    with looking(there) as read:
        return count_new(read, project)


def says(there: Together, author: str, text: str, project: str = "shop", **place: Any) -> int:
    return there[project].core.chat.hand_in(Post(new_id(), author, Place(**place), text))


def sees(there: Together, until: int, **place: Any) -> None:
    there["shop"].core.chat.hand_in(Seen(new_id(), Place(**place), until))


def reacts(there: Together, message: int) -> None:
    there["shop"].core.chat.hand_in(React(new_id(), HUMAN, message, "👍"))


def tells(core: Core) -> None:
    """What the loop of the swarm does."""
    for one in core.told(""):
        if one.place is not None:
            core.chat.tell(one)


def blocked(shop: OneOfThem) -> tuple[int, int]:
    """A task that Ada asks something about. Gives back the number of the question too."""
    _, _, (task, _) = built(shop)
    takes(shop, task, "coder", "Ada")
    given = i.Ask(id=new_id(), ticket=task, role="coder", asked="owner", text="Which one?", employee="Ada")
    question = shop.core.hand_in(given)
    shop.core.run_until_quiet()
    return task, question


# ---- what is in it --------------------------------------------------------------------------------------------------


@pytest.mark.rule("R10.2-1")
def test_a_message_that_tags_you(there: Together):
    says(there, "Ada", "Nobody has to know this", channel="general")
    first = says(there, "Ada", "@human is this **right**?", channel="general")
    found = only_one(there)
    assert (found.id, found.kind, found.title) == (f"shop/{first}", "message", "Mentioned you in #general")
    assert (found.who, found.text, found.new, found.waits_for_you) == ("Ada", "@human is this right?", True, True)
    assert found.opens == f"/activity/shop/{first}"


@pytest.mark.rule("R10.2-1")
def test_replies_in_a_thread_you_wrote_in(there: Together):
    foreign = says(there, "Ada", "A thread", channel="general")
    says(there, "Quinn", "Not for you", channel="general", thread=foreign)
    says(there, HUMAN, "Now I'm in it", channel="general", thread=foreign)
    assert everything(there) == []  # what was there before doesn't come into the list only now
    reply = says(there, "Quinn", "An answer", channel="general", thread=foreign)
    found = only_one(there)
    assert (found.id, found.title, found.waits_for_you) == (f"shop/{reply}", "Thread in #general", False)


@pytest.mark.rule("R10.2-1")
def test_a_comment_on_a_ticket(there: Together):
    _, story, _ = built(there["shop"])
    says(there, HUMAN, "Mine", ticket=story)
    comment = says(there, "Ada", "It's done tomorrow", ticket=story)
    found = only_one(there)
    assert (found.id, found.title, found.kind) == (f"shop/{comment}", f"Comment on #{story}", "message")


@pytest.mark.rule("R10.2-1", "R10.2-3")
def test_an_epic_that_waits_for_your_yes_is_one_item_with_the_message_about_it(there: Together):
    shop = there["shop"]
    wish = says(there, HUMAN, "I want gift cards", channel="product")
    epic = shop.written(title="Gift cards")
    with shop.store.transaction() as con:
        con.execute("INSERT INTO chat_epic (epic, message) VALUES (?, ?)", (epic, wish))
    alone = only_one(there)
    assert (alone.id, alone.kind, alone.text) == (f"shop/ticket-{epic}", "ticket", f"#{epic} Gift cards")
    assert (alone.who, alone.new, alone.waits_for, alone.waits_for_you) == (None, False, "Waits for your yes", True)

    asked = says(there, "Pam", "I wrote it down. Shall I start?", channel="product", thread=wish)
    found = only_one(there)
    assert (found.id, found.kind, found.title) == (f"shop/{asked}", "ticket", "Thread in #product")
    assert (found.who, found.new, found.waits_for, found.waits_for_you) == ("Pam", True, "Waits for your yes", True)
    reacts(there, asked)
    assert only_one(there).waits_for_you  # a reaction is no yes

    says(there, HUMAN, "Yes", channel="product", thread=wish)
    shop.core.run_until_quiet()
    after = only_one(there)
    assert (after.id, after.at, after.waits_for_you) == (found.id, found.at, False)


def test_only_the_product_manager_asks_for_your_yes(there: Together):
    epic = there["shop"].written()
    asked = says(there, "Pam", "Shall I start?", ticket=epic)
    comment = says(there, "Dev", "That isn't much work", ticket=epic)
    found = {one.id: (one.kind, one.waits_for_you) for one in everything(there)}
    assert found == {f"shop/{asked}": ("ticket", True), f"shop/{comment}": ("message", False)}


@pytest.mark.rule("R10.2-1", "R10.2-3")
def test_a_question_about_a_ticket_waits_until_it_is_answered(there: Together):
    shop = there["shop"]
    task, question = blocked(shop)
    found = only_one(there)
    assert (found.id, found.kind, found.title) == (f"shop/{question}", "ticket", f"Question on #{task}")
    assert (found.who, found.waits_for, found.waits_for_you) == ("Ada", "Waits for your answer", True)
    reacts(there, question)
    sees(there, question, ticket=task)
    found = only_one(there)
    assert found.waits_for_you and not found.new
    says(there, HUMAN, "The blue one", ticket=task)
    shop.core.run_until_quiet()
    found = only_one(there)
    assert (found.id, found.waits_for_you) == (f"shop/{question}", False)


def test_a_question_that_was_settled_without_you_does_not_wait_any_more(there: Together):
    shop = there["shop"]
    _, question = blocked(shop)
    (epic,) = [ticket for ticket in shop.states() if ticket == shop.one("SELECT min(id) FROM ticket")]
    shop.cancel(epic)
    shop.core.run_until_quiet()
    (found,) = [one for one in everything(there) if one.id == f"shop/{question}"]
    assert not found.waits_for_you and found.waits_for is None


@pytest.mark.rule("R10.2-1")
def test_a_blocked_epic(there: Together):
    """Also when somebody else is asked."""
    shop = there["shop"]
    epic, _, _ = built(shop)
    given = i.Ask(id=new_id(), ticket=epic, role="dev_lead", asked="product_manager", text="Both?", employee="Dev")
    question = shop.core.hand_in(given)
    shop.core.run_until_quiet()
    assert shop.state(epic) == "blocked"
    found = only_one(there)
    assert (found.id, found.title, found.kind) == (f"shop/{question}", f"Question on #{epic}", "ticket")
    assert (found.waits_for, found.waits_for_you) == ("Waits for the product manager", False)


@pytest.mark.rule("R10.2-1", "R10.2-3")
def test_a_release_that_waits_for_your_approval_is_one_item_with_the_message_about_it(there: Together):
    shop = there["shop"]
    world = World()
    epic = world.epic("blocked", came_from="release", approval="owner")
    world.save(shop.store)
    alone = only_one(there)
    assert (alone.id, alone.kind, alone.title) == (f"shop/ticket-{epic}", "ticket", "Release")
    assert (alone.text, alone.new) == (f"#{epic} Ticket {epic}", False)
    assert (alone.waits_for, alone.waits_for_you) == ("Waits for your approval", True)

    tells(shop.core)
    found = only_one(there)
    message = shop.one("SELECT id FROM chat_message WHERE ticket = ?", epic)
    assert (found.id, found.kind, found.title) == (f"shop/{message}", "ticket", f"Release of #{epic}")
    assert "waits for your approval" in found.text and found.new
    assert (found.waits_for, found.waits_for_you) == ("Waits for your approval", True)

    says(there, HUMAN, "Yes", ticket=epic)
    shop.core.run_until_quiet()
    (asked,) = shop.core.questions()
    answers = {name: name == "approved" for name in asked.transitions}
    shop.core.hand_in(i.LlmAnswer(id=new_id(), ticket=epic, question=asked.id, answers=answers))
    shop.core.run_until_quiet()
    assert "approved" in shop.moves(epic)
    after = only_one(there)
    assert (after.id, after.waits_for, after.waits_for_you) == (found.id, None, False)


def there_is(con: sqlite3.Connection, *_: object) -> tuple[sqlite3.Connection, list[Any]]:
    return con, []


def ticket_of(con: sqlite3.Connection, one: Item) -> int:
    what = one.id.removeprefix("shop/")
    if what.startswith(its.TICKET):
        return int(what.removeprefix(its.TICKET))
    return con.execute("SELECT ticket FROM chat_message WHERE id = ?", (int(what),)).fetchone()[0]


@pytest.mark.rule("R10.2-1")
@pytest.mark.parametrize("name", ["main", *DETOURS])
def test_a_merged_epic_a_release_and_whatever_waits_for_you_is_one_item(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
):
    """At every moment of a script, with what you're told and without it."""
    script = MAIN if name == "main" else DETOURS[name]
    before = Core.run_until_quiet

    def looks(core: Core, *given: Any, **more: Any) -> Any:
        done = before(core, *given, **more)
        for told in (False, True):
            if told:
                tells(core)
            with core._store.transaction() as con:  # pyright: ignore[reportPrivateUsage]
                every = waiting(con, MACHINES, ())
                yours = {one.ticket for one in every if one.facts is not None and waits_for_you(one.facts)}
                assert yours <= can_wait_for_you(con)
                monkeypatch.setattr(its, "coming", partial(there_is, con))
                read: Any = type("Read", (), {"now": core._clock(), "team": lambda _self, _project: core.chat.team})()  # pyright: ignore[reportPrivateUsage]
                found = its._of_project(read, "shop", 1000)  # pyright: ignore[reportPrivateUsage]
                merged = con.execute("SELECT id FROM ticket WHERE level = 'epic' AND state = 'done'").fetchall()
                there = [one for one in found if one.title == "Merged"]
                assert {one.text.split()[0] for one in there} == {f"#{epic}" for (epic,) in merged}
                assert len(there) == len(merged)
                assert all((one.kind, one.new, one.who) == ("merged", told, None) for one in there)
                assert len({one.id for one in found}) == len(found)
                # the swarm looks itself whether something is there that has a command for it
                looks_itself = "SELECT task FROM current_place WHERE command IS NOT NULL"
                yours -= {task for (task,) in con.execute(looks_itself)}
                waits = [one for one in found if one.waits_for_you and one.kind == "ticket"]
                assert sorted(ticket_of(con, one) for one in waits) == sorted(yours)
        return done

    monkeypatch.setattr(Core, "run_until_quiet", looks)
    with open_core(tmp_path / "swarm.db", script) as core:
        run(core, script)


def test_what_you_are_told_is_in_it(there: Together):
    there.shared.tell("backup since then", "The settings couldn't be backed up")
    found = activity(there).items[0]
    assert (found.project, found.title, found.who) == (None, "Message in #help", "assistant")
    assert found.opens == f"/activity/{found.id}" and found.id.startswith("-/") and not found.waits_for_you


def test_a_project_called_help_is_not_the_channel(tmp_path: Path):
    with together(tmp_path, "blog", "help") as there:
        there.shared.tell("one", "Hello")
        (hello,) = [one for one in activity(there).items if one.text == "Hello"]
        tag = 0
        while tag < int(hello.id.removeprefix("-/")):  # until both have a message with the same number
            tag = says(there, "Ada", "@human look", "help", channel="general")
        assert f"help/{hello.id.removeprefix('-/')}" in [one.id for one in activity(there).items]
        for one in activity(there).items:
            opened = activity(there, one.opens)
            assert opened.opened == one.id and opened.thread is not None
            assert (opened.thread.project, opened.thread.channel) == (one.project, "general" if one.project else "help")
            with looking(there) as read:
                around = shell(read, one.opens, "blog", only("1", "default"))
            assert around.project == one.project or one.project is None and around.project == "blog"


def test_only_the_correction_of_a_message_is_in_it(there: Together):
    first = says(there, "Ada", "@human two years?", channel="general")
    given = Post(new_id(), "Ada", Place("general", first), "@human three years?", replaces=first)
    second = there["shop"].core.chat.hand_in(given)
    assert only_one(there).id == f"shop/{second}"


# ---- what waits for you ---------------------------------------------------------------------------------------------


@pytest.mark.rule("R10.2-3")
@pytest.mark.parametrize("how", ["writes", "reacts"])
def test_a_tag_waits_until_you_write_or_react(there: Together, how: str):
    first = says(there, "Ada", "@human is this right?", channel="general")
    sees(there, first, channel="general", thread=first)
    assert only_one(there).waits_for_you and not only_one(there).new
    says(there, HUMAN, "Somewhere else", channel="general")
    assert only_one(there).waits_for_you
    if how == "writes":
        says(there, HUMAN, "Yes", channel="general", thread=first)
    else:
        reacts(there, first)
    assert not only_one(there).waits_for_you
    again = says(there, "Ada", "@human and this?", channel="general", thread=first)
    assert [(one.id, one.waits_for_you) for one in everything(there)] == [
        (f"shop/{again}", True),
        (f"shop/{first}", False),
    ]


@pytest.mark.rule("R10.2-3")
def test_an_import_that_failed_waits_for_your_answer(there: Together):
    """Also when the project works without it."""
    assert there.states() == {"shop": "ready"}
    there.shared.tell("import_failed shop since 1", "It failed")
    there.shared.tell("import_failed shop since 2", "It failed again")
    there.shared.tell("import_failed gone since 2", "Nobody needs this one")
    write_whole(there.home.project("shop").importing.failed, "import_failed shop since 2\nIt failed again", 0o644)
    found = [one for one in activity(there).items if one.kind == "import"]
    assert [(one.title, one.waits_for_you) for one in found] == [
        ("Import of gone", False),
        ("Import of shop", True),
        ("Import of shop", False),
    ]
    there.outer.help.write(Post(new_id(), HUMAN, Place(HELP, int(found[1].id.removeprefix("-/"))), "Try it again"))
    assert not [one for one in activity(there).items if one.kind == "import" and one.waits_for_you]


@pytest.mark.rule("R10.2-3")
@pytest.mark.parametrize("how", ["unarchived", "added again"])
def test_an_import_that_began_again_without_your_answer_does_not_wait(tmp_path: Path, how: str):
    def imports() -> list[bool]:
        return [one.waits_for_you for one in activity(there).items if one.kind == "import"]

    with together(tmp_path) as there:
        there.sign_in()
        shop = project(there)
        there.imports(shop, script=f"swarm give-up 'No password'\nnext run\n{tries()}")
        there.until(lambda: there.states()["shop"] == "import_failed")
        assert imports() == [True]
        there.outer.archive("shop")
        there.until_settled("shop")
        if how == "unarchived":
            assert there.outer.unarchive("shop") is None
        else:
            there.outer.delete("shop", "shop")
            there.until(lambda: "shop" not in there.states())
            there.imports(shop)
        there.until(lambda: there.states()["shop"] == "importing")
        assert imports() == [False]
        there.until(lambda: there.is_open("shop"))
        assert imports() == [False]


@pytest.mark.rule("R10.2-3")
def test_an_account_waits_as_long_as_its_sign_in_is_refused(there: Together):
    since = there.clock()
    for one in (
        AccountRefused("claude", "sign_in", None, since, "0" * 64),
        AccountRefused("other", "usage_limit", None, since, "0" * 64),
    ):
        there.shared.save_account(one)
        there.shared.tell(f"account {one.provider} {one.reason} since {since.isoformat()}", f"About {one.provider}")
    there.shared.tell(f"no account for third since {there.home.sign_ins_saved()}", "About third")
    there.shared.tell("outage sign-in of github.com since 1", "About github.com")

    def waits() -> dict[str, bool]:
        return {one.text: one.waits_for_you for one in activity(there).items if one.kind == "account"}

    expected = {"About claude": True, "About other": False, "About third": True, "About github.com": True}
    assert waits() == expected
    there.shared.forget_account("claude")
    there.sign_in()
    there.shared.tell("over outage sign-in of github.com since 1", "It works again")
    assert waits() == dict.fromkeys(expected, False)


# ---- what is new ----------------------------------------------------------------------------------------------------


@pytest.mark.rule("R10.2-4")
def test_an_item_is_new_until_its_thread_or_ticket_was_read(there: Together):
    shop = there["shop"]
    task, question = blocked(shop)
    first = says(there, "Ada", "@human look", channel="general")
    reply = says(there, "Quinn", "@human yes, look", channel="general", thread=first)
    assert new(there) == 3 and [one.new for one in everything(there)] == [True] * 3
    sees(there, first, channel="general")  # the channel, where only the first message is
    assert {one.id for one in everything(there) if one.new} == {f"shop/{reply}", f"shop/{question}"}
    opened = activity(there, f"/activity/shop/{reply}")
    assert new(there) == 2  # only a visible page says what was read
    assert opened.thread is not None and opened.thread.thread.unread_to == reply
    sees(there, reply, channel="general", thread=first)
    assert new(there) == 1
    sees(there, question, ticket=task)
    assert new(there) == 0 and not any(one.new for one in everything(there))


def test_a_message_without_an_answer_is_read_in_its_thread_too(there: Together):
    first = says(there, "Ada", "@human look", channel="general")
    opened = activity(there, f"/activity/shop/{first}").thread
    assert opened is not None and (opened.thread.unread_from, opened.thread.unread_to) == (None, first)
    sees(there, first, channel="general", thread=first)
    assert new(there) == 0


@pytest.mark.rule("R10.2-4")
def test_the_menu_and_the_sidebar_say_how_much_is_new(tmp_path: Path):
    with together(tmp_path, "blog", "shop") as there:
        help_before = new(there, None)
        says(there, "Ada", "@human one", channel="general")
        says(there, "Ada", "@human two", "blog", channel="general")
        says(there, "Ada", "@human three", "blog", channel="general")
        there.shared.tell("one", "Hello")
        with looking(there) as read:
            around = shell(read, "/activity", None, only("1", "default"))
            assert around.new == len([one for one in items(read) if one.new]) == help_before + 4
        assert {one.name: one.new for one in around.projects} == {"blog": 2, "shop": 1}
        found = [one.text for one in activity(there).items[:4]]
        assert found == ["Hello", "@human three", "@human two", "@human one"]  # of all projects, the newest first

        there.shared.comes_to("blog", "archived")
        assert {one.project for one in activity(there).items} == {None, "shop"} and new(there, "blog") == 0


def test_what_you_did_while_the_project_does_not_run_counts_at_once(there: Together):
    shop = there["shop"]
    task, question = blocked(shop)
    tag = says(there, "Ada", "@human one", channel="general")
    other = says(there, "Ada", "@human two", channel="general")
    breaks(there)
    assert new(there) == 3 and all(one.waits_for_you for one in everything(there))
    leaves(there, Seen(new_id(), Place("general"), other))
    leaves(there, React(new_id(), HUMAN, tag, "👍"))
    leaves(there, Post(new_id(), HUMAN, Place("general", other), "Yes"))
    leaves(there, Post(new_id(), HUMAN, Place(ticket=task), "The blue one"))
    assert new(there) == 1 == len([one for one in everything(there) if one.new])
    assert not any(one.waits_for_you for one in everything(there))
    leaves(there, Seen(new_id(), Place(ticket=task), question))
    assert new(there) == 0


def test_the_order_stays_when_you_open_and_answer_something(there: Together):
    task, question = blocked(there["shop"])
    first = says(there, "Ada", "@human one", channel="general")
    says(there, "Quinn", "Between them", channel="general", thread=first)
    last = says(there, "Ada", "@human two", channel="general")
    order = [one.id for one in everything(there)]
    assert order == [f"shop/{last}", f"shop/{first}", f"shop/{question}"]
    sees(there, question, ticket=task)
    says(there, HUMAN, "The blue one", ticket=task)
    says(there, HUMAN, "Yes", channel="general", thread=first)
    assert [one.id for one in everything(there)] == order


# ---- the list and what is opened ------------------------------------------------------------------------------------


@pytest.mark.rule("R10.2-5")
def test_an_opened_item_is_where_you_can_answer_it(there: Together):
    task, question = blocked(there["shop"])
    tag = says(there, "Ada", "@human look", channel="general")
    there.shared.tell("one", "Hello")
    for one in activity(there).items[:3]:
        found = activity(there, one.opens)
        assert found.opened == one.id and found.items == activity(there).items
        if one.id == f"shop/{question}":
            assert found.ticket is not None and found.ticket.ticket.id == task and found.ticket.ticket.can_write
            assert found.message == question and found.thread is None
        else:
            assert found.thread is not None and found.thread.can_write and found.ticket is None
            assert found.thread.project == one.project
            assert found.message == found.thread.thread.first.id
    alone = activity(there, f"/activity/shop/ticket-{task}")
    assert alone.ticket is not None and alone.ticket.ticket.id == task and alone.message is None
    assert activity(there, f"/activity/shop/{tag}").opened == f"shop/{tag}"


def test_there_is_no_other_item(there: Together):
    wrong = ("shop/1x", "shop/99999", "shop/ticket-99", "shop/ticket-", "nothing/1", "-/99999", "-/ticket-1", "help/1")
    with looking(there) as read:
        for what in wrong:
            assert isinstance(page(read, f"/activity/{what}"), Missing), what


def test_it_has_the_latest_and_more_on_demand(there: Together):
    waits = says(there, "Ada", "@human the oldest one", channel="general")
    thread = says(there, HUMAN, "A thread", channel="general")
    for at in range(MOST + 5):
        says(there, "Ada", f"Reply {at}", channel="general", thread=thread)
    found = activity(there)
    assert found.more and [one.text for one in found.items[:2]] == [f"Reply {MOST + 4}", f"Reply {MOST + 3}"]
    assert len(found.items) == MOST + 1 and found.items[-1].id == f"shop/{waits}"  # what waits is always there
    everything = activity(there, "/activity?items=500")
    assert not everything.more and len(everything.items) >= MOST + 6


def test_there_is_more_when_all_after_the_latest_wait_for_you(there: Together):
    there.shared.tell("one", "The oldest one")
    there.shared.tell("outage sign-in of github.com since 1", "About github.com")
    for at in range(MOST):
        there.shared.tell(f"later {at}", f"Later {at}")
    found = activity(there)
    assert len(found.items) == MOST + 1 and found.items[-1].waits_for_you and found.more
    everything = activity(there, "/activity?items=500")
    assert not everything.more and "The oldest one" in [one.text for one in everything.items]


def test_without_a_swarm_that_ever_ran_it_is_empty(tmp_path: Path):
    there = Together(tmp_path)
    assert activity(there).items == () and new(there, None) == 0


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("# A title\n\n- one\n- **two**", "A title one two"),
        ("> **He** said\n> so\n\nand `a` or `b`", "He said so and a or b"),
        ("2 * 3 * 4 and a_b_c", "2 * 3 * 4 and a_b_c"),
        ("```py\nx = 1\n```\nand `code`", "x = 1 and code"),
        ("a" * LONG, "a" * LONG),
        ("a" * (LONG + 1), "a" * LONG + "…"),
        ("a " * 5000, ("a " * (LONG // 2)).rstrip() + "…"),
    ],
)
def test_the_beginning_of_a_message(text: str, shown: str):
    assert beginning(text) == shown


@pytest.mark.slow
def test_what_is_new_in_many_projects_is_known_at_once(tmp_path: Path):
    home = Home(tmp_path / "home", "default")
    clock = Together(tmp_path).clock
    names = [f"project-{n}" for n in range(20)]
    with together(tmp_path) as there:
        for name in names:
            there.shared.comes_to(name, "ready")
            home.project(name).folder.mkdir(parents=True)
            store = Store.open(home.project(name).database)
            with store.transaction() as con:
                at = (clock() - timedelta(days=1)).isoformat()
                con.executemany("INSERT INTO event (id, at) VALUES (?, ?)", [(n, at) for n in range(1, 2001)])
                rows = [(n, n - (n - 1) % 20, HUMAN if n % 20 == 1 else "Ada") for n in range(1, 2001)]
                con.executemany(
                    "INSERT INTO chat_message (id, channel, thread, author, text) VALUES (?, 'general', ?, ?, 'Hello')",
                    rows,
                )
            store.close()
        took: list[float] = []
        for _ in range(5):
            with looking(there) as read:
                began = time.thread_time()  # not how long it waits for a busy machine
                assert [count_new(read, name) for name in names] == [1900] * 20
                took.append(time.thread_time() - began)
    # the fastest one: whatever else the machine does can only make one slower, and slow code makes all of them slow
    assert min(took) < 0.1, took
