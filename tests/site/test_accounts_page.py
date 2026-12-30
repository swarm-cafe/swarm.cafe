"""The accounts on the website: what is known about each, and the ways to connect one. No sign-in ever leaves it."""

import hashlib
import json
import os
import re
import shutil
import sys
import threading
from collections.abc import Generator, Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from swarm_cafe.connectors import github_login
from swarm_cafe.connectors.github_api import Anybody
from swarm_cafe.connectors.github_token import Tokens
from swarm_cafe.connectors.merge_requests import SIGN_IN_THERE
from swarm_cafe.home import Home
from swarm_cafe.projects.looking import Looks
from swarm_cafe.projects.outages import LastRefused
from swarm_cafe.projects.store import OUTAGE, AccountRefused
from swarm_cafe.providers import claude_login
from swarm_cafe.repo.git import Git
from swarm_cafe.website import signing_in
from swarm_cafe.website.data import AccountShown, AccountsShown, SettingsPage
from swarm_cafe.website.pages import page
from swarm_cafe.website.signing_in import SigningIn
from tests.cli.test_login import AFTER, BEFORE, LINK, TOKEN, SignsInToClaude
from tests.site.conftest import Answer, Live, Site, looking, until, website
from tests.support import commands
from tests.support.fake_github import Answer as Refuses
from tests.support.fake_github import FakeGitHub, nowhere
from tests.support.projects import Together
from tests.support.swarms import HAND_IN, SECRET

INSTALL = "https://github.com/apps/swarm-cafe-1a2b/installations/new"
FROM_GITHUB = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
CODE = "the-pasted-code#its-state"
AT_GITHUB = "ABCD-1234"
A_COMMAND = re.compile(r"\b(swarmcafe|gh) [a-z<]|git ls-remote")  # that you would run in a terminal
# prints what `gh` 2.103.3 does without a terminal, and waits
GH = """#!{python}
import json, os, pathlib, sys, time
here = pathlib.Path(__file__).parent
with (here / "ran").open("a") as ran:
    ran.write(" ".join(sys.argv[1:]) + "\\n")
token = here / "token"
if sys.argv[1:3] == ["auth", "login"]:
    (here / "pid").write_text(str(os.getpid()))
    print("\\n! First copy your one-time code: ABCD-1234", file=sys.stderr)
    print("Open this URL to continue in your web browser: https://github.com/login/device", file=sys.stderr, flush=True)
    while not (here / "entered").exists():
        if (here / "fails").exists():
            sys.exit("failed to authenticate via web browser: gho_abcdefghijklmnopqrstuvwxyz is too slow")
        time.sleep(0.02)
    token.write_text((here / "entered").read_text())
elif sys.argv[1:3] == ["auth", "token"] and token.exists():
    print(token.read_text())
else:
    sys.exit("no oauth token found for github.com")
"""


class Accounts:
    """The page, somebody who uses it, and the programs and the GitHub behind it."""

    def __init__(self, swarm: Together, site: Site, signs_in: SigningIn, programs: Path, fake: FakeGitHub):
        self.swarm = swarm
        self.site = site
        self.signing_in = signs_in
        self.programs = programs
        self.fake = fake
        self.answers: list[Answer] = []

    @property
    def home(self) -> Home:
        return self.swarm.home

    def does(self, what: str, **given: object) -> Answer:
        self.answers.append(self.site.post(what, given))
        return self.answers[-1]

    def plays(self, **play: Any) -> None:
        """What the stand-in for Claude Code does."""
        (self.programs / "play.json").write_text(json.dumps(play))

    def begins(self, way: str, repository: str | None = None, name: str | None = None) -> None:
        name = name or ("scripted" if way == "claude" else "github")
        answer = self.does("sign_in", name=name, way=way, repository=repository)
        assert answer.status == 200, answer.json

    def going(self, name: str = "github") -> Any:
        return self.signing_in.shown().get(name)

    def until(self, step: str, name: str = "github") -> Any:
        until(lambda: (its := self.going(name)) is not None and its.step in (step, "failed", "works"))
        its = self.going(name)
        assert its is not None and its.step == step, its
        return its

    def comes_back(self, **given: str) -> Answer:
        query = "&".join(f"{name}={value}" for name, value in given.items())
        self.answers.append(self.site.get(f"/sign-in/github?{query}", FROM_GITHUB))
        return self.answers[-1]

    def told(self, live: Live) -> str:
        """All that the open page has got, each answer, and what the swarm says at the terminal."""
        return json.dumps(live.sent) + "".join(one.body.decode() for one in self.answers) + str(self.swarm.says)

    @property
    def ran(self) -> list[str]:
        file = self.programs / "ran"
        return file.read_text().splitlines() if file.exists() else []


@pytest.fixture
def programs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "programs"
    folder.mkdir()
    shutil.copy(Path(commands.__file__).with_name("claude_program.py"), folder / "claude")
    (folder / "gh").write_text(GH.format(python=sys.executable))
    for one in ("claude", "gh"):
        (folder / one).chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:{os.environ['PATH']}")
    monkeypatch.setattr(claude_login, "LIMIT", 20.0)
    monkeypatch.setattr(claude_login, "_PATIENCE", 0.3)
    monkeypatch.setattr(github_login, "LIMIT", 20.0)
    monkeypatch.setattr(github_login, "_BETWEEN", 0.05)
    return folder


@pytest.fixture
def accounts(there: Together, files: Path, tmp_path: Path, programs: Path) -> Generator[Accounts]:
    providers = dict(there.outer.in_use.providers)
    providers["scripted"].__class__ = SignsInToClaude
    with FakeGitHub(Git(tmp_path / "there.git")) as fake:
        looks = Looks(there.home, providers, there.clock, there.says.append, fake.url)
        asks = (there.machine(None), looks, there.clock, there.says.append)
        signs_in = SigningIn(there.home, providers, *asks, there.changes.changed, there.outer.wake, fake.url)
        given = (there.home, there.outer.asks, there.changes, files, there.clock, there.outer.in_use, signs_in)
        with website(*given) as site:
            yield Accounts(there, site, signs_in, programs, fake)
    assert not [one for one in threading.enumerate() if one.name.startswith("signs in")]


def shown(there: Together) -> AccountsShown:
    with looking(there) as read:
        found = page(read, "/settings/accounts")
    assert isinstance(found, SettingsPage) and isinstance(found.shown, AccountsShown), found
    return found.shown


def one(there: Together, name: str) -> AccountShown:
    its = shown(there)
    return next(one for one in (*its.providers, *its.github) if one.name == name)


def step_on(live: Live, of: str | None = None) -> str | None:
    """How far signing in is on the open page. None: what came last is still from before it began."""
    its = live.sent[-1]["page"]["shown"]
    going = (its if of is None else its[of][0])["signing_in"]
    return None if going is None else going["step"]


def refuses(there: Together, secret: str = SECRET, **more: Any) -> None:
    sign_in = hashlib.sha256(secret.encode()).hexdigest()
    given: dict[str, Any] = {"reason": "sign_in", "until": None, "since": there.clock(), **more}
    there.shared.save_account(AccountRefused("scripted", sign_in=sign_in, **given))


# ---- what is known --------------------------------------------------------------------------------------------------


@pytest.mark.rule("R10.12-2")
def test_each_account_says_whether_it_works(accounts: Accounts):
    there = accounts.swarm
    assert [(its.name, its.state) for its in shown(there).providers] == [
        ("scripted", "connected"),
        ("other", "connected"),
    ]
    assert one(there, "scripted").employees > 0 and one(there, "other").employees == 0

    since = there.clock()
    refuses(there, since=since)
    its = one(there, "scripted")
    assert (its.state, its.since, its.until) == ("refused", since.isoformat(), None)
    assert one(there, "other").state == "connected"

    end = there.clock() + timedelta(hours=2)
    refuses(there, reason="usage_limit", until=end)
    its = one(there, "scripted")
    assert (its.state, its.until) == ("used_up", end.isoformat())
    refuses(there, reason="usage_limit", until=there.clock() - timedelta(minutes=1))  # it has reset since
    assert one(there, "scripted").state == "connected"

    refuses(there)
    there.home.save_sign_in("scripted", "another one")
    assert one(there, "scripted").state == "connected"
    there.home.remove_sign_ins(["scripted"])
    assert one(there, "scripted").state == "none"
    assert there.machine(None).jobs == [] and accounts.ran == [] and accounts.fake.asked == []  # nobody was asked


@pytest.mark.rule("R10.12-2")
def test_github_says_whether_it_works(accounts: Accounts):
    there = accounts.swarm
    assert shown(there).github == ()
    app = {"way": "app", "id": 1, "slug": "swarm-cafe-1a2b", "client_id": "c", "pem": "the private key"}
    there.home.save_sign_in("github:acme", json.dumps(app))
    there.home.save_sign_in("github", json.dumps({"way": "account"}))
    app, own = shown(there).github
    assert (app.name, app.kind, app.app, app.state) == ("github:acme", "app", "swarm-cafe-1a2b", "connected")
    assert (own.name, own.kind, own.app, own.state) == ("github", "account", None, "connected")

    key = f"{OUTAGE}sign-in of GitHub since {there.clock().isoformat()}"
    there.shared.tell(key, "The sign-in for GitHub doesn't work: GitHub gives the app swarm-cafe-1a2b no token.")
    its = shown(there)
    assert [one.state for one in its.github] == ["refused", "connected"]
    assert its.github_wrong is not None and "swarm-cafe-1a2b no token" in its.github_wrong

    there.home.save_sign_in("github:globex", "no JSON")
    assert one(there, "github:globex").state == "refused"
    assert "the private key" not in str(shown(there)) and accounts.fake.asked == []


def test_an_outage_that_names_no_account(accounts: Accounts):
    """Nobody knows which of them it is, so none is shown as if it worked."""
    there = accounts.swarm
    for owner in ("acme", "globex"):
        app = {"way": "app", "id": 1, "slug": f"swarm-cafe-{owner}", "client_id": "c", "pem": "the private key"}
        there.home.save_sign_in(f"github:{owner}", json.dumps(app))
    there.home.save_sign_in("github", json.dumps({"way": "account"}))
    since = there.clock()

    def states(text: str) -> list[str]:
        nonlocal since
        since += timedelta(seconds=1)
        there.shared.tell(f"{OUTAGE}sign-in of GitHub since {since.isoformat()}", text)
        return [one.state for one in shown(there).github]

    about = "The sign-in for GitHub doesn't work: "
    refused = f"GitHub doesn't accept the sign-in any more. {SIGN_IN_THERE}"
    assert states(f"{about}{refused}. Until then") == ["refused"] * 3
    assert states(f"{about}the app swarm-cafe-globex isn't installed.") == ["connected", "refused", "connected"]
    assert states(f"{about}`gh` isn't signed in to GitHub.") == ["connected", "connected", "refused"]
    missing = "there is no sign-in for what initech has on GitHub, only for others"
    assert states(f"{about}{missing}.") == ["connected"] * 3  # so nothing is wrong with these


def test_a_damaged_file_is_said(accounts: Accounts):
    (accounts.home.folder / "sign-ins.json").write_text('{"scripted": "a secret"')
    its = shown(accounts.swarm)
    assert its.wrong is not None and "sign-ins.json is damaged" in its.wrong and "a secret" not in its.wrong
    assert its.github == () and not A_COMMAND.search(its.wrong)
    answer = accounts.does("sign_out", name="scripted")
    assert answer.status == 409 and "sign-ins.json is damaged" in answer.json["error"]
    assert not A_COMMAND.search(answer.json["error"])


def test_what_is_wrong_with_github_names_a_button(accounts: Accounts):
    """For an app that's another one than for your own account."""
    there = accounts.swarm
    key = f"{OUTAGE}sign-in of GitHub since {there.clock().isoformat()}"
    there.shared.tell(key, f"The sign-in for GitHub doesn't work: GitHub doesn't accept it. {SIGN_IN_THERE}. Then")
    app = {"way": "app", "id": 1, "slug": "swarm-cafe-1a2b", "client_id": "c", "pem": "the private key"}
    for name, secret, button in (("github", {"way": "account"}, "Sign in again"), ("github:acme", app, "Add account")):
        there.home.save_sign_in(name, json.dumps(secret))
        wrong = shown(there).github_wrong
        assert wrong is not None and f'"{button}"' in wrong
        assert SIGN_IN_THERE not in wrong and not A_COMMAND.search(wrong)
        there.home.remove_sign_ins([name])


@pytest.mark.parametrize("trouble", ["the app swarm-cafe-acme isn't installed", "GitHub doesn't accept the sign-in"])
def test_trouble_from_before_a_new_sign_in_is_over(accounts: Accounts, trouble: str):
    """The swarm looks again only later, and it was about the sign-in that you've replaced."""
    there = accounts.swarm
    app = {"way": "app", "id": 1, "slug": "swarm-cafe-acme", "client_id": "c", "pem": "the private key"}
    began = there.clock()

    def signed_in(at: timedelta) -> AccountsShown:
        there.home.save_sign_in("github:acme", json.dumps(app | {"since": (began + at).isoformat()}))
        return shown(there)

    signed_in(-timedelta(hours=1))
    there.shared.tell(f"{OUTAGE}sign-in of GitHub since {began.isoformat()}", f"It doesn't work: {trouble}.")
    its = shown(there)
    assert its.github_wrong is not None and [one.state for one in its.github] == ["refused"]
    its = signed_in(timedelta(minutes=1))
    assert its.github_wrong is None and [one.state for one in its.github] == ["connected"]


def test_an_owner_without_a_sign_in_got_one(accounts: Accounts):
    there = accounts.swarm
    began = there.clock()
    there.home.save_sign_in("github:globex", json.dumps({"way": "app", "slug": "swarm-cafe-globex"}))
    missing = f"there is no sign-in for what acme has on GitHub, only for others. {SIGN_IN_THERE}"
    there.shared.tell(f"{OUTAGE}sign-in of GitHub since {began.isoformat()}", missing)
    wrong = shown(there).github_wrong
    assert wrong is not None and '"Add account"' in wrong
    its = {"way": "app", "slug": "swarm-cafe-acme", "since": (began + timedelta(minutes=1)).isoformat()}
    there.home.save_sign_in("github:acme", json.dumps(its))
    assert shown(there).github_wrong is None


@pytest.mark.parametrize("name", ["github:acme", "github"])
def test_the_first_sign_in_ends_that_there_was_none(accounts: Accounts, name: str):
    there = accounts.swarm
    began = there.clock()
    key = f"{OUTAGE}sign-in of GitHub since {began.isoformat()}"
    there.shared.tell(key, f"It doesn't work: there is no sign-in for GitHub. {SIGN_IN_THERE}. Until then")
    way = {"way": "account"} if name == "github" else {"way": "app", "slug": "swarm-cafe-acme"}
    its = way | {"since": (began + timedelta(minutes=1)).isoformat()}
    there.home.save_sign_in(name, json.dumps(its))
    assert shown(there).github_wrong is None and one(there, name).state == "connected"


def test_a_sign_in_that_is_for_somebody_else(accounts: Accounts):
    """It ends that there was none at all, but the project needs one for another owner."""
    there = accounts.swarm
    began = there.clock()
    key = f"{OUTAGE}sign-in of GitHub since {began.isoformat()}"
    there.shared.tell(key, f"It doesn't work: there is no sign-in for GitHub. {SIGN_IN_THERE}. Until then")
    its = {"way": "app", "slug": "swarm-cafe-globex", "since": (began + timedelta(minutes=1)).isoformat()}
    there.home.save_sign_in("github:globex", json.dumps(its))
    missing = f"there is no sign-in for what acme has on GitHub, only for others. {SIGN_IN_THERE}"
    there.outer.in_use.refused = (LastRefused("GitHub", missing, began + timedelta(minutes=2)),)
    wrong = shown(there).github_wrong
    assert wrong is not None and "what acme has" in wrong and '"Add account"' in wrong
    assert one(there, "github:globex").state == "connected"


# ---- a provider -----------------------------------------------------------------------------------------------------


@pytest.mark.rule("R10.12-3")
def test_a_provider_with_its_link_and_a_code(accounts: Accounts):
    accounts.home.remove_sign_ins(["scripted"])
    accounts.plays(link=True, code=CODE, draws=[BEFORE, TOKEN, AFTER])
    with accounts.site.live("/settings/accounts") as live:
        live.until(1)
        accounts.begins("claude")
        until(lambda: accounts.going("scripted").takes_code)
        assert (accounts.going("scripted").step, accounts.going("scripted").link) == ("agrees", LINK)
        assert accounts.does("sign_in_code", name="scripted", code="half-of-it").status == 200
        until(lambda: accounts.going("scripted").says is not None)
        said = accounts.going("scripted").says
        assert "does not look like the full code" in said and "half-of-it" not in said
        assert accounts.does("sign_in_code", name="scripted", code=f"  {CODE}\n").status == 200
        accounts.until("works", "scripted")
        until(lambda: step_on(live, "providers") == "works")
        assert live.sent[-1]["page"]["shown"]["providers"][0]["state"] == "connected"
        told = accounts.told(live)
    assert accounts.home.sign_in("scripted") == TOKEN
    assert len(accounts.swarm.machine(None).jobs) == 1  # it was tried first
    for secret in (TOKEN, TOKEN[:20], CODE, "the-pasted-code", "half-of-it"):
        assert secret not in told
    assert accounts.does("cancel_sign_in", name="scripted").status == 200  # you've read that it works
    assert accounts.going("scripted") is None and accounts.home.sign_in("scripted") == TOKEN


@pytest.mark.rule("R1.2-5")
def test_an_account_that_was_added_counts_at_once(accounts: Accounts):
    there = accounts.swarm
    there.home.remove_sign_ins(["scripted"])
    (task,) = there["shop"].tasks(there["shop"].epic(f"echo 1 > one\n{HAND_IN}"))
    there.until(lambda: not there.tick())
    assert there["shop"].ends(task) == []
    accounts.plays(draws=[BEFORE, TOKEN, AFTER])
    accounts.begins("claude")
    accounts.until("works", "scripted")
    there.until(lambda: there["shop"].ends(task) == ["handed_in"])


def test_a_provider_that_refuses_what_you_signed_in_with(accounts: Accounts):
    accounts.plays(draws=["\rThis policy does not permit it.\r\r\n"], exits=3)
    accounts.begins("claude")
    its = accounts.until("failed", "scripted")
    assert "This policy does not permit it." in its.wrong and "Try it again" in its.wrong
    assert "command" not in its.wrong and accounts.home.sign_in("scripted") == SECRET
    accounts.plays(draws=[BEFORE, TOKEN, AFTER])
    accounts.begins("claude")  # it can be tried again
    accounts.until("works", "scripted")


def test_a_code_that_is_repeated_at_the_end_is_never_shown(accounts: Accounts):
    """It's too short to look like a secret by itself."""
    code = "pasted-1#state-2"
    accounts.plays(link=True, code=code, draws=[f"\rThe code {code} is not valid any more.\r\r\n"], exits=1)
    with accounts.site.live("/settings/accounts") as live:
        live.until(1)
        accounts.begins("claude")
        until(lambda: accounts.going("scripted").takes_code)
        accounts.does("sign_in_code", name="scripted", code=code)
        assert "is not valid any more" in accounts.until("failed", "scripted").wrong
        until(lambda: step_on(live, "providers") == "failed")
        told = accounts.told(live)
    for secret in (code, "pasted", "state-2"):
        assert secret not in told


def test_the_same_wrong_code_twice(accounts: Accounts, monkeypatch: pytest.MonkeyPatch):
    """Claude Code's answer is told only once, but you can go on."""
    monkeypatch.setattr(signing_in, "ANSWERS", 0.2)
    accounts.plays(link=True, code=CODE, draws=[BEFORE, TOKEN, AFTER])
    accounts.begins("claude")
    until(lambda: accounts.going("scripted").takes_code)
    for _ in range(2):
        accounts.does("sign_in_code", name="scripted", code="half-of-it")
        until(lambda: accounts.going("scripted").step == "agrees")
    accounts.does("sign_in_code", name="scripted", code=CODE)
    accounts.until("works", "scripted")


def test_only_one_at_a_time_for_an_account(accounts: Accounts):
    accounts.plays(link=True, stays=60, code="never")
    accounts.begins("claude")
    accounts.until("agrees", "scripted")
    again = accounts.does("sign_in", name="scripted", way="claude", repository=None)
    assert again.status == 409 and "already" in again.json["error"]
    accounts.begins("account")  # another one is no problem
    accounts.until("enters")


@pytest.mark.parametrize("play", [{"link": True, "code": "never"}, {"stays": 60}])
def test_you_can_leave_it(accounts: Accounts, play: Mapping[str, Any]):
    """Also before there is any link."""
    accounts.plays(**play)
    accounts.begins("claude")
    seen = accounts.programs / "seen.json"
    until(seen.exists)
    pid = json.loads(seen.read_text())["pid"]
    assert accounts.does("cancel_sign_in", name="scripted").status == 200
    assert accounts.going("scripted") is None
    until(lambda: not Path(f"/proc/{pid}").exists())
    assert accounts.home.sign_in("scripted") == SECRET


def test_the_swarm_stops_meanwhile(accounts: Accounts):
    accounts.plays(link=True, code="never")
    accounts.begins("claude")
    accounts.begins("account")
    accounts.until("agrees", "scripted")
    accounts.until("enters")
    seen = accounts.programs / "seen.json"
    until(seen.exists)  # it's said that you agree there before the program has done anything
    pids = [
        json.loads(seen.read_text())["pid"],
        int((accounts.programs / "pid").read_text()),
    ]
    accounts.site.website.stop()
    assert not any(Path(f"/proc/{pid}").exists() for pid in pids)
    with pytest.raises(Exception, match="starting or stopping"):
        accounts.signing_in.begin("scripted", "claude", None)


# ---- GitHub, as an app ----------------------------------------------------------------------------------------------


def makes(accounts: Accounts) -> str:
    """The state of the form that is on the page."""
    accounts.begins("app", "acme/shop")
    form = accounts.until("makes").form
    action = urlsplit(form.action)
    assert (action.netloc, action.path) == ("github.com", "/organizations/acme/settings/apps/new")
    manifest, port = json.loads(form.manifest), accounts.site.server_address[1]
    assert manifest["redirect_url"] == f"http://localhost:{port}/sign-in/github"
    assert manifest["setup_url"] == f"http://localhost:{port}/settings/accounts"
    return parse_qs(action.query)["state"][0]


@pytest.mark.rule("R10.12-3")
def test_an_app_is_made_and_installed(accounts: Accounts):
    accounts.fake.code = "the-code-for-the-key"
    with accounts.site.live("/settings/accounts") as live:
        live.until(1)
        state = makes(accounts)
        answer = accounts.comes_back(code=accounts.fake.code, state=state)
        assert (answer.status, answer.headers["Location"]) == (302, INSTALL)
        assert accounts.until("installs").link == INSTALL
        accounts.fake.installed = True
        accounts.until("works")
        until(lambda: step_on(live) == "works")
        told = accounts.told(live)
    (its,) = shown(accounts.swarm).github
    assert (its.name, its.kind, its.state) == ("github:acme", "app", "connected")
    pem = json.loads(accounts.home.sign_ins()["github:acme"])["pem"]
    for secret in (pem, json.dumps(pem)[1:-1], "PRIVATE KEY", accounts.fake.code):
        assert secret not in told


def test_a_state_is_taken_once_and_only_if_it_is_right(accounts: Accounts):
    code = accounts.fake.code
    assert accounts.comes_back(code=code, state="x").status == 404  # nobody signs in
    state = makes(accounts)
    for given in (
        {},
        {"code": code},
        {"code": code, "state": "wrong"},
        {"code": code, "state": "%C3%A9"},
        {"state": state},
    ):
        assert accounts.comes_back(**given).status == 404
    assert accounts.fake.app is None and accounts.until("makes")
    assert accounts.comes_back(code=code, state=state).status == 302
    assert accounts.comes_back(code=code, state=state).status == 404
    foreign = accounts.site.get(f"/sign-in/github?code={code}&state={state}", {"Sec-Fetch-Site": "cross-site"})
    assert foreign.status == 403


def test_one_that_you_left_takes_no_code_any_more(accounts: Accounts):
    state = makes(accounts)
    accounts.does("cancel_sign_in", name="github")
    assert accounts.comes_back(code=accounts.fake.code, state=state).status == 404
    assert accounts.fake.app is None and not any(name.startswith("github") for name in accounts.home.sign_ins())


def test_a_code_that_github_refuses(accounts: Accounts):
    answer = accounts.comes_back(code="0ther", state=makes(accounts))
    assert (answer.status, answer.headers["Location"]) == (303, "/settings/accounts")  # which says it
    its = accounts.until("failed")
    assert "Not Found" in its.wrong and "swarmcafe" not in its.wrong and its.repository == "acme/shop"


def test_github_is_away_when_the_browser_comes_back(accounts: Accounts, monkeypatch: pytest.MonkeyPatch):
    """The code is still good then, so it's said nowhere."""
    state = makes(accounts)
    monkeypatch.setattr(github_login, "Anybody", lambda _: Anybody(nowhere()))  # pyright: ignore[reportUnknownLambdaType]
    assert accounts.comes_back(code="unused-c0de", state=state).status == 303
    wrong = accounts.until("failed").wrong
    assert "GitHub can't be reached" in wrong and "refused" in wrong
    told = wrong + accounts.answers[-1].body.decode() + str(accounts.answers[-1].headers) + str(accounts.swarm.says)
    assert "unused-c0de" not in told


def damages(accounts: Accounts) -> None:
    (accounts.home.folder / "sign-ins.json").write_text('{"scripted": "a secret"')


def test_the_sign_ins_are_damaged_when_the_browser_comes_back(accounts: Accounts):
    state = makes(accounts)
    damages(accounts)
    answer = accounts.comes_back(code=accounts.fake.code, state=state)
    assert (answer.status, answer.headers["Location"]) == (303, "/settings/accounts")
    wrong = accounts.until("failed").wrong
    assert "couldn't be saved" in wrong and "sign-ins.json is damaged. Remove it" in wrong and "Try it again" in wrong
    assert not A_COMMAND.search(wrong) and "a secret" not in wrong


@pytest.mark.parametrize("way", ["app", "account"])
def test_the_sign_ins_are_damaged_before(accounts: Accounts, way: str):
    damages(accounts)
    accounts.begins(way, "acme/shop")
    wrong = accounts.until("failed").wrong
    assert "sign-ins.json is damaged. Remove it" in wrong and not A_COMMAND.search(wrong)


def test_github_refuses_the_question_for_the_key(accounts: Accounts, monkeypatch: pytest.MonkeyPatch):
    def refuses() -> None:
        raise Refuses(401, "Bad credentials")

    state = makes(accounts)
    monkeypatch.setattr(accounts.fake, "make_app", refuses)
    assert accounts.comes_back(code=accounts.fake.code, state=state).status == 303
    wrong = accounts.until("failed").wrong
    assert "GitHub doesn't accept the sign-in any more" in wrong and "Try it again" in wrong
    assert not A_COMMAND.search(wrong)


@pytest.mark.parametrize("what", ["is gone", "is refused", "gives no token", "is damaged"])
def test_an_app_that_stops_working_while_it_is_installed(
    accounts: Accounts, monkeypatch: pytest.MonkeyPatch, what: str
):
    """What is wrong is said without a command, on the way and at the end."""
    monkeypatch.setattr(github_login, "LIMIT", 1.0)
    fake = accounts.fake
    accounts.comes_back(code=fake.code, state=makes(accounts))
    match what:
        case "is gone":
            fake.app, says = None, "isn't on GitHub any more"
        case "is refused":
            assert fake.app is not None
            fake.app["client_id"], says = "another", "doesn't accept the sign-in any more"
        case "gives no token":
            fake.refuses_tokens, says = Refuses(403, "This installation has been suspended"), "suspended"
        case _:
            damages(accounts)
            says = "sign-ins.json is damaged"
    fake.installed = what != "is damaged"  # a look that has read the file just before would find that it works
    wrong = accounts.until("failed").wrong
    assert says in wrong and "try it again" in wrong and not A_COMMAND.search(wrong)


def test_an_app_that_is_disconnected_while_it_is_tried_is_not_saved_again(
    accounts: Accounts, monkeypatch: pytest.MonkeyPatch
):
    """You disconnect it in another tab after GitHub has said that it works, and before that is saved."""
    tries = Tokens.for_repository

    def and_then_it_is_gone(tokens: Tokens, repository: str) -> str:
        token = tries(tokens, repository)
        accounts.home.remove_sign_ins(["github:acme"])
        return token

    monkeypatch.setattr(Tokens, "for_repository", and_then_it_is_gone)
    accounts.fake.installed = True
    accounts.comes_back(code=accounts.fake.code, state=makes(accounts))
    assert accounts.until("failed").wrong == "the app was disconnected while it was tried. Try it again"
    assert "github:acme" not in accounts.home.sign_ins()


def test_an_app_needs_a_repository(accounts: Accounts):
    for given in (None, "", "ghp_secret"):
        answer = accounts.does("sign_in", name="github", way="app", repository=given)
        assert (answer.status, answer.json["field"]) == (400, "repository")
        assert "owner/name" in answer.json["error"] and "ghp_secret" not in answer.json["error"]
    accounts.begins("app", "https://github.com/nobody/shop")
    assert "nobody is named nobody" in accounts.until("failed").wrong


# ---- GitHub, with your own account ----------------------------------------------------------------------------------


@pytest.mark.rule("R10.12-3")
def test_your_own_account(accounts: Accounts):
    with accounts.site.live("/settings/accounts") as live:
        live.until(1)
        accounts.begins("account", "acme/shop")
        its = accounts.until("enters")
        assert (its.code, its.link) == (AT_GITHUB, "https://github.com/login/device")
        (accounts.programs / "entered").write_text(accounts.fake.token)
        accounts.until("works")
        until(lambda: step_on(live) == "works")
        assert accounts.fake.token not in accounts.told(live)
    asked = "auth login --hostname github.com --git-protocol https --web --scopes workflow --skip-ssh-key"
    assert accounts.ran[1] == asked
    assert json.loads(accounts.home.sign_ins()["github"])["way"] == "account"
    assert one(accounts.swarm, "github").state == "connected"


def test_gh_fails(accounts: Accounts):
    accounts.begins("account")
    accounts.until("enters")
    (accounts.programs / "fails").touch()
    wrong = accounts.until("failed").wrong
    assert "failed to authenticate via web browser" in wrong and "Try it again" in wrong and "gho_" not in wrong
    assert not A_COMMAND.search(wrong)
    (accounts.programs / "fails").unlink()
    accounts.begins("account")
    accounts.until("enters")


def test_gh_never_ends(accounts: Accounts, monkeypatch: pytest.MonkeyPatch):
    assert github_login.GH_LIMIT == 900
    monkeypatch.setattr(github_login, "GH_LIMIT", 0.5)
    accounts.begins("account")
    assert "nobody entered the code" in accounts.until("failed").wrong
    assert not Path(f"/proc/{(accounts.programs / 'pid').read_text()}").exists()


def test_you_leave_gh(accounts: Accounts):
    accounts.begins("account")
    accounts.until("enters")
    pid = (accounts.programs / "pid").read_text()
    accounts.does("cancel_sign_in", name="github")
    until(lambda: not Path(f"/proc/{pid}").exists())
    assert accounts.going() is None and "github" not in accounts.home.sign_ins()


def test_an_account_that_may_not_write(accounts: Accounts):
    (accounts.programs / "token").write_text(accounts.fake.token)
    accounts.fake.person(accounts.fake.me, "read")
    accounts.begins("account", "acme/shop")
    assert "may not write to acme/shop" in accounts.until("failed").wrong
    assert "github" not in accounts.home.sign_ins()


@pytest.mark.parametrize("repository", ["acme/shop", None])
def test_an_account_without_the_right_for_workflows(accounts: Accounts, repository: str | None):
    """The page asks for it by itself, although `gh` is signed in already."""
    (accounts.programs / "token").write_text(accounts.fake.token)
    accounts.fake.scopes = "gist, repo"
    accounts.begins("account", repository)
    accounts.until("enters")
    (accounts.programs / "entered").write_text(accounts.fake.token)
    wrong = accounts.until("failed").wrong  # it wasn't given
    assert "the right to change the workflows" in wrong and "Try it again" in wrong
    assert "gh auth refresh" not in wrong and "github" not in accounts.home.sign_ins()

    (accounts.programs / "entered").unlink()
    accounts.begins("account", repository)
    accounts.until("enters")
    accounts.fake.scopes = "gist, repo, workflow"
    (accounts.programs / "entered").write_text(accounts.fake.token)
    accounts.until("works")


@pytest.mark.parametrize("repository", ["acme/shop", None])
def test_gh_has_a_token_that_github_refuses(accounts: Accounts, repository: str | None):
    """The page signs in with `gh` once, although it has one. Without a repository too."""
    (accounts.programs / "token").write_text("a-revoked-one")
    accounts.begins("account", repository)
    assert accounts.until("enters").code == AT_GITHUB
    (accounts.programs / "entered").write_text(accounts.fake.token)
    accounts.until("works")
    assert [line.split(" --")[0] for line in accounts.ran] == ["auth token", "auth token", "auth login", "auth token"]
    assert json.loads(accounts.home.sign_ins()["github"])["way"] == "account"


@pytest.mark.parametrize(("had_one", "repository"), [(True, "acme/shop"), (False, "acme/shop"), (False, None)])
def test_github_refuses_the_new_token_too(accounts: Accounts, had_one: bool, repository: str | None):
    if had_one:
        (accounts.programs / "token").write_text("a-revoked-one")
    accounts.begins("account", repository)
    accounts.until("enters")
    (accounts.programs / "entered").write_text("another-revoked-one")
    wrong = accounts.until("failed").wrong
    assert "GitHub doesn't accept the sign-in any more. Try it again" in wrong and not A_COMMAND.search(wrong)
    assert len([line for line in accounts.ran if "login" in line]) == 1 and "github" not in accounts.home.sign_ins()


def test_gh_gives_no_token_after_it_signed_in(accounts: Accounts):
    accounts.begins("account", "acme/shop")
    accounts.until("enters")
    (accounts.programs / "entered").write_text("")
    wrong = accounts.until("failed").wrong
    assert "`gh` isn't signed in to GitHub. Try it again" in wrong and not A_COMMAND.search(wrong)


def test_without_gh_it_says_how_to_install_it(accounts: Accounts, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(github_login.shutil, "which", lambda _: None)  # pyright: ignore[reportUnknownLambdaType]
    accounts.begins("account", "acme/shop")
    wrong = accounts.until("failed").wrong
    assert "https://cli.github.com" in wrong and "try it again" in wrong and not A_COMMAND.search(wrong)


def test_a_right_that_went_away_names_the_button(accounts: Accounts):
    there = accounts.swarm
    there.home.save_sign_in("github", json.dumps({"way": "account"}))
    lacks = (
        f"`gh` is signed in without the right to change the workflows of a project's CI. {SIGN_IN_THERE}. Until then"
    )
    there.shared.tell(f"{OUTAGE}sign-in of GitHub since {there.clock().isoformat()}", lacks)
    wrong = shown(there).github_wrong
    assert wrong is not None and '"Sign in again"' in wrong and not A_COMMAND.search(wrong)
    assert one(there, "github").state == "refused"


# ---- and the rest ---------------------------------------------------------------------------------------------------


@pytest.mark.rule("R10.12-3")
def test_disconnecting(accounts: Accounts):
    accounts.home.save_sign_in("github:acme", json.dumps({"way": "app"}))
    accounts.home.save_sign_in("github", json.dumps({"way": "account"}))
    assert accounts.does("sign_out", name="github").status == 200
    assert "github:acme" in accounts.home.sign_ins() and "github" not in accounts.home.sign_ins()
    assert accounts.does("sign_out", name="github").status == 409
    assert accounts.does("sign_out", name="scripted").status == 200
    assert one(accounts.swarm, "scripted").state == "none"


def test_what_isnt_an_account(accounts: Accounts):
    for given in (
        {"name": "velvet", "way": "claude"},
        {"name": "scripted", "way": "app"},
        {"name": "github", "way": "claude"},
    ):
        assert accounts.does("sign_in", **given, repository="acme/shop").status == 409
    assert accounts.does("sign_in_code", name="scripted", code="x").status == 409  # nobody signs in there
    accounts.plays(link=True, code="never")
    accounts.begins("claude")
    until(lambda: accounts.going("scripted").takes_code)
    for code in ("", "two\nlines", "s3cret" * 1000):
        answer = accounts.does("sign_in_code", name="scripted", code=code)
        assert (answer.status, answer.json["field"]) == (400, "code") and "s3cret" not in answer.json["error"]


def test_two_that_end_together_are_both_saved(accounts: Accounts):
    home = accounts.home

    def saves(name: str) -> None:
        for number in range(20):
            home.save_sign_in(f"{name}{number}", "x")

    threads = [threading.Thread(target=saves, args=(name,)) for name in ("a", "b", "c")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(home.sign_ins()) == 2 + 60
