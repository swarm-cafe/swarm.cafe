"""The import of a project. An agent finds out how it's checked, code tries that, and only then the project is ready.

Everything of it is in a folder of its own until it's done: nothing in a repository changes, and a project that gets
another repository works on meanwhile. An import that a stop or a crash has ended begins again. Once it has ended well,
what it found is kept in a file until all of it is saved. So a crash in between changes nothing about how that ends.
"""

import json
import os
import threading
import uuid
from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import closing, suppress
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

import yaml

from swarm_cafe.chat.reading import Place
from swarm_cafe.chat.team import GENERAL
from swarm_cafe.connectors.merge_requests import Needs, SignInRefused, Unreachable, for_the_website
from swarm_cafe.connectors.merge_requests import Refused as RefusedThere
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import StoryText, WriteEpic
from swarm_cafe.core.told import Told
from swarm_cafe.home import ProjectHome, remove_folder, write_whole
from swarm_cafe.projects.accounts import OneAccount
from swarm_cafe.projects.adding import Asked, CanBeAdded, name_of
from swarm_cafe.projects.editing import CannotBeEdited
from swarm_cafe.projects.looking import Looks
from swarm_cafe.projects.secrets import FOUND, has_a_known_secret
from swarm_cafe.projects.settings import (
    read_project,
    repositories_of,
    repository_from,
    settings_of,
    usual_tools,
    with_value_at,
)
from swarm_cafe.projects.store import migrated_store
from swarm_cafe.providers import Provider
from swarm_cafe.repo.central import Central, in_one_line
from swarm_cafe.repo.git import GitFailed, Stopped, person_of_machine
from swarm_cafe.repo.settings_repository import BY_HAND, SYMLINK, File, SettingsRepository
from swarm_cafe.repo.worktrees import Checkout, Source, Worktrees
from swarm_cafe.runner.alone import Alone
from swarm_cafe.runner.commands import Refused, listed
from swarm_cafe.runner.containers import BuildFailed, Container, Containers, ContainersFailed, Mount
from swarm_cafe.runner.crew import Crew, Thinker, what_it_sees
from swarm_cafe.runner.desk import output
from swarm_cafe.runner.gates import (
    BROKE,
    CHECK,
    STOPPED,
    VERIFY,
    GateRun,
    Gates,
    GatesThere,
    Turnstile,
    gates_in,
    with_just,
)
from swarm_cafe.runner.halting import forget
from swarm_cafe.runner.machine import Machine
from swarm_cafe.runner.roles.importer import About, Imported, Imports, Last, Raw, Tried, handed_in
from swarm_cafe.runner.talk import Account
from swarm_cafe.settings import PROJECT, SCRIPTS, Repository, Settings, Shared, Tools, Wrong
from swarm_cafe.store.db import take_lock
from swarm_cafe.store.versions import Chain
from swarm_cafe.workflow.order import Repositories, in_words, wrong_needs
from swarm_cafe.workflow.types import DEV_LEAD, GATES

__all__ = [
    "ChangedMeanwhile",
    "FailingTests",
    "GaveUp",
    "Import",
    "ImportEnd",
    "Imported",
    "NeedsYourMachine",
    "Ready",
    "names_for",
]

SILENCE = 30.0  # seconds for which nothing may come of a repository that is fetched
TRIES = 3  # so many agents may fail before you're asked
PAUSE = timedelta(minutes=5)  # between two tries of what can be over by itself
LINES = 12  # of a script that you're told


def names_for(asked: Sequence[Asked], taken: Collection[str]) -> tuple[str, ...]:
    """Each has the last part of its address, and a number when another one is called that already."""
    found: list[str] = []
    for one in asked:
        found.append(name_of(one.address, [*taken, *found]))
    return tuple(found)


# ---- how it ends ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Ready:
    text: str  # for `#help`, as in all of them
    found: Imported


@dataclass(frozen=True)
class FailingTests:
    """It's ready too, and they are its first epic."""

    text: str
    found: Imported
    tests: tuple[str, ...]


@dataclass(frozen=True)
class NeedsYourMachine:
    text: str


@dataclass(frozen=True)
class GaveUp:
    text: str


@dataclass(frozen=True)
class NotAdded:
    """A repository was refused when it was fetched first."""

    text: str


@dataclass(frozen=True)
class _Done:
    """What is kept of an import that has ended well, until it's saved."""

    id: str  # the same one, however often saving it begins again
    end: Ready | FailingTests
    begun: str  # the commit of the settings that its agent began with
    repositories: tuple[Repository, ...]  # all that it was tried with
    has_settings: bool = False  # they're saved, and what you change there from then on stays

    def write(self, file: Path) -> None:
        found = self.end.found
        given = asdict(found) | {"silence": {gate: time.total_seconds() for gate, time in found.silence.items()}}
        tests = self.end.tests if isinstance(self.end, FailingTests) else None
        there = {"id": self.id, "text": self.end.text, "found": given, "tests": tests, "settings": self.has_settings}
        there |= {"begun": self.begun, "repositories": repositories_of(self.repositories)}
        write_whole(file, json.dumps(there), 0o600)

    @classmethod
    def read(cls, file: Path) -> _Done | None:
        """None: it isn't there."""
        if not file.exists():
            return None
        there = json.loads(file.read_text(encoding="utf-8"))
        given = there["found"]
        tools = given["tools"]
        given |= {
            "tools": Tools(tools["base"], tuple(tools["setup"]), tools["caches"]),
            "silence": {gate: timedelta(seconds=seconds) for gate, seconds in given["silence"].items()},
            "missing": tuple(given["missing"]),
            "needs": {name: tuple(needs) for name, needs in given.get("needs", {}).items()},
        }
        found, text, tests = Imported(**given), there["text"], there["tests"]
        end = Ready(text, found) if tests is None else FailingTests(text, found, tuple(tests))
        repositories = tuple(repository_from(one) for one in there["repositories"])
        return cls(there["id"], end, there["begun"], repositories, there["settings"])


class ChangedMeanwhile(Exception):
    """What was found can't be saved: the gates or the repositories in the settings aren't those that it began with."""


type Step = Literal["copying", "finding_out", "running", "saving"]


@dataclass(frozen=True)
class Reached:
    """How far an import is. Only its page wants to know, so it's in a file of its own."""

    step: Step
    detail: str | None = None  # what is tried now, or why it waits
    run: str | None = None  # that of its last agent

    def write(self, file: Path) -> None:
        write_whole(file, json.dumps(asdict(self)), 0o600)

    @classmethod
    def read(cls, file: Path) -> Reached:
        try:
            return cls(**json.loads(file.read_text(encoding="utf-8")))
        except FileNotFoundError:  # it has just begun
            return cls("copying")


type ImportEnd = Ready | FailingTests | NeedsYourMachine | GaveUp | NotAdded


@dataclass(frozen=True)
class _Waits:
    """For something that can be over by itself."""

    why: str
    since: datetime
    sign_ins: object  # what was saved of them then
    account: bool = False  # it's the one of the agent


@dataclass(frozen=True)
class With:
    """What all imports share."""

    looks: Looks
    containers: Containers  # those that belong to no project, since its own can end while it's imported again
    images: Callable[[str], Containers]  # those of a project, whose images go with it
    providers: Mapping[str, Provider]
    account: OneAccount
    shared: Shared
    settings: SettingsRepository
    turnstile: Turnstile
    base: Mapping[str, str]  # the environment of the whole suite
    clock: Callable[[], datetime]
    say: Callable[[str], None]
    ended: Callable[[], None]  # a thread of it has ended
    changed: Callable[[], None] = lambda: None  # something was saved that no database has


# ---- the import -----------------------------------------------------------------------------------------------------


class Import:
    """Of one project. It has a thread of its own, and none while it waits."""

    def __init__(
        self,
        project: ProjectHome,
        comes: Sequence[Repository],
        uses: With,
        talked: Sequence[tuple[str, str]] = (),
        *,
        new: bool = True,
    ):
        """`comes`: the repositories that come into a project that is there. `talked`: what was said about imports
        before that failed. `new`: the project has never worked. One that has ended well before only has to be saved."""
        self.new = new
        self.stop = threading.Event()
        self._project = project
        self._home = project.importing
        self._comes = tuple(comes)
        self._begun = ""  # the commit of the settings that its last agent began with
        self._uses = uses
        self._talked = talked
        self._failed = 0  # so many agents
        self._waits: _Waits | None = None
        self._halted: _Halted | None = None  # what an agent that is halted goes on with
        self._done = _Done.read(self._home.done)
        # all that the project has afterwards
        self._repositories: tuple[Repository, ...] = () if self._done is None else self._done.repositories
        self._end: ImportEnd | None = None if self._done is None else self._done.end
        self._thread: threading.Thread | None = None
        self._reached = Reached("copying")

    def go_on(self) -> ImportEnd | None:
        """Never waits. None: it isn't done."""
        if self.works:
            return None
        if self._end is None and not self.stop.is_set() and self._is_due():
            self._waits = None
            self._thread = threading.Thread(target=self._run, name=f"import of {self._project.name}", daemon=True)
            self._thread.start()
        return self._end

    @property
    def works(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def why(self) -> str | None:
        """It waits, in words."""
        return None if self._waits is None else self._waits.why

    @property
    def id(self) -> str:
        """Of one that has ended well."""
        assert self._done is not None
        return self._done.id

    def join(self, seconds: float | None = None) -> None:
        """After `stop` is set. Nothing of it runs afterwards."""
        if self._thread is not None:
            self._thread.join(seconds)

    def _is_due(self) -> bool:
        waits = self._waits
        if waits is None:
            return True
        if waits.account:
            return isinstance(self._uses.account.now(), Account)
        return self._uses.clock() >= waits.since + PAUSE or self._project.of.sign_ins_saved() != waits.sign_ins

    def _wait(self, why: str, *, account: bool = False) -> None:
        self._waits = _Waits(why, self._uses.clock(), self._project.of.sign_ins_saved(), account)
        self._comes_to(self._reached.step, why)

    def _comes_to(self, step: Step, detail: str | None = None, run: str | None = None) -> None:
        """`run`: None for the one before."""
        self._reached = Reached(step, detail, run or self._reached.run)
        with suppress(OSError):  # it's only shown, so nothing ends for it
            self._reached.write(self._home.reached)
        self._uses.changed()

    def _run(self) -> None:
        try:
            end = self._import()
            while isinstance(end, Ready | FailingTests):
                done = _Done(uuid.uuid4().hex[:16], end, self._begun, self._repositories)
                if not self._is_behind(done):
                    done.write(self._home.done)
                    self._done = done
                    self._comes_to("saving")
                    break
                done.write(self._home.last)  # the project works on while somebody brings the two together
                end = None if self.stop.is_set() else self._import()
            self._end = self._end or end  # it can have failed too often
        except Stopped:
            pass
        except (Unreachable, SignInRefused) as error:
            self._wait(for_the_website(error))
        except Wrong as error:  # you've changed the settings
            self._end = self._gave_up("; ".join(error.problems))
        except GitFailed as error:
            self._fails(in_one_line(str(error)))
        except (ContainersFailed, OSError) as error:
            self._fails(str(error))
        except Exception as error:
            self._fails(f"swarm.cafe has a bug: {type(error).__name__}: {error}")
        finally:
            self._uses.ended()

    def _fails(self, why: str) -> None:
        """Somebody else tries it, up to a point."""
        self._failed += 1
        if self.stop.is_set():
            return
        if self._failed >= TRIES:
            self._end = self._gave_up(f"It was tried {TRIES} times. The last time: {why}")
        else:
            self._wait(f"The import failed and is tried again. {why}")
            self._uses.say(f"the import of {self._project.name} failed, and is tried again. {why}")

    def _import(self) -> ImportEnd | None:
        """In its thread. None: it was stopped, or has to wait."""
        if self._halted is not None:
            account = self._uses.account.now()
            if isinstance(account, str):
                return self._waits_for(account)
            halted, self._halted = self._halted, None
            return self._works_on_it(halted, account)
        forget(self._home.halted)  # it begins again
        self._comes_to("copying")
        self._repositories = self._all_repositories()
        settings = self._settings()
        worktrees = self._worktrees(settings)
        fetched = worktrees.main() is not None
        try:
            worktrees.sync()
        except Stopped:
            raise
        except (GitFailed, RefusedThere) as refused:
            why = in_one_line(str(refused))
            if fetched or not self.new and not self._new():  # it was all there once
                return self._gave_up(why)
            return NotAdded(self._not_added(why))
        account = self._uses.account.now()
        if isinstance(account, str):
            return self._waits_for(account)
        version = worktrees.main()
        assert version is not None  # fetching it would have failed
        required = self._required()
        known = self._begin()
        tries = _Tries(self._home, self._text(), settings, worktrees, version, self._uses, self.stop, self._comes_to)
        checkout = worktrees.reading(version)
        file = _next(self._home.runs, ".jsonl")
        return self._works_on_it(
            _Halted(settings, checkout, tries, self._role(checkout, tries, known, required), file), account
        )

    def _waits_for(self, account: str) -> None:
        self._wait(f"It waits for an account: {account}", account=True)

    def _works_on_it(self, there: _Halted, account: Account) -> ImportEnd | None:
        """Also when its agent goes on after it was halted."""
        tries, role, lives = there.tries, there.role, self._container()
        try:
            run = Alone(
                *(lives, there.checkout.folder, account, there.file, there.settings.limits.coder, self._uses.clock),
                *(self.stop, self._uses.account.accounts, self._home.halted),
            )
            tries.of(run)
            self._comes_to("finding_out", run=there.file.stem)
            role.file = run.file
            ending = run.work(role)
        finally:
            lives.stop()
        if self.stop.is_set():
            return None
        if ending.reason == "halted" and not role.is_done:  # what it tried last can have passed meanwhile
            self._halted = there
            now = self._uses.account.now()
            self._waits_for(now if isinstance(now, str) else ending.why)
            return None
        if ending.how == "interrupted" and not role.is_done:
            return self._import()  # its session is lost, so it begins again
        if ending.how != "handed_in" and not role.is_done:
            self._fails(f"{ending.why}. {run.record.path} has everything")
            return None
        if role.needs is not None:
            where = "on the machine that the swarm runs on"
            return NeedsYourMachine(self._ask_you(f"Install what its whole suite needs {where}: {role.needs}"))
        if role.gave_up is not None:
            return self._gave_up(role.gave_up)
        assert role.ready is not None
        if role.failing:
            return FailingTests(self._told(role.ready, tries, role.failing), role.ready, role.failing)
        return Ready(self._told(role.ready, tries), role.ready)

    # ---- what it works with -----------------------------------------------------------------------------------------

    def _all_repositories(self) -> tuple[Repository, ...]:
        """Those that the settings have now, and those that come. Again after they're saved, they're the same."""
        there, wrong = self._uses.looks.read(self._project, folders=True)
        if there is None:
            raise Wrong(*wrong)
        found = list(there.repositories)
        for one in self._comes:
            if (one.address, one.branch) not in [(other.address, other.branch) for other in found]:
                names = [other.name for other in found]
                found.append(replace(one, name=name_of(one.address, names)) if one.name in names else one)
        return tuple(found)

    def _required(self) -> str:
        """What GitHub says that the branches require now, in words. Empty: nobody can say."""
        reach = self._uses.looks.until(self.stop).reach()

        def needs(one: Repository) -> Needs | None:
            try:
                return reach.needs(one.address, one.branch)
            except RefusedThere:  # its code was fetched, so the agent finds out what it can without this
                return None

        return CanBeAdded(self._repositories, tuple(map(needs, self._repositories))).requirements()

    def _begin(self) -> _Known:
        """Remembers what the settings are now, and puts there what its agent is shown of them."""
        settings, name = self._uses.settings, self._project.name
        settings.commit(BY_HAND)
        now = settings.now
        assert now is not None  # the project's own settings are there
        self._begun = now
        if not self._home.begun.exists():
            write_whole(self._home.begun, now, 0o644)
        files, last = settings.files(name, self._begun), _Done.read(self._home.last)
        folder, gates = self._home.known, _gates_among(files)
        if folder.exists():
            remove_folder(folder)
        folder.mkdir(parents=True)
        for file, there in gates.items():
            if there.mode != SYMLINK:  # it could lead anywhere
                path = folder / GATES / file
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(there.data)
        before = None
        if last is not None:
            (folder / "import.json").write_text(handed_in(last.end.found), encoding="utf-8")
            then = _gates_among(settings.files(name, last.begun))
            changed = sorted(file for file in then.keys() | gates.keys() if then.get(file) != gates.get(file))
            before = Last(str(folder / "import.json"), changed)
        return _Known(_words(files, self._project.requirements.name), str(folder / GATES) if gates else None, before)

    def _is_behind(self, done: _Done) -> bool:
        """Whether it can't be saved any more. When that can't be said, saving it says why."""
        try:
            self._uses.settings.commit(BY_HAND)
            return self._differs(done, self._uses.settings.files(self._project.name))
        except Wrong, GitFailed:
            return False

    def _differs(self, done: _Done, files: Mapping[str, File]) -> bool:
        """`files`: those that the settings have now. When it was killed while it was saved, they're what it found."""
        now, then = (
            [(one.name, one.address, one.branch) for one in repositories]
            for repositories in (self._all_repositories(), done.repositories)
        )
        needs = [_needs(there) for there in (self._all_repositories(), done.repositories)]
        needs_changed = needs[0] not in (needs[1], needs[1] | dict(done.end.found.needs))
        gates, before = _gates_among(files), _gates_among(self._uses.settings.files(self._project.name, done.begun))
        found = {file: _file(there) for file, there in gate_files(done.end.found).items()}
        return now != then or needs_changed or gates not in (before, found)

    def _text(self) -> str:
        """Of `project.yaml`, as it's afterwards. You can change that file meanwhile."""
        text = (self._project.settings / "project.yaml").read_text(encoding="utf-8")
        before = cast(dict[str, Any], yaml.safe_load(text) or {})
        globs = before.get("protected")
        if globs and len(before["repositories"]) == 1 < len(self._repositories):
            # the only one until now is the first of several, and then each glob begins with a name
            text = _with(text, "protected", [f"{self._repositories[0].name}/{glob}" for glob in globs])
        there = {one["name"]: one for one in cast(list[dict[str, Any]], before.get("repositories") or [])}
        its = repositories_of(self._repositories)
        for at, one in enumerate(its):
            if (yours := there.get(one["name"])) is not None:  # only what it needs can be new
                its[at] = yours | ({"needs": one["needs"]} if "needs" in one else {})
        return _with(text, "repositories", its)

    def _settings(self) -> Settings:
        uses = self._uses
        swarm = self._project.of.root
        return read_project(
            *(self._project.name, self._text(), None, uses.shared, uses.providers), adopted=None, swarm=swarm
        )

    def _copy(self, name: str) -> Path:
        return _of(self._home, self._repositories, name)

    def _worktrees(self, settings: Settings) -> Worktrees:
        """Without the gates: those that the settings have are what is looked for."""
        looks = self._uses.looks.until(self.stop)
        access = {name: one.access for name, one in looks.each_on_github(settings).items()}
        sources = [
            Source(one.name, self._copy(one.name), one.address, one.branch, access.get(one.name))
            for one in self._repositories
        ]
        return Worktrees(
            *(sources, self._home.worktrees, settings.branch_prefix),
            owners=self._home.owners,
            versions=self._home.versions,
            person=settings.author or person_of_machine(),
            stop=self.stop,
            silence=SILENCE,
        )

    def _container(self) -> Thinker:
        """It sees the code of its project, which its agent can try things out with, and nothing else."""
        copies = (Mount(self._copy(one.name)) for one in self._repositories)
        return Thinker(
            *(self._uses.containers, self._home.agents / "importer", self._home.caches, with_just(usual_tools())),
            name=f"importer-{self._project.name}",
            sees=(Mount(self._home.worktrees, writable=True), Mount(self._home.known), *copies),
        )

    def _role(self, checkout: Checkout, tries: _Tries, known: _Known, required: str) -> Imports:
        about = About(
            self._project.name,
            tries.adopted,
            str(checkout.folder),
            known.requirements,
            self._talked,
            known.gates,
            known.last,
            _needs(self._repositories),
            required,
        )
        return Imports(about, tries)

    # ---- what you're told -------------------------------------------------------------------------------------------

    def _told(self, found: Imported, tries: _Tries, failing: Sequence[str] = ()) -> str:
        name, runs = self._project.name, tries.last
        parts = [f"The project {name} is ready."]
        if not self.new:
            comes = f", with {new} in it" if (new := self._new()) else ""
            parts = [f"The project {name} is imported again{comes}."]
        for gate in SCRIPTS:
            run = runs.get(gate)
            took = "" if run is None else f" took {_long(run.seconds)}{'' if run.ok else ', failed'} and"
            what = "is for the coders" if gate == CHECK else "is the whole suite, before each merge"
            parts.append(f"`{gate}` {what}. It{took} runs:\n\n```\n{tries.shown(gate)}\n```")
        if not found.has_tests:
            parts.append("There are no tests, so the two only run what there is, such as the build and the linter.")
        if failing:
            tests = "\n".join(f"- {test}" for test in failing)
            parts.append(
                f"Some tests fail in its main branch already:\n\n{tests}\n\nFixing them is its first epic, which is "
                "Ready already. Nothing else starts there until that is merged or cancelled."
            )
        if len(self._repositories) > 1:
            there = Repositories(
                [one.name for one in self._repositories], _needs(self._repositories) | dict(found.needs)
            )
            parts.append(
                f"When something changes several of its repositories, they're merged in this order: "
                f"{', '.join(there.in_order())}. It follows from what they need of each other, which `project.yaml` "
                f"has as `needs`:\n\n{in_words(there.needs, there)}"
            )
        parts.append(f"All of it is in {self._project.settings}, also what merging requires. You can change it there.")
        return "\n\n".join(parts)

    def _new(self) -> str:
        """The repositories that come into a project that is there, in words. Empty: none do."""
        before, _ = self._uses.looks.read(self._project, folders=True)
        there = {one.address for one in (() if before is None else before.repositories)}
        names = [one.name for one in self._comes if one.address not in there]
        return listed(names) if names else ""

    def _not_added(self, why: str) -> str:
        if self.new:
            return f"The project {self._project.name} isn't added, and nothing of it is left here. {why}"
        return f"{self._new()} can't be added to {self._project.name}, which works on as before. {why}"

    def _gave_up(self, why: str) -> GaveUp:
        return GaveUp(self._ask_you(why))

    def _ask_you(self, why: str) -> str:
        name = self._project.name
        what = f"The project {name} couldn't be imported"
        if not self.new:
            comes = f", with {new} in it" if (new := self._new()) else ""
            what = f"The project {name} couldn't be imported again{comes}. It works on as before"
        how = "Answer here, in this thread, and the import begins again with your answer"
        return f"{what}. {why.strip().rstrip('.')}.\n\n{how}."

    # ---- when it's done ---------------------------------------------------------------------------------------------

    def save(self, holder: str, chain: Chain) -> None:
        """While nothing of the project runs. It can be done again, until its folder is thrown away. Raises `GitFailed`,
        `OSError`, `Wrong`, `Refusal` and `StoreInUse`. And `ChangedMeanwhile`: then it has to be imported again, and
        nothing was saved."""
        assert self._done is not None
        project, end, found = self._project, self._done.end, self._done.end.found
        self._home.remove_leftover()
        if not self._done.has_settings:
            try:
                self._save_settings(self._done)
            except ChangedMeanwhile:
                os.replace(self._home.done, self._home.last)
                raise
            self._done = replace(self._done, has_settings=True)
            self._done.write(self._home.done)
        for one in self._repositories:
            source, there = self._copy(one.name), _of(project, self._repositories, one.name)
            if source.exists() and not there.exists():
                worktrees = source / "worktrees"
                if worktrees.exists():
                    remove_folder(worktrees)
                there.parent.mkdir(parents=True, exist_ok=True)
                os.replace(source, there)
            its = Central(there, one.address, one.branch, "")
            if not its.is_adopted(its.main):
                its.forget_adoption()  # else it would be imported once more
        now, names = self._uses.clock(), [one.name for one in self._repositories]
        with (
            take_lock(project.database, holder) as lock,
            closing(migrated_store(project, lock, now, self._uses.say, chain)) as store,
        ):
            its = settings_of(project, self._uses.providers)
            core = Core(store, self._uses.clock, team=its.team, repositories=names)
            if isinstance(end, FailingTests):
                core.ready_at_once(_first_epic(end.tests, its, self.id), holds_up=True)
            if found.missing:
                asks = "\n".join(f"- {question}" for question in found.missing)
                text = (
                    "I know most of what has to be observed when something is merged here. This couldn't be found "
                    f"out:\n\n{asks}\n\nNobody waits for the answer. Whatever you answer here is taken down."
                )
                key = f"requirements of {' '.join(names)}"
                core.chat.tell(Told(key, text, place=Place(GENERAL), author=DEV_LEAD))

    def _save_settings(self, done: _Done) -> None:
        """What was changed since the import began stays."""
        name, found, settings = self._project.name, done.end.found, self._uses.settings
        requirements = self._project.requirements.name

        def changed(before: Mapping[str, File]) -> Mapping[str, File]:
            if self._differs(done, before):
                raise ChangedMeanwhile
            needs = found.needs  # how an epic gets into them can be another way now
            self._repositories = tuple(
                replace(one, needs=needs.get(one.name, one.needs)) for one in self._all_repositories()
            )
            text = self._text()
            if self.new and found.branch_prefix is not None and _has_usual_prefix(text):
                text = _with(text, "branch_prefix", found.branch_prefix)
            # no agent has to have kept what came while another one was at work
            then = _words(settings.files(name, self._home.begun.read_text()), requirements)
            files = {file: there for file, there in before.items() if not file.startswith(f"{GATES}/")}
            files["project.yaml"] = _file(text)
            files[requirements] = _file(with_changes(found.requirements, then, _words(before, requirements)))
            return files | {f"{GATES}/{file}": _file(there) for file, there in gate_files(found).items()}

        settings.change(name, changed, f"The project {name} is imported")


@dataclass(frozen=True)
class _Halted:
    """What its agent works with. When the swarm is started again, the import begins again."""

    settings: Settings
    checkout: Checkout
    tries: _Tries
    role: Imports
    file: Path  # what is said in it


@dataclass(frozen=True)
class _Known:
    """What the settings said when it began."""

    requirements: str
    gates: str | None  # the folder with a copy of them. None: there are none
    last: Last | None


def _with(text: str, name: str, value: object) -> str:
    """The text of a `project.yaml` with this setting. Raises `Wrong`, with what to do about it."""
    try:
        return with_value_at(text, (name,), value)
    except CannotBeEdited:
        how = f"Write `{name}` in project.yaml without & and *, each value where it belongs"
        raise Wrong(f"The import can't change `{name}` in project.yaml the way it's written there. {how}") from None


def _gates_among(files: Mapping[str, File]) -> dict[str, File]:
    """By their names in the folder `gates`."""
    return {file.removeprefix(f"{GATES}/"): there for file, there in files.items() if file.startswith(f"{GATES}/")}


def _words(files: Mapping[str, File], name: str) -> str:
    return files[name].data.decode(errors="replace") if name in files else ""


def _needs(repositories: Sequence[Repository]) -> dict[str, tuple[str, ...]]:
    """Of each of them of which it's known."""
    return {one.name: one.needs for one in repositories if one.needs is not None}


def _has_usual_prefix(text: str) -> bool:
    """Nobody has chosen another one."""
    usual = yaml.safe_load(PROJECT)["branch_prefix"]
    return cast(dict[str, Any], yaml.safe_load(text)).get("branch_prefix", usual) == usual


def with_changes(found: str, before: str, now: str) -> str:
    """The requirements that were found, with each line that was added, changed or removed between `before` and `now`.
    Done again with what came of it as `now`, it stays the same."""
    old, new, lines = ([line.rstrip() for line in text.strip().splitlines()] for text in (before, now, found))
    lines = [line for line in lines if not line or line not in old or line in new]
    above = None  # the line there that is also here
    for line in filter(None, new):
        if line not in lines:
            if line in old:
                continue  # it was left out on purpose
            lines.insert(len(lines) if above is None else lines.index(above) + 1, line)
        above = line
    return "\n".join(lines).strip() + "\n"


def _first_epic(tests: Sequence[str], settings: Settings, id: str) -> WriteEpic:
    these = "\n".join(f"- {test}" for test in tests)
    story = StoryText(
        "The tests that fail already",
        f"These tests fail in the main branch, before anybody has changed anything:\n\n{these}\n\nFind out for each "
        "one whether the test or the code is wrong, and put that right.",
        {1: "All of these tests pass", 2: "No test is left out, loosened or skipped for it"},
    )
    return WriteEpic(
        id=f"import-{id}",
        title="Fix the tests that already fail",
        text="Some tests failed when the project was imported. As long as they do, nobody can tell whether a change "
        "breaks something. So nothing else starts before this is merged or cancelled.",
        stories=(story,),
        source="the import",
        approval=settings.approval,
    )


# ---- trying what it hands in ----------------------------------------------------------------------------------------


class _Tries:
    """Runs the two gates as they're run later: check in a container with its tools, the whole suite on the machine."""

    def __init__(
        self,
        home: ProjectHome,
        text: str,
        settings: Settings,
        worktrees: Worktrees,
        version: str,
        uses: With,
        stop: threading.Event,
        comes_to: Callable[[Step, str | None], None],
    ):
        """`comes_to`: hears what is tried."""
        self.last: dict[str, GateRun] = {}  # of what was tried last, by the gate
        self._home = home
        self._text_of_project = text
        self._settings = settings
        self._worktrees = worktrees
        self._version = version
        self._uses = uses
        self._stop = stop
        self._comes_to = comes_to
        self._given: Imported | None = None
        self._run: Alone | None = None
        parts = worktrees.parts(version)
        self._central = {name: (one.central, parts[name]) for name, one in worktrees.each.items()}
        self.adopted = {name: central.is_adopted(commit) for name, (central, commit) in self._central.items()}

    def of(self, run: Alone) -> None:
        """For whom it's tried."""
        self._run = run

    # what it hands in

    def read(self, raw: Raw) -> Imported:
        wrong: list[str] = []
        others = [name for name, adopted in self.adopted.items() if not adopted]
        for gate, script in (CHECK, raw.check), (VERIFY, raw.verify):
            if others and not script:
                wrong.append(f"{gate}: is empty, and {listed(others)} has none of its own")
            elif script and not others:
                why = "the repository is adopted" if len(self.adopted) == 1 else "all repositories are adopted"
                wrong.append(f"{gate}: {why}, so leave this empty. Its own `just {gate}` runs by itself")
        names = list(self.adopted)
        if len(names) > 1 and (unsaid := [name for name in names if name not in raw.needs]):
            wrong.append(f"needs: say which other repositories {listed(unsaid)} needs, with [] for none")
        wrong += [
            f"needs.{name}: there is no such repository, only {', '.join(names)}"
            for name in raw.needs
            if name not in names
        ]
        wrong += [f"needs.{name}: {why}" for name, why in wrong_needs(names, raw.needs)]
        gates = yaml.safe_dump(dict(raw.gates))
        if _has_a_secret(raw.check, raw.verify, raw.requirements, gates, *raw.missing, *raw.support.values()):
            wrong.append(FOUND)
        settings = self._settings
        try:
            text = self._text_of_project
            if raw.branch_prefix is not None:
                # only to see whether it can be one. How you wrote the file is nothing that the agent can change
                text = yaml.safe_dump(yaml.safe_load(text) | {"branch_prefix": raw.branch_prefix})
            uses = (self._uses.shared, self._uses.providers)
            settings = read_project(
                *(settings.name, text, gates, *uses),
                adopted=None,  # whether the protected files fit is for you to put right, and told when it starts
                swarm=self._home.of.root,
            )
        except Wrong as error:
            wrong += error.problems
        if wrong:
            raise Refused(*wrong)
        return Imported(
            *(raw.check, raw.verify, raw.support, settings.tools),
            silence={gate: settings.gates[gate].silence for gate in SCRIPTS},
            requirements=raw.requirements,
            missing=raw.missing,
            branch_prefix=raw.branch_prefix,
            has_tests=raw.has_tests,
            needs=raw.needs if len(names) > 1 else {},
        )

    def look_through(self, *texts: str) -> None:
        if _has_a_secret(*texts):
            raise Refused(FOUND)

    def shown(self, gate: str) -> str:
        """What it runs, for you: a few lines of it."""
        assert self._given is not None
        own = [f"cd {name} && just {gate}" for name, adopted in self.adopted.items() if adopted]
        script = self._given.check if gate == CHECK else self._given.verify
        lines = [line for line in script.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        more = [*own, *lines]
        return "\n".join([*more[:LINES], *(["…"] if len(more) > LINES else [])])

    def _last_line(self, gate: str) -> str:
        """What most of its work is in, when it's short."""
        last = self.shown(gate).rpartition("\n")[2].strip()
        return gate if last in ("", "…") else last

    # the gates

    def tried(self, given: Imported) -> Tried:
        self._given, self.last = given, {}
        first = self._gate(CHECK)
        if not first.ok:
            return first
        second = self._gate(VERIFY)
        return replace(second, said=f"{first.said}\n\n{second.said}")

    def whole_suite(self) -> Tried | None:
        return None if VERIFY in self.last else self._gate(VERIFY)

    def _gate(self, gate: str) -> Tried:
        begun = self._uses.clock()
        self._comes_to("finding_out" if gate == CHECK else "running", f"Trying {self._last_line(gate)}")
        try:
            tried = self._tried(gate)
            if not tried.ok:  # else the next one follows, or it's over
                self._comes_to("finding_out", None)
            return tried
        finally:
            assert self._run is not None
            self._run.not_its_time(self._uses.clock() - begun)

    def _tried(self, gate: str) -> Tried:
        """On a copy of the code that nobody has changed. The agent can't write there."""
        checkout, files = self._put_there()
        settings = self._with_gates(files)
        there = gates_in(
            lambda repository, name: self._text(files, repository, name), self._names(files), settings, self._home
        )
        before = self._worktrees.tree_of(checkout.folder)
        gates = Gates(
            Crew(self._uses.containers, self._home, settings),
            Machine(str(self._home.folder.absolute()), self._uses.base),
            *(self._home, settings, self._uses.clock, self._uses.turnstile),
        )
        if gate == VERIFY:
            run = self._ran(gates, gate, checkout, before, there, None)
        else:
            room = Thinker(
                *(self._uses.containers, self._home.agents / "check", self._home.ci_caches, there.tools),
                name=f"coder-import-{self._home.name}",
                sees=what_it_sees(self._home, settings, replace(there.tools, caches={}), ci=True),
                images=self._uses.images(self._home.name),
            )
            try:
                with room.lent() as container:
                    run = self._ran(gates, gate, checkout, before, there, container)
            except BuildFailed as failed:
                return Tried(False, f"The image can't be built from `tools`, so check didn't run.\n\n{failed}")
            finally:
                room.stop()
        if run.why == STOPPED:
            raise Stopped("the import was stopped")
        if run.why == BROKE:
            return Tried(False, f"{gate} couldn't run to its end, so there is no result.\n\n{output(run)}")
        self.last[gate] = run
        said = f"{gate} {'passed' if run.ok else 'failed'} after {_long(run.seconds)}.\n\n{output(run)}".rstrip()
        if changed := self._changed(checkout, before, files):
            how = "Neither gate may do that. Let it work on a copy"
            names = "\n".join(f"- {name}" for name in changed)
            said = f"{said}\n\nThese files changed while {gate} ran:\n\n{names}\n\n{how}."
        return Tried(run.ok and not changed, said, failed=not run.ok, changed=bool(changed))

    def _ran(
        self, gates: Gates, gate: str, checkout: Checkout, tree: str, there: GatesThere, container: Container | None
    ) -> GateRun:
        number = _next(self._home.gates, ".log").stem
        return gates.run(
            *(gate, checkout, tree, number, there),
            container=container,
            what="its import",
            order=(0, 0, 0),
            on_line=lambda _: None,
            on_wait=lambda _: None,
            on_held=lambda _: None,
            stop=self._stop,
        )

    # the files

    def _names(self, files: Mapping[str, str]) -> list[str]:
        has = any(gate in files for gate in SCRIPTS)
        return [*self._central, *([GATES] if has else [])]

    def _with_gates(self, files: Mapping[str, str]) -> Settings:
        given = self._given
        assert given is not None
        gates = {
            gate: replace(one, silence=given.silence[gate], where="machine" if gate == VERIFY else "container")
            for gate, one in self._settings.gates.items()
        }
        return replace(self._settings, gates=gates, tools=given.tools)

    def _text(self, files: Mapping[str, str], repository: str, name: str) -> str | None:
        if repository == GATES:
            return files.get(name)
        central, commit = self._central[repository]
        return central.text(commit, name)

    def _put_there(self) -> tuple[Checkout, dict[str, str]]:
        assert self._given is not None
        checkout = self._worktrees.ci(self._home.ci_worktree, self._version)
        files, folder = gate_files(self._given), checkout.folder / GATES
        if folder.exists():
            remove_folder(folder)
        if any(gate in files for gate in SCRIPTS):
            for name, text in files.items():
                write_whole(folder / name, text, 0o755 if text.startswith("#!") else 0o644)
        return checkout, files

    def _changed(self, checkout: Checkout, before: str, files: Mapping[str, str]) -> list[str]:
        now = self._worktrees.tree_of(checkout.folder)
        found = [] if now == before else list(self._worktrees.changed(before, now))
        if len(self._central) == 1:
            found = [f"{next(iter(self._central))}/{name}" for name in found]
        folder = checkout.folder / GATES
        there = {str(file.relative_to(folder)): file for file in folder.rglob("*") if not file.is_dir()}
        same = {name for name, file in there.items() if name in files and file.read_bytes() == files[name].encode()}
        wanted = files.keys() if folder.exists() else set[str]()
        return found + sorted(f"{GATES}/{name}" for name in (there.keys() | wanted) - same)


def _has_a_secret(*texts: str) -> bool:
    return any(map(has_a_known_secret, texts))


def gate_files(found: Imported) -> dict[str, str]:
    """What is in the folder `gates` of the settings, by its name there."""
    tools = {"base": found.tools.base, "setup": list(found.tools.setup), "caches": dict(found.tools.caches)}
    quiet = {gate: {"silence_minutes": round(time.total_seconds() / 60)} for gate, time in found.silence.items()}
    scripts = {CHECK: found.check, VERIFY: found.verify}
    return {
        **{gate: f"{script}\n" for gate, script in scripts.items() if script},
        "gates.yaml": yaml.safe_dump({**quiet, "tools": tools}, sort_keys=False, allow_unicode=True),
        **{f"support/{name}": text for name, text in found.support.items()},
    }


def _file(text: str) -> File:
    return File("100755" if text.startswith("#!") else "100644", text.encode())


def _of(home: ProjectHome, repositories: Sequence[Repository], name: str) -> Path:
    """The central copy of this one of them. The first one's has no name."""
    return home.repo if name == repositories[0].name else home.repository(name)


def _next(folder: Path, suffix: str) -> Path:
    """A file that isn't there yet, for the next one of its kind."""
    folder.mkdir(parents=True, exist_ok=True)
    number = 1
    while (file := folder / f"import-{number}{suffix}").exists():
        number += 1
    return file


def _long(seconds: float) -> str:
    if seconds < 90:
        return f"{max(1, round(seconds))} second{'' if round(seconds) <= 1 else 's'}"
    return f"{round(seconds / 60)} minutes"
