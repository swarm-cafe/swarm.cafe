"""What runs and merges share: the way to the core, and the gates."""

import queue
from collections.abc import Callable, Sequence
from concurrent.futures import Future, wait
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from pathlib import Path
from threading import Event
from typing import Any

from swarm_cafe.chat.chat import Place
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import GateEnded
from swarm_cafe.core.told import Told
from swarm_cafe.home import ProjectHome
from swarm_cafe.providers import Trouble
from swarm_cafe.repo.epics import Epics
from swarm_cafe.repo.worktrees import Checkout, Worktrees
from swarm_cafe.runner.containers import BuildFailed, Container, ContainersFailed, Image
from swarm_cafe.runner.crew import Crew
from swarm_cafe.runner.gates import (
    BROKE,
    CHECK,
    STOPPED,
    TAIL,
    VERIFY,
    GateRun,
    Gates,
    GatesThere,
    Held,
    gates_of,
    without_waiting,
)
from swarm_cafe.runner.machine import Machine
from swarm_cafe.runner.service import Service
from swarm_cafe.settings import Model, Settings, Tools, Wrong
from swarm_cafe.workflow.types import ENGINEERING_MANAGER, Level

WIDEST = 2000  # characters of a line of a gate's output that an agent gets
SUITE_GONE = (
    "Nothing says any more what the whole suite is, and in main something does. Put it back: the script `verify` of "
    "the project's gates, or the `swarm.yaml` of a repository that has its own"
)


class NobodyThere(Exception):
    """The loop hasn't begun yet, or is stopping. What was asked is never done."""

    def __init__(self) -> None:
        super().__init__("The swarm is starting or stopping, so this wasn't done. Try it again in a moment")


class Desk[C = Core]:
    """The loop's thread is the only one that uses the core. All others ask here, and wait. So it is with what else
    belongs to that thread."""

    def __init__(self, core: C, stop_waiting: Event | None = None):
        """`stop_waiting`: is set when somebody asks, for a loop that waits for more than this."""
        self._core = core
        self._stop_waiting = stop_waiting or Event()
        self._asked: queue.SimpleQueue[tuple[Callable[[C], Any], Future[Any]]] = queue.SimpleQueue()
        self._closed = Event()

    def ask[T](self, call: Callable[[C], T], patience: float | None = None) -> T:
        """`patience`: the seconds until the loop has to begin with it. Else, or when the desk is closed before that, it
        raises `NobodyThere`, and the call is never made."""
        answer = Future[T]()
        self._asked.put((call, answer))
        self._stop_waiting.set()
        if self._closed.is_set():  # looked at after the put, so either this or `close` finds it
            self._refuse()
        wait([answer], patience)
        if answer.cancel():
            raise NobodyThere
        return answer.result()  # it has begun, so it also ends

    def work_off(self, seconds: float) -> None:
        """Everything that was asked. Only the loop's thread calls this. It waits this long for the first one."""
        try:
            call, answer = self._asked.get(timeout=seconds) if seconds else self._asked.get_nowait()
            while True:
                if answer.set_running_or_notify_cancel():
                    try:
                        answer.set_result(call(self._core))
                    except Exception as error:
                        answer.set_exception(error)
                call, answer = self._asked.get_nowait()
        except queue.Empty:
            pass

    @property
    def closed(self) -> Event:
        """For whoever asks and also waits for something else."""
        return self._closed

    def close(self) -> None:
        """Nobody works anything off any more. What still waits is refused at once, and so is what comes later."""
        self._closed.set()
        self._refuse()

    def _refuse(self) -> None:
        try:
            while True:
                _, answer = self._asked.get_nowait()
                answer.cancel()
                answer.set_running_or_notify_cancel()  # only this wakes up who waits for it
        except queue.Empty:
            pass


@dataclass(frozen=True)
class Shop:
    """All that a run or a merge works with."""

    desk: Desk
    settings: Settings
    home: ProjectHome
    worktrees: Worktrees
    epics: Epics
    crew: Crew
    machine: Machine
    gates: Gates
    service: Service  # where main and the merge requests are
    clock: Callable[[], datetime]
    say: Callable[[str], None]  # for you
    reached: Callable[[str], None]  # tests stop the swarm at these points
    # halts everybody who works with the provider of this model and this sign-in
    refused: Callable[[Trouble, Model, str], None] = lambda trouble, model, secret: None

    def tell(self, ticket: int, key: str, text: str) -> None:
        """What you have to know about a ticket: once on it, and once in the terminal, with its number."""
        told = Told(key, text, place=Place(ticket=ticket), author=ENGINEERING_MANAGER)
        self.desk.ask(lambda core: core.chat.tell(told))
        if self.service.is_new(key):
            self.say(f"for you: #{ticket}: {text}")

    # ---- what the gates of a version are ----------------------------------------------------------------------------

    def gates_at(self, version: str) -> GatesThere:
        """`version`: also only its content. Raises `Wrong`."""
        return gates_of(self.worktrees, self.settings, self.home, version)

    def tools_at(self, version: str) -> Tools:
        """Those of main when the files that name them are wrong there, and else the settings'."""
        return self._tools(version)[0]

    def image_at(self, folder: Path) -> Image:
        """For whoever works in this folder. When no image can be built for it, it's main's, since somebody has to put
        that right. Raises `ContainersFailed`."""
        why = ""
        for tools in self._tools(self.worktrees.checked_out(folder)):
            try:
                return self.crew.image(tools)
            except BuildFailed as failed:
                why = why or str(failed)
        raise ContainersFailed(f"the image of the agents can't be built: {why}")

    def mains_of(self, epic: int, task: int | None = None) -> list[str]:
        """The versions of main whose gates an epic or its task can have without having changed them: the one that it
        has in it, and the latest, which may just be coming in."""
        its = self.worktrees.base(epic, self.worktrees.newest(epic, task), task=False)
        return list(dict.fromkeys(one for one in (its, self.worktrees.main()) if one is not None))

    def has_suite(self, version: str) -> bool:
        """Whether something says there what the whole suite is."""
        try:
            return self.gates_at(version).verify is not None
        except Wrong:
            return False

    def _tools(self, version: str) -> list[Tools]:
        there: list[Tools] = []
        for one in (version, self.worktrees.main()):
            try:
                if one is not None and (tools := self.gates_at(one).tools) not in there:
                    there.append(tools)
            except Wrong:
                pass
        return [*there, *([] if self.settings.tools in there else [self.settings.tools])]

    # ---- the gates --------------------------------------------------------------------------------------------------

    def check(
        self,
        ticket: int,
        tree: str,
        checkout: Callable[[], Checkout],
        now: Callable[[], str],
        *,
        order: tuple[int, int, int],
        run: int | None = None,
        container: Container | None = None,
        on_wait: Callable[[bool], None] = lambda _: None,
        on_held: Callable[[Held], None] = lambda _: None,
        stop: Event,
    ) -> GateRun | None:
        """The gate `check`. When it passes on files that change meanwhile, whoever asked for it says so."""
        given = (ticket, tree, checkout, now)
        return self.gate(
            CHECK, *given, order=order, run=run, container=container, on_wait=on_wait, on_held=on_held, stop=stop
        )

    def gate(
        self,
        name: str,
        ticket: int,
        tree: str,
        checkout: Callable[[], Checkout],
        now: Callable[[], str],
        *,
        order: tuple[int, int, int],
        run: int | None = None,
        container: Container | None = None,
        on_wait: Callable[[bool], None] = lambda _: None,
        on_held: Callable[[Held], None] = lambda _: None,
        stop: Event,
    ) -> GateRun | None:
        """None: it has passed on exactly this content before. Only one at a time for each ticket.

        `now` gives the tree of the files as they are. It's asked after a pass, which is only saved when they're still
        the same: otherwise nobody knows what it passed on. For the whole suite of an epic that is a failure, and it
        names the files. That of a task has passed without them, but nothing is saved, so that the epic's own suite
        still runs on the same content. `order` says who gets a slot first. `container`: that of the agent that runs
        it, if one does. What can't even begin because of these files has failed.
        """
        place = self.desk.ask(lambda core: core.place(ticket))
        assert place is not None
        whose = place.epic, None if place.level == Level.EPIC else ticket
        there: GatesThere | None = None
        command, wrong = f"just {name}", ""
        try:
            there = self.gates_at(tree)
            if there.verify is None and all(map(self.has_suite, self.mains_of(*whose))):
                there = None
                raise Wrong(SUITE_GONE)  # else it would wait in CI until somebody says what the suite is
        except Wrong as error:
            wrong = str(error)
        else:
            command = there.command(name) or ""
            assert command  # nothing starts before it's set
            if self.desk.ask(lambda core: core.passed(name, command, tree)):
                return None
        number = self._number(ticket)
        what = f"{place.level} {ticket}"

        def heard(_: str) -> None:
            self.reached("gate runs")

        def begun() -> GateRun:
            if there is None:
                return self._not_begun(name, tree, number, command, wrong)
            image, its = None, container
            if name == CHECK and (its is None or its.image.tools != there.tools):
                its = None
                try:
                    image = self.crew.image(there.tools)
                except BuildFailed as failed:
                    known = there.tools in [self.tools_at(one) for one in self.mains_of(*whose)]
                    said = f"The image of the agents can't be built from the tools in these files.\n{failed}"
                    return self._not_begun(name, tree, number, command, said, BROKE if known else "")
                except ContainersFailed as failed:
                    return self._not_begun(name, tree, number, command, str(failed), BROKE)
            run = partial(self.gates.run, name, checkout(), tree, number, there, container=its, image=image)
            return run(what=what, order=order, on_line=heard, on_wait=on_wait, on_held=on_held, stop=stop)

        result = begun()
        if result.why in (STOPPED, BROKE):
            return result  # which says nothing about the content
        after = now() if result.ok else tree
        if after != tree and name == VERIFY:
            files = ", ".join(self.worktrees.changed(tree, after))
            if place.level == Level.TASK:
                why = f"These files changed while {VERIFY} ran, and that is left out: {files}"
                result = replace(self._ends_with(result, why), left_out=True)
            else:  # nobody knows on what it passed
                why = f"These files changed while {VERIFY} ran, so its pass doesn't count: {files}"
                result = replace(self._ends_with(result, why), ok=False)
        if not result.ok or after == tree:
            ended = GateEnded(
                id=f"gate-{number}",
                ticket=ticket,
                gate=name,
                command=command,
                tree=tree,
                ok=result.ok,
                waited=result.waited,
                seconds=result.seconds,
                file=str(result.file),
                run=run,
            )
            self.desk.ask(lambda core: core.hand_in(ended))
        return result

    def _not_begun(self, gate: str, tree: str, number: str, command: str, said: str, why: str = "") -> GateRun:
        """Of one that couldn't start. `why`: as in a `GateRun`, when these files aren't the reason."""
        lines, file = said.splitlines(), self.home.gates / f"{number}.log"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("\n".join([f"{gate} of {tree}: {command}", *lines, *([why] if why else [])]) + "\n", "utf-8")
        return GateRun(False, 0.0, 0.0, file, len(lines), tuple(lines[-TAIL:]), why)

    def _ends_with(self, result: GateRun, line: str) -> GateRun:
        """The same with one more line at the end of its output."""
        with result.file.open("a", encoding="utf-8") as log:
            log.write(line + "\n")
        return replace(result, lines=result.lines + 1, tail=(*result.tail, line)[-TAIL:])

    def _number(self, ticket: int) -> str:
        """The first one without a log. A gate that was killed has one too."""
        n = 1
        while (self.home.gates / f"{ticket}-{n}.log").exists():
            n += 1
        return f"{ticket}-{n}"


def output(result: GateRun) -> str:
    """The end of what a gate printed, and how much came before."""
    end = the_end(result.tail, result.lines)
    return "\n".join(part for part in (end, f"({result.why})" if result.why else "") if part)


def logged(file: Path, *, all_of_it: bool = False) -> str:
    """The same from its file, for whoever goes on after a restart. `all_of_it`: each of its parts is an end already."""
    _, *there = file.read_text(encoding="utf-8", errors="replace").splitlines()  # the first one says what it ran on
    lines = without_waiting(there)
    return the_end(lines if all_of_it else lines[-TAIL:], len(lines))


def the_end(tail: Sequence[str], count: int) -> str:
    """The last ones of so many lines, none of them endless."""
    lines = [line if len(line) <= WIDEST else f"{line[:WIDEST]} …" for line in tail]
    if count > len(lines):
        lines.insert(0, f"(the last {TAIL} of {count} lines, {count - len(lines)} came before)")
    return "\n".join(lines)
