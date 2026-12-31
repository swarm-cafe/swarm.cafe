"""One epic from what you said to `main`, and the swarm is killed after everything that it saves."""

import pytest

from swarm_cafe.chat.team import HUMAN
from tests.repo.conftest import Project
from tests.runner.conftest import Opens, each_kill
from tests.support.containers import Local
from tests.support.detours import (
    SAID_ON_THE_WAY,
    THE_WHOLE_WAY,
    WAY,
    is_as_it_should_be,
    killed_everywhere,
    play,
)
from tests.support.swarms import HAND_IN, HOLD, SwarmUnderTest, does

WISH, YES = "I'd like a cart\n\nIt can be empty.", "Yes, like that"
# all that it reaches until it has written the epic, and from your yes on. Some are reached for both messages
WRITTEN = [
    "letter saved",
    "session taken",
    "container started",
    "agent works",
    "epic written",
    "message sent",
    "session saved",
]
BUILT = [
    "letter saved",
    "decision taken",
    "decision saved",
    "session taken",
    "message sent",
    "session saved",
    "epic work taken",
    "epic begun",
    "taken",
    "reviewed",
    "gate runs",
    "tree checked",
    "commit known",
    "committed",
    "merge computed",
    "merge checked",
    "branch moved",
    "result handed in",
    "main computed",
    "main checked",
    "main is in",
    "epic is open",
    "suite passed",
    "merge begins",
    "main has it",
    "merge handed in",
    "news saved",
    "told",
]


def until_quiet(there: SwarmUnderTest) -> None:
    there.until(lambda: not there.tick())


def until_merged(there: SwarmUnderTest, epic: int) -> None:
    there.until(lambda: not there.tick() and there.state(epic) == "done")


def is_the_same_as_ever(there: SwarmUnderTest, project: Project, before: str) -> None:
    """However often it was killed on its way."""
    (epic,) = [row[0] for row in there.all("SELECT id FROM ticket WHERE level = 'epic'")]
    assert set(there.states().values()) == {"done"} and len(there.tasks(epic)) == 1
    assert project.git("log", "-1", "--format=%P", "main").split()[0] == before
    landed = project.git("log", "--first-parent", "--format=%(trailers:key=Swarm-Ticket,valueonly)", "main")
    assert landed.split() == [str(epic)]
    assert len(there.service.opened()) == 1
    said = there.all("SELECT author, text FROM chat_message WHERE told IS NULL ORDER BY id")
    assert said == [(HUMAN, WISH), ("Pam", said[1][1]), (HUMAN, YES), ("Pam", "Fine")] and "It's epic" in said[1][1]
    assert there.all("SELECT author, thread, told FROM chat_message WHERE told IS NOT NULL") == [
        ("Pam", there.one("SELECT min(id) FROM chat_message"), f"merged-{epic}")
    ]
    query = """SELECT m.text, h.employee, r.how FROM chat_handled h JOIN chat_message m ON m.id = h.message
      JOIN run r ON r.id = h.run WHERE m.author = ? ORDER BY m.id"""
    assert there.all(query, HUMAN) == [(WISH, "Pam", "handed_in"), (YES, "Pam", "handed_in")]
    assert there.one("SELECT count(*) FROM llm_answer") == 1
    assert there.all("SELECT id FROM result WHERE kind = 'failure'") == [] and there.core.open_runs() == []
    assert list(there.home.chat.iterdir()) == []


@pytest.mark.parametrize(
    ("stage", "point"),
    each_kill(
        [*(("written", point) for point in WRITTEN), *(("built", point) for point in BUILT)],
        ("written", "epic written"),
        ("built", "main has it"),
    ),
)
@pytest.mark.rule("R11.1-3")
def test_killed_at(running_swarm: SwarmUnderTest, containers: Local, project: Project, stage: str, point: str):
    there, before = running_swarm, project.git("rev-parse", "main")
    there.you("#product", WISH)
    if stage == "written":
        there.kill(point)
        there.restart()
        assert containers.left() == []
    until_quiet(there)
    (epic,) = there.states().keys() - {2}
    there.you(f"#{epic}", YES)
    if stage == "built":
        there.kill(point)
        there.restart()
        assert containers.left() == []
    until_merged(there, epic)
    is_the_same_as_ever(there, project, before)


def test_it_is_killed_at_every_point(running_swarm: SwarmUnderTest, project: Project):
    """The lists above have all of them."""
    there, before = running_swarm, project.git("rev-parse", "main")
    reached: list[str] = []
    there.at = reached.append
    there.you("#product", WISH)
    until_quiet(there)
    assert set(reached) == set(WRITTEN)
    reached.clear()
    there.you("#1", YES)
    until_merged(there, 1)
    assert set(reached) - {"container started", "agent works"} == set(BUILT)
    is_the_same_as_ever(there, project, before)


def test_a_merge_right_before_a_kill_is_still_said_once(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.epic(f"echo one > one\n{HAND_IN}")
    there.kill("main has it")
    there.kill("merge handed in")  # the next start asked the remote, and nobody has been told yet
    for _ in range(3):
        there.restart()
        until_quiet(there)
        assert len([line for line in there.says if line.startswith(f"for you: epic #{epic}, ")]) == 1
        there.close()
    there.restart()


@pytest.mark.rule("R11.1-3")
def test_what_you_say_while_the_product_manager_is_busy_comes_next(running_swarm: SwarmUnderTest):
    there = running_swarm
    there.you("#product", f"First\n\n{does(f'swarm message {{here}} One\n{HOLD}')}")
    there.until_held()
    thread = str(there.one("SELECT min(id) FROM chat_message"))
    for number, text in (("Two", "Second"), ("Three", "Third")):
        there.you(thread, f"{text}\n\n{does(f'swarm message {{here}} {number}')}")
    there.until(lambda: len(there.all("SELECT id FROM chat_message")) == 4)
    assert len(there.sessions("Pam")) == 1
    there.let_go()
    until_quiet(there)
    said = there.all("SELECT text FROM chat_message WHERE author = 'Pam' ORDER BY id")
    assert said == [("One",), ("Two",), ("Three",)] and len(there.sessions("Pam")) == 2
    assert [row[0] for row in there.all("SELECT how FROM run ORDER BY id")] == ["handed_in"] * 2
    assert there.core.chat.sessions() == []


# ---- with all that is said on the way -------------------------------------------------------------------------------

# where something was done outside the database, so it's killed there in any case. Before some of the other points
# something was saved. It's killed there too, and then the next start can go on behind them
OUTSIDE = {
    *("container started", "agent works", "epic begun", "gate runs", "committed", "merge computed", "branch moved"),
    *("main computed", "main is in", "main has it"),
}
TALKED = {"asked", "call taken", "call saved"}  # what it reaches beside all of the above


def is_said_once(there: SwarmUnderTest) -> None:
    """What was said and by whom, and that everybody who was woken up for it has handled it."""
    query = """SELECT coalesce('#' || ticket, '#' || channel), author, text FROM chat_message"""
    said = [
        (where, author, text.partition(". ")[0] if "is merged into main" in text else text)
        for where, author, text in there.all(query)
    ]
    assert sorted(said) == sorted(SAID_ON_THE_WAY)
    assert there.all("SELECT m.thread FROM chat_epic e JOIN chat_message m ON m.id = e.message") == [
        (there.one("SELECT id FROM chat_message WHERE text = 'A cart'"),)
    ]
    assert there.all("SELECT to_role, by_role FROM passed_on") == [("dev_lead", "owner")]
    assert there.all("SELECT ticket, used_as FROM chat_message WHERE used_as IS NOT NULL ORDER BY id") == [
        (1, "agreement"),
        (3, "answer"),
        (3, "answer"),
    ]
    unhandled = """SELECT w.message, w.employee FROM chat_wake w WHERE w.dropped IS NULL AND NOT EXISTS (
        SELECT 1 FROM chat_handled WHERE message = w.message AND employee = w.employee)"""
    assert there.all(unhandled) == []


@pytest.mark.crash
@pytest.mark.rule("R4.2-8", "R4.7-3", "R4.7-4", "R5.5-3")
def test_the_whole_way_in_the_chat(opens: Opens):
    """From a wish to `main`, with a comment on the story, two questions, and a coder that answers while it works."""
    with opens(**WAY.settings) as there:
        reached: list[str] = []
        there.at = reached.append
        play(there, WAY)
        is_as_it_should_be(there, WAY)
        is_said_once(there)
        assert set(reached) == {*WRITTEN, *BUILT} | TALKED
        # the only coder that may work was at it, from before its answer until after
        work, session = (
            there.all(f"SELECT started, ended FROM run WHERE employee = 'Ada' AND {which} ORDER BY id")[0]
            for which in ("work IS NOT NULL", "chat = 'session'")
        )
        assert work[0] < session[0] < session[1] < work[1]


@pytest.mark.crash
@pytest.mark.slow
@pytest.mark.long
@pytest.mark.rule("R11.1-1", "R11.1-2", "R11.1-3")
def test_the_whole_way_survives_every_kill(opens: Opens, containers: Local):
    """After everything that it saves, and at every point that it reaches."""
    with opens(**WAY.settings) as there:
        kills = killed_everywhere(there, THE_WHOLE_WAY)
        print(f"killed {kills} times")
        points = {line.partition(" | ")[0] for line in (there.home.folder / "died-of").read_text().splitlines()}
        assert points >= OUTSIDE
        there.restart()
        assert kills > 100 and containers.left() == []
        is_as_it_should_be(there, WAY)
        is_said_once(there)
