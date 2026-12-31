"""Signing in on the website, with the same code as `swarmcafe login`. Each sign-in has a thread of its own, and its
page follows how far it is. What you sign in with, and a code that you paste, is never shown, said or logged.
"""

import queue
import re
import threading
import time
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from swarm_cafe.connectors.github_api import ADDRESS
from swarm_cafe.connectors.github_login import GitHubLogin, NewApp, NotAsked, gh_with_a_pipe
from swarm_cafe.connectors.github_token import GITHUB
from swarm_cafe.connectors.merge_requests import Refused, SignInRefused, Unreachable
from swarm_cafe.home import Damaged, Home
from swarm_cafe.projects.changing import WrongAt
from swarm_cafe.projects.commands import LIKE_THIS, disconnect, first_on_github, on_github, sign_in
from swarm_cafe.projects.looking import Looks
from swarm_cafe.projects.store import Refusal
from swarm_cafe.providers import NoLogin, Provider
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.runner.containers import Containers, ContainersFailed
from swarm_cafe.runner.desk import NobodyThere
from swarm_cafe.website.data import SignInForm, SignInShown, SignInWay

SETTINGS = "/settings/accounts"  # where it's shown
CAME_BACK = "/sign-in/github"  # where GitHub sends the browser with the code for an app
AGAIN = "Try it again"
_PATIENCE = 10.0  # seconds that all of them get to end when the swarm stops: to end their programs and containers
ANSWERS = 10.0  # seconds in which a provider usually says something about a code. It says the same only once
NO_ANSWER = "Nothing has come of this code yet. Check that you've copied all of it"
_LONGEST = 2000  # characters of a code
_LINK = re.compile(r"https?://\S+$")
_SHORTEST = 4  # characters of a part of a code. What is shorter could be any word


@dataclass
class _Going:
    name: str
    way: SignInWay
    repository: str | None
    shown: SignInShown
    stop: threading.Event = field(default_factory=threading.Event)
    codes: queue.SimpleQueue[str] = field(default_factory=queue.SimpleQueue[str])
    given: set[str] = field(default_factory=set[str])  # the codes so far, and their parts
    looks: float = 0.0  # since when the provider has the last one
    app: NewApp | None = None  # that GitHub is asked to make


class SigningIn:
    """One at a time for each account. Any thread uses it."""

    def __init__(
        self,
        home: Home,
        providers: Mapping[str, Provider],
        containers: Containers,
        looks: Looks,
        clock: Callable[[], datetime],
        say: Callable[[str], None],
        changed: Callable[[], None],
        saved: Callable[[], None],
        github: str = ADDRESS,
    ):
        """`containers`: in which a sign-in is tried. `changed`: is called whenever something else is shown. `saved`:
        when there is another account, or one less."""
        self.address = ""  # of the website, which has a port only once it has started
        self._home = home
        self._providers = providers
        self._containers = containers
        self._looks = looks
        self._clock = clock
        self._say = say
        self._changed = changed
        self._saved = saved
        self._github = github
        self._lock = threading.Lock()
        self._going: dict[str, _Going] = {}
        self._threads: dict[str, threading.Thread] = {}  # the last one of each account, which can still be ending
        self._stopped = False

    # ---- what you do ------------------------------------------------------------------------------------------------

    def begin(self, name: str, way: SignInWay, repository: str | None) -> None:
        """`way`: `claude` is that of each provider. `repository`: one on GitHub that it's for. An app needs it, since
        it belongs to an owner. Raises `Refusal`, `WrongAt` and `NobodyThere`."""
        if (way == "claude" and name not in self._providers) or (way != "claude" and name != GITHUB):
            raise Refusal(f"that isn't an account. There are only {', '.join([*self._providers, GITHUB])}")
        if way == "claude":
            repository = None
        elif repository is not None or way == "app":
            its = on_github((repository or "").strip())
            if its is None:  # never repeated, since it can be a token
                raise WrongAt("repository", f"that isn't a repository on GitHub. {LIKE_THIS}")
            repository = its
        going = _Going(name, way, repository, _begins(way, repository))
        with self._lock:
            if self._stopped:
                raise NobodyThere
            if (now := self._going.get(name)) is not None and now.shown.step not in ("works", "failed"):
                raise Refusal(f"somebody signs in for {name} already")
            self._going[name] = going
            given = (going, self._threads.get(name))
            thread = threading.Thread(target=self._run, args=given, name=f"signs in {name}", daemon=True)
            self._threads[name] = thread
            thread.start()
        self._changed()

    def code(self, name: str, code: str) -> None:
        """The one that the provider's page gave you. Raises `Refusal` and `WrongAt`."""
        code = code.strip()
        if not code or len(code) > _LONGEST or not code.isprintable() or " " in code:
            raise WrongAt("code", "that isn't a code. Copy all of it from the page, and nothing else")
        with self._lock:
            going = self._going.get(name)
            if going is None or not going.shown.takes_code:
                raise Refusal(f"nobody asks for a code for {name} now")
            going.given |= {code, *(part for part in re.split(r"\W+", code) if len(part) >= _SHORTEST)}
            going.shown = replace(going.shown, step="looks", says=None)
            going.codes.put(code)
        self._changed()

    def cancel(self, name: str) -> None:
        """You leave it, or you've read how it ended."""
        with self._lock:
            if (going := self._going.pop(name, None)) is not None:
                going.stop.set()
        self._changed()

    def sign_out(self, name: str) -> None:
        """Raises `Refusal`, and `Damaged`."""
        disconnect(self._home, name)
        self._say(f"The sign-in for {name} is removed.")
        self._saved()
        self._changed()

    def came_back(self, state: str, code: str) -> str:
        """GitHub has sent the browser with this. Gives back where the app is installed. Raises `NotAsked`, or why there
        is none."""
        with self._lock:
            apps = [going.app for going in self._going.values() if going.app is not None]
        for app in apps:
            try:
                return app.came_back(state, code)
            except NotAsked, NoLogin:
                pass
        raise NotAsked

    def shown(self) -> Mapping[str, SignInShown]:
        """How far each of them is, by the account."""
        with self._lock:
            return {name: going.shown for name, going in self._going.items()}

    def stop(self) -> None:
        """Ends all of them, and none begins any more. Returns within 10 seconds: they need that to end their programs
        and containers. One that still builds the image doesn't notice it, and takes all of that time."""
        with self._lock:
            self._stopped = True
            for going in self._going.values():
                going.stop.set()
            threads = list(self._threads.values())
        end = time.monotonic() + _PATIENCE
        for thread in threads:
            thread.join(max(0.0, end - time.monotonic()))

    # ---- in a thread of its own --------------------------------------------------------------------------------------

    def _run(self, going: _Going, before: threading.Thread | None) -> None:
        if before is not None:
            before.join()  # it was cancelled, or has ended
        if going.stop.is_set():
            return
        try:
            but = self._with_provider(going) if going.way == "claude" else self._with_github(going)
        except NoLogin as refused:
            self._ends(going, step="failed", wrong=refused.on_the_website)
        except (
            *(Refusal, Damaged, ContainersFailed, GitFailed, OSError),
            *(Refused, SignInRefused, Unreachable),
        ) as refused:
            self._ends(going, step="failed", wrong=_wrong(refused))
        except Exception as error:  # its text could have the sign-in in it
            wrong = f"There is a bug in the swarm: it ended with {type(error).__name__}. {AGAIN}"
            self._ends(going, step="failed", wrong=wrong)
        else:
            self._say(f"The sign-in for {going.name} works, and it's saved.")
            self._saved()
            self._ends(going, step="works", says=but)

    def _ends(self, going: _Going, *, step: str, says: str | None = None, wrong: str | None = None) -> None:
        """What a program says last can have your code in it too."""
        how = {
            "step": step,
            "says": says and _without(says, going.given),
            "wrong": wrong and _without(wrong, going.given),
        }
        its = _begins(going.way, going.repository)
        self._shows(going, **{one: getattr(its, one) for one in ("link", "code", "takes_code", "form")} | how)

    def _shows(self, going: _Going, **now: Any) -> None:
        with self._lock:
            if self._going.get(going.name) is not going:
                return  # you've left it
            going.shown = replace(going.shown, **now)
        self._changed()

    def _with_provider(self, going: _Going) -> str | None:
        """Why the account takes no work for now, if it doesn't."""
        provider = self._providers[going.name]

        def show(text: str) -> None:
            if link := _LINK.search(text):
                self._shows(going, step="agrees", link=link[0])
            elif going.given:  # it's about the code
                self._shows(going, step="agrees", says=_without(text, going.given))
            else:
                self._shows(going, step="agrees")

        def ask(question: str) -> str:
            if not going.shown.takes_code:
                self._shows(going, takes_code=True)
            try:
                code = going.codes.get_nowait()
                going.looks = time.monotonic()
                return code
            except queue.Empty:
                if going.looks and going.shown.step == "looks" and time.monotonic() - going.looks > ANSWERS:
                    self._shows(going, step="agrees", says=NO_ANSWER)
                return ""

        def ready() -> None:
            try:
                provider.ready_to_login()
            except NoLogin as refused:
                raise Refusal(refused.on_the_website) from None

        def how() -> str:
            try:
                return provider.login(show, ask, going.stop)
            except NoLogin as refused:
                raise Refusal(refused.on_the_website) from None

        def tries(_: str) -> None:
            self._shows(going, step="tries", link=None, takes_code=False, says=None)

        there = (self._home, provider, self._containers, self._looks, tries, self._clock)
        trouble = sign_in(*there, ready, how, AGAIN, going.stop)
        return None if trouble is None else f"For now, {going.name} takes no more work: {trouble}"

    def _with_github(self, going: _Going) -> str | None:
        """What else there is to know."""
        self._home.sign_ins()  # a damaged file is refused before anything is asked
        guide = _OnThePage(self, going)
        login = GitHubLogin(self._home, guide, self._clock, self._github, going.stop)
        if going.way == "app":
            assert going.repository is not None
            login.as_app(going.repository)
            return None

        def enters(code: str, link: str) -> None:
            self._shows(going, step="enters", code=code, link=link)

        def gh() -> str | None:
            wrong = gh_with_a_pipe(enters, going.stop)()
            self._shows(going, step="tries", code=None, link=None)
            return wrong

        login.as_account(gh, going.repository or first_on_github(self._home, self._looks))
        return guide.said

    def shows_app(self, going: _Going, app: NewApp | None) -> None:
        with self._lock:
            going.app = app
        if app is not None:
            form = app.form(f"{self.address}{CAME_BACK}", f"{self.address}{SETTINGS}")
            self._shows(going, step="makes", form=SignInForm(form.action, form.manifest))

    def shows_install(self, going: _Going, link: str, why: str | None) -> None:
        self._shows(going, step="installs", link=link, form=None, says=why)


class _OnThePage:
    """The `Guide` of the website."""

    again = AGAIN
    signs_in_anew = True

    def __init__(self, signing_in: SigningIn, going: _Going):
        self._signing_in = signing_in
        self._going = going
        self.said: str | None = None  # last

    def say(self, text: str) -> None:
        self.said = text

    def wrong(self, error: Exception) -> str:
        return _wrong(error)

    @contextmanager
    def make(self, app: NewApp) -> Generator[threading.Event]:
        self._signing_in.shows_app(self._going, app)
        try:
            yield threading.Event()  # the browser comes back to the page itself, which says nothing
        finally:
            self._signing_in.shows_app(self._going, None)

    def install(self, repository: str, link: str, why: str | None) -> None:
        self._signing_in.shows_install(self._going, link, why)


def _begins(way: SignInWay, repository: str | None) -> SignInShown:
    return SignInShown(
        way, "prepares", link=None, code=None, takes_code=False, form=None, says=None, wrong=None, repository=repository
    )


def _wrong(error: Exception) -> str:
    """Without a command for a terminal."""
    return error.on_the_website if isinstance(error, SignInRefused | Damaged) else str(error)


def _without(text: str, codes: set[str]) -> str:
    """The longest first, as the others are parts of them."""
    for code in sorted(codes, key=len, reverse=True):
        text = text.replace(code, "…")
    return text
