"""Several projects in one swarm, as the outer loop runs them, with scripted agents."""

import json
import threading
import time
import uuid
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import yaml

from swarm_cafe.chat.chat import Place, Post
from swarm_cafe.chat.team import HELP, HUMAN
from swarm_cafe.home import Home
from swarm_cafe.projects.adding import Asked, CanBeAdded, try_out
from swarm_cafe.projects.commands import Yours
from swarm_cafe.projects.help import leave
from swarm_cafe.projects.looking import Looks
from swarm_cafe.projects.projects import Projects, ProjectShown
from swarm_cafe.projects.store import shared_store
from swarm_cafe.projects.takeover import is_from_before, take_over
from swarm_cafe.runner.machine import machine_of
from swarm_cafe.runner.swarm import WAIT
from swarm_cafe.settings import Repository
from swarm_cafe.store.db import take_lock
from swarm_cafe.website.changes import Changes
from tests.repo.conftest import Project
from tests.support.containers import Local
from tests.support.gates import Clock
from tests.support.swarms import (
    CHECK,
    OWNER,
    PATIENCE,
    SECRET,
    TOOLS,
    USUAL,
    VERIFY,
    SwarmUnderTest,
    asked,
    configure,
    own_gates,
    printed,
    scripted,
    team,
)

NONE = ""  # whose containers belong to no project


class WithScripted(Projects):
    def new_settings(self, repositories: Sequence[Repository]) -> str:
        """As it is for a new project, but with the scripted provider."""
        there = yaml.safe_load(super().new_settings(repositories))
        ada = {"name": "Ada", "role": "coder", "provider": "scripted", "model": "one high"}
        models = {"default_provider": "scripted", "providers": {}, "employees": [ada, *team()], "author": OWNER}
        return yaml.safe_dump({name: one for name, one in there.items() if name != "transitions"} | models)


@dataclass
class Together:
    root: Path
    says: list[str] = field(default_factory=list[str])
    clock: Clock = field(default_factory=Clock)
    machines: dict[str, Local] = field(default_factory=dict[str, Local])  # one for each project
    projects: dict[str, Project] = field(default_factory=dict[str, Project])
    works: bool = False
    github: str = "http://127.0.0.1:9"  # nobody is there
    changes: Changes = field(default_factory=Changes)

    @property
    def home(self) -> Home:
        return Home(self.root / "home", "default")

    def machine(self, project: str | None) -> Local:
        return self.machines.setdefault(project or NONE, Local())

    def add(self, name: str, **settings: Any) -> Project:
        """A project with its check and its whole suite, that the next start finds."""
        there = self.projects.get(name) or Project(self.root / name)
        self.projects[name] = there
        gates = own_gates(settings.get("gates", USUAL), settings.get("tools", TOOLS))
        there.save({"check.sh": CHECK, "verify.sh": VERIFY, **gates}, "a check")
        configure(self.home, there.address, name=name, **settings)
        self.sign_in()
        return there

    def sign_in(self) -> None:
        for provider in ("scripted", "other"):
            self.home.save_sign_in(provider, SECRET)

    # ---- the swarm --------------------------------------------------------------------------------------------------

    def open(self, *, settled: bool = True) -> None:
        """`settled`: only once every project has started, or has said why it can't."""
        home = self.home
        if not home.shared.exists() and not is_from_before(home):
            configure(home, None)
        self.lock = take_lock(home.shared_database, "")
        take_over(home, self.clock(), "", self.says.append)
        changed = self.changes.changed
        self.shared = shared_store(home, self.lock, self.clock, self.says.append, on_commit=changed)
        providers = scripted(home.project("agents"))
        looks = Looks(home, providers, self.clock, self.says.append, self.github)
        given = (lambda _, project: self.machine(project), providers, self.clock, self.says.append, looks)
        self.outer = WithScripted(home, self.shared, *given, changed=changed)
        self.outer.recover()
        if settled:
            self.settle()

    def settle(self) -> None:
        """Until nothing is done beside the loops any more. They don't go on meanwhile."""
        end = time.monotonic() + PATIENCE
        while self.outer._look_beside():  # pyright: ignore[reportPrivateUsage]
            assert time.monotonic() < end, f"it didn't happen in time: {self.states()}, {self.says}"
            time.sleep(0.005)

    def close(self) -> None:
        self.outer.stop()
        self.shared.close()
        self.lock.close()

    def yours(self) -> Yours:
        """What you can do with your projects. It only leaves orders, so it also works while no swarm runs."""
        providers = scripted(self.home.project("agents"))
        return Yours(self.home, Looks(self.home, providers, self.clock, self.says.append, self.github))

    def restart(self) -> None:
        self.close()
        self.open()

    def tick(self) -> bool:
        self.works = self.outer.tick()
        if self.works:
            self.outer._stop_waiting.wait(WAIT)  # pyright: ignore[reportPrivateUsage]
        return self.works

    def until(self, condition: Callable[[], object], seconds: float = PATIENCE) -> None:
        end = time.monotonic() + seconds
        while not condition():
            assert time.monotonic() < end, f"it didn't happen in time: {self.states()}, {self.says}"
            if not self.tick():
                time.sleep(0.02)

    def __getitem__(self, name: str) -> OneOfThem:
        """What a project that is open does. After a restart it's another one."""
        return OneOfThem(self, name)

    def is_open(self, name: str) -> bool:
        """Its loop runs."""
        return name in self.outer._open  # pyright: ignore[reportPrivateUsage]

    def until_settled(self, name: str) -> None:
        """Nothing goes on any more for it, neither in its loop nor beside that."""
        beside = self.outer._beside  # pyright: ignore[reportPrivateUsage]
        self.until(lambda: not self.is_open(name) and name not in beside)

    def states(self) -> Mapping[str, str]:
        return {one.name: one.state for one in self.outer.list()}

    def shown(self, name: str) -> ProjectShown:
        return next(one for one in self.outer.list() if one.name == name)

    def told(self) -> list[str]:
        """What you were told in `#help`."""
        return [text for _, text in self.shared.help()]

    # ---- the assistant ----------------------------------------------------------------------------------------------

    def post(self, text: str, thread: int | None = None, author: str = HUMAN) -> Post:
        return Post(uuid.uuid4().hex, author, Place(HELP, thread), text)

    def asks(self, text: str, thread: int | None = None) -> int:
        """What you write in `#help`. Gives back its number, once it's there."""
        given = self.post(text, thread)
        leave(self.home, given)

        def number() -> int | None:
            with self.shared.store.transaction() as con:
                row = con.execute("SELECT id FROM event WHERE input = ?", (given.id,)).fetchone()
                return None if row is None else row[0]

        self.until(lambda: number() is not None)
        found = number()
        assert found is not None
        return found

    def thread(self, message: int) -> list[tuple[str, str]]:
        """Who wrote what there, the first message first."""
        return [(one.author, one.text) for one in self.outer.help.chat.messages(Place(HELP, message))]

    def heard(self) -> str:
        """What the commands of the assistant printed, in all its sessions."""
        files = sorted((self.home.help / "runs").glob("*.jsonl"), key=lambda file: file.stat().st_mtime_ns)
        return "".join(printed([json.loads(line) for line in file.read_text().splitlines() if line]) for file in files)

    # ---- the import -------------------------------------------------------------------------------------------------

    @property
    def _scripted(self) -> Path:
        return self.home.project("agents").caches / "scripted"

    def script(self, name: str, script: str) -> None:
        """What the agents do that import this project."""
        self._scripted.mkdir(parents=True, exist_ok=True)
        (self._scripted / f"script-import-{name}").write_text(script)

    def does(self, role: str, ticket: int, script: str) -> None:
        """What this role does for a ticket of an imported project, whose containers have no folder for scripts."""
        self._scripted.mkdir(parents=True, exist_ok=True)
        (self._scripted / f"script-{ticket}-{role}").write_text(script)

    def until_held(self) -> None:
        """An agent that imports a project waits with `HOLD`."""
        held = self._scripted / "held"
        self.until(held.exists)
        held.unlink()

    def let_go(self) -> None:
        """Whoever holds in a script goes on."""
        (self._scripted / "go").touch()

    @contextmanager
    def adding(self, *projects: Project) -> Generator[CanBeAdded]:
        """What is found out about these when they're added."""
        asked = [Asked(one.address, None) for one in projects]
        found = try_out(asked, self.outer.known(), self.outer.reach(threading.Event()))
        assert isinstance(found, CanBeAdded), found
        yield found

    def imports(self, *projects: Project, name: str = "shop", script: str = "") -> None:
        """Adds a project with these repositories. Without a script, its agent hands in what fits these tests."""
        if script:
            self.script(name, script)
        with self.adding(*projects) as found:
            self.outer.added(found, name)

    def extends(self, name: str, *projects: Project) -> None:
        """These repositories come into a project that is there."""
        with self.adding(*projects) as found:
            self.outer.extended(name, found)

    def _imported(self, name: str) -> list[list[dict[str, Any]]]:
        files = sorted(self.home.project(name).runs.glob("import-*.jsonl"), key=lambda one: one.stat().st_mtime_ns)
        return [[json.loads(line) for line in file.read_text().splitlines() if line] for file in files]

    def heard_in_import(self, name: str) -> str:
        """What the commands of the agents printed that import this project."""
        return "".join(map(printed, self._imported(name)))

    def requests_of_import(self, name: str) -> list[str]:
        """What each of them was told first."""
        return [said[0] for lines in self._imported(name) if (said := asked(lines))]

    def thread_of(self, told: str) -> int:
        """The last one in `#help` that code began for this reason."""
        with self.shared.store.transaction() as con:
            query = "SELECT max(id) FROM chat_message WHERE substr(told, 1, ?) = ?"
            return con.execute(query, (len(told), told)).fetchone()[0]

    @staticmethod
    def minutes(number: float) -> timedelta:
        return timedelta(minutes=number)


class OneOfThem(SwarmUnderTest):
    """With all the ways to use one project."""

    def __init__(self, together: Together, name: str):
        super().__init__(together.root / "home", together.machine(name), together.says, together.clock)
        self._together = together
        self.home = together.home.project(name)
        self.swarm = together.outer._open[name].swarm  # pyright: ignore[reportPrivateUsage]
        self.settings = self.swarm._settings  # pyright: ignore[reportPrivateUsage]
        self.worktrees = self.swarm._worktrees  # pyright: ignore[reportPrivateUsage]
        self.core = self.swarm._core  # pyright: ignore[reportPrivateUsage]
        self.store = self.core._store  # pyright: ignore[reportPrivateUsage]

    def tick(self) -> bool:
        return self._together.tick()


@contextmanager
def together(root: Path, *names: str, **settings: Any) -> Generator[Together]:
    """A swarm with these projects, which have the same settings. At the end, nothing of any of them may be left."""
    there = Together(root)
    for name in names:
        there.add(name, **settings)
    with running(there):
        yield there


@contextmanager
def running(there: Together) -> Generator[Together]:
    """From its start to its end."""
    there.open()
    try:
        yield there
    except BaseException:
        machine_of(there.home, {}).clean()
        raise
    finally:
        there.close()
        left = {name: machine.left() for name, machine in there.machines.items()}
        for machine in there.machines.values():
            machine.clean()
    assert not any(left.values()), left
    assert not [line for line in there.says if "bug" in line], there.says
