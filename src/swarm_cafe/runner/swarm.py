"""The loop of a project: it starts what the scheduler says, such as agents, tests and merges, and stops what isn't
wanted.

One thread goes through the loops of all projects (projects/projects.py), and is the only one that uses their cores. A
run and a merge have a thread each, and ask it over the `Desk`.
"""

import os
import threading
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any

from swarm_cafe import letters
from swarm_cafe.chat.chat import Place, Post, React, RunFacts, Seen, SessionWait
from swarm_cafe.chat.team import without_tags
from swarm_cafe.connectors.merge_requests import (
    Approvals,
    ChangesRequested,
    Comment,
    Interfered,
    Merged,
    News,
    Refused,
    SignInRefused,
    SignInsDamaged,
    Unreachable,
    Withdrawn,
)
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import (
    ConflictSolved,
    FailedTry,
    GivenUp,
    Input,
    LlmAnswer,
    MergeResult,
    MrApprovals,
    MrChangesRequested,
    MrComment,
    MrInterfered,
    MrMergedByHand,
    MrReviewWithdrawn,
    NotAllowed,
    RepositoryMerged,
    RoomForEpic,
    RunStarted,
    Sorted,
    TakeWork,
)
from swarm_cafe.core.runs import Halted, Run, Work
from swarm_cafe.core.shown import PROJECT_CI, Sending, Task, again_id
from swarm_cafe.core.steps import THEIRS, these_commits
from swarm_cafe.core.told import Told
from swarm_cafe.core.waiting import LlmQuestion
from swarm_cafe.home import ProjectHome, remove_folder
from swarm_cafe.projects.accounts import Accounts
from swarm_cafe.projects.adopting import adopt, adopted_now
from swarm_cafe.providers import Provider, Trouble
from swarm_cafe.repo.epics import Epics
from swarm_cafe.repo.git import GitFailed, LedAway
from swarm_cafe.repo.worktrees import Worktrees
from swarm_cafe.runner import decide as decisions
from swarm_cafe.runner import halting, record, wake
from swarm_cafe.runner.agent import MOVED_ON, AgentRun, ChatRun, ended, ended_without_work
from swarm_cafe.runner.ask_model import ask_model
from swarm_cafe.runner.ci import CiRun, TaskCiRun, goes_there, has_passed, is_pushed, open_id, watched
from swarm_cafe.runner.commands import listed
from swarm_cafe.runner.containers import BuildFailed, Containers, ContainersFailed
from swarm_cafe.runner.crew import Crew, Thinker
from swarm_cafe.runner.desk import Desk, Shop, output
from swarm_cafe.runner.epic_work import Begin, BringIn, EpicWork, not_finished
from swarm_cafe.runner.gates import BROKE, STOPPED, VERIFY, Gates, GatesThere, Turnstile
from swarm_cafe.runner.interference import deal_with
from swarm_cafe.runner.machine import environment, machine_of
from swarm_cafe.runner.project_ci import NONE_COMES, SETTLED, SLOW, SLOW_AFTER, EpicThere, TaskThere
from swarm_cafe.runner.release import LOOK_AGAIN, ReleaseRun, look_at_its_ci, look_whether_its_there
from swarm_cafe.runner.roles import IN_CI, WITHOUT_WORKTREE, Kind, in_chat, kind_of, part
from swarm_cafe.runner.roles.coder import HANDED_IN, handed_in
from swarm_cafe.runner.roles.product_manager import SOLVED, found_again
from swarm_cafe.runner.roles.shared import keep_reviewed
from swarm_cafe.runner.service import Contact, OnGitHub, Pauses, service_for
from swarm_cafe.runner.talk import Ending, because_of
from swarm_cafe.scheduler.plan import Busy, Group, Person, Snapshot, Wait, decide, order
from swarm_cafe.settings import Repository, Settings, Tools, Wrong
from swarm_cafe.store.commits import CommitFacts
from swarm_cafe.workflow.types import (
    CI_AGENT,
    CODER,
    ENGINEERING_MANAGER,
    ON_MERGE_REQUEST,
    PRODUCT_MANAGER,
    SWARM,
    Level,
    State,
)
from swarm_cafe.workflow.types import WAIT as WAITS

WAIT = 0.2  # seconds that it waits for something to happen when it stops
SWARM_STOPPED = Ending("interrupted", "the swarm was stopped", "stopped")
STOPPED_DECIDING = Ending("interrupted", "it was stopped, or something newer was said")
SHORT = 200  # characters of a model's answer that couldn't be read
_LOST = "its session couldn't be continued, so the work starts over"
CRASHED = Ending("interrupted", "the swarm ended unexpectedly", "crashed")
CI = -1  # the worktree of CI, for the scheduler
WAKE = "wake"  # the key of what waits when a model has to say who wakes up
GROUPS: dict[Kind, Group] = {
    "decision": Group.MODEL,
    "wake": Group.MODEL,
    "session": Group.REVIEW,  # or the first one of all, when a message of yours started it
    "task": Group.NEW,  # or returned
    "review": Group.REVIEW,
    "question": Group.REVIEW,  # work that was begun waits for the answer
    "conflict": Group.RETURNED,
    "stories": Group.RETURNED,
    "main": Group.CI,
    "suite": Group.CI,
    "project_ci": Group.CI,
    "draft": Group.CI,
    "ci": Group.CI,
    "release": Group.CI,
    "merge": Group.CI,
    "plan": Group.PLAN,
    "start": Group.START,
}


@dataclass
class _Active:
    """What is going on now."""

    wait: Wait  # what it was before it started
    thread: threading.Thread
    stop: threading.Event  # of what the swarm does itself
    run: AgentRun | ChatRun | None = None
    work: int | None = None
    question: int | None = None  # that a model decides
    base: str | None = None  # the main that an epic is tested with in the project's CI
    draft: bool = False  # a task is there as a draft, or will be
    merges: bool = False  # into main
    looks_for: int | None = None  # a task that waits, for which it's looked whether that is over
    account: tuple[str, str] | None = None  # the provider and the sign-in that it works with
    halted: Ending | None = None  # that account can't be used any more, so it was told to end like this


def fetch_main(worktrees: Worktrees, settings: Settings, say: Callable[[str], None]) -> None:
    """While a service is away, a swarm starts with the one that it has. Raises what `Worktrees.sync` does."""
    try:
        worktrees.sync()
    except (Unreachable, SignInRefused) as error:
        if worktrees.main() is None:
            needs = "the first start needs the project's remote, to get the code"
            if isinstance(error, SignInRefused):
                kind = SignInsDamaged if isinstance(error, SignInsDamaged) else SignInRefused
                raise kind(f"{needs}. {error}", error.fix, f"{needs}. {error.on_the_website}") from None
            raise Unreachable(f"{needs}. {error}") from None
        say(f"{error}. The swarm starts with the {settings.repository.branch} that it has")


class Swarm:
    def __init__(
        self,
        core: Core,
        settings: Settings,
        home: ProjectHome,
        worktrees: Worktrees,
        containers: Containers,
        providers: Mapping[str, Provider],
        clock: Callable[[], datetime],
        say: Callable[[str], None],
        *,
        allowed: Callable[[], int],
        accounts: Accounts,
        stop_waiting: threading.Event,
        thinker: Thinker,
        turnstile: Turnstile | None = None,
        only_coders: bool = False,
        github: Mapping[str, OnGitHub] | None = None,
        pauses: Pauses | None = None,
        not_taken: Callable[[Post | React | Seen, str], None] = lambda given, why: None,
        mailbox_changed: Callable[[], None] = lambda: None,
        pages: str = "",
    ):
        """What it shares with other projects: `allowed`, how many coders it may still start now, `accounts`, `thinker`
        and `turnstile`, without which it has the slots of the gates for itself. `stop_waiting` is set when something
        has happened that `tick` would do something about.

        `github`: for each repository there, and the worktrees were made with them. `pauses`: without any.

        `not_taken`: hears of what waited in the mailbox and why it's wrong now. `mailbox_changed`: hears when that is
        gone. `pages`: the address of the project's pages on the website, for what you're told.

        `only_coders`: only tasks and their merges are started, and somebody else plays all others. Then the branches of
        epics stay.
        """
        self._core = core
        self._settings = settings
        self._home = home
        self._worktrees = worktrees
        self._commits = CommitFacts(home.database, lambda: self.reached("commit known"))
        worktrees.know(self._commits)
        self._containers = containers
        self._crew = Crew(containers, home, settings)
        self._providers = providers
        self._clock = clock
        self._say = say
        self._not_taken = not_taken
        self._mailbox_changed = mailbox_changed
        self._pages = pages
        self._allowed = allowed
        self._accounts = accounts
        self._thinker = thinker
        self._desk = Desk(core, stop_waiting)
        self._epics = Epics(worktrees)
        self._service = service_for(
            settings, home, worktrees, github or {}, lambda point: self.reached(point), clock, pauses
        )
        self._heard = {name: core.read_until(name) for name in self._service.sources}  # the number of the last news
        self._machine = machine_of(home, environment(os.environ, providers))
        self._shop = Shop(
            desk=self._desk,
            settings=settings,
            home=home,
            worktrees=worktrees,
            epics=self._epics,
            crew=self._crew,
            machine=self._machine,
            gates=Gates(self._crew, self._machine, home, settings, clock, turnstile),
            service=self._service,
            clock=clock,
            say=say,
            reached=lambda point: self.reached(point),
            refused=lambda trouble, model, secret: accounts.refused(
                model.provider, trouble, model=model, secret=secret
            ),
        )
        self._only_coders = only_coders
        self._active: dict[str, _Active] = {}  # by the key of what waited
        self._kinds: dict[str, Kind] = {}  # of what waits, by its key. A merge has none
        self._begun: set[int] = set()  # epics on the latest main, which the product manager can start now
        self._left: set[int] = set()  # tickets that can have branches
        self._goes_on: dict[str, tuple[Halted, halting.Paused]] = {}  # the halted ones that could, by their keys
        self._questions: dict[str, LlmQuestion] = {}  # that wait for a model, by their keys
        self._sessions: dict[str, SessionWait] = {}  # that could start, by their keys
        self._told: set[str] = set()  # what you were told since the start
        self._told_until = -1  # the last event that this was about
        self._trouble: str | None = None  # the last line about why no news comes
        self._drafts_left: set[int] = set()  # tasks whose draft couldn't be ended. The next start tries it again
        self._theirs: set[int] = set()  # tickets for which somebody else's commits have to be dealt with first
        self._replies_left: set[str] = set()  # what couldn't be said on a merge request. So does it
        self._merges: dict[int, Task] = {}  # by their epic: the one that can be merged now
        self._finished: set[str] = set()  # merges that were tried once more after the project was archived
        self._to_look_for: list[Task] = []  # those that wait for something, and have a command that says if it's there
        self._looked: dict[int, datetime] = {}  # when that command was started last
        self._no_approvals: dict[int, tuple[int, str, bool]] = {}  # what the core didn't take, by the epic
        self._gates: dict[str, GatesThere | None] = {}  # of each version that was looked at. None: that is wrong
        self._images_until = -1  # the last event after which it was looked which agents aren't needed any more
        self._ending: list[threading.Thread] | None = None  # what ran when it was told to end
        self.wants_more = True  # one more coder would have something to do, as far as anybody has looked
        self.took_turn = False  # the last `tick` has started a coder or an epic

    def reached(self, point: str) -> None:
        """Does nothing. Tests stop the swarm here."""

    @property
    def coders(self) -> int:
        """How many work now. One that is being halted doesn't any more."""
        return sum(one.wait.role == CODER and one.wait.counts and one.halted is None for one in self._active.values())

    @property
    def taken_out(self) -> bool:
        """Whether a repository was adopted and isn't any more, so nothing says how it's checked."""
        return any(one.central.taken_out for one in self._worktrees.each.values())

    @property
    def repositories(self) -> tuple[Repository, ...]:
        return self._settings.repositories

    @property
    def adopted(self) -> Sequence[str]:
        """Its repositories that have their own gates in main, also when that was merged just now."""
        return adopted_now(self._core, self._worktrees)

    def adopt(self, repository: str | None) -> int:
        """You want it. The number of its epic. Raises `Refusal`."""
        return adopt(self._core, self._worktrees, self._home.name, repository, self._settings.approval)

    def write(self, given: Post | React | Seen) -> int:
        """What you write on the website, after all that still waits. Its number. Raises `NotAllowed`."""
        self._take_in_letters()
        return self._core.chat.hand_in(given)

    @property
    def contact(self) -> Contact:
        """With the services where its repositories are."""
        return self._service.contact

    @property
    def where(self) -> str:
        """How the first one of them is called."""
        return self._service.where

    # ---- the start --------------------------------------------------------------------------------------------------

    def recover(self, *, fetched: bool = False) -> None:
        """Ends what a killed swarm left behind. Before anything else. `fetched`: `fetch_main` was done already."""
        self._told = {one.key for one in self._core.told() if one.said}
        self._containers.clean()
        self._machine.clean()
        left = self._home.agents
        try:
            if left.exists():
                remove_folder(left)
        except OSError as error:  # the next containers have other folders, or empty ones
            self._say(f"what is left in {left} couldn't be removed. {error}")
        if not fetched:
            fetch_main(self._worktrees, self._settings, self._say)
        for run in self._core.open_runs():
            self._end_run_of_before(run)
        halted = self._core.halted()
        self._keep_only({Path(one.folder) for one in halted})
        go_on = {one.work for one in halted}
        for merge in self._core.sending("merge"):  # it was killed right after it was handed in
            if self._core.is_known(f"{merge.id}-done"):
                self._core.sent(merge.id)
        merges = {merge.ticket: merge for merge in self._core.sending("merge")}
        unknown = list[tuple[Work, Sending]]()
        for work in self._core.open_work():  # it has no run
            if work.id in go_on:
                continue
            if work.ticket in merges:
                unknown.append((work, merges[work.ticket]))
            else:
                self._core.hand_in(not_finished(work, "crashed", CRASHED.why))
        self._core.run_until_quiet()  # a merge can be handed in without its task being Done yet
        for ticket in self._worktrees.tasks():
            task = self._core.task(ticket)
            if task is not None and task.state == State.DONE:
                self._worktrees.drop_task(ticket)
            else:
                self._left.add(ticket)
        self._left |= set(self._epics.known())
        for work, merge in unknown:
            self._ask_what_became_of(work, merge)
        self._service.start()

    def _keep_only(self, halted: set[Path]) -> None:
        """What is there of halted sessions, without what a killed swarm has left."""
        for folder in sorted(self._home.halted.iterdir()) if self._home.halted.exists() else ():
            if folder not in halted:
                self._forget(folder)
            elif (there := _kept(folder)) is not None and (reads := _reads_in(there)) is not None:
                self._worktrees.keep_reading(reads)

    def _forget(self, folder: Path) -> None:
        try:
            halting.forget(folder)
        except OSError as error:
            self._say(f"what is left of a halted session couldn't be removed. The next start tries it again. {error}")

    def _ask_what_became_of(self, work: Work, merge: Sending) -> None:
        """The remote can have it already, from before the swarm ended. Until it says so, the work is open."""
        there = self._core.place(work.ticket)
        assert there is not None
        stop, wait = (
            threading.Event(),
            Wait(f"ticket-{work.ticket}", Group.CI, SWARM, 0, work.ticket, there.epic, None, None),
        )
        does = ReleaseRun(self._shop, work, stop, before=merge)
        thread = self._thread(wait, f"epic {work.ticket}", does.run)
        self._active[wait.key] = _Active(wait, thread, stop, work=work.id, merges=True)
        thread.start()

    def _end_run_of_before(self, run: Run) -> None:
        """What it had finished is handed in. Only what a coder had begun is kept."""
        if run.chat == "call":
            self._write_the_end(Path(run.file), CRASHED)
            self._core.chat.end_call(run.id, ended_without_work(run.id, None, CRASHED), None)
            return
        if run.chat == "session":
            self._write_the_end(Path(run.file), CRASHED)
            self._core.chat.end_session(run.id, ended_without_work(run.id, None, CRASHED))
            return
        if run.work is None or run.ticket is None:
            self._write_the_end(Path(run.file), CRASHED)
            self._core.hand_in(ended_without_work(run.id, run.ticket, CRASHED))
            return
        place = self._core.place(run.ticket)
        assert place is not None
        work, file = Work(run.work, run.ticket, run.role, run.employee), Path(run.file)
        ending = self._end_work(place.epic, place.level, work, file)
        self._write_the_end(file, ending)
        self._core.hand_in(ended(run.id, work, ending))

    def _end_work(self, epic: int, level: Level, work: Work, file: Path) -> Ending:
        if work.role == CODER and level == Level.TASK:
            return self._end_coder(epic, work, file)
        return self._end_other(epic, work, file)

    def _write_the_end(self, file: Path, ending: Ending) -> None:
        there = record.Record(file)
        there.say("ended", self._clock(), how=ending.how, why=ending.why)
        there.close()

    def _end_coder(self, epic: int, work: Work, file: Path) -> Ending:
        """Also when it was only asked something: then there is nothing to save."""
        sha, said = self._worktrees.committed(work.ticket, work.id), record.last(file, "hand-in")
        if sha is not None and said is not None:
            self._core.hand_in(handed_in(work, sha, self._worktrees.branch(work.ticket), said))
            return HANDED_IN
        try:
            self._worktrees.save_unfinished(epic, work.ticket, work.id, work.employee, CRASHED.why)
        except LedAway as error:  # there is nothing of it to save, and the other epics go on
            self._say(f"epic {epic}: what was unfinished couldn't be saved. {error}")
        return CRASHED

    def _end_other(self, epic: int, work: Work, file: Path) -> Ending:
        ending = CRASHED
        if work.role == PRODUCT_MANAGER:
            found = found_again(self._worktrees, epic, work, file)
            if found is not None:
                try:
                    self._core.hand_in(found)
                except NotAllowed as error:
                    self._say(f"epic {epic}: what was changed in protected files came too late. {error}")
                else:
                    ending = SOLVED if isinstance(found, ConflictSolved) else CRASHED
        shown = self._core.shown(work.ticket)
        assert shown is not None
        keep_reviewed(self._worktrees, shown, work.role)
        if work.role != CI_AGENT:
            try:
                self._worktrees.put_back(epic)
            except LedAway as error:
                self._say(f"epic {epic}: its worktree couldn't be put in order. {error}")
        elif saved := self._core.saved(open_id(epic, self._core.visit(epic))):
            # what the swarm committed for it stays, and the next one begins there
            self._worktrees.put_branch_back(epic, saved["commit"], work.id)
        return ending

    # ---- the loop ---------------------------------------------------------------------------------------------------

    def tick(self) -> bool:
        """Starts what can start. False: nothing runs, and nothing can. It never waits."""
        self._desk.work_off(0)
        self._take_in_letters()
        self._listen()  # before anything moves, since a change that somebody asks for comes before the merge
        self._core.run_until_quiet()
        self._stop_what_moved_on()
        self._halt_who_has_no_account()
        self._find_who_goes_on()
        self._clear_away_what_is_over()
        self._deal_with_theirs()
        self._combine_approvals()
        self._start()
        self._look_for_what_is_waited_for()
        self._end_drafts()
        self._reply_there()
        self._tell_you()
        self._say_what_keeps_news_away()
        self._end_unneeded_agents()
        return bool(self._active)

    def finish(self, why: Ending) -> bool:
        """Instead of `tick`: nothing starts any more, and all that runs is stopped, but for a merge into main. One that
        a killed swarm had begun is tried once more. False: nothing runs, so it can be stopped at once. It never waits.
        """
        for active in self._active.values():
            if not active.merges and not active.stop.is_set():
                active.stop.set()
                if active.run is not None:
                    active.run.stop(why)
        self._desk.work_off(0)
        self._core.run_until_quiet()
        self._go_on_merging()
        return bool(self._active)

    def _go_on_merging(self) -> None:
        """What had begun before the swarm ended, when the remote doesn't have it yet."""
        begun = {one.ticket: one for one in self._core.sending("merge") if one.id not in self._finished}
        if not begun or any(active.merges for active in self._active.values()):
            return
        self._listen()  # somebody can have asked for a change since then
        self._core.run_until_quiet()
        for wait in self._snapshot().waits:
            merge, kind = begun.get(wait.ticket), self._kinds.get(wait.key)
            if merge is None or kind not in ("release", "merge") or wait.key in self._active:
                continue
            if kind == "release" or merge.payload.get("task") == self._merges[wait.ticket].id:
                self._finished.add(merge.id)
                self._start_epic_work(wait, kind)

    def stop(self) -> None:
        """Ends everything that runs, and returns when it's saved and no container is left."""
        while self.halt(WAIT):
            pass
        self.close()

    def halt(self, wait: float = 0) -> bool:
        """The first half of `stop`, instead of `tick`: tells everything that runs to end, also a merge. False: nothing
        runs any more. It waits so many seconds for something to happen."""
        if self._ending is None:
            for active in self._active.values():
                active.stop.set()
                if active.run is not None:
                    active.run.stop(SWARM_STOPPED)
            self._ending = [active.thread for active in self._active.values()]
        self._desk.work_off(wait if self._active else 0)
        return bool(self._active)

    def close(self) -> None:
        """The second half, which doesn't need the thread of the loop. It ends the containers, and waits for what the
        services were asked last."""
        for thread in self._ending or ():
            thread.join()
        self._crew.stop()
        self._service.stop()
        self._commits.close()

    def _end_unneeded_agents(self) -> None:
        """Those with an image that neither main nor an open epic needs, once something has happened."""
        last = self._core.last_event()
        if last == self._images_until:
            return
        self._images_until = last
        needed: list[Tools] = []
        idle = self._crew.idle_tools()
        try:
            for version in self._versions_in_use():
                if all(tools in needed for tools in idle):
                    return  # nearly always so with main alone, and each of the others is a look into Git
                gates = self._gates_at(version)
                needed.append(self._shop.tools_at(version) if gates is None else gates.tools)
        except GitFailed:
            return  # whoever needs it says so, and the next event looks again
        self._crew.keep_only(needed)

    def _versions_in_use(self) -> Iterator[str]:
        """Main first."""
        if (main := self._core.main() or self._worktrees.main()) is not None:  # what was just merged is fetched later
            yield main
        for epic in self._core.open_epics():
            yield self._worktrees.newest(epic.id)
        for task in self._worktrees.tasks():
            there = self._core.place(task)
            if there is not None and not self._core.is_final(task):
                yield self._worktrees.newest(there.epic, task)

    def _gates_at(self, version: str) -> GatesThere | None:
        if version not in self._gates:
            try:
                self._gates[version] = self._shop.gates_at(version)
            except Wrong:
                self._gates[version] = None  # its check says why
        return self._gates[version]

    def _has_no_suite(self, ticket: int, epic: int) -> bool:
        """Nobody has said yet what the whole suite is. Then it waits in CI.

        It goes on once main has one: that comes in first, and when the epic has removed it, its check fails."""
        there = self._gates_at(self._worktrees.newest(epic, None if ticket == epic else ticket))
        if there is None or there.verify is not None:
            return False
        main = self._worktrees.main()
        there = None if main is None else self._gates_at(main)
        return there is None or there.verify is None

    def _stop_what_moved_on(self) -> None:
        for active in self._active.values():
            if active.base is not None and active.base != self._core.main():
                active.stop.set()
            if active.looks_for is not None and self._core.is_final(active.looks_for):
                active.stop.set()
            if active.question is not None and active.question not in {one.id for one in self._core.questions()}:
                active.stop.set()  # something newer was said, for example
            if active.work is None or active.run is not None and active.run.decided and not active.run.halts:
                continue
            work = self._core.work(active.wait.ticket)
            if work is None or work.id != active.work:
                active.stop.set()
                if active.run is not None:
                    active.run.stop(MOVED_ON)

    def _halt_who_has_no_account(self) -> None:
        """Everybody at once, also a question for a model. Nothing of that has failed."""
        for active in self._active.values():
            if active.account is None or active.halted is not None:
                continue
            active.halted = self._accounts.refuses(*active.account)
            if active.halted is None:
                continue
            if active.run is None:
                active.stop.set()
            else:
                active.run.stop(active.halted)

    def _find_who_goes_on(self) -> None:
        """Among the halted ones. Nobody can go on with work that is over, or without its employee."""
        self._goes_on = {}
        employees = {one.name: one for one in self._settings.employees}
        for one in self._core.halted():
            key = f"halted-{one.run}" if one.ticket is None else f"ticket-{one.ticket}"
            if key in self._active:  # its thread hasn't quite ended
                continue
            work = None if one.ticket is None else self._core.work(one.ticket)
            there, employee = _kept(Path(one.folder)), employees.get(one.employee)
            why = None
            if one.work is not None and (work is None or work.id != one.work):
                why = MOVED_ON
            elif there is None:
                why = Ending("interrupted", f"{_LOST}: nothing is left of it", "crashed")
            elif employee is None or employee.model.provider != one.account:
                why = Ending("interrupted", f"{_LOST}: {one.employee} doesn't work with {one.account} now", "crashed")
            if why is not None:
                self._give_up(one, there, why)
                self._core.run_until_quiet()
            elif there is not None:
                self._goes_on[key] = one, there

    def _give_up(self, one: Halted, there: halting.Paused | None, why: Ending) -> None:
        """Its work starts over from its worktree, as after a crash, unless that is over too."""
        file = Path(one.file)
        if one.work is not None and one.ticket is not None:
            place, role = self._core.place(one.ticket), one.role
            assert place is not None
            work = Work(one.work, one.ticket, role, one.employee)
            mine = there is None or _worktree_of(there, place.epic) is not None
            taken = {active.wait.worktree for active in self._active.values()} | self._worktrees_of_others(one)
            try:
                if mine and place.epic not in taken:  # else somebody else works in the epic's
                    self._end_work(place.epic, place.level, work, file)
            except (GitFailed, OSError) as error:
                self._say(f"{place.level} {one.ticket}: what it left in its worktree couldn't be put away. {error}")
            now = self._core.work(one.ticket)
            if now is not None and now.id == one.work:
                self._core.hand_in(not_finished(work, "crashed", why.why))
        self._write_the_end(file, why)
        self._core.hand_in(GivenUp(id=f"run-{one.run}-given-up", run=one.run))
        if there is not None and (reads := _reads_in(there)) is not None:
            self._worktrees.free_reading(reads)
        self._forget(Path(one.folder))
        self._say(f"{one.employee}: its halted session doesn't go on, {why.why}")

    def _worktrees_of_others(self, lost: Halted) -> set[int | None]:
        """Of all that are halted but this one, whether they have been looked at by now or not."""
        found: set[int | None] = set()
        for one in self._core.halted():
            place = None if one.ticket is None or one.run == lost.run else self._core.place(one.ticket)
            if place is not None and (there := _kept(Path(one.folder))) is not None:
                found.add(_worktree_of(there, place.epic))
        return found

    def _clear_away_what_is_over(self) -> None:
        """The branches of what was cancelled, and what a finished epic leaves. A merged task does that itself."""
        used = {active.wait.worktree for active in self._active.values()} | self._kept_worktrees()
        for ticket in sorted(self._left):
            if f"ticket-{ticket}" in self._active or ticket in used or not self._core.is_final(ticket):
                continue
            self._left.discard(ticket)
            there = self._core.place(ticket)
            assert there is not None
            try:
                if there.level == Level.TASK:
                    if there.state == State.CANCELLED:
                        self._worktrees.drop_task(ticket)
                elif self._only_coders:
                    self._worktrees.release(ticket)
                elif self._service.on_github:
                    self._leave(ticket, merged=there.state == State.DONE)
                else:
                    self._epics.end(ticket)
            except (GitFailed, OSError) as error:
                self._not_cleared_away(f"{there.level} {ticket}", error)

    def _not_cleared_away(self, what: str, error: Exception) -> None:
        why = "what it leaves in the repository couldn't be removed. The next start tries it again"
        self._say(f"{what}: it's over, but {why}. {error}")

    def _leave(self, epic: int, *, merged: bool) -> None:
        """Closes its merge requests, and removes its branch there and then here. While a service is away, it waits."""
        stop, wait = threading.Event(), Wait(f"ticket-{epic}", Group.CI, SWARM, 0, epic, epic, None, None)

        def leave() -> None:
            try:
                theirs = self._service.patiently(lambda: self._service.leave(epic, merged=merged), stop)
                if theirs is None:
                    return  # it was stopped, and the next start does it
                if theirs:
                    where = "on the service" if len(self._worktrees.each) == 1 else f"in {listed(theirs)}"
                    self._say(f"epic {epic}: its branch has commits of somebody else, so it stays {where}")
                self._epics.end(epic)
            except (GitFailed, Refused, OSError) as error:
                self._not_cleared_away(f"epic {epic}", error)

        thread = self._thread(wait, f"epic {epic}", leave)
        self._active[wait.key] = _Active(wait, thread, stop)
        thread.start()

    def _end_drafts(self) -> None:
        """Once the project's CI isn't needed for a task any more, whatever has become of it, also before a crash."""
        if self._only_coders or self._service.remote is None:
            return
        for task in self._service.requests.drafts():
            key, now = f"draft-{task}", self._active.get(f"ticket-{task}")
            needed = self._kinds.get(f"ticket-{task}") == "draft" or now is not None and now.draft
            # what somebody else did to it is only settled with your answer
            needed = needed or task in self._theirs or self._core.blocked_by(task) == "interfered"
            if not needed and key not in self._active and task not in self._drafts_left:
                self._end_draft(key, task)

    def _end_draft(self, key: str, task: int) -> None:
        """While the service is away, it waits. The task can go on meanwhile."""
        stop, wait = threading.Event(), Wait(key, Group.CI, SWARM, 0, task, None, None, None, counts=False)

        def end() -> None:
            try:
                self._service.patiently(lambda: self._service.requests.end_draft(task), stop)
            except Refused as refused:
                self._drafts_left.add(task)
                self._say(f"task {task}: its draft couldn't be closed. The next start tries it again. {refused}")

        self._active[key] = _Active(wait, self._thread(wait, f"task {task}", end), stop)
        self._active[key].thread.start()

    def _deal_with_theirs(self) -> None:
        """Imports or drops the commits of somebody else, as you've said. Nothing else happens to the ticket before."""
        self._theirs = set()
        if self._only_coders:
            return
        for one in self._core.sending(THEIRS):
            self._theirs.add(one.ticket)
            key = f"theirs-{one.ticket}"
            if key in self._active:  # one after the other, in their order
                continue
            stop, wait = threading.Event(), Wait(key, Group.CI, SWARM, 0, one.ticket, None, None, None, counts=False)
            thread = self._thread(wait, f"ticket {one.ticket}", partial(deal_with, self._shop, one, stop))
            self._active[key] = _Active(wait, thread, stop)
            thread.start()

    def _reply_there(self) -> None:
        """Says on the merge requests what is meant for them. While the service is away, it waits."""
        if self._only_coders:
            return
        for one in self._core.sending("reply"):
            key = f"replies-{one.ticket}"
            if key not in self._active and one.id not in self._replies_left:  # one after the other, in their order
                self._reply(key, one)

    def _reply(self, key: str, one: Sending) -> None:
        stop, wait = threading.Event(), Wait(key, Group.CI, SWARM, 0, one.ticket, None, None, None, counts=False)
        there = one.payload
        requests = self._service.of(there.get("repository") or self._service.repository).requests
        text = there["text"]
        if words := there.get("words"):  # people there know none of the names in the chat
            text = f"{text}\n\n{without_tags(words, self._core.chat.team)}"

        def say() -> bool:
            requests.reply(one.id, one.ticket, there["to"], text)
            return True

        def reply() -> None:
            try:
                if self._service.patiently(say, stop) is None:
                    return  # it was stopped, and the next start does it
            except Refused as refused:
                self._replies_left.add(one.id)
                what = "an answer couldn't be written on its merge request. The next start tries it again"
                self._say(f"epic {one.ticket}: {what}. {refused}")
                return
            self.reached("reply sent")
            self._desk.ask(lambda core: core.sent(one.id))

        self._active[key] = _Active(wait, self._thread(wait, f"epic {one.ticket}", reply), stop)
        self._active[key].thread.start()

    def _take_in_letters(self) -> None:
        """What you wrote while the project didn't run. One that is there twice after a crash is known already."""
        if self._only_coders:
            return
        for letter in letters.read(self._home.chat):
            given = letters.unpacked(letter)
            try:
                self._core.chat.hand_in(given)
            except NotAllowed as error:  # such as a channel that isn't in the settings since this start
                self._not_taken(given, str(error))
                self._say(_not_taken(given, error))
            self.reached("letter saved")
            letter.file.unlink()
            self._mailbox_changed()  # only now, as a page also looks into the mailbox

    def _listen(self) -> None:
        """What is new on the merge requests since the last news that was dealt with, also before a restart."""
        for source in self._service.sources:
            self._listen_to(source)

    def _listen_to(self, source: str) -> None:
        for news in self._service.listen(source, self._heard[source]):
            try:
                self._core.take_news(source, news.number, self._given(source, news))
            except NotAllowed as error:  # such as an approval of an epic that has gone back meanwhile
                there = self._core.place(news.epic)
                level = "ticket" if there is None else there.level
                self._say(f"{level} {news.epic}: what came from its merge request doesn't count now. {error}")
            self._tell_about_a_draft(news)
            self._heard[source] = news.number
            self.reached("news saved")

    def _tell_about_a_draft(self, news: News) -> None:
        """What nobody asks you about, since the task isn't in CI any more or it can't be undone."""
        task, what = self._core.task(news.epic), news.what
        if task is None:
            return
        name = f"the draft pull request of task {task.id}"
        if isinstance(what, Merged) and what.by is not None:
            self._merged_draft(task)
            text = (
                f"{what.by} merged {name}, which was only there for its CI. So what it has is in main without an epic."
            )
        elif isinstance(what, Interfered) and what.what == "commits" and self._core.counts_as(task.id) != State.CI:
            branch = f"{self._settings.branch_prefix}ci-{task.id}"
            text = (
                f"{what.by} pushed {these_commits(f'to {name}', what.commits)} The task doesn't need that one any "
                f"more, so they aren't part of it. They stay on the branch {branch}, and nobody removes them."
            )
        else:
            return
        told = Told(f"draft-{news.number}", text, place=Place(ticket=task.id), author=ENGINEERING_MANAGER)
        self._core.chat.tell(told)
        if told.key not in self._told:
            self._told.add(told.key)
            self._say(f"for you: {text}")

    def _merged_draft(self, task: Task) -> None:
        """Nobody looks at its checks any more, so the suite runs on this machine if the task still needs it."""
        there, active = self._core.shown(task.id), self._active.get(f"ticket-{task.id}")
        if there is not None and there.commit is not None:
            self._service.only_here.add(there.commit)
        if active is not None and active.draft:
            active.stop.set()

    def _given(self, source: str, news: News) -> Input | None:
        """What the core gets of it."""
        there: dict[str, Any] = {"id": f"{source}-news-{news.number}", "ticket": news.epic}
        several = len(self._worktrees.each) > 1
        where: dict[str, Any] = {"repository": news.repository} if several else {}
        match news.what:
            case Comment(author, text, lines):
                said = f"{lines}: {text}" if lines else text
                return MrComment(**there, **where, author=author, text=said, news=news.number)
            case ChangesRequested(author, text):
                return MrChangesRequested(**there, **where, author=author, text=text, news=news.number)
            case Withdrawn(author):
                return MrReviewWithdrawn(**there, author=author)
            case Approvals() if several:
                return None  # what counts is whether they are there in all repositories, see `_combine_approvals`
            case Approvals(commit, ok, needed):
                return MrApprovals(**there, sha=commit, ok=ok, needed=needed)
            case Interfered(what, by, commit, commits):
                return MrInterfered(**there, **where, what=what, by=by, commit=commit, commits=commits)
            case Merged(commit, by, head):
                if by is None:
                    return None  # whoever merges it for the swarm hands that in
                if several and self._core.task(news.epic) is None and not self._core.merges(news.epic).alone:
                    main = self._worktrees.main_with(news.repository, commit, self._core.main())
                    return RepositoryMerged(**there, **where, sha=commit, by_hand=True, by=by, main=main)
                passed = head is not None and self._core.passed_ci(news.epic, head)
                return MrMergedByHand(**there, by=by, commit=commit, passed_ci=passed)

    # ---- what starts ------------------------------------------------------------------------------------------------

    def _start(self) -> None:
        """Carries out what the scheduler says."""
        plan = decide(self._snapshot())
        self.wants_more = plan.wants_more
        coding = [start for start in plan.starts if start.wait.role == CODER and start.wait.counts]
        self.took_turn = bool(coding) or plan.room is not None
        for start in plan.starts:
            kind = self._kinds.get(start.wait.key)
            if start.wait.key in self._goes_on:
                self._go_on(start.wait)
            elif kind == "session":
                assert start.employee is not None
                self._start_session(start.wait, start.employee)
            elif kind == "decision":
                self._start_decision(start.wait)
            elif kind == "wake":
                self._start_wake(start.wait)
            elif start.employee is None:
                if kind is None:
                    self._start_merge(start.wait)
                else:
                    self._start_epic_work(start.wait, kind)
            else:
                assert kind is not None
                self._start_agent(start.wait, kind, start.employee)
        if plan.room is not None:
            self._core.hand_in(RoomForEpic(id=f"room-{uuid.uuid4()}", ticket=plan.room))
        self._say_who_is_missing(plan.held_up)

    def _tell_you(self) -> None:
        """Each thing once, here and in the chat. An account is told for all projects together."""
        last = self._core.last_event()
        if self._only_coders or last == self._told_until:
            return
        self._told_until = last
        for one in self._core.told(self._pages):
            if one.key in self._told:
                continue
            if one.place is not None:
                self._core.chat.tell(one)
                self.reached("told")
            self._say(f"for you: {one.text}")
            if one.line is not None:
                self._core.sent(one.line)
            self._told.add(one.key)

    def _say_what_keeps_news_away(self) -> None:
        """An outage is told for all projects together."""
        trouble = self._service.trouble()
        if trouble is not None and trouble != self._trouble and not self._only_coders:
            self._say(f"nothing is heard from the pull requests just now. {trouble}")
        self._trouble = trouble

    def _snapshot(self) -> Snapshot:
        epics = self._core.open_epics()
        places = {epic.id: epic.place for epic in epics}
        used = {employee.model.provider for employee in self._settings.employees}
        unusable = {name for name in used | {self._settings.transitions.provider} if not self._accounts.usable(name)}
        people = tuple(
            Person(employee.name, employee.role, employee.model.provider not in unusable)
            for employee in self._settings.employees
        )
        can_start = any(person.usable and person.role == PRODUCT_MANAGER for person in people)
        waits: list[Wait] = []
        self._kinds, self._merges, self._to_look_for = {}, {}, []
        for one in self._core.waiting():
            there = self._core.place(one.ticket)
            assert there is not None
            if one.role is None or one.ticket in self._theirs:
                continue
            key, kind = f"ticket-{one.ticket}", kind_of(one.role, there.level, there.state)
            role, merges = one.role, (one.role, there.level, there.state) == (SWARM, Level.TASK, State.RELEASE)
            if (one.role, there.level, there.state) == (SWARM, Level.TASK, State.READY):  # it's part of a release
                if (wait := self._release_task(one.ticket, places)) is not None:
                    waits.append(wait)
                continue
            if not merges and (kind is None or self._only_coders and kind != "task"):
                continue
            if kind == "start" and can_start and one.ticket not in self._begun:
                role = SWARM  # which makes the branch first, or brings it up to date
            if kind == "conflict" and self._core.conflict(one.ticket) is None:
                kind = "stories"
            if kind == "suite":
                kind = self._epic_in_ci(one.ticket) if there.level == Level.EPIC else self._task_in_ci(one.ticket)
            if kind == "release" and not self._core.merges(one.ticket).alone:
                kind = self._epic_in_ci(one.ticket)  # each repository has a task for its merge, and this is between two
            if kind == "draft" and f"draft-{one.ticket}" in self._active:
                continue  # the one from before is being closed
            if kind in ("suite", "project_ci", "draft", "release"):
                role = SWARM
            if kind == "suite" and self._has_no_suite(one.ticket, there.epic):
                continue
            group = Group.CI if kind is None else GROUPS[kind]
            if kind == "task" and there.state == State.IN_PROGRESS:
                group = Group.RETURNED
            if kind is not None:
                self._kinds[key] = kind
            worktree = CI if kind in IN_CI else None if kind in WITHOUT_WORKTREE else there.epic
            place = places[there.epic]
            where = (place, one.ticket, there.epic, worktree)
            asked = kind == "question"
            who: dict[str, Any] = {"person": self._core.chat.asked(one.ticket) if asked else None, "counts": not asked}
            after = [one.not_before]
            if kind in IN_CI:
                after.append(self._service.not_before(one.ticket))
            elif kind == "release":
                after.append(self._service.merge_not_before(one.ticket))
            not_before = max((time for time in after if time is not None), default=None)
            waits.append(Wait(key, group, role, *where, not_before, **who))
        if not self._only_coders:
            waits += self._who_woke_up() + self._who_wakes_up() + self._to_decide(places)
        waits += self._who_goes_on(places)
        return Snapshot(
            now=self._clock(),
            waits=tuple(waits),
            busy=tuple(
                Busy(
                    key,
                    active.wait.role,
                    None if active.run is None else active.run.employee.name,
                    active.wait.worktree,
                    active.wait.counts and active.halted is None,
                )
                for key, active in self._active.items()
            ),
            people=people,
            coders=self.coders + self._allowed(),
            ready=() if self._only_coders else tuple(epic.id for epic in epics if epic.needs_room),
            starting=any(epic.starting for epic in epics),
            can_decide=self._settings.transitions.provider not in unusable,
            kept=frozenset(self._kept_worktrees()),
        )

    def _who_goes_on(self, places: Mapping[int, int]) -> list[Wait]:
        """Each halted session, in any container of the same employee."""
        waits: list[Wait] = []
        for key, (one, paused) in self._goes_on.items():
            who: dict[str, Any] = {"person": one.employee}
            employee = next(there for there in self._settings.employees if there.name == one.employee)
            there = None if one.ticket is None else self._core.place(one.ticket)
            if one.ticket is None or there is None:
                waits.append(Wait(key, Group.HALTED, employee.role, 0, 0, None, None, None, **who, counts=False))
                continue
            if one.ticket in self._theirs:
                continue
            where = (places.get(there.epic, 0), one.ticket, there.epic, _worktree_of(paused, there.epic))
            counts = paused.state["own"]["kind"] != "question"
            waits.append(Wait(key, Group.HALTED, employee.role, *where, None, **who, counts=counts))
        return waits

    def _kept_worktrees(self) -> set[int]:
        found: set[int] = set()
        for one, paused in self._goes_on.values():
            there = None if one.ticket is None else self._core.place(one.ticket)
            if there is not None and (worktree := _worktree_of(paused, there.epic)) is not None:
                found.add(worktree)
        return found

    def _release_task(self, ticket: int, places: Mapping[int, int]) -> Wait | None:
        """A merge that can begin now, or what comes before it. For a wait nothing is started here."""
        task = self._core.task(ticket)
        assert task is not None
        if self._only_coders or task.epic in self._theirs:
            return None
        if task.kind == WAITS:
            self._to_look_for.append(task)
            return None
        epic, release = task.epic, self._core.release(task.epic)
        key, place = f"ticket-{epic}", places[task.epic]
        if release is None or key in self._active:
            return None
        if self._worktrees.tip(epic) != release.sha:  # CI has fixed something, and that isn't tested yet
            kind = self._epic_in_ci(epic)
        elif (before := self._before_the_merge(task, release.sha, release.base)) is not None:
            kind = before
        else:
            return None
        self._kinds[key], self._merges[epic] = kind, task
        role, worktree = CI_AGENT if kind == "ci" else SWARM, CI if kind in IN_CI else None
        not_before = self._service.not_before(epic) if kind in IN_CI else self._service.merge_not_before(epic)
        return Wait(key, GROUPS[kind], role, place, epic, epic, worktree, not_before)

    def _before_the_merge(self, merge: Task, commit: str, base: str) -> Kind | None:
        """Its own CI has to pass with what was merged before it. None: it goes on there, or it's looked at."""
        where = merge.repository or self._service.repository
        parts = self._worktrees.commit_in(commit, where), self._worktrees.commit_in(base, where)
        half_way = self._core.merges(merge.epic).half_way
        if where not in self._service.on_github or parts[0] == parts[1] or not half_way:
            return "merge"
        there = self._service.of(where).requests.checks(commit)
        quiet = (there.looked or there.since) - there.since
        if there.state == "none" and quiet >= NONE_COMES and not there.required:
            return "merge"
        if there.state not in ("passed", "failed") or not there.required and quiet < SETTLED:
            key = f"slow-ci-{merge.id}-{commit}"
            if quiet >= SLOW_AFTER and key not in self._told:
                self._told.add(key)
                self._core.chat.tell(Told(key, SLOW, place=Place(ticket=merge.epic), author=ENGINEERING_MANAGER))
            return None
        if there.state == "passed":
            return "merge"
        failed = self._core.failed_suite(merge.epic, self._worktrees.content(commit))
        if failed is not None and self._core.saved(again_id(failed.id)) is None:
            return "ci"
        key = f"its-ci-{merge.epic}"
        if key not in self._active:
            stop, wait = threading.Event(), Wait(key, Group.CI, SWARM, 0, merge.epic, None, None, None, counts=False)
            looks = partial(look_at_its_ci, self._shop, merge, commit, stop)
            self._active[key] = _Active(wait, self._thread(wait, f"epic {merge.epic}", looks), stop)
            self._active[key].thread.start()
        return None

    def _look_for_what_is_waited_for(self) -> None:
        """Every few minutes, with the command of the task that waits. It needs nobody, and no slot."""
        for task in self._to_look_for:
            key, last = f"wait-{task.id}", self._looked.get(task.id)
            if task.command is None or key in self._active or last is not None and self._clock() < last + LOOK_AGAIN:
                continue
            self._looked[task.id] = self._clock()
            stop, wait = threading.Event(), Wait(key, Group.CI, SWARM, 0, task.id, None, None, None, counts=False)
            thread = self._thread(wait, f"task {task.id}", partial(look_whether_its_there, self._shop, task, stop))
            self._active[key] = _Active(wait, thread, stop, looks_for=task.id)
            thread.start()

    def _combine_approvals(self) -> None:
        """With several repositories, an epic is approved once it is in each of them that isn't merged yet."""
        if self._only_coders or len(self._worktrees.each) == 1 or not self._service.on_github:
            return
        for epic in self._core.open_epics():
            seen = self._core.saved(f"epic-{epic.id}-seen")
            if seen is None or "commit" not in seen or self._core.counts_as(epic.id) not in (State.CI, State.RELEASE):
                continue
            commit = seen["commit"]
            names = [name for name in self._core.merges(epic.id).left if name in self._service.on_github]
            there = [(name, self._service.of(name).requests.approved(epic.id)) for name in names]
            known = [one for name, one in there if one and one.commit == self._worktrees.commit_in(commit, name)]
            ok = all(one.ok for one in known)
            if not known or ok and len(known) < len(names):
                continue
            needed = any(one.needed for one in known)
            if not needed and not self._core.waits_for_colleagues(epic.id):
                continue
            new = self._core.visit(epic.id), commit, ok
            if self._core.approved_there(epic.id) == (commit, ok) or self._no_approvals.get(epic.id) == new:
                continue
            given = MrApprovals(id=f"approvals-{uuid.uuid4()}", ticket=epic.id, sha=commit, ok=ok, needed=needed)
            try:
                self._core.hand_in(given)
            except NotAllowed as error:
                self._no_approvals[epic.id] = new
                self._say(f"epic {epic.id}: what came from its merge requests doesn't count now. {error}")
            else:
                self.reached("approvals saved")

    def _who_wakes_up(self) -> list[Wait]:
        """One call for all messages that wait for that."""
        call = self._core.chat.call()
        if call is None:
            return []
        self._kinds[WAKE] = "wake"
        return [Wait(WAKE, GROUPS["wake"], SWARM, 0, 0, None, None, call.not_before)]

    def _who_woke_up(self) -> list[Wait]:
        """Each employee with something new in the chat, but for threads where another session of it is."""
        self._sessions = {}
        waits: list[Wait] = []
        for one in self._core.chat.sessions():
            member = self._core.chat.team.named(one.employee)
            assert member is not None  # only employees of the team wake up
            # it can have several, and no two are about the same message
            key = f"session-{one.employee}-{one.messages[0].id}"
            self._sessions[key], self._kinds[key] = one, "session"
            group = Group.ANSWER if one.by_you else GROUPS["session"]
            who: dict[str, Any] = {"person": one.employee, "counts": False}
            waits.append(Wait(key, group, member.role, 0, 0, None, None, one.not_before, **who))
        return waits

    def _to_decide(self, places: Mapping[int, int]) -> list[Wait]:
        """For a model, which is no employee."""
        self._questions = {}
        waits: list[Wait] = []
        for question in self._core.questions():
            after, there = self._core.next_try(question=question.id), self._core.place(question.ticket)
            assert there is not None
            if after.given_up:
                if question.review:  # so you decide yourself, and it isn't waited for any more
                    self._not_sorted(question)
                continue
            key = f"question-{question.id}"
            self._questions[key], self._kinds[key] = question, "decision"
            group, place = GROUPS["decision"], places.get(there.epic, 0)  # 0: it's over, and somebody asks about it
            waits.append(Wait(key, group, SWARM, place, question.ticket, there.epic, None, after.not_before))
        return waits

    def _not_sorted(self, question: LlmQuestion) -> None:
        assert question.comment is not None
        name = f"question-{question.id}-given-up"
        self._core.hand_in(Sorted(id=name, ticket=question.ticket, comment=question.comment, size=decisions.UNCLEAR))

    def _epic_in_ci(self, epic: int) -> Kind:
        """How far it is. Only what happened to exactly what the epic is now counts."""
        commit = self._worktrees.tip(epic)
        tree = self._worktrees.content(commit)
        failed = self._core.failed_suite(epic, tree)
        base = self._core.main()
        names = [] if base is None else watched(self._shop, self._core, epic, commit, base)
        # somebody else can have had the failed jobs run again there
        if failed is not None and (
            failed.gate != PROJECT_CI
            or any(self._service.of(name).requests.checks(commit).state == "failed" for name in names)
        ):
            return "ci"
        if base is None or not goes_there(self._shop, commit, base) or not is_pushed(self._core, epic, commit):
            return "suite"
        only_here = commit in self._service.only_here and not has_passed(self._shop, self._core, tree)
        return "suite" if only_here else "project_ci"

    def _task_in_ci(self, task: int) -> Kind:
        if self._service.remote is None or self._settings.gates[VERIFY].where != "project":
            return "suite"
        there, where = self._core.shown(task), self._service.repository
        if there is None or self._worktrees.repository_of(task) not in (None, where):  # it changes nothing there
            return "suite"
        return "suite" if there.commit in self._service.only_here else "draft"

    def _start_merge(self, wait: Wait) -> None:
        task = self._core.task(wait.ticket)
        assert task is not None
        stop = threading.Event()
        thread = self._thread(wait, f"task {task.id}", lambda: self._merge(task, order(wait), stop))
        self._active[wait.key] = _Active(wait, thread, stop)
        thread.start()

    def _start_epic_work(self, wait: Wait, kind: Kind) -> None:
        """What plain code does for an epic, or for a task in CI."""
        given = TakeWork(id=f"take-{uuid.uuid4()}", ticket=wait.ticket, role=SWARM, employee=SWARM)
        try:
            self._core.hand_in(given)
        except NotAllowed:  # it's being cancelled
            return
        self._core.run_until_quiet()
        work = self._core.work(wait.ticket)
        if work is None:
            return
        self.reached("epic work taken")
        self._left.add(wait.ticket)
        stop = threading.Event()
        there = (self._shop, work, stop)
        does: EpicWork
        base = self._core.main() if kind == "project_ci" else None
        if base is not None:
            does = EpicThere(*there, base)
        elif kind == "draft":
            does = TaskThere(*there)
        elif kind == "start":
            does = Begin(*there, self._begun.add)
        elif kind == "release":
            does = ReleaseRun(*there)
        elif kind == "merge":
            does = ReleaseRun(*there, part=self._merges[wait.ticket])
        elif kind == "main":
            does = BringIn(*there, order(wait))
        else:
            does = (CiRun if wait.ticket == wait.epic else TaskCiRun)(*there, order(wait))
        thread = self._thread(wait, f"{does.level} {wait.ticket}", does.run)
        more: dict[str, Any] = {"draft": kind == "draft", "merges": isinstance(does, ReleaseRun)}
        self._active[wait.key] = _Active(wait, thread, stop, work=work.id, base=base, **more)
        thread.start()

    def _start_agent(self, wait: Wait, kind: Kind, name: str) -> None:
        employee = next(one for one in self._settings.employees if one.name == name)
        provider = self._providers[employee.model.provider]
        secret = self._accounts.sign_in(provider.name)
        if secret is None:  # it was removed since it was looked at
            return
        given = TakeWork(id=f"take-{uuid.uuid4()}", ticket=wait.ticket, role=employee.role, employee=employee.name)
        try:
            self._core.hand_in(given)
        except NotAllowed:  # what was started before it has changed something, or it's being cancelled
            return
        self._core.run_until_quiet()
        work = self._core.work(wait.ticket)
        if work is None:  # it was cancelled at the same moment
            return
        self.reached("taken")
        if kind == "start":
            self._begun.discard(wait.ticket)  # main can move until it's started again
        elif kind == "task":
            assert wait.epic is not None
            self._left |= {wait.ticket, wait.epic}
        shown = self._core.shown(wait.ticket)
        assert shown is not None
        file = self._home.runs / f"{work.id}.ndjson"  # a piece of work has one run
        started = RunStarted(
            id=f"work-{work.id}-started",
            ticket=wait.ticket,
            work=work.id,
            provider=provider.name,
            model=employee.model.name,
            effort=employee.model.effort,
            file=str(file),
        )
        number = self._core.hand_in(started)
        last = shown.last_run if kind == "task" else None
        before = None if last is None else record.last(Path(last), "ended")
        note = None if before is None or before["how"] == "handed_in" else str(before["why"])
        given_to = (shown, work, number, employee, provider, secret, file, note, order(wait))
        run = AgentRun(self._shop, *given_to, lambda run: part(kind, run, self._shop), kind=kind)
        self._run(wait, run, secret, f"{employee.name} starts, {file} has everything", work.id)

    def _run(self, wait: Wait, run: AgentRun | ChatRun, secret: str, says: str, work: int | None = None) -> None:
        thread, account = self._thread(wait, run.name, run.run), (run.employee.model.provider, secret)
        self._active[wait.key] = _Active(wait, thread, threading.Event(), run, work, account=account)
        self._say(f"{run.name}: {says}")
        thread.start()

    def _go_on(self, wait: Wait) -> None:
        """With the session of a halted agent, in another run."""
        one, paused = self._goes_on.pop(wait.key)
        employee = next(there for there in self._settings.employees if there.name == one.employee)
        provider, model, file = self._providers[one.account], employee.model, Path(one.file)
        secret = self._accounts.sign_in(provider.name)
        if secret is None:
            return
        id = f"run-{one.run}-goes-on"
        about: dict[str, Any] = {"provider": provider.name, "model": model.name, "effort": model.effort}
        about |= {"file": one.file}
        if one.ticket is None:
            chat = self._core.chat
            messages = chat.by_number(paused.state["own"]["messages"])
            these = [message.id for message in messages]
            number = chat.start_session(id, RunFacts(**about), one.employee, these, continues=one.run)
            self.reached("goes on")
            talk = (messages, number, employee, provider, secret, file, self._works_of(one.employee))
            run = ChatRun(self._shop, *talk, lambda run: in_chat(run, self._shop), paused)
            work = None
        else:
            work, shown = self._core.work(one.ticket), self._core.shown(one.ticket)
            assert work is not None and shown is not None
            there = RunStarted(id=id, ticket=one.ticket, work=work.id, continues=one.run, **about)
            number, kind = self._core.hand_in(there), paused.state["own"]["kind"]
            self.reached("goes on")
            given = (shown, work, number, employee, provider, secret, file, None, order(wait))
            run = AgentRun(self._shop, *given, lambda run: part(kind, run, self._shop), paused, kind)
        self._run(wait, run, secret, f"{employee.name} goes on where it was", None if work is None else work.id)

    def _works_of(self, name: str) -> tuple[AgentRun, ...]:
        """What this employee is working on now."""
        there = [active.run for active in self._active.values() if isinstance(active.run, AgentRun)]
        return tuple(run for run in there if run.employee.name == name)

    def _start_session(self, wait: Wait, name: str) -> None:
        """An employee goes through what is new for it in the chat."""
        there = self._sessions[wait.key]
        employee = next(one for one in self._settings.employees if one.name == name)
        provider = self._providers[employee.model.provider]
        secret = self._accounts.sign_in(provider.name)
        if secret is None:
            return
        id, file = self._new_request("session")
        model = employee.model
        facts = RunFacts(provider=provider.name, model=model.name, effort=model.effort, file=str(file))
        number = self._core.chat.start_session(f"{id}-started", facts, name, [message.id for message in there.messages])
        self.reached("session taken")
        given = (there.messages, number, employee, provider, secret, file, self._works_of(name))
        run = ChatRun(self._shop, *given, lambda run: in_chat(run, self._shop))
        what = f"reads {_count(len(there.messages), 'new message')}, {file} has everything"
        self._run(wait, run, secret, what)

    def _start_decision(self, wait: Wait) -> None:
        question = self._questions[wait.key]
        about: dict[str, Any] = {"ticket": question.ticket, "question": question.id}
        name, file = self._new_request(wait.key)
        number = self._core.hand_in(RunStarted(id=f"{name}-started", **about, **self._facts(file)))
        self.reached("decision taken")
        there = self._core.place(question.ticket)
        assert there is not None

        def read(said: str) -> tuple[LlmAnswer, str] | None:
            there = decisions.read(said, question)
            if there is None:
                return None
            answers = there.answers
            words = [f"{name}: {'yes' if answer else 'no'}" for name, answer in answers.items()]
            if there.size is not None and (question.review or any(map(answers.get, ON_MERGE_REQUEST))):
                sizes = [size or decisions.NO_CHANGE for size in there.sizes.values()] or [there.size]
                words += [f"{decisions.SIZE}: {size}" for size in sizes]
            asks = answers.pop(decisions.ASKS, False)
            given = LlmAnswer(
                id=f"run-{number}-answer", answers=answers, asks=asks, size=there.size, sizes=there.sizes, **about
            )
            return given, f"a model decided {listed(words)}"

        def save(core: Core, given: LlmAnswer | None, ending: Ending, cost: float | None) -> None:
            """The answer first: when it's saved and the end isn't, the next start ends the run."""
            if given is not None:
                core.hand_in(given)
                self.reached("decision saved")
            core.hand_in(ended_without_work(number, question.ticket, ending, cost))

        what, request = f"{there.level} {question.ticket}", decisions.request(question, decisions.definitions())
        self._ask_a_model(wait, what, request, name, file, STOPPED_DECIDING, read, save, question=question.id)

    def _start_wake(self, wait: Wait) -> None:
        """Asks who has to wake up for all that waits for that, unless nobody could."""
        chat = self._core.chat
        call = chat.call()
        assert call is not None  # nothing has changed since it was found
        asked = wake.gather(call.messages, chat.followers, chat.messages, chat.team)
        if not any(one.candidates for one in asked):
            chat.pass_over(f"nobody-{uuid.uuid4()}", [message.id for message in call.messages])
            return
        name, file = self._new_request(WAKE)
        number = chat.start_call(f"{name}-started", RunFacts(**self._facts(file)))
        self.reached("call taken")

        def read(said: str) -> tuple[Mapping[int, Sequence[str]], str] | None:
            chosen = wake.answers(said, asked)
            if chosen is None:
                return None
            names = list(dict.fromkeys(name for one in chosen.values() for name in one))
            who = f"{listed(names)} {'has' if len(names) == 1 else 'have'}" if names else "nobody has"
            return chosen, f"{who} to wake up for {_count(len(chosen), 'new message')}"

        def save(core: Core, chosen: Mapping[int, Sequence[str]] | None, ending: Ending, cost: float | None) -> None:
            core.chat.end_call(number, ended_without_work(number, None, ending, cost), chosen)
            self.reached("call saved")

        self._ask_a_model(wait, "chat", wake.request(asked), name, file, SWARM_STOPPED, read, save)

    def _new_request(self, key: str) -> tuple[str, Path]:
        """The name of a run without a ticket, and its file."""
        name = f"{key}-{uuid.uuid4().hex[:8]}"
        return name, self._home.runs / f"{name}.ndjson"

    def _facts(self, file: Path) -> dict[str, Any]:
        """What is saved about a short request to a model."""
        model = self._settings.transitions
        return {"provider": model.provider, "model": model.name, "effort": model.effort, "file": str(file)}

    def _ask_a_model[T](
        self,
        wait: Wait,
        what: str,
        request: str,
        name: str,
        file: Path,
        stopped: Ending,
        read: Callable[[str], tuple[T, str] | None],
        save: Callable[[Core, T | None, Ending, float | None], None],
        *,
        question: int | None = None,
    ) -> None:
        """In a thread of its own. Whatever happens, `save` ends the run.

        `read`: what an answer means, and that in words. None: it isn't what was asked for.
        """
        model, stop = self._settings.transitions, threading.Event()
        provider = self._providers[model.provider]
        secret = self._accounts.sign_in(provider.name) or ""  # it can be removed at any moment, and then it's refused

        def ask() -> None:
            given: T | None = None
            ending = Ending("failed", "swarm.cafe has a bug")
            try:
                thinker = self._thinker
                with thinker.lent() as container:
                    how = (thinker.caches, thinker.tools, container, file, self._clock, stop)
                    said = ask_model(request, name, model, provider, secret, *how)
                if isinstance(said, Trouble):
                    if stop.is_set():
                        ending = active.halted or stopped
                    else:
                        ending = because_of(said)
                        self._accounts.refused(provider.name, said, model=model, secret=secret)
                elif (found := read(said)) is None:
                    ending = Ending("failed", f"its answer isn't what was asked for: {_short(said)}")
                else:
                    given, words = found
                    ending = Ending("handed_in", words)
            except BuildFailed as error:
                ending = Ending("failed", f"the image of the agents can't be built: {error}")
            except (ContainersFailed, OSError) as error:
                ending = Ending("failed", str(error))
            except Exception as error:
                ending = Ending("failed", f"swarm.cafe has a bug: {type(error).__name__}: {error}")
                raise
            finally:
                cost = record.cost(file) if file.exists() else None
                self._desk.ask(lambda core: save(core, given, ending, cost))
                self._say(f"{what}: {ending.why}")

        thread = self._thread(wait, what, ask)
        active = self._active[wait.key] = _Active(
            wait, thread, stop, question=question, account=(provider.name, secret)
        )
        thread.start()

    def _thread(self, wait: Wait, what: str, work: Callable[[], None]) -> threading.Thread:
        def all_of_it() -> None:
            try:
                work()
            except Exception as error:
                self._say(f"{what}: swarm.cafe has a bug: {type(error).__name__}: {error}")
            finally:
                self._desk.ask(lambda _: self._active.pop(wait.key))

        return threading.Thread(target=all_of_it, name=what, daemon=True)

    # ---- providers --------------------------------------------------------------------------------------------------

    def _say_who_is_missing(self, held_up: tuple[Wait, ...]) -> None:
        """A provider without a sign-in, when something waits for it. Of a refused one everybody knows already."""
        for provider in {one.model.provider for one in self._settings.employees} | {
            self._settings.transitions.provider
        }:
            if self._accounts.sign_in(provider) is not None:
                continue
            theirs = [one for one in self._settings.employees if one.model.provider == provider]
            roles, names = {one.role for one in theirs}, {one.name for one in theirs}
            decides = provider == self._settings.transitions.provider
            if any(
                (wait.role in roles if wait.person is None else wait.person in names)
                or decides
                and wait.group == Group.MODEL
                for wait in held_up
            ):
                self._accounts.lacks(provider)

    # ---- merging ----------------------------------------------------------------------------------------------------

    def _merge(self, task: Task, place: tuple[int, int, int], stop: threading.Event) -> None:
        """Every try begins again. What was already done is found in the repository."""
        try:
            merged = self._merge_it(task, place, stop)
        except (GitFailed, OSError) as error:
            self._merge_broke(task, str(error))
            return
        except Exception as error:
            self._merge_broke(task, f"swarm.cafe has a bug: {type(error).__name__}: {error}")
            raise
        if merged:
            self._clear_away(task)

    def _merge_it(self, task: Task, place: tuple[int, int, int], stop: threading.Event) -> bool:
        """Whether it's merged, and the core knows it."""
        shop, worktrees = self._shop, self._worktrees
        commit = worktrees.merged(task.epic, task.id)
        while commit is None:
            merge = worktrees.merge(task.epic, task.id, task.title)
            if merge.commit is None:
                files = ", ".join(merge.conflicts)
                self._merge_failed(task, f"The merge into the epic's branch has conflicts in {files}")
                return False
            assert merge.tree is not None
            checkout = partial(worktrees.check_out, task.epic, merge.commit)
            shop.reached("merge computed")
            now_there = partial(worktrees.tree, task.epic)
            result = shop.check(task.id, merge.tree, checkout, now_there, order=place, stop=stop)
            if stop.is_set() or result is not None and result.why == STOPPED:
                return False
            if result is not None and result.why == BROKE:
                self._merge_broke(task, f"check on the merged code couldn't run to its end. {output(result)}")
                return False
            if result is not None and not result.ok:
                self._merge_failed(task, f"Check failed on the merged code\n\n{output(result)}")
                return False
            now = merge.tree if result is None else worktrees.tree(task.epic)
            if now != merge.tree:
                files = ", ".join(worktrees.changed(merge.tree, now))
                why = f"These files changed while check ran on the merged code, so its pass doesn't count: {files}"
                self._merge_failed(task, why)
                return False
            shop.reached("merge checked")
            if worktrees.advance(task.epic, merge.onto, merge.commit):
                commit = merge.commit
        shop.reached("branch moved")
        given = MergeResult(id=_merge_id(task), ticket=task.id, role=SWARM, ok=True, sha=task.passed, merged=commit)
        self._desk.ask(lambda core: core.hand_in(given))
        shop.reached("result handed in")
        return True

    def _clear_away(self, task: Task) -> None:
        """What a merged task leaves behind. It stays merged, also when this fails."""
        try:
            self._worktrees.drop_task(task.id)
        except (GitFailed, OSError) as error:
            why = f"its branch couldn't be removed. The next start tries it again. {error}"
            self._say(f"task {task.id}: merged, but {why}")
        else:
            self._say(f"task {task.id}: merged")

    def _merge_failed(self, task: Task, why: str) -> None:
        """It goes back to a coder."""
        given = MergeResult(id=_merge_id(task), ticket=task.id, role=SWARM, ok=False, text=why)
        self._desk.ask(lambda core: core.hand_in(given))
        self._say(f"task {task.id}: not merged. {why.splitlines()[0]}")

    def _merge_broke(self, task: Task, why: str) -> None:
        """It says nothing about the task, so it's tried again."""
        given = FailedTry(id=_merge_id(task), ticket=task.id, role=SWARM, text=why)
        self._desk.ask(lambda core: core.hand_in(given))
        self._say(f"task {task.id}: the merge failed, {why}")


def _kept(folder: Path) -> halting.Paused | None:
    """None also when what this needs of it isn't there: then the session is lost."""
    there = halting.paused(folder)
    try:
        if there is None or not isinstance(there.state["checkout"]["folder"], str):
            return None
        own = there.state["own"]
        return there if isinstance(own.get("kind"), str) or isinstance(own.get("messages"), list) else None
    except KeyError, TypeError, AttributeError:
        return None


def _worktree_of(paused: halting.Paused, epic: int) -> int | None:
    """As the scheduler knows it."""
    kind = paused.state["own"]["kind"]
    return CI if kind in IN_CI else None if kind in WITHOUT_WORKTREE else epic


def _reads_in(paused: halting.Paused) -> Path | None:
    """The folder that nobody else gets, when it's one for those who only read."""
    kind = paused.state["own"].get("kind")
    return None if kind is not None and kind not in WITHOUT_WORKTREE else Path(paused.state["checkout"]["folder"])


def _not_taken(given: Post | React | Seen, why: NotAllowed) -> str:
    match given:
        case Post():
            # its text can have something secret in it, and `#help` has it without that
            return f"your message isn't taken, since {why}. Its text is in #help"
        case React():
            return f"your reaction {given.emoji} isn't taken, since {why}"
        case Seen():
            return f"what you have read isn't saved, since {why}"


def _count(number: int, what: str) -> str:
    return f"{number} {what if number == 1 else _several(what)}"


def _short(text: str) -> str:
    """Enough of it to know what it was."""
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= SHORT else f"{one_line[:SHORT]} …"


def _several(what: str) -> str:
    first, *more = what.split(" ")
    return " ".join([f"{first}s", *more])


def _merge_id(task: Task) -> str:
    """A merge has no work of its own: a task that is being cancelled can't be taken, but it's merged first."""
    return f"visit-{task.visit}-merge-{task.tries + 1}"
