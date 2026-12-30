"""A whole swarm on a project of a test, with scripted agents: only the containers can be a stand-in.

What each role does is in the text of its ticket (scripted_agent.py), and without that it says yes. What the models
decide is in what you say (`says`), and without that it's yes too. You talk to the swarm as the website does.

`written`, `agreed` and `epic` are shortcuts: they give the core what you, the product manager and a model would have
said until then, and `epic` its plan too, so none of them is asked. A test that is about that part begins with `you`.
"""

import json
import os
import pickle
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import yaml

from checks import stamp
from swarm_cafe import letters
from swarm_cafe.chat import reading
from swarm_cafe.chat.chat import Place, Post
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.connectors.stand_in import StandIn
from swarm_cafe.core import inputs as i
from swarm_cafe.core.core import Core
from swarm_cafe.home import Home, ProjectHome, write_whole
from swarm_cafe.projects.accounts import Accounts, Asks
from swarm_cafe.projects.outages import Outages, Reached
from swarm_cafe.projects.settings import settings_of, write_project
from swarm_cafe.projects.store import shared_store
from swarm_cafe.providers import REAL, Provider, Trouble
from swarm_cafe.repo.central import github_repository
from swarm_cafe.repo.epics import Epics
from swarm_cafe.repo.worktrees import worktrees_of
from swarm_cafe.runner.containers import Containers
from swarm_cafe.runner.crew import THINKER, Thinker
from swarm_cafe.runner.machine import machine_of
from swarm_cafe.runner.service import OnGitHub, Pauses, _OfVersions  # pyright: ignore[reportPrivateUsage]
from swarm_cafe.runner.swarm import WAIT, Swarm
from swarm_cafe.settings import Model
from swarm_cafe.store.db import Store, take_lock
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD
from tests.repo.conftest import Project
from tests.support import fake_github
from tests.support.fake_github import FakeGitHub
from tests.support.gates import Clock

HAND_IN = "swarm hand-in --message 'Build it' --test 1=test_it"
SECRET = 'a "secret" of Ada'
APPROVE = "swarm review --text Fine"
HOLD = 'touch "$SCRIPTED/held"; while [ ! -e "$SCRIPTED/go" ]; do sleep 0.02; done'  # until `let_go`
TEAM = {"Pam": PRODUCT_MANAGER, "Dev": DEV_LEAD, "Quinn": QA_LEAD, "Cy": CI_AGENT}
# It fails when the file `bad` is there, and also when `left` and `right` are
CHECK = """\
echo checking
test ! -e bad || { echo "bad is there"; exit 1; }
test ! -e left || test ! -e right || { echo "left and right are there"; exit 1; }
"""
OWNER = {"name": "Olive Owner", "address": "olive@example.com"}  # whose name all commits have
ONLY_CHECK = {"check": {"command": "sh check.sh"}}  # without a command for the whole suite, an epic stays in CI
USUAL = {**ONLY_CHECK, "verify": {"command": "sh verify.sh"}}
TOOLS = {"caches": {"SCRIPTED": "scripted"}}
# The whole suite. It fails when the file `broken` is there
VERIFY = """\
echo testing
test ! -e broken || { echo "broken is there"; exit 1; }
"""


class Scripted:
    """A provider whose agent is scripted_agent.py. Its errors read like Claude's."""

    models = ("one",)
    efforts = ("low", "high")
    secret_variable = "SCRIPTED_SIGN_IN"

    def __init__(self, name: str, folder: Path):
        self.name = name
        self.cheapest = Model(name, "one", "low")
        self._agent = folder / "scripted_agent.py"

    def login(self, show: Callable[[str], None], ask: Callable[[str], str], stop: threading.Event) -> str:
        show(f"Somebody agrees that {self.name} is used")
        return "agreed"

    def ready_to_login(self) -> None:
        pass

    def agent(self, model: Model) -> list[str]:
        # the CI agent's container has other package folders
        either = f'"{self._agent}" "$SCRIPTED/{self._agent.name}"'
        # and the one that all projects share for questions to a model has none of a project
        own = f'export SCRIPTED="${{SCRIPTED:-{self._agent.parent}}}"'
        return ["--agent", f"sh -c '{own}; exec python3 \"$(ls {either} 2>/dev/null | head -n 1)\"'"]

    def trouble(self, line: Mapping[str, Any]) -> Trouble | None:
        return REAL["claude"].trouble(line)


def scripted(home: ProjectHome) -> dict[str, Scripted]:
    """Two of them, with their agent where the containers of this project see it. CI's has it in its own folder."""
    for caches in (home.caches, home.ci_caches):
        folder = caches / "scripted"
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy(Path(__file__).with_name("scripted_agent.py"), folder)
    return {name: Scripted(name, home.caches / "scripted") for name in ("scripted", "other")}


SHORT = Pauses(first=0.02, longest=0.1, looks=lambda failed: 0.05, writes=0, news=5)


def _gh(command: list[str]) -> str:
    """The owner's own account, as `gh` has it."""
    assert command[:3] == ["gh", "auth", "token"]
    return "a-token"


PAGES = "http://localhost:4747/p/shop"  # where the website has those of the project


class _Swarm(Swarm):
    at: Callable[[str], None] = staticmethod(lambda point: None)

    def reached(self, point: str) -> None:
        self.at(point)


# seconds that something may take, also when several gates share the machine. What sleeps in a test sleeps longer
PATIENCE = 120


@dataclass
class SwarmUnderTest:
    root: Path
    containers: Containers
    says: list[str]
    clock: Clock = field(default_factory=Clock)
    at: Callable[[str], None] = lambda point: None  # what happens at the points that the swarm reaches
    namespace: str = "default"
    patience: float = PATIENCE
    on_commit: Callable[[], None] = lambda: None
    real: Mapping[str, Provider] = field(default_factory=dict[str, Provider])  # beside the scripted ones
    github: str | None = None  # where the fake GitHub with the project is
    stop_waiting: threading.Event = field(default_factory=threading.Event)
    works: bool = False  # something runs, as far as the last `tick` knows

    def open(self) -> None:
        self.home = Home(self.root, self.namespace).project("shop")
        providers: dict[str, Provider] = {**scripted(self.home), **self.real}
        settings = self.settings = settings_of(self.home, providers)
        self.store = Store.open(self.home.database, on_commit=lambda: self.on_commit())
        github = self.on_github()
        access = {name: one.access for name, one in github.items()}
        self.worktrees = worktrees_of(self.home, settings, access)
        self.core = Core(
            self.store, self.clock, team=settings.team, repositories=tuple(self.worktrees.each), needs=settings.needs
        )
        given = (self.core, settings, self.home, self.worktrees, self.containers, providers, self.clock)
        self.lock = take_lock(self.home.of.shared_database, "")
        self.shared = shared_store(self.home.of, self.lock, self.clock, self.says.append)
        self.outages = Outages(self.shared, self.clock, self.says.append)
        self.thinker = Thinker(self.containers, self.home.agents / THINKER, self.home.caches, settings.tools)
        asks = Asks(providers, self.thinker, self.stop_waiting.set)
        self.accounts = Accounts(self.home.of, self.clock, self.says.append, self.shared, asks)
        shares: dict[str, Any] = {
            "allowed": lambda: settings.limits.coders - self.swarm.coders,
            "accounts": self.accounts,
            "stop_waiting": self.stop_waiting,
            "thinker": self.thinker,
        }
        self.swarm = _Swarm(*given, self.says.append, **shares, github=github, pauses=SHORT, pages=PAGES)
        self.swarm.at = lambda point: self.at(point)
        self.swarm.recover()

    def on_github(self) -> dict[str, OnGitHub]:
        """The way to each repository that is there."""
        if self.github is None:
            return {}
        given: dict[str, Any] = {"run": _gh, "address": self.github, "page": fake_github.PAGE, "pauses": SHORT}
        return {
            one.name: OnGitHub(self.home.of, there, self.clock, **given)
            for one in self.settings.repositories
            if (there := github_repository(one.address)) is not None
        }

    def close(self) -> None:
        self.swarm.stop()
        self.accounts.stop()
        self.thinker.stop()
        self.store.close()
        self.shared.close()
        self.lock.close()

    def restart(self) -> None:
        self.open()

    def kill(self, point: str | Path, cancel: tuple[str, int] | None = None) -> None:
        """Goes on in a process of its own, which gets SIGKILL at this point. Then nothing runs until `restart`.

        A path is the point where such a file is there.

        `cancel`: a point that isn't later, and the epic that you cancel there.
        """
        self.close()
        file = self.home.folder / "killed"
        file.write_bytes(pickle.dumps((self.root, self.containers, self.clock, self.namespace, self.github)))
        code = f"from tests.support.swarms import die; die({str(file)!r}, {str(point)!r}, {cancel!r})"
        done = subprocess.run([sys.executable, "-c", code], cwd=stamp.ROOT, capture_output=True, text=True, timeout=120)
        assert done.returncode == -signal.SIGKILL, done.stdout + done.stderr

    def tick(self) -> bool:
        """As the outer loop does it, which waits when something runs."""
        if self.works:
            self.stop_waiting.wait(WAIT)
        self.stop_waiting.clear()
        self.accounts.look(self.clock())
        self.works = self.swarm.tick()
        self.outages.look([Reached(self.swarm.contact, self.swarm.where)])
        return self.works

    def told(self) -> list[str]:
        """What you were told in `#help`."""
        return [text for _, text in self.shared.help()]

    def until(self, condition: Callable[[], object], seconds: float | None = None) -> None:
        end = time.monotonic() + (seconds or self.patience)
        while not condition():
            assert time.monotonic() < end, f"it didn't happen in time: {self.states()}, {self.says}"
            if not self.tick():
                time.sleep(0.02)

    def until_done(self, *tasks: int) -> None:
        self.until(lambda: all(self.state(task) == "done" for task in tasks))

    def move_clock(self, minutes: float) -> None:
        self.clock.ahead += timedelta(minutes=minutes)

    # ---- you ---------------------------------------------------------------------------------------------------------

    def epic(
        self,
        *tasks: str | Mapping[str, str],
        chained: bool = False,
        text: str = "What it's for",
        repositories: Sequence[str] = (),
    ) -> int:
        """Started and planned, with one story and its rule, and a task for each script. Gives back its number.

        A script is what the coder does, or what each role does. `repositories`: where each task works, when the
        project has several.
        """
        epic = self.agreed(text=text)
        number = self.one("SELECT id FROM ticket WHERE parent = ?", epic)
        self.start(epic)
        plans = [
            i.TaskPlan(
                f"Task {n}",
                plan(script),
                (1,),
                after=(n - 1,) if chained and n > 0 else (),
                repository=repositories[n] if repositories else "",
            )
            for n, script in enumerate(tasks)
        ]
        if plans:
            self.planned(number, *plans)
        return epic

    def start(self, epic: int) -> None:
        """One that is Ready."""
        self._hand(i.RoomForEpic, ticket=epic)
        Epics(self.worktrees).begin(epic)
        self._hand(i.CheckedAgainstMain, ticket=epic)
        self.core.run_until_quiet()

    def planned(self, story: int, *tasks: i.TaskPlan) -> list[int]:
        """Gives back their numbers. With several repositories, a task that names none is for the first one."""
        if len(self.worktrees.each) > 1:
            first = self.settings.repository.name
            tasks = tuple(replace(one, repository=one.repository or first) for one in tasks)
        made = self.core.created(self._hand(i.Plan, ticket=story, tasks=tasks))
        self.core.run_until_quiet()
        return list(made)

    def agreed(self, text: str = "What it's for", story: str = "What it does", **others: Any) -> int:
        """An epic in Ready, with one story and its rule. Gives back its number."""
        epic = self.written(text, story, **others)
        self._hand(i.Agree, ticket=epic, text="Yes")
        self.core.run_until_quiet()
        (asked,) = [one for one in self.core.questions() if one.ticket == epic]
        self._hand(i.LlmAnswer, ticket=epic, question=asked.id, answers={"agreed": True})
        self.core.run_until_quiet()
        return epic

    def written(self, text: str = "What it's for", story: str = "What it does", **others: Any) -> int:
        """An epic in Backlog that waits for your yes, with one story and its rule. Gives back its number.

        `others`: what else there is instead, such as other `stories`.
        """
        stories = (i.StoryText("A story", story, {1: "It works"}),)
        given = {"title": "An epic", "text": text, "stories": stories, "approval": self.settings.approval}
        event = self._hand(i.WriteEpic, **given | others)
        self.core.run_until_quiet()
        return self.core.created(event)[0]

    def script(self, role: str, ticket: int, lines: str) -> None:
        """What this role does for a ticket, without anything about it in the ticket's text."""
        for caches in (self.home.caches, self.home.ci_caches):
            (caches / "scripted" / f"script-{ticket}-{role}").write_text(lines)

    def until_held(self) -> None:
        """Somebody waits with `HOLD`."""
        self.until((self.home.caches / "scripted" / "held").exists)

    def let_go(self) -> None:
        """It goes on, and nobody waits from now on."""
        (self.home.caches / "scripted" / "go").touch()

    def reorder(self, *epics: int) -> None:
        self._hand(i.Reorder, epics=epics)

    def you(self, where: str, text: str) -> None:
        """In the chat, as the website does: `#general`, `#12` for ticket 12, or `42` for that thread."""
        given = Post(uuid.uuid4().hex, HUMAN, self._place(where), text)
        letters.put(self.home.chat, letters.packed(given), given.id)

    def _place(self, where: str) -> Place:
        name = where.removeprefix("#")
        if name == where:
            return Place(self.one("SELECT channel FROM chat_message WHERE id = ?", int(where)), int(where))
        return Place(ticket=int(name)) if name.isdecimal() else Place(name)

    def answer(self, ticket: int, text: str = "Like this") -> None:
        self.you(f"#{ticket}", text)

    def approve(self, epic: int, text: str = "Yes") -> None:
        self.you(f"#{epic}", text)

    def cancel(self, epic: int) -> None:
        self._hand(i.Cancel, ticket=epic)

    def _hand(self, kind: Callable[..., i.Input], **values: Any) -> int:
        return self.core.hand_in(kind(id=f"test-{time.monotonic_ns()}", **values))

    # ---- what there is ----------------------------------------------------------------------------------------------

    def all(self, query: str, *values: Any) -> list[tuple[Any, ...]]:
        with self.store.transaction() as con:
            return [tuple(row) for row in con.execute(query, values)]

    def one(self, query: str, *values: Any) -> Any:
        return self.all(query, *values)[0][0]

    def state(self, ticket: int) -> str:
        return self.one("SELECT state FROM ticket WHERE id = ?", ticket)

    def states(self) -> dict[int, str]:
        return dict(self.all("SELECT id, state FROM ticket"))

    def tasks(self, epic: int) -> list[int]:
        return [row[0] for row in self.all("SELECT id FROM ticket WHERE epic = ? AND level = 'task' ORDER BY id", epic)]

    def commit_of(self, task: int) -> str:
        """The last one that passed check."""
        query = "SELECT sha FROM result WHERE ticket = ? AND kind = 'check' AND ok = 1 ORDER BY id DESC LIMIT 1"
        return self.one(query, task)

    def results(self, task: int, kind: str) -> list[tuple[Any, ...]]:
        """Whether each was ok, and its text."""
        query = "SELECT ok, coalesce(output, text) FROM result WHERE ticket = ? AND kind = ? ORDER BY id"
        return self.all(query, task, kind)

    def ends(self, ticket: int, role: str = CODER) -> list[str | None]:
        """How its runs of this role ended. None: it's going on."""
        return [
            row[0] for row in self.all("SELECT how FROM run WHERE ticket = ? AND role = ? ORDER BY id", ticket, role)
        ]

    def said(self, where: str) -> list[tuple[str, str]]:
        """Who wrote what there, the first message first. A place is as for `you`."""
        place = self._place(where)
        with self.store.transaction() as con:
            return [(message.author, message.text) for message in reading.messages(con, place)]

    def sessions(self, employee: str) -> list[int]:
        """The runs in which it was woken up in the chat."""
        query = "SELECT id FROM run WHERE chat = 'session' AND employee = ? ORDER BY id"
        return [row[0] for row in self.all(query, employee)]

    def told_in(self, run: int) -> list[str]:
        """What its agent was told in each turn."""
        return asked(self._lines_of(self.one("SELECT file FROM run WHERE id = ?", run)))

    def heard_in(self, run: int) -> str:
        """What its agent's commands printed."""
        return printed(self._lines_of(self.one("SELECT file FROM run WHERE id = ?", run)))

    def lines(self, ticket: int, run: int = -1, role: str = CODER) -> list[dict[str, Any]]:
        """The file of a run, the last one if nothing else is said."""
        files = self.all("SELECT file FROM run WHERE ticket = ? AND role = ? ORDER BY id", ticket, role)
        return self._lines_of(files[run][0])

    @staticmethod
    def _lines_of(file: str) -> list[dict[str, Any]]:
        return [json.loads(line) for line in Path(file).read_text().splitlines() if line]

    def requests(self, ticket: int, run: int = -1, role: str = CODER) -> list[str]:
        """What the agent was told in each turn."""
        return asked(self.lines(ticket, run, role))

    def heard(self, ticket: int, run: int = -1, role: str = CODER) -> str:
        """What the agent's commands printed."""
        return printed(self.lines(ticket, run, role))

    def gates(self, task: int, gate: str = "check") -> list[int]:
        query = "SELECT ok FROM gate_run WHERE ticket = ? AND gate = ? ORDER BY id"
        return [row[0] for row in self.all(query, task, gate)]

    def moves(self, ticket: int) -> list[str]:
        """The transitions it took."""
        return [row[0] for row in self.all("SELECT name FROM move WHERE ticket = ? ORDER BY step", ticket)]

    @property
    def service(self) -> StandIn:
        """Where the merge requests are."""
        return self.service_of(self.settings.repository.name)

    def service_of(self, repository: str) -> StandIn:
        there = self.swarm._service.of(repository).requests  # pyright: ignore[reportPrivateUsage]
        there = there._there if isinstance(there, _OfVersions) else there  # pyright: ignore[reportPrivateUsage]
        assert isinstance(there, StandIn)
        return there

    def git(self, *args: str) -> str:
        """What Git says about the central copy."""
        done = subprocess.run(["git", f"--git-dir={self.home.repo}", *args], check=True, capture_output=True, text=True)
        return done.stdout.strip()

    def git_with(self, index: Path, *args: str) -> str:
        """With an index of its own, so that it can make trees and commits without a worktree."""
        who = {
            f"GIT_{role}_{what}": "bob@example.com" for role in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")
        }
        variables = {**os.environ, **who, "GIT_INDEX_FILE": str(index)}
        command = ["git", f"--git-dir={self.home.repo}", *args]
        return subprocess.run(command, env=variables, check=True, capture_output=True, text=True).stdout.strip()

    def built(self, epic: int) -> list[str]:
        """The commits of the epic, the first one first."""
        return self.git("log", "--reverse", "--format=%H", f"origin/main..swarm/epic-{epic}").split()

    def made_by(self, commit: str) -> str | None:
        """Whose work a commit is. Git only knows you."""
        return self.one("SELECT employee FROM commit_fact WHERE sha = ?", commit)

    def files(self, commit: str) -> list[str]:
        return self.git("ls-tree", "-r", "--name-only", commit).split("\n")


def asked(lines: list[dict[str, Any]]) -> list[str]:
    asked = [line["params"] for line in lines if line.get("method") == "session/prompt"]
    return [one["prompt"][0]["text"] for one in asked]


def printed(lines: list[dict[str, Any]]) -> str:
    updates = [line["params"]["update"] for line in lines if line.get("method") == "session/update"]
    return "".join(one["content"]["text"] for one in updates if "content" in one)


def does(lines: str) -> str:
    """A part of a message in the chat, with what the employee does that it's for."""
    return f"```sh\n{lines}\n```"


def plan(script: str | Mapping[str, str]) -> str:
    """The text of a ticket with what each role does. A script alone is the coder's."""
    scripts = {CODER: script} if isinstance(script, str) else script
    return (
        "\n\n".join(["What to build", *(f"```script {role}\n{lines}\n```" for role, lines in scripts.items())]) + "\n"
    )


def says(*answers: Mapping[str, Any] | str) -> str:
    """A part of what you say, with what a model answers when it has to decide what that means: one for each try, and
    the last one from then on. A mapping has what isn't a yes, `wait` waits like `HOLD`, and any other text is raw."""
    runs = [one if isinstance(one, str) else json.dumps(one) for one in answers]
    return "```script model\n{}\n```".format("\nnext run\n".join(runs))


def gives(name: str, value: object) -> str:
    """A line of a script that writes such a file, outside of the project."""
    return f'printf %s {shlex.quote(json.dumps(value))} > "$HOME/{name}"'


def finds(what: str, place: str, fix: str, **more: object) -> str:
    """A review with this finding."""
    there = {"findings": [{"what": what, "place": place, "fix": fix, **more}]}
    return f"{gives('findings.json', there)}\nswarm review --findings \"$HOME/findings.json\" --text 'Not yet'"


def team(provider: str = "scripted") -> list[dict[str, str]]:
    """Everybody but the coders."""
    return [{"name": name, "role": role, "provider": provider, "model": "one"} for name, role in TEAM.items()]


def own_gates(gates: Mapping[str, Mapping[str, Any]] = USUAL, tools: Mapping[str, Any] = TOOLS) -> dict[str, str]:
    """The files of a project that has its gates itself, as `configure` gets them. It's only adopted when it has a whole
    suite: that is what a `swarm.yaml` promises."""
    commands = {gate: one["command"] for gate, one in gates.items() if "command" in one}
    files: dict[str, str] = {}
    recipes: list[str] = []
    for gate, what in commands.items():
        if what == f"just {gate}":  # it has that already
            continue
        if "\n" in what:
            files[f"{gate}-lines.sh"], what = what, f"sh {gate}-lines.sh"
        recipes.append(f"[no-exit-message]\n{gate}:\n    @{what}\n")
    if recipes:
        files["justfile"] = "\n".join(recipes)
    if "verify" in commands:
        files["swarm.yaml"] = yaml.safe_dump({**_quiet(gates), "tools": dict(tools)})
    return files


def _quiet(gates: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    return {gate: {key: one[key] for key in one if key == "silence_minutes"} for gate, one in gates.items()}


def configure(home: Home, project: str | None, *, name: str = "shop", **others: Any) -> ProjectHome:
    """Writes the settings of a project with this name, and gives back its home.

    `others` come above those that all these tests have.

    `gates` has for each its `slots` and `silence_minutes`, and its `command`, which is only for `own_gates`. `project`
    is the address of the only repository, with `main_branch` and `merge`. None: there is no project yet."""
    given = {
        "protected": ["docs/design/**"],
        "default_provider": "scripted",
        "providers": {},
        "employees": [{"name": "Ada", "role": "coder", "provider": "scripted", "model": "one high"}, *team()],
        "gates": USUAL,
        "tools": TOOLS,
        "author": OWNER,
    } | others
    gates: dict[str, dict[str, Any]] = given.pop("gates")
    shared = {
        "limits": given.pop("limits", {}),
        "slots": {gate: one["slots"] for gate, one in gates.items() if "slots" in one},
    }
    write_whole(home.shared, yaml.safe_dump(shared), 0o644)
    there = home.project(name)
    shutil.rmtree(there.settings, ignore_errors=True)
    if project is None:
        return there
    repository = {"name": name, "address": str(project), "branch": given.pop("main_branch", "main")}
    repository |= {"merge": given.pop("merge")} if "merge" in given else {}
    where = {key: one[key] for one in gates.values() for key in one if key == "where"}
    text = yaml.safe_dump({**_quiet(gates), "tools": given.pop("tools")})
    write_project(there, yaml.safe_dump({"repositories": [repository], **where, **given}), text)
    return there


@contextmanager
def swarm(
    tmp_path: Path,
    project: Project,
    *,
    containers: Containers,
    says: list[str],
    namespace: str = "default",
    patience: float = PATIENCE,
    on_github: FakeGitHub | None = None,
    imported: bool = False,
    also: str | None = None,
    **settings: Any,
) -> Generator[SwarmUnderTest]:
    """The project gets a check and a whole suite. `on_github`: it's there, and not on another remote. `imported`: what
    they are is only in the settings, as it always is with several repositories. `also`: the name of a second one."""
    imported = imported or also is not None
    if also is not None:
        others = {"shop": project.address, also: Project(tmp_path / also).address}
        settings["repositories"] = [{"name": name, "address": address} for name, address in others.items()]
        settings.setdefault("protected", ["shop/docs/design/**"])
    gates = {} if imported else own_gates(settings.get("gates", USUAL), settings.get("tools", TOOLS))
    project.save({"check.sh": CHECK, "verify.sh": VERIFY, **gates}, "a check")
    home = Home(tmp_path / "home", namespace)
    configure(home, project.address, **settings)
    for provider in ("scripted", "other"):
        home.save_sign_in(provider, SECRET)
    there = SwarmUnderTest(home.root, containers, says, namespace=namespace, patience=patience)
    if on_github is not None:
        there.github = on_github.url
        configure(home, "https://github.com/acme/shop", **settings)
        home.save_sign_in("github", '{"way": "account"}')
    if imported:
        for gate, one in settings.get("gates", USUAL).items():
            if "command" in one:
                write_whole(home.project("shop").settings / "gates" / gate, f"cd shop\n{one['command']}\n", 0o755)
    with running(there):
        yield there


@contextmanager
def running(there: SwarmUnderTest) -> Generator[SwarmUnderTest]:
    """From its start to its end, at which nothing may have gone wrong."""
    there.open()
    says, home = there.says, Home(there.root, there.namespace)
    try:
        yield there
        refused = there.all("SELECT ticket, transition, assumption FROM refusal")
        assert refused == [], f"the database refused something: {refused}"
        assert not [line for line in says if "bug" in line], says
    except BaseException:
        machine_of(home, {}).clean()  # a test that fails can leave what a killed swarm has started
        raise
    finally:
        there.close()


def die(file: str, point: str, cancel: tuple[str, int] | None) -> None:
    """What `kill` runs in another process."""

    def at(reached: str) -> None:
        if cancel is not None and reached == cancel[0]:  # in the thread of an epic, so it has to ask
            given = i.Cancel(id="test-cancel", ticket=cancel[1])
            there.swarm._desk.ask(lambda core: core.hand_in(given))  # pyright: ignore[reportPrivateUsage]
        if reached == point:
            os.kill(os.getpid(), signal.SIGKILL)

    root, containers, clock, namespace, github = pickle.loads(Path(file).read_bytes())
    there = SwarmUnderTest(root, containers, [], clock, at=at, namespace=namespace, github=github)
    there.open()
    there.until(lambda: point.startswith("/") and Path(point).exists(), seconds=60)
    os.kill(os.getpid(), signal.SIGKILL)
