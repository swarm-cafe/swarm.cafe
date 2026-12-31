"""An epic that changes several repositories: nothing is merged before all is ready, then one after the other."""

from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.chat.chat import Post
from swarm_cafe.chat.reading import Place
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.core.handin import NotAllowed
from swarm_cafe.core.inputs import (
    Approval,
    Ask,
    Cancel,
    CheckedAgainstMain,
    CheckResult,
    CiResult,
    Commit,
    FailedTry,
    LlmAnswer,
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
    ReadyFromImport,
    ReplaceTask,
    Reply,
    RepositoryMerged,
    Review,
    RoomForEpic,
    StoryText,
    TakeWork,
    TaskPlan,
    WaitOver,
    WriteEpic,
)
from swarm_cafe.store import facts
from swarm_cafe.workflow.shared import has_to_act
from swarm_cafe.workflow.types import CI_AGENT
from tests.support.running import Running, opened
from tests.support.world import DEV, MAIN, PM, QA, SHA, World, event, insert

REPOSITORIES = ("api", "web", "app", "gates")
WRONG = Problem("wrong", "here", "so")


@pytest.fixture
def running(request: pytest.FixtureRequest, tmp_path: Path) -> Generator[Running]:
    refusals = request.node.get_closest_marker("refusals") is not None
    with opened(tmp_path / "swarm.db", refusals=refusals, repositories=REPOSITORIES) as running:
        yield running


def an_epic(running: Running, *repositories: str, state: str = "ci", **values: Any) -> int:
    """One that changes these repositories, in a task each."""
    world = World()
    epic = add(world, *repositories, state=state, **values)
    running.save(world)
    running.hand(MainMoved, sha=MAIN)
    return epic


def add(world: World, *repositories: str, state: str = "ci", **values: Any) -> int:
    epic = world.epic(state, **values)
    story = world.story(epic, "done")
    for repository in repositories:
        world.task(story, "done", repository=repository)
    return epic


def suite_passes(running: Running, epic: int, base: str = MAIN, **values: Any) -> None:
    running.hand(CiResult, epic, ok=True, sha=SHA, base=base, **values)


def released(running: Running, *repositories: str, **values: Any) -> int:
    """It has come into Release just now, so nothing is merged yet."""
    epic = an_epic(running, *repositories, turn=True, **values)
    suite_passes(running, epic)
    running.run()
    assert running.state(epic) == "release"
    return epic


def merge(running: Running, epic: int, repository: str, **values: Any) -> None:
    """The version of main afterwards is another one."""
    running.hand(RepositoryMerged, epic, **{"repository": repository, "sha": f"{repository}-merged"} | values)
    running.run()


def tasks(running: Running, epic: int) -> list[tuple[str, str | None, str]]:
    """The release tasks, each with what it is, where it works, and its state."""
    query = "SELECT kind, repository, state FROM release_task WHERE epic = ? AND state <> 'cancelled' ORDER BY id"
    return running.all(query, epic)


def task(running: Running, epic: int, kind: str, *, at: int = -1) -> int:
    query = "SELECT id FROM release_task WHERE epic = ? AND kind = ? AND state <> 'cancelled' ORDER BY id"
    return running.all(query, epic, kind)[at][0]


def turn(running: Running) -> int | None:
    rows = running.all("SELECT id FROM ticket WHERE turn = 1")
    return rows[0][0] if rows else None


def plan(running: Running, epic: int, *tasks: TaskPlan) -> None:
    running.hand(Plan, epic, tasks=tasks)


def step(title: str, kind: str, repository: str = "", *after: int, **values: Any) -> TaskPlan:
    return TaskPlan(title, "Text", after=after, kind=kind, repository=repository, **values)  # pyright: ignore[reportArgumentType]


PUBLISHED = (
    step("Merge api", "merge", "api"),
    step("Published", "wait", "", 0, command="curl registry"),
    step("Raise the version", "change", "web", 1),
    step("Merge web", "merge", "web", 2),
)


def planned(running: Running, *steps: TaskPlan, approval: str = "none") -> int:
    """An epic in Release, whose dev lead planned these steps."""
    epic = an_epic(running, "api", "web", state="code_review", approval=approval)
    plan(running, epic, *steps)
    for role in (DEV, QA):
        running.hand(Review, epic, role=role, sha=SHA)
        running.run()
    suite_passes(running, epic)
    running.run()
    return epic


def build(running: Running, task: int) -> None:
    """A coder takes it, and it goes through all reviews into the epic's branch."""
    running.hand(TakeWork, task, role="coder", employee="Ada")
    running.run()
    running.hand(Commit, task, sha=f"c-{task}", branch=f"task-{task}")
    running.hand(CheckResult, task, ok=True, sha=f"c-{task}")
    running.run()
    for role in (DEV, QA):
        running.hand(Review, task, role=role, sha=f"c-{task}")
        running.run()
    running.hand(MergeResult, task, ok=True, sha=f"c-{task}", merged=SHA, role="swarm")
    running.run()


# ---- the plan -------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R7.4-11")
def test_the_order(running: Running):
    """That of the project while nobody has said what they need, with the gates right after the first one."""
    epic = released(running, "app", "gates", "web", "api")
    ready = "ready"
    assert tasks(running, epic) == [
        ("merge", "api", ready),
        ("merge", "gates", ready),
        ("merge", "web", ready),
        ("merge", "app", ready),
    ]
    with pytest.raises(NotAllowed, match="comes first"):
        merge(running, epic, "web")
    for repository in ("api", "gates", "web", "app"):
        assert running.state(epic) == "release"
        merge(running, epic, repository)
    assert running.state(epic) == "done"


def orders(running: Running, epic: int) -> list[str | None]:
    return [repository for _, repository, _ in tasks(running, epic)]


@pytest.mark.rule("R7.4-11")
def test_those_that_others_need_are_merged_first(tmp_path: Path):
    """However they were given."""
    needs = {"app": ["web"], "web": ["api"], "api": []}
    with opened(tmp_path / "swarm.db", repositories=("app", "web", "api", "gates"), needs=needs) as running:
        epic = released(running, "app", "gates", "web", "api")
        assert running.core.merges(epic).on_their_own == ("api",)
        assert orders(running, epic) == ["api", "gates", "web", "app"]
        with pytest.raises(NotAllowed, match="comes first"):
            merge(running, epic, "app")
        for repository in ("api", "gates", "web", "app"):
            merge(running, epic, repository)
        assert running.state(epic) == "done"


def test_a_need_by_way_of_a_repository_that_does_not_change(tmp_path: Path):
    needs = {"app": ["web"], "web": ["api"], "api": []}
    with opened(tmp_path / "swarm.db", repositories=("app", "web", "api"), needs=needs) as running:
        epic = released(running, "app", "api")
        assert orders(running, epic) == ["api", "app"]
        assert running.core.merges(epic).on_their_own == ("api",)


def test_a_task_that_names_no_repository_works_in_the_first_that_was_given(tmp_path: Path):
    """Not in the one that is merged first."""
    needs = {"web": ["api"], "api": []}
    with opened(tmp_path / "swarm.db", repositories=("web", "api"), needs=needs) as running:
        world = World()
        epic = world.epic("ci")
        world.task(world.story(epic, "done"), "done")
        running.save(world)
        assert running.core.merges(epic).left == ("web",)


@pytest.mark.rule("R7.4-11")
def test_each_that_needs_no_other_one_is_tested_before_the_first_merge(tmp_path: Path):
    """Before the merges are planned, and after that too, when the epic is back in CI."""
    needs = {"app": ["api"], "web": [], "api": []}
    with opened(tmp_path / "swarm.db", repositories=("app", "web", "api"), needs=needs) as running:
        epic = an_epic(running, "app", "web", "api", turn=True)
        assert running.core.merges(epic).on_their_own == ("web", "api")
        suite_passes(running, epic)
        running.run()
        assert orders(running, epic) == ["web", "api", "app"]
        assert running.core.merges(epic).on_their_own == ("web", "api")
        merge(running, epic, "web")
        merge(running, epic, "api")
        assert running.core.merges(epic).on_their_own == ("app",)


@pytest.mark.rule("R7.4-11")
def test_the_dev_leads_plan_goes_before_what_they_need(tmp_path: Path):
    with opened(tmp_path / "swarm.db", repositories=("web", "api"), needs={"web": ["api"], "api": []}) as running:
        epic = planned(running, step("Web", "merge", "web"), step("Api", "merge", "api", 0))
        assert running.core.merges(epic).on_their_own == ("web",)
        with pytest.raises(NotAllowed, match="comes first"):
            merge(running, epic, "api")
        merge(running, epic, "web")
        merge(running, epic, "api")
        assert running.state(epic) == "done"


def test_only_the_first_is_on_its_own_while_nobody_has_said_what_they_need(running: Running):
    epic = an_epic(running, "web", "api", turn=True)
    assert running.core.merges(epic).on_their_own == ("api",)
    suite_passes(running, epic)
    running.run()
    assert running.core.merges(epic).on_their_own == ("api",)


@pytest.mark.rule("R4.4-5")
def test_an_epic_is_done_with_its_last_repository(running: Running):
    epic = released(running, "api", "web")
    merge(running, epic, "api")
    assert (running.state(epic), turn(running)) == ("release", epic)
    merge(running, epic, "web")
    assert (running.state(epic), turn(running)) == ("done", None)


def test_an_epic_with_one_repository_is_merged_as_a_whole(running: Running):
    epic = released(running, "web")
    assert tasks(running, epic) == []
    running.hand(MergeResult, epic, ok=True, sha=SHA, base=MAIN)
    running.run()
    assert running.state(epic) == "done"
    assert running.all("SELECT epic, repository, by_hand FROM repository_merged") == [(epic, "web", 0)]


def test_an_epic_with_several_is_not_merged_as_a_whole(running: Running):
    epic = released(running, "api", "web")
    with pytest.raises(NotAllowed, match="one repository after the other"):
        running.hand(MergeResult, epic, ok=True, sha=SHA, base=MAIN)


@pytest.mark.rule("R4.1-2", "R7.4-12")
def test_what_happens_between_two_merges_is_a_task_of_the_epic(running: Running):
    epic = planned(running, *PUBLISHED)
    assert running.all("SELECT DISTINCT parent FROM ticket JOIN release_task USING (id)") == [(epic,)]
    merge(running, epic, "api")
    running.hand(WaitOver, task(running, epic, "wait"))
    running.run()
    build(running, task(running, epic, "change"))
    suite_passes(running, epic, "api-merged")
    running.run()
    merge(running, epic, "web")
    assert running.state(epic) == "done"
    assert {state for _, _, state in tasks(running, epic)} == {"done"}


@pytest.mark.rule("R4.4-2")
def test_release_tasks_wait_for_the_release(running: Running):
    epic = an_epic(running, "api", "web", state="code_review")
    plan(running, epic, *PUBLISHED)
    running.hand(Review, epic, role=DEV, sha=SHA, findings=(WRONG,))
    running.run()
    assert running.state(epic) == "in_progress"  # and they are still there
    assert {state for _, _, state in tasks(running, epic)} == {"ready"}
    with pytest.raises(NotAllowed, match="has to be merged first|isn't merged yet"):
        running.hand(TakeWork, task(running, epic, "change"), role="coder", employee="Ada")
    with pytest.raises(NotAllowed, match="isn't in Release"):
        running.hand(WaitOver, task(running, epic, "wait"))
    with pytest.raises(NotAllowed, match="no coder works on"):
        running.hand(TakeWork, task(running, epic, "merge", at=0), role="coder", employee="Ada")


def test_a_new_plan_takes_the_place_of_the_old_one(running: Running):
    epic = an_epic(running, "api", "web", state="code_review")
    plan(running, epic, *PUBLISHED)
    plan(running, epic, step("Web", "merge", "web"), step("Api", "merge", "api", 0))
    assert tasks(running, epic) == [("merge", "web", "ready"), ("merge", "api", "ready")]
    running.hand(Review, epic, role=DEV, sha=SHA)  # the review went on meanwhile
    running.run()
    assert running.state(epic) == "qa_review"


def test_a_new_plan_without_a_repository_that_only_the_old_one_changed(running: Running):
    epic = an_epic(running, "api", state="code_review")
    plan(running, epic, *PUBLISHED)
    with pytest.raises(NotAllowed, match="doesn't change web"):
        plan(running, epic, step("Api", "merge", "api"), step("Web", "merge", "web", 0))
    plan(running, epic, step("Api", "merge", "api"))
    assert tasks(running, epic) == [("merge", "api", "ready")]


@pytest.mark.parametrize(
    ("steps", "why"),
    [
        ([step("Api", "merge", "api")], "no task merges web"),
        ([step("Api", "merge", "api"), step("Web", "merge", "web", 0), step("Again", "merge", "web", 1)], "twice"),
        ([step("A", "merge", "api"), step("W", "merge", "web", 0), step("P", "merge", "app", 1)], "doesn't change app"),
        ([step("A", "merge", "api"), step("W", "merge", "web", 0), step("Do", "work", "web", 1)], "during the release"),
        ([step("Do", "change", "api"), step("A", "merge", "api", 0), step("W", "merge", "web", 1)], "into a story"),
        ([step("A", "merge", "api"), step("W", "merge", "web", 0), step("Do", "change", "web", 1)], "come after Do"),
        ([step("A", "merge", "api"), step("W", "merge", "web", 0), step("Wait", "wait", "web", 1)], "no repository"),
        ([step("A", "merge", "api", command="true"), step("W", "merge", "web", 0)], "only a wait has a command"),
        ([step("A", "merge"), step("W", "merge", "web", 0)], "has to say in which repository"),
    ],
)
def test_a_release_that_can_not_work_is_refused(running: Running, steps: list[TaskPlan], why: str):
    epic = an_epic(running, "api", "web", state="code_review")
    with pytest.raises(NotAllowed, match=why):
        plan(running, epic, *steps)
    assert tasks(running, epic) == []


def test_the_gates_are_merged_right_after_the_first_repository(running: Running):
    epic = an_epic(running, "api", "web", "gates", state="code_review")
    api, web, gates = step("A", "merge", "api"), step("W", "merge", "web", 0), step("G", "merge", "gates", 1)
    with pytest.raises(NotAllowed, match="right after the first"):
        plan(running, epic, api, web, gates)
    plan(running, epic, api, step("G", "merge", "gates", 0), step("W", "merge", "web", 1))


def test_gates_that_change_after_the_plan_come_right_after_the_first(running: Running):
    """The dev lead planned the release, and then a follow-up changed the gates. The plan itself stays as it is."""
    epic = an_epic(running, "api", "web", "app", state="code_review")
    steps = step("W", "merge", "web"), step("App", "merge", "app", 0), step("Api", "merge", "api", 1)
    plan(running, epic, *steps)
    first, second = (task(running, epic, "merge", at=at) for at in (0, 1))
    for role in (DEV, QA):
        running.hand(Review, epic, role=role, sha=SHA)
        running.run()
    suite_passes(running, epic)
    running.run()
    changes_one_more(running, epic, "gates")
    gates = task(running, epic, "merge")
    assert tasks(running, epic)[-1] == ("merge", "gates", "ready")
    with pytest.raises(NotAllowed, match=f"task {first} comes first"):
        merge(running, epic, "gates")
    merge(running, epic, "web")
    with pytest.raises(NotAllowed, match=f"task {gates} comes first"):
        merge(running, epic, "app")
    assert [has_to_act(running.facts(at)) for at in (gates, second)] == ["swarm", None]
    for repository in ("gates", "app", "api"):
        merge(running, epic, repository)
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-14")
def test_gates_that_change_half_way_come_before_the_rest(running: Running):
    epic = released(running, "api", "web", "app")
    merge(running, epic, "api")
    running.hand(MrChangesRequested, epic, author="Eve", text="Test empty carts", repository="gates")
    running.run()
    build(running, task(running, epic, "change"))
    suite_passes(running, epic, "api-merged")
    running.run()
    gates = running.one("SELECT id FROM release_task WHERE repository = 'gates' AND kind = 'merge'")
    with pytest.raises(NotAllowed, match=f"task {gates} comes first"):
        merge(running, epic, "web")
    for repository in ("gates", "web", "app"):
        merge(running, epic, repository)
    assert running.state(epic) == "done"


def changes_one_more(running: Running, epic: int, repository: str) -> None:
    """Before its first merge, the epic goes back for something in another repository, and into Release again."""
    running.hand(MainMoved, sha="m2")
    running.run()
    running.hand(MrChangesRequested, epic, author="Eve", text="That too", repository=repository)
    running.run()
    assert running.state(epic) == "in_progress"
    finding = running.one("SELECT id FROM open_finding WHERE ticket = ?", epic)
    running.hand(Plan, epic, tasks=(TaskPlan("That too", "Text", fixes=(finding,), repository=repository),))
    build(running, running.one("SELECT max(id) FROM ticket"))
    running.hand(MainBroughtIn, epic, ok=True, base="m2", sha=SHA)
    running.run()
    for role in (PM, DEV, QA):
        running.hand(Review, epic, role=role, sha=SHA)
        running.run()
    suite_passes(running, epic, "m2")
    running.run()
    assert running.state(epic) == "release"


CHAIN = {"app": ["web"], "web": ["api"], "api": []}


def merged_in_order(running: Running, epic: int, *repositories: str) -> None:
    """Each of them can only be merged once those before it are."""
    for at, repository in enumerate(repositories):
        for other in repositories[at + 1 :]:
            with pytest.raises(NotAllowed, match="comes first"):
                merge(running, epic, other)
        merge(running, epic, repository)
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-11")
def test_the_swarm_plans_its_own_merges_anew_when_one_more_repository_changes(tmp_path: Path):
    with opened(tmp_path / "swarm.db", repositories=("app", "web", "api", "gates"), needs=CHAIN) as running:
        epic = released(running, "app", "web")
        changes_one_more(running, epic, "api")
        assert orders(running, epic) == ["api", "web", "app"]
        assert running.core.merges(epic).on_their_own == ("api",)
        merged_in_order(running, epic, "api", "web", "app")


@pytest.mark.rule("R7.4-11")
@pytest.mark.parametrize(
    ("lacks", "order"),
    [
        ("api", ("api", "web", "gates", "app")),  # what the plan has needs it, also its first one
        ("lib", ("web", "gates", "lib", "app")),  # between two of the plan
        ("doc", ("web", "gates", "app", "doc")),  # needs what the plan has last
    ],
)
def test_what_the_dev_leads_plan_lacks_is_added_in_the_right_place(tmp_path: Path, lacks: str, order: tuple[str, ...]):
    needs = {"app": ["web", "lib"], "web": ["api"], "lib": ["web"], "doc": ["app"], "api": []}
    repositories = ("doc", "app", "lib", "web", "api", "gates")
    with opened(tmp_path / "swarm.db", repositories=repositories, needs=needs) as running:
        epic = an_epic(running, "app", "web", "gates", state="code_review")
        steps = step("W", "merge", "web"), step("G", "merge", "gates", 0), step("A", "merge", "app", 1)
        plan(running, epic, *steps)
        planned = tasks(running, epic)
        for role in (DEV, QA):
            running.hand(Review, epic, role=role, sha=SHA)
            running.run()
        suite_passes(running, epic)
        running.run()
        changes_one_more(running, epic, lacks)
        assert tasks(running, epic) == [*planned, ("merge", lacks, "ready")]
        assert running.core.merges(epic).on_their_own == order[:1]
        merged_in_order(running, epic, *order)


@pytest.mark.rule("R7.4-11", "R7.4-14")
def test_after_the_first_merge_only_what_is_not_merged_is_ordered(tmp_path: Path):
    needs = {"app": ["web", "api"], "web": [], "api": []}
    with opened(tmp_path / "swarm.db", repositories=("app", "web", "api"), needs=needs) as running:
        epic = released(running, "app", "web")
        merge(running, epic, "web")
        running.hand(MrChangesRequested, epic, author="Eve", text="That too", repository="api")
        running.run()
        build(running, task(running, epic, "change"))
        suite_passes(running, epic, "web-merged")
        running.run()
        assert [there for there in tasks(running, epic) if there[0] == "merge"] == [
            ("merge", "web", "done"),
            ("merge", "api", "ready"),
            ("merge", "app", "ready"),
        ]
        merged_in_order(running, epic, "api", "app")


@pytest.mark.rule("R7.4-11", "R7.4-14")
def test_half_way_a_planned_merge_waits_for_what_it_needs_and_changes_again(tmp_path: Path):
    with opened(tmp_path / "swarm.db", repositories=("web", "api"), needs={"web": ["api"], "api": []}) as running:
        epic = planned(running, step("Api", "merge", "api"), step("Web", "merge", "web", 0))
        merge(running, epic, "api")
        running.hand(MrChangesRequested, epic, author="Eve", text="That too", repository="api")
        running.run()
        build(running, task(running, epic, "change"))
        suite_passes(running, epic, "api-merged")
        running.run()
        with pytest.raises(NotAllowed, match="comes first"):
            merge(running, epic, "web")
        merge(running, epic, "api", sha="api-again")
        merge(running, epic, "web")
        assert running.state(epic) == "done"


# ---- before the first merge -----------------------------------------------------------------------------------------


def _no_review(who: str) -> Callable[[Running], int]:
    def without(running: Running) -> int:
        epic = released(running, "api", "web")
        running.change("DELETE FROM passed WHERE ticket = ? AND who = ?", epic, who)
        return epic

    return without


def _no_suite(running: Running) -> int:
    epic = released(running, "api", "web")
    running.hand(MainMoved, sha="m2")
    return epic


def _no_approval(approval: str) -> Callable[[Running], int]:
    def without(running: Running) -> int:
        epic = an_epic(running, "api", "web", turn=True, approval=approval)
        suite_passes(running, epic)
        running.core.step_once(epic)
        assert running.state(epic) == "release"
        return epic

    return without


@pytest.mark.refusals
@pytest.mark.rule("R7.4-11")
@pytest.mark.parametrize(
    "without",
    [
        pytest.param(_no_review(PM), id="the product manager's review"),
        pytest.param(_no_review(DEV), id="the dev lead's review"),
        pytest.param(_no_review(QA), id="the QA lead's review"),
        pytest.param(_no_approval("owner"), id="your approval"),
        pytest.param(_no_approval("merge_request"), id="the colleagues' approval"),
        pytest.param(_no_suite, id="the whole suite"),
    ],
)
def test_nothing_is_merged_while_something_is_missing(running: Running, without: Callable[[Running], int]):
    epic = without(running)
    with pytest.raises(Exception, match="can't be merged yet|NothingMergedBeforeReady"):
        running.hand(RepositoryMerged, epic, repository="api", sha="api-merged")
    assert running.all("SELECT * FROM repository_merged") == []
    assert tasks(running, epic)[0] == ("merge", "api", "ready")


@pytest.mark.rule("R7.4-2")
def test_main_moves_before_the_first_merge(running: Running):
    epic = released(running, "api", "web")
    running.hand(MainMoved, sha="m2")
    running.run()
    assert running.state(epic) == "ci"
    suite_passes(running, epic, "m2")
    running.run()
    assert tasks(running, epic) == [("merge", "api", "ready"), ("merge", "web", "ready")]  # and none twice
    merge(running, epic, "api")


# ---- half way -------------------------------------------------------------------------------------------------------


def half_way(running: Running, **values: Any) -> int:
    epic = released(running, "api", "web", **values)
    merge(running, epic, "api")
    assert tasks(running, epic) == [("merge", "api", "done"), ("merge", "web", "ready")]
    return epic


@pytest.mark.rule("R7.4-14", "R7.4-2")
def test_main_moves_half_way(running: Running):
    """What the epic itself merged counts as expected. After anything else, the rest is tested again."""
    epic = half_way(running)
    running.hand(MainMoved, sha="m2")
    running.run()
    assert running.state(epic) == "release"
    with pytest.raises(NotAllowed, match="main has moved"):
        merge(running, epic, "web")
    suite_passes(running, epic, "m2")
    running.run()
    merge(running, epic, "web")
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-2")
def test_main_moves_in_the_moment_of_one_of_several_merges(running: Running):
    epic = released(running, "api", "web")
    merge(running, epic, "api", other_main=True)
    with pytest.raises(NotAllowed, match="main has moved"):
        merge(running, epic, "web")
    suite_passes(running, epic, "api-merged")
    running.run()
    merge(running, epic, "web")
    assert running.state(epic) == "done"
    assert "came into main of api in the same moment" in running.core.told()[0].text


@pytest.mark.rule("R7.4-2")
def test_a_merge_is_saved_although_main_moved_before_it_was_handed_in(running: Running):
    """It's in main, whatever moved there since. You're told that main isn't exactly what was tested."""
    epic = released(running, "api")
    running.hand(TakeWork, epic, role="swarm", employee="swarm")
    running.core.send("merge", "merge", epic, commit=SHA, base=MAIN)
    running.hand(MainMoved, sha="m2")
    running.hand(MergeResult, epic, role="swarm", ok=True, sha=SHA, base=MAIN, main="m3")
    running.run()
    assert running.state(epic) == "done"
    assert running.all("SELECT repository, other_main FROM repository_merged WHERE epic = ?", epic) == [("api", 1)]
    assert "in the same moment" in running.core.told()[0].text


@pytest.mark.rule("R7.4-11", "R7.4-4")
def test_an_approval_that_is_needed_during_a_merge_holds_the_next_one(running: Running):
    epic = released(running, "api", "web")
    begins(running, epic, "api")
    running.hand(MrApprovals, epic, sha=SHA, ok=False)
    lands(running, epic, "api")
    with pytest.raises(NotAllowed, match="needs an approval"):
        merge(running, epic, "web")
    running.hand(MrApprovals, epic, sha=SHA)
    running.run()
    merge(running, epic, "web")
    assert running.state(epic) == "done"


def change_and_merge(running: Running, epic: int, base: str = "api-merged") -> None:
    """The change that came up goes through everything, before the rest is merged."""
    assert running.state(epic) == "release"
    change = task(running, epic, "change")
    with pytest.raises(NotAllowed, match=f"task {change} isn't done yet"):
        merge(running, epic, "web")
    with pytest.raises(NotAllowed, match="nothing to test"):
        suite_passes(running, epic, base)
    build(running, change)
    assert running.state(change) == "done"
    with pytest.raises(NotAllowed, match="hasn't passed since"):
        merge(running, epic, "web")
    suite_passes(running, epic, base)
    running.run()


@pytest.mark.rule("R7.4-14")
def test_the_suite_waits_for_a_change_that_can_be_built(running: Running):
    """One that still waits for a merge itself doesn't hold it up, or that merge would never come."""
    steps = (
        step("Merge api", "merge", "api"),
        step("Merge web", "merge", "web", 0),
        step("Link to web", "change", "app", 1),
        step("Merge app", "merge", "app", 2),
    )
    epic = planned(running, *steps)
    merge(running, epic, "api")
    running.hand(MainMoved, sha="m2")
    running.run()
    assert running.facts(epic).next_change is None
    assert has_to_act(running.facts(epic)) == CI_AGENT
    suite_passes(running, epic, "m2")
    running.run()
    merge(running, epic, "web")
    change = task(running, epic, "change")
    running.hand(MainMoved, sha="m3")
    running.run()
    following = running.facts(epic).next_change
    assert following is not None and following.id == change
    assert has_to_act(running.facts(epic)) is None


@pytest.mark.rule("R7.4-14", "R7.4-3")
def test_a_conflict_half_way(running: Running):
    epic = half_way(running)
    running.hand(MainMoved, sha="m2")
    conflict = Problem("a.py doesn't fit", "main at m2", "Solve it", conflicts=("a.py",), repository="web")
    running.hand(CiResult, epic, ok=False, sha=SHA, base="m2", findings=(conflict,))
    running.run()
    assert tasks(running, epic)[-1] == ("change", "web", "ready")
    change_and_merge(running, epic, "m2")
    merge(running, epic, "web")
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-14", "R7.4-7")
def test_changes_requested_half_way(running: Running):
    epic = half_way(running)
    running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts", repository="web")
    running.run()
    text = "SELECT text FROM version WHERE ticket = ?"
    assert "Handle empty carts" in running.one(text, task(running, epic, "change"))
    change_and_merge(running, epic)
    merge(running, epic, "web")
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-14")
def test_a_change_of_what_is_merged_already_is_merged_again(running: Running):
    epic = half_way(running)
    running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts", repository="api")
    running.run()
    ready = "ready"  # and in the order of the project again
    assert tasks(running, epic)[1:] == [("change", "api", ready), ("merge", "api", ready), ("merge", "web", ready)]
    change_and_merge(running, epic)
    with pytest.raises(NotAllowed, match="comes first"):
        merge(running, epic, "web")
    merge(running, epic, "api", sha="api-again")
    assert running.state(epic) == "release"
    merge(running, epic, "web")
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-14")
def test_ci_fails_half_way(running: Running):
    epic = half_way(running)
    running.hand(MainMoved, sha="m2")
    running.hand(CiResult, epic, ok=False, sha=SHA, base="m2", findings=(WRONG,))
    running.run()
    assert tasks(running, epic)[-1] == ("change", "web", "ready")  # nobody said where: in what isn't merged yet
    change_and_merge(running, epic, "m2")
    merge(running, epic, "web")
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-12")
def test_a_change_goes_through_all_reviews(running: Running):
    epic = planned(running, *PUBLISHED, approval="owner")
    approve(running, epic)
    merge(running, epic, "api")
    running.hand(WaitOver, task(running, epic, "wait"))
    running.run()
    change = task(running, epic, "change")
    build(running, change)
    moves = [name for (name,) in running.all("SELECT name FROM move WHERE ticket = ? ORDER BY step", change)]
    assert moves == ["created", "take", "built", "code-approved", "qa-approved", "merged"]
    with pytest.raises(NotAllowed, match="hasn't passed since"):
        merge(running, epic, "web")
    suite_passes(running, epic, "api-merged")
    running.run()
    assert running.state(epic) == "blocked"  # what you approved before was something else
    running.hand(Approval, epic, text="Yes, merge it")
    running.script.says["changes-wanted-half-way"] = False
    running.run()
    assert running.state(epic) == "release"
    merge(running, epic, "web")
    assert running.state(epic) == "done"


def approve(running: Running, epic: int) -> None:
    """Before the first merge it goes through CI again, which passes at once."""
    running.script.says |= {"changes-wanted": False, "changes-wanted-half-way": False}
    running.hand(Approval, epic, text="Yes, merge it")
    running.run()
    suite_passes(running, epic)
    running.run()
    assert running.state(epic) == "release"


@pytest.mark.rule("R7.4-14", "R9.1-7")
def test_somebody_pushes_half_way(running: Running):
    epic = half_way(running)
    running.script.says["drop-wanted"] = False
    there = {"what": "commits", "by": "Ben", "commit": "x1", "commits": ("Fix",), "repository": "web"}
    running.hand(MrInterfered, epic, **there)
    running.run()
    assert (running.state(epic), turn(running)) == ("blocked", None)
    (asked,) = running.core.told()
    assert "api is merged already" in asked.text and "web isn't yet" in asked.text
    running.hand(Reply, epic, role="owner", text="Keep them")
    running.run()
    assert tasks(running, epic)[-1] == ("change", "web", "ready")
    change_and_merge(running, epic)
    merge(running, epic, "web")
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-14", "R9.1-7")
def test_what_somebody_pushed_half_way_is_dropped(running: Running):
    epic = half_way(running)
    running.script.says |= {"import-wanted-half-way": False}
    running.hand(MrInterfered, epic, what="commits", by="Ben", commit="x1", commits=("Fix",), repository="web")
    running.run()
    running.hand(Reply, epic, role="owner", text="Throw them away")
    running.run()
    assert running.state(epic) == "release"
    with pytest.raises(NotAllowed, match="hasn't passed since"):  # CI runs again after that
        merge(running, epic, "web")
    suite_passes(running, epic, "api-merged")
    running.run()
    merge(running, epic, "web")
    assert running.state(epic) == "done"


# ---- a change that needs more ----------------------------------------------------------------------------------------


MORE = "It also needs the new endpoint in web"


def changing(running: Running) -> tuple[int, int]:
    """A half-merged epic, and its planned change, whose coder has asked the dev lead."""
    epic = planned(running, *PUBLISHED)
    merge(running, epic, "api")
    running.hand(WaitOver, task(running, epic, "wait"))
    running.run()
    change = task(running, epic, "change")
    asks_on(running, change, "dev_lead")
    return epic, change


@pytest.mark.rule("R7.4-12")
@pytest.mark.parametrize("back", [False, True], ids=["you answer", "you give it back"])
def test_a_change_that_needs_more_asks_you(running: Running, back: bool):
    """It was reviewed with the epic, so the dev lead doesn't change its plan alone."""
    epic, change = changing(running)
    new = TaskPlan("Raise the version", MORE)
    with pytest.raises(NotAllowed, match="pass its question on to the owner"):
        running.hand(Reply, change, role="dev_lead", text="So", plan=new)
    running.hand(PassOn, change, role="dev_lead", to="owner", text=MORE)
    running.run()
    if back:
        running.hand(PassOn, change, role="owner", to="dev_lead", text="Yes, do that")
    else:
        running.hand(Reply, change, role="owner", text="Yes, do that")
        running.run()
        running.hand(Ask, change, role="coder", asked="dev_lead", text="The plan says something else")
    running.run()
    with pytest.raises(NotAllowed, match="so it can't work in app"):
        running.hand(Reply, change, role="dev_lead", text="So", plan=TaskPlan("Do", MORE, repository="app"))
    running.hand(Reply, change, role="dev_lead", text="So", plan=new)
    running.run()
    there = "SELECT text FROM version WHERE ticket = ? ORDER BY number DESC"
    assert (running.state(change), running.one(there, change)) == ("in_progress", MORE)
    assert (tasks(running, epic)[2]) == ("change", "web", "in_progress")
    running.hand(Ask, change, role="coder", asked="dev_lead", text="And now?")
    running.run()
    with pytest.raises(NotAllowed, match="pass its question on to the owner"):  # you agreed to that plan only
        running.hand(Reply, change, role="dev_lead", text="So", plan=new)
    running.hand(Reply, change, role="dev_lead", text="As the plan says")
    running.run()
    assert running.state(change) == "in_progress"


@pytest.mark.rule("R7.4-12")
def test_your_answer_to_the_coder_does_not_let_the_plan_change(running: Running):
    """You were asked about something else."""
    _, change = changing(running)
    running.hand(Reply, change, role="dev_lead", text="Ask the owner")
    running.run()
    running.hand(Ask, change, role="coder", asked="owner", text="Which version?")
    running.run()
    running.hand(Reply, change, role="owner", text="The last one")
    running.run()
    running.hand(Ask, change, role="coder", asked="dev_lead", text="How?")
    running.run()
    with pytest.raises(NotAllowed, match="pass its question on to the owner"):
        running.hand(Reply, change, role="dev_lead", text="So", plan=TaskPlan("Do", MORE))


def test_nothing_takes_the_place_of_a_release_task(running: Running):
    epic = an_epic(running, "api", "web", state="code_review")
    plan(running, epic, *PUBLISHED)
    with pytest.raises(NotAllowed, match="planned anew as a whole, in the code review"):
        running.hand(ReplaceTask, task(running, epic, "change"), text="No")


def test_nothing_takes_the_place_of_a_change_half_way(running: Running):
    epic, change = changing(running)
    with pytest.raises(NotAllowed, match="Say what the coder should do with `swarm answer`"):
        running.hand(ReplaceTask, change, text="No")
    with pytest.raises(NotAllowed, match="It goes on by itself"):
        running.hand(ReplaceTask, task(running, epic, "merge"), text="No")


def test_a_follow_up_does_not_wait_for_the_release(running: Running):
    """That only comes after it, so the epic could never go on."""
    epic = an_epic(running, "api", "web", state="code_review")
    plan(running, epic, *PUBLISHED)
    running.hand(Review, epic, role=DEV, sha=SHA, findings=(WRONG,))
    running.run()
    fixes = running.one("SELECT id FROM open_finding WHERE ticket = ?", epic)
    first = task(running, epic, "merge", at=0)
    with pytest.raises(NotAllowed, match="which only happens once the epic is released"):
        plan(running, epic, TaskPlan("Do", "", fixes=(fixes,), builds_on=(first,), repository="api"))


@pytest.mark.rule("R7.4-12", "R7.4-14")
@pytest.mark.parametrize("when", ["before it", "during it"])
def test_the_suite_does_not_count_for_a_change_that_it_did_not_see(running: Running, when: str):
    """The wait is over when the suite has just passed, or still runs."""
    epic = an_epic(running, "api", "web", "app", state="code_review")
    plan(running, epic, *PUBLISHED, step("App", "merge", "app", 0))  # beside the wait, so the epic keeps its turn
    for role in (DEV, QA):
        running.hand(Review, epic, role=role, sha=SHA)
        running.run()
    suite_passes(running, epic)
    running.run()
    merge(running, epic, "api")
    wait = task(running, epic, "wait")
    running.hand(MainMoved, sha="m2")
    running.run()
    work = running.hand(TakeWork, epic, role="ci_agent", employee="Cy")
    result: dict[str, Any] = {"ok": True, "sha": SHA, "base": "m2", "work": work, "employee": "Cy"}
    if when == "before it":
        running.hand(CiResult, epic, **result)
    running.hand(WaitOver, wait)
    running.run()
    build(running, task(running, epic, "change"))
    if when == "during it":
        running.hand(CiResult, epic, **result)  # it's saved, and moves nothing
        assert running.all("SELECT late FROM result WHERE ticket = ? AND base = 'm2'", epic) == [(1,)]
    running.run()
    with pytest.raises(NotAllowed, match="hasn't passed since"):
        merge(running, epic, "web")
    suite_passes(running, epic, "m2")
    running.run()
    merge(running, epic, "web")
    merge(running, epic, "app")
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-14")
def test_what_ci_fixes_half_way_is_merged_too(running: Running):
    epic = half_way(running)
    running.hand(MainMoved, sha="m2")
    fix: dict[str, Any] = {"base": "m2", "small_fixes": ("An import was missing",)}
    with pytest.raises(NotAllowed, match="in which repositories it fixed something"):
        suite_passes(running, epic, **fix)
    with pytest.raises(NotAllowed, match="api is merged already, so what is wrong there has to be a finding"):
        suite_passes(running, epic, **fix, fixed_in=("api", "web"))
    suite_passes(running, epic, **fix, fixed_in=("web",))
    running.run()
    merge(running, epic, "web")
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-14")
def test_a_late_fix_of_ci_in_what_is_merged_is_refused_too(running: Running):
    """A change came in while it ran, so its result counts for nothing. But nobody would ever merge that fix."""
    epic = half_way(running)
    running.hand(MainMoved, sha="m2")
    running.run()
    work = running.hand(TakeWork, epic, role="ci_agent", employee="Cy")
    requests(running, epic, "web")
    running.run()
    build(running, task(running, epic, "change"))
    result: dict[str, Any] = {"ok": True, "sha": SHA, "base": "m2", "work": work, "employee": "Cy"}
    result["small_fixes"] = ("An import was missing",)
    with pytest.raises(NotAllowed, match="api is merged already"):
        running.hand(CiResult, epic, **result, fixed_in=("api",))
    running.hand(CiResult, epic, **result, fixed_in=("web",))
    assert running.all("SELECT late FROM result WHERE ticket = ? AND base = 'm2'", epic) == [(1,)]


# ---- merged by hand -------------------------------------------------------------------------------------------------


@pytest.mark.rule("R7.4-14")
def test_merged_by_hand_when_ready(running: Running):
    epic = released(running, "api", "web")
    merge(running, epic, "api", by_hand=True, by="Ben")
    assert tasks(running, epic) == [("merge", "api", "done"), ("merge", "web", "ready")]
    merge(running, epic, "web", by_hand=True, by="Ben")
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-14")
def test_merged_by_hand_in_another_order(running: Running):
    """Everything was ready for it, so it counts as merged, and the epic goes on with the rest."""
    epic = released(running, "api", "web", "app")
    merge(running, epic, "web", by_hand=True, by="Ben")
    assert (running.state(epic), turn(running)) == ("release", epic)
    assert tasks(running, epic) == [("merge", "api", "ready"), ("merge", "web", "done"), ("merge", "app", "ready")]
    running.hand(MainMoved, sha="m2")  # it's half way now, so the rest is tested again there
    running.run()
    assert has_to_act(running.facts(epic)) == CI_AGENT
    suite_passes(running, epic, "m2")
    running.run()
    merge(running, epic, "api")
    merge(running, epic, "app")
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-14")
def test_merged_by_hand_while_the_epic_waits_without_its_turn(running: Running):
    world = World()
    epic = add(world, "api", "web", "app", turn=True)
    first = world.task(epic, "ready", kind="merge", repository="api")
    wait = world.task(epic, "ready", kind="wait", builds_on=[first])
    second = world.task(epic, "ready", kind="merge", repository="web", builds_on=[wait])
    world.task(epic, "ready", kind="merge", repository="app", builds_on=[second])
    running.save(world)
    running.hand(MainMoved, sha=MAIN)
    suite_passes(running, epic)
    running.run()
    merge(running, epic, "api")
    assert turn(running) is None
    merge(running, epic, "web", by_hand=True, by="Ben")
    assert (running.state(epic), running.state(second), running.state(wait)) == ("release", "done", "ready")
    merge(running, epic, "app", by_hand=True, by="Ben")  # with the last one it's done, and nobody has to wait any more
    assert (running.state(epic), running.state(wait)) == ("done", "cancelled")


@pytest.mark.rule("R7.4-14")
def test_merged_by_hand_without_a_change_that_was_planned_for_it(running: Running):
    epic = planned(running, *PUBLISHED)
    merge(running, epic, "web", by_hand=True, by="Ben")
    assert running.state(epic) == "blocked"
    assert "Ben merged web before the epic was ready" in running.core.told()[0].text


@pytest.mark.rule("R7.4-14")
def test_merged_by_hand_before(running: Running):
    epic = an_epic(running, "api", "web", state="qa_review")
    merge(running, epic, "api", by_hand=True, by="Ben")
    assert running.state(epic) == "blocked"
    (asked,) = running.core.told()
    assert "Ben merged api before the epic was ready" in asked.text
    running.hand(Reply, epic, role="owner", text="Go on")
    running.run()
    running.hand(Review, epic, role=QA, sha=SHA)
    running.run()
    suite_passes(running, epic)
    running.run()
    assert tasks(running, epic) == [("merge", "api", "done"), ("merge", "web", "ready")]  # it counts from here on


def test_the_last_one_is_merged_by_hand(running: Running):
    epic = half_way(running)
    running.hand(MainMoved, sha="m2")
    merge(running, epic, "web", by_hand=True, by="Ben")
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-14")
@pytest.mark.parametrize("what", ["a task", "a finding"])
def test_the_last_one_is_merged_by_hand_while_another_one_is_still_built(running: Running, what: str):
    world = World()
    epic = add(world, "api", "web", state="in_progress")
    story = world.story(epic, "in_progress", rules=2)
    world.task(story, "ready" if what == "a task" else "done", repository="api")
    running.save(world)
    running.hand(RepositoryMerged, epic, repository="api", sha="api-merged", **BEN)
    running.run()
    if what == "a finding":
        there = {"what": "wrong", "place": "here", "fix": "so", "event": 1, "ticket": epic, "repository": "api"}
        with running.store.transaction() as con:
            insert(con, "finding", **there | {"event": event(con)})
    merge(running, epic, "web", **BEN)
    assert running.state(epic) == "blocked"
    assert "Ben merged web before the epic was ready" in running.core.told()[0].text


def test_a_merge_by_hand_says_which_repository(running: Running):
    epic = released(running, "api", "web")
    with pytest.raises(NotAllowed, match="say which one"):
        running.hand(MrMergedByHand, epic, by="Ben", commit="x1", passed_ci=True)


# ---- two things at once ---------------------------------------------------------------------------------------------


BEN = {"by_hand": True, "by": "Ben"}
SILENT = {"author": "Eve", "text": ""}


def requests(running: Running, epic: int, repository: str, text: str = "Handle empty carts") -> None:
    running.hand(MrChangesRequested, epic, author="Eve", text=text, repository=repository)


def begins(running: Running, epic: int, repository: str) -> None:
    """The swarm has sent this merge, and doesn't know yet what became of it."""
    running.core.send(f"merge-{repository}", "merge", epic, repository=repository)


def lands(running: Running, epic: int, repository: str, **values: Any) -> None:
    running.hand(RepositoryMerged, epic, repository=repository, sha=f"{repository}-merged", **values)
    running.core.sent(f"merge-{repository}")
    running.run()


def in_main(running: Running, epic: int) -> list[tuple[str, int]]:
    return running.all("SELECT repository, other_main FROM repository_merged WHERE epic = ? ORDER BY id", epic)


@pytest.mark.rule("R7.4-14")
@pytest.mark.parametrize("where", ["api", "web"])
def test_the_last_one_is_merged_by_hand_while_a_change_is_open(running: Running, where: str):
    """The change isn't in main yet, whichever repository it's about. So it isn't cancelled, and you're asked."""
    epic = half_way(running)
    requests(running, epic, where)
    running.run()
    change = task(running, epic, "change")
    merge(running, epic, "web", **BEN)
    assert (running.state(epic), running.state(change)) == ("blocked", "ready")
    assert "Ben merged web before the epic was ready" in running.core.told()[0].text
    running.hand(Reply, epic, role="owner", text="Go on")
    running.run()
    build(running, change)
    suite_passes(running, epic, "api-merged")
    running.run()
    assert running.state(epic) == "release"
    merge(running, epic, where, sha="again")
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-6")
def test_a_repository_that_changes_again_is_still_to_be_merged(running: Running):
    """So no other epic that changes it gets the turn meanwhile."""
    world = World()
    epic, other = add(world, "api", "web", turn=True), add(world, "api")
    running.save(world)
    running.hand(MainMoved, sha=MAIN)
    suite_passes(running, epic)
    running.run()
    merge(running, epic, "api")
    requests(running, epic, "api")
    running.run()
    running.hand(Ask, epic, role="ci_agent", asked="owner", text="How?")
    running.run()
    assert (running.state(epic), running.state(other), turn(running)) == ("blocked", "ci", None)


@pytest.mark.rule("R7.4-14")
@pytest.mark.parametrize("what", ["a review", "a silent review", "a comment", "commits"])
def test_the_last_one_is_merged_by_hand_before_a_task_came_of_what_somebody_wants(running: Running, what: str):
    epic = half_way(running)
    running.script.says["drop-wanted"] = False
    match what:
        case "a review":
            requests(running, epic, "api")
        case "a silent review":
            requests(running, epic, "api", "")
        case "a comment":
            running.hand(MrComment, epic, author="Eve", text="Handle empty carts", repository="api")
        case _:
            there = {"what": "commits", "by": "Ben", "commit": "x1", "commits": ("Fix",), "repository": "api"}
            running.hand(MrInterfered, epic, **there)
    merge(running, epic, "web", **BEN)
    assert running.state(epic) == "blocked"
    running.hand(Reply, epic, role="owner", text="Go on, and keep them")
    running.run()
    if what == "a silent review":
        assert (running.state(epic), turn(running)) == ("release", None)
        requests(running, epic, "api")
        running.run()
    assert running.state(epic) == "release"
    assert ("change", "api", "ready") in tasks(running, epic)


@pytest.mark.rule("R7.4-14")
def test_a_change_is_asked_for_right_after_a_merge_by_hand(running: Running):
    """The merge task waits for it, or what changes would never be merged."""
    epic = released(running, "api", "web", "app")
    merge(running, epic, "api")
    running.hand(RepositoryMerged, epic, repository="web", sha="web-merged", **BEN)
    requests(running, epic, "web")
    assert running.step(epic) is not None
    running.run()
    assert tasks(running, epic)[1:] == [
        ("merge", "web", "ready"),
        ("merge", "app", "ready"),
        ("change", "web", "ready"),
    ]
    build(running, task(running, epic, "change"))
    suite_passes(running, epic, "web-merged")
    running.run()
    merge(running, epic, "web", sha="web-again")
    merge(running, epic, "app")
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-7")
def test_a_review_that_does_not_say_what_should_change_before_the_first_merge(running: Running):
    """Nothing is merged, and it's asked about in CI, so others get the turn."""
    epic = released(running, "api", "web")
    running.hand(MrChangesRequested, epic, **SILENT)
    assert has_to_act(running.facts(task(running, epic, "merge", at=0))) is None
    with pytest.raises(NotAllowed, match="Eve requests changes, and hasn't said which"):
        running.hand(RepositoryMerged, epic, repository="api", sha="api-merged")
    running.run()
    assert (running.state(epic), turn(running), in_main(running, epic)) == ("blocked", None, [])
    running.hand(MrReviewWithdrawn, epic, author="Eve")
    running.run()
    suite_passes(running, epic)
    running.run()
    merge(running, epic, "api")
    assert in_main(running, epic) == [("api", 0)]


UNSORTED = {"author": "Eve", "text": "Handle empty carts", "size": None}


@pytest.mark.rule("R7.4-9", "R7.4-11")
@pytest.mark.parametrize("size", ["small", "large"])
def test_no_merge_begins_before_a_model_has_sorted_a_review(running: Running, size: str):
    epic = released(running, "api", "web")
    running.hand(MrChangesRequested, epic, **UNSORTED)
    running.core.run_until_quiet()
    first = task(running, epic, "merge", at=0)
    assert has_to_act(running.facts(first)) is None
    assert (running.state(epic), turn(running)) == ("release", epic)  # that takes a model only a moment
    with pytest.raises(NotAllowed, match="a model hasn't said yet how much Eve wants changed"):
        running.hand(RepositoryMerged, epic, repository="api", sha="api-merged")
    (question,) = running.core.questions()
    running.hand(LlmAnswer, epic, question=question.id, answers={}, size=size)
    running.run()
    if size == "large":
        assert (running.state(epic), in_main(running, epic)) == ("blocked", [])
        return
    assert has_to_act(running.facts(first)) is not None  # a small one is taken up after the first merge
    merge(running, epic, "api")
    assert in_main(running, epic) == [("api", 0)] and task(running, epic, "change")


@pytest.mark.rule("R7.4-9", "R7.4-11")
def test_the_only_merge_of_an_epic_begins_after_a_model_has_sorted_a_review(running: Running):
    epic = released(running, "web")
    assert has_to_act(running.facts(epic)) == CI_AGENT
    running.hand(MrChangesRequested, epic, **UNSORTED)
    running.core.run_until_quiet()
    assert (running.state(epic), has_to_act(running.facts(epic))) == ("release", None)
    (question,) = running.core.questions()
    running.hand(LlmAnswer, epic, question=question.id, answers={}, size="small")
    running.run()
    assert has_to_act(running.facts(epic)) == CI_AGENT


@pytest.mark.rule("R7.4-9")
@pytest.mark.parametrize("first", [True, False])
def test_a_merge_that_has_begun_does_not_wait_for_a_model(running: Running, first: bool):
    epic = released(running, "api", "web", "app")
    if not first:
        merge(running, epic, "api")
    where, rest = ("api", "web") if first else ("web", "app")
    begins(running, epic, where)
    running.hand(MrChangesRequested, epic, **UNSORTED)
    running.core.run_until_quiet()
    running.hand(RepositoryMerged, epic, repository=where, sha=f"{where}-merged")
    running.core.sent(f"merge-{where}")
    running.core.run_until_quiet()
    assert (running.state(epic), in_main(running, epic)[-1]) == ("release", (where, 0))
    with pytest.raises(NotAllowed, match="a model hasn't said yet how much Eve wants changed"):
        merge(running, epic, rest)


@pytest.mark.rule("R7.4-7", "R7.4-14")
@pytest.mark.parametrize("first", [True, False])
def test_a_review_that_does_not_say_what_should_change_during_a_merge(running: Running, first: bool):
    epic = released(running, "api", "web", "app")
    if not first:
        merge(running, epic, "api")
    where, rest = ("api", "web") if first else ("web", "app")
    begins(running, epic, where)
    running.hand(MrChangesRequested, epic, **SILENT)
    running.run()
    assert (running.state(epic), turn(running)) == ("release", epic)
    lands(running, epic, where)
    assert in_main(running, epic)[-1] == (where, 0)
    assert (running.state(epic), turn(running)) == ("release", None)  # the next one waits for what Eve wants
    with pytest.raises(NotAllowed, match="Eve requests changes, and hasn't said which"):
        merge(running, epic, rest)


@pytest.mark.rule("R7.4-2", "R7.4-14")
@pytest.mark.parametrize("first", [True, False])
def test_another_main_moves_during_a_merge(running: Running, first: bool):
    """What is merged is saved all the same, and the rest is tested again."""
    epic = released(running, "api", "web", "app")
    if not first:
        merge(running, epic, "api")
    where = "api" if first else "web"
    begins(running, epic, where)
    running.hand(MainMoved, sha="m2")
    running.run()
    assert running.state(epic) == "release"
    lands(running, epic, where)
    assert (running.state(epic), in_main(running, epic)[-1]) == ("release", (where, 1))
    assert has_to_act(running.facts(epic)) == CI_AGENT


@pytest.mark.rule("R7.4-14")
@pytest.mark.parametrize("ok", [True, False])
def test_the_suite_ends_during_a_merge(running: Running, ok: bool):
    """Another main moved, and somebody tests that already. The merge is saved first, and then the rest is tested."""
    epic = released(running, "api", "web", "app")
    merge(running, epic, "api")
    begins(running, epic, "web")
    running.hand(MainMoved, sha="m2")
    running.run()
    assert has_to_act(running.facts(epic)) is None
    running.hand(CiResult, epic, ok=ok, sha=SHA, base="m2", findings=() if ok else (WRONG,))
    running.run()
    lands(running, epic, "web")
    assert in_main(running, epic)[-1] == ("web", 1)
    if ok:
        with pytest.raises(NotAllowed, match="main has moved"):
            merge(running, epic, "app")
    else:
        kind, _, state = tasks(running, epic)[-1]
        assert (kind, state) == ("change", "ready")


def test_a_first_merge_that_failed_goes_back_to_ci_when_main_has_moved(running: Running):
    epic = released(running, "api", "web")
    begins(running, epic, "api")
    running.hand(MainMoved, sha="m2")
    running.hand(FailedTry, epic, role="ci_agent", text="GitHub doesn't answer")
    running.run()
    assert running.state(epic) == "ci"


@pytest.mark.rule("R7.4-14", "R9.1-7")
def test_somebody_pushes_during_a_merge(running: Running):
    epic = half_way(running)
    begins(running, epic, "web")
    there = {"what": "commits", "by": "Ben", "commit": "x1", "commits": ("Fix",), "repository": "web"}
    running.hand(MrInterfered, epic, **there)
    running.run()
    assert running.state(epic) == "release"
    lands(running, epic, "web")
    assert (running.state(epic), in_main(running, epic)[-1]) == ("blocked", ("web", 0))
    assert "Ben pushed a commit to its branch: Fix." in running.core.told()[0].text


@pytest.mark.rule("R7.4-14")
def test_a_planned_change_is_finished_only_after_a_merge_that_runs(running: Running):
    """It isn't in what is merged there, so the suite that passed counts until then."""
    steps = (
        step("Merge api", "merge", "api"),
        step("Merge web", "merge", "web", 0),
        step("Link to api", "change", "app", 0),
        step("Merge app", "merge", "app", 1, 2),
    )
    epic = planned(running, *steps)
    merge(running, epic, "api")
    begins(running, epic, "web")
    change = task(running, epic, "change")
    build(running, change)
    assert running.state(change) == "release"
    lands(running, epic, "web")
    assert (running.state(change), in_main(running, epic)[-1]) == ("done", ("web", 0))


@pytest.mark.rule("R7.4-14", "R9.1-7")
@pytest.mark.parametrize("by", [{}, BEN])
@pytest.mark.parametrize("what", ["interfered", "ask"])
def test_the_way_back_right_after_the_first_merge(running: Running, what: str, by: dict[str, Any]):
    """A part is in main, so the epic stays in Release, also before the task of that merge is done."""
    epic = released(running, "api", "web")
    running.hand(RepositoryMerged, epic, repository="api", sha="api-merged", **by)
    if what == "ask":
        running.hand(Ask, epic, role="ci_agent", asked="owner", text="How?")
    else:
        running.hand(MrInterfered, epic, what="closed", by="Ben", commit=None, commits=(), repository="web")
    assert running.core.step_once(epic) is None
    running.run()
    assert (running.state(epic), running.facts(epic).ticket.came_from) == ("blocked", "release")
    assert tasks(running, epic) == [("merge", "api", "done"), ("merge", "web", "ready")]
    running.hand(Reply, epic, role="owner", text="Go on")
    running.run()
    assert running.state(epic) == "release"


@pytest.mark.rule("R7.4-4")
def test_approvals_are_required_right_after_the_first_merge(running: Running):
    epic = released(running, "api", "web")
    running.hand(RepositoryMerged, epic, repository="api", sha="api-merged")
    running.hand(MrApprovals, epic, sha=SHA, ok=False)
    assert running.core.step_once(epic) is None
    running.run()
    assert running.state(epic) == "release"
    running.hand(MrApprovals, epic, sha=SHA)
    running.run()
    merge(running, epic, "web")
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-14")
def test_cancel_during_the_first_merge_says_what_stays(running: Running):
    """Nobody could tell you before, since nothing was in main yet."""
    epic = released(running, "api", "web")
    begins(running, epic, "api")
    running.hand(Cancel, epic)
    running.run()
    assert running.state(epic) == "release"
    lands(running, epic, "api")
    assert (running.state(epic), in_main(running, epic)) == ("cancelled", [("api", 0)])
    (told,) = running.core.told()
    assert "is cancelled, but api is in main already, and stays so." in told.text


# ---- it can't go on -------------------------------------------------------------------------------------------------


@pytest.mark.rule("R7.4-14")
def test_cancel_half_way_says_what_stays(running: Running):
    epic = half_way(running)
    with pytest.raises(NotAllowed, match="api of epic 1 is in main already, and that stays"):
        running.hand(Cancel, epic)
    running.hand(Cancel, epic, knows_what_stays=True)
    running.run()
    assert (running.state(epic), turn(running)) == ("cancelled", None)
    assert running.all("SELECT kind, state FROM release_task ORDER BY id") == [
        ("merge", "done"),
        ("merge", "cancelled"),
    ]


@pytest.mark.rule("R7.4-14")
def test_what_is_merged_stays_also_when_it_was_changed_again(running: Running):
    epic = released(running, "api", "web", "app")
    merge(running, epic, "api")
    running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts", repository="api")
    running.run()
    build(running, task(running, epic, "change"))
    running.hand(Ask, epic, role="ci_agent", asked="owner", text="How?")
    running.run()
    (asked,) = running.core.told()
    assert "api is merged already, and stays so. web and app aren't yet." in asked.text
    assert "Neither is what changed in api since then." in asked.text
    with pytest.raises(NotAllowed, match="api of epic 1 is in main already, and that stays"):
        running.hand(Cancel, epic)


@pytest.mark.rule("R7.4-13")
def test_a_merge_that_is_refused_for_good_asks_you(running: Running):
    epic = half_way(running)
    running.hand(Ask, epic, role="swarm", asked="owner", text="GitHub protects main of web. Can you allow the merge?")
    running.run()
    assert (running.state(epic), turn(running)) == ("blocked", None)
    (asked,) = running.core.told()
    assert "GitHub protects main of web" in asked.text and "api is merged already" in asked.text
    running.hand(Reply, epic, role="owner", text="It's allowed now")
    running.run()
    assert (running.state(epic), turn(running)) == ("release", epic)
    merge(running, epic, "web")  # it's tried again, without another CI run
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-13")
def test_a_first_merge_that_is_refused_for_good_asks_you(running: Running):
    epic = released(running, "api", "web")
    running.hand(Ask, epic, role="swarm", asked="owner", text="GitHub protects main of api. Can you allow the merge?")
    running.run()
    assert running.state(epic) == "blocked"
    running.hand(Reply, epic, role="owner", text="It's allowed now")
    running.run()
    assert running.state(epic) == "ci"
    suite_passes(running, epic)
    running.run()
    merge(running, epic, "api")


@pytest.mark.rule("R7.4-14")
def test_too_many_failed_merges_half_way_ask_you(running: Running):
    epic = half_way(running)
    for _ in range(3):
        running.hand(FailedTry, epic, role="ci_agent", text="A conversation is open")
        running.run()
    assert running.state(epic) == "blocked"
    assert "3 tries to merge the next repository failed" in running.core.told()[0].text


# ---- its turn -------------------------------------------------------------------------------------------------------


def two(running: Running, second: tuple[str, ...], *, before: bool = False) -> tuple[int, int]:
    """One that waits after its first merge, and another one in CI."""
    world = World()
    other = add(world, *second) if before else 0
    epic = add(world, "api", "web", state="code_review")
    other = other or add(world, *second)
    running.save(world)
    running.hand(MainMoved, sha=MAIN)
    if before:  # it had to be blocked, or it would have had its turn first
        running.hand(Ask, other, role="ci_agent", asked="owner", text="How?")
        running.run()
    plan(running, epic, *PUBLISHED)
    running.hand(Review, epic, role=DEV, sha=SHA)
    running.core.step_once(epic)
    running.hand(Review, epic, role=QA, sha=SHA)
    running.core.step_once(epic)
    running.run()
    return epic, other


@pytest.mark.rule("R7.4-6")
def test_a_wait_lets_others_through(running: Running):
    epic, other = two(running, ("app",))
    suite_passes(running, epic)
    running.run()
    merge(running, epic, "api")
    assert (running.state(epic), turn(running)) == ("release", other)
    with pytest.raises(NotAllowed, match="not its turn|isn't the turn|not the turn"):
        running.hand(TakeWork, epic, role="ci_agent", employee="Cy")
    suite_passes(running, other, "api-merged")
    running.run()
    running.hand(MergeResult, other, ok=True, sha=SHA, base="api-merged", main="m3")
    running.run()
    assert (running.state(other), turn(running)) == ("done", None)  # nothing is left to do for the one that waits


def with_a_change(running: Running, *, asked_for: bool) -> tuple[int, int, int]:
    """A half-merged epic whose turn it is, its change that can be built now, and another epic in CI."""
    world = World()
    epic, other = add(world, "api", "web", state="code_review"), add(world, "app", state="qa_review")
    running.save(world)
    running.hand(MainMoved, sha=MAIN)
    plan(running, epic, *PUBLISHED)
    for role in (DEV, QA):
        running.hand(Review, epic, role=role, sha=SHA)
        running.run()
    suite_passes(running, epic)
    running.run()
    merge(running, epic, "api")
    if asked_for:
        running.hand(MrChangesRequested, epic, author="Eve", text="Handle empty carts", repository="web")
    else:
        running.hand(WaitOver, task(running, epic, "wait"))
    running.run()
    running.hand(Review, other, role=QA, sha=SHA)
    running.run()
    assert (running.state(other), turn(running)) == ("ci", epic)
    return epic, task(running, epic, "change"), other


def asks_on(running: Running, change: int, whom: str) -> None:
    """A coder takes this change, and can't go on without an answer."""
    running.hand(TakeWork, change, role="coder", employee="Ada")
    running.run()
    running.hand(Ask, change, role="coder", asked=whom, text="Which version?")
    running.run()
    assert running.state(change) == "blocked"


@pytest.mark.rule("R7.4-6")
@pytest.mark.parametrize("asked_for", [False, True], ids=["planned", "asked for half way"])
def test_a_change_that_waits_for_your_answer_lets_others_through(running: Running, asked_for: bool):
    """A change that was asked for half way also holds up the merges that could come next."""
    epic, change, other = with_a_change(running, asked_for=asked_for)
    asks_on(running, change, "owner")
    assert (running.state(epic), turn(running)) == ("release", other)
    running.hand(Reply, change, role="owner", text="The last one")
    suite_passes(running, other, "api-merged")
    running.run()
    running.hand(MergeResult, other, ok=True, sha=SHA, base="api-merged", main="m3")
    running.run()
    assert (running.state(change), running.state(other), turn(running)) == ("in_progress", "done", epic)


def test_a_change_that_waits_for_the_dev_lead_keeps_the_turn(running: Running):
    epic, change, other = with_a_change(running, asked_for=True)
    asks_on(running, change, "dev_lead")
    assert turn(running) == epic
    running.hand(PassOn, change, role="dev_lead", to="owner", text="Only you know")
    running.run()
    assert turn(running) == other


def test_your_answer_to_a_change_does_not_hold_up_a_merge(running: Running):
    """The change is only for `web`, so `app` can be merged meanwhile, and the epic keeps its turn for that."""
    epic = an_epic(running, "api", "web", "app", state="code_review")
    first, change = step("Api", "merge", "api"), step("Do", "change", "web", 0)
    plan(running, epic, first, change, step("Web", "merge", "web", 1), step("App", "merge", "app", 0))
    for role in (DEV, QA):
        running.hand(Review, epic, role=role, sha=SHA)
        running.run()
    suite_passes(running, epic)
    running.run()
    merge(running, epic, "api")
    asks_on(running, task(running, epic, "change"), "owner")
    assert turn(running) == epic
    merge(running, epic, "app")
    assert turn(running) is None


@pytest.mark.parametrize("held_by", ["review", "approval"])
def test_a_merge_that_waits_for_colleagues_does_not_keep_the_turn(running: Running, held_by: str):
    """`app` could be merged but for what they still have to say, and the change waits for your answer."""
    epic = an_epic(running, "api", "web", "app", state="code_review")
    first, change = step("Api", "merge", "api"), step("Do", "change", "web", 0)
    plan(running, epic, first, change, step("Web", "merge", "web", 1), step("App", "merge", "app", 0))
    for role in (DEV, QA):
        running.hand(Review, epic, role=role, sha=SHA)
        running.run()
    suite_passes(running, epic)
    running.run()
    merge(running, epic, "api")
    asks_on(running, task(running, epic, "change"), "owner")
    assert turn(running) == epic
    if held_by == "review":
        running.hand(MrChangesRequested, epic, author="Eve", text="", repository="web")
    else:  # it's required since just now
        running.hand(MrApprovals, epic, sha=SHA, ok=False)
    running.run()
    assert (running.state(epic), turn(running)) == ("release", None)
    if held_by == "review":
        running.hand(MrReviewWithdrawn, epic, author="Eve")
    else:
        running.hand(MrApprovals, epic, sha=SHA)
    running.run()
    assert turn(running) == epic
    merge(running, epic, "app")


@pytest.mark.rule("R7.4-6")
def test_not_one_that_changes_the_same_repository(running: Running):
    epic, other = two(running, ("web",))
    suite_passes(running, epic)
    running.run()
    merge(running, epic, "api")
    assert (running.state(epic), running.state(other), turn(running)) == ("release", "ci", None)
    running.hand(Cancel, epic, knows_what_stays=True)
    running.run()
    assert turn(running) == other


def test_one_that_changes_what_is_merged_already_goes_on(running: Running):
    epic, other = two(running, ("api",))
    suite_passes(running, epic)
    running.run()
    merge(running, epic, "api")
    assert turn(running) == other


@pytest.mark.rule("R7.4-6")
def test_it_comes_before_epics_that_merged_nothing(running: Running):
    epic, other = two(running, ("app",), before=True)
    suite_passes(running, epic)
    running.run()
    merge(running, epic, "api")
    assert turn(running) is None
    running.hand(WaitOver, task(running, epic, "wait"))
    running.hand(Reply, other, role="owner", text="Like this")  # it's the first one by priority
    running.run()
    assert (running.state(other), turn(running)) == ("ci", epic)


@pytest.mark.rule("R7.4-4")
def test_approvals_of_colleagues_are_waited_for_without_the_turn(running: Running):
    epic = an_epic(running, "api", "web", turn=True, approval="merge_request")
    running.hand(MrApprovals, epic, sha=SHA)
    suite_passes(running, epic)
    running.run()
    suite_passes(running, epic)
    running.run()
    merge(running, epic, "api")
    running.hand(MrChangesRequested, epic, author="Eve", text="Blue", repository="web")
    running.run()
    build(running, task(running, epic, "change"))
    assert turn(running) == epic
    suite_passes(running, epic, "api-merged")
    running.run()
    assert (running.state(epic), turn(running)) == ("release", None)
    running.hand(MrApprovals, epic, sha=SHA)
    running.run()
    assert turn(running) == epic
    merge(running, epic, "web")
    assert running.state(epic) == "done"


@pytest.mark.rule("R7.4-4")
def test_approvals_of_colleagues_take_the_place_of_yours_half_way(running: Running):
    """You were asked, and since then the merge request requires approvals. The epic goes on with those."""
    epic = an_epic(running, "api", "web", turn=True, approval="owner")
    suite_passes(running, epic)
    running.run()
    approve(running, epic)
    merge(running, epic, "api")
    running.hand(MrChangesRequested, epic, author="Eve", text="Blue", repository="web")
    running.run()
    build(running, task(running, epic, "change"))
    suite_passes(running, epic, "api-merged")
    running.run()
    assert running.state(epic) == "blocked"
    running.hand(MrApprovals, epic, sha=SHA, ok=False)
    running.run()
    assert running.state(epic) == "blocked"
    running.hand(MrApprovals, epic, sha=SHA)
    step = running.step(epic)
    assert step is not None and step.name == "mr-approved-half-way"
    running.run()
    assert (running.state(epic), turn(running)) == ("release", epic)
    merge(running, epic, "web")
    assert running.state(epic) == "done"


def test_approvals_that_are_needed_after_the_last_merge_change_nothing(running: Running):
    epic = released(running, "api", "web")
    merge(running, epic, "api")
    running.hand(RepositoryMerged, epic, repository="web", sha="web-merged")
    running.core.step_once(task(running, epic, "merge"))
    running.hand(MrApprovals, epic, sha=SHA, ok=False)
    running.run()
    assert running.state(epic) == "done"


# ---- from an import -------------------------------------------------------------------------------------------------


STORIES = (StoryText("A story", "Text", {1: "A rule"}),)


@pytest.mark.rule("R4.2-3")
def test_an_epic_from_the_import_holds_up_all_others(running: Running):
    world = World()
    other = world.epic("ready")
    world.story(other, "ready")
    running.save(world)
    fixes = running.core.created(running.hand(WriteEpic, title="Fix the tests", text="Text", stories=STORIES))[0]
    running.hand(ReadyFromImport, fixes)
    running.run()
    assert running.state(fixes) == "ready"
    assert running.core.not_agreed(fixes) is None  # your yes to the import counts
    assert [(epic.id, epic.needs_room) for epic in running.core.open_epics()] == [(other, False), (fixes, True)]
    _starts(running, other)
    assert running.state(other) == "ready"
    _starts(running, fixes)
    assert running.state(fixes) == "in_progress"
    running.hand(Cancel, fixes)
    running.run()
    assert running.state(other) == "in_progress"


@pytest.mark.rule("R4.2-3")
def test_two_epics_from_an_import_start_one_after_the_other(running: Running):
    first, second = (
        running.core.created(running.hand(WriteEpic, title="Fix the tests", text="Text", stories=STORIES))[0]
        for _ in range(2)
    )
    for epic in (first, second):
        running.hand(ReadyFromImport, epic)
        running.run()
    _starts(running, second)
    assert running.state(second) == "ready"
    _starts(running, first)
    assert (running.state(first), running.state(second)) == ("in_progress", "ready")
    running.hand(Cancel, first)
    running.run()
    assert running.state(second) == "in_progress"


@pytest.mark.rule("R4.2-3")
def test_an_epic_that_adopts_a_repository_holds_up_nobody(running: Running):
    world = World()
    other = world.epic("ready")
    world.story(other, "ready")
    running.save(world)
    adopts = running.core.created(running.hand(WriteEpic, title="Adopt web", text="Text", stories=STORIES))[0]
    running.hand(ReadyFromImport, adopts, holds_up=False)
    running.run()
    assert running.state(adopts) == "ready"
    _starts(running, other)
    assert running.state(other) == "in_progress"


def _starts(running: Running, epic: int) -> None:
    running.hand(RoomForEpic, epic)
    running.hand(CheckedAgainstMain, epic)
    running.run()


# ---- a wait ends when you say so ------------------------------------------------------------------------------------


def says(running: Running, ticket: int, text: str) -> int:
    message = running.core.chat.hand_in(Post(f"say-{ticket}-{text}", HUMAN, Place(ticket=ticket), text))
    running.run()
    return message


def told(running: Running, ticket: int) -> list[str]:
    return [one.text for one in running.core.told() if one.place == Place(ticket=ticket)]


def waits(running: Running, command: str | None) -> tuple[int, int]:
    """A half-merged epic, and the task that waits in it."""
    wait = step("Published", "wait", "", 0, command=command)
    epic = planned(running, step("Api", "merge", "api"), wait, step("Web", "merge", "web", 1))
    there = task(running, epic, "wait")
    assert told(running, there) == []  # nothing waits for it yet
    merge(running, epic, "api")
    return epic, there


@pytest.mark.rule("R7.4-12")
@pytest.mark.parametrize("command", [None, "curl registry"])
def test_you_are_told_what_a_wait_is_for_and_your_word_ends_it(running: Running, command: str | None):
    epic, wait = waits(running, command)
    (text,) = told(running, wait)
    assert "Published" in text and f"When it's there, say so in #{wait}." in text
    assert ("curl registry" in text) == (command is not None)
    (key,) = [one.key for one in running.core.told() if one.place == Place(ticket=wait)]
    says(running, wait, "It's there")
    (asked,) = running.script.asked
    assert (asked.ticket, asked.transitions, asked.given["said"]) == (wait, ("said-over",), ["It's there"])
    assert "Published" in asked.given["question"]
    assert (running.state(wait), turn(running)) == ("done", epic)
    assert running.all("SELECT role FROM result WHERE ticket = ? AND kind = 'waited'", wait) == [("owner",)]
    assert key not in [one.key for one in running.core.told()]


def test_a_wait_goes_on_when_you_say_something_else(running: Running):
    _, wait = waits(running, None)
    (key,) = [one.key for one in running.core.told() if one.place == Place(ticket=wait)]
    running.script.says["said-over"] = False
    says(running, wait, "Which registry?")
    assert running.state(wait) == "ready"
    assert key in [one.key for one in running.core.told()]  # the same one, so it isn't written again
    running.script.says["said-over"] = True
    says(running, wait, "Ah, that one. It's there")
    assert running.state(wait) == "done"


def test_the_command_does_not_wait_for_what_a_model_makes_of_your_message(running: Running):
    _, wait = waits(running, "curl registry")
    running.core.chat.hand_in(Post("said", HUMAN, Place(ticket=wait), "I'll look"))
    running.core.run_until_quiet()
    assert [question.ticket for question in running.core.questions()] == [wait]
    running.hand(WaitOver, wait)
    running.core.run_until_quiet()
    assert (running.state(wait), running.core.questions()) == ("done", [])


def test_what_you_say_while_the_epic_is_blocked_ends_the_wait_afterwards(running: Running):
    """You were told once, so it counts whenever you say it."""
    epic, wait = waits(running, None)
    running.hand(MrInterfered, epic, what="closed", by="Ben", commit=None, commits=(), repository="web")
    running.run()
    assert (running.state(epic), told(running, wait)) == ("blocked", [])
    says(running, wait, "It's there")
    assert running.state(wait) == "ready"
    running.hand(Reply, epic, role="owner", text="Open it again")
    running.run()
    assert (running.state(epic), running.state(wait)) == ("release", "done")


def test_you_say_nothing_about_a_wait_that_has_not_begun_or_is_replaced(running: Running):
    epic = an_epic(running, "api", "web", state="code_review")
    plan(running, epic, *PUBLISHED)
    old = task(running, epic, "wait")
    says(running, old, "It's there")
    plan(running, epic, *PUBLISHED)
    says(running, old, "It's really there")
    assert running.all("SELECT used_as FROM chat_message") == [(None,), (None,)]
    assert running.script.asked == []


# ---- the end --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("during", [False, True], ids=["after the last merge", "during it"])
def test_approvals_that_are_needed_while_only_a_wait_is_left_change_nothing(running: Running, during: bool):
    merges = (step("Api", "merge", "api"), step("Web", "merge", "web", 0))
    epic = planned(running, *merges, step("Announced", "wait", "", 1))
    merge(running, epic, "api")
    if during:
        begins(running, epic, "web")
        running.hand(MrApprovals, epic, sha=SHA, ok=False)
        lands(running, epic, "web")
        running.hand(MrInterfered, epic, what="closed", by="Ben", commit=None, commits=(), repository="web")
        running.run()
        running.hand(Reply, epic, role="owner", text="Go on")
        running.run()
    else:
        merge(running, epic, "web")
        running.hand(MrApprovals, epic, sha=SHA, ok=False)
    running.hand(WaitOver, task(running, epic, "wait"))
    running.run()
    assert running.state(epic) == "done"


def test_a_task_without_a_place_changes_the_first_repository(running: Running):
    """One from before there were several. What somebody merged before it was finished isn't all of it."""
    world = World()
    epic = world.epic("in_progress")
    story = world.story(epic, "in_progress")
    old = world.task(story, "release")
    world.task(story, "done", repository="web")
    running.save(world)
    running.hand(RepositoryMerged, epic, repository="api", sha="api-merged", by_hand=True, by="Ben")
    running.run()
    running.hand(MergeResult, old, ok=True, sha=SHA, merged="m-1", role="swarm")
    running.run()
    with running.store.transaction() as con:
        assert facts.load(con, epic, REPOSITORIES).in_main == frozenset()
        assert facts.load(con, epic, ("other", "api")).in_main == {"api"}
