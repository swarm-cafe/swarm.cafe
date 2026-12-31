"""`swarmcafe`: signing in, checking what is ready, serving and removing a namespace."""

import argparse
import getpass
import os
import platform
import queue
import select
import signal
import sys
import threading
from collections.abc import Callable, Generator, Iterable, Mapping
from contextlib import ExitStack, closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn, TextIO, override

from swarm_cafe.connectors.github_api import ADDRESS
from swarm_cafe.connectors.github_login import AtTheTerminal, GitHubLogin, gh_at_the_terminal
from swarm_cafe.connectors.merge_requests import Refused, SignInRefused, Unreachable
from swarm_cafe.home import BadName, Damaged, Home
from swarm_cafe.projects.commands import (
    LIKE_THIS,
    Yours,
    first_on_github,
    on_github,
    sign_in,
    sign_out,
)
from swarm_cafe.projects.looking import Look, Looks
from swarm_cafe.projects.projects import Projects
from swarm_cafe.projects.settings import shared_of
from swarm_cafe.projects.store import Refusal, shared_store
from swarm_cafe.projects.takeover import is_from_before, take_over
from swarm_cafe.providers import REAL, NoLogin, Provider
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.runner.containers import Containers, ContainersFailed
from swarm_cafe.runner.docker import Docker
from swarm_cafe.runner.machine import machine_of
from swarm_cafe.store.db import StoreInUse, take_lock
from swarm_cafe.store.versions import CHAIN, Chain
from swarm_cafe.website.changes import Changes
from swarm_cafe.website.files import files
from swarm_cafe.website.server import Website
from swarm_cafe.website.signing_in import SigningIn

MISUSED = 2  # that of one that was called in a wrong way
STOPPED = 130  # the exit code of a program that Ctrl-C ended


def main(arguments: list[str] | None = None) -> int:
    return run(
        sys.argv[1:] if arguments is None else arguments,
        root=Path.home() / ".swarmcafe",
        containers=lambda namespace, project: Docker(namespace, project, (os.getuid(), os.getgid())),
        providers=REAL,
        clock=lambda: datetime.now(UTC),
        out=sys.stdout,
        err=sys.stderr,
        stdin=sys.stdin,
    )


def run(
    arguments: list[str],
    *,
    root: Path,
    containers: Callable[[str, str | None], Containers],
    providers: Mapping[str, Provider],
    clock: Callable[[], datetime],
    out: TextIO,
    err: TextIO,
    stdin: TextIO,
    only_coders: bool = False,
    chain: Chain = CHAIN,
    github: str = ADDRESS,
) -> int:
    """The exit code. It has to be called in the main thread, which is the one that gets Ctrl-C.

    `containers`: those of a project of a namespace. Without a project, they belong to none.

    With `only_coders`, `check` asks for nobody else and for no command for the whole suite.
    `github`: where GitHub is asked.
    """
    try:
        given = _parsed(arguments)
        home = Home(root, given.namespace)
        command = _Command(home, containers, providers, clock, out, stdin, only_coders, chain, github)
        match given.command:
            case "login":
                return command.login(given.provider, given.repository)
            case "logout":
                return command.logout(given.provider, given.repository)
            case "check":
                return command.check()
            case "serve":
                return command.serve()
            case _:
                return command.remove()
    except _Misused as refused:
        print(refused, file=err, flush=True)
        return MISUSED
    except (
        *(Refusal, BadName, Damaged, ContainersFailed, GitFailed, OSError),
        *(Unreachable, SignInRefused, Refused),
    ) as refused:
        what = f"Docker: {refused}" if isinstance(refused, ContainersFailed) else str(refused)
        print(what, file=err, flush=True)
        return 1
    except KeyboardInterrupt:
        return STOPPED


class _Misused(Exception):
    """There is no such command, or it doesn't take that."""


class _Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> NoReturn:
        # most messages repeat what was typed, and that can be a token. These two never do
        missing = message.startswith("the following arguments are required")
        if not missing and not message.endswith("expected one argument"):
            message = "there is no such command or option"
        self.refuse(message)

    def refuse(self, what: str) -> NoReturn:
        raise _Misused(f"{what}\n{self.format_usage().strip()}")


def _parsed(arguments: list[str]) -> argparse.Namespace:
    parser = _parser()
    given, others = parser.parse_known_args(arguments)
    if others:  # never repeated, since one can be a token
        token = " It never takes a token there, so leave that out." if given.command == "login" else ""
        parser.refuse(f"that's more than `{given.command}` takes.{token}")
    return given


def _parser() -> _Parser:
    every = _Parser(add_help=False)
    every.add_argument("--namespace", default="default", help="which swarm it's about, `default` without it")
    parser = _Parser(prog="swarmcafe", description="A team of agents that builds your tickets")
    commands = parser.add_subparsers(dest="command", required=True)
    login = commands.add_parser(
        "login",
        parents=[every],
        help="sign in to a provider or to GitHub",
        description="Signs in to a provider, checks that it works, and remembers it. At a terminal it does the whole "
        "sign-in with you. Otherwise it reads a token from standard input, but not for GitHub.",
    )
    login.add_argument("provider", help="such as claude, or github")
    about = "only for github: a repository of the owner that the sign-in is for, as owner/name or its address"
    login.add_argument("repository", nargs="?", help=about)
    logout = commands.add_parser("logout", parents=[every], help="remove the sign-in for a provider or for GitHub")
    logout.add_argument("provider", help="such as claude, or github")
    logout.add_argument("repository", nargs="?", help=f"{about}. Without it, all sign-ins for github go")
    commands.add_parser("check", parents=[every], help="say whether the settings and sign-ins are ready")
    commands.add_parser("serve", parents=[every], help="start the swarm")
    commands.add_parser("remove", parents=[every], help="remove a namespace and everything in it")
    return parser


class _Command:
    def __init__(
        self,
        home: Home,
        containers: Callable[[str, str | None], Containers],
        providers: Mapping[str, Provider],
        clock: Callable[[], datetime],
        out: TextIO,
        stdin: TextIO,
        only_coders: bool,
        chain: Chain,
        github: str,
    ):
        self._home = home
        self._containers = containers
        self._providers = providers
        self._clock = clock
        self._out = out
        self._stdin = stdin
        self._chain = chain
        self._github = github
        self._saying = threading.Lock()
        self._looks = Looks(home, providers, clock, self._say, github, only_coders)
        self._yours = Yours(home, self._looks)

    def _say(self, text: str) -> None:
        """One line, from any thread."""
        with self._saying:
            self._out.write(" ".join(text.splitlines()) + "\n")
            self._out.flush()

    # ---- login ------------------------------------------------------------------------------------------------------

    def login(self, name: str, repository: str | None) -> int:
        if name == "github":
            return self._login_github(repository)
        provider = self._providers.get(name)
        if provider is None:
            # the word isn't repeated, since it can be the token
            there = ", ".join([*self._providers, "github"])
            raise Refusal(f"there is no such provider, only {there}. Give only its name, and never a token")
        if repository is not None:  # never repeated, since it can be the token
            raise Refusal(f"only github takes more than its name, and never a token. {self._how(name)}")
        self._create()
        containers = self._containers(self._home.namespace, None)
        given: str | None = None

        def ready() -> None:
            nonlocal given
            if self._stdin.isatty():
                provider.ready_to_login()
            else:
                given = self._given(name)

        def how() -> str:
            return self._at_the_terminal(provider) if given is None else given

        there = (self._home, provider, containers, self._looks, self._say, self._clock)
        trouble = sign_in(*there, ready, how, self._how(name))
        but = "" if trouble is None else f" For now, {name} takes no more work: {trouble}"
        self._say(f"The sign-in for {name} works, and it's saved.{but}")
        return 0

    def logout(self, name: str, given: str | None) -> int:
        self._has_to_exist()
        self._has_to_be_taken_over()
        if name not in (*self._providers, "github") or given is not None and name != "github":
            there = ", ".join([*self._providers, "github"])  # nothing is repeated, since it can be a token
            raise Refusal(f"that isn't an account. Give only its name: {there}. After github, a repository can follow")
        repository = None if given is None else self._on_github(given)
        for gone in sign_out(self._home, name, None if repository is None else repository.split("/")[0]):
            self._say(f"The sign-in for {gone} is removed. Who works with it now finishes that, and nobody starts.")
        return 0

    def _on_github(self, given: str) -> str:
        repository = on_github(given)
        if repository is None:  # never repeated, since it can be a token
            raise Refusal(f"that isn't a repository on GitHub. {LIKE_THIS}")
        return repository

    def _login_github(self, given: str | None) -> int:
        """`given`: a repository, and whoever it belongs to is the one that an app is for."""
        self._create()
        repository = None if given is None else self._on_github(given)
        if not self._stdin.isatty():
            raise Refusal(f"signing in to GitHub takes your answers. {self._how('github')}")
        self._home.sign_ins()  # a damaged file is refused before anything is asked
        repository = repository or first_on_github(self._home, self._looks)
        guide = AtTheTerminal(self._say, f"swarmcafe login github{self._home.option}")
        there = GitHubLogin(self._home, guide, self._clock, self._github)
        try:
            if self._as_app():
                there.as_app(repository or self._ask_for_a_repository())
            else:
                there.as_account(gh_at_the_terminal(self._stdin, self._say), repository)
        except NoLogin as refused:
            raise Refusal(str(refused)) from None
        self._say("The sign-in for github works, and it's saved.")
        return 0

    def _ask_for_a_repository(self) -> str:
        self._say(f"An app belongs to the owner of repositories. Which one is it for? {LIKE_THIS}")
        while line := self._stdin.readline():
            text = line.strip()
            if repository := on_github(text):
                return repository
            if text:
                self._say(f"That isn't a repository on GitHub. {LIKE_THIS}")
        raise Refusal(f"nobody named a repository. {self._how('github')}")

    def _as_app(self) -> bool:
        """Else with your own account."""
        self._say("How is the swarm to sign in to GitHub?")
        self._say("  1  as an app of its own, for the repositories that you choose. You can approve its pull requests")
        self._say("  2  with your own account, through GitHub's command `gh`. It covers all that you can reach")
        while True:
            self._say("Type 1 or 2 and press Enter. Without a number, it's 1.")
            line = self._stdin.readline()
            if not line:
                raise Refusal(f"nobody chose a way. {self._how('github')}")
            match line.strip().lower():
                case "" | "1" | "app":
                    return True
                case "2" | "account":
                    return False
                case _:
                    pass

    def _at_the_terminal(self, provider: Provider) -> str:
        asked = False

        def ask(question: str) -> str:
            nonlocal asked
            if not asked:
                self._say(question)
                asked = True
            return self._stdin.readline() if select.select([self._stdin], [], [], 0)[0] else ""

        try:
            return provider.login(self._say, ask, threading.Event())
        except NoLogin as refused:
            raise Refusal(str(refused)) from None

    def _given(self, name: str) -> str:
        secret = "".join(self._stdin.read().split())  # a long one can come in several lines
        if not secret:
            raise Refusal(f"there was no token on standard input. {self._how(name)}")
        if not (secret.isascii() and secret.isprintable()):
            raise Refusal(f"that isn't a token, it has characters that none can have. {self._how(name)}")
        return secret

    def _how(self, name: str) -> str:
        again = f"Run `swarmcafe login {name}{self._home.option}` at a terminal"
        if name == "github":
            return again
        return f"{again}, or give it a token on standard input"

    # ---- check ------------------------------------------------------------------------------------------------------

    def check(self) -> int:
        """Without a project or an account the swarm can start, so that is no failure."""
        self._create()
        home, closed = self._home, self._closed_projects()
        there = [project for project in home.projects() if project.name not in closed]
        ready = self._show_looks(self._looks.shared(self._containers(home.namespace, None)))
        for project in there:
            if len(there) > 1:
                self._say(f"The project {project.name}:")
            ready &= self._show_looks(self._looks.project(project, self._containers(home.namespace, project.name)))
        if closed:
            self._say(f"Archived or being deleted, so not looked at: {', '.join(sorted(closed))}")
        elif not there:
            self._say(self._no_project())
        return 0 if ready else 1

    def _closed_projects(self) -> set[str]:
        """Those that are archived or being deleted. They need nothing to be ready. Without a database that this version
        can read, nobody knows of any."""
        try:
            return {name for name, known in self._yours.saved().items() if known.state in ("archived", "deleting")}
        except Refusal:
            return set()

    def _show_looks(self, looks: Iterable[Look]) -> bool:
        """Whether all of them are ready."""
        ready = True
        for look in looks:
            ready = ready and (not look.problems or look.can_wait)
            for problem in look.problems:
                self._out.write(problem + "\n")
            if not look.problems:
                self._say(f"{look.about}: ready{look.ready and f', {look.ready}'}")
            for hint in look.hints:
                self._say(hint)
        return ready

    # ---- serve ------------------------------------------------------------------------------------------------------

    def serve(self) -> int:
        home, site = self._home, files()
        if not is_from_before(home):
            self._create()
        with self._in_use():
            lock = take_lock(home.shared_database, _holder("serve"))
        with lock:  # from before anything else is done until nothing of the swarm is left
            containers = self._containers(home.namespace, None)
            try:
                take_over(home, self._clock(), _holder("serve"), self._say, chain=self._chain)
                if problems := [problem for look in self._looks.shared(containers) for problem in look.problems]:
                    raise Refusal("\n".join(problems))
                changes, chain = Changes(), self._chain
                store = shared_store(home, lock, self._clock, self._say, on_commit=changes.changed)
                with closing(store) as shared:
                    there = (shared, self._containers, self._providers, self._clock, self._say, self._looks)
                    projects = Projects(home, *there, holder=_holder("serve"), chain=chain, changed=changes.changed)
                    port = shared_of(home, self._providers).port
                    given = (home, projects.asks, changes, port, site, self._clock)
                    asks = (self._providers, containers, self._looks, self._clock, self._say)
                    signing_in = SigningIn(home, *asks, changes.changed, projects.wake, self._github)
                    website = Website(*given, chain=chain, in_use=projects.in_use, signing_in=signing_in)
                    try:
                        website.start()
                        self._say_where(website.server_address[1])
                        projects.recover()
                        with ctrl_c(self._say, projects.wake) as stop:
                            self._say(f"The swarm {home.namespace} starts. Ctrl-C stops it.")
                            projects.run(stop, website.stop)
                    finally:
                        website.stop()
                        projects.stop()
            except KeyboardInterrupt:
                pass  # during the start, when no work runs yet
            finally:
                try:
                    containers.clean()  # a start that fails also leaves nothing of a swarm that was killed before
                except ContainersFailed:
                    pass  # the next start does it
        self._say("Stopped. The next start goes on from here.")
        return 0

    def _say_where(self, port: int) -> None:
        """How you open the website, also from the machine that you're connected from."""
        self._say(f"The website is at http://localhost:{port}")
        if os.environ.get("SSH_CONNECTION"):
            tunnel = f"ssh -N -L {port}:localhost:{port} {getpass.getuser()}@{platform.node()}"
            self._say(f"From your own machine: {tunnel}, then open the same address there")

    # ---- remove -----------------------------------------------------------------------------------------------------

    def remove(self) -> int:
        home = self._home
        self._has_to_exist()
        databases = [home.shared_database, *(project.database for project in home.projects())]
        if is_from_before(home):
            databases.append(home.folder / "swarm.db")
        with ExitStack() as locks:
            for database in databases:
                with self._in_use():
                    locks.enter_context(take_lock(database, _holder("remove")))
            containers = self._containers(home.namespace, None)
            gone = containers.clean()
            jobs = machine_of(home, {}).clean()
            images = containers.remove_images()
            home.remove()
        self._say(f"Removed the namespace {home.namespace}:")
        for what, names in (("containers and networks", gone), ("processes", jobs), ("images", images)):
            if names:
                self._say(f"  {what}: {', '.join(names)}")
        self._say(
            f"  {home.folder}: its settings, sign-ins, tickets, the copies of its database from before updates, "
            "records of all runs, package folders, "
            "and its copy of the project with all branches and worktrees"
        )
        return 0

    # ---- what several of them need ----------------------------------------------------------------------------------

    def _create(self) -> None:
        self._has_to_be_taken_over()
        if self._home.create():
            self._say(f"The namespace {self._home.namespace} is new. Its settings are in {self._home.settings}")

    def _has_to_exist(self) -> None:
        home = self._home
        if not home.folder.exists():
            there = sorted(path.name for path in _folders(home.root) if path not in (home.slots, home.holders))
            others = f"There is {', '.join(there)}" if there else "There are none at all"
            raise Refusal(f"there is no namespace {home.namespace}. {others}")

    def _has_to_be_taken_over(self) -> None:
        """Else nothing can be read in it, and nothing new may get there."""
        if is_from_before(self._home):
            raise Refusal(
                f"the namespace {self._home.namespace} is from before there could be several projects. "
                f"Run `swarmcafe serve{self._home.option}` first, which brings it up to date"
            )

    def _no_project(self) -> str:
        serve = f"swarmcafe serve{self._home.option}"
        return f'project: there is none. Add one on the website, which "{serve}" starts'

    @contextmanager
    def _in_use(self) -> Generator[None]:
        try:
            yield
        except StoreInUse as used:
            who = used.holder or "another process"
            raise Refusal(
                f"the namespace {self._home.namespace} is in use by {who}. Stop that with Ctrl-C first"
            ) from None


def _holder(command: str) -> str:
    return f"`swarmcafe {command}`, process {os.getpid()} on {platform.node()}, started in {os.getcwd()}"


def _folders(root: Path) -> list[Path]:
    return [path for path in root.iterdir() if path.is_dir()] if root.exists() else []


@contextmanager
def ctrl_c(say: Callable[[str], None], wake: Callable[[], None] = lambda: None) -> Generator[threading.Event]:
    """It's set by the first Ctrl-C, and then `wake` is called. The second one ends this process at once."""
    stop = threading.Event()
    # A handler interrupts the main thread anywhere, also while that has a lock. So it takes none itself
    pressed: queue.SimpleQueue[bool] = queue.SimpleQueue()
    times: list[int] = []

    def handle(number: int, _: object) -> None:
        if times:
            os._exit(STOPPED)
        times.append(number)
        pressed.put(True)

    def wait() -> None:
        if pressed.get():
            say("Stopping, and saving what isn't finished. Another Ctrl-C stops at once.")
            stop.set()
            wake()

    waiting = threading.Thread(target=wait, daemon=True)
    waiting.start()
    before = signal.signal(signal.SIGINT, handle)
    try:
        yield stop
    finally:
        signal.signal(signal.SIGINT, before)
        pressed.put(False)
        waiting.join()
