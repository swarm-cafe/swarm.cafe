"""`swarmcafe login github`, with a fake GitHub, a stand-in for `gh`, and a test as the browser."""

import html
import json
import re
import shutil
import socket
import stat
import sys
import threading
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

import pytest

from swarm_cafe.connectors import github_login
from swarm_cafe.connectors.github_api import Anybody, AppApi
from swarm_cafe.repo.central import github_repository
from swarm_cafe.repo.git import Git
from tests.support.commands import Commands, Ended, Screen, Terminal, ctrl_c
from tests.support.fake_github import FakeGitHub, nowhere

LINK = "https://github.com/apps/swarm-cafe-1a2b/installations/new"
GH = """#!{python}
import json, pathlib, sys
here = pathlib.Path(__file__).parent
with (here / "ran").open("a") as ran:
    ran.write(" ".join(sys.argv[1:]) + "\\n")
token = here / "token"
if sys.argv[1:3] == ["auth", "login"] and (here / "agrees").exists():
    token.write_text((here / "agrees").read_text())
elif sys.argv[1:3] == ["auth", "token"] and token.exists():
    print(token.read_text())
else:
    sys.exit("no oauth token found for github.com")
"""


class Stay(HTTPRedirectHandler):
    def redirect_request(self, *_: Any, **__: Any) -> None:
        return None


def get(url: str) -> tuple[int, str, str]:
    """The number of the answer, its text, and where it leads."""
    try:
        with build_opener(Stay).open(url, timeout=5) as answer:
            return answer.status, answer.read().decode(), ""
    except HTTPError as error:
        with error:
            return error.code, error.read().decode(), error.headers.get("Location", "")


class There:
    def __init__(self, swarmcafe: Commands, fake: FakeGitHub, programs: Path):
        self.swarmcafe = swarmcafe
        self.fake = fake
        self.programs = programs
        self.terminal = Terminal()
        self.page = ""
        self.failed: list[BaseException] = []
        swarmcafe.github = fake.url
        self.project("git@github.com:acme/shop.git")

    def project(self, address: str | None) -> None:
        self.swarmcafe.configure(address)

    def login(self, way: str, browser: Callable[[], object] | None = None, repository: str | None = None) -> Ended:
        """`browser`: what somebody does there once the page is there. Its address is `page` then."""
        self.page = ""
        self.terminal.type(f"{way}\n")
        threads: list[threading.Thread] = []

        def open_it() -> None:
            def look() -> None:
                try:
                    (browser or (lambda: None))()
                except BaseException as error:
                    self.failed.append(error)

            threads.append(threading.Thread(target=look))
            threads[-1].start()

        screen = Screen.write

        def write(there: Screen, text: str) -> int:
            if not self.page and (found := re.search(r"http://localhost:\d+/", text)):
                self.page = found[0]
                open_it()
            return screen(there, text)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(Screen, "write", write)
            said = self.swarmcafe("login", "github", *([repository] if repository else []), stdin=self.terminal.stdin)
        for thread in threads:
            thread.join()
        assert self.failed == []
        return said

    def form(self) -> tuple[str, str, dict[str, Any]]:
        """Where it goes, its state, and the manifest."""
        _, text, _ = get(f"{self.page}ready")
        action = urlsplit(html.unescape(re.findall(r'<form method="post" action="([^"]+)"', text)[0]))
        manifest = json.loads(html.unescape(re.findall(r'name="manifest" value="([^"]+)"', text)[0]))
        return action._replace(query="").geturl(), parse_qs(action.query)["state"][0], manifest

    def agree(self) -> None:
        """Creates the app, and installs it."""
        _, state, _ = self.form()
        assert get(f"{self.page}created?code={self.fake.code}&state={state}")[::2] == (302, LINK)
        self.fake.installed = True
        assert get(f"{self.page}installed?installation_id=9")[0] == 200

    @property
    def saved(self) -> Any:
        """The last one."""
        there = self.swarmcafe.home().sign_ins()
        found = [json.loads(secret) for name, secret in there.items() if name.startswith("github")]
        return found[-1] if found else None

    @property
    def names(self) -> list[str]:
        return list(self.swarmcafe.home().sign_ins())

    @property
    def ran(self) -> list[str]:
        file = self.programs / "ran"
        return file.read_text().splitlines() if file.exists() else []


@pytest.fixture
def there(swarmcafe: Commands, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[There]:
    programs = tmp_path / "programs"
    programs.mkdir()
    (programs / "gh").write_text(GH.format(python=sys.executable))
    (programs / "gh").chmod(0o755)
    git = shutil.which("git")
    assert git is not None
    (programs / "git").symlink_to(git)
    with FakeGitHub(Git(tmp_path / "there.git")) as fake:
        monkeypatch.setenv("PATH", str(programs))  # nothing else, so the real `gh` never runs
        monkeypatch.delenv("SSH_CONNECTION", raising=False)
        monkeypatch.setattr(github_login, "LIMIT", 10.0)
        monkeypatch.setattr(github_login, "_BETWEEN", 0.05)
        there = There(swarmcafe, fake, programs)
        try:
            yield there
        finally:
            there.terminal.close()


# ---- as an app ------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R1.1-1")
def test_an_app_is_made_installed_and_saved(there: There):
    said = there.login("", there.agree)  # it's the first way, so Enter is enough
    assert (said.code, said.err) == (0, "") and "works, and it's saved" in said.out
    assert there.saved.keys() == {"way", "id", "slug", "client_id", "pem", "since"} and there.saved["way"] == "app"
    file = there.swarmcafe.home().folder / "sign-ins.json"
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert "PRIVATE KEY" not in said.out and "app-token" not in said.out


def test_the_page_sends_you_to_github_first(there: There):
    def browser() -> None:
        _, text, _ = get(there.page)
        (link,) = re.findall(r'href="(https://github\.com/login[^"]*)"', text)
        assert parse_qs(urlsplit(html.unescape(link)).query)["return_to"] == [f"{there.page}ready"]
        assert "<form" not in text and "manifest" not in text
        assert get(f"{there.page}else")[0] == 404
        there.agree()

    assert there.login("1", browser).code == 0


@pytest.mark.parametrize("organization", [True, False])
def test_the_manifest(there: There, organization: bool):
    there.fake.organization = organization

    def browser() -> None:
        action, _, manifest = there.form()
        where = "/organizations/acme" if organization else ""
        assert action == f"https://github.com{where}/settings/apps/new"
        rights = manifest["default_permissions"]
        write = {"contents", "pull_requests", "workflows", "actions"}
        read = {"checks", "statuses", "metadata", "administration"}
        assert rights == dict.fromkeys(write, "write") | dict.fromkeys(read, "read")
        assert manifest["public"] is False
        assert manifest["name"].startswith("swarm-cafe-") and len(manifest["name"]) <= 34  # GitHub takes no more
        assert manifest["redirect_url"] == f"{there.page}created" and manifest["setup_url"] == f"{there.page}installed"
        there.agree()

    assert there.login("app", browser).code == 0


def test_a_wrong_state_is_refused(there: There, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(github_login, "LIMIT", 1.0)

    def browser() -> None:
        for given in ("", f"?code={there.fake.code}", f"?code={there.fake.code}&state=wrong", "?code=c&state=%C3%A9"):
            assert get(f"{there.page}created{given}")[0] == 404
        port = urlsplit(there.page).port
        assert port
        with pytest.raises(OSError):  # another address of this machine
            socket.create_connection(("127.0.0.2", port), timeout=1).close()

    said = there.login("1", browser)
    assert said.code == 1 and "Run `swarmcafe login github`" in said.err
    assert there.saved is None and there.fake.app is None


def test_a_code_that_github_refuses(there: There):
    def browser() -> None:
        _, state, _ = there.form()
        status, text, _ = get(f"{there.page}created?code=0ther&state={state}")
        assert status == 502 and "Not Found" in text

    said = there.login("1", browser)
    assert said.code == 1 and "Not Found" in said.err and there.saved is None


def test_github_is_away_when_the_browser_comes_back(there: There, monkeypatch: pytest.MonkeyPatch):
    """The code is still good then, so it's said nowhere."""
    pages: list[str] = []

    def browser() -> None:
        _, state, _ = there.form()
        monkeypatch.setattr(github_login, "Anybody", lambda _: Anybody(nowhere()))  # pyright: ignore[reportUnknownLambdaType]
        status, text, _ = get(f"{there.page}created?code=unused-c0de&state={state}")
        assert status == 502
        pages.append(text)

    said = there.login("1", browser)
    assert said.code == 1 and "GitHub can't be reached" in said.err and there.saved is None
    assert "unused-c0de" not in said.out + said.err + pages[0]


def test_the_sign_ins_are_damaged_when_the_browser_comes_back(there: There):
    def browser() -> None:
        _, state, _ = there.form()
        (there.swarmcafe.home().folder / "sign-ins.json").write_text("{")
        status, text, _ = get(f"{there.page}created?code={there.fake.code}&state={state}")
        assert status == 502 and "sign-ins.json is damaged" in text

    said = there.login("1", browser)
    assert said.code == 1 and "couldn't be saved" in said.err and "`swarmcafe login <provider>`" in said.err


def test_over_ssh_it_says_how_to_get_there(there: There, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SSH_CONNECTION", "10.0.0.2 50000 10.0.0.1 2222")
    said = there.login("1", there.agree)
    port = urlsplit(there.page).port
    assert said.code == 0 and f"ssh -L {port}:localhost:{port} -p 2222 " in said.out and "@10.0.0.1" in said.out


def test_without_ssh_it_doesnt(there: There):
    assert "ssh" not in there.login("1", there.agree).out


def test_the_app_isnt_installed_for_the_repository(there: There, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(github_login, "LIMIT", 1.5)

    def browser() -> None:
        _, state, _ = there.form()
        get(f"{there.page}created?code={there.fake.code}&state={state}")
        get(f"{there.page}installed")

    said = there.login("1", browser)
    assert said.code == 1 and "isn't installed for acme/shop" in said.err and LINK in said.err
    checked = there.swarmcafe("check")
    assert checked.code == 1 and "sign-in for github: the app" in checked.out and LINK in checked.out

    # its key is kept, so the next try takes the same app
    there.fake.installed = True
    again = there.login("1")
    assert again.code == 0 and "works, and it's saved" in again.out
    assert "used again" in again.out and "nstall" not in again.out  # there is nothing left to do
    assert "sign-in for github: ready" in there.swarmcafe("check").out


def test_an_earlier_app_that_isnt_installed_any_more(there: There, monkeypatch: pytest.MonkeyPatch):
    assert there.login("1", there.agree).code == 0
    there.fake.installed = False
    monkeypatch.setattr(github_login, "LIMIT", 0.2)
    said = there.login("1")
    assert said.code == 1 and "isn't installed for acme/shop" in said.out and LINK in said.out
    assert "if GitHub doesn't ask you" not in said.out  # no page is open


def test_an_app_of_somebody_else_isnt_taken_again(there: There):
    assert there.login("1", there.agree).code == 0
    first = there.saved
    there.fake.app, there.fake.installed = None, False  # it was deleted there
    assert there.login("1", there.agree).code == 0
    assert there.page and there.saved["pem"] != first["pem"]


def and_then_it_is_gone(there: There, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """Somebody disconnects the app while GitHub says whose it is."""
    asks = AppApi.owner

    def owner(api: AppApi) -> str:
        found = asks(api)
        there.swarmcafe.home().remove_sign_ins([name])
        return found

    monkeypatch.setattr(AppApi, "owner", owner)


@pytest.mark.parametrize("name", ["github:acme", "github"])  # the other one is from when there was only one app
def test_an_earlier_app_that_is_disconnected_meanwhile_is_not_saved_again(
    there: There, monkeypatch: pytest.MonkeyPatch, name: str
):
    assert there.login("1", there.agree).code == 0
    app = there.swarmcafe.home().sign_ins()["github:acme"]
    (there.swarmcafe.home().folder / "sign-ins.json").write_text(json.dumps({name: app}))
    and_then_it_is_gone(there, monkeypatch, name)
    said = there.login("1")
    assert said.code == 1 and "the app was disconnected while it was tried" in said.err and there.names == []


def test_an_earlier_app_is_tried_although_your_account_was_used_last(there: There, monkeypatch: pytest.MonkeyPatch):
    """What you sign in with is what is tried, and not the other one that is saved."""
    assert there.login("1", there.agree).code == 0
    (there.programs / "token").write_text(there.fake.token)
    assert there.login("2").code == 0
    there.fake.installed = False
    monkeypatch.setattr(github_login, "LIMIT", 0.2)
    said = there.login("1")
    assert said.code == 1 and "isn't installed for acme/shop" in said.out


def test_ctrl_c_ends_it(there: There):
    said = there.login("1", ctrl_c)
    assert said.code == 130 and there.saved is None


# ---- with your own account ------------------------------------------------------------------------------------------


@pytest.mark.rule("R1.1-1")
def test_your_own_account(there: There):
    (there.programs / "agrees").write_text(there.fake.token)
    said = there.login("2")
    assert said.code == 0 and "can't approve" in said.out
    assert [line.split(" --")[0] for line in there.ran] == ["auth token", "auth login", "auth token"]
    assert there.saved["way"] == "account"
    assert there.fake.token not in said.out + (there.swarmcafe.home().folder / "sign-ins.json").read_text()

    (there.programs / "ran").unlink()
    assert there.login("account").code == 0
    assert not any("login" in line for line in there.ran)  # it's signed in already
    assert "sign-in for github: ready" in there.swarmcafe("check").out


def test_nobody_agrees_for_the_account(there: There):
    said = there.login("2")
    assert said.code == 1 and "`gh auth login`" in said.err and there.saved is None


def test_an_account_that_may_not_write(there: There):
    (there.programs / "token").write_text(there.fake.token)
    there.fake.person(there.fake.me, "read")
    said = there.login("2")
    assert said.code == 1 and "may not write to acme/shop" in said.err and there.saved is None


def test_an_account_that_may_not_change_the_ci(there: There):
    (there.programs / "token").write_text(there.fake.token)
    there.fake.scopes = "gist, repo"
    said = there.login("2")
    assert said.code == 1 and there.saved is None
    assert "`gh auth refresh --scopes workflow`" in said.err and "Then run `swarmcafe login github` again" in said.err
    there.fake.scopes = "gist, repo, workflow"
    assert there.login("2").code == 0


def test_gh_has_a_token_that_github_refuses(there: There):
    (there.programs / "token").write_text("a-revoked-one")
    said = there.login("2")
    assert said.code == 1 and "Sign in again with `gh auth login`" in said.err and there.saved is None
    assert not any("login" in line for line in there.ran)


def test_without_gh_it_says_how_to_install_it(there: There):
    (there.programs / "gh").unlink()
    said = there.login("2")
    assert said.code == 1 and "https://cli.github.com" in said.err and there.saved is None


# ---- both -----------------------------------------------------------------------------------------------------------


def test_it_asks_again_for_a_way_that_isnt_there(there: There):
    (there.programs / "token").write_text(there.fake.token)
    said = there.login("3\n2")
    assert said.code == 0 and said.out.count("Type 1 or 2") == 2


@pytest.mark.rule("R1.1-5")
def test_what_it_needs_first(there: There):
    said = there.swarmcafe("login", "github", stdin="a-token")
    assert said.code == 1 and "at a terminal" in said.err and "standard input" not in said.err
    said = there.login("1", repository="nobody/shop")
    assert said.code == 1 and "nobody is named nobody" in said.err
    said = there.swarmcafe("login", "github", "ghp_secret", stdin=there.terminal.stdin)
    assert said.code == 1 and "owner/name" in said.err and "ghp_secret" not in said.err + said.out
    assert there.saved is None


@pytest.mark.parametrize("address", [None, "https://example.com/team/shop.git"])
def test_an_app_needs_no_project(there: There, address: str | None):
    """You sign in before you add the first one, so it asks for whom the app is."""
    there.project(address)
    said = there.login("1\nsomething\nhttps://github.com/acme/shop", there.agree)
    assert said.code == 0 and said.out.count("owner/name") == 2 and "Which one is it for?" in said.out
    assert there.names == ["github:acme"]


def test_your_own_account_needs_no_project(there: There):
    there.project(None)
    (there.programs / "token").write_text(there.fake.token)
    said = there.login("2")
    assert said.code == 0 and "Which one is it for?" not in said.out and there.saved["way"] == "account"


def test_a_revoked_token_is_found_without_a_project(there: There):
    there.project(None)
    (there.programs / "token").write_text("a-revoked-one")
    said = there.login("2")
    assert said.code == 1 and "GitHub doesn't accept the sign-in any more" in said.err and there.saved is None
    assert "a-revoked-one" not in said.out + said.err


@pytest.mark.rule("R9.1-9")
def test_an_app_for_a_second_owner(there: There):
    assert there.login("1", there.agree).code == 0
    first = there.saved
    there.fake.repository, there.fake.app_owner = "globex/library", "globex"
    there.fake.app, there.fake.installed = None, False
    said = there.login("1", there.agree, "globex/library")
    assert said.code == 0 and "used again" not in said.out
    assert there.names == ["github:acme", "github:globex"] and there.saved["pem"] != first["pem"]
    assert json.loads(there.swarmcafe.home().sign_ins()["github:acme"]) == first


def test_your_own_account_keeps_the_app_of_step_6(there: There):
    """Its key is on this machine only, and it was saved where the account is now."""
    assert there.login("1", there.agree).code == 0
    app = there.swarmcafe.home().sign_ins()["github:acme"]
    (there.swarmcafe.home().folder / "sign-ins.json").write_text(json.dumps({"github": app}))
    (there.programs / "token").write_text(there.fake.token)
    said = there.login("2")
    assert said.code == 0 and "where an app was: for acme" in said.out
    saved = there.swarmcafe.home().sign_ins()
    assert saved["github:acme"] == app and json.loads(saved["github"])["way"] == "account"
    again = there.login("1")
    assert again.code == 0 and "used again" in again.out and there.saved["way"] == "app"


def test_the_app_of_step_6_is_disconnected_while_your_own_account_takes_its_place(
    there: There, monkeypatch: pytest.MonkeyPatch
):
    assert there.login("1", there.agree).code == 0
    app = there.swarmcafe.home().sign_ins()["github:acme"]
    (there.swarmcafe.home().folder / "sign-ins.json").write_text(json.dumps({"github": app}))
    (there.programs / "token").write_text(there.fake.token)
    and_then_it_is_gone(there, monkeypatch, "github")
    assert there.login("2").code == 0
    assert there.names == ["github"] and there.saved["way"] == "account"


def test_check_without_a_sign_in_and_without_github(there: There):
    said = there.swarmcafe("check")
    assert "sign-in for github: there is none. Run `swarmcafe login github`" in said.out
    there.login("1", there.agree)
    there.fake.away = True
    said = there.swarmcafe("check")
    assert "sign-in for github: ready, but it couldn't be tried now: GitHub can't be reached" in said.out


@pytest.mark.parametrize(
    "address",
    [
        "https://github.com/acme/shop",
        "https://github.com/acme/shop.git",
        "https://GitHub.com/acme/shop/",
        "git@github.com:acme/shop.git",
        "ssh://git@github.com/acme/shop.git",
        "ssh://git@ssh.github.com:443/acme/shop.git",
    ],
)
def test_addresses_on_github(address: str):
    assert github_repository(address) == "acme/shop"


@pytest.mark.parametrize(
    "address",
    [
        "/home/me/github.com/acme/shop",
        "https://github.com.example.com/acme/shop",
        "https://example.com/github.com/acme/shop",
        "git@gitlab.com:acme/shop.git",
        "https://github.com/acme",
        "https://github.com/acme/shop/tree/main",
    ],
)
def test_other_addresses(address: str):
    assert github_repository(address) is None
