"""The outer loop: it goes through the loops of all projects, and does what they share.

Its thread is the only one that uses their cores. So whatever waits for a network, for Docker or for many files to be
removed has a thread of its own, and one project never holds up the others: see `_do_beside` and `_halt`. An error in
the loop of one project ends only that one, and `#help` says so. The shared database knows the state of each project,
and the settings which projects there are.
"""

import os
import sqlite3
import threading
import uuid
from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import ExitStack, closing, suppress
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from typing import IO, Any, Literal
from urllib.parse import quote

import yaml

from swarm_cafe import letters
from swarm_cafe.chat.chat import Place, Post, React, Seen
from swarm_cafe.chat.saving import refusal
from swarm_cafe.chat.team import ASSISTANT, HELP, HUMAN, Team
from swarm_cafe.connectors.merge_requests import Refused, SignInRefused, Unreachable, for_the_website
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import NotAllowed
from swarm_cafe.core.shown import sending
from swarm_cafe.core.steps import known as known_input
from swarm_cafe.home import Damaged, Home, ProjectHome, remove_folder, write_whole
from swarm_cafe.packaged import docs
from swarm_cafe.projects import archive
from swarm_cafe.projects.accounts import Accounts, Asks, OneAccount, Refusals
from swarm_cafe.projects.adding import CanBeAdded, CanNot, Reach, try_out
from swarm_cafe.projects.adding import Known as There
from swarm_cafe.projects.adopting import adopted_in
from swarm_cafe.projects.backup import Backup
from swarm_cafe.projects.changing import (
    NOT_HERE,
    FileChanged,
    FileName,
    InUse,
    ScriptName,
    nothing_changes,
    path_of,
    script,
    seen,
    setting,
    text_of,
    told,
)
from swarm_cafe.projects.commands import (
    CLOSED,
    COMES_BACK,
    Order,
    ProjectShown,
    Register,
    Yours,
    adopted_of,
    adopted_since,
    cannot_be_done,
    check_that_git_knows_you,
    orders,
    says_adopted,
)
from swarm_cafe.projects.editing import CannotBeEdited
from swarm_cafe.projects.help import Answering, Help
from swarm_cafe.projects.importing import (
    ChangedMeanwhile,
    FailingTests,
    GaveUp,
    Import,
    ImportEnd,
    NeedsYourMachine,
    NotAdded,
    Ready,
    With,
)
from swarm_cafe.projects.looking import SUITE, Look, Looks, service_of
from swarm_cafe.projects.outages import Outages, Reached, refused_now
from swarm_cafe.projects.secrets import without_secrets
from swarm_cafe.projects.settings import (
    Way,
    project_text,
    repositories_of,
    repository_from,
    shared_of,
    usual_tools,
    with_value_at,
    write_project,
)
from swarm_cafe.projects.store import ProjectState, Refusal, SharedStore, migrated_store, only_reading, usable
from swarm_cafe.projects.takeover import OLD, lacks, read_the_lines
from swarm_cafe.projects.turns import Turns
from swarm_cafe.providers import Provider
from swarm_cafe.repo.central import Central
from swarm_cafe.repo.git import GitFailed, Stopped
from swarm_cafe.repo.worktrees import Worktrees
from swarm_cafe.runner.commands import listed
from swarm_cafe.runner.containers import Containers, ContainersFailed, Mount
from swarm_cafe.runner.crew import Thinker
from swarm_cafe.runner.desk import Desk
from swarm_cafe.runner.gates import Turnstile
from swarm_cafe.runner.machine import environment, machine_of
from swarm_cafe.runner.service import Contact, OnGitHub, Pauses
from swarm_cafe.runner.swarm import WAIT, Swarm, fetch_main
from swarm_cafe.settings import ONLY_REMOTES, SCRIPTS, Repository, Settings, Wrong, is_folder, team_of
from swarm_cafe.store.db import OlderSchema, Store, StoreInUse, reading, take_lock
from swarm_cafe.store.versions import CHAIN, Chain

IDLE = 1.0  # seconds that it waits while nothing runs
_PATIENCE = 10.0  # seconds that what is done beside the loop gets when the swarm stops, such as building an image
_FAILED = "import_failed "  # how the key of what you're told about one begins
_DELETED = "deleted "  # and of one that is gone
IMPORTED, NOT_ADDED = "imported ", "not added "  # and of how an import ended
ORDER = "order "  # and of what came of something you asked for
_WAITS = "It waits for a service that it needs before it can start"
_NOBODY_WORKS: dict[ProjectState, str] = {  # of one that is being deleted, nothing is `known`
    "importing": "it's still being imported",
    "import_failed": "its import needs your answer in #help",
    "archived": "it's archived",
}


@dataclass(frozen=True)
class _Trouble:
    """With a service, about which you're told once for all projects."""

    where: str
    error: Unreachable | SignInRefused


class _KeepsOut(Exception):
    """Why a project can't start."""

    def __init__(
        self,
        problems: Sequence[str] = (),
        troubles: Sequence[_Trouble] = (),
        *,
        again: bool = False,
        state: Literal["wrong", "needs_remote"] = "wrong",
        about: Sequence[str] | None = None,
    ):
        """`again`: it's worth another try while the swarm runs. `about`: what tells the problems from others, when
        their texts are different each time."""
        super().__init__("\n".join([*problems, *(f"{_WAITS}. {for_the_website(one.error)}" for one in troubles)]))
        self.problems = "\n".join(problems)
        self.troubles = {one.where: one.error for one in reversed(troubles)}  # the first one of each counts
        self.again = again or bool(troubles)
        self.state: Literal["wrong", "needs_remote"] = state
        self.about = (state, *(problems if about is None else about))

    def is_like(self, other: _KeepsOut) -> bool:
        return self.about == other.about and self._refused() == other._refused()

    def _refused(self) -> dict[str, str]:
        """What is said about a service that is away is different each time."""
        return {where: str(error) if isinstance(error, SignInRefused) else "" for where, error in self.troubles.items()}


class _TakenOut(Exception):
    """One of these isn't adopted any more, and nothing else says how it's checked. So the project is imported again."""

    def __init__(self, repositories: tuple[Repository, ...]):
        super().__init__("a repository of it isn't adopted any more, so it's imported again before it goes on")
        self.repositories = repositories


@dataclass
class _Out:
    """A project that can't start now."""

    why: _KeepsOut
    contact: Contact  # so that `Outages` hears of the services
    sign_ins: object  # what was saved of them when it was tried last
    pause: float  # seconds
    due: datetime  # when it's tried again


@dataclass(frozen=True)
class _Ready:
    """What a project needs to start, with its code. So its loop asks nobody for it any more."""

    settings: Settings
    github: Mapping[str, OnGitHub]
    worktrees: Worktrees
    waits: Sequence[str]  # what it lacks and can start without
    answers: Sequence[tuple[Central, Exception | None]]  # whether its remotes have answered, as `Central.noted` hears


@dataclass
class _Open:
    swarm: Swarm
    needs: ExitStack[bool | None]  # what it uses, which ends after it
    halting: bool = False  # it only ends what runs. What comes after that is up to the project's state
    closing: threading.Thread | None = None  # ends what is left once nothing runs


class _Beside[T]:
    """What is done for a project in a thread of its own. Only then `then` gets what came of it, in the thread of the
    loop."""

    def __init__(
        self,
        name: str,
        work: Callable[[threading.Event], T],
        then: Callable[[T | Exception], None],
        before: _Beside[Any] | None,
        ended: Callable[[], None],
    ):
        self.stop = threading.Event()  # nobody needs it any more
        self._work = work
        self._then = then
        self._before = before
        self._ended = ended
        self._came: T | Exception | None = None
        self.thread = threading.Thread(target=self._run, name=f"project {name}", daemon=True)

    def _run(self) -> None:
        if self._before is not None:
            self._before.thread.join()
            self._before = None
        try:
            self._came = self._work(self.stop)
        except Exception as error:
            self._came = error
        self._ended()

    def go_on(self) -> None:
        """Only when its thread has ended."""
        self._then(self._came)  # pyright: ignore[reportArgumentType]


class Projects:
    def __init__(
        self,
        home: Home,
        shared: SharedStore,
        containers: Callable[[str, str | None], Containers],
        providers: Mapping[str, Provider],
        clock: Callable[[], datetime],
        say: Callable[[str], None],
        looks: Looks,
        *,
        holder: str = "",
        chain: Chain = CHAIN,
        changed: Callable[[], None] = lambda: None,
    ):
        """`containers`: those of a project of a namespace. Without a project, they belong to none. `looks`: at
        whether a project is ready. `holder`: what the lock of each database says about this process. `changed`: is
        called after each transaction of a project.

        Raises `Wrong` when the shared settings are."""
        self._home = home
        self._shared = shared
        self._containers = containers
        self._providers = providers
        self._clock = clock
        self._say = say
        self._looks = looks
        self._holder = holder
        self._chain = chain
        self._changed = changed
        self._register = Register(home, looks, shared.projects)
        self.in_use = InUse(providers)  # for the website, which says what only counts from the next start
        self.in_use.reads(home, None)
        settings = shared_of(home, providers)
        self._stop_waiting = threading.Event()
        self.asks: Desk[Projects] = Desk(self, self._stop_waiting)  # for other threads, such as the website's
        self._turns = Turns(settings.limits.coders)
        self._port = settings.port
        self._turnstile = Turnstile(settings.slots)
        of_none, usual = containers(home.namespace, None), (home.trials / "cache", usual_tools())
        self._thinker = Thinker(of_none, home.thinker, *usual)
        asks = Asks(providers, self._thinker, self._stop_waiting.set)
        self._accounts = Accounts(home, clock, say, shared, asks)
        self.help = Help(shared, clock)
        sees = tuple(Mount(folder) for folder in docs())
        lives = Thinker(of_none, home.help / "agent", *usual, name=ASSISTANT, sees=sees)
        given = (providers, self._accounts, settings, clock, say)
        self._answering = Answering(home, self.help, lives, *given, self, self._stop_waiting)
        self._outages = Outages(shared, clock, say)
        self._backup = Backup(home, settings.backup, looks, self._tell)

        def images(name: str) -> Containers:
            return containers(home.namespace, name)

        self._uses = With(
            *(looks, of_none, images, providers),
            OneAccount(home, self._accounts, providers[settings.importer.provider], settings.importer, clock),
            *(
                settings,
                self._backup.settings,
                self._turnstile,
                environment(os.environ, providers),
                clock,
                say,
                self._stop_waiting.set,
                changed,
            ),
        )
        self._imports: dict[str, Import] = {}
        self._saving: dict[str, tuple[Import, str]] = {}  # and what you're told, once nothing of the project runs
        self._ending: dict[str, Import] = {}  # nobody needs them any more, but something of them can still run
        self._asked_you: dict[str, str] = {}  # imports that wait for your answer to this message, by its key
        self._open: dict[str, _Open] = {}
        self._out: dict[str, _Out] = {}
        self._starting: set[str] | None = set()  # those that weren't tried yet. None: you know that all were
        self._finishing: set[str] = set()  # those of them that were archived, until what runs has ended
        self._beside: dict[str, _Beside[Any]] = {}
        self._several = False  # so whoever says something says which project it's about
        self._took_turn = False  # somebody has started a coder or an epic, so others may be next

    # ---- the loop ---------------------------------------------------------------------------------------------------

    def recover(self) -> None:
        """Ends what a killed swarm left behind, and gets each project ready that can work. Before anything else."""
        self._containers(self._home.namespace, None).clean()
        machine_of(self._home, {}).clean()
        self._backup.begin()
        self.help.end_what_was_open()
        names, known = self._register.names(), self._shared.projects()
        self._several = len(names) > 1
        for name in names:
            state, importing = known[name].state if name in known else None, self._home.project(name).importing
            if state not in CLOSED and importing.done.exists() and not importing.failed.exists():
                self._import(name)  # which is only saved, and before anything of the project runs
            elif state not in CLOSED:
                self._get_ready(name)
            elif state == "archived":
                self._rest(name, comes_back=known[name].why == COMES_BACK)
            elif state == "deleting":
                if (why := known[name].why) is not None:
                    self._is_not_added(name, why, new=True)
                else:
                    self._delete(name)
            elif importing.failed.exists():
                self._wait_for_you(name)
            else:
                self._shared.comes_to(name, "importing")
                self._import(name)
        self._starting = {name for name in names if name not in known or known[name].state not in CLOSED}

    def tick(self) -> bool:
        """Every project's loop once, and the shared work. False: nothing runs, and nothing can. It never waits."""
        self._stop_waiting.clear()  # before anything else, so nothing that comes meanwhile is missed
        works = self._took_turn = False
        self.asks.work_off(0)
        self._accounts.look(self._clock())
        self._do_what_you_asked_for()
        for name, there in list(self._open.items()):
            if there.halting:
                works |= self._halt(name, there)
                continue
            try:
                if name in self._finishing:
                    works |= self._finish(name, there)
                    continue
                works |= there.swarm.tick()
            except Exception as error:
                if name in self._finishing:  # it's archived all the same
                    self._say(f"The project {name} couldn't be stopped well: {_named(error)}")
                else:
                    self._is_wrong(name, f"its loop ended with an error: {_named(error)}")
                there.halting = works = True
                continue
            swarm = there.swarm
            self._turns.looked(name, busy=swarm.coders, waits=swarm.wants_more, took=swarm.took_turn)
            self._took_turn |= swarm.took_turn
        self._try_again()
        self._look_for_answers()
        self._look_for_what_was_taken_out()
        works |= self._go_on_importing()
        works |= self._look_beside()
        works |= self._answering.tick()
        self._say_that_it_runs()
        self._look_at_the_services()
        self._backup.look()
        return works

    def run(self, stop: threading.Event, stops_first: Callable[[], None] = lambda: None) -> None:
        """Until `stop` is set. Then it stops everything, and returns when that is saved. `stops_first`: ends what asks
        this loop. `wake` makes it notice at once that it has to stop."""
        try:
            while not stop.is_set():
                works = self.tick()
                if stop.is_set() or works and self._took_turn:
                    continue
                self._stop_waiting.wait(WAIT if works else IDLE)
        finally:
            try:
                stops_first()
            finally:
                self.stop()

    def wake(self) -> None:
        """Its loop doesn't wait any longer for something to happen. From any thread."""
        self._stop_waiting.set()

    def stop(self) -> None:
        """Ends everything that runs, and returns when it's saved and no container is left."""
        for one in (imports := [*self._imports.values(), *self._ending.values()]):
            one.stop.set()
        self._answering.stop()
        for beside in self._beside.values():
            beside.stop.set()
        for name in list(self._open):
            self._end(name)
        for beside in self._beside.values():  # the next start does again what isn't finished
            beside.thread.join(_PATIENCE)
        self._beside.clear()
        for one in imports:
            one.join(_PATIENCE)
        self._accounts.stop()
        self._thinker.stop()
        self._backup.stop()

    # ---- what you write on the website -------------------------------------------------------------------------------

    def write(self, project: str | None, given: Post | React | Seen) -> int | None:
        """Gives back its number once it's saved, the first one when it's known already. None: the project doesn't run,
        so it's in its mailbox. `project`: None for `#help`. Raises `Refusal` and `NotAllowed`."""
        if project is None:
            return self.help.write(given)
        known = self._register.known(project)
        if why := _NOBODY_WORKS.get(known.state):
            raise Refusal(f"nobody works in {project}, since {why}")
        there = self._open.get(project)
        if there is not None and not there.halting:
            return there.swarm.write(given)
        return self._leave_in_mailbox(project, given)

    def answer_import(self, project: str, text: str) -> None:
        """What you say about an import that waits for it, in its thread in `#help`. Then it begins again. Raises
        `Refusal` and `NotAllowed`."""
        self._register.known(project)
        key = self._asked_you.get(project)
        if key is None or self._shared.answers(key):
            raise Refusal(f"the import of {project} doesn't wait for an answer now")
        self.help.write(Post(uuid.uuid4().hex, HUMAN, Place(HELP, self._shared.told(key)), text))

    def yours(self, stop: threading.Event) -> Yours:
        """What you can do with your projects, for a thread of the website. `stop`: ends what waits for a remote."""

        def left() -> None:
            self._changed()
            self._stop_waiting.set()

        return Yours(self._home, self._looks, stop, left)

    def change(self, project: str | None, file: FileName, path: Way, value: Any, was: str) -> str:
        """One setting, in a commit of its own. `project`: None for what all of them share. `was`: `seen` of the file
        that you've looked at. Gives back the new one. Raises `FileChanged`, `WrongAt` and `Refusal`."""
        self._can_change(project)
        adopted = None if project is None else self._adopted(project)
        how = setting(self._home, project, file, path, value, self._providers, adopted)
        return self._write(project, file, how, told(path), was)

    def change_script(self, project: str, name: ScriptName, text: str, was: str) -> str:
        """What a gate runs, or what has to be observed when something is merged. As `change`."""
        self._can_change(project)
        there = path_of(self._home, project, name)
        if name in SCRIPTS and not there.exists():
            settings, _ = self._looks.read(self._home.project(project), folders=True)
            names = set[str]() if settings is None else {one.name for one in settings.repositories}
            if names and names <= set(self._adopted(project) or ()):
                raise Refusal(f"{project} says in its own repository how it's checked, so it has no script here")
        return self._write(project, name, script(name, text), name, was)

    def _can_change(self, project: str | None) -> None:
        if project is not None and (why := nothing_changes(project, self._register.known(project).state)) is not None:
            raise Refusal(why)

    def _write(
        self, project: str | None, file: FileName | ScriptName, how: Callable[[str], str], what: str, was: str
    ) -> str:
        path, now = path_of(self._home, project, file), was

        def new(there: bytes | None) -> bytes:
            nonlocal now
            if seen(there or b"") != was:
                raise FileChanged
            data = how(text_of(there or b"")).encode()
            now = seen(data)
            return data

        name = str(path.relative_to(self._home.settings))
        try:
            self._backup.settings.write(name, new, f"{name}: {what} was changed on the website")
        except GitFailed as failed:
            raise _not_saved(failed) from None
        else:
            return now
        finally:
            self._changed()  # also when somebody else has changed the file, so that you see that

    def _adopted(self, project: str) -> Collection[str] | None:
        """Which of its repositories are. None: nobody knows it, or it doesn't matter."""
        its = self._home.project(project)
        settings, _ = self._looks.read(its, folders=True)
        if settings is None or (its.settings / OLD).exists():
            return None
        there = self._open.get(project)
        if there is None or there.halting:
            return adopted_of(its, settings.repositories)
        return adopted_since(there.swarm.adopted, there.swarm.repositories, settings.repositories)

    def back_up_nowhere(self) -> None:
        """No change is pushed any more. What the remote has stays there. Raises `Refusal`."""
        try:
            self._name_backup(None)
        except GitFailed as failed:
            raise _not_saved(failed) from None
        except CannotBeEdited:
            raise Refusal(NOT_HERE) from None
        finally:
            self._changed()

    def _name_backup(self, address: str | None) -> None:
        def new(there: bytes | None) -> bytes:
            return with_value_at(text_of(there or b""), ("backup",), address).encode()

        what = "The settings aren't backed up any more" if address is None else "The settings are backed up"
        self._backup.settings.write(self._home.shared.name, new, what)
        self._backup.name(address)

    def _leave_in_mailbox(self, name: str, given: Post | React | Seen) -> int | None:
        """Its number when it's saved already. What could never be taken is refused now."""
        home = self._home.project(name)
        waiting = letters.read(home.chat)
        with only_reading(home.database, home.copies, self._home, self._chain) as con:
            if con is not None and (number := known_input(con, given.id)) is not None:
                return number
            if not isinstance(given, Seen) and (why := _refusal(con, team_of(home), given)) is not None:
                raise NotAllowed(why)
        if all(one.id != given.id for one in waiting):
            letters.put(home.chat, letters.packed(given), given.id)
            self._changed()
        return None

    def _not_taken(self, name: str, given: Post | React | Seen, why: str) -> None:
        """What waited in the mailbox of a project is wrong now. `#help` keeps the text, but nothing secret."""
        if isinstance(given, Post):
            place = given.place
            what = f"message in #{place.channel}" if place.ticket is None else f"comment on ticket {place.ticket}"
            text = f"Your {what} of {name} couldn't be taken: {why}. It said: {without_secrets(given.text)}"
            self._shared.tell(f"not taken {name} {given.id}", text)

    # ---- what you ask for on the website ----------------------------------------------------------------------------

    def _do_what_you_asked_for(self) -> None:
        """What can't be done yet stays for the next time, with all that comes after it for the same project."""
        waits: set[str] = set()
        for order, file in orders(self._home):
            if order.project in waits or order.what == "adopt" and self._is_starting(order.project):
                waits.add(order.project)
                continue
            again = not self._shared.begins(order.id)
            try:
                said = None if again and self._was_done(order) else self._do(order)
            except Exception as error:  # whatever it is, it would stop the next start too
                said = f"{cannot_be_done(str(order))}. That can't be done: {_named(error)}"
            if said is not None:
                self._tell(f"{ORDER}{order.id}", said)
            file.unlink()
            self._changed()

    def _do(self, order: Order) -> str | None:
        """What you're told about it at once. Raises `Refusal`."""
        match order.what:
            case "add":
                self.added(CanBeAdded(order.repositories, ()), order.project)
            case "add-repository":
                self.extended(order.project, CanBeAdded(order.repositories, ()))
            case "adopt":
                return says_adopted(self.adopt(order.project, order.repository), order.project)
            case "archive":
                self.archive(order.project)
            case "unarchive":
                if refused := self.unarchive(order.project):
                    raise Refusal(str(refused))
            case "delete":
                self.delete(order.project, order.typed)
            case "backup":
                self._name_backup(order.address)
        return None

    def _was_done(self, order: Order) -> bool:
        """Of one that was begun before the swarm was killed. The others can be done again."""
        known = self._shared.projects().get(order.project)
        match order.what:
            case "add":
                return known is not None
            case "add-repository":
                if self._home.project(order.project).importing.wanted.exists():
                    return True
                there = {(one.address, one.branch) for one in self._register.asked(order.project)}
                return all((one.address, one.branch) in there for one in order.repositories)
            case "unarchive":
                return known is None or known.state != "archived"
            case "delete":
                return known is None or known.state == "deleting"
            case _:
                return False

    def _is_starting(self, name: str) -> bool:
        """It gets ready beside the loop, so its own can begin at any moment. The loop of one that is unarchived can
        still finish a merge."""
        there = self._open.get(name)
        if there is None or there.halting:
            return there is not None or name in self._beside
        known = self._shared.projects().get(name)
        return known is not None and known.why == COMES_BACK

    # ---- adding -----------------------------------------------------------------------------------------------------

    def known(self) -> list[There]:
        """The repositories of all projects, for whoever wants to add another one."""
        return self._register.others("")

    def reach(self, stop: threading.Event) -> Reach:
        """How remotes are asked, until this is set. In any thread."""
        return self._looks.until(stop).reach()

    def added(self, found: CanBeAdded, name: str | None = None) -> str:
        """A new project with these repositories, which `try_out` has found to be good. It's imported first. Gives back
        its name, which is that of the first one unless `name` says it. Raises `Refusal`."""
        name = self._register.name_for(found, name)
        text = self.new_settings(found.repositories)
        if yaml.safe_load(text)["author"] is None:
            check_that_git_knows_you()
        self._shared.comes_to(name, "importing")  # first, as settings without it would be those of one that is ready
        write_project(self._home.project(name), text)
        self._several = len(self._register.names()) > 1
        self._import(name)
        return name

    def extended(self, name: str, found: CanBeAdded) -> tuple[str, ...]:
        """These repositories come into a project that is there. It's imported again for that, and works on meanwhile.
        Gives back how they're called in it. Raises `Refusal`."""
        new = self._register.new_in(name, found)
        self._wants(name, new)
        return tuple(one.name for one in new)

    def adopt(self, name: str, repository: str | None) -> int:
        """A repository of it is adopted with an epic, whose number it gives back. `repository`: None for the only one.
        Raises `Refusal`."""
        known = self._register.known(name)
        if name not in self._open or self._open[name].halting or known.state == "archived":
            raise Refusal(
                f"{name} doesn't run now: {known.why or known.state.replace('_', ' ')}. Try it again when it does"
            )
        return self._open[name].swarm.adopt(repository)

    def _look_for_what_was_taken_out(self) -> None:
        """A repository that isn't adopted any more has no gates, so its project is imported again."""
        for name, there in self._open.items():
            if there.swarm.taken_out and not there.halting and not self._home.project(name).importing.wanted.exists():
                self._wants(name, [])

    def _wants(self, name: str, repositories: Sequence[Repository]) -> None:
        """A project that is there is imported again, and these come into it. That is kept until it's done."""
        text = yaml.safe_dump(repositories_of(repositories), sort_keys=False, allow_unicode=True)
        write_whole(self._home.project(name).importing.wanted, text, 0o644)
        self._import(name)

    # ---- importing --------------------------------------------------------------------------------------------------

    def _import(self, name: str) -> None:
        """What it needs to know is on the disk, so the next start does the same."""
        project = self._home.project(name)
        wanted, comes, new = project.importing.wanted, list[Repository](), True
        if wanted.exists():
            new = False
            comes = [repository_from(one) for one in yaml.safe_load(wanted.read_text(encoding="utf-8"))]
        else:
            there, wrong = self._looks.read(project)
            if there is None:
                if not (project.settings / "project.yaml").exists():  # it was killed before anything was written
                    self._shared.forget(name)
                    return
                self._import_failed(name, "\n".join(wrong))
                return
        talked = self._shared.talked(f"{_FAILED}{name} since ", f"{_DELETED}{name} since ")
        self._imports[name] = Import(project, comes, self._uses, talked, new=new)

    def _go_on_importing(self) -> bool:
        """Whether something of an import runs."""
        self._ending = {name: one for name, one in self._ending.items() if one.works}
        works = bool(self._ending)
        for name, one in list(self._imports.items()):
            end = one.go_on()
            works |= one.works
            if one.new and end is None and one.why != self._shared.projects()[name].why:
                self._shared.comes_to(name, "importing", one.why)
            if end is not None:
                del self._imports[name]
                self._is_imported(name, one, end)
        return works

    def _is_imported(self, name: str, one: Import, end: ImportEnd) -> None:
        match end:
            case Ready() | FailingTests():
                self._saving[name] = one, end.text
                if name in self._open:
                    self._forget_beside(name)
                    self._open[name].halting = True  # and then it's saved
                else:
                    self._save_import(name)
            case NeedsYourMachine(text) | GaveUp(text):
                self._import_failed(name, text)
            case NotAdded(text):
                self._is_not_added(name, text, new=one.new)

    def _import_failed(self, name: str, text: str) -> None:
        key = f"{_FAILED}{name} since {self._clock().isoformat()}"
        write_whole(self._home.project(name).importing.failed, f"{key}\n{text}", 0o644)
        self._wait_for_you(name)

    def _wait_for_you(self, name: str) -> None:
        """For your answer in `#help` about an import that failed. Again, nothing changes."""
        key, _, text = self._home.project(name).importing.failed.read_text(encoding="utf-8").partition("\n")
        self._tell(key, text)
        if self._shared.projects()[name].state == "importing":  # else the project works without it
            self._shared.comes_to(name, "import_failed", text.split("\n\n")[0])
        self._asked_you[name] = key

    def _is_not_added(self, name: str, text: str, *, new: bool) -> None:
        """Again after a crash, it ends in the same way."""
        project, containers = self._home.project(name), self._containers(self._home.namespace, name)
        if new:
            since = self._shared.comes_to(name, "deleting", text).since.isoformat()
        else:  # the project stays as it is, but what was asked for is written anew each time
            since = project.importing.wanted.stat().st_mtime_ns

        def remove(_: threading.Event) -> None:
            if new:
                archive.delete(project, containers, self._backup.settings)
            else:
                project.importing.remove_leftover()
                project.importing.throw_away()
                project.importing.remove_leftover()

        def then(wrong: None | Exception) -> None:
            if wrong is not None:
                self._say(f"Not everything of what wasn't added to {name} could be removed. {_named(wrong)}")
            if new:
                self._shared.forget(name)
                self._several = len(self._register.names()) > 1
            self._changed()

        self._tell(f"{NOT_ADDED}{name} since {since}: {text}", text)
        self._do_beside(name, remove, then)

    def _save_import(self, name: str) -> None:
        """Nothing of the project runs."""
        one, text = self._saving.pop(name)

        def then(wrong: None | Exception) -> None:
            if isinstance(wrong, ChangedMeanwhile):
                self._import(name)  # and the project works on, if it did
            elif wrong is not None:
                self._import_failed(name, f"What the import found couldn't be saved. {_named(wrong)}")
            else:
                self._tell(f"{IMPORTED}{name} {one.id}", text)
            if wrong is None or not one.new:
                self._out.pop(name, None)
                self._shared.comes_to(name, "ready")
                if wrong is None:  # and only now, since the next start does all of this again until then
                    self._home.project(name).importing.throw_away()
                    self._changed()
                self._get_ready(name)

        self._do_beside(name, lambda _: one.save(self._holder, self._chain), then)

    def _look_for_answers(self) -> None:
        """What you say about an import that failed begins it again."""
        for name, key in list(self._asked_you.items()):
            if self._shared.answers(key):
                del self._asked_you[name]
                if self._shared.projects()[name].state == "import_failed":
                    self._shared.comes_to(name, "importing")
                self._home.project(name).importing.failed.unlink(missing_ok=True)
                self._import(name)
                self._changed()

    def _go_on_adding(self, name: str) -> None:
        """What a start finds of repositories that were being added to a project that works."""
        importing = self._home.project(name).importing
        if name in self._imports or name in self._asked_you or not importing.wanted.exists():
            return
        if importing.failed.exists():
            self._wait_for_you(name)
        else:
            self._import(name)

    def _stop_importing(self, name: str) -> None:
        """Its project is archived or deleted. Whoever removes its files waits for its end."""
        self._asked_you.pop(name, None)
        self._saving.pop(name, None)
        if (one := self._imports.pop(name, None)) is not None:
            one.stop.set()
            self._ending[name] = one

    def new_settings(self, repositories: Sequence[Repository]) -> str:
        """The file of a project that nobody has changed anything for yet."""
        return project_text(repositories)

    # ---- archiving and deleting -------------------------------------------------------------------------------------

    def archive(self, name: str) -> None:
        """A merge that is running is finished, and everything else is halted. Raises `Refusal`."""
        known = self._register.known(name)
        if known.state == "archived" and known.why != COMES_BACK:
            return
        self._shared.comes_to(name, "archived")
        self._stop_importing(name)
        self._out.pop(name, None)
        there = self._open.get(name)
        if there is None:
            self._tidy(name)
            return
        self._forget_beside(name)
        if not there.halting:
            self._finishing.add(name)

    def unarchive(self, name: str) -> CanNot | None:
        """It goes on where it was, once its remotes have said that they can be used, and its image is there again. When
        they haven't, it stays archived, and `#help` says why. Gives back what can be said without asking them. Raises
        `Refusal`."""
        refused = self._register.can_come_back(name)
        if refused is not None or self._register.known(name).why == COMES_BACK:
            return refused
        self._shared.comes_to(name, "archived", COMES_BACK)
        self._come_back(name)
        return None

    def delete(self, name: str, typed: str) -> None:
        """For good, with everything that is here of it. `typed`: its name, as you typed it. Raises `Refusal`."""
        self._register.can_be_deleted(name, typed)
        self._shared.comes_to(name, "deleting")
        if name in self._open:
            self._forget_beside(name)
            self._open[name].halting = True
        else:
            self._delete(name)

    def _come_back(self, name: str) -> None:
        """An archived project whose remotes can be used."""
        others, since = self._register.others(name), self._shared.projects()[name].since.isoformat()

        def ask(stop: threading.Event) -> None:
            if isinstance(
                refused := try_out(self._register.asked(name), others, self._looks.until(stop).reach()), CanNot
            ):
                raise Refusal(str(refused))

        def then(wrong: None | Exception) -> None:
            if wrong is not None:
                why = _named(wrong)
                how = "Unarchive it again once that is put right"
                text = f"The project {name} stays archived, since it can't go on:\n{why}\n{how}."
                self._tell(f"still archived {name} since {since}", text)
                self._shared.comes_to(name, "archived", why)
                if name not in self._open:
                    self._rest(name)
                return
            self._several = len(self._register.names()) > 1
            project = self._home.project(name)
            importing = project.importing
            half = importing.done.exists() and not importing.wanted.exists()
            if half or not project.database.exists():  # it was archived before it was imported
                importing.failed.unlink(missing_ok=True)
                self._shared.comes_to(name, "importing")
                self._import(name)
                return
            self._shared.comes_to(name, "ready")
            if name in self._open:  # a merge still runs. What it doesn't finish now, the project does afterwards
                self._finishing.discard(name)
                self._open[name].halting = True
            else:
                self._get_ready(name)

        self._do_beside(name, ask, then)

    def _rest(self, name: str, *, comes_back: bool = False) -> None:
        """An archived project that has no loop. Whatever the last start left of it is finished."""
        merges = self._stays_readable(name)
        if comes_back:
            self._come_back(name)
        elif merges:
            self._finish_merging(name)
        else:
            self._tidy(name)

    def _finish(self, name: str, there: _Open) -> bool:
        """Whether something of an archived project still runs. Its coders have their places until they've ended."""
        if there.swarm.finish(archive.ARCHIVED):
            self._turns.looked(name, busy=there.swarm.coders, waits=False, took=False)
            return True
        there.halting = True
        return self._halt(name, there)

    def _halt(self, name: str, there: _Open) -> bool:
        """Whether something of a loop that has to end still runs. The others don't wait for it, since a merge can be
        asking a remote, and an agent can have written many files. Afterwards the project does what its state says."""
        if there.closing is None:
            try:
                if there.swarm.halt():
                    self._turns.looked(name, busy=there.swarm.coders, waits=False, took=False)
                    return True
            except Exception as error:  # the next start does what is left
                self._say(f"The project {name} couldn't be stopped well: {_named(error)}")
            self._turns.looked(name, busy=0, waits=False, took=False)  # the others don't wait for what is left
            there.closing = threading.Thread(target=self._close, args=(name, there.swarm), name=f"end of {name}")
            there.closing.start()
        if there.closing.is_alive():
            return True
        self._leave(name)
        known = self._shared.projects()[name]
        if name in self._saving:
            self._save_import(name)
        elif known.state == "ready":
            self._get_ready(name)
        elif known.state == "deleting":
            self._delete(name)
        elif known.state == "archived" and known.why != COMES_BACK:  # else it's decided once its remotes answer
            self._tidy(name)
        return False

    def _close(self, name: str, swarm: Swarm) -> None:
        """In any thread. Nothing of the project runs, and nothing starts any more."""
        try:
            swarm.close()
        except Exception as error:
            self._say(f"The project {name} couldn't be stopped well: {_named(error)}")
        _clean(self._containers(self._home.namespace, name))
        self._stop_waiting.set()

    def _tidy(self, name: str) -> None:
        project, containers = self._home.project(name), self._containers(self._home.namespace, name)
        importing = self._ending.get(name)

        def tidy(_: threading.Event) -> None:
            if importing is not None:
                importing.join()
            archive.tidy(project, containers)

        def then(wrong: None | Exception) -> None:
            if wrong is not None:
                what = "not everything that it doesn't need any more could be removed. The next start tries it again"
                self._say(f"The project {name} is archived, but {what}. {_named(wrong)}")

        self._do_beside(name, tidy, then)

    def _delete(self, name: str) -> None:
        """Its state is saved before, so the next start finishes it."""
        project, containers = self._home.project(name), self._containers(self._home.namespace, name)
        settings, _ = self._looks.read(project, folders=True)
        remotes = "" if settings is None else f" ({listed([one.address for one in settings.repositories])})"
        since, importing = self._shared.projects()[name].since.isoformat(), self._ending.get(name)

        def delete(_: threading.Event) -> None:
            if importing is not None:
                importing.join()
            archive.delete(project, containers, self._backup.settings)

        def then(wrong: None | Exception) -> None:
            if wrong is not None:
                why = _named(wrong)
                text = f"The project {name} couldn't be deleted completely. The next start goes on with it. {why}"
                self._tell(f"not deleted {name} since {since}: {why}", text)
                return
            text = (
                f"The project {name} is deleted, with everything that the swarm had of it on this machine. Its "
                f"remote{remotes} wasn't touched. Older versions of its settings stay in the history of "
                f"{self._home.settings}, and in its backup if you've named one."
            )
            self._tell(f"{_DELETED}{name} since {since}", text)
            self._shared.forget(name)

        self._do_beside(name, delete, then)

    def _stays_readable(self, name: str) -> bool:
        """The commands of this version need its tables. Gives back whether the swarm ended in the middle of a merge."""
        project = self._home.project(name)
        try:
            if project.database.exists():
                with (
                    take_lock(project.database, self._holder) as lock,
                    closing(migrated_store(project, lock, self._clock(), self._say, self._chain)) as store,
                    store.transaction() as con,
                ):
                    return bool(sending(con, "merge"))
        except (Refusal, StoreInUse, OSError) as wrong:
            why = str(wrong)
            self._tell(f"unreadable {name}: {why}", f"The archived project {name} can't be read now. {why}")
        return False

    def _finish_merging(self, name: str) -> None:
        """Its loop only runs until the merge has ended. Then it's tidied up."""

        def then(ready: _Ready | Exception) -> None:
            try:
                if isinstance(ready, Exception):
                    raise ready
                self._open[name] = self._opened(self._home.project(name), ready)
            except Exception as error:
                why = f"a merge that had begun couldn't be finished. The next start tries it again. {_named(error)}"
                self._say(f"The project {name} is archived, but {why}")
                self._tidy(name)
            else:
                self._finishing.add(name)

        self._do_beside(name, lambda stop: self._got_ready(name, stop), then)

    def _do_beside[T](
        self, name: str, work: Callable[[threading.Event], T], then: Callable[[T | Exception], None]
    ) -> None:
        """After what is still done for this project. Nobody needs that any more, so it's told to end, and its `then`
        isn't called."""
        before = self._beside.get(name)
        if before is not None:
            before.stop.set()
        self._beside[name] = this = _Beside(name, work, then, before, self._stop_waiting.set)
        this.thread.start()

    def _forget_beside(self, name: str) -> None:
        """What is done for this project isn't needed any more, and nothing comes in its place."""
        if name in self._beside:
            self._do_beside(name, lambda _: None, lambda _: None)

    def _look_beside(self) -> bool:
        """Whether something is still done."""
        for name, there in list(self._beside.items()):
            if not there.thread.is_alive():
                del self._beside[name]
                there.go_on()
        return bool(self._beside)

    def _say_that_it_runs(self) -> None:
        """Once each project has started or has said why it can't."""
        if self._starting is not None:
            self._starting &= self._beside.keys()
            if not self._starting:
                self._starting = None
                self._say(f"The swarm {self._home.namespace} is running.")

    # ---- what there is ----------------------------------------------------------------------------------------------

    def list(self) -> tuple[ProjectShown, ...]:
        """All of them, by their names."""
        known = self._shared.projects()
        return tuple(
            self._register.shown(name, self._open[name].swarm.adopted if name in self._open else None)
            for name in self._register.names()
            if name in known
        )

    def refused(self) -> Refusals:
        """What doesn't work now, as far as anybody has noticed."""
        services = {
            there.where or one.where: there.text
            for one in self._reached()
            for there in one.contact.outages()
            if there.kind == "sign-in"
        }
        return Refusals(self._accounts.troubles(), services)

    def _look_at_the_services(self) -> None:
        reached = self._reached()
        self._outages.look(reached)
        if (refused := refused_now(reached)) != self.in_use.refused:
            self.in_use.refused = refused
            self._changed()

    def _reached(self) -> list[Reached]:
        reached = [Reached(there.swarm.contact, there.swarm.where) for there in self._open.values()]
        return [*reached, *(Reached(out.contact, "") for out in self._out.values())]

    # ---- a project --------------------------------------------------------------------------------------------------

    def _get_ready(self, name: str, before: _KeepsOut | None = None) -> None:
        """Then its loop begins, or what keeps it from that is told. That never keeps the others from theirs. `before`:
        what did so the last time."""
        sign_ins = self._home.sign_ins_saved()

        def then(ready: _Ready | Exception) -> None:
            try:
                if isinstance(ready, Exception):
                    raise ready
                self._open[name] = self._opened(self._home.project(name), ready)
            except _TakenOut as taken_out:
                self._out.pop(name, None)
                self._shared.comes_to(name, "wrong", str(taken_out))
                if self._home.project(name).importing.wanted.exists():
                    self._go_on_adding(name)
                else:
                    self._wants(name, taken_out.repositories)
            except Exception as error:
                self._stays_out(name, error, sign_ins)
            else:
                self._out.pop(name, None)
                self._turns.comes(name)
                self._shared.comes_to(name, "ready")
                self._go_on_adding(name)

        self._do_beside(name, lambda stop: self._got_ready(name, stop, before), then)

    def _stays_out(self, name: str, error: Exception, sign_ins: object) -> None:
        """You're told what is wrong with it alone. About a service, `Outages` tells you, once for all projects."""
        why, now = self._keeps_out(name, error), self._clock()
        before = self._out.get(name)
        first = Pauses().first
        if before is None:
            out = self._out[name] = _Out(why, Contact(self._clock), sign_ins, first, now)
        else:
            pause = min(before.pause * 2, Pauses().longest) if sign_ins == before.sign_ins else first
            out = self._out[name] = _Out(why, before.contact, sign_ins, pause, now)
        out.due = now + timedelta(seconds=out.pause)
        for where in (set[str]() if before is None else before.why.troubles.keys()) - why.troubles.keys():
            out.contact.noted(where, None, where)
        for where, trouble in why.troubles.items():
            out.contact.noted(where, trouble, where)
        if before is not None and why.is_like(before.why):
            return
        if why.problems and (before is None or why.about != before.why.about):
            what = f"doesn't run:\n{why.problems}\nThe others go on"
            if why.state == "needs_remote":
                what = f"needs a remote before it goes on. {why.problems}"
            how = "The swarm tries it again by itself" if why.again else "The next start tries it again"
            self._comes_to(name, why.state, str(why), f"The project {name} {what}. {how}.")
            return
        self._shared.comes_to(name, why.state, str(why))
        if not why.problems:
            self._say(f"The project {name} doesn't run yet. {why}")

    def _keeps_out(self, name: str, error: Exception) -> _KeepsOut:
        match error:
            case _KeepsOut():
                return error
            case Unreachable() | SignInRefused():
                return _KeepsOut(troubles=[_Trouble(self._service(name), error)])
            case GitFailed() | OSError() | ContainersFailed() | Refused():
                return _KeepsOut([_named(error)], again=True)
            case _:
                return _KeepsOut([_named(error)])

    def _service(self, name: str) -> str:
        settings, _ = self._looks.read(self._home.project(name), folders=True)
        return "its remote" if settings is None else service_of(settings.repository.address)

    def _try_again(self) -> None:
        """What can pass while the swarm runs, now and then, and at once after somebody has signed in."""
        if not self._out:
            return
        sign_ins, now = self._home.sign_ins_saved(), self._clock()
        for name, out in self._out.items():
            if out.why.again and name not in self._beside and (now >= out.due or sign_ins != out.sign_ins):
                self._get_ready(name, out.why)

    def _got_ready(self, name: str, stop: threading.Event, before: _KeepsOut | None = None) -> _Ready:
        """Everything that can take long before a loop begins: its remotes are asked, its image is built, its database
        is migrated, and its code is fetched. In a thread beside the loop. Raises `_KeepsOut`, and what
        that is made from."""
        project, looks = self._home.project(name), self._looks.until(stop)
        with suppress(OSError):  # the next import says when it can't be removed
            project.importing.remove_leftover()
        with self._lock_of(project) as lock:
            if project.database.exists():  # one that can't be migrated is refused before anything else is looked at
                with usable(project.database, project.copies, project.of, self._chain):
                    with suppress(OlderSchema), reading(project.database, self._chain):
                        pass
            if not (project.settings / "project.yaml").exists():
                raise Refusal(f"its settings in {project.settings} are gone. Put them back")
            if (needs := self._needs_remote(project, looks)) is not None:
                # it can only be read, for which its database needs the tables of this version
                self._migrated(project, lock, stop).close()
                raise needs
            self.in_use.reads(project.of, name)  # also when it can't start with them
            found = self._is_ready(project, looks, stop, before)
            self.in_use.reads(project.of, name)
            settings, wrong = looks.read(project)
            if settings is None:  # it was changed since
                raise Refusal("\n".join(wrong))
            github = looks.each_on_github(settings)
            worktrees = looks.worktrees(project, settings, github)
            with closing(self._migrated(project, lock, stop)) as store:
                read_the_lines(project, store, worktrees.each[settings.repository.name].central)
            with suppress(OSError):  # a killed swarm left them. The loop says when they can't be removed
                remove_folder(project.agents)
            answers: list[tuple[Central, Exception | None]] = []
            for central in (one.central for one in worktrees.each.values()):
                central.noted = lambda error, central=central: answers.append((central, error))
            fetch_main(worktrees, settings, self._says_of(name))
            if wrong := looks.wrongly_protected(project, adopted_in(worktrees)):
                raise Refusal("\n".join(wrong))
        waits = [problem for look in found if look.can_wait for problem in look.problems]
        return _Ready(settings, github, worktrees, waits, answers)

    def _lock_of(self, project: ProjectHome) -> IO[str]:
        try:
            return take_lock(project.database, self._holder)
        except StoreInUse as used:
            raise _KeepsOut([str(used)], again=True) from None

    def _migrated(self, project: ProjectHome, lock: IO[str], stop: threading.Event | None = None) -> Store:
        return migrated_store(project, lock, self._clock(), self._say, self._chain, stop, self._changed)

    def _says_of(self, name: str) -> Callable[[str], None]:
        return lambda text: self._say(f"{name}: {text}" if self._several else text)

    def _is_ready(
        self, project: ProjectHome, there: Looks, stop: threading.Event, before: _KeepsOut | None
    ) -> list[Look]:
        """Raises `_KeepsOut`. `before`: what did so the last time. While it still does, nothing after it is looked at,
        such as whether its image can be built."""
        looks: list[Look] = []
        has_code: bool | None = None
        found: _KeepsOut | None = None
        for look in there.project(project, self._containers(self._home.namespace, project.name)):
            if stop.is_set():
                raise Stopped("nobody needs to know any more whether it's ready")
            if look.about == SUITE and look.problems and (these := self._taken_out(project, there)):
                raise _TakenOut(these)
            looks.append(look)
            if look.trouble is not None and has_code is None:
                has_code = there.has_code(project)
            found = _kept_out_by(looks, has_code=has_code is True)
            if found is not None and before is not None and found.is_like(before):
                raise found
        if found is not None:
            raise found
        return looks

    def _taken_out(self, project: ProjectHome, looks: Looks) -> tuple[Repository, ...]:
        """All of its repositories, when one of them was adopted and isn't now. Else none."""
        settings, _ = looks.read(project)
        if settings is None or not looks.has_code(project):
            return ()
        worktrees = looks.worktrees(project, settings)
        try:
            worktrees.sync()
        except Unreachable, SignInRefused, GitFailed:
            return ()  # whatever fetches it next says so
        return settings.repositories if any(one.central.taken_out for one in worktrees.each.values()) else ()

    def _opened(self, project: ProjectHome, ready: _Ready) -> _Open:
        """It asks no remote, and builds nothing."""
        says = self._says_of(project.name)
        for waits in ready.waits:
            says(waits)
        with ExitStack() as needs:
            lock = needs.enter_context(self._lock_of(project))
            store = needs.enter_context(self._migrated(project, lock))
            containers = self._containers(self._home.namespace, project.name)
            its = ready.settings
            core = Core(store, self._clock, team=its.team, repositories=tuple(ready.worktrees.each), needs=its.needs)
            given = (ready.settings, project, ready.worktrees, containers, self._providers, self._clock)
            swarm = Swarm(
                *(core, *given, says),
                allowed=lambda: self._turns.coders(project.name),
                accounts=self._accounts,
                stop_waiting=self._stop_waiting,
                thinker=self._thinker,
                turnstile=self._turnstile,
                github=ready.github,
                not_taken=partial(self._not_taken, project.name),
                mailbox_changed=self._changed,
                pages=f"http://localhost:{self._port}/p/{quote(project.name, safe='')}",
            )
            for central, error in ready.answers:  # so that `Outages` hears of it
                central.noted(error)
            try:
                swarm.recover(fetched=True)
            except BaseException:
                swarm.stop()
                _clean(containers)
                raise
            return _Open(swarm, needs.pop_all())

    def _needs_remote(self, project: ProjectHome, looks: Looks) -> _KeepsOut | None:
        """When it's still in a folder, or its remote lacks something of that. Nothing of it runs then."""
        settings, _ = looks.read(project, folders=True)
        if settings is None:  # which is told with everything else that is wrong
            return None
        for one in settings.repositories:
            if is_folder(one.address):
                file = project.settings / "project.yaml"
                why = f"{'. '.join(ONLY_REMOTES)}, as the address of {one.name} in {file}"
                return _KeepsOut([why], state="needs_remote")
        if not (project.settings / OLD).exists():
            return None
        first = settings.repository
        try:
            github = looks.each_on_github(settings)
            why = lacks(looks.worktrees(project, settings, github).each[first.name].central)
        except (Unreachable, SignInRefused) as error:
            return _KeepsOut(troubles=[_Trouble(service_of(first.address), error)], state="needs_remote")
        except GitFailed as failed:
            why = str(failed)
        return None if why is None else _KeepsOut([why], again=True, state="needs_remote")

    def _end(self, name: str) -> None:
        """Stops its loop when the swarm stops, and returns when it's saved and nothing of it runs."""
        there = self._open[name]
        if there.closing is None:
            try:
                while there.swarm.halt(WAIT):
                    pass
            except Exception as error:  # the next start does what is left
                self._say(f"The project {name} couldn't be stopped well: {_named(error)}")
            self._close(name, there.swarm)
        else:
            there.closing.join()
        self._leave(name)

    def _leave(self, name: str) -> None:
        """Nothing of its loop runs any more."""
        there = self._open.pop(name)
        self._finishing.discard(name)
        self._turns.gone(name)
        there.needs.close()

    def _is_wrong(self, name: str, why: str) -> None:
        how = "The others go on. The next start tries it again"
        self._comes_to(name, "wrong", why, f"The project {name} doesn't run:\n{why}\n{how}.")

    def _comes_to(self, name: str, state: ProjectState, why: str, text: str) -> None:
        """You're told once, for as long as it stays the same."""
        since = self._shared.comes_to(name, state, why).since
        self._tell(f"{state} {name} since {since.isoformat()}", text)

    def _tell(self, key: str, text: str) -> None:
        self._shared.tell(key, text)
        self._say(f"for you: {text}")


def _kept_out_by(looks: Sequence[Look], *, has_code: bool) -> _KeepsOut | None:
    """None: it can start as far as these say, and what is left of their troubles it notices itself."""
    wrong = [one for one in looks if one.problems and one.trouble is None and not (one.can_wait or one.for_all)]
    there = [(look, _Trouble(look.where, look.trouble)) for look in looks if look.trouble is not None]
    if not wrong and all(has_code and look.noticed for look, _ in there):
        return None
    problems = ["\n".join(look.problems) for look in wrong]
    # the end of what Docker said has times in it
    about = [look.about if look.about == "tools" else text for look, text in zip(wrong, problems, strict=True)]
    again = all(look.outside for look in wrong)
    return _KeepsOut(problems, [trouble for _, trouble in there], again=again, about=about)


def _refusal(con: sqlite3.Connection | None, team: Team, given: Post | React) -> str | None:
    """Why it can never be taken. While the settings don't say who is in the team, any tag can be right, and any channel
    while they don't say which there are."""
    if isinstance(given, Post) and not team.members:
        given = replace(given, text=given.text.replace("@", ""))
    if isinstance(given, Post) and team.unknown and (channel := given.place.channel) is not None:
        team = replace(team, channels={channel: (), **team.channels})
    return refusal(con, team, given)


def _clean(containers: Containers) -> None:
    """Also what a run that has crashed left."""
    with suppress(ContainersFailed):  # the next start does it
        containers.clean()


def _not_saved(failed: GitFailed) -> Refusal:
    return Refusal(f"The change couldn't be committed, so it isn't saved. {failed}")


def _named(error: Exception) -> str:
    """For people. What only a bug can raise says what it is too."""
    known = (
        Refusal,
        Damaged,
        GitFailed,
        OSError,
        Unreachable,
        SignInRefused,
        Refused,
        ContainersFailed,
        _KeepsOut,
        Wrong,
    )
    if isinstance(error, Damaged):
        return error.on_the_website
    if isinstance(error, known):
        return for_the_website(error)
    return f"{type(error).__name__}: {error}"
