"""Whole epics that don't go straight to main: what goes wrong inside of them, and what happens outside meanwhile.

You say each wish and your yes as the website does, so everything from there on is the swarm's. What happens
outside is decided anew after each turn, from what is saved and what the project's remote has. So nothing gets lost
and nothing happens twice when the swarm is killed at any moment, which `killed_everywhere` does.
"""

import json
import os
import pickle
import re
import signal
import sqlite3
import subprocess
import sys
import threading
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from checks import stamp
from swarm_cafe import letters
from swarm_cafe.chat.chat import Post
from swarm_cafe.chat.team import GENERAL, HUMAN, PRODUCT
from swarm_cafe.home import write_whole
from swarm_cafe.runner.swarm import CRASHED
from swarm_cafe.workflow.types import OWNER
from tests.repo.conftest import Project
from tests.support.swarms import APPROVE, HAND_IN, HOLD, ONLY_CHECK, SwarmUnderTest, does, finds, gives, plan, says
from tests.support.world import TABLES

DONE, CANCELLED = "done", "cancelled"
FIXED = "swarm hand-in --message 'Put it right'"  # there is no rule in a follow-up
PAGE = "docs/design/T1.md"  # it's protected
AS_USUAL = "\nnext run\nas usual"
BREAKS = f"echo no > broken\n{HAND_IN}"  # check doesn't see that, but the whole suite does
FAILS = 'fail {"code": -32603, "message": "Something new"}'
WRONG = finds("It's wrong", "all of it", "Make it right")
YES = f"Yes, merge it\n\n{says({'changes-wanted': False})}"
NOT_YET = f"Not yet, it has to be blue\n\n{says({'approved': False})}"


@dataclass(frozen=True)
class Detour:
    epics: tuple[str, ...]  # your wishes, with what each role does (scripted_agent.py)
    during: Callable[[SwarmUnderTest], None]  # after each turn
    ends: Mapping[int, str]  # the last state of each epic. The first one is 1
    moves: tuple[str, ...]  # transitions that some ticket has to take, else it wasn't this detour
    failures: int = 0  # so many tries fail
    files: Mapping[str, str | None] = field(default_factory=dict[str, str | None])  # in main. None: it isn't there
    settings: Mapping[str, Any] = field(default_factory=dict[str, Any])
    ready: Callable[[SwarmUnderTest], bool] = lambda there: True  # whether you agree to an epic in Backlog now


def wish(title: str, **scripts: str) -> str:
    """`coder` is what the coder of the story does, `epic_coder` that of its follow-ups, and so on."""
    levels = ("epic", "story", "task")

    def named(name: str) -> str:
        level, _, role = name.partition("_")
        return f"{level} {role}" if level in levels else name

    return "\n\n".join([title, *(f"```script {named(name)}\n{lines}\n```" for name, lines in scripts.items())])


# ---- what happens outside -------------------------------------------------------------------------------------------


def epics(there: SwarmUnderTest) -> list[int]:
    return [row[0] for row in there.all("SELECT id FROM ticket WHERE level = 'epic' ORDER BY id")]


def tell_once(there: SwarmUnderTest, text: str, ticket: int | None = None, channel: str = PRODUCT) -> None:
    """On that ticket, or as a new thread in this channel."""
    query = "SELECT 1 FROM chat_message WHERE author = ? AND text = ? AND ticket IS ?"
    waiting = [letters.unpacked(letter) for letter in letters.read(there.home.chat)]
    known = [(one.text, one.place.ticket) for one in waiting if isinstance(one, Post)]
    if (text, ticket) not in known and not there.all(query, HUMAN, text, ticket):
        there.you(f"#{channel if ticket is None else ticket}", text)


def folder(there: SwarmUnderTest, repository: str = "shop") -> Project:
    """Its owner's, which is the remote too."""
    (address,) = [one.address for one in there.settings.repositories if one.name == repository]
    return Project.at(Path(urlsplit(address).path).parent, address)


def commit_once(there: SwarmUnderTest, files: dict[str, str], message: str, repository: str = "shop") -> None:
    """On main, while no epic is being merged there: none is in Release, or it waits between two merges."""
    project = folder(there, repository)
    if message not in project.git("log", "--format=%s", "main").split("\n"):
        assert "release" not in there.states().values() or there.core.sending("merge") == []
        project.save(files, message)


def nothing(there: SwarmUnderTest) -> None:
    pass


def main_gets(files: dict[str, str]) -> Callable[[SwarmUnderTest], None]:
    """While the first epic is being built."""

    def during(there: SwarmUnderTest) -> None:
        if there.states().get(1) == "in_progress" and there.moves(1).count("built") == 0:
            commit_once(there, files, "On main")

    return during


# A suite that waits until main has moved. Each process of it has its own file, so one that was killed doesn't count
_HELD_UP = 'touch "$SCRIPTED/suite-$$"; while [ ! -e "$SCRIPTED/go-$$" ]; do sleep 0.02; done; sh verify.sh'


def _main_moves_twice(there: SwarmUnderTest) -> None:
    """The second time while the whole suite runs. After a kill it runs on that main, so then it moves once more."""
    main_gets({"main.txt": "main's\n"})(there)
    folder_of_suite = there.home.ci_caches / "scripted"  # it has folders of its own
    for file in folder_of_suite.glob("suite-*"):
        number = file.name.removeprefix("suite-")
        if not Path("/proc", number).exists() or (go := folder_of_suite / f"go-{number}").exists():
            continue
        if "main-moved" not in there.moves(1):
            commit_once(there, {f"more-{number}.txt": "main's\n"}, f"On main during {number}")
        go.touch()


def _approves(there: SwarmUnderTest) -> None:
    if there.states().get(1) == "blocked":
        tell_once(there, YES, 1)


def _wants_changes_first(there: SwarmUnderTest) -> None:
    if there.states().get(1) == "blocked":
        tell_once(there, NOT_YET if there.moves(1).count("needs-approval") == 1 else YES, 1)


def cancels(ticket: int) -> Callable[[SwarmUnderTest], None]:
    """While a coder works on it."""

    def during(there: SwarmUnderTest) -> None:
        if "in_progress" in [there.states()[task] for task in there.tasks(1)]:
            tell_once(there, wish("I don't need it", product_manager=f"swarm cancel {ticket} 'Nobody needs it'"))

    return during


def _answers_the_question(there: SwarmUnderTest) -> None:
    for one in there.core.waiting():
        if one.role == OWNER and there.state(one.ticket) == "blocked":
            tell_once(there, "Like this", one.ticket)


def _accepts_the_findings(there: SwarmUnderTest) -> None:
    if there.states().get(1) == "blocked":
        tell_once(there, f"Leave those, they don't matter\n\n{says({'answered': False})}", 1)


def _cancels_in_release(there: SwarmUnderTest) -> None:
    if there.states().get(1) == "release":
        tell_once(there, wish("I don't need it", product_manager="swarm cancel 1 'Nobody needs it'"))


def _cancels_while_main_is_refused(there: SwarmUnderTest) -> None:
    """The remote lets nothing into main, as when a check of its own has to run again. So the merge can't come first."""
    refuses = folder(there).path / ".git" / "hooks" / "update"
    if not refuses.exists():
        write_whole(refuses, '#!/bin/sh\n[ "$1" != refs/heads/main ] || { echo "not now" >&2; exit 1; }\n', 0o755)
    _cancels_in_release(there)


def _says_that_its_there(there: SwarmUnderTest) -> None:
    """Nobody else can see it. Meanwhile main moves in the repository that isn't merged yet."""
    if there.all("SELECT 1 FROM repository_merged"):
        ((wait,),) = there.all("SELECT task FROM current_place WHERE kind = 'wait'")
        if there.state(wait) == "ready":
            commit_once(there, {"main.txt": "main's\n"}, "On main", "web")
            tell_once(there, "It's there", wait)


# ---- the detours ----------------------------------------------------------------------------------------------------

ONE_DONE = {1: DONE}
_problem = {"what": "It's broken", "tests": ["test_all"], "place": "broken", "fix": "Remove it", "check": "Look for it"}
PROBLEMS = f'{gives("problems.json", {"problems": [_problem]})}\nswarm problems "$HOME/problems.json"'
_blue = {"ticket": 2, "title": "All of it", "text": "What it does", "rules": {"1": "It works", "2": "It's blue"}}
_AGREED = "swarm agreed 'Make it blue'\nswarm review --text Fine"
# with its new text the epic needs another script: whoever goes on after a crash finds that one
_new = {"ticket": 1, "title": "A cart", "text": wish("It is blue", product_manager=_AGREED), "stories": [_blue]}
_CHANGES_THE_STORY = f'{gives("epic.json", _new)}\nswarm epic "$HOME/epic.json"\n{_AGREED}'

# ---- a release of two repositories ----
_BOTH = [
    {"title": f"Write {name}", "text": plan(f"echo {name} > {name}/one\n{HAND_IN}"), "covers": [1], "repository": name}
    for name in ("shop", "web")
]


def _in_both(release: list[dict[str, Any]]) -> str:
    """A wish that changes both, and what the dev lead plans for its release: once, whatever crashes after that."""

    def plans(tasks: list[dict[str, Any]]) -> str:
        return f'{gives("plan.json", {"tasks": tasks})}\nswarm plan "$HOME/plan.json"'

    return wish(
        "A cart", story_dev_lead=plans(_BOTH), epic_dev_lead=f"{plans(release)}\n{APPROVE}\nnext run\n{APPROVE}"
    )


def _step(kind: str, *after: int, **more: str) -> dict[str, Any]:
    return {"title": f"A {kind}", "text": "It has to be there", "kind": kind, "after": after, **more}


DETOURS: Mapping[str, Detour] = {
    # ---- main ----
    "main moves": Detour(
        (wish("A cart"),),
        _main_moves_twice,
        ONE_DONE,
        ("main-moved",),
        files={"main.txt": "main's\n"},
        settings={"gates": {**ONLY_CHECK, "verify": {"command": _HELD_UP}}},
    ),
    "a conflict with main": Detour(
        (wish("A cart", story_coder=f"echo mine > one\n{HAND_IN}", epic_coder=f"echo both > one\n{FIXED}"),),
        main_gets({"one": "main's\n"}),
        ONE_DONE,
        ("built",),
        files={"one": "both\n"},
    ),
    "a conflict in protected files": Detour(
        (
            wish(
                "A cart",
                epic_product_manager=f"echo mine > {PAGE}\nswarm protect --message Mine\nswarm start{AS_USUAL}",
            ),
        ),
        main_gets({PAGE: "main's\n"}),
        ONE_DONE,
        ("built",),
        files={PAGE: "mine\nmain's\n"},
    ),
    "check fails with main": Detour(
        (wish("A cart", story_coder=f"echo > left\n{HAND_IN}", epic_coder=f"rm -f left\n{FIXED}"),),
        main_gets({"right": "main's\n"}),
        ONE_DONE,
        ("built",),
        files={"left": None, "right": "main's\n"},
    ),
    # ---- findings ----
    "findings in every review": Detour(
        (
            wish(
                "A cart",
                story_qa_lead=WRONG + AS_USUAL,
                task_dev_lead=WRONG + AS_USUAL,
                epic_product_manager=f"as usual\nnext run\n{WRONG}{AS_USUAL}",
                epic_dev_lead=f"as usual\nnext run\n{WRONG}{AS_USUAL}",  # first it plans what the one before found
                epic_qa_lead=WRONG + AS_USUAL,
            ),
        ),
        nothing,
        ONE_DONE,
        ("code-findings", "qa-findings", "product-findings"),
    ),
    "a finding that needs a new plan": Detour(
        (wish("A cart", story_qa_lead=finds("No", "all of it", "Plan it", needs_plan=True) + AS_USUAL),),
        nothing,
        ONE_DONE,
        ("qa-findings-to-lead", "answered"),
    ),
    "a story changes in the review": Detour(
        (wish("A cart", epic_product_manager=f"as usual\nnext run\n{_CHANGES_THE_STORY}"),),
        nothing,
        ONE_DONE,
        ("product-findings",),
    ),
    "three rounds of follow-ups that you accept": Detour(
        (wish("A cart", epic_qa_lead="\nnext run\n".join([WRONG] * 4) + AS_USUAL),),
        _accepts_the_findings,
        ONE_DONE,
        ("ask", "findings-accepted"),
    ),
    # ---- questions ----
    "a question that is passed on": Detour(
        (
            wish(
                "A cart",
                story_coder=f"swarm ask qa_lead 'How is it tested?'{AS_USUAL}",
                story_qa_lead=f"swarm pass dev_lead 'It is about the code'{AS_USUAL}",
            ),
        ),
        nothing,
        ONE_DONE,
        ("ask", "answered"),
    ),
    "an answerer that fails three times": Detour(
        (
            wish(
                "A cart",
                story_coder=f"swarm ask dev_lead 'Which one?'{AS_USUAL}",
                task_dev_lead="\nnext run\n".join([FAILS] * 3) + AS_USUAL,
            ),
        ),
        _answers_the_question,
        ONE_DONE,
        ("ask", "answered"),
        failures=3,
    ),
    "a stuck task": Detour(
        (wish("A cart", story_coder="\nnext run\n".join([FAILS] * 3) + AS_USUAL),),
        nothing,
        ONE_DONE,
        ("ask", "answered"),
        failures=3,
    ),
    # ---- CI ----
    "a minor fix in CI": Detour((wish("A cart", story_coder=BREAKS),), nothing, ONE_DONE, ("ci-passed",)),
    "a real problem in CI": Detour(
        (wish("A cart", story_coder=BREAKS, epic_ci_agent=PROBLEMS, epic_coder=f"rm broken\n{FIXED}"),),
        nothing,
        ONE_DONE,
        ("ci-failed",),
    ),
    "a task whose CI fails once": Detour(
        (wish("A cart", story_coder=f"{BREAKS} --require-ci\nnext run\nrm broken; echo fine > fine\n{HAND_IN}"),),
        nothing,
        ONE_DONE,
        ("qa-approved-to-ci", "ci-failed"),
    ),
    # ---- approvals ----
    "an approval": Detour(
        (wish("A cart"),), _approves, ONE_DONE, ("needs-approval", "approved"), settings={"approval": "owner"}
    ),
    "changes wanted instead of an approval": Detour(
        (wish("A cart"),),
        _wants_changes_first,
        ONE_DONE,
        ("changes-wanted", "approved"),
        settings={"approval": "owner"},
    ),
    # ---- cancelling ----
    "a cancelled epic": Detour((wish("A cart", story_coder=HOLD),), cancels(1), {1: CANCELLED}, ("cancel",)),
    "all stories are cancelled": Detour((wish("A cart", story_coder=HOLD),), cancels(2), {1: CANCELLED}, ("cancel",)),
    "a cancellation in Release": Detour(
        (wish("A cart"),),
        _cancels_while_main_is_refused,
        {1: CANCELLED},
        ("ci-passed", "main-moved", "cancel"),
        files={"one": None},
    ),
    "a cancellation in a release of two": Detour(  # nothing is merged there while it waits for you
        (_in_both([_step("wait"), _step("merge", 0, repository="shop"), _step("merge", 1, repository="web")]),),
        _cancels_in_release,
        {1: CANCELLED},
        ("ci-passed", "cancel"),
        files={"one": None, "web/one": None},
        settings={"also": "web"},
    ),
    # ---- several repositories ----
    "a release with a step in between": Detour(
        (
            _in_both(
                [
                    _step("merge", repository="shop"),
                    _step("wait", 0, command="true"),
                    _step("change", 1, repository="web") | {"text": plan(f"echo two > web/two\n{FIXED}")},
                    _step("merge", 2, repository="web"),
                ]
            ),
        ),
        nothing,
        ONE_DONE,
        ("repository-merged", "wait-over"),
        files={"one": "shop\n", "web/one": "web\n", "web/two": "two\n"},
        settings={"also": "web"},
    ),
    "a release that waits for you while main moves": Detour(
        (_in_both([_step("merge", repository="shop"), _step("wait", 0), _step("merge", 1, repository="web")]),),
        _says_that_its_there,
        ONE_DONE,
        ("repository-merged", "said-over"),
        files={"one": "shop\n", "web/one": "web\n", "web/main.txt": "main's\n"},
        settings={"also": "web"},
    ),
}


# ---- the whole way in the chat --------------------------------------------------------------------------------------


def _says(text: str) -> str:
    """What an employee does to say this about a message, also when somebody else has written there meanwhile."""
    say = f"swarm message {{here}} '{text}'"
    return does(f"{say} || {say}")


_BUILDS = "\nnext run\n".join(
    [f"{HOLD}\nswarm ask owner 'Which table?'", "swarm ask owner 'Which colour?'", f"echo blue > colour\n{HAND_IN}"]
)
# only what you say about the story brings the coder's part into it
_story = {"ticket": 2, "title": "All of it", "text": wish("Without prices", coder=_BUILDS), "rules": {"1": "It works"}}
_changed = {"ticket": 1, "title": "A cart", "text": "A cart", "stories": [_story]}
_CHANGES = f'{gives("epic.json", _changed)}\nswarm epic "$HOME/epic.json"'
_WITHOUT = "swarm message {here} 'Without prices now'"
WITHOUT_PRICES = f"No prices, please\n\n{does(f'{_CHANGES}\n{_WITHOUT} || {_WITHOUT}')}"
HOW_FAR = f"How far is it?\n\n{_says('Half of it is there')}"
DECIDE = f"@dev decide that\n\n{says({'answered': False})}"
BLUE = f"Blue\n\n{_says('Then they go on')}"
TESTED = f"Do we test empty carts?\nwakes: quinn\n\n{_says('Yes, all of them')}"


def _was_handled(there: SwarmUnderTest, text: str) -> bool:
    query = "SELECT 1 FROM chat_handled h JOIN chat_message m ON m.id = h.message WHERE m.author = ? AND m.text = ?"
    return bool(there.all(query, HUMAN, text))


def _talks(there: SwarmUnderTest) -> None:
    """You comment on the story before you agree. You ask the coder something while it works, and it asks you twice."""
    states, scripts = there.states(), there.home.caches / "scripted"
    if states.get(1) == "backlog":
        tell_once(there, WITHOUT_PRICES, 2)
    if states.get(3) == "in_progress" and (scripts / "held").exists():
        tell_once(there, HOW_FAR, 3)
        if _was_handled(there, HOW_FAR):
            there.let_go()
    if any(one.ticket == 3 and one.role == OWNER for one in there.core.waiting()):
        first = there.moves(3).count("ask") == 1
        tell_once(there, DECIDE if first else BLUE, 3)
        tell_once(there, TESTED, channel=GENERAL)


THE_WHOLE_WAY = "the whole way in the chat"
WAY = Detour(
    (wish("A cart"),),
    _talks,
    ONE_DONE,
    ("agreed", "ask", "answered", "merged"),
    files={"colour": "blue\n"},
    settings={"limits": {"coders": 1}},
    ready=lambda there: _was_handled(there, WITHOUT_PRICES),
)
# all that is said on the way, where it's said and by whom
SAID_ON_THE_WAY = [
    ("#product", HUMAN, "A cart"),
    ("#product", "Pam", "It's epic, as you wanted. Do you agree to it?"),
    ("#product", "Pam", "epic #1, A cart, is merged into main"),
    ("#1", HUMAN, "Yes, like that"),
    ("#1", "Pam", "Fine"),
    ("#2", HUMAN, WITHOUT_PRICES),
    ("#2", "Pam", "Without prices now"),
    ("#3", HUMAN, HOW_FAR),
    ("#3", "Ada", "Half of it is there"),
    ("#3", "Ada", "@human Which table?"),
    ("#3", HUMAN, DECIDE),
    ("#3", "Dev", "Like this"),
    ("#3", "Ada", "@human Which colour?"),
    ("#3", HUMAN, BLUE),
    ("#3", "Dev", "Then they go on"),
    ("#general", HUMAN, TESTED),
    ("#general", "Quinn", "Yes, all of them"),
]


# ---- playing them ---------------------------------------------------------------------------------------------------


def play(
    there: SwarmUnderTest, detour: Detour, outside: Callable[[Callable[[], None]], None] = lambda do: do()
) -> None:
    """Until every epic has ended, and nothing is left to do. `outside` calls everything that isn't the swarm's."""

    def over() -> bool:
        known = epics(there)
        return len(known) == len(detour.epics) and all(there.state(one) in (DONE, CANCELLED) for one in known)

    def happens() -> None:
        you_talk(there, detour)
        detour.during(there)

    def turn() -> bool:
        outside(happens)
        if there.tick():
            return False
        if over():
            return True
        there.move_clock(1)  # it may wait for a try, or for its next look at the remote
        return False

    there.until(turn)


def you_talk(there: SwarmUnderTest, detour: Detour) -> None:
    """Your wishes, one after the other, and your yes to each epic."""
    known = epics(there)
    if len(known) < len(detour.epics):
        tell_once(there, detour.epics[len(known)])
    for epic in known:
        if there.state(epic) == "backlog" and detour.ready(there):
            tell_once(there, "Yes, like that", epic)


def is_as_it_should_be(there: SwarmUnderTest, detour: Detour) -> None:
    """At the end, however often it was killed on its way: nothing is lost, and nothing was done or sent twice."""
    states = there.states()
    projects = {one.name: folder(there, one.name) for one in there.settings.repositories}
    known = epics(there)
    assert {number: states[epic] for number, epic in enumerate(known, 1)} == detour.ends
    assert set(states.values()) <= {DONE, CANCELLED}
    done = [epic for epic in known if states[epic] == DONE]
    moves = {row[0] for row in there.all("SELECT name FROM move")}
    assert set(detour.moves) <= moves, moves
    # each epic is in main once, and nothing of the others is
    for repository, project in projects.items():
        if len(projects) == 1:
            landed = project.git("log", "--first-parent", "--format=%(trailers:key=Swarm-Ticket,valueonly)", "main")
            assert sorted(map(int, landed.split())) == done
        else:  # nothing of the swarm is in what it merges there
            assert project.git("log", "--first-parent", "--format=%s", "v1..main").split("\n").count("A cart") == len(
                done
            )
        assert project.git("status", "--porcelain") == "" and project.git("symbolic-ref", "--short", "HEAD") == "main"
        merged = [request.epic for request in there.service_of(repository).opened() if request.merged is not None]
        assert sorted(merged) == done
    for name, text in {"broken": None, **detour.files}.items():
        repository, _, inside = name.partition("/")
        file = projects[repository].path / inside if repository in projects else projects["shop"].path / name
        assert (file.read_text() if file.exists() else None) == text, name
    # everything that you said was taken up once, and every epic is said to be done
    yours = there.all("SELECT text, ticket FROM chat_message WHERE author = ?", HUMAN)
    assert len(yours) == len(set(yours))
    for epic in done:
        merged = re.compile(rf"for you: epic \#{epic}, .* is merged into main")
        assert len([one for one in there.says if merged.match(one)]) == 1
    assert there.core.chat.sessions() == [] and list(there.home.chat.iterdir()) == []
    left = "SELECT text FROM chat_message WHERE author = ? AND id NOT IN (SELECT message FROM chat_handled)"
    assert there.all(left, HUMAN) == []
    answers = "SELECT count(*) FROM chat_message WHERE author = 'Pam' AND text LIKE 'It''s epic%'"
    assert there.one(answers) == len(known)
    assert there.one("SELECT count(*) FROM result WHERE kind = 'failure'") == detour.failures
    # nothing is still going on, or left behind
    assert there.core.open_runs() == [] and there.core.open_work() == [] and there.core.sending("merge") == []
    for one in there.worktrees.each.values():
        assert one.central.git.run("for-each-ref", "refs/heads", "refs/swarm") == b"", one.name
    assert there.worktrees.epics() == []


# ---- killed after everything ----------------------------------------------------------------------------------------


class _Said(list[str]):
    """What the swarm says, also in all lives before this one."""

    def __init__(self, file: Path):
        super().__init__(json.loads(line) for line in (file.read_text().splitlines() if file.exists() else ()))
        self._file = file

    def append(self, line: str) -> None:
        super().append(line)
        with self._file.open("a") as file:
            file.write(json.dumps(line) + "\n")


def killed_everywhere(there: SwarmUnderTest, name: str) -> int:
    """Plays it, and gives it SIGKILL after everything that is saved and at every point that it reaches, but only once
    for the same thing with all tickets in the same states. Each time it's started again, and goes on from there.

    Gives back how often. Afterwards `there` is closed.
    """
    there.close()
    file = there.home.folder / "killed"
    file.write_bytes(pickle.dumps((there.root, there.containers, there.namespace, name)))
    code = f"from tests.support.detours import lives; lives({str(file)!r})"
    done = subprocess.run([sys.executable, "-c", code], cwd=stamp.ROOT, capture_output=True, text=True, timeout=900)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-5000:]
    there.says[:] = _Said(there.home.folder / "said")
    return int(done.stdout.splitlines()[-1])


def lives(file: str) -> None:
    """One after the other, each in a process of its own, forked from this one so that nothing is loaded again."""
    root, containers, namespace, name = pickle.loads(Path(file).read_bytes())
    kills = 0
    while True:
        sys.stdout.flush()
        process = os.fork()
        if process == 0:
            code = 1
            try:
                there = SwarmUnderTest(root, containers, _Said(Path(file).with_name("said")), namespace=namespace)
                _Life(there, Path(file).parent).live(WAY if name == THE_WHOLE_WAY else DETOURS[name])
                code = 0
            except BaseException:
                traceback.print_exc()
            finally:
                sys.stdout.flush()
                sys.stderr.flush()
                os._exit(code)
        _, status = os.waitpid(process, 0)
        if os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGKILL:
            kills += 1
            continue
        if status != 0:
            sys.exit(f"it ended with {status} after {kills} kills")
        print(kills)
        return


# what tells one row from another, and is the same whenever it happens again: tickets keep their numbers in a detour,
# but all that comes from a try has others in the next one, and so do times and commits
_TELLING = (
    *("ticket", "epic", "level", "state", "name", "from_state", "to_state", "role", "kind", "who", "ok", "how"),
    *("settled", "author", "used_as", "chat", "employee", "why", "gate", "reason", "provider", "by_role", "to_role"),
)
_ID = re.compile(r"\b(?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|[0-9a-f]{8,}|[0-9]+)\b")


def without_ids(text: str) -> str:
    """With `#` for each UUID, commit or number in it, and for the first part of a UUID."""
    return _ID.sub("#", text)


class Changes:
    """What each commit changed: the tables, what was done there, and what tells one row from another."""

    def __init__(self, con: sqlite3.Connection):
        self._con = con
        con.execute("CREATE TEMP TABLE changed (id INTEGER PRIMARY KEY, what TEXT NOT NULL)")
        for (table,) in con.execute(f"{TABLES} AND type = 'table'").fetchall():  # a virtual one takes no trigger
            columns = [row["name"] for row in con.execute(f'PRAGMA main.table_info("{table}")')]
            for done, row in (("INSERT", "NEW"), ("UPDATE", "NEW"), ("DELETE", "OLD")):
                parts = [f"'{done.lower()} {table}'"]
                if done == "UPDATE":
                    news = [f"iif(NEW.{one} IS NULL, ' {one} gone', ' {one}')" for one in columns]
                    parts += [f"iif(OLD.{one} IS NEW.{one}, '', {new})" for one, new in zip(columns, news, strict=True)]
                parts += [f"coalesce(' {one}=' || {row}.{one}, '')" for one in _TELLING if one in columns]
                if table == "result":
                    parts.append(f"coalesce(' asked=' || {row}.asked, '')")
                if table == "event":
                    parts.append(f"' ' || coalesce({row}.input, '')")
                if table == "outbox":
                    parts.append(f"coalesce(' ticket=' || json_extract({row}.payload, '$.ticket'), '')")
                con.execute(
                    f"CREATE TEMP TRIGGER changed_{table}_{done} AFTER {done} ON main.{table} "
                    f"BEGIN INSERT INTO changed (what) VALUES ({' || '.join(parts)}); END"
                )

    def names(self) -> list[str]:
        """The name of the commit that was just made, with the states of all tickets. None when it changed nothing."""
        rows = [row[0] for row in self._con.execute("SELECT what FROM changed ORDER BY id")]
        if not rows:
            return []
        self._con.execute("DELETE FROM changed")
        what = dict.fromkeys(without_ids(one) if one.startswith("insert event") else one for one in rows)
        return [f"saved {'; '.join(what)} | {states_of(self._con)}"]


def states_of(con: sqlite3.Connection) -> str:
    return " ".join(f"{row[0]}:{row[1]}" for row in con.execute("SELECT id, state FROM ticket ORDER BY id"))


class _Life:
    """It ends at the first thing that none before it has died of."""

    def __init__(self, there: SwarmUnderTest, notes: Path):
        self._there = there
        self._died_of, self._ahead = notes / "died-of", notes / "ahead"
        self._known = set(self._died_of.read_text().splitlines()) if self._died_of.exists() else set[str]()
        self._alone = threading.RLock()  # it never dies while something happens outside
        self._changes: Changes | None = None
        self._states = ""

    def live(self, detour: Detour) -> None:
        there = self._there
        if self._ahead.exists():
            there.clock.ahead = pickle.loads(self._ahead.read_bytes())
        there.at = self._comes_to
        there.on_commit = self._committed
        there.open()
        _forget_what_crashed(there)
        play(there, detour, self._outside)
        there.close()

    def _outside(self, do: Callable[[], None]) -> None:
        with self._alone:
            self._ahead.write_bytes(pickle.dumps(self._there.clock.ahead))
            do()

    def _committed(self) -> None:
        con = self._there.store._con  # pyright: ignore[reportPrivateUsage]
        self._states = states_of(con)
        if self._changes is None:  # the first one of each life saves the moves that exist
            self._changes = Changes(con)
            self._dies_of(f"saved the moves that exist | {self._states}")
        for name in self._changes.names():
            self._dies_of(name)

    def _comes_to(self, point: str) -> None:
        self._dies_of(f"{point} | {self._states}")

    def _dies_of(self, this: str) -> None:
        """Unless one before it has."""
        with self._alone:
            if this not in self._known:
                with self._died_of.open("a") as file:
                    file.write(this + "\n")
                os.kill(os.getpid(), signal.SIGKILL)


# what ends a piece of work, in the IDs of what is handed in. Whoever crashes after that isn't asked again
_FINAL = ("review", "commit", "ask", "answer", "pass", "plan", "replace", "start", "solved", "ci")


def _forget_what_crashed(there: SwarmUnderTest) -> None:
    """Whoever does it again does what the one that crashed was to do, and not what comes in the run after that."""
    given = {row[0] for row in there.all("SELECT input FROM event WHERE input LIKE 'work-%'")}
    counted: dict[str, int] = {}
    for ticket, role, work, file in there.all("SELECT ticket, role, work, file FROM run WHERE work IS NOT NULL"):
        ends = [json.loads(line) for line in Path(file).read_text().splitlines() if '"ended"' in line]
        crashed = not ends or CRASHED.why in json.dumps(ends[-1])
        finished = any(re.match(rf"work-{work}-(?:{'|'.join(_FINAL)})(?:-|$)", one) for one in given)
        counted[f"{ticket}-{role}"] = counted.get(f"{ticket}-{role}", 0) + (finished or not crashed)
    for name, number in counted.items():
        for caches in (there.home.caches, there.home.ci_caches):
            for file in (caches / "scripted").glob(f"{name}-*"):
                if int(file.name.removeprefix(f"{name}-")) >= number:
                    file.unlink()
