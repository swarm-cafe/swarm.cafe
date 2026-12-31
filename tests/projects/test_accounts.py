"""An account that is used up or refused: everybody who works with it is halted, in all projects, and goes on later as
if nothing had happened.
"""

import json
import re
import threading
from collections.abc import Generator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from swarm_cafe.home import remove_folder
from swarm_cafe.projects.accounts import BETWEEN
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.runner.halting import PAUSED
from swarm_cafe.store.db import reading
from swarm_cafe.store.versions import SHARED_CHAIN
from tests.repo.conftest import Project
from tests.runner.conftest import each_kill
from tests.support.containers import Local
from tests.support.projects import OneOfThem, Together, together
from tests.support.swarms import APPROVE, HAND_IN, HOLD, USUAL, SwarmUnderTest, does, says, swarm, team

USED_UP = f"fail {json.dumps({'code': -32003, 'message': "You've hit your session limit"})}"
REFUSED = 'fail {"code": -32000, "message": "Authentication required"}'
BUILD = f"echo 1 > one\n{HAND_IN}"
HELD = f"echo half > half\n{HOLD}\n{HAND_IN}"
ANOTHER = "the sign-in of another account"


@pytest.fixture
def there(tmp_path: Path) -> Generator[Together]:
    with together(tmp_path, "api", "shop") as swarm:
        yield swarm


def until_reset(there: Together, hours: float = 2) -> str:
    """A line of a script: the limit is reached, and it resets then."""
    at = (there.clock() + timedelta(hours=hours)).replace(microsecond=0).isoformat()
    return f"fail {json.dumps({'code': -32003, 'message': 'Quota exceeded', 'data': {'resetsAt': at}})}"


def quiet(there: Together) -> None:
    there.until(lambda: not there.tick())


def halts(there: Together, one: OneOfThem, ticket: int) -> None:
    there.until(lambda: one.ends(ticket)[-1:] == ["interrupted"])
    quiet(there)


def halted(there: Together, line: str = USED_UP, name: str = "shop") -> tuple[OneOfThem, int, int]:
    """The coder of an epic there is halted, in the middle of its work. Gives back the epic and the task too."""
    one = there[name]
    epic = one.epic(f"echo half > half\n{line}\necho rest > rest\n{HAND_IN}")
    (task,) = one.tasks(epic)
    halts(there, one, task)
    return one, epic, task


def why(one: SwarmUnderTest, task: int, run: int) -> str:
    """How the file of this run says that it ended."""
    files = one.all("SELECT file FROM run WHERE ticket = ? AND role = 'coder' ORDER BY id", task)
    ends = [line for line in Path(files[run][0]).read_text().splitlines() if '"swarm": "ended"' in line]
    return json.loads(ends[run if len(ends) > 1 else 0])["why"]


def went_on(one: SwarmUnderTest, task: int) -> bool:
    """It ended with its first session, and did nothing twice."""
    heard = one.heard(task)
    return one.ends(task) == ["interrupted", "handed_in"] and heard.count("$ echo half") == 1


# ---- halting --------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R11.2-2")
def test_all_agents_of_the_account_halt_in_all_projects(there: Together):
    """Also those that wait for nothing, and a question for a model."""
    api, shop = there["api"], there["shop"]
    epic = api.epic(HELD)
    api.until_held()
    (held,) = api.tasks(epic)
    api.you("#general", f"Who knows it?\n\n{says('wait')}")
    there.until(lambda: api.all("SELECT 1 FROM run WHERE chat = 'call' AND how IS NULL"))
    _, _, task = halted(there)
    there.until(lambda: api.ends(held) == ["interrupted"])
    quiet(there)
    assert shop.ends(task) == ["interrupted"]
    assert api.all("SELECT how FROM run WHERE chat = 'call'") == [("interrupted",)]
    assert there.machine("api").left() == there.machine("shop").left() == [] == there.machine(None).left()
    before = [len(there.machine(name).jobs) for name in ("api", "shop", None)]
    later = shop.epic(BUILD)
    for _ in range(10):
        there.tick()
    assert shop.ends(shop.tasks(later)[0]) == []  # nothing new begins with it either
    assert [len(there.machine(name).jobs) for name in ("api", "shop", None)] == before


@pytest.mark.rule("R11.2-2")
def test_who_works_with_another_one_goes_on(tmp_path: Path):
    ada, bob = (
        {"name": name, "role": "coder", "provider": provider, "model": "one"}
        for name, provider in (("Ada", "scripted"), ("Bob", "other"))
    )
    with together(tmp_path, "shop", employees=[ada, bob, *team("other")]) as there:
        shop, epic, task = halted(there)
        other = shop.epic(BUILD)
        there.until(lambda: shop.state(other) == "done")
        assert shop.ends(task) == ["interrupted"] and shop.state(epic) == "in_progress"
        assert shop.all("SELECT employee FROM run WHERE role = 'coder'") == [("Ada",), ("Bob",)]


@pytest.mark.rule("R11.2-2")
def test_no_try_is_used_up(there: Together):
    """However often it happens."""
    lines = "\n".join(until_reset(there, hours) for hours in (1, 2, 3, 4))
    shop = there["shop"]
    epic = shop.epic(f"echo half > half\n{lines}\n{HAND_IN}")
    (task,) = shop.tasks(epic)
    for times in range(1, 5):
        there.until(lambda times=times: shop.ends(task) == ["interrupted"] * times)
        quiet(there)
        there.clock.ahead += there.minutes(61)
    there.until(lambda: shop.state(epic) == "done")
    assert shop.ends(task) == ["interrupted"] * 4 + ["handed_in"]
    assert shop.results(task, "failure") == [] and shop.heard(task).count("$ echo half") == 1


def test_the_pause_does_not_count_as_time(there: Together):
    """But what it had worked before does."""
    shop = there["shop"]
    epic = shop.epic(f"{HOLD}\n{until_reset(there, 30)}\nsleep 600")
    shop.until_held()
    (task,) = shop.tasks(epic)
    there.clock.ahead += there.minutes(40)
    shop.let_go()
    halts(there, shop, task)
    there.clock.ahead += there.minutes(30 * 60)
    there.until(lambda: shop.ends(task) == ["interrupted", None])
    there.until(lambda: len(shop.requests(task)) == 2)
    for _ in range(5):
        there.tick()
    assert shop.ends(task) == ["interrupted", None]
    there.clock.ahead += there.minutes(21)
    there.until(lambda: shop.ends(task)[1] == "failed")
    assert why(shop, task, 1) == "the time was up after 60 minutes"
    shop.cancel(epic)


def test_a_halted_coder_takes_no_place_but_keeps_its_worktree(tmp_path: Path):
    ada, bob = (
        {"name": name, "role": "coder", "provider": provider, "model": "one"}
        for name, provider in (("Ada", "scripted"), ("Bob", "other"))
    )
    employees = [ada, bob, *team("other")]
    with together(tmp_path, "shop", employees=employees, limits={"coders": 1}) as there:
        shop = there["shop"]
        epic = shop.epic(f"echo half > half\n{USED_UP}\n{HAND_IN}", BUILD)
        first, second = shop.tasks(epic)
        halts(there, shop, first)
        other = shop.epic(BUILD)
        there.until(lambda: shop.state(other) == "done")  # with the only place
        assert shop.ends(second) == [] and shop.ends(first) == ["interrupted"]
        (half,) = there.home.project("shop").worktrees.rglob("half")
        assert half.read_text() == "half\n"
        there.home.save_sign_in("scripted", ANOTHER)
        there.until(lambda: shop.state(epic) == "done")
        assert went_on(shop, first)


def test_a_gate_goes_on(tmp_path: Path):
    """Its result is there when the agent goes on, and it isn't run again."""
    with together(tmp_path, "api", "shop", gates={**USUAL, "check": {"command": HOLD}}) as there:
        shop, api = there["shop"], there["api"]
        epic = shop.epic(f"echo half > half\nswarm check\n{HAND_IN}")
        shop.until_held()
        (task,) = shop.tasks(epic)
        refused = api.tasks(api.epic(USED_UP))[0]
        there.until(lambda: api.ends(refused) == ["interrupted"])
        for _ in range(10):
            there.tick()
        assert shop.ends(task) == [None] and there.machine("shop").left() != []  # only its gate runs
        shop.let_go()
        halts(there, shop, task)
        assert shop.gates(task) == [1]
        there.home.save_sign_in("scripted", ANOTHER)
        there.until(lambda: shop.ends(task) == ["interrupted", "handed_in"])
        assert "What ran on meanwhile has ended" in shop.requests(task)[1]
        assert "`check` passed" in shop.requests(task)[1] and shop.gates(task) == [1]
        api.cancel(api.one("SELECT epic FROM ticket WHERE id = ?", refused))


# ---- what you're told -----------------------------------------------------------------------------------------------


@pytest.mark.rule("R11.2-2")
def test_one_message_in_help_for_all(there: Together):
    line = until_reset(there)
    api, shop = there["api"], there["shop"]
    tasks = [(one, one.tasks(one.epic(f"{line}\n{BUILD}"))[0]) for one in (api, shop)]
    for one, task in tasks:
        there.until(lambda one=one, task=task: one.ends(task) == ["interrupted"])
    quiet(there)
    for one, task in tasks:  # one can be halted by the other's limit before it reaches its own, which has reset later
        (one.home.caches / "scripted" / f"script-{task}-coder").write_text(BUILD)
    (told,) = there.told()
    assert told.startswith("The account for scripted is used up since ") and "in all projects" in told
    assert re.search(r"goes on by itself when the limit resets, at (\S+ )?\d\d:\d\d\.", told)
    assert "load it up" in told and "Settings, Accounts" in told
    assert api.said("#general") == shop.said("#general") == []
    there.restart()
    quiet(there)
    assert there.told() == [told]
    there.clock.ahead += there.minutes(121)
    there.until(
        lambda: all(there[name].state(task) == "done" for name, (_, task) in zip(("api", "shop"), tasks, strict=True))
    )
    assert there.told() == [told]


def test_damaged_sign_ins_are_told_once_for_all(there: Together):
    file = next(file for file in there.home.folder.parent.rglob("sign-ins.json"))
    right = file.read_text()
    file.write_text("{")
    epics = [(there[name], there[name].epic(BUILD)) for name in ("api", "shop")]
    quiet(there)
    (told,) = there.told()
    assert "sign-ins.json" in told and not re.search(r"\b(swarmcafe|gh) [a-z<]", told)  # you do it on the website
    file.write_text(right)
    there.until(lambda: all(one.state(epic) == "done" for one, epic in epics))
    assert there.told() == [told]


# ---- going on -------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R11.2-2")
def test_it_goes_on_after_the_reset(there: Together):
    shop, epic, task = halted(there, until_reset(there))
    there.clock.ahead += there.minutes(110)
    quiet(there)
    assert shop.ends(task) == ["interrupted"]
    there.clock.ahead += there.minutes(11)
    there.until(lambda: shop.state(epic) == "done")
    assert went_on(shop, task)
    assert not list(there.home.project("shop").halted.iterdir())


@pytest.mark.rule("R11.2-2", "R1.2-5")
def test_it_goes_on_after_another_sign_in(there: Together):
    shop, epic, task = halted(there)
    there.sign_in()  # the same one again
    quiet(there)
    assert shop.ends(task) == ["interrupted"]
    there.home.save_sign_in("scripted", ANOTHER)
    there.until(lambda: shop.state(epic) == "done")
    assert went_on(shop, task)


@pytest.mark.rule("R11.2-2")
def test_it_goes_on_after_loading_up(there: Together):
    """A small request to the same model notices it, one each 15 minutes."""
    there.home.save_sign_in("scripted", "used-up")
    shop, epic, task = halted(there)

    def asked() -> int:
        return len(list(there.home.trials.glob("account-*")))

    def has_answered() -> bool:
        return not any(one.name == "account scripted" for one in threading.enumerate())

    there.clock.ahead += BETWEEN - timedelta(minutes=2)
    quiet(there)
    assert asked() == 0
    there.clock.ahead += timedelta(minutes=3)
    there.until(lambda: asked() == 1 and has_answered())  # else it could still find the account loaded up
    for _ in range(20):
        there.tick()
    assert asked() == 1 and shop.ends(task) == ["interrupted"]
    loaded = there.home.project("agents").caches / "scripted" / "loaded-up"
    loaded.touch()
    there.clock.ahead += BETWEEN + timedelta(minutes=1)
    there.until(lambda: shop.state(epic) == "done")
    assert asked() == 2 and went_on(shop, task) and len(there.told()) == 1


@pytest.mark.rule("R11.2-2")
def test_a_refused_sign_in_needs_a_new_one(there: Together):
    shop, epic, task = halted(there, REFUSED)
    (told,) = there.told()
    assert "The sign-in for scripted is refused" in told and "Settings, Accounts" in told
    there.clock.ahead += timedelta(days=2)
    quiet(there)
    there.restart()
    quiet(there)
    shop = there["shop"]
    assert shop.ends(task) == ["interrupted"] and not list(there.home.trials.glob("account-*"))
    there.home.save_sign_in("scripted", ANOTHER)
    there.until(lambda: shop.state(epic) == "done")
    assert went_on(shop, task) and there.told() == [told]


def test_halted_ones_come_first(tmp_path: Path):
    with together(tmp_path, "shop", limits={"coders": 1}) as there:
        shop, epic, task = halted(there)
        other = shop.epic(BUILD)
        shop.reorder(other, epic)
        quiet(there)
        there.home.save_sign_in("scripted", ANOTHER)
        there.until(lambda: shop.state(epic) == shop.state(other) == "done")
        coders = shop.all("SELECT ticket FROM run WHERE role = 'coder' ORDER BY id")
        assert coders == [(task,), (task,), (shop.tasks(other)[0],)]


def test_it_is_told_about_the_pause(there: Together):
    """And its request isn't said again."""
    shop, _, task = halted(there)
    there.home.save_sign_in("scripted", ANOTHER)
    there.until(lambda: shop.ends(task) == ["interrupted", "handed_in"])
    first, second = shop.requests(task)
    assert f"# Task {task}:" in first and f"# Task {task}:" not in second
    assert second.startswith(PAUSED) and "may have stopped half way" in second and "Don't repeat" in second
    kinds = [line["method"] for line in shop.lines(task) if line.get("method", "").startswith("session/")]
    assert kinds.count("session/new") == 1


def test_no_sign_in_is_kept(there: Together):
    """Also when the agent has written it into its session."""
    shop = there["shop"]
    epic = shop.epic(f'echo "it is $SCRIPTED_SIGN_IN"\n{HOLD}\n{HAND_IN}')
    shop.until_held()
    (task,) = shop.tasks(epic)
    there["api"].epic(USED_UP)
    halts(there, shop, task)
    kept = [file.read_text() for file in there.home.project("shop").halted.rglob("*") if file.is_file()]
    assert kept and not any('a \\"secret\\" of Ada' in text or 'a "secret" of Ada' in text for text in kept)


def test_it_survives_a_restart(there: Together):
    shop, epic, task = halted(there, until_reset(there))
    there.restart()
    quiet(there)
    shop = there["shop"]
    assert shop.ends(task) == ["interrupted"]
    there.clock.ahead += there.minutes(121)
    there.until(lambda: shop.state(epic) == "done")
    assert went_on(shop, task)


@pytest.mark.parametrize("what", ["all", "state", "session", "home", "worktree"])
def test_a_session_that_is_lost_starts_over(there: Together, what: str, monkeypatch: pytest.MonkeyPatch):
    """From the worktree, and the file of its run says it."""
    shop = there["shop"]
    epic = shop.epic(f"echo half >> half\n{USED_UP}\nsleep 600\nnext run\ntest -e half && echo more >> half\n{HAND_IN}")
    (task,) = shop.tasks(epic)
    halts(there, shop, task)
    (kept,) = there.home.project("shop").halted.iterdir()
    lost = {
        "all": [file for file in kept.rglob("*") if file.is_file()],
        "state": [kept / "state.json"],
        "session": [file for file in (kept / "home" / ".claude").rglob("*") if file.is_file()],
        "home": [],
        "worktree": [],
    }[what]
    for file in lost:
        file.unlink()
    if what == "home":  # it can't be put back
        remove_folder(kept / "home")
    if what == "worktree":

        def fails(folder: Path) -> bool:
            raise GitFailed("Git can't look at it")

        monkeypatch.setattr(shop.worktrees, "is_still_there", fails)
    there.home.save_sign_in("scripted", ANOTHER)
    there.until(lambda: shop.state(epic) == "done")
    said = "".join(
        Path(file).read_text() for (file,) in shop.all("SELECT DISTINCT file FROM run WHERE ticket = ?", task)
    )
    assert "its session couldn't be continued, so the work starts over" in said
    assert shop.ends(task)[-1] == "handed_in" and shop.results(task, "failure") == []
    assert there.projects["shop"].git("show", "main:half") == "half\nmore"
    assert not list(there.home.project("shop").halted.iterdir())


def test_a_lost_session_leaves_the_worktree_to_who_has_it(there: Together):
    """Nothing says any more that it only answered a question, while a review in the same epic is halted in there."""
    shop = there["shop"]
    asks = f"swarm ask qa_lead 'Which colour?'\nnext run\necho blue > colour\n{HAND_IN}"
    answers = "sleep 600\nnext run\nswarm answer Blue\nnext run\nas usual"
    reviews = f"echo half > half\n{HOLD}\n{USED_UP}\ncat half && {APPROVE}"
    epic = shop.epic({"coder": asks, "qa_lead": answers}, {"coder": BUILD, "dev_lead": reviews})
    first, second = shop.tasks(epic)
    shop.until_held()
    there.until(lambda: shop.ends(first, "qa_lead") == [None] and shop.requests(first, role="qa_lead"))
    shop.let_go()
    there.until(lambda: shop.ends(second, "dev_lead") == shop.ends(first, "qa_lead") == ["interrupted"])
    quiet(there)
    run = shop.one("SELECT id FROM run WHERE role = 'qa_lead' AND ticket = ?", first)
    (there.home.project("shop").halted / str(run) / "state.json").unlink()
    there.home.save_sign_in("scripted", ANOTHER)
    there.until(lambda: shop.state(epic) == "done")
    assert shop.ends(second, "dev_lead") == ["interrupted", "handed_in"]


def test_cancelled_meanwhile(there: Together):
    shop, epic, task = halted(there)
    shop.cancel(epic)
    quiet(there)
    assert shop.state(task) == "cancelled" and not list(there.home.project("shop").halted.iterdir())
    there.home.save_sign_in("scripted", ANOTHER)
    quiet(there)
    assert shop.ends(task) == ["interrupted"]


def test_a_question_to_a_model_is_asked_again(there: Together):
    shop = there["shop"]
    asks = says(USED_UP, "{}")
    message = f"Who knows it?\n\nwakes: ada\n\n{does('swarm message {here} Me')}\n\n{asks}"
    shop.you("#general", message)
    there.until(lambda: shop.all("SELECT how FROM run WHERE chat = 'call'") == [("interrupted",)])
    quiet(there)
    assert len(there.told()) == 1
    there.home.save_sign_in("scripted", ANOTHER)
    there.until(lambda: len(shop.all("SELECT 1 FROM run WHERE chat = 'call' AND how = 'handed_in'")) == 1)
    assert not shop.all("SELECT 1 FROM run WHERE how = 'failed'")


@pytest.mark.rule("R11.2-2")
def test_an_employee_in_the_chat_goes_on(there: Together):
    """It answers once, and what came meanwhile is a session of its own."""
    shop = there["shop"]
    shop.you("#general", f"@ada\n{does(f'swarm message {{here}} One\n{USED_UP}\nswarm message {{here}} Two')}")
    there.until(lambda: len(shop.sessions("Ada")) == 1 and shop.said("#general")[-1][1] == "One")
    quiet(there)
    shop.you("#general", f"@ada\n{does('swarm message {here} Three')}")
    quiet(there)
    assert [text for who, text in shop.said("#general") if who == "Ada"] == ["One"]
    there.home.save_sign_in("scripted", ANOTHER)
    there.until(lambda: any(text == "Three" for _, text in shop.said("#general")))
    quiet(there)
    assert [text for who, text in shop.said("#general") if who == "Ada"] == ["One", "Two", "Three"]
    assert len(shop.sessions("Ada")) == 3


# ---- agents of no team ----------------------------------------------------------------------------------------------


@pytest.mark.rule("R11.2-2", "R1.2-5")
def test_the_assistant_halts_too(there: Together):
    message = there.asks(f"What is it?\n{does(f'swarm projects\n{USED_UP}\nswarm reply {{here}} Back')}")
    there.until(lambda: len(there.told()) == 1)
    quiet(there)
    assert ("assistant", "Back") not in there.thread(message)
    there.home.save_sign_in("scripted", ANOTHER)
    there.until(lambda: ("assistant", "Back") in there.thread(message))
    assert there.heard().count("$ swarm projects") == 1


@pytest.mark.parametrize("what", ["home", "used", "worked"])
def test_the_assistant_starts_over_when_its_session_cannot_be_put_back(there: Together, what: str):
    script = f"swarm projects\n{USED_UP}\nsleep 600\nnext run\nswarm reply {{here}} Back"
    message = there.asks(f"What is it?\n{does(script)}")
    there.until(lambda: len(there.told()) == 1)
    quiet(there)
    kept = there.home.help_halted
    if what == "home":
        remove_folder(kept / "home")
    else:  # its file can be read, but not all of it is there
        state = json.loads((kept / "state.json").read_text())
        del state[what]
        (kept / "state.json").write_text(json.dumps(state))
    there.home.save_sign_in("scripted", ANOTHER)
    there.until(lambda: ("assistant", "Back") in there.thread(message))
    assert not [line for line in there.says if "couldn't answer" in line]  # that would be a failed try
    assert not there.home.help_halted.exists()


@pytest.mark.rule("R11.2-2", "R1.2-5")
def test_the_import_agent_halts_too(there: Together):
    web = Project(there.root / "web")
    web.save({"check.sh": "true\n", "verify.sh": "true\n"}, "a check")
    given = json.dumps({"check": "sh web/check.sh", "verify": "sh web/verify.sh", "requirements": "Nothing."})
    tries = f'printf %s \'{given}\' > "$HOME/import.json"\nswarm try "$HOME/import.json"'
    there.imports(web, name="web", script=f"echo begun\n{USED_UP}\n{tries}")
    there.until(lambda: "waits for an account" in (there.shown("web").why or ""))
    quiet(there)
    assert there.states()["web"] == "importing"
    there.home.save_sign_in("scripted", ANOTHER)
    there.until(lambda: there.states()["web"] == "ready")
    assert there.heard_in_import("web").count("$ echo begun") == 1


# ---- killed ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("point", each_kill(["session kept", "halted", "goes on"], "halted"))
def test_killed_while_it_halts_or_goes_on(tmp_path: Path, point: str):
    containers, project = Local(), Project(tmp_path / "project")
    try:
        with swarm(tmp_path, project, containers=containers, says=[]) as there:
            epic = there.epic(f"echo half >> half\n{USED_UP}\n{HAND_IN}\nnext run\n{HAND_IN}")
            (task,) = there.tasks(epic)
            if point == "goes on":
                there.until(lambda: there.ends(task) == ["interrupted"])
                there.home.of.save_sign_in("scripted", ANOTHER)
            there.kill(point)
            there.restart()
            there.home.of.save_sign_in("scripted", ANOTHER)
            there.until_done(task)
            assert there.results(task, "failure") == []
            assert there.git("show", f"{there.commit_of(task)}:half") == "half"
            if point == "halted":
                assert went_on(there, task)
            there.until(lambda: not there.tick())
            assert not list(there.home.halted.iterdir())
        assert containers.left() == []
    finally:
        containers.clean()


def test_what_was_saved_is_there_after_a_restart(there: Together):
    """`swarm accounts` and the website read it from there."""
    halted(there, REFUSED)
    there.close()

    def saved() -> list[tuple[Any, ...]]:
        with reading(there.home.shared_database, SHARED_CHAIN) as con:
            return [tuple(row) for row in con.execute("SELECT provider, reason, until FROM account")]

    assert saved() == [("scripted", "sign_in", None)]
    there.open()
    there.home.save_sign_in("scripted", ANOTHER)
    quiet(there)
    assert saved() == []
