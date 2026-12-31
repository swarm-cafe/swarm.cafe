"""A model says who has to wake up: when it's asked on a whole swarm, and what happens when there is no answer."""

import json
from pathlib import Path

import pytest

from swarm_cafe.chat.chat import Place, Post
from swarm_cafe.runner import record
from tests.runner.conftest import Opens
from tests.support.swarms import SwarmUnderTest, says

LIMIT = {"code": -32003, "message": "You've hit your session limit"}


def calls(there: SwarmUnderTest) -> list[str | None]:
    """How each ended. None: it's going on."""
    return [how for (how,) in there.all("SELECT how FROM run WHERE chat = 'call' ORDER BY id")]


def shown_ends(there: SwarmUnderTest) -> list[str]:
    """What the page of each says at its end."""
    files = there.all("SELECT file FROM run WHERE chat = 'call' ORDER BY id")
    return [record.said(Path(file), 0, 500).said[-1].text for (file,) in files]


def woken(there: SwarmUnderTest) -> list[tuple[str, str]]:
    """The text of each message, and who had to wake up for it."""
    query = """SELECT m.text, w.employee FROM chat_wake w JOIN chat_message m ON m.id = w.message
      ORDER BY w.message, w.employee"""
    return [(text.partition("\n")[0], name) for text, name in there.all(query)]


def employee(there: SwarmUnderTest, name: str, text: str, place: Place = Place("general")) -> int:  # noqa: B008
    number = len(there.all("SELECT id FROM chat_message"))
    return there.core.chat.hand_in(Post(f"test-{name}-{number}", name, place, text))


def quiet(there: SwarmUnderTest) -> None:
    there.until(lambda: not there.tick())


def test_a_tag_needs_no_call(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#general", "@quinn is it tested?")
    quiet(there)
    assert woken(there) == [("@quinn is it tested?", "Quinn")]
    # the only call is about Quinn's answer, which has no tag
    asked = there.all("SELECT m.author, m.text FROM chat_called c JOIN chat_message m ON m.id = c.message")
    assert asked == [("Quinn", "Fine")] and calls(there) == ["handed_in"]


def test_one_call_for_an_untagged_message_of_yours(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#general", "Is it slow?\nwakes: dev, quinn")
    quiet(there)
    assert calls(there) == ["handed_in"]
    assert woken(there) == [("Is it slow?", "Dev"), ("Is it slow?", "Quinn")]
    query = "SELECT employee, role, provider, model, effort, cost, ticket FROM run WHERE chat = 'call'"
    assert there.all(query) == [("swarm", "swarm", "scripted", "one", "low", 0.25, None)]
    there.move_clock(5)
    quiet(there)
    assert len(calls(there)) == 1


def test_one_call_for_all_that_was_collected(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#general", "Thanks!")
    quiet(there)
    employee(there, "Ada", "The cache is in")
    employee(there, "Ada", "The import still reads the old table\nwakes: dev")
    employee(there, "Quinn", "All green")
    quiet(there)
    assert calls(there) == ["handed_in"]  # the minute isn't over
    there.move_clock(1)
    quiet(there)
    assert calls(there) == ["handed_in"] * 2
    assert woken(there) == [("The import still reads the old table", "Dev")]


def test_after_three_wrong_answers_you_are_told(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#general", "Is it slow?\nwakes: quinn\n\n" + says("maybe", "maybe", "maybe", "{}"))
    for number in (1, 2, 3):
        quiet(there)
        assert calls(there) == ["failed"] * number
        assert [line for line in there.says if "wake up" in line and "for you" in line] == [] or number == 3
        there.move_clock(6)
    quiet(there)
    assert calls(there) == ["failed"] * 3 and woken(there) == []
    (said,) = [line for line in there.says if line.startswith("for you: ")]
    assert "maybe" in said and "Is it slow?" in said and "/p/shop/channels/general/" in said
    there.you("#general", "Hello?\nwakes: pam")
    quiet(there)
    assert calls(there) == ["failed"] * 3 + ["handed_in"]
    assert woken(there) == [("Is it slow?", "Quinn"), ("Hello?", "Pam")]


def test_the_next_start_tries_it_again(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#general", "Is it slow?\nwakes: quinn\n\n" + says("maybe", "maybe", "maybe", "{}"))
    for _ in range(3):
        quiet(there)
        there.move_clock(6)
    there.close()
    there.restart()
    quiet(there)
    assert calls(there) == ["failed"] * 3 + ["handed_in"] and woken(there) == [("Is it slow?", "Quinn")]


def test_a_usage_limit_is_no_try(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#general", "Is it slow?\nwakes: quinn\n\n" + says(f"fail {json.dumps(LIMIT)}", "{}"))
    quiet(there)
    assert calls(there) == ["interrupted"]
    (end,) = shown_ends(there)
    assert end.startswith("It was stopped: ")
    assert len(there.told()) == 1 and "is used up" in there.told()[0]
    there.move_clock(14)
    quiet(there)
    assert calls(there) == ["interrupted"]
    there.move_clock(2)  # a small request says that it can be used again
    there.until(lambda: calls(there) == ["interrupted", "handed_in"])
    assert woken(there) == [("Is it slow?", "Quinn")]


def test_no_call_when_nobody_could_wake_up(running_swarm: SwarmUnderTest):
    """Only its author follows the comments on the ticket."""
    there = running_swarm
    epic = there.written()
    employee(there, "Ada", "I have read it", Place(ticket=epic))
    quiet(there)
    assert calls(there) == [] and there.core.chat.call() is None
    assert there.all("SELECT run FROM chat_called") == [(None,)]


def test_a_stopped_swarm_asks_again(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#general", "Is it slow?\nwakes: quinn\n\n" + says("wait"))
    there.until_held()
    there.close()
    there.let_go()
    there.restart()
    quiet(there)
    assert calls(there) == ["interrupted", "handed_in"] and woken(there) == [("Is it slow?", "Quinn")]
    assert shown_ends(there) == ["It was stopped", "It has finished"]


def test_a_failed_call_says_why_in_its_record(running_swarm: SwarmUnderTest):
    there = running_swarm
    error = {"code": -32603, "message": "The model is overloaded"}
    there.you("#general", "Is it slow?\nwakes: quinn\n\n" + says(f"fail {json.dumps(error)}", "{}"))
    quiet(there)
    assert calls(there) == ["failed"]
    (end,) = shown_ends(there)
    assert end.startswith("It couldn't finish: the agent broke")


@pytest.mark.parametrize(("point", "before"), [("call taken", ["interrupted"]), ("call saved", [])])
def test_killed_at(opens: Opens, point: str, before: list[str]):
    with opens() as there:
        there.you("#general", "Is it slow?\nwakes: quinn")
        there.kill(point)
        there.restart()
        quiet(there)
        assert calls(there) == [*before, "handed_in"] and woken(there) == [("Is it slow?", "Quinn")]
        for (file,) in there.all("SELECT file FROM run WHERE chat = 'call'"):
            assert '"ended"' in Path(file).read_text()
