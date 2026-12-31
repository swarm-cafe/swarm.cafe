"""`#help`: a small chat of its own in the shared database, with the assistant as its only employee.

Every message of yours there gets an answer. While the assistant has no account that it could work with, code answers.
A password or a token that you write there is taken out before anything is saved, so no model ever gets it.
"""

import threading
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from swarm_cafe import letters
from swarm_cafe.chat import saving
from swarm_cafe.chat.chat import Chat, Place, Post, React, RunFacts, Seen, SessionWait
from swarm_cafe.chat.reading import Message
from swarm_cafe.chat.team import ASSISTANT, HELP, HUMAN, Team
from swarm_cafe.connectors.github_token import is_github
from swarm_cafe.connectors.merge_requests import ACCOUNTS, SIGN_IN_THERE
from swarm_cafe.core.inputs import NotAllowed, RunEnded
from swarm_cafe.core.runs import open_runs
from swarm_cafe.core.steps import known, new_event
from swarm_cafe.core.told import Told
from swarm_cafe.home import Damaged, Home
from swarm_cafe.packaged import docs
from swarm_cafe.projects.accounts import Accounts, OneAccount, Refusals
from swarm_cafe.projects.adding import Asked, CanNot, Reach, try_out
from swarm_cafe.projects.commands import accounts, says_adopted
from swarm_cafe.projects.secrets import looks_like_a_secret, without_secrets
from swarm_cafe.projects.store import Refusal, SharedStore
from swarm_cafe.providers import Provider
from swarm_cafe.runner.alone import Alone
from swarm_cafe.runner.commands import listed
from swarm_cafe.runner.crew import Thinker
from swarm_cafe.runner.desk import Desk
from swarm_cafe.runner.roles.assistant import Assists
from swarm_cafe.runner.talk import Account, Ending
from swarm_cafe.runner.tool import Reply
from swarm_cafe.settings import Shared

if TYPE_CHECKING:
    from swarm_cafe.projects.projects import Projects

_TAKEN_OUT_OF_IT = "taken_out"  # in a letter: there was a secret in it


def leave(home: Home, given: Post | React | Seen) -> None:
    """What you write there, on its way to the swarm. That can take long while no swarm runs, so a secret in it never
    gets into the file."""
    what = letters.packed(given)
    if isinstance(given, Post) and looks_like_a_secret(given.text):
        what |= {"text": without_secrets(given.text), _TAKEN_OUT_OF_IT: True}
    letters.put(home.help_letters, what, given.id)


def _left(home: Home) -> list[tuple[Post | React | Seen, bool, Path]]:
    """What the swarm hasn't taken in yet, each with whether a secret was taken out of it, and its file."""
    found: list[tuple[Post | React | Seen, bool, Path]] = []
    for letter in letters.read(home.help_letters):
        what = dict(letter.what)
        taken_out = bool(what.pop(_TAKEN_OUT_OF_IT, False))
        found.append((letters.unpacked(replace(letter, what=what)), taken_out, letter.file))
    return found


# ---- the chat -------------------------------------------------------------------------------------------------------


class Help:
    """Only the thread of the outer loop uses it."""

    def __init__(self, store: SharedStore, clock: Callable[[], datetime]):
        self._store = store
        self._clock = clock
        self.chat = Chat(
            store.store,
            clock,
            Team.in_help(),
            changed=lambda: None,
            deciding=lambda con: [],  # nothing there is about a ticket
            recorded=lambda given, about: nullcontext(),
        )

    def write(self, given: Post | React | Seen, *, taken_out: bool = False) -> int:
        """What you write. Again, it's known already. A secret in it is never saved, and code answers that, also when
        it was `taken_out` before."""
        if not isinstance(given, Post) or not taken_out and not looks_like_a_secret(given.text):
            return self.chat.hand_in(given)
        with self._store.store.transaction() as con:
            event = known(con, given.id)
            if event is None:
                clean = replace(given, text=without_secrets(given.text))
                saving.check(con, self.chat.team, clean)
                event = new_event(con, self._clock().isoformat(), given.id)
                saving.add(con, event, HUMAN, clean.place, clean.text, replaces=clean.replaces)  # which wakes nobody
        self.answer(event, "secret", _TAKEN_OUT)
        return event

    def answer(self, message: int, why: str, text: str) -> None:
        """Code does it, once for each reason."""
        place = self.chat.place_of(message)
        assert place is not None
        self.chat.tell(Told(f"{why} {message}", text, place=Place(HELP, place.thread), author=ASSISTANT))

    def tell(self, key: str, text: str) -> bool:
        """In a new thread. False: you were told already."""
        return self._store.tell(key, text)

    def end_what_was_open(self) -> None:
        """Sessions of a killed swarm. What they were about is new again."""
        with self._store.store.transaction() as con:
            there = open_runs(con)
        for run in there:
            self.chat.end_session(run.id, _ended(run.id, Ending("interrupted", "the swarm was stopped"), None))


_TAKEN_OUT = (
    "There was a password or a token in your message. I've taken it out, and it was neither saved nor passed on. "
    f"Replace it all the same, since it was written in a chat. {SIGN_IN_THERE}. When you wanted to know something "
    "else, write it again without the secret."
)


def _ended(run: int, ending: Ending, cost: float | None) -> RunEnded:
    why = None if ending.how == "handed_in" else ending.why
    return RunEnded(id=f"help-{run}-ended", ticket=None, run=run, how=ending.how, cost=cost, why=why)


# ---- the assistant --------------------------------------------------------------------------------------------------


class _Session:
    def __init__(self, number: int, messages: Sequence[Message], run: Alone, role: Assists):
        self.number = number
        self.messages = messages
        self.run = run
        self.ending: Ending | None = None
        self._role = role
        self.thread = threading.Thread(target=self._work, name=ASSISTANT, daemon=True)

    def _work(self) -> None:
        try:
            self.ending = self.run.work(self._role)
        except Exception as error:
            self.ending = Ending("failed", f"{type(error).__name__}: {error}")


class Answering:
    """Takes in what you write, and lets the assistant answer it. It has one session at a time, for all threads."""

    def __init__(
        self,
        home: Home,
        help: Help,
        lives: Thinker,
        providers: Mapping[str, Provider],
        accounts: Accounts,
        settings: Shared,
        clock: Callable[[], datetime],
        say: Callable[[str], None],
        projects: Projects,
        stop_waiting: threading.Event,
    ):
        """`lives`: its container."""
        self._home = home
        self._help = help
        self._lives = lives
        self._account = OneAccount(home, accounts, providers[settings.assistant.provider], settings.assistant, clock)
        self._providers = providers
        self._accounts = accounts
        self._settings = settings
        self._clock = clock
        self._say = say
        self._stop = threading.Event()
        self._stop_waiting = stop_waiting
        self._desk = Desk(help.chat, stop_waiting)
        self._knows = _Knows(self, projects)
        self._now: _Session | None = None

    def tick(self) -> bool:
        """Whether it's answering something. It never waits."""
        self._desk.work_off(0)
        self._take_in()
        if self._now is not None:
            if self._now.thread.is_alive():
                return True
            self._finish(self._now)
        self._say_that_none_is_connected()
        wait = next(iter(self._help.chat.sessions()), None)
        if wait is None or wait.not_before is not None and wait.not_before > self._clock():
            return False
        account = self._account.now()
        if isinstance(account, str):
            text = f"I can't answer this yet: {account}. Then I answer it by myself."
            for message in sorted(wait.must):
                self._help.answer(message, f"no account since {self._home.sign_ins_saved()} for", text)
            return False
        self._start(wait, account)
        return True

    def stop(self) -> None:
        """What it hasn't answered, the next start does."""
        self._stop.set()
        if self._now is not None:
            while self._now.thread.is_alive():  # its commands ask this thread
                self._desk.work_off(0.05)
            self._finish(self._now)
        self._lives.stop()

    @property
    def desk(self) -> Desk[Chat]:
        return self._desk

    @property
    def stopping(self) -> threading.Event:
        return self._stop

    def _take_in(self) -> None:
        for given, taken_out, file in _left(self._home):
            try:
                self._help.write(given, taken_out=taken_out)
            except NotAllowed as error:
                self._say(f"what you wrote in #{HELP} isn't taken: {error}")
            file.unlink()

    def _start(self, wait: SessionWait, account: Account) -> None:
        file = self._home.help / "runs" / f"{uuid.uuid4()}.jsonl"
        model = account.model
        facts = RunFacts(provider=account.provider.name, model=model.name, effort=model.effort, file=str(file))
        messages = [message.id for message in wait.messages]
        number = self._help.chat.start_session(f"help-{file.stem}", facts, ASSISTANT, messages)
        limit = self._settings.limits.answer
        run = Alone(
            self._lives,
            docs()[0].parent,
            account,
            file,
            limit,
            self._clock,
            self._stop,
            self._accounts,
            self._home.help_halted,
        )
        role = Assists(self._knows, self._desk, wait.messages, number)
        self._now = _Session(number, wait.messages, run, role)
        self._now.thread.start()

    def _finish(self, session: _Session) -> None:
        self._now, ending = None, session.ending
        assert ending is not None
        self._help.chat.end_session(session.number, _ended(session.number, ending, session.run.cost))
        if ending.how == "failed":
            self._say(f"the assistant couldn't answer: {ending.why}. {session.run.record.path} has everything")
            if not self._help.chat.sessions():  # it isn't tried again
                how = "To try it again, write something new here, or start the swarm again"
                for message in session.messages:
                    if message.author == HUMAN:
                        text = f"I couldn't answer this: {ending.why}. {how}."
                        self._help.answer(message.id, "not answered", text)

    # ---- the accounts ------------------------------------------------------------------------------------------------

    def _say_that_none_is_connected(self) -> None:
        """Also when you haven't asked anything. Once, until something else is saved."""
        try:
            if self._home.sign_ins().keys() & self._providers.keys():
                return
        except Damaged:  # which is said by whatever needs it
            return
        text = (
            "No account of a provider is connected, so nobody can work or answer yet. "
            f"{SIGN_IN_THERE}. Then it goes on by itself."
        )
        key = f"no provider since {self._home.sign_ins_saved()}"
        if self._help.tell(key, text):
            self._say(f"for you: {text}")

    def accounts(self, refused: Refusals) -> str:
        """In words, for the assistant. No sign-in is in it."""
        try:
            there = accounts(self._home, self._providers, refused)
        except Damaged as damaged:
            return damaged.on_the_website
        lines: list[str] = []
        for one in there:
            if not one.connected:
                how = f"not connected. The owner signs in under {ACCOUNTS}"
            elif (trouble := one.trouble) is not None:
                how = f"{trouble}, so everybody who works with it is halted. The owner signs in again under {ACCOUNTS}"
                if trouble.startswith("used up"):
                    how = f"{how}, or loads it up. It also goes on by itself when the limit resets"
            else:
                how = "connected"
            lines.append(f"- {one.name}: {how}")
        if not any(is_github(one.name) for one in there):
            lines.append(f"- github: not connected. It's only needed for projects on GitHub. {SIGN_IN_THERE}")
        lines += [f"- the sign-in for {where} doesn't work now: {why}" for where, why in refused.services.items()]
        return "\n".join(lines)


class _Knows:
    """Its commands run in threads of their own. Whatever is saved belongs to that of the loop."""

    def __init__(self, answering: Answering, projects: Projects):
        self._answering = answering
        self._projects = projects

    def projects(self) -> str:
        there = self._answering.desk.ask(lambda _: self._projects.list())
        lines: list[str] = []
        for one in there:
            lines.append(f"- {one.name}: {one.state.replace('_', ' ')}")
            lines += [f"  {line}" for line in (one.why or "").splitlines()]
            for repository in one.repositories:
                adopted = "adopted" if repository.adopted else "imported"
                lines.append(f"  repository {repository.name}, {adopted}: {repository.address}")
        return "\n".join(lines) or "There are no projects yet."

    def accounts(self) -> str:
        return self._answering.desk.ask(lambda _: self._answering.accounts(self._projects.refused()))

    def add(self, asked: Sequence[Asked], name: str | None, to: str | None) -> Reply:
        """The remotes are asked in the thread of the command, so nobody else waits for them."""
        ask = self._answering.desk.ask
        known, reach = ask(lambda _: self._projects.known()), self._reach()
        answer = try_out(asked, known, reach)
        if isinstance(answer, CanNot):
            return Reply(False, f"Nothing is added. {answer}")
        required = f" {found}" if (found := answer.requirements()) else ""
        try:
            if to is not None:
                called = listed(ask(lambda _: self._projects.extended(to, answer)))
                goes_on = f"{to} works on as before until the swarm knows how all is checked, and says so here"
                return Reply(True, f"{called} will be in the project {to}. {goes_on}.{required}")
            its = ask(lambda _: self._projects.added(answer, name))
        except Refusal as refusal:
            return Reply(False, f"Nothing is added. {refusal}")
        what = "The swarm finds out now how it's checked, which can take a while, and says here how that went"
        return Reply(True, f"The project {its} is added. {what}.{required}")

    def adopt(self, project: str, repository: str | None) -> Reply:
        try:
            epic = self._answering.desk.ask(lambda _: self._projects.adopt(project, repository))
        except Refusal as refusal:
            return Reply(False, f"Nothing is begun. {refusal}.")
        return Reply(True, says_adopted(epic, project))

    def _reach(self) -> Reach:
        return self._projects.reach(self._answering.stopping)
