"""Tasks from Ready to merged, and what happens when something on the way fails."""

from datetime import timedelta
from pathlib import Path

import pytest

from swarm_cafe.repo.git import GitFailed
from tests.repo.conftest import Project
from tests.runner.conftest import Opens
from tests.support.containers import Local
from tests.support.swarms import APPROVE, HAND_IN, HOLD, ONLY_CHECK, SwarmUnderTest, finds, team

LOST = 'fail {"code": -32603, "message": "API Error: 529 Overloaded", "data": {"errorKind": "overloaded"}}'
REFUSED = 'fail {"code": -32000, "message": "Authentication required"}'


def used_up(at: str) -> str:
    return f'fail {{"code": -32003, "message": "Quota exceeded", "data": {{"resetsAt": "{at}"}}}}'


def writes(name: str) -> str:
    return f"echo {name} > {name}\n{HAND_IN}"


def held(script: str, role: str = "dev_lead") -> dict[str, str]:
    """A task whose review waits until `let_go`."""
    return {"coder": script, role: f"{HOLD}\n{APPROVE}"}


def tries(there: SwarmUnderTest, task: int) -> int:
    return len(there.results(task, "failure"))


def coders(there: SwarmUnderTest) -> list[int]:
    """The tasks that a coder was started for, in this order."""
    return [row[0] for row in there.all("SELECT ticket FROM run WHERE role = 'coder' ORDER BY id")]


def begun(there: SwarmUnderTest, name: str = "begun") -> list[Path]:
    return list(there.home.worktrees.glob(f"*/*/{name}"))


def moved(there: SwarmUnderTest, epic: int, name: str) -> None:
    """Somebody else's commit on the epic's branch, made without its worktree."""
    tip = there.worktrees.tip(epic)
    blob = there.git("rev-parse", f"{tip}:check.sh")
    index = there.root / "index"
    there.git_with(index, "read-tree", tip)
    there.git_with(index, "update-index", "--add", "--cacheinfo", f"100644,{blob},{name}")
    tree = there.git_with(index, "write-tree")
    commit = there.git_with(index, "commit-tree", tree, "-p", tip, "-m", f"Add {name}")
    assert there.worktrees.advance(epic, tip, commit)


# ---- the way to the merge -------------------------------------------------------------------------------------------


def test_a_task_is_built_and_merged(opens: Opens):
    with opens(gates=ONLY_CHECK) as there:
        epic = there.epic(writes("one"))
        (task,) = there.tasks(epic)
        there.until_done(task)
        (commit,) = there.built(epic)
        assert there.one("SELECT merged FROM result WHERE ticket = ? AND kind = 'merge'", task) == commit
        assert "one" in there.files(commit)
        assert (
            there.git("log", "-1", "--format=%an %s", commit) == "Olive Owner Task 0" and there.made_by(commit) == "Ada"
        )
        there.until(lambda: not there.tick())
        assert there.git("for-each-ref", "--format=%(refname:short)", "refs/heads") == f"swarm/epic-{epic}"
        assert not [file for folder in there.home.agents.iterdir() for file in (folder / "swarm").iterdir()]
        assert f"task {task}: merged" in there.says


@pytest.mark.rule("R6.1-2")
def test_a_task_starts_after_the_one_it_builds_on(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.epic(writes("one"), f"cat one\n{writes('two')}", chained=True)
    first, second = there.tasks(epic)
    there.until(lambda: there.state(first) in ("code_review", "qa_review", "release"))
    assert there.state(second) == "ready" and there.ends(second) == []
    there.until_done(first, second)
    assert "$ cat one\none\n(exit code 0)" in there.heard(second)
    assert len(there.built(epic)) == 2


@pytest.mark.rule("R6.1-5")
def test_a_red_check_refuses_the_hand_in(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(there.epic(f"echo > bad\n{HAND_IN}\nrm bad\n{writes('one')}"))
    there.until(lambda: there.state(task) == "code_review")
    assert "Nothing is handed in, because check failed.\n\nchecking\nbad is there\n" in there.heard(task)
    assert [ok for ok, _ in there.results(task, "check")] == [0, 1]
    assert len(there.results(task, "commit")) == 1
    assert there.git("rev-list", "--count", f"origin/main..swarm/task-{task}") == "1"
    there.until(lambda: there.ends(task) == ["handed_in"])
    assert len(there.requests(task)) == 1


def test_ten_red_hand_ins_block_the_task_and_stop_the_agent(running_swarm: SwarmUnderTest):
    there = running_swarm
    script = f"echo > bad\nfor n in $(seq 12); do echo $n > n; {HAND_IN}; done; sleep 1000"
    (task,) = there.tasks(there.epic({"coder": script, "dev_lead": "swarm pass owner 'No idea'"}))
    there.until(lambda: there.ends(task) == ["interrupted"])
    assert there.state(task) == "blocked"
    assert [ok for ok, _ in there.results(task, "check")] == [0] * 10
    assert tries(there, task) == 0
    assert {"bad", "n"} <= set(there.files(f"swarm/task-{task}"))
    assert "check failed 10 times in a row" in there.results(task, "question")[0][1]


def test_red_checks_while_working_dont_count(running_swarm: SwarmUnderTest):
    there = running_swarm
    script = f"echo > bad\nfor n in $(seq 11); do swarm check; done\nrm bad\n{writes('one')}"
    (task,) = there.tasks(there.epic(script))
    there.until_done(task)
    assert there.gates(task).count(0) == 11 and there.ends(task) == ["handed_in"]


def test_check_runs_once_for_the_same_content(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(there.epic(f"echo one > one\nswarm check\n{HAND_IN}"))
    there.until_done(task)
    assert there.gates(task) == [1]


def test_check_runs_again_when_the_epic_has_moved(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.epic(held(f"echo one > one\nswarm check\n{HAND_IN}"))
    (task,) = there.tasks(epic)
    there.until_held()
    moved(there, epic, "other")
    there.let_go()
    there.until_done(task)
    assert there.gates(task) == [1, 1]
    assert {"one", "other"} <= set(there.files(there.built(epic)[-1]))


def test_files_changed_while_check_ran(opens: Opens):
    with opens(gates={"check": {"command": "test -e late || echo late > late"}}) as there:
        (task,) = there.tasks(there.epic(f"echo one > one\n{HAND_IN}\n{HAND_IN}"))
        there.until_done(task)
        assert "These files changed while check ran, so hand in again:\n- late\n" in there.heard(task)
        assert there.gates(task) == [1] and len(there.results(task, "commit")) == 1


@pytest.mark.parametrize("command", ["swarm check", HAND_IN])
def test_a_pass_doesnt_count_when_files_changed_while_check_ran(opens: Opens, command: str):
    """The first check passes only because `bad` goes away while it runs. Then the files are again as they were."""
    once = '"$SCRIPTED/once"'
    check = f"test -e {once} || {{ touch {once}; rm bad; }}; sh check.sh"
    with opens(gates={"check": {"command": check}}) as there:
        script = f"echo > bad\n{command}\necho > bad\n{HAND_IN}\nrm bad\n{writes('one')}"
        (task,) = there.tasks(there.epic(script))
        there.until_done(task)
        first, second = there.heard(task).split("$ echo > bad\n")[1:]
        assert "These files changed while check ran" in first and "again:\n- bad\n" in first
        assert "Nothing is handed in, because check failed.\n\nchecking\nbad is there\n" in second
        assert there.gates(task) == [0, 1] and len(there.results(task, "commit")) == 1
        assert "bad" not in there.files(there.commit_of(task))


@pytest.mark.parametrize("command", ["swarm check", HAND_IN])
def test_files_changed_while_a_check_ran_that_failed(opens: Opens, command: str):
    with opens(gates={"check": {"command": "test -e late || echo late > late; sh check.sh"}}) as there:
        (task,) = there.tasks(there.epic(f"echo > bad\n{command}\n{command}\nrm bad\n{writes('one')}"))
        there.until_done(task)
        first, second = there.heard(task).split(f"$ {command}\n")[1:3]
        assert "bad is there\n" in first and "\n\nThese files changed while check ran:\n- late\n" in first
        assert "bad is there\n" in second and "These files changed" not in second


def test_a_red_check_after_the_merge_sends_it_back(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.epic(held(f"{writes('left')}\nnext run\nrm left\n{writes('one')}"))
    (task,) = there.tasks(epic)
    there.until_held()
    moved(there, epic, "right")
    tip = there.worktrees.tip(epic)
    there.let_go()
    there.until(lambda: there.results(task, "merge"))
    assert there.worktrees.tip(epic) == tip
    there.until_done(task)
    told = there.requests(task)[0]
    assert "Check failed on the merged code" in told and "left and right are there" in told
    assert "one" in there.files(there.built(epic)[-1])


def test_files_changed_while_check_ran_on_the_merged_code(opens: Opens):
    """Check has passed, but not on what would be merged."""
    with opens(gates={"check": {"command": "test ! -e other || test -e late || echo late > late"}}) as there:
        epic = there.epic(held(f"{writes('one')}\nnext run\necho two > two\n{HAND_IN}\n{HAND_IN}"))
        (task,) = there.tasks(epic)
        there.until_held()
        moved(there, epic, "other")
        tip = there.worktrees.tip(epic)
        there.let_go()
        there.until(lambda: there.results(task, "merge"))
        why = "These files changed while check ran on the merged code, so its pass doesn't count: late"
        assert there.results(task, "merge") == [(0, why)]
        assert there.worktrees.tip(epic) == tip and there.gates(task) == [1]
        there.until_done(task)
        assert why in there.requests(task)[0]
        assert {"one", "two", "other", "late"} <= set(there.files(there.built(epic)[-1]))


def test_a_conflict_at_the_merge_sends_it_back(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.epic(held(f"{writes('one')}\nnext run\necho both > one\n{HAND_IN}"))
    (task,) = there.tasks(epic)
    there.until_held()
    moved(there, epic, "one")
    there.let_go()
    there.until_done(task)
    assert "The merge into the epic's branch has conflicts in one" in there.requests(task)[0]
    assert there.git("show", f"swarm/epic-{epic}:one") == "both"


# ---- how much runs --------------------------------------------------------------------------------------------------


@pytest.mark.rule("R8.3-1")
def test_never_more_coders_than_the_settings_say(opens: Opens, containers: Local):
    with opens(limits={"coders": 2}) as there:
        waits = "touch begun; while [ ! -e ../../go ]; do sleep 0.02; done; rm begun"
        tasks = [there.tasks(there.epic(f"{waits}\n{writes(name)}"))[0] for name in "abc"]
        there.until(lambda: len(begun(there)) == 2)
        for _ in range(3):
            there.tick()
        assert [there.state(task) for task in tasks] == ["in_progress", "in_progress", "ready"]
        assert len([job for job in containers.jobs if job.name.startswith("run-")]) == 2
        (there.home.worktrees / "go").touch()
        there.until_done(*tasks)


@pytest.mark.rule("R8.2-4")
def test_many_tasks_need_no_more_containers(opens: Opens, containers: Local):
    """The number of containers is that of the agents, and not of what they do."""
    coder = {"name": "Ada", "role": "coder", "provider": "scripted", "model": "one"}
    with opens(employees=[coder, *team()], gates=ONLY_CHECK) as there:
        tasks = there.tasks(there.epic(*(writes(name) for name in "abcdef")))
        there.until_done(*tasks)
        there.until(lambda: not there.tick())
        assert len([job for job in containers.jobs if job.name.startswith("run-")]) >= 6 * 3
        assert [name for name in containers.begun if name.startswith("coder-")] == ["coder-1"]
        assert len(containers.begun) == len(set(containers.begun)) and set(containers.begun) == set(containers.there)
        there.swarm.stop()
        assert containers.there == {}


def test_merges_and_coders_do_not_wait_for_each_other(opens: Opens, containers: Local):
    """The only coder is busy, so the check of the merge has one more container."""
    with opens(limits={"coders": 1}) as there:
        epic = there.epic(held(writes("one")))
        (merged,) = there.tasks(epic)
        there.until_held()
        moved(there, epic, "other")  # so check has to run again
        (busy,) = there.tasks(there.epic("touch begun; sleep 1000"))
        there.until(lambda: begun(there))
        there.let_go()
        there.until_done(merged)
        assert there.ends(busy) == [None] and there.gates(merged) == [1, 1]
        assert [name for name in containers.begun if name.startswith("coder-")] == ["coder-1", "coder-2"]


def test_with_more_tasks_than_coders_WorkFitsTheMachine(opens: Opens, containers: Local):
    with opens(limits={"coders": 2}) as there:
        tasks = [there.tasks(there.epic(writes(name)))[0] for name in "abcde"]
        most = 0

        def done() -> bool:
            nonlocal most
            most = max(most, there.one("SELECT count(*) FROM run WHERE ended IS NULL AND role = 'coder'"))
            return all(there.state(task) == "done" for task in tasks)

        there.until(done)
        assert most == 2
        assert coders(there) == tasks


def test_epics_go_in_their_order(opens: Opens):
    with opens(limits={"coders": 1}) as there:
        epics = [there.epic(writes(name)) for name in "abc"]
        there.reorder(*reversed(epics))
        tasks = [there.tasks(epic)[0] for epic in epics]
        there.until_done(*tasks)
        assert coders(there) == tasks[::-1]


def test_a_task_that_comes_back_goes_before_new_ones(opens: Opens):
    """Also when the new one's epic comes first."""
    with opens(limits={"coders": 1}) as there:
        lead = f"{finds('It is wrong', 'one', 'Make it right')}\nnext run\n{APPROVE}"
        epic = there.epic({"coder": f"{writes('one')}\nnext run\n{writes('two')}", "dev_lead": lead})
        (back,) = there.tasks(epic)
        there.until(lambda: there.results(back, "review") and there.state(back) == "in_progress")
        there.close()  # before a coder takes it again
        there.restart()
        other = there.epic(writes("new"))
        (new,) = there.tasks(other)
        there.reorder(other, epic)
        there.until_done(back, new)
        assert coders(there) == [back, back, new]


@pytest.mark.rule("R4.6-1", "R12.2-1", "R12.2-3")
def test_the_next_epic_gets_room_when_a_coder_has_nothing_to_do(opens: Opens):
    with opens(limits={"coders": 2}) as there:
        busy = there.epic("touch begun; sleep 1000")
        there.until(lambda: begun(there))
        first, second = there.agreed(), there.agreed()
        there.reorder(second, first)
        for _ in range(3):  # it hasn't started yet, so no other one gets room
            there.tick()
        assert there.all("SELECT ticket FROM result WHERE kind = 'room' ORDER BY id") == [(busy,), (second,)]


def test_the_worktree_goes_to_the_next_epic(running_swarm: SwarmUnderTest):
    there = running_swarm
    first = there.epic("touch begun; sleep 1000")
    there.until(lambda: begun(there))
    there.cancel(first)
    there.until(lambda: not there.worktrees.epics())
    (task,) = there.tasks(there.epic(writes("one")))
    there.until_done(task)
    assert not (there.home.worktrees / "2").exists()


@pytest.mark.rule("R8.3-3")
def test_nothing_runs_when_there_is_nothing_to_do(running_swarm: SwarmUnderTest, containers: Local):
    there = running_swarm
    assert not there.tick() and containers.jobs == []
    (task,) = there.tasks(there.epic("swarm ask owner Well"))
    there.until(lambda: there.ends(task) == ["asked"])
    there.until(lambda: not there.tick())
    jobs = len(containers.jobs)
    for _ in range(5):
        assert not there.tick()
    assert len(containers.jobs) == jobs and containers.left() == []


# ---- what fails -----------------------------------------------------------------------------------------------------


@pytest.mark.rule("R11.2-1", "R11.2-4")
def test_a_lost_connection_is_tried_again_and_others_go_on(running_swarm: SwarmUnderTest):
    there = running_swarm
    (failing,) = there.tasks(there.epic(f"{LOST}\nnext run\n{writes('one')}"))
    (other,) = there.tasks(there.epic(writes("other")))
    there.until_done(other)
    assert there.ends(failing) == ["failed"]
    assert there.results(failing, "failure") == [(None, "API Error: 529 Overloaded")]
    there.until(lambda: not there.tick())
    assert there.ends(failing) == ["failed"]  # not before the minute is over
    there.move_clock(1)
    there.until_done(failing)


def test_the_third_failure_makes_it_stuck(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(there.epic({"coder": LOST, "dev_lead": "swarm pass owner 'It is broken'"}))
    for minutes in (1, 5, 60):
        there.until(lambda: not there.tick())
        there.move_clock(minutes)
    there.until(lambda: not there.tick())
    assert there.ends(task) == ["failed"] * 3 and there.state(task) == "blocked"


def test_a_usage_limit_is_no_failure(running_swarm: SwarmUnderTest):
    there = running_swarm
    at = (there.clock() + timedelta(hours=2)).replace(microsecond=0)
    (task,) = there.tasks(there.epic(f"echo one > one\n{used_up(at.isoformat())}\n{HAND_IN}"))
    there.until(lambda: there.ends(task) == ["interrupted"] and not there.tick())
    assert len([line for line in there.says if "is used up" in line and line.startswith("for you: ")]) == 1
    assert tries(there, task) == 0
    there.move_clock(121)
    there.until_done(task)


def test_a_coder_of_another_provider_goes_on(opens: Opens):
    """With other tasks: the halted one stays with its coder."""
    both = [
        {"name": name, "role": "coder", "provider": provider, "model": "one"}
        for name, provider in (("Ada", "scripted"), ("Bob", "other"))
    ]
    with opens(employees=[*both, *team("other")]) as there:
        (halted,) = there.tasks(there.epic(f"{used_up('2100-01-01T00:00:00Z')}\n{writes('one')}"))
        there.until(lambda: there.ends(halted) == ["interrupted"])
        (task,) = there.tasks(there.epic(writes("two")))
        there.until_done(task)
        assert there.all("SELECT ticket, employee, provider, how FROM run WHERE role = 'coder'") == [
            (halted, "Ada", "scripted", "interrupted"),
            (task, "Bob", "other", "handed_in"),
        ]


def test_a_refused_sign_in_says_what_to_do(running_swarm: SwarmUnderTest):
    there = running_swarm
    (task,) = there.tasks(there.epic(f"{REFUSED}\n{writes('one')}"))
    there.until(lambda: there.ends(task) and not there.tick())
    (told,) = [line for line in there.says if line.startswith("for you: ")]
    assert "Sign in again under Settings, Accounts. Then everything goes on where it was." in told
    there.move_clock(600)
    there.until(lambda: not there.tick())
    assert there.ends(task) == ["interrupted"] and tries(there, task) == 0
    there.home.of.save_sign_in("scripted", "a new one")
    there.until_done(task)


def test_a_question_keeps_the_unfinished_work(running_swarm: SwarmUnderTest):
    there = running_swarm
    epic = there.epic(f"echo half > half\nswarm ask owner Well\nnext run\ncat half\n{HAND_IN}", writes("two"))
    asking, other = there.tasks(epic)
    there.until_done(other)  # it had the worktree meanwhile
    assert there.state(asking) == "blocked" and "half" not in there.files(there.built(epic)[0])
    there.answer(asking)
    there.until_done(asking)
    assert "$ cat half\nhalf\n" in there.heard(asking)
    assert {"half", "two"} <= set(there.files(there.built(epic)[-1])) and len(there.built(epic)) == 2


def test_a_cancelled_task_stops_its_agent_first(opens: Opens, containers: Local):
    """The next one only starts when the agent is gone."""
    with opens(limits={"coders": 1}) as there:
        first = there.epic("echo half > half\ntouch begun; sleep 1000")
        (task,) = there.tasks(first)
        there.until(lambda: begun(there))
        (other,) = there.tasks(there.epic(writes("two")))
        there.cancel(first)
        left: list[list[int]] = []
        there.at = lambda point: left.append(containers.left()) if point == "taken" else None
        there.until_done(other)
        assert left and not any(left)
        assert there.state(task) == "cancelled" and there.ends(task) == ["interrupted"]
        assert there.results(task, "failure") == []


def test_docker_stops_while_agents_work(running_swarm: SwarmUnderTest, containers: Local):
    there = running_swarm
    scripts = [f"touch begun; sleep 1000\nnext run\nrm -f begun\n{writes(name)}" for name in "ab"]
    tasks = [there.tasks(there.epic(script))[0] for script in scripts]
    there.until(lambda: len(begun(there)) == 2)
    containers.broken = True
    containers.clean()
    there.until(lambda: not there.tick())
    assert [there.ends(task) for task in tasks] == [["failed"]] * 2
    assert "its container broke" in there.results(tasks[0], "failure")[0][1]
    there.move_clock(1)
    there.until(lambda: not there.tick())
    assert "it isn't running. Start Docker" in there.results(tasks[0], "failure")[1][1]
    containers.broken = False
    there.move_clock(5)
    there.until_done(*tasks)


def test_a_run_whose_container_dies_is_tried_again_in_a_new_one(running_swarm: SwarmUnderTest, containers: Local):
    there = running_swarm
    (task,) = there.tasks(there.epic(f"touch begun; sleep 1000\nnext run\nrm begun\n{writes('one')}"))
    there.until(lambda: begun(there))
    containers.there["coder-1"].die()
    there.until(lambda: there.ends(task) == ["failed"])
    assert "its container broke" in there.results(task, "failure")[0][1]
    there.move_clock(1)
    there.until_done(task)
    assert there.ends(task) == ["failed", "handed_in"]
    assert [name for name in containers.begun if name.startswith("coder-")] == ["coder-1", "coder-2"]


def test_docker_stops_during_a_merge(running_swarm: SwarmUnderTest, containers: Local):
    """That says nothing about the task, so it isn't sent back."""
    there = running_swarm
    epic = there.epic(held(writes("one"), "qa_lead"))
    (task,) = there.tasks(epic)
    there.until_held()
    moved(there, epic, "other")
    containers.broken = True
    there.let_go()
    there.until(lambda: there.results(task, "failure"))
    containers.broken = False
    assert there.state(task) == "release"
    there.move_clock(1)
    there.until_done(task)
    assert there.ends(task) == ["handed_in"]


def test_an_unknown_error_in_a_merge_is_a_failed_try(running_swarm: SwarmUnderTest, monkeypatch: pytest.MonkeyPatch):
    """Else the same merge would begin again at once, and without an end."""
    there = running_swarm
    (task,) = there.tasks(there.epic(writes("one")))
    asked: list[int] = []

    def breaks(epic: int, task: int, title: str) -> None:
        asked.append(task)
        raise ValueError("no such thing")

    with monkeypatch.context() as patched:
        patched.setattr(there.worktrees, "merge", breaks)
        there.until(lambda: asked and not there.tick())
    bug = "swarm.cafe has a bug: ValueError: no such thing"
    assert there.results(task, "failure") == [(None, bug)] and asked == [task]
    assert there.state(task) == "release" and f"task {task}: {bug}" in there.says
    there.says[:] = [line for line in there.says if bug not in line]
    there.move_clock(1)
    there.until_done(task)


def test_a_merged_task_whose_branch_stays_is_merged(running_swarm: SwarmUnderTest, monkeypatch: pytest.MonkeyPatch):
    there = running_swarm
    (task,) = there.tasks(there.epic(writes("one")))

    def breaks(task: int) -> None:
        raise GitFailed("no space left")

    with monkeypatch.context() as patched:
        patched.setattr(there.worktrees, "drop_task", breaks)
        there.until(lambda: there.state(task) == "done" and not there.tick())
    assert there.results(task, "failure") == []
    said = [line for line in there.says if line.startswith(f"task {task}: ")]
    assert [line for line in said if " starts, " not in line] == [
        f"task {task}: handed in",
        f"task {task}: the dev lead approved it",
        f"task {task}: the QA lead approved it",
        f"task {task}: merged, but its branch couldn't be removed. The next start tries it again. no space left",
    ]
    assert there.worktrees.tasks() == [task]
    there.close()
    there.restart()
    assert there.worktrees.tasks() == []


def test_a_protected_file_is_refused(running_swarm: SwarmUnderTest, project: Project):
    there = running_swarm
    script = f"echo no > docs/design/T1.md\n{HAND_IN}\ngit show HEAD:docs/design/T1.md > docs/design/T1.md"
    (task,) = there.tasks(there.epic(f"{script}\n{writes('one')}"))
    there.until_done(task)
    assert "docs/design/T1.md is protected" in there.heard(task) and there.gates(task) == [1]


def test_plans_and_answers_use_the_same_worktree_one_after_the_other(running_swarm: SwarmUnderTest):
    there = running_swarm
    planned = there.agreed()
    there.until(lambda: there.tasks(planned))
    asks = 'swarm ask dev-lead "Which one?"'
    (task,) = there.tasks(there.epic(f"{asks}\nnext run\n{asks}\nnext run\n{HAND_IN}"))
    there.until(lambda: there.ends(task).count("asked") == 2 and there.state(task) != "blocked")
    there.until(lambda: not there.tick())
    assert [path.name for path in there.home.worktrees.glob("read-*")] == ["read-1"]
