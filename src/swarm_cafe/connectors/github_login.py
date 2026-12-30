"""Signs in to GitHub, as an app that is made for the swarm, or with your own account.

GitHub makes an app from a manifest, which a browser has to send it. So there is a page on this machine that does it:
one of its own for a terminal, or the website's. GitHub then sends the browser back there with a code, and the app's key
is what the code is exchanged for.
"""

import getpass
import html
import json
import os
import queue
import re
import secrets
import select
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Protocol, Self, TextIO
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from swarm_cafe.connectors.github_api import ADDRESS, AccountApi, Anybody, Api, AppApi, Denied
from swarm_cafe.connectors.github_token import (
    ADD_THE_RIGHT,
    GITHUB,
    INSTALL_GH,
    SINCE,
    LacksRights,
    Tokens,
    install_link,
    is_github,
    name_for,
    of_account,
    run_gh,
    wrong_with_account,
)
from swarm_cafe.connectors.merge_requests import Refused, SignInRefused, Unreachable
from swarm_cafe.home import Damaged, Home
from swarm_cafe.providers import NoLogin

LIMIT = 600.0  # seconds that signing in may take
GH_LIMIT = 900.0  # and that `gh` may wait for you, when it has no terminal
_LOOKS = 0.1  # seconds between two looks whether it's cancelled
_PATIENCE = 3.0  # seconds that `gh` gets to end
_BETWEEN = 3.0  # seconds between two looks whether the app is installed
_RETURNS = 10.0  # seconds that the browser gets to come back once the app is installed, so it doesn't find nobody
_WEB = "https://github.com"
_RIGHTS = dict.fromkeys(("contents", "pull_requests", "workflows", "actions"), "write") | dict.fromkeys(
    ("checks", "statuses", "metadata", "administration"), "read"
)


_GH_LOGIN = ["gh", "auth", "login", "--hostname", "github.com"]
# without the right for workflows, no branch that changes a file of the project's CI can be pushed
_GH_RIGHTS = ["--web", "--scopes", "workflow"]
_AT_GITHUB = re.compile(r"\b[A-Z0-9]{4}-[A-Z0-9]{4}\b")  # the code that you enter there
_DEVICE = re.compile(r"https://github\.com/\S+")
_COMMAND = re.compile(r"\bgh [a-z]")
_MAYBE_SECRET = re.compile(r"\S{20,}")


class NotAsked(Exception):
    """Nobody waits for this code of GitHub: its `state` is wrong, or was used already."""


@dataclass(frozen=True)
class AppForm:
    """What the browser sends to GitHub, which then asks you whether it makes the app."""

    action: str
    manifest: str  # the one field


class NewApp:
    """One that GitHub is asked to make, whichever server has the page for it."""

    def __init__(self, repository: str, organization: bool, make: Callable[[str], str]):
        """`make` exchanges GitHub's code for the app, and gives its name in addresses."""
        self.repository = repository
        self._organization = organization
        self._make = make
        self._state = secrets.token_urlsafe(24)
        self._made: queue.Queue[str | Exception] = queue.Queue()
        self._lock = threading.Lock()
        self._used = False

    def form(self, created: str, installed: str) -> AppForm:
        """`created`: the address to which GitHub sends the browser with the code. `installed`: and at the end."""
        where = f"/organizations/{quote(self.repository.split('/')[0])}" if self._organization else ""
        manifest = {
            "name": f"swarm-cafe-{secrets.token_hex(4)}",  # names are unique on all of GitHub
            "url": f"{_WEB}/{self.repository}",
            "public": False,
            "redirect_url": created,
            "setup_url": installed,
            "setup_on_update": True,
            "default_permissions": _RIGHTS,
        }
        return AppForm(f"{_WEB}{where}/settings/apps/new?{urlencode({'state': self._state})}", json.dumps(manifest))

    def came_back(self, state: str, code: str) -> str:
        """Where the app is installed. Once for each state. Raises `NotAsked`, or why GitHub didn't give the key."""
        with self._lock:
            right = secrets.compare_digest(state.encode(errors="replace"), self._state.encode())
            if not right or not code or self._used:
                raise NotAsked
            self._used = True
        try:
            slug = self._make(code)
        except (Refused, Unreachable, SignInRefused, Damaged, OSError) as error:
            self._made.put(error)
            raise
        self._made.put(slug)
        return install_link(slug)

    def made(self, seconds: float) -> str | Exception | None:
        """The app's name in addresses, or why there is none. None: not in this time."""
        try:
            return self._made.get(timeout=seconds)
        except queue.Empty:
            return None


class Guide(Protocol):
    """Leads whoever signs in through it, at a terminal or on the website."""

    @property
    def again(self) -> str:
        """What to do after a failure, as a sentence that something can be added to."""
        ...

    @property
    def signs_in_anew(self) -> bool:
        """Whether `gh` does, once, when it lacks a right or GitHub refuses its token. Otherwise you get the command."""
        ...

    def wrong(self, error: Exception, /) -> str:
        """What it says there."""
        ...

    def say(self, text: str, /) -> None: ...

    def make(self, app: NewApp) -> AbstractContextManager[threading.Event]:
        """The page with the form, as long as this lasts. The event: the browser came back from installing the app."""
        ...

    def install(self, repository: str, link: str, why: str | None) -> None:
        """You have to install the app there. `why`: it was made before, and this is what is wrong with it."""
        ...


class AtTheTerminal:
    signs_in_anew = False

    def __init__(self, show: Callable[[str], None], command: str):
        """`command`: the one that signs in."""
        self.again = f"Run `{command}` again"
        self.say = show

    def wrong(self, error: Exception) -> str:
        return str(error)

    @contextmanager
    def make(self, app: NewApp) -> Generator[threading.Event]:
        with _Page(app) as page:
            self._how_to_get_there(page.port)
            self.say(f"Open this page in your browser: {page.url}/")
            yield page.back
            page.back.wait(_RETURNS)

    def install(self, repository: str, link: str, why: str | None) -> None:
        if why is None:
            self.say(f"Install the app for {repository} there, if GitHub doesn't ask you: {link}")
        else:
            self.say(f"It doesn't work yet: {why}")
            self.say("Once that's done, this goes on by itself.")

    def _how_to_get_there(self, port: int) -> None:
        """Over SSH, the browser is on another computer, where `localhost` is that one."""
        given = os.environ.get("SSH_CONNECTION", "").split()
        if len(given) != 4:
            return
        host, at = given[2:]
        other = "" if at == "22" else f" -p {at}"
        self.say("You're here over SSH. So run this on your own computer first, and leave it open:")
        self.say(f"  ssh -L {port}:localhost:{port}{other} {getpass.getuser()}@{host}")


class GitHubLogin:
    """Both ways save the sign-in, and raise `NoLogin` with what's wrong and what to do."""

    def __init__(
        self,
        home: Home,
        guide: Guide,
        clock: Callable[[], datetime],
        address: str = ADDRESS,
        stop: threading.Event | None = None,
    ):
        """`stop`: nobody wants it any more. Then it ends soon with `NoLogin`, and saves no
        sign-in, but for an app that GitHub is just giving the key of."""
        self._home = home
        self._guide = guide
        self._address = address
        self._command = f"swarmcafe login github{home.option}"
        self._clock = clock
        self._stop = stop or threading.Event()

    # ---- as an app --------------------------------------------------------------------------------------------------

    def as_app(self, repository: str) -> None:
        """`repository`: one that it's for. The app then belongs to the owner, who can install it for more of them."""
        until, owner, guide = time.monotonic() + LIMIT, repository.split("/")[0], self._guide
        tokens = Tokens(self._home, owner, run_gh, self._clock, self._address)

        def works() -> None:
            tokens.for_repository(repository)
            since = {SINCE: self._clock().isoformat()}  # only now nothing is wrong with it any more
            self._is_there(self._home.change_sign_in(name_for(owner), lambda its: json.dumps(json.loads(its) | since)))

        try:
            slug = self._made_before(owner)
            if slug is not None:
                guide.say(f"The app {slug} is there from an earlier sign-in, so it's used again.")
                try:
                    works()
                    return
                except SignInRefused as refused:
                    guide.install(repository, install_link(slug), guide.wrong(refused))
                self._wait_until_installed(works, until, threading.Event())
                return
            organization = Anybody(self._address).is_organization(owner)
        except Unreachable as away:
            raise NoLogin(f"{away}. {guide.again} later") from None
        except Denied:
            raise NoLogin(f"nobody is named {owner} on GitHub. Check the address of the repository") from None
        app = NewApp(repository, organization, lambda code: self._make(owner, code))
        with guide.make(app) as back:
            guide.install(repository, install_link(self._made(app, until)), None)
            self._wait_until_installed(works, until, back)

    def _made(self, app: NewApp, until: float) -> str:
        while (left := until - time.monotonic()) > 0:
            self._goes_on()
            made = app.made(min(_LOOKS, left))
            if isinstance(made, Exception):
                what = "couldn't be saved" if isinstance(made, Damaged) else "didn't arrive"
                raise NoLogin(f"the app's key {what}: {self._guide.wrong(made)}\n{self._guide.again}")
            if made is not None:
                return made
        raise NoLogin(f"nobody made the app within {LIMIT / 60:.0f} minutes. {self._guide.again}")

    def _goes_on(self) -> None:
        if self._stop.is_set():
            raise NoLogin("it was cancelled")

    def _is_there(self, still: bool) -> None:
        """Whoever disconnects an app doesn't want it, also when it's just being tried."""
        if not still:
            raise NoLogin(f"the app was disconnected while it was tried. {self._guide.again}")

    def _made_before(self, owner: str) -> str | None:
        """It's the last sign-in then, so it's the one that is tried. A private app can only be installed by its owner.
        And one that was deleted is of no use."""
        own = name_for(owner)
        for name in (own, GITHUB):  # the other one is from when there was only one app
            saved = self._home.sign_in(name) or "{}"
            try:
                secret = json.loads(saved)
                slug = secret["slug"]
                its = AppApi(secret["client_id"], secret["pem"], self._address).owner()
            except ValueError, KeyError, TypeError, Denied, SignInRefused:
                continue
            if its.lower() == owner.lower():
                if name == own:
                    still = self._home.change_sign_in(own, lambda now: now)
                else:
                    still = self._home.copy_sign_in(name, saved, own)
                self._is_there(still)
                return slug
        return None

    def _make(self, owner: str, code: str) -> str:
        """Saves it at once, since GitHub gives the key only once. So also when you cancel while GitHub answers, and the
        next sign-in takes this app."""
        self._goes_on()
        made = Anybody(self._address).app_from(code)
        self._save(owner, {"way": "app"} | {name: made[name] for name in ("id", "slug", "client_id", "pem")})
        return made["slug"]

    def _keep_the_first_app(self) -> None:
        """From when there was only one sign-in. Your own account is saved in its place, and its key would be gone."""
        try:
            saved = self._home.sign_in(GITHUB) or "{}"
            secret = json.loads(saved)
            if secret["way"] != "app":
                return
        except ValueError, KeyError, TypeError:
            return
        try:
            owner = AppApi(secret["client_id"], secret["pem"], self._address).owner()
        except KeyError, TypeError, Denied, SignInRefused, Unreachable:
            owner = f"#{secret.get('id')}"  # no owner's name can have that in it
        self._home.copy_sign_in(GITHUB, saved, name_for(owner))

    def _save(self, owner: str, secret: dict[str, Any]) -> None:
        self._home.save_sign_in(name_for(owner), json.dumps(secret))

    def _wait_until_installed(self, works: Callable[[], None], until: float, back: threading.Event) -> None:
        """`back`: the browser came back from GitHub, so it should be."""
        while True:
            self._goes_on()
            came_back = back.is_set()
            try:
                works()
                return
            except (SignInRefused, Unreachable) as error:  # GitHub may not know a new app everywhere yet
                wrong = self._guide.wrong(error)
            if came_back:
                back.clear()
                self._guide.say(f"That isn't all yet: {wrong}")
            if time.monotonic() >= until:
                raise NoLogin(f"{wrong}\n{self._then}. It takes the same app")
            next = time.monotonic() + _BETWEEN
            while not self._stop.is_set() and (left := next - time.monotonic()) > 0:
                if back.wait(min(_LOOKS, left)):
                    break

    @property
    def _then(self) -> str:
        again = self._guide.again
        return f"Then {again[0].lower()}{again[1:]}"

    # ---- with your own account --------------------------------------------------------------------------------------

    def as_account(self, login: Callable[[], str | None], repository: str | None) -> None:
        """`login`: how `gh` signs in, `gh_at_the_terminal` or `gh_with_a_pipe`. It gives back why it didn't.
        `repository`: one that it has to be able to write to. It covers every other one that it can reach too."""
        if shutil.which("gh") is None:
            raise NoLogin(f"{INSTALL_GH}. {self._then}, or sign in as an app")
        self._guide.say("The pull requests will be your own, so you can't approve them on GitHub yourself.")
        try:
            of_account(run_gh, self._command)
            is_new = False
        except SignInRefused:
            self._gh_signs_in(login)
            is_new = True
        wrong = self._wrong_with_account(repository)
        if self._guide.signs_in_anew and not is_new and wrong is not None and _is_of_gh(wrong):
            self._gh_signs_in(login)  # which gives a new token, and asks for the right
            wrong = self._wrong_with_account(repository)
        if wrong is not None:
            raise self._cannot_be_used(wrong)
        self._goes_on()
        self._keep_the_first_app()
        self._home.save_sign_in(GITHUB, json.dumps({"way": "account", SINCE: self._clock().isoformat()}))
        if apps := sorted(
            name.partition(":")[2] for name in self._home.sign_ins() if name != GITHUB and is_github(name)
        ):
            self._guide.say(f"It's used from now on also where an app was: for {', '.join(apps)}. The apps stay saved.")

    def _gh_signs_in(self, login: Callable[[], str | None]) -> None:
        if (why := login()) is not None:
            raise NoLogin(f"{why}. {self._guide.again}") from None

    def _cannot_be_used(self, wrong: SignInRefused) -> NoLogin:
        if not isinstance(wrong, LacksRights):
            return NoLogin(str(wrong), f"{wrong.on_the_website}. {self._guide.again}")
        if wrong.everywhere and self._guide.signs_in_anew:
            return NoLogin(str(wrong))  # it says already what to do
        return NoLogin(f"{wrong}\n{self._then}")

    def _wrong_with_account(self, repository: str | None) -> SignInRefused | None:
        again = self._guide.again
        self._goes_on()
        try:
            token, sign_in = of_account(run_gh, self._command), "gh auth login"
            if repository is None:
                api = AccountApi(token, self._address, sign_in=sign_in)
            else:
                api = Api(repository, lambda: token, self._address, sign_in=sign_in)
            how = (
                f"{again}, and agree at GitHub to all that it asks for" if self._guide.signs_in_anew else ADD_THE_RIGHT
            )
            return wrong_with_account(api, repository, how)
        except SignInRefused as refused:
            return refused
        except Unreachable as away:
            raise NoLogin(f"{away}. {again} later") from None


def _is_of_gh(wrong: SignInRefused) -> bool:
    """Not only of one repository, so another sign-in with `gh` can help."""
    return not isinstance(wrong, LacksRights) or wrong.everywhere


def gh_at_the_terminal(stdin: TextIO, show: Callable[[str], None]) -> Callable[[], str | None]:
    def login() -> str | None:
        show("`gh` isn't signed in yet, so it asks you now.")
        done = subprocess.run([*_GH_LOGIN, *_GH_RIGHTS], stdin=stdin)
        return None if done.returncode == 0 else "`gh auth login` ended without a sign-in"

    return login


def gh_with_a_pipe(show: Callable[[str, str], None], stop: threading.Event) -> Callable[[], str | None]:
    """`show` gets the code that you enter at GitHub, and the address where you do. Seen with `gh` 2.103.3: it prints
    both, and ends once you have. It's ended when that takes too long, and when `stop` is set."""

    def login() -> str | None:
        command = [*_GH_LOGIN, "--git-protocol", "https", *_GH_RIGHTS, "--skip-ssh-key"]
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,  # Ctrl-C is for the swarm, which ends it
            )
        except OSError as failed:
            return f"`gh` doesn't start: {failed}"
        assert process.stdout is not None
        with process.stdout as output:
            try:
                return _follow(process, output.fileno(), show, stop)
            finally:
                _end(process)

    return login


def _follow(
    process: subprocess.Popen[bytes], output: int, show: Callable[[str, str], None], stop: threading.Event
) -> str | None:
    until, said, shown, is_open = time.monotonic() + GH_LIMIT, b"", False, True
    while time.monotonic() < until and not stop.is_set():
        ended = process.poll() is not None  # before reading, so nothing it wrote is missed
        wait = 0.0 if ended else _LOOKS
        while is_open and select.select([output], [], [], wait)[0]:
            there = os.read(output, 65536)
            said, is_open, wait = said + there, bool(there), 0.0
        text = said.decode(errors="replace")
        if ended:
            return None if process.returncode == 0 else _why(text)
        if not shown and (code := _AT_GITHUB.search(text)) and (link := _DEVICE.search(text)):
            show(code[0], link[0])
            shown = True
        if not is_open:
            stop.wait(_LOOKS)
    return "it was cancelled" if stop.is_set() else f"nobody entered the code within {GH_LIMIT / 60:.0f} minutes"


def _why(text: str) -> str:
    """With the last thing that `gh` said, but nothing that could be secret, and no command for a terminal."""
    ended = "`gh` ended without a sign-in"
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or any(one.search(lines[-1]) for one in (_AT_GITHUB, _DEVICE, _COMMAND)):
        return ended
    return f"{ended}: {_MAYBE_SECRET.sub('…', lines[-1]).rstrip('.')}"


def _end(process: subprocess.Popen[bytes]) -> None:
    process.terminate()
    try:
        process.wait(_PATIENCE)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


class _Page:
    """The page for the browser. It's only there for this machine, and only as long as the sign-in lasts."""

    def __init__(self, app: NewApp):
        self._app = app
        self.back = threading.Event()
        # a browser can open connections that it says nothing on, so each has a thread
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self.port = self._server.server_port
        self.url = f"http://localhost:{self.port}"

    def __enter__(self) -> Self:
        threading.Thread(target=self._server.serve_forever, args=(0.1,), daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    def _answer(self, path: str, asked: dict[str, list[str]]) -> tuple[int, str, str]:
        """The number, the text, and where to go on."""
        match path:
            case "/":
                return 200, self._first(), ""
            case "/ready":
                return 200, self._form(), ""
            case "/created":
                return self._created(asked.get("state", [""])[0], asked.get("code", [""])[0])
            case "/installed":
                return 200, "<p>GitHub is done. Go back to your terminal, which says whether everything works.</p>", ""
            case _:
                return 404, "<p>There is no such page.</p>", ""

    def _first(self) -> str:
        """GitHub loses the manifest when it has to ask for a sign-in first."""
        there = f"{_WEB}/login?{urlencode({'return_to': f'{self.url}/ready'})}"
        return (
            f'<p>First, <a href="{html.escape(there)}" target="_blank" rel="noopener">sign in to GitHub</a>.</p>'
            '<p>If you are signed in, or GitHub doesn\'t bring you back, <a href="/ready">go on here</a>.</p>'
        )

    def _form(self) -> str:
        form = self._app.form(f"{self.url}/created", f"{self.url}/installed")
        return (
            f"<p>GitHub makes an app for the swarm. Then choose the repository {html.escape(self._app.repository)}.</p>"
            f'<form method="post" action="{html.escape(form.action)}">'
            f'<input type="hidden" name="manifest" value="{html.escape(form.manifest)}">'
            "<button>Make the app on GitHub</button></form>"
        )

    def _created(self, state: str, code: str) -> tuple[int, str, str]:
        try:
            return 302, "", self._app.came_back(state, code)
        except NotAsked:
            return 404, "<p>There is no such page.</p>", ""
        except (Refused, Unreachable, SignInRefused, Damaged, OSError) as error:
            return 502, f"<p>That didn't work: {html.escape(str(error))}. Go back to your terminal.</p>", ""

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        page = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                there = urlsplit(self.path)
                status, text, to = page._answer(there.path, parse_qs(there.query))  # pyright: ignore[reportPrivateUsage]
                self.send_response(status)
                if to:
                    self.send_header("Location", to)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                title = "<title>swarm.cafe</title><h1>The swarm on GitHub</h1>"
                self.wfile.write(f'<!doctype html><html lang="en">{title}{text}</html>'.encode())
                self.wfile.flush()
                if there.path == "/installed":
                    page.back.set()  # only now, since the page can be gone right after it

            def log_message(self, format: str, *args: Any) -> None:
                pass  # the addresses have the code in them

        return Handler
