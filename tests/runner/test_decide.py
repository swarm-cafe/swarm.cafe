"""A model decides what is a yes: the request, its answer, and what happens when there is none."""

import json
import shlex
from dataclasses import replace
from typing import Any

import pytest

from swarm_cafe.core.core import LlmQuestion
from swarm_cafe.core.inputs import Size
from swarm_cafe.runner.containers import BuildFailed, Image, Job
from swarm_cafe.runner.decide import SIZE, Decided, answers, definitions, read, request
from swarm_cafe.settings import Tools
from swarm_cafe.workflow.types import CODER, SWARM
from tests.runner.conftest import Opens
from tests.support.containers import Local
from tests.support.gates import Clock
from tests.support.swarms import SwarmUnderTest, says

AGREED = ("agreed",)


@pytest.mark.parametrize("text", ["yes", "{}", '{"agreed": "yes"}', '{"agreed": true, "more": true}', "[true]"])
def test_other_answers_are_none(text: str):
    assert answers(text, AGREED) is None


@pytest.mark.parametrize(
    "text",
    [
        '```json\n{"agreed": true}\n```\n```json\n{"agreed": false}\n```',
        'Here it is: {"agreed": true}',
        '{"agreed": true, "agreed": false}',
        '{"agreed": 1}',
        "",
    ],
)
def test_what_could_be_read_in_two_ways_is_none_too(text: str):
    assert answers(text, AGREED) is None


@pytest.mark.parametrize(
    "text",
    ['{"agreed": true}', ' \n{"agreed": true}\n', '```json\n{"agreed": true}\n```', '```\n{"agreed": true}\n```'],
)
def test_an_object_alone_or_in_one_block_is_an_answer(text: str):
    assert answers(text, AGREED) == {"agreed": True}


def test_all_transitions_of_a_moment_are_one_request():
    names = ("approved", "changes-wanted", "mr-findings-while-waiting")
    given = {
        "said": [],
        "question": "Do you approve it?",
        "replies": [{"from": "owner", "text": "Merge it.\n\nNext I'd like a dark theme."}],
        "merge_request": ["bob: Why a queue?"],
        "findings": [],
    }
    question = LlmQuestion(7, 3, 5, 6, names, given, Clock()())
    told = request(question, definitions())
    for name in names:
        there = definitions()[name]
        for part in (f"`{name}`", there.applies, there.doesnt, there.example_applies, there.example_not):
            assert part in told
    assert "`agreed`" not in told
    for said in ("Do you approve it?", "    Merge it.\n", "    Next I'd like a dark theme.", "bob: Why a queue?"):
        assert said in told
    assert "3" not in told.partition("## What was said")[0].replace(definitions()["approved"].applies, "")


@pytest.mark.parametrize("transitions", [(), ("changes-wanted",)])
def test_a_comment_on_the_merge_request_is_asked_about_once(transitions: tuple[str, ...]):
    """Whether it asks something, together with what else is open, or alone."""
    given: dict[str, Any] = {"said": [], "question": None, "replies": [], "findings": []}
    given["merge_request"] = ["bob: Why a queue?"]
    question = LlmQuestion(7, 3, 5, 6, transitions, given, Clock()(), comment=9)
    asked = request(question, definitions())
    assert json.loads(asked.splitlines()[-1]) == dict.fromkeys((*transitions, "asks"), False)
    assert "## `asks`" in asked and "bob: Why a queue?" in asked
    assert "or says what the project always requires of a merge or a release" in asked
    without = request(LlmQuestion(7, 3, 5, 6, ("changes-wanted",), given, Clock()()), definitions())
    assert "asks`" not in without


@pytest.mark.rule("R7.4-9")
@pytest.mark.parametrize("review", [True, False])
def test_how_much_is_wanted_is_asked_with_the_epic(*, review: bool):
    given: dict[str, Any] = {"said": [], "question": None, "replies": [], "findings": []}
    given |= {"merge_request": ["bob: Use a database"], "epic": "Carts\n\n1. A cart takes 100 items"}
    question = LlmQuestion(7, 3, 5, 6, () if review else ("mr-findings",), given, Clock()(), comment=9, review=review)
    asked = request(question, definitions())
    for part in ("a missing test", "in two ways", "changes the direction", "When you aren't sure, it isn't small"):
        assert part in asked
    assert "    1. A cart takes 100 items" in asked and "bob: Use a database" in asked
    names = {} if review else {"mr-findings": False, "asks": False}
    assert json.loads(asked.splitlines()[-1]) == names | {SIZE: "unclear"}


@pytest.mark.rule("R7.4-9")
def test_each_comment_is_sized_by_its_number():
    question = two_comments()
    asked = request(question, definitions())
    assert "comment 1:\n\n    ann: Why a queue?" in asked and "comment 2:\n\n    bob: Rename it" in asked
    assert '`"none"`' in asked and "for each one alone" in asked
    names = {"mr-findings": False, "asks": False}
    assert json.loads(asked.splitlines()[-1]) == names | {SIZE: {"1": "unclear", "2": "unclear"}}
    assert "It's decided" not in asked


@pytest.mark.rule("R7.4-9")
def test_what_was_found_small_is_shown_but_not_asked_about():
    question = two_comments()
    asked = request(replace(question, given={**question.given, "small": ["eve: Use tabs"]}), definitions())
    assert "It's decided, so it gets no answer:\n\n    eve: Use tabs" in asked
    assert json.loads(asked.splitlines()[-1])[SIZE] == {"1": "unclear", "2": "unclear"}


@pytest.mark.rule("R7.4-9")
@pytest.mark.parametrize(
    ("said", "sizes"),
    [
        ({"1": "none", "2": "small"}, {11: None, 12: "small"}),
        ({"1": "large", "2": "tiny"}, {11: "large", 12: "unclear"}),
        ({"2": "small"}, {11: "unclear", 12: "small"}),
        ({"1": "none", "2": "none"}, {11: "unclear", 12: "unclear"}),  # although somebody wants a change
        ("small", {11: "unclear", 12: "unclear"}),
        (None, {11: "unclear", 12: "unclear"}),
    ],
)
def test_the_sizes_of_several_comments(said: Any, sizes: dict[int, str | None]):
    yes = {"mr-findings": True, "asks": False}
    decided = read(json.dumps(yes | {SIZE: said}), two_comments())
    assert decided is not None and (decided.answers, decided.sizes) == (yes, sizes)


def two_comments() -> LlmQuestion:
    given: dict[str, Any] = {"said": [], "question": None, "replies": [], "findings": [], "epic": "Carts"}
    given |= {"merge_request": ["ann: Why a queue?", "bob: Rename it"], "comments": [11, 12]}
    return LlmQuestion(7, 3, 5, 6, ("mr-findings",), given, Clock()(), comment=12)


@pytest.mark.rule("R7.4-9")
@pytest.mark.parametrize(
    ("said", "size"),
    [('"small"', "small"), ('"large"', "large"), ('"Small"', "unclear"), ("true", "unclear"), ("[]", "unclear")],
)
def test_any_other_size_is_unclear(said: str, size: Size):
    review = LlmQuestion(7, 3, 5, 6, (), {}, Clock()(), comment=9, review=True)
    comment = LlmQuestion(7, 3, 5, 6, ("mr-findings",), {}, Clock()(), comment=9)
    assert read(f'{{"size": {said}}}', review) == Decided({}, size)
    yes = {"mr-findings": True, "asks": False}
    assert read(f'{{"mr-findings": true, "asks": false, "size": {said}}}', comment) == Decided(yes, size)
    assert read(json.dumps(yes), comment) == Decided(yes, "unclear")
    assert read("It's small", review) == Decided({}, "unclear") and read("It's small", comment) is None


@pytest.mark.parametrize(
    ("role", "name"), [("qa_lead", "QA lead"), ("ci_agent", "CI agent"), ("dev_lead", "dev lead"), ("owner", "owner")]
)
def test_who_replied_is_named_as_everywhere(role: str, name: str):
    given = {
        "said": [],
        "question": "How?",
        "replies": [{"from": role, "text": "So"}],
        "merge_request": [],
        "findings": [],
    }
    question = LlmQuestion(7, 3, 5, 6, ("answered",), given, Clock()())
    assert f"The {name} replied:" in request(question, definitions())


def file_of(there: SwarmUnderTest, epic: int) -> list[str]:
    """What the model was asked, each time."""
    return [there.requests(epic, run, SWARM)[0] for run in range(len(there.ends(epic, SWARM)))]


def test_its_answer_counts_and_costs(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.written()
    there.you(f"#{epic}", "Looks good, but drop the story.\n\n" + says({"agreed": False}))
    there.until(lambda: there.ends(epic, SWARM) == ["handed_in"] and not there.tick())
    assert there.state(epic) == "backlog"
    there.you(f"#{epic}", "Yes, build it like that.")
    there.until(lambda: there.state(epic) != "backlog")
    (first, second) = file_of(there, epic)
    assert "drop the story" in first and "Yes, build it" in second
    query = (
        "SELECT employee, provider, model, effort, cost, question IS NOT NULL FROM run WHERE ticket = ? AND role = ?"
    )
    assert there.all(query, epic, SWARM) == [(SWARM, "scripted", "one", "low", 0.25, 1)] * 2


def test_no_wait_stops_what_is_being_decided(running_swarm: SwarmUnderTest):
    """The first answer comes too late, whenever it comes."""
    there = running_swarm
    epic = there.written()
    there.you(f"#{epic}", "Yes\n\n" + says("wait"))
    there.until_held()
    there.you(f"#{epic}", "No, wait\n\n" + says({"agreed": False}))
    there.until(lambda: len(there.ends(epic, SWARM)) == 2 and not there.core.open_runs())
    assert there.ends(epic, SWARM) == ["interrupted", "handed_in"]
    assert there.state(epic) == "backlog"


def test_questions_at_once_have_one_container_and_a_folder_each(running_swarm: SwarmUnderTest, containers: Local):
    there = running_swarm
    first, second = there.written(), there.written()
    for epic in (first, second):
        there.you(f"#{epic}", "Yes\n\n" + says("wait"))
    folder = there.home.agents / "thinker" / "swarm"

    def asked() -> list[Job]:
        return [job for job in containers.jobs if job.name.startswith("question-")]

    there.until(lambda: len(asked()) == 2)  # each has its folder and its socket before it's started
    jobs = asked()
    assert len(list(folder.glob("*/socket"))) == 2
    assert len(list(folder.iterdir())) == 2 and containers.begun == ["thinker"]
    for variable in ("SWARM_SOCKET", "HOME", "TMPDIR"):
        assert len({job.variables[variable] for job in jobs}) == 2
    there.let_go()
    there.until(lambda: not there.tick())
    assert list(folder.iterdir()) == [] and containers.begun.count("thinker") == 1


def test_an_image_that_cant_be_built_is_a_failed_try(running_swarm: SwarmUnderTest, containers: Local):
    there, real = running_swarm, containers.build

    def no_build(tools: Tools) -> Image:
        raise BuildFailed("the registry is away")

    containers.build = no_build
    epic = there.written()
    there.you(f"#{epic}", "Yes")
    there.until(lambda: there.ends(epic, SWARM) == ["failed"] and not there.tick())
    why = there.one("SELECT why FROM run WHERE ticket = ? AND role = ?", epic, SWARM)
    assert why == "the image of the agents can't be built: the registry is away"
    containers.build = real
    there.move_clock(6)
    there.until(lambda: there.state(epic) != "backlog")


def test_after_three_failures_you_are_told(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.written()
    there.you(f"#{epic}", "Yes\n\n" + says("maybe", "maybe", "maybe", "maybe", {"agreed": True}))
    for number in (1, 2, 3):
        there.until(lambda number=number: len(there.ends(epic, SWARM)) == number and not there.tick())
        assert there.ends(epic, SWARM) == ["failed"] * number
        there.move_clock(6)
    there.until(lambda: not there.tick())
    assert there.ends(epic, SWARM) == ["failed"] * 3 and there.state(epic) == "backlog"
    (said,) = [line for line in there.says if "couldn't decide" in line]
    assert f"epic #{epic}" in said and "maybe" in said
    there.close()  # the next start tries it again
    there.restart()
    there.until(lambda: there.ends(epic, SWARM) == ["failed"] * 4)
    there.move_clock(6)
    there.until(lambda: there.state(epic) != "backlog")


def test_a_usage_limit_is_no_failure(opens: Opens):
    with opens() as there:
        epic = there.written()
        limit = {"code": -32003, "message": "You've hit your session limit"}
        there.you(f"#{epic}", "Yes\n\n" + says(f"fail {json.dumps(limit)}", {"agreed": True}))
        there.until(lambda: there.ends(epic, SWARM) == ["interrupted"] and not there.tick())
        assert "used up" in there.accounts.troubles()["scripted"]
        (question,) = there.core.questions()
        there_is = there.core.next_try(question=question.id)
        assert there_is.not_before is None and not there_is.given_up
        there.move_clock(20)
        there.until(lambda: there.state(epic) != "backlog")


def test_an_answer_of_a_colleague_is_decided_too(running_swarm: SwarmUnderTest):
    """And a model that says no leaves the ticket blocked."""
    there = running_swarm
    no = f"Let me check with Ada\n\n{says({'answered': False})}".replace("\n", "\\n")
    lead = (
        f'swarm answer "$(printf %b {shlex.quote(no)})"\n'
        "next run\nswarm answer Blue\nnext run\nswarm review --text Fine"
    )
    coder = "swarm ask dev_lead Which\nnext run\necho one > one\nswarm hand-in --message 'Build it' --test 1=test_it"
    (task,) = there.tasks(there.epic({"coder": coder, "dev_lead": lead}))
    there.until(lambda: there.ends(task, CODER) == ["asked", "handed_in"])
    assert there.ends(task, SWARM)[:2] == ["handed_in", "handed_in"]
