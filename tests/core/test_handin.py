"""What comes in: what is saved, what is refused with a reason, and what comes too late."""

import json
import sqlite3
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.core.inputs import (
    Agree,
    Approval,
    Ask,
    Cancel,
    CheckedAgainstMain,
    CheckResult,
    CiResult,
    Commit,
    FailedTry,
    MainBroughtIn,
    MainMoved,
    MergeResult,
    MrApprovals,
    MrChangesRequested,
    MrComment,
    MrInterfered,
    MrMergedByHand,
    MrReviewWithdrawn,
    PassOn,
    Plan,
    Problem,
    Reorder,
    ReplaceTask,
    Reply,
    Review,
    RoomForEpic,
    Sorted,
    StoryText,
    TakeWork,
    TaskPlan,
    WriteEpic,
)
from swarm_cafe.runner.roles import forms
from tests.support.running import Running, opened
from tests.support.world import DEV, MAIN, PM, QA, SHA, World, contents, result

WRONG = Problem("wrong", "here", "so")
STORY = StoryText("A story", "What changes", {1: "Someone sees it"})


def refused(running: Running, reason: str, kind: Callable[..., Any], ticket: int | None = None, **values: Any) -> None:
    """It isn't taken, says why, and nothing of it is saved."""
    before = contents(running.store)
    with pytest.raises(NotAllowed, match=reason):
        running.hand(kind, ticket, **values)
    assert contents(running.store) == before


def a_story(running: Running, *, rules: int = 1, epic: str = "in_progress", state: str = "in_progress") -> int:
    world = World()
    story = world.story(world.epic(epic), state, rules=rules)
    if state == "product_review":
        world.task(story, "done")
    running.save(world)
    return story


def a_task(running: Running, state: str = "ready", **values: Any) -> int:
    world = World()
    task = world.task(world.story(world.epic()), state, **values)
    running.save(world)
    return task


# ---- twice, and too late --------------------------------------------------------------------------------------------


def test_the_same_id_twice_changes_nothing(running: Running):
    task = a_task(running, "code_review")
    given = Review(id="review-7", ticket=task, role=DEV, sha=SHA, findings=(WRONG,))
    first = running.core.hand_in(given)
    before = contents(running.store)
    assert running.core.hand_in(given) == first
    assert contents(running.store) == before
    running.run()
    before = contents(running.store)
    assert running.core.hand_in(given) == first  # also once the ticket has moved on
    running.restart()
    assert running.core.hand_in(given) == first
    assert running.run() == []
    assert contents(running.store) == before


def test_a_new_ticket_is_only_created_once(running: Running):
    given = WriteEpic(id="epic-1", title="An epic", text="Why", stories=(STORY,))
    created = [running.core.created(running.core.hand_in(given)) for _ in range(2)]
    assert created == [[1, 2], [1, 2]]
    assert running.one("SELECT count(*) FROM ticket") == 2


def test_a_result_for_an_old_visit_is_kept_and_moves_nothing(running: Running):
    task = a_task(running, "code_review")
    old = running.facts(task).ticket.visit
    running.hand(Review, task, role=DEV, sha=SHA)
    assert running.names() == [(task, "code-approved")]
    event = running.hand(Review, task, role=DEV, sha=SHA, visit=old, findings=(WRONG,))
    assert running.run() == []
    assert running.state(task) == "qa_review"
    assert running.all("SELECT visit, ok FROM result WHERE id = ?", event) == [(old, 0)]
    assert running.all("SELECT what, settled FROM finding WHERE event = ?", event) == [("wrong", "dropped")]


def test_a_late_result_names_the_version_of_its_visit(running: Running):
    task = a_task(running, "qa_review")
    old = running.facts(task).ticket.visit
    needs_plan = Problem("wrong", "here", "so", needs_plan=True)
    running.hand(Review, task, role=QA, sha=SHA, findings=(needs_plan,))
    running.run()
    running.hand(Reply, task, role=DEV, text="So", plan=TaskPlan("Better", "In another way", covers=(1,)))
    running.run()
    assert running.facts(task).ticket.version == 2
    late = running.hand(Review, task, role=QA, sha=SHA, visit=old)
    assert running.one("SELECT version FROM result WHERE id = ?", late) == 1


def test_a_late_result_names_the_version_that_a_question_led_to(running: Running):
    task = a_task(running, "in_progress")
    old = running.facts(task).ticket.visit
    running.hand(Ask, task, role="coder", asked=DEV, text="Which table?")
    running.run()
    running.hand(Reply, task, role=DEV, text="So", plan=TaskPlan("Better", "In another way", covers=(1,)))
    running.run()  # the same visit goes on with the new plan
    assert running.facts(task).ticket.visit == old
    running.hand(Commit, task, sha=SHA, branch="b", tests={1: ("t",)})
    running.hand(CheckResult, task, sha=SHA, ok=True)
    assert running.names() == [(task, "built")]
    late = running.hand(Commit, task, sha="c2", branch="b", visit=old)
    assert running.one("SELECT version FROM result WHERE id = ?", late) == 2


def test_a_late_plan_goes_back_to_the_dev_lead(running: Running):
    world = World()
    story = world.story(world.epic(), "in_progress")
    world.task(story, "done")
    running.save(world)
    old = running.facts(story).ticket.visit
    assert (story, "built") in running.names()
    late = (TaskPlan("More", "", (1,)),)
    refused(running, "has moved on since this was planned", Plan, story, tasks=late, visit=old)


def test_an_incomplete_finding_in_a_late_result_is_refused(running: Running):
    task = a_task(running, "code_review")
    visit = running.facts(task).ticket.visit
    running.hand(Review, task, role=DEV, sha=SHA, findings=(WRONG,))
    running.run()
    vague = (Problem("wrong", "", "so"),)
    refused(running, r"findings\[0\].place: is empty", Review, task, role=DEV, sha=SHA, findings=vague, visit=visit)


def test_a_late_review_of_an_epic_holds_up_nothing(running: Running):
    world = World()
    epic = world.epic("code_review")
    running.save(world)
    old = running.facts(epic).ticket.visit
    running.hand(Review, epic, role=DEV, sha=SHA)
    running.run()
    running.hand(Review, epic, role=DEV, sha=SHA, visit=old, findings=(WRONG,))
    running.hand(Review, epic, role=QA, sha=SHA)
    assert running.names() == [(epic, "qa-approved")]


def test_a_result_for_a_cancelled_ticket_is_kept_and_moves_nothing(running: Running):
    task = a_task(running, "in_progress")
    facts = running.facts(task)
    running.hand(Cancel, facts.epic.id)
    running.run()
    event = running.hand(Commit, task, sha="c9", branch="b", visit=facts.ticket.visit)
    assert running.run() == []
    assert running.state(task) == "cancelled"
    assert running.one("SELECT sha FROM result WHERE id = ?", event) == "c9"
    refused(running, "is cancelled", Commit, task, sha="c9", branch="b")


def test_a_visit_that_never_was_is_refused(running: Running):
    task = a_task(running, "in_progress")
    refused(running, "no visit 99999", Commit, task, sha="c9", branch="b", visit=99999)
    refused(running, "no ticket 77", Commit, 77, sha="c9", branch="b")


# ---- agreeing -------------------------------------------------------------------------------------------------------


def test_an_epic_without_stories_cannot_be_agreed(running: Running):
    (epic,) = running.core.created(running.hand(WriteEpic, title="An epic", text="Why"))
    refused(running, "it has no stories", Agree, epic, text="Yes")
    running.hand(WriteEpic, epic, title="An epic", text="Why", stories=(STORY,))
    running.hand(Agree, epic, text="Yes")
    assert running.names() == [(epic, "agreed"), (epic + 1, "agreed")]


@pytest.mark.rule("R4.1-3")
def test_a_story_without_rules_cannot_be_agreed(running: Running):
    empty = StoryText("Another", "Without rules", {})
    created = running.core.created(running.hand(WriteEpic, title="An epic", text="Why", stories=(STORY, empty)))
    refused(running, f"story {created[2]} has no rules", Agree, created[0], text="Yes")
    running.hand(Cancel, created[2])  # a cancelled one doesn't count
    running.run()
    running.hand(Agree, created[0], text="Yes")
    assert running.names()[0] == (created[0], "agreed")


def test_an_epic_with_only_cancelled_stories_cannot_be_agreed(running: Running):
    epic, story = running.core.created(running.hand(WriteEpic, title="An epic", text="Why", stories=(STORY,)))
    running.hand(Cancel, story)
    running.run()
    assert running.state(story) == "cancelled"
    refused(running, "all its stories are cancelled", Agree, epic, text="Yes")


def an_agreed_epic(running: Running, **values: Any) -> tuple[int, int]:
    event = running.hand(WriteEpic, title="An epic", text="Why", stories=(STORY,), **values)
    epic, story = running.core.created(event)
    if not values:
        running.hand(Agree, epic, text="Yes")
    running.run()
    assert running.state(epic) == running.state(story) == "ready"
    return epic, story


def test_a_new_version_needs_a_new_yes(running: Running):
    epic, story = an_agreed_epic(running)
    changed = StoryText("A story", "What changes", {1: "Someone sees it", 2: "And hears it"}, story)
    running.hand(WriteEpic, epic, title="An epic", text="Why", stories=(changed,))
    assert running.all("SELECT ticket, max(number) FROM version GROUP BY ticket") == [(epic, 1), (story, 2)]
    running.hand(RoomForEpic, epic)
    running.hand(CheckedAgainstMain, epic)
    assert running.run() == []
    assert f"current version of story {story}" in running.choice(epic).asked["started"].reason
    running.hand(Agree, epic, text="Yes, that too")
    assert running.names() == [(epic, "started"), (story, "started")]


def test_an_improvement_counts_as_the_yes_for_the_first_version(running: Running):
    epic, story = an_agreed_epic(running, from_improvement=True)
    assert running.script.asked == []
    changed = StoryText("A story", "Something else", {1: "Someone hears it"}, story)
    running.hand(WriteEpic, epic, title="An epic", text="Why", stories=(changed,))
    running.hand(RoomForEpic, epic)
    running.hand(CheckedAgainstMain, epic)
    assert running.run() == []
    running.hand(Agree, epic, text="Yes")
    assert running.names()[0] == (epic, "started")


def test_an_improvement_that_changed_before_it_was_ready_needs_a_yes(running: Running):
    epic, story = running.core.created(
        running.hand(WriteEpic, title="An epic", text="Why", stories=(STORY,), from_improvement=True)
    )
    changed = StoryText("A story", "Something else", {1: "Someone hears it"}, story)
    running.hand(WriteEpic, epic, title="An epic", text="Why", stories=(changed,))
    assert running.run() == []
    running.hand(Agree, epic, text="Yes")
    assert running.names()[0] == (epic, "proposal-approved")


def test_stories_only_change_before_the_epic_starts_or_in_the_review(running: Running):
    story = a_story(running)
    changed = StoryText("A story", "Something else", {1: "x"}, story)
    refused(running, "only change before it starts", WriteEpic, story - 1, title="E", text="t", stories=(changed,))
    refused(running, "isn't an epic", WriteEpic, story, title="E", text="t")


def problems(running: Running, kind: Callable[..., Any], ticket: int | None = None, **values: Any) -> tuple[str, ...]:
    with pytest.raises(NotAllowed) as refusal:
        running.hand(kind, ticket, **values)
    return refusal.value.problems


def test_everything_wrong_with_a_new_epic_is_named_at_once(running: Running):
    stories = (StoryText(" ", "", {0: "x", 2: " "}), StoryText("A story", "", {1: "x"}, 7))
    assert problems(running, WriteEpic, title="", text="", stories=stories) == (
        "title: is empty",
        "stories[0].title: is empty",
        "stories[0].rules.0: a rule's number is 1 or more",
        "stories[0].rules.2: is empty",
        "stories[1].ticket: a new epic can't have a story of another one, such as 7",
    )


def test_everything_wrong_with_a_changed_epic_is_named_at_once(running: Running):
    world = World()
    epic = world.epic("product_review")
    done, cancelled = world.story(epic, "product_review"), world.story(epic, "cancelled")
    world.task(done, "done")
    running.save(world)
    stories = (STORY, StoryText("Other", "", {1: "x"}, 99), StoryText("Other", "", {-1: "x"}, cancelled))
    assert problems(running, WriteEpic, epic, title="E", text="t", stories=stories) == (
        "stories[2].rules.-1: a rule's number is 1 or more",
        "stories[0]: a new story can only be added before the epic starts",
        "stories[1].ticket: ticket 99 is no story of this epic",
        f"stories[2].ticket: story {cancelled} is in cancelled and can't change any more",
    )
    assert problems(running, WriteEpic, 99, title="", text="t") == ("title: is empty", "ticket: there is no ticket 99")


def test_everything_wrong_with_a_review_is_named_at_once(running: Running):
    story = a_story(running, epic="product_review", state="product_review")
    epic = story - 1
    title, text = running.all("SELECT title, text FROM version WHERE ticket = ?", epic)[0]
    changed = StoryText("A story", "Other words", {1: "Rule 1"}, story)
    running.hand(WriteEpic, epic, title=f"{title}, new", text=text, stories=(changed,))
    findings = (WRONG, Problem(" ", "here", "", 99, needs_plan=True), Problem("wrong", "here", "so", story + 1))
    only = "only on the epic or a story in its review"
    said = problems(running, Review, epic, role=PM, sha=SHA, findings=findings)
    assert said == (
        "findings[1].what: is empty",
        "findings[1].fix: is empty",
        "findings[1].needs_plan: only the QA lead sends a task's finding back to the dev lead",
        f"findings[1].ticket: a finding can't be on ticket 99, {only}",
        f"findings[2].ticket: a finding can't be on ticket {story + 1}, {only}",
        f"you haven't agreed to the current version of epic {epic}, story {story}",
    )


def test_what_would_be_refused_can_be_asked_without_saving_anything(running: Running):
    task = a_task(running, "code_review")
    before = contents(running.store)
    vague = Review(id="r", ticket=task, role=DEV, sha=SHA, findings=(Problem("", "here", ""),))
    assert running.core.refusals(vague) == ("findings[0].what: is empty", "findings[0].fix: is empty")
    assert running.core.refusals(Review(id="r", ticket=task, role=DEV, sha=SHA)) == ()
    assert contents(running.store) == before


def test_a_story_that_changes_in_the_review_is_a_finding_after_your_yes(running: Running):
    story = a_story(running, epic="product_review", state="product_review")
    epic = story - 1
    title, text = running.all("SELECT title, text FROM version WHERE ticket = ?", epic)[0]
    changed = StoryText("A story", "The same rule in other words", {1: "Rule 1"}, story)
    running.hand(WriteEpic, epic, title=title, text=text, stories=(changed,))
    refused(running, f"agreed to the current version of story {story}", Review, epic, role=PM, sha=SHA)
    refused(running, "before the epic starts", WriteEpic, epic, title=title, text=text, stories=(STORY,))
    running.hand(Agree, epic, text="Yes")
    running.hand(Review, epic, role=PM, sha=SHA)
    assert running.names() == [(epic, "product-findings"), (story, "product-findings")]
    assert [finding.ticket for finding in running.facts(story).findings] == [story]


# ---- plans ----------------------------------------------------------------------------------------------------------


def test_a_plan_with_a_circle_is_refused(running: Running):
    story = a_story(running)
    circle = (TaskPlan("a", "", (1,), after=(1,)), TaskPlan("b", "", after=(2,)), TaskPlan("c", "", after=(0,)))
    refused(running, "circle", Plan, story, tasks=circle)
    refused(running, "circle", Plan, story, tasks=(TaskPlan("a", "", (1,), after=(0,)),))
    created = running.core.created(running.hand(Plan, story, tasks=(*circle[:2], TaskPlan("c", ""))))
    first, second, third = created
    assert running.all("SELECT task, other FROM builds_on ORDER BY task") == [(first, second), (second, third)]


def test_a_plan_that_misses_a_rule_is_refused(running: Running):
    story = a_story(running, rules=2)
    refused(running, "no task covers rule 2", Plan, story, tasks=(TaskPlan("a", "", (1,)),))
    refused(running, "has no rule 3", Plan, story, tasks=(TaskPlan("a", "", (1, 2, 3)),))
    refused(running, "at least one task", Plan, story, tasks=())
    running.hand(Plan, story, tasks=(TaskPlan("a", "", (1,)), TaskPlan("b", "", (2,))))
    refused(running, "nothing to plan", Plan, story, tasks=(TaskPlan("c", "", (1,)),))


def test_everything_wrong_with_a_plan_is_named_at_once(running: Running):
    story = a_story(running, rules=2)
    wrong = (
        TaskPlan("a", "", (1, 3, 4), fixes=(98, 99), after=(7,)),
        TaskPlan(" ", "", (5,), builds_on=(story, 97)),
        TaskPlan("c", "", after=(2,)),
    )
    with pytest.raises(NotAllowed) as refusal:
        running.hand(Plan, story, tasks=wrong)
    said = str(refusal.value)
    for one in (
        f"a: story {story} has no rules 3, 4",
        f"a fixes what isn't open on story {story}: findings 98, 99",
        "a comes after tasks[7], which isn't in the plan",
        "tasks[1] needs a title",
        f"tasks[1]: story {story} has no rule 5",
        f"tasks[1] builds on {story}, which",
        "tasks[1] builds on 97, which",
        "the plan has a circle: c builds on itself",
        "no task covers rule 2",
    ):
        assert one in said


@pytest.mark.rule("R7.2-1")
def test_follow_ups_fix_every_finding(running: Running):
    world = World()
    epic = world.epic()
    world.finding(epic)
    world.finding(epic)
    running.save(world)
    one, other = (finding.id for finding in running.facts(epic).findings)
    refused(running, f"no task fixes finding {other}", Plan, epic, tasks=(TaskPlan("a", "", fixes=(one,)),))
    refused(running, "isn't open", Plan, epic, tasks=(TaskPlan("a", "", fixes=(one, other, 99)),))
    running.hand(Plan, epic, tasks=(TaskPlan("a", "", fixes=(one,)), TaskPlan("b", "", fixes=(other,))))
    assert running.facts(epic).findings == ()


def test_a_plan_only_builds_on_tasks_that_will_be_merged(running: Running):
    world = World()
    epic = world.epic()
    story = world.story(epic)
    cancelled, foreign = world.task(epic, "cancelled"), world.task(world.epic())
    running.save(world)
    for on in (cancelled, foreign, story, 99):
        refused(running, f"builds on {on}", Plan, story, tasks=(TaskPlan("a", "", (1,), builds_on=(on,)),))


# ---- who may hand in what -------------------------------------------------------------------------------------------


def test_a_role_cannot_hand_in_what_is_not_its_own(running: Running):
    world = World()
    epic = world.epic()
    story = world.story(epic)
    building, reviewing = world.task(story, "in_progress"), world.task(epic, "ready")
    ready = world.epic("ready")
    running.save(world)
    refused(running, "for the qa_lead", Commit, building, role=QA, sha=SHA, branch="b")
    refused(running, "for the coder", Plan, story, role="coder", tasks=(TaskPlan("a", "", (1,)),))
    refused(running, "for the coder", RoomForEpic, ready, role="coder")
    refused(running, "for the engineering_manager .* but for the swarm", RoomForEpic, ready, role="engineering_manager")
    refused(running, "for the coder", WriteEpic, role="coder", title="An epic", text="")
    refused(running, "for the coder", Cancel, epic, role="coder")
    refused(running, "for the coder", ReplaceTask, reviewing, role="coder", text="too hard")
    refused(running, "new plan", Cancel, building)
    refused(running, "for the dev_lead", TakeWork, building, role=DEV, employee="Lea")
    refused(running, "for the coder", Reorder, role="coder", epics=(epic, ready))


@pytest.mark.parametrize("role", ["ci_agent", DEV])
def test_no_agent_merges_a_task_or_brings_main_in(running: Running, role: str):
    world = World()
    task = world.task(world.story(world.epic()), "release")
    built = world.epic()
    running.save(world)
    waiting = {there.ticket: there.role for there in running.core.waiting()}
    assert (waiting[task], waiting[built]) == ("swarm", "swarm")
    refused(running, "but for the swarm", MergeResult, task, role=role, ok=True, sha=SHA)
    refused(running, "but for the swarm", MergeResult, task, role=role, ok=False, text="A conflict")
    refused(running, "but for the swarm", FailedTry, task, role=role, text="No connection")
    refused(running, "but for the swarm", MainBroughtIn, built, role=role, ok=True, base=MAIN)
    running.hand(FailedTry, built, role="swarm", text="No connection")
    running.hand(MainBroughtIn, built, role="swarm", ok=True, base=MAIN, sha=SHA)
    running.hand(MergeResult, task, role="swarm", ok=True, sha=SHA, merged="m1")
    assert {(task, "merged"), (built, "built")} <= set(running.names())


@pytest.mark.parametrize("role", ["swarm", "ci_agent"])
def test_the_swarm_or_the_ci_agent_merges_an_epic(running: Running, role: str):
    world = World()
    epic = world.epic("release")
    running.save(world)
    assert [there.role for there in running.core.waiting()] == ["ci_agent"]
    refused(running, "but for the ci_agent or the swarm", MergeResult, epic, role=DEV, ok=True, sha=SHA, base=MAIN)
    running.hand(MergeResult, epic, role=role, ok=True, sha=SHA, base=MAIN)
    assert running.names() == [(epic, "merged")]


def test_a_review_belongs_to_its_reviewer(running: Running):
    task = a_task(running, "code_review")
    refused(running, "for the qa_lead", Review, task, role=QA, sha=SHA)
    refused(running, "for the coder", Review, task, role="coder", sha=SHA)
    needs_plan = Problem("wrong", "here", "so", needs_plan=True)
    refused(running, "only the QA lead", Review, task, role=DEV, sha=SHA, findings=(needs_plan,))
    refused(
        running,
        r"findings\[0\].place: is empty",
        Review,
        task,
        role=DEV,
        sha=SHA,
        findings=(Problem("wrong", "", "so"),),
    )
    refused(running, "can't be on ticket", Review, task, role=DEV, sha=SHA, findings=(Problem("w", "h", "s", 1),))
    running.hand(Review, task, role=DEV, sha=SHA)
    refused(running, "reviewed already", Review, task, role=DEV, sha=SHA)
    refused(running, "never has both", Ask, task, role=DEV, asked="owner", text="Is that right?")
    refused(running, "handed in already", FailedTry, task, role=DEV, text="Lost the connection")


def test_the_dev_lead_can_fail_at_a_new_plan_though_the_review_is_there(running: Running):
    task = a_task(running, "qa_review")
    running.hand(Review, task, role=QA, sha=SHA, findings=(Problem("wrong", "here", "so", needs_plan=True),))
    assert running.names() == [(task, "qa-findings-to-lead")]
    running.hand(FailedTry, task, role=DEV, text="Lost the connection")


def test_only_one_employee_works_on_a_ticket(running: Running):
    task = a_task(running)
    running.hand(TakeWork, task, role="coder", employee="Ada")
    refused(running, "working on task", TakeWork, task, role="coder", employee="Bob")
    running.run()
    refused(running, "somebody else", Commit, task, employee="Bob", sha=SHA, branch="b", tests={1: ("t",)})
    running.hand(Commit, task, employee="Ada", sha=SHA, branch="b", tests={1: ("t",)})
    running.hand(CheckResult, task, sha=SHA, ok=False)
    running.hand(TakeWork, task, role="coder", employee="Bob")  # any free coder can go on


def test_all_rules_without_a_test_and_all_unknown_ones_are_named(running: Running):
    world = World()
    task = world.task(world.story(world.epic(), "in_progress", rules=3), "in_progress", covers=(1, 2, 3))
    running.save(world)
    tests = {2: ("t",), 7: ("t",), 8: ("t",)}
    assert problems(running, Commit, task, sha=SHA, branch="b", tests=tests) == (
        f"the story of task {task} has no rules 7, 8",
        "no test is named for rules 1, 3",
    )


def test_a_task_is_only_taken_when_it_can_start(running: Running):
    world = World()
    story = world.story(world.epic())
    first, second = world.task(story), world.task(story)
    last = world.task(story, builds_on=[first])
    running.save(world)
    refused(running, "isn't merged yet", TakeWork, last, role="coder", employee="Ada")
    running.hand(TakeWork, first, role="coder", employee="Ada")
    refused(running, "taken just now", TakeWork, second, role="coder", employee="Bob")
    running.run()
    refused(running, "worktree", TakeWork, second, role="coder", employee="Bob")


def test_a_commit_names_a_test_for_every_rule_it_covers(running: Running):
    task = a_task(running, "in_progress")
    refused(running, "no test is named for rule 1", Commit, task, sha=SHA, branch="b")
    refused(running, "has no rule 2", Commit, task, sha=SHA, branch="b", tests={1: ("t",), 2: ("t",)})
    running.hand(Commit, task, sha=SHA, branch="b", tests={1: ("t",)})
    refused(running, "isn't the last commit", CheckResult, task, sha="c9", ok=True)
    running.hand(CheckResult, task, sha=SHA, ok=False)
    running.hand(Commit, task, sha="c2", branch="b")  # the test is there already
    running.hand(CheckResult, task, sha="c2", ok=True)
    assert running.names() == [(task, "built")]
    refused(running, "isn't the commit that passed check", Review, task, role=DEV, sha=SHA)
    running.hand(Review, task, role=DEV, sha="c2")


@pytest.mark.rule("R6.5-1", "R6.5-2")
def test_a_coder_can_ask_for_a_ci_run(running: Running):
    task = a_task(running, "in_progress")
    running.hand(Commit, task, sha=SHA, branch="b", tests={1: ("t",)}, requires_ci=True)
    running.hand(CheckResult, task, sha=SHA, ok=True)
    running.run()
    for role in (DEV, QA):
        running.hand(Review, task, role=role, sha=SHA)
        running.run()
    assert running.state(task) == "ci"
    running.hand(CiResult, task, ok=True, sha=SHA)
    assert running.names() == [(task, "ci-passed")]


def test_ChangedTestsAreShown_in_every_review(running: Running):
    task = a_task(running, "code_review")
    running.hand(Review, task, role=DEV, sha=SHA, changed_tests=("test_cart", "test_empty_cart"))
    running.run()
    running.hand(Review, task, role=QA, sha=SHA)  # one that says nothing about it says that there is none
    query = (
        "SELECT changed_tests FROM result WHERE ticket = ? AND kind = 'review' AND visit > 1 ORDER BY id DESC LIMIT 2"
    )
    assert [json.loads(tests) for (tests,) in running.all(query, task)] == [[], ["test_cart", "test_empty_cart"]]
    with pytest.raises(sqlite3.IntegrityError), running.store.transaction() as con:
        result(con, task, "review", role=QA, ok=1, sha=SHA, changed_tests=None)


def test_only_what_passed_is_merged(running: Running):
    task = a_task(running, "release")
    refused(running, "isn't the commit that passed", MergeResult, task, role="swarm", ok=True, sha="c9")
    world = World(first=10)
    epic = world.epic("release", approval="owner")
    running.save(world)
    refused(running, "passed CI on m1", MergeResult, epic, ok=True, sha=SHA, base="m2")
    refused(running, "isn't approved", MergeResult, epic, ok=True, sha=SHA, base=MAIN)


def test_in_ready_the_swarm_only_makes_the_branch(running: Running):
    world = World()
    epic = world.epic("ready")
    world.story(epic, "ready", rules=1)
    running.save(world)
    running.hand(RoomForEpic, epic)
    running.run()
    running.hand(TakeWork, epic, role="swarm", employee="swarm")
    refused(running, "for the product_manager", CheckedAgainstMain, epic, role="swarm", ok=True)
    refused(running, "for the product_manager", Ask, epic, role="swarm", asked="owner", text="Still?")
    running.hand(FailedTry, epic, role="swarm", text="No connection")
    running.run()
    running.hand(TakeWork, epic, role=PM, employee="Pia")
    running.hand(CheckedAgainstMain, epic, role=PM, ok=True)
    assert (epic, "started") in running.names()


def test_ci_needs_the_turn_and_lists_real_problems(running: Running):
    world = World()
    epic, waiting = world.epic("ci", turn=True), world.epic("ci")
    running.save(world)
    refused(running, "not the turn", CiResult, waiting, ok=True, sha=SHA, base=MAIN)
    refused(running, "not the turn", TakeWork, waiting, role="ci_agent", employee="Cy")
    refused(running, "have to be listed", CiResult, epic, ok=False, sha=SHA, base=MAIN)
    refused(running, "can't pass", CiResult, epic, ok=True, sha=SHA, base=MAIN, findings=(WRONG,))
    refused(running, "which version of main", CiResult, epic, ok=True, sha=SHA)
    running.hand(CiResult, epic, ok=False, sha=SHA, base=MAIN, findings=(WRONG,))
    # what it found is saved, so another run can't make it pass in the same visit
    refused(running, "failed already", CiResult, epic, ok=True, sha=SHA, base=MAIN)
    refused(running, "never has both", Ask, epic, role="ci_agent", asked=DEV, text="Is that real?")
    refused(running, "handed in already", FailedTry, epic, role="ci_agent", text="Lost the connection")
    assert running.names()[0] == (epic, "ci-failed")


def test_work_that_passed_ci_has_no_question_and_no_failed_try(running: Running):
    task = a_task(running, "ci", requires_ci=True)
    running.hand(CiResult, task, ok=True, sha=SHA)
    refused(running, "handed in already", Ask, task, role="ci_agent", asked=DEV, text="How?")
    refused(running, "handed in already", FailedTry, task, role="ci_agent", text="It crashed")


def test_an_epic_that_passed_on_an_older_main_is_worked_on_again(running: Running):
    world = World()
    epic = world.epic("ci", turn=True)
    world.task(world.story(epic, "done"), "done")
    running.save(world)
    running.hand(MainMoved, sha=MAIN)
    running.hand(CiResult, epic, ok=True, sha=SHA, base=MAIN)
    refused(running, "handed in already", Ask, epic, role="ci_agent", asked=DEV, text="How?")
    refused(running, "handed in already", FailedTry, epic, role="ci_agent", text="It crashed")
    running.hand(MainMoved, sha="m2")
    running.hand(FailedTry, epic, role="ci_agent", text="It crashed")
    running.hand(Ask, epic, role="ci_agent", asked=DEV, text="How?")
    assert running.names() == [(epic, "ask")]


@pytest.mark.rule("R4.4-2", "R7.1-1")
def test_main_comes_in_when_everything_is_built(running: Running):
    story = a_story(running)
    refused(running, f"story {story} isn't built", MainBroughtIn, story - 1, ok=True, base=MAIN)


def test_a_reply_comes_from_the_one_who_was_asked_or_from_you(running: Running):
    task = a_task(running, "blocked", came_from="in_progress")
    refused(running, "for the coder", Reply, task, role="coder", text="I think so")
    refused(running, "is blocked", Commit, task, sha=SHA, branch="b")
    running.hand(FailedTry, task, role=DEV, text="No connection")
    running.hand(Reply, task, role="owner", text="This one")
    assert running.names() == [(task, "answered")]
    refused(running, "doesn't wait for an answer", Reply, task, role=DEV, text="Or that one")


def test_the_dev_lead_changes_the_plan_with_the_reply(running: Running):
    world = World()
    story = world.story(world.epic(), rules=2)
    task = world.task(story, "qa_review")
    waiting = world.task(story, covers=[2])
    running.save(world)
    needs_plan = Problem("wrong", "here", "so", needs_plan=True)
    running.hand(Review, task, role=QA, sha=SHA, findings=(needs_plan,))
    assert running.names() == [(task, "qa-findings-to-lead")]
    old = running.facts(task).ticket
    assert old.came_from == "in_progress" and running.all("SELECT * FROM passed WHERE ticket = ?", task) == []
    plan = TaskPlan("Better", "In another way", covers=(1,))
    refused(running, "for the owner", Reply, task, role="owner", text="So", plan=plan)
    refused(running, "rule 1 any more", Reply, task, role=DEV, text="So", plan=TaskPlan("Better", "", covers=(2,)))
    on_waiting = TaskPlan("Better", "", covers=(1,), builds_on=(waiting,))
    refused(running, "isn't merged yet", Reply, task, role=DEV, text="So", plan=on_waiting)
    wrong = TaskPlan("Better", "", covers=(3,), fixes=(99,), builds_on=(waiting, 98), after=(0,))
    with pytest.raises(NotAllowed) as refusal:
        running.hand(Reply, task, role=DEV, text="So", plan=wrong)
    for said in (
        "no other tasks",
        "other findings",
        "has no rule 3",
        f"{waiting} isn't merged",
        "on 98",
        "covers rule 1",
    ):
        assert str(refusal.value).count(said) == 1
    running.hand(Reply, task, role=DEV, text="So", plan=plan)
    assert running.names() == [(task, "answered")]
    now = running.facts(task).ticket
    assert (now.state, now.version, now.covers) == ("in_progress", 2, {1}) and now.visit > old.visit


def test_approvals_only_count_where_they_are_asked_for(running: Running):
    world = World()
    chat, merge_request = world.epic("release", approval="owner"), world.epic("ci", approval="merge_request")
    running.save(world)
    refused(running, "doesn't wait for your approval", Approval, chat, text="Ok")
    refused(running, "isn't approved on its merge request", MrApprovals, chat, sha=SHA, needed=False)
    running.hand(MrApprovals, merge_request, sha=SHA)  # they can also come early
    running.run()  # the first epic asks you, and gives up its turn
    running.run()
    running.hand(CiResult, merge_request, ok=True, sha=SHA, base=MAIN)
    names = [(merge_request, name) for name in ("ci-passed", "needs-approval", "mr-approved")]
    assert running.names() == names


@pytest.mark.rule("R4.3-2")
def test_the_order_of_epics_can_change(running: Running):
    world = World()
    first, second, third = (world.epic("backlog") for _ in range(3))
    running.save(world)
    running.hand(Reorder, epics=(third, first))
    order = [epic for (epic,) in running.all("SELECT id FROM ticket ORDER BY priority")]
    assert order == [third, second, first]
    changed = running.hand(Reorder, role="owner", epics=(first, second))
    orders = running.all("SELECT id, role, old_order, new_order FROM reorder ORDER BY id")
    assert [tuple(row[1:]) for row in orders] == [
        ("product_manager", f"[{first}, {third}]", f"[{third}, {first}]"),
        ("owner", f"[{second}, {first}]", f"[{first}, {second}]"),
    ]
    assert orders[-1][0] == changed
    refused(running, "twice", Reorder, epics=(first, first))
    refused(running, "isn't an epic", Reorder, epics=(first, 99))
    assert problems(running, Reorder, epics=(first, 99, first, 98)) == (
        f"epic {first} is in the order twice",
        "ticket 99 isn't an epic",
        "ticket 98 isn't an epic",
    )


# ---- changes on the merge request -----------------------------------------------------------------------------------


def test_a_change_request_stays_open_until_it_is_settled(running: Running):
    world = World()
    epic = world.epic("release")
    world.finding(epic, [world.task(epic, "done")])
    running.save(world)

    def requests() -> list[str]:
        return [state for (state,) in running.all("SELECT state FROM change_request ORDER BY id")]

    running.hand(MrComment, epic, author="Eve", text="Handle empty carts")
    assert running.run() == [] and requests() == ["open"]  # it doesn't interrupt the merge
    running.hand(MergeResult, epic, ok=False, text="A required status is missing")
    running.script.says["mr-findings"] = False
    assert running.names() == [(epic, "main-moved")]
    assert requests() == ["no_change"]  # it was taken up in CI
    running.hand(MrComment, epic, author="Eve", text="No, really")
    running.script.says["mr-findings"] = True
    assert running.names() == [(epic, "mr-findings")]
    assert requests() == ["no_change", "finding"]
    (finding,) = running.facts(epic).findings
    assert "No, really" in finding.text
    assert running.one("SELECT finding FROM change_request WHERE state = 'finding'") == finding.id


def in_ci(running: Running, *, epics: int = 1, **values: Any) -> list[int]:
    """Epics in CI, each with a finished story. The first one has the turn."""
    world = World()
    there: list[int] = []
    for number in range(epics):
        there.append(world.epic("ci", turn=number == 0, **values))
        world.task(world.story(there[-1], "done"), "done")
    running.save(world)
    return there


def requests(running: Running) -> list[tuple[str, str]]:
    return running.all("SELECT author, state FROM change_request ORDER BY id")


@pytest.mark.rule("R7.4-7")
def test_a_review_that_requests_changes_asks_no_model(running: Running):
    (epic,) = in_ci(running)
    running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts")
    running.core.run_until_quiet()
    assert running.core.questions() == [] and running.all("SELECT * FROM llm_question") == []
    assert running.state(epic) == "in_progress"
    (finding,) = running.facts(epic).findings
    assert finding.ticket == epic and "Eve: Handle empty carts" in finding.text
    assert requests(running) == [("Eve", "finding")]


def test_an_open_comment_waits_until_the_change_is_made(running: Running):
    (epic,) = in_ci(running)
    running.hand(MrComment, epic, author="Ben", text="Why a queue?")
    running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts")
    assert running.names() == [(epic, "mr-changes-requested")] and running.script.asked == []
    assert requests(running) == [("Ben", "open"), ("Eve", "finding")]


def test_an_empty_review_gives_up_the_turn(running: Running):
    first, second = in_ci(running, epics=2)
    running.hand(MrChangesRequested, first, author="Eve", text="")
    assert running.names() == [(first, "needs-explanation")]
    assert running.one("SELECT id FROM ticket WHERE turn = 1") == second
    question = running.facts(first).question
    assert question is not None and question.asked == "colleagues" and "Eve" in (question.text or "")
    refused(running, "isn't passed on", PassOn, first, role="colleagues", to=DEV, text="You know it")


def test_a_comment_answers_an_empty_review(running: Running):
    (epic,) = in_ci(running)
    running.hand(MrChangesRequested, epic, author="Eve", text="")
    running.run()
    running.script.says["mr-findings-while-waiting"] = False
    running.hand(MrComment, epic, author="Eve", text="Give me a minute")
    assert running.names() == [] and requests(running) == [("Eve", "open"), ("Eve", "no_change")]
    running.script.says["mr-findings-while-waiting"] = True
    running.hand(MrComment, epic, author="Ben", text="She means the empty cart")
    assert running.names() == [(epic, "mr-findings-while-waiting")]
    assert requests(running) == [("Eve", "finding"), ("Eve", "no_change"), ("Ben", "finding")]
    assert len(running.facts(epic).findings) == 1


def test_a_comment_of_somebody_else_doesnt_explain_a_review_that_nobody_waits_for(running: Running):
    (epic,) = in_ci(running)
    for author in ("Eve", "Ben"):
        running.hand(MrChangesRequested, epic, author=author, text="")
    running.hand(MrComment, epic, author="Ben", text="Handle empty carts")
    assert running.names() == [(epic, "mr-findings")]
    assert requests(running) == [("Eve", "open"), ("Ben", "finding"), ("Ben", "finding")]


def test_a_later_review_takes_the_place_of_an_empty_one(running: Running):
    (epic,) = in_ci(running)
    running.hand(MrChangesRequested, epic, author="Eve", text="")
    running.run()
    running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts")
    assert running.names() == [(epic, "mr-changes-requested-while-waiting")]
    assert requests(running) == [("Eve", "finding"), ("Eve", "finding")]


def test_a_review_that_requests_changes_doesnt_interrupt_the_merge(running: Running):
    world = World()
    epic = world.epic("release")
    running.save(world)
    running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts")
    assert running.names() == []
    running.hand(MergeResult, epic, ok=False, text="Eve requests changes")
    assert running.names() == [(epic, "main-moved"), (epic, "mr-changes-requested")]


def test_what_was_withdrawn_no_longer_counts(running: Running):
    (epic,) = in_ci(running)
    running.hand(MrReviewWithdrawn, epic, author="Eve")  # there was none
    running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts")
    running.hand(MrReviewWithdrawn, epic, author="Eve")
    assert running.names() == [] and requests(running) == [("Eve", "withdrawn")]
    refused(running, "is no story|isn't an epic", MrChangesRequested, epic + 1, author="Eve", text="So")


@pytest.mark.rule("R7.4-4")
def test_github_needs_approvals_although_the_setting_is_none(running: Running):
    (epic,) = in_ci(running)
    running.hand(MrApprovals, epic, sha=SHA, ok=False, needed=True)
    running.hand(CiResult, epic, ok=True, sha=SHA, base=MAIN)
    assert running.names() == [(epic, "ci-passed"), (epic, "needs-approval")]
    assert running.facts(epic).ticket.approval == "merge_request"
    running.hand(MrApprovals, epic, sha=SHA)
    assert running.names() == [(epic, "mr-approved")]


def test_approvals_that_nobody_needs_change_nothing(running: Running):
    (epic,) = in_ci(running)
    running.hand(MrApprovals, epic, sha=SHA, needed=False)
    running.hand(CiResult, epic, ok=True, sha=SHA, base=MAIN)
    assert running.names() == [(epic, "ci-passed")]
    assert running.facts(epic).ticket.approval == "none"


def test_an_approval_that_is_needed_later_counts_wherever_the_epic_is(running: Running):
    story = a_story(running)
    epic = story - 1
    running.hand(MrApprovals, epic, sha=SHA, ok=False)
    assert running.facts(epic).ticket.approval == "merge_request"
    refused(running, "no merge request that can be approved", MrApprovals, epic, sha=SHA)


@pytest.mark.rule("R7.4-4")
def test_github_needs_approvals_while_the_epic_waits_for_yours(running: Running):
    """You aren't asked any more, and what you say from then on settles nothing."""
    world = World()
    epic = world.epic("release", approval="owner")
    running.save(world)
    running.run()
    asked = running.facts(epic).ticket
    assert running.core.told() != []
    running.hand(MrApprovals, epic, sha=SHA, ok=False)
    assert running.names() == []
    facts = running.facts(epic)
    assert (facts.ticket.approval, facts.ticket.state, facts.ticket.visit) == ("merge_request", "blocked", asked.visit)
    assert facts.question is not None and (facts.question.id, facts.question.asked) == (asked.question, "colleagues")
    (waits,) = running.core.waiting()
    assert "from the colleagues" in waits.reason and running.core.told() == []
    refused(running, "doesn't wait for your approval", Approval, epic, text="Ok")
    running.hand(MrApprovals, epic, sha=SHA)
    assert running.names() == [(epic, "mr-approved")]
    running.hand(CiResult, epic, ok=True, sha=SHA, base=MAIN)
    assert running.names() == [(epic, "ci-passed")]  # and nobody is asked again


def test_what_you_said_before_github_needed_approvals_is_no_longer_decided(running: Running):
    world = World()
    epic = world.epic("release", approval="owner")
    running.save(world)
    running.run()
    running.hand(Approval, epic, text="Ok")
    running.core.run_until_quiet()
    assert [asked.transitions for asked in running.core.questions()] == [("approved", "changes-wanted")]
    running.hand(MrApprovals, epic, sha=SHA, ok=False)
    running.run()
    assert running.core.questions() == [] and running.state(epic) == "blocked"


@pytest.mark.rule("R7.4-4")
@pytest.mark.parametrize("state", ["ci", "release"])
def test_github_needs_approvals_after_you_have_approved(running: Running, state: str):
    world = World()
    epic = world.epic(state, approval="owner", approved=True)
    running.save(world)
    running.hand(MrApprovals, epic, sha=SHA, ok=False)
    facts = running.facts(epic)
    assert facts.ticket.approval == "merge_request" and "approval" not in facts.passed
    if state == "ci":
        running.run()
        running.hand(CiResult, epic, ok=True, sha=SHA, base=MAIN)
    assert running.names()[-1] == (epic, "needs-approval")
    question = running.facts(epic).question
    assert question is not None and question.asked == "colleagues"
    running.hand(MrApprovals, epic, sha=SHA)
    assert running.names() == [(epic, "mr-approved")]


@pytest.mark.parametrize("approval", ["none", "owner"])
def test_it_is_kept_what_the_project_asked_for_before(running: Running, approval: str):
    world = World()
    epic = world.epic("ci", approval=approval)
    running.save(world)
    running.hand(MrApprovals, epic, sha=SHA, ok=False)
    running.hand(MrApprovals, epic, sha=SHA)
    assert running.one("SELECT instead_of FROM approval_needed") == approval


@pytest.mark.parametrize("approval", ["none", "owner"])
@pytest.mark.parametrize("merged", [True, False])
def test_an_approval_that_is_needed_during_a_merge_counts_after_it(running: Running, merged: bool, approval: str):
    world = World()
    epic = world.epic("release", approval=approval, approved=approval == "owner")
    running.save(world)
    running.hand(TakeWork, epic, role="swarm", employee="swarm")
    running.hand(MrApprovals, epic, sha=SHA, ok=False)
    assert running.names() == []
    if merged:  # it had begun before anybody needed one
        running.hand(MergeResult, epic, ok=True, sha=SHA, base=MAIN)
        assert running.names() == [(epic, "merged")]
        return
    running.hand(MergeResult, epic, ok=False, text="An approval is missing")
    running.run()
    running.hand(CiResult, epic, ok=True, sha=SHA, base=MAIN)
    assert running.names() == [(epic, "ci-passed"), (epic, "needs-approval")]


# ---- what somebody else does to the merge request -------------------------------------------------------------------

PUSHED: dict[str, Any] = {"what": "commits", "by": "Ben", "commit": "b1", "commits": ("Fix the button", "Fix a typo")}
CLOSED: dict[str, Any] = {"what": "closed", "by": "Ben", "commit": None, "commits": ()}


def said(running: Running, text: str) -> str:
    """The only thing you're told that has this in it."""
    (there,) = [one.text for one in running.core.told() if text in one.text]
    return there


@pytest.mark.rule("R4.8-1", "R9.1-2")
def test_merged_by_hand_cancels_what_is_open(running: Running):
    world = World()
    epic = world.epic()
    done, open_ = world.story(epic, "done"), world.story(epic)
    world.task(done, "done")
    merging, ready = world.task(open_, "release"), world.task(open_)
    running.save(world)
    running.hand(MrMergedByHand, epic, by="Ben", commit="m9", passed_ci=False)
    assert running.names() == []  # the merge of the task is finished first
    refused(running, "somebody else merged", TakeWork, ready, role="coder", employee="Ada")
    running.hand(MergeResult, merging, role="swarm", ok=True, sha=SHA, merged="m1")
    assert running.names() == [(merging, "merged"), (epic, "merged-by-hand")]
    assert [running.state(ticket) for ticket in (epic, done, open_, merging, ready)] == [
        *("done", "done", "cancelled", "done", "cancelled")
    ]
    told = said(running, "is merged into main")
    assert "Ben" in told and "hadn't passed CI" in told
    assert f"story #{open_}" in told and f"task #{ready}" in told
    assert f"story {done}" not in told and f"task {merging}" not in told
    refused(running, "is done", MrMergedByHand, epic, by="Ben", commit="m9", passed_ci=False)
    refused(running, "is done", MrInterfered, epic, **PUSHED)


def test_what_was_merged_by_hand_and_had_passed_ci_says_so(running: Running):
    world = World()
    epic = world.epic("release")
    running.save(world)
    running.hand(MrMergedByHand, epic, by="Ben", commit="m9", passed_ci=True)
    assert running.names() == [(epic, "merged-by-hand")]
    told = said(running, "is merged into main")
    assert "It had passed CI" in told and "cancelled" not in told


def test_only_an_epic_that_has_started_can_be_interfered_with(running: Running):
    epic = an_epic_to_plan(running)
    refused(running, "hasn't started", MrInterfered, epic, **PUSHED)


def an_epic_to_plan(running: Running) -> int:
    world = World()
    epic = world.epic("ready")
    world.story(epic, "ready")
    running.save(world)
    return epic


@pytest.mark.rule("R9.1-7")
def test_you_are_asked_what_should_happen_with_commits(running: Running):
    first, second = in_ci(running, epics=2)
    running.hand(MrInterfered, first, **PUSHED)
    assert running.names() == [(first, "interfered")]
    assert running.one("SELECT id FROM ticket WHERE turn = 1") == second
    told = said(running, "Ben")
    assert "2 commits" in told and "Fix the button" in told and "Fix a typo" in told
    refused(running, "isn't passed on", PassOn, first, role="owner", to=DEV, text="You know it")


def test_you_are_asked_whether_a_closed_merge_request_is_opened_again(running: Running):
    (epic,) = in_ci(running)
    running.hand(MrInterfered, epic, **CLOSED)
    running.run()
    told = said(running, "Ben closed its merge request")
    assert "open" in told and "cancel" in told


@pytest.mark.rule("R9.1-7")
def test_import_goes_through_all_reviews(running: Running):
    (epic,) = in_ci(running, approval="merge_request", approved=True)
    running.hand(MrApprovals, epic, sha=SHA)
    running.hand(MrInterfered, epic, **PUSHED)
    running.run()
    running.hand(Reply, epic, role="owner", text="Keep them")
    assert running.names() == [(epic, "import-wanted")]
    facts = running.facts(epic)
    assert facts.passed == {} and facts.on_merge_request is None
    running.hand(MainBroughtIn, epic, ok=True, base=MAIN, sha="c2")
    for role in (PM, DEV, QA):
        running.run()
        running.hand(Review, epic, role=role, sha="c2")
    running.run()
    running.hand(CiResult, epic, ok=True, sha="c2", base=MAIN)
    assert running.names() == [(epic, "ci-passed"), (epic, "needs-approval")]


@pytest.mark.rule("R9.1-7")
def test_drop_only_covers_what_you_were_told_about(running: Running):
    (epic,) = in_ci(running)
    running.script.says["import-wanted"] = False
    running.hand(MrInterfered, epic, **PUSHED)
    running.run()
    running.hand(Reply, epic, role="owner", text="Throw them away")
    running.hand(MrInterfered, epic, **PUSHED | {"commit": "b2", "commits": ("Another one",)})
    assert running.names() == [(epic, "interfered")]  # before a model has read your answer
    assert "Another one" in said(running, "Ben")
    running.hand(Reply, epic, role="owner", text="That one too")
    assert running.names() == [(epic, "drop-wanted")]
    running.hand(MrInterfered, epic, **PUSHED | {"commit": "b3", "commits": ("And one more",)})
    assert running.names() == [(epic, "interfered")]  # and after the epic has gone on
    assert "And one more" in said(running, "Ben")


def test_drop_keeps_an_approval_that_counts(running: Running):
    world = World()
    epic = world.epic("release", approval="owner", approved=True)
    running.save(world)
    running.script.says["import-wanted"] = False
    running.hand(MrInterfered, epic, **PUSHED)
    running.run()
    running.hand(Reply, epic, role="owner", text="Throw them away")
    assert running.names() == [(epic, "drop-wanted")]
    running.hand(CiResult, epic, ok=True, sha=SHA, base=MAIN)
    assert running.names() == [(epic, "ci-passed")]
    assert running.state(epic) == "release"


def test_a_review_of_before_somebody_interfered_is_done_again(running: Running):
    world = World()
    epic = world.epic("code_review")
    world.task(world.story(epic, "done"), "done")
    running.save(world)
    running.script.says["import-wanted"] = False
    running.hand(Review, epic, role=DEV, sha=SHA, findings=(WRONG,))
    running.hand(MrInterfered, epic, **PUSHED)
    assert running.names() == [(epic, "interfered")]
    running.hand(Reply, epic, role="owner", text="Throw them away")
    assert running.names() == [(epic, "drop-wanted")]
    assert running.facts(epic).findings == ()
    running.hand(Review, epic, role=DEV, sha=SHA)
    assert running.names() == [(epic, "code-approved")]


def test_commits_on_a_merge_request_that_is_closed_too(running: Running):
    (epic,) = in_ci(running)
    running.hand(MrInterfered, epic, **PUSHED)
    running.hand(MrInterfered, epic, **CLOSED)
    assert running.names() == [(epic, "interfered")]
    told = said(running, "2 commits")
    assert "closed" in told
    choice = running.choice(epic)
    assert choice.asked["reopen-wanted"].reason != choice.asked["import-wanted"].reason


@pytest.mark.rule("R7.4-2")
def test_main_moved_in_the_moment_of_the_merge(running: Running):
    world = World()
    epic = world.epic("release")
    task = world.task(world.story(world.epic()), "release")
    running.save(world)
    refused(running, "passed CI on", MergeResult, epic, ok=True, sha=SHA, base="m2")
    refused(running, "isn't the commit", MergeResult, epic, ok=True, sha="c9", base="m2", other_main=True)
    refused(running, "only an epic", MergeResult, task, role="swarm", ok=True, sha=SHA, merged="x", other_main=True)
    refused(running, "only a merge that worked", MergeResult, epic, ok=False, other_main=True, text="it moved")
    running.hand(MergeResult, epic, ok=True, sha=SHA, base="m2", main="m3", other_main=True)
    assert running.names() == [(epic, "merged")]
    assert running.core.main() == "m3"
    assert "isn't exactly what was tested" in said(running, "is merged into main")


# ---- repositories ----------------------------------------------------------------------------------------------------


@pytest.fixture
def several(tmp_path: Path) -> Generator[Running]:
    """A project with more than one repository."""
    with opened(tmp_path / "several.db", repositories=("api", "web")) as running:
        yield running


@pytest.mark.rule("R4.1-6")
def test_a_task_without_a_repository(several: Running):
    story = a_story(several)
    refused(
        several,
        "Do it has to say in which repository it works: api, web",
        Plan,
        story,
        tasks=(TaskPlan("Do it", "", (1,)),),
    )
    elsewhere = TaskPlan("Do it", "", (1,), repository="docs")
    refused(several, "which is no repository of the project. It has api, web", Plan, story, tasks=(elsewhere,))
    several.hand(Plan, story, tasks=(TaskPlan("Do it", "", (1,), repository="web"),))
    assert several.all("SELECT kind, repository FROM task_place") == [("work", "web")]


def test_a_task_of_a_project_with_one_repository_needs_not_name_it(running: Running):
    story = a_story(running)
    running.hand(Plan, story, tasks=(TaskPlan("Do it", "", (1,)),))
    assert running.all("SELECT * FROM task_place") == []


@pytest.mark.rule("R4.1-6")
def test_a_story_with_a_repository():
    """The product manager has no words for it, and `test_constraints.py` shows that the database refuses it."""
    story = {"title": "S", "text": "", "rules": {"1": "R"}, "repository": "api"}
    with pytest.raises(forms.Incomplete) as error:
        forms.epic(json.dumps({"title": "E", "text": "", "stories": [story], "repository": "api"}))
    assert [problem.partition(",")[0] for problem in error.value.problems] == [
        "repository: there is no such key",
        "stories[0].repository: there is no such key",
    ]


@pytest.mark.parametrize("kind", ["merge", "wait", "change"])
def test_a_story_has_no_task_for_the_release(several: Running, kind: str):
    story = a_story(several)
    task: Any = TaskPlan("Do it", "Text", (1,), repository="" if kind == "wait" else "web", kind=kind)  # pyright: ignore[reportArgumentType]
    refused(several, f"a {kind} belongs to the epic", Plan, story, tasks=(task,))


def test_a_comment_is_sorted(running: Running):
    world = World()
    epic = world.epic("ci")
    running.save(world)
    running.hand(MrComment, epic, author="Eve", text="Use another database")
    comment = running.one("SELECT id FROM change_request")
    running.hand(Sorted, epic, comment=comment, size="large")
    assert running.one("SELECT size FROM change_request") == "large"
    refused(running, "there is no comment 99", Sorted, epic, comment=99, size="small")
