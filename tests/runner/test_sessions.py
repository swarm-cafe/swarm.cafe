"""Employees that are woken up in the chat, on a whole swarm: what they're told, what they do, and what goes wrong."""

import json
from pathlib import Path

import pytest

from swarm_cafe.chat.chat import Place, Post
from tests.runner.conftest import Opens, each_kill
from tests.support.containers import Local
from tests.support.swarms import HAND_IN, HOLD, ONLY_CHECK, PAGES, SwarmUnderTest, does, team

LIMIT = {"code": -32003, "message": "You've hit your session limit"}
ADA = {"name": "Ada", "role": "coder", "provider": "scripted", "model": "one"}


def says(there: SwarmUnderTest, name: str, text: str, place: Place = Place("general")) -> int:  # noqa: B008
    return there.core.chat.hand_in(Post(f"test-{len(there.all('SELECT id FROM event'))}", name, place, text))


def quiet(there: SwarmUnderTest) -> None:
    there.until(lambda: not there.tick())


def ends(there: SwarmUnderTest, employee: str) -> list[str | None]:
    """How each of its sessions ended. None: it's going on."""
    query = "SELECT how FROM run WHERE chat = 'session' AND employee = ? ORDER BY id"
    return [how for (how,) in there.all(query, employee)]


# ---- what an employee does ------------------------------------------------------------------------------------------


@pytest.mark.rule("R3.3-2")
def test_a_tagged_employee_answers_where_it_was_tagged(running_swarm: SwarmUnderTest):
    there = running_swarm
    story = there.written() + 1
    there.you("#dev", "Is it slow?")
    quiet(there)
    thread = there.one("SELECT id FROM chat_message")
    there.you(str(thread), "@ada, what do you say?")
    there.you(f"#{story}", "@ada, and here?")
    quiet(there)
    assert there.said(str(thread))[-1] == there.said(f"#{story}")[-1] == ("Ada", "Fine")
    assert ends(there, "Ada") == ["handed_in"] and there.sessions("Quinn") == []
    query = "SELECT role, provider, model, effort, ticket, cost FROM run WHERE chat = 'session'"
    assert there.all(query) == [("coder", "scripted", "one", "high", None, 0.25)]
    there.move_clock(5)
    quiet(there)
    assert ends(there, "Ada") == ["handed_in"]  # nothing wakes it up twice


@pytest.mark.rule("R5.1-4")
def test_only_who_was_tagged_has_to_say_something(running_swarm: SwarmUnderTest):
    """Whom a model woke may read it and stay silent, or say something."""
    there = running_swarm
    there.you("#general", "The import is slow\nwakes: ada, quinn")
    there.you("#general", f"The tests are slow\nwakes: dev\n\n{does('swarm message {here} "I look into it"')}")
    quiet(there)
    assert ends(there, "Ada") == ends(there, "Quinn") == ends(there, "Dev") == ["handed_in"]
    written = "SELECT author, text FROM chat_message WHERE author <> 'human'"
    assert there.all(written) == [("Dev", "I look into it")]
    (run,) = there.sessions("Ada")
    assert len(there.told_in(run)) == 1 and "you have to answer it" not in there.told_in(run)[0]


@pytest.mark.rule("R5.1-1", "R11.1-3")
def test_a_busy_coder_answers_while_it_builds(opens: Opens):
    """There is only one coder, and no more may work at once."""
    with opens(employees=[ADA, *team()], limits={"coders": 1}) as there:
        (task,) = there.tasks(there.epic(f"{HOLD}\necho one > one\n{HAND_IN}"))
        there.until_held()
        there.you("#dev", "@ada, how is it going?")
        there.until(lambda: ends(there, "Ada") == ["handed_in"])
        assert there.ends(task) == [None] and there.said("#dev")[-1] == ("Ada", "Fine")
        there.let_go()
        there.until(lambda: there.ends(task) == ["handed_in"])


def test_a_busy_employee_still_answers_in_the_chat(opens: Opens, containers: Local):
    """With one more container, which it takes again for the next answer."""
    with opens(employees=[ADA, *team()], limits={"coders": 1}) as there:
        (task,) = there.tasks(there.epic(f"{HOLD}\necho one > one\n{HAND_IN}"))
        there.until_held()
        for number in (1, 2):
            there.you("#dev", "@ada, how is it going?")
            there.until(lambda number=number: ends(there, "Ada") == ["handed_in"] * number)
            assert there.ends(task) == [None]
            assert [name for name in containers.begun if name.startswith("coder-")] == ["coder-1", "coder-2"]
        there.let_go()
        there.until(lambda: there.ends(task) == ["handed_in"])


def test_what_you_wrote_goes_first(running_swarm: SwarmUnderTest):
    there = running_swarm
    says(there, "Dev", "@ada is it done?")
    there.you("#general", "@quinn is it tested?")
    quiet(there)
    started = [line.partition(":")[0] for line in there.says if "in the chat: reads" in line]
    assert started == ["Quinn in the chat", "Ada in the chat"]


def test_one_employee_talks_in_two_threads_at_once(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#dev", f"@ada, look at this\n\n{does(f'{HOLD}\nswarm message {{here}} Later')}")
    there.until_held()
    there.you("#dev", "@ada, and this?")
    there.until(lambda: ends(there, "Ada") == [None, "handed_in"])
    assert there.said("#dev")[-1] == ("Ada", "Fine")
    there.let_go()
    quiet(there)
    assert there.said("#dev")[-1] == ("Ada", "Later") and ends(there, "Ada") == ["handed_in"] * 2


@pytest.mark.rule("R5.3-1")
def test_what_a_session_changes_is_gone_afterwards(opens: Opens):
    """On the newest commit of the ticket that it's about, or on main."""
    with opens(gates=ONLY_CHECK) as there:  # the epic stays on its branch
        (task,) = there.tasks(there.epic(f"echo one > one\n{HAND_IN}"))
        there.until_done(task)
        quiet(there)
        before = there.git("for-each-ref"), there.worktrees.epics()
        tries = "ls\necho changed > a.txt\necho > new\ngit status --porcelain\npwd\nswarm message {here} Done"
        there.you(f"#{task}", f"@dev, try it\n\n{does(tries)}")
        there.you("#general", f"@quinn, try it\n\n{does(tries)}")
        quiet(there)
        folders: list[str] = []
        for employee, has_it in (("Dev", True), ("Quinn", False)):
            (run,) = there.sessions(employee)
            listed, _, _, status, folder, _ = there.heard_in(run).split("$ ")[1:]
            assert ("\none\n" in listed) is has_it
            assert " M a.txt\n?? new\n" in status
            folders.append(folder.splitlines()[1])
        there.you(
            "#general", f"@dev, and now?\n\n{does('pwd\ncat a.txt\ngit status --porcelain\nswarm message {here} Done')}"
        )
        quiet(there)
        folder, text, status, _ = there.heard_in(there.sessions("Dev")[-1]).split("$ ")[1:]
        assert folder.splitlines()[1] in folders  # the same worktree, and nothing of what was in it
        assert "changed" not in text and "a.txt" not in status and "new" not in status
        assert (there.git("for-each-ref"), there.worktrees.epics()) == before


def test_a_session_about_what_is_merged_is_on_the_latest_main(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.epic(f"echo one > one\n{HAND_IN}")
    there.until_done(epic)
    quiet(there)
    there.you(f"#{epic}", f"@dev, is it there?\n\n{does('ls\nswarm message {here} Yes')}")
    quiet(there)
    assert "\none\n" in there.heard_in(there.sessions("Dev")[0])


# ---- what it's told -------------------------------------------------------------------------------------------------


def test_what_an_employee_is_told(opens: Opens):
    people = [ADA | {"personality": "Ada likes tables."}, *team()]
    with opens(employees=people, channels={"product": ["Pam"], "dev": ["Ada"]}) as there:
        first, second = there.written(text="Carts"), there.written(story="Prices") + 1
        start = says(there, "Quinn", "The import is slow")
        says(there, "Dev", f"See #{first}", Place("general", start))
        there.you(str(start), "@ada what do you think?")
        there.you(f"#{second}", "@ada and you?")
        quiet(there)
        (run,) = there.sessions("Ada")
        (told,) = there.told_in(run)
    assert told.startswith("You are Ada, a coder in a team that builds software.\n\nAda likes tables.")
    for file in ("coder", "chat", "talk"):
        text = Path("src/swarm_cafe/runner/texts", f"{file}.md").read_text()
        assert text.strip() in told
    new = told.partition("\n## What is new\n")[2].partition("\n## ")[0]
    one, two = new.split("\n### ")[1:]
    assert one.startswith(f"Thread {start} in #general\n") and two.startswith(f"On ticket {second}: A story\n")
    assert f"Message {start} from Quinn, the QA lead (new):\n\n    The import is slow\n" in one
    assert "from Dev, the dev lead (new):" in one
    assert "from the owner (new; you have to answer it):\n\n    @ada what do you think?\n" in one
    assert "    @ada and you?" in two
    assert f"# Epic {first}: An epic\n\nCarts" in told and f"# Story {second}: A story\n\nPrices" in told
    assert "`@dev`: Dev, the dev lead" in told and "`@ada`" not in told
    assert "#general, #dev" in told and "What is done already" not in told


@pytest.mark.rule("R4.7-5")
def test_a_ticket_can_be_referred_to_everywhere(running_swarm: SwarmUnderTest):
    """In the chat and on another ticket: whoever wakes up gets to read it."""
    there = running_swarm
    carts, prices = there.written(text="Carts"), there.written(text="Prices")
    for where in ("#general", f"#{prices}"):
        there.you(where, f"@ada look at #{carts}")
        quiet(there)
        assert f"# Epic {carts}: An epic\n\nCarts" in there.told_in(there.sessions("Ada")[-1])[0]
    assert len(there.sessions("Ada")) == 2


def test_of_a_long_thread_only_the_ends(running_swarm: SwarmUnderTest):
    there = running_swarm
    start = there.core.chat.hand_in(Post("start", "Quinn", Place("general"), "Number 0"))
    for number in range(1, 40):
        there.core.chat.hand_in(Post(f"n-{number}", "human", Place("general", start), f"Number {number}"))
    middle = there.core.chat.hand_in(Post("m", "human", Place("general", start), "@ada in the middle"))
    for number in range(40, 70):
        there.core.chat.hand_in(Post(f"n-{number}", "human", Place("general", start), f"Number {number}"))
    quiet(there)
    told = there.told_in(there.sessions("Ada")[0])[0]
    shown = [number for number in range(70) if f"    Number {number}\n" in told]
    assert shown == [*range(5), *range(50, 70)]
    assert f"Message {middle} from the owner (new; you have to answer it)" in told  # wherever it is
    assert f"35 more messages, `swarm thread {start}` shows all" in told
    assert f"10 more messages, `swarm thread {start}` shows all" in told


def test_a_correction_and_a_reaction_are_shown(running_swarm: SwarmUnderTest):
    there = running_swarm
    wrong = says(there, "Quinn", "It takes 4 seconds")
    place = Place("general", wrong)
    right = there.core.chat.hand_in(Post("right", "Quinn", place, "It takes 40 seconds", replaces=wrong))
    there.you(str(wrong), "@ada why?")
    quiet(there)
    told = there.told_in(there.sessions("Ada")[0])[0]
    assert f"Message {wrong} from Quinn, the QA lead (new; replaced by {right}):" in told
    assert f"Message {right} from Quinn, the QA lead (new; replaces {wrong}):" in told


# ---- what goes wrong ------------------------------------------------------------------------------------------------


@pytest.mark.rule("R5.5-4")
def test_who_has_to_answer_and_doesnt_is_reminded_once(running_swarm: SwarmUnderTest):
    """After three such sessions you're told why, and something new tries it again."""
    there = running_swarm
    there.you("#general", f"@ada how is it going?\n\n{does(f'{"true\nnext run\n" * 3}swarm message {{here}} Well')}")
    for number in (1, 2, 3):
        quiet(there)
        assert ends(there, "Ada") == ["failed"] * number
        assert [line for line in there.says if line.startswith("for you: ")] == [] or number == 3
        there.move_clock(6)
    quiet(there)
    assert ends(there, "Ada") == ["failed"] * 3
    message = there.one("SELECT id FROM chat_message")
    _, reminder = there.told_in(there.sessions("Ada")[0])
    assert f"message {message}" in reminder and "swarm message" in reminder
    (said,) = [line for line in there.says if line.startswith("for you: ")]
    assert "Ada" in said and "how is it going?" in said
    assert f"write to `@ada` again in {PAGES}/channels/" in said
    assert f"/{message}." in said
    there.you("#general", "@ada hello?")
    quiet(there)
    assert ends(there, "Ada") == ["failed"] * 3 + ["handed_in"]


def test_after_the_reminder_an_answer_is_enough(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#general", f"@ada how is it going?\n\n{does('true\nnext turn\nswarm message {here} Well')}")
    quiet(there)
    assert ends(there, "Ada") == ["handed_in"] and there.said("#general")[-1] == ("Ada", "Well")


def test_an_answer_in_another_thread_or_a_reaction_is_none(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#general", f"@ada hello?\n\n{does("swarm react {here} 👍\nswarm message '#general' Hello")}")
    quiet(there)
    assert ends(there, "Ada") == ["failed"]


def test_what_was_shown_later_needs_an_answer_too(running_swarm: SwarmUnderTest):
    there = running_swarm
    lines = f"swarm message {{here}} First\n{HOLD}\nswarm thread {{here}}\nnext turn\nswarm message {{here}} Second"
    there.you("#general", f"@ada hello?\n\n{does(lines)}")
    there.until_held()
    thread = there.one("SELECT id FROM chat_message")
    there.you(str(thread), "@ada and now?")
    there.until(lambda: len(there.said(str(thread))) == 3)
    there.let_go()
    quiet(there)
    assert ends(there, "Ada") == ["handed_in"] and len(there.told_in(there.sessions("Ada")[0])) == 2
    assert [text for _, text in there.said(str(thread))][1:] == ["First", "@ada and now?", "Second"]


def test_what_comes_while_it_starts_is_in_its_request(running_swarm: SwarmUnderTest):
    there, late = running_swarm, ["It's slow too"]

    def at(point: str) -> None:
        if point == "session taken" and late:
            says(there, "Quinn", late.pop(), Place("general", thread))

    there.you("#general", "Hello?")
    quiet(there)
    thread = there.one("SELECT id FROM chat_message")
    there.you(str(thread), "@ada and now?")
    there.at = at
    quiet(there)
    run = there.sessions("Ada")[0]
    assert "It's slow too" in there.told_in(run)[0] and "Nothing is sent yet" not in there.heard_in(run)
    assert ("Ada", "Fine") in there.said(str(thread))


def test_a_session_that_takes_too_long_is_stopped(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#general", f"@ada hello?\n\n{does(HOLD)}")
    there.until_held()
    limit = int(there.settings.limits.answer.total_seconds() // 60)
    there.move_clock(limit - 1)
    for _ in range(3):
        there.tick()
    assert ends(there, "Ada") == [None]
    there.move_clock(2)
    there.until(lambda: ends(there, "Ada") == ["failed"])


BREAKS = 'fail {"code": -32603, "message": "Broken"}'


def test_the_next_session_is_told_what_is_done(running_swarm: SwarmUnderTest):
    """So nothing is posted twice, and what isn't answered yet still is."""
    there = running_swarm
    epic = there.written()
    lines = f"swarm message '#general' Hello\nswarm note {epic} 'It is late'\n{BREAKS}"
    rest = "swarm message '#general' Hello\nswarm message {here} Done"
    there.you("#dev", f"@ada tell all of them\n\n{does(f'{lines}\nnext run\n{rest}')}")
    quiet(there)
    assert ends(there, "Ada") == ["failed"]
    there.move_clock(1)
    quiet(there)
    assert ends(there, "Ada") == ["failed", "handed_in"]
    told = there.told_in(there.sessions("Ada")[1])[0]
    done = told.partition("\n## What is done already\n")[2].partition("\n## ")[0]
    assert "- It wrote message " in done and " in #general: Hello\n" in done
    assert f"- It left a note on ticket {epic}: It is late" in done
    assert there.said("#general") == [("Ada", "Hello")] and there.said("#dev")[-1] == ("Ada", "Done")


def test_what_a_broken_session_answered_needs_no_other_answer(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#general", f"@ada hello?\n\n{does(f'swarm message {{here}} Hello\n{BREAKS}\nnext run\ntrue')}")
    quiet(there)
    there.move_clock(1)
    quiet(there)
    assert ends(there, "Ada") == ["failed", "handed_in"]
    assert [text for _, text in there.said("#general")][1:] == ["Hello"]


def test_a_usage_limit_is_no_try(running_swarm: SwarmUnderTest):
    there = running_swarm
    script = does(f"fail {json.dumps(LIMIT)}\nswarm message {{here}} Hello")
    there.you("#general", f"@ada hello?\n\n{script}")
    quiet(there)
    assert ends(there, "Ada") == ["interrupted"]
    assert len(there.told()) == 1 and "is used up" in there.told()[0]
    there.move_clock(16)  # a small request says that it can be used again
    there.until(lambda: ends(there, "Ada") == ["interrupted", "handed_in"])
    assert there.said("#general")[-1] == ("Ada", "Hello")


def test_only_the_sessions_of_that_provider_wait(opens: Opens):
    """That of another employee with the same role goes on."""
    bob = {"name": "Bob", "role": "coder", "provider": "other", "model": "one"}
    with opens(employees=[ADA, bob, *team("other")], default_provider="other") as there:
        there.you("#general", f"@ada hello?\n\n{does(f'fail {json.dumps(LIMIT)}')}")
        quiet(there)
        there.you("#general", "@bob hello?")
        quiet(there)
        assert ends(there, "Bob") == ["handed_in"]
        there.you("#dev", "@ada and you?")
        quiet(there)
        assert ends(there, "Ada") == ["interrupted"]
        assert len(there.told()) == 1 and "The account for scripted is used up" in there.told()[0]


@pytest.mark.rule("R11.1-3")
def test_a_message_that_comes_while_the_swarm_is_stopped(running_swarm: SwarmUnderTest):
    """And what a stopped session was about: that is no try."""
    there = running_swarm
    there.you("#general", f"@ada hello?\n\n{does(f'{HOLD}\nswarm message {{here}} Hello')}")
    there.until_held()
    there.close()
    there.let_go()
    there.you("#dev", "@ada and here?")
    there.restart()
    quiet(there)
    assert ends(there, "Ada") == ["interrupted", "handed_in"]
    assert there.said("#general")[-1] == ("Ada", "Hello") and there.said("#dev")[-1] == ("Ada", "Fine")


@pytest.mark.rule("R11.1-3")
@pytest.mark.parametrize("point", each_kill(["session taken", "message sent", "session saved"], "message sent"))
def test_killed_at(opens: Opens, point: str):
    with opens() as there:
        there.you("#general", "@ada hello?")
        there.kill(point)
        there.restart()
        quiet(there)
        assert ends(there, "Ada") == [*(["interrupted"] if point != "session saved" else []), "handed_in"]
        assert [text for _, text in there.said("#general")][1:] == ["Fine"]
        assert len(list(there.home.worktrees.glob("read-*"))) == 1  # the one of before is free again
        for (file,) in there.all("SELECT file FROM run WHERE chat = 'session'"):
            assert '"ended"' in Path(file).read_text()
