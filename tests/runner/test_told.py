"""What you're told: each thing is one message in the chat, where it belongs, and it wakes nobody up."""

import json
from datetime import timedelta

import pytest

from swarm_cafe.chat.chat import Place, Post
from swarm_cafe.chat.team import THREAD_MESSAGES, Team
from swarm_cafe.core.core import Core
from swarm_cafe.core.told import Told
from swarm_cafe.workflow.shared import TRIES
from swarm_cafe.workflow.types import DEV_LEAD, ENGINEERING_MANAGER, PRODUCT_MANAGER, SWARM
from tests.runner.conftest import Opens
from tests.support.swarms import HAND_IN, PAGES, SwarmUnderTest, does, says

MANAGER = "engineering manager"  # nobody in these teams is one, so it's only a name
ONE = f"echo one > one\n{HAND_IN}"
REFUSED = 'fail {"code": -32000, "message": "Authentication required"}'


def used_up(at: str) -> str:
    return f"fail {json.dumps({'code': -32003, 'message': 'Quota exceeded', 'data': {'resetsAt': at}})}"


def quiet(there: SwarmUnderTest) -> None:
    there.until(lambda: not there.tick())


def told(there: SwarmUnderTest) -> list[tuple[str, str, str]]:
    """Where, by whom and what. A place is as for `you`, but a new thread is only its channel."""
    rows = there.all("SELECT id, channel, thread, ticket, author, text FROM chat_message WHERE told IS NOT NULL")
    return [
        (f"#{ticket or channel}" if thread in (None, id) else str(thread), author, text)
        for id, channel, thread, ticket, author, text in rows
    ]


def wakes_nobody(there: SwarmUnderTest) -> bool:
    about = "(SELECT id FROM chat_message WHERE told IS NOT NULL)"
    called = f"SELECT count(*) FROM chat_shown JOIN run ON id = run WHERE chat = 'call' AND message IN {about}"
    others = [f"SELECT count(*) FROM {table} WHERE message IN {about}" for table in ("chat_tag", "chat_wake")]
    return [there.one(query) for query in (called, *others)] == [0, 0, 0]


def once(there: SwarmUnderTest, where: str, author: str, *words: str) -> str:
    """The only thing that you were told, also after a restart. Gives back its text."""
    quiet(there)
    ((place, who, text),) = first = told(there)
    assert (place, who) == (where, author)
    assert [word for word in words if word not in text] == []
    there.move_clock(2)
    quiet(there)
    there.close()
    there.restart()
    quiet(there)
    assert told(there) == first and wakes_nobody(there)
    return text


def thread_at(thread: str, channel: str) -> str:
    return f"{PAGES}/channels/{channel}/{thread}"


def printed(there: SwarmUnderTest, text: str) -> bool:
    return f"for you: {text}" in there.says


# ---- by the product manager -----------------------------------------------------------------------------------------


@pytest.mark.rule("R7.4-5")
def test_a_merged_epic_is_told_in_the_thread_that_it_comes_from(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#product", "I'd like a cart")
    quiet(there)
    thread = str(there.one("SELECT min(id) FROM chat_message"))
    there.you(thread, "Yes")
    epic = there.one("SELECT id FROM ticket WHERE level = 'epic'")
    there.until(lambda: there.state(epic) == "done")
    assert printed(there, once(there, thread, "Pam", f"epic #{epic}, I'd like a cart, is merged", "#product"))


@pytest.mark.rule("R7.4-5")
def test_a_merged_epic_that_comes_from_nowhere_is_told_on_the_epic(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.epic(ONE)
    there.until(lambda: there.state(epic) == "done")
    once(there, f"#{epic}", "Pam", f"epic #{epic}, An epic, is merged into main")


@pytest.mark.rule("R11.3-2")
def test_the_next_wish_goes_to_general_without_a_channel_for_products(opens: Opens):
    with opens(channels={"dev": ["Ada"]}) as there:
        epic = there.epic(ONE)
        there.until(lambda: there.state(epic) == "done")
        text = once(there, f"#{epic}", "Pam", "is merged into main", "write it in #general")
        assert "#product" not in text


def test_an_epic_that_waits_for_your_approval(opens: Opens):
    with opens(approval="owner") as there:
        epic = there.epic(ONE)
        there.until(lambda: there.state(epic) == "blocked")
        text = once(there, f"#{epic}", "Pam", f"epic #{epic}", "waits for your approval", f"answer in #{epic}")
        assert printed(there, text)
        there.approve(epic, f"Yes\n\n{says({'changes-wanted': False})}")
        there.until(lambda: there.state(epic) == "done")
        quiet(there)
        assert len(told(there)) == 2  # and that it's merged


@pytest.mark.rule("R11.3-1")
def test_only_what_the_team_cant_solve_is_told(running_swarm: SwarmUnderTest):
    """While somebody else can still solve it, you hear nothing."""
    there = running_swarm
    coder = "swarm ask dev_lead 'Which table?'"
    (task,) = there.tasks(there.epic({"coder": coder, DEV_LEAD: "true"}))  # which ends without an answer
    for number in range(1, TRIES + 1):
        assert told(there) == []
        there.until(lambda number=number: there.ends(task, DEV_LEAD) == ["failed"] * number)
        there.move_clock(6)
    text = once(there, f"#{task}", "Pam", f"task #{task}, Task 0,", "Which table?", "couldn't answer")
    assert f"Answer in #{task}." in text
    assert printed(there, text)


def test_what_an_employee_asks_you_is_only_its_own_message(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(there.epic(f"swarm ask owner 'Which table?'\nnext run\n{ONE}"))
    there.until(lambda: there.state(task) == "blocked")
    quiet(there)
    assert told(there) == [] and there.said(f"#{task}") == [("Ada", "@human Which table?")]
    assert len([line for line in there.says if line.startswith("for you: ") and "Which table?" in line]) == 1


def test_an_employee_that_failed_to_answer(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#dev", f"@ada how is it going?\n\n{does('true')}")
    for _ in range(TRIES):
        quiet(there)
        there.move_clock(6)
    thread = str(there.one("SELECT min(id) FROM chat_message"))
    what = f"Ada couldn't answer in thread {thread} of #dev"
    again = f"write to `@ada` again in {thread_at(thread, 'dev')}"
    assert printed(there, once(there, thread, "Pam", what, "how is it going?", again))
    assert len(there.sessions("Ada")) == TRIES + 1  # the restart tried it again, and it's still the same problem
    there.you(thread, f"@ada and now?\n\n{does('true')}")
    for _ in range(TRIES):
        quiet(there)
        there.move_clock(6)
    quiet(there)
    (_, (place, _, text)) = told(there)  # what you wrote since is another one
    assert place == thread and "and now?" in text


def test_an_employee_that_failed_to_answer_and_left_the_team(running_swarm: SwarmUnderTest):
    """Nobody can write to it any more, so there is nothing that you could do."""
    there = running_swarm
    there.you("#dev", f"@ada how is it going?\n\n{does('true')}")
    for _ in range(TRIES - 1):
        quiet(there)
        there.move_clock(6)
    there.until(lambda: len(there.sessions("Ada")) == TRIES and not there.core.open_runs())
    assert [one.key for one in there.core.told()] != []
    others = {member.name: member.role for member in there.settings.team.members if member.name != "Ada"}
    without = Core(there.store, there.clock, team=Team.of(others, {}))
    assert without.told() == []


@pytest.mark.rule("R11.3-2")
def test_a_model_that_cant_decide_what_you_said(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.written()
    there.you(f"#{epic}", f"Yes\n\n{says('maybe')}")
    for _ in range(TRIES):
        quiet(there)
        there.move_clock(6)
    text = once(there, f"#{epic}", "Pam", f"epic #{epic}, An epic, waits", "couldn't decide", "maybe", f"in #{epic}")
    assert printed(there, text) and len(there.ends(epic, SWARM)) == TRIES + 1


# ---- by the engineering manager -------------------------------------------------------------------------------------


@pytest.mark.rule("R5.4-2")
def test_a_thread_that_reached_the_limit(running_swarm: SwarmUnderTest):
    """What you're told doesn't count towards it. When you write there, it begins again."""
    there = running_swarm

    def chatter(name: str, many: int, place: Place) -> int:
        given = [Post(f"{name}-{number}", "Ada", place, "Still slow") for number in range(many)]
        return [there.core.chat.hand_in(one) for one in given][0]

    thread = chatter("first", 1, Place("general"))
    place = Place("general", thread)
    there.core.chat.tell(Told("something", "Something else", place=place))
    chatter("more", THREAD_MESSAGES - 2, place)
    quiet(there)
    assert len(told(there)) == 1
    chatter("last", 1, place)
    quiet(there)
    (_, (where, author, text)) = told(there)
    assert (where, author) == (str(thread), MANAGER) and printed(there, text)
    assert "nobody wakes up any more" in text and "The work on tickets goes on" in text
    assert thread_at(str(thread), "general") in text
    there.close()
    there.restart()
    quiet(there)
    assert len(told(there)) == 2 and wakes_nobody(there)
    there.you(str(thread), "Go on")
    quiet(there)
    chatter("again", THREAD_MESSAGES, place)
    quiet(there)
    assert [where for where, _, _ in told(there)] == [str(thread)] * 3


@pytest.mark.rule("R11.2-2")
def test_a_usage_limit(running_swarm: SwarmUnderTest):
    """It's told in `#help` and not in the project's chat, with when it's over. Then the work goes on."""
    there = running_swarm
    at = (there.clock() + timedelta(hours=2)).replace(microsecond=0)
    here = at.astimezone()
    until = here.strftime("%H:%M" if here.date() == there.clock().astimezone().date() else "%Y-%m-%d %H:%M")
    (task,) = there.tasks(there.epic(f"echo one > one\n{used_up(at.isoformat())}\n{HAND_IN}"))
    there.until(lambda: there.ends(task) == ["interrupted"])
    quiet(there)
    (text,) = there.told()
    assert "The account for scripted is used up" in text and f"when the limit resets, at {until}." in text
    assert f"for you: {text}" in there.says
    there.you("#general", "Hello")  # now something else waits too, which is no news
    quiet(there)
    assert there.told() == [text] and there.said("#general") == [("human", "Hello")]
    there.move_clock(121)
    there.until_done(task)


def test_a_usage_limit_that_comes_again_is_told_again(running_swarm: SwarmUnderTest):
    there = running_swarm
    first, second = ((there.clock() + timedelta(hours=hours)).isoformat() for hours in (2, 9))
    (task,) = there.tasks(there.epic(f"{used_up(first)}\n{used_up(second)}\n{ONE}"))
    there.until(lambda: there.ends(task) == ["interrupted"])
    quiet(there)
    there.move_clock(121)
    there.until(lambda: there.ends(task) == ["interrupted"] * 2)
    quiet(there)
    assert len(there.told()) == 2 and told(there) == []


def test_a_refused_sign_in(running_swarm: SwarmUnderTest):
    """It's still the same problem after a restart, and nobody tries it again with the same sign-in."""
    there = running_swarm
    (task,) = there.tasks(there.epic(REFUSED))
    there.until(lambda: there.ends(task) == ["interrupted"])
    quiet(there)
    (text,) = there.told()
    assert "The sign-in for scripted is refused" in text and "Sign in again under Settings, Accounts" in text
    there.close()
    there.restart()
    quiet(there)
    assert there.told() == [text] and there.ends(task) == ["interrupted"] and told(there) == []


def test_a_wake_up_call_that_fails(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#general", f"Is it slow?\n\n{says('maybe')}")
    for _ in range(TRIES):
        quiet(there)
        there.move_clock(6)
    text = once(there, "#general", MANAGER, "who has to wake up", "Is it slow?", "start the swarm again")
    message = str(there.one("SELECT min(id) FROM chat_message"))
    assert thread_at(message, "general") in text
    assert printed(there, text)
    assert there.one("SELECT count(*) FROM run WHERE chat = 'call' AND how = 'failed'") == TRIES + 1


# ---- who says it ----------------------------------------------------------------------------------------------------


def test_an_employee_with_that_role_says_it(opens: Opens):
    boss = {"name": "Max", "role": ENGINEERING_MANAGER, "provider": "scripted", "model": "one"}
    ada = {"name": "Ada", "role": "coder", "provider": "scripted", "model": "one"}
    leads = [
        {"name": role, "role": role, "provider": "scripted", "model": "one"}
        for role in (PRODUCT_MANAGER, DEV_LEAD, "qa_lead", "ci_agent")
    ]
    with opens(employees=[ada, boss, *leads]) as there:
        there.you("#general", f"Is it slow?\n\n{says('maybe')}")
        for _ in range(TRIES):
            quiet(there)
            there.move_clock(6)
        quiet(there)
        assert [(where, author) for where, author, _ in told(there)] == [("#general", "Max")]


def test_a_kill_between_telling_and_saying_tells_it_once(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.epic(ONE)
    there.kill("told")
    there.restart()
    quiet(there)
    assert [where for where, _, _ in told(there)] == [f"#{epic}"]
    assert len([line for line in there.says if line.startswith(f"for you: epic #{epic}, ")]) == 1
