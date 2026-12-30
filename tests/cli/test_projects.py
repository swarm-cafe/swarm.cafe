"""`serve`, `check` and `login` with no project and with several, and `logout`."""

import json
import shutil
import signal
import subprocess
import urllib.request
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from tests.repo.conftest import Project
from tests.support.commands import Commands, read_until
from tests.support.projects import together
from tests.support.swarms import configure


def port_of(serving: subprocess.Popen[str]) -> int:
    """Once everything runs."""
    port = int(read_until(serving, "The website is at ").rsplit(":", 1)[1])
    read_until(serving, "is running")
    return port


def ask(port: int, what: str, given: Mapping[str, Any]) -> Any:
    """On the website."""
    asked = urllib.request.Request(f"http://127.0.0.1:{port}/api/{what}", json.dumps(given).encode())
    with urllib.request.urlopen(asked, timeout=60) as answer:
        return json.load(answer)


# ---- starting and checking ------------------------------------------------------------------------------------------


@pytest.mark.rule("R1.2-1")
def test_serve_without_a_project(swarmcafe: Commands, project: Project):
    """And one can be added while it runs."""
    project.save({"verify.sh": "true"}, "a whole suite")
    swarmcafe.configure(None)
    swarmcafe.home().save_sign_in("scripted", "right")
    with swarmcafe.serving() as serving:
        port = port_of(serving)
        given = {"repositories": [{"address": project.address, "branch": "main"}], "name": None}
        assert ask(port, "add", given)["project"] == "project"
        read_until(serving, "for you: ")
        serving.send_signal(signal.SIGINT)
        assert serving.wait(60) == 0


@pytest.mark.rule("R1.2-1")
def test_serve_without_an_account(swarmcafe: Commands, project: Project):
    swarmcafe.configure(project.address)
    project.save({"verify.sh": "true"}, "a whole suite")
    said = swarmcafe.start()
    assert (said.code, said.err) == (0, "") and "Sign in under Settings, Accounts" in swarmcafe.told()
    assert "The project shop doesn't run" not in said.out


@pytest.mark.rule("R1.2-6")
def test_serve_without_docker_is_refused(ready: Commands):
    ready.machine().wrong = ["Docker: it isn't running. Start Docker"]
    said = ready("serve")
    assert said.code == 1 and "Docker: it isn't running. Start Docker" in said.err
    assert not ready.home().shared_database.exists()


@pytest.mark.rule("R1.1-3")
def test_check_goes_through_all_projects(ready: Commands, project: Project):
    configure(ready.home(), "git://127.0.0.1:9/api.git", name="api", main_branch=7)
    said = ready("check")
    assert said.code == 1
    api, shop = said.out.split("The project shop:")
    assert "The project api:" in api and "api/project.yaml: repositories[0].branch: 7" in api
    assert "project: ready" in shop and "tools: ready" in shop
    shutil.rmtree(ready.home().settings / "api")
    assert ready("check").code == 0


def test_check_without_a_project_is_no_failure(swarmcafe: Commands):
    swarmcafe.configure(None)
    said = swarmcafe("check")
    how = 'Add one on the website, which "swarmcafe serve" starts'
    assert said.code == 0 and f"project: there is none. {how}" in said.out


# ---- the accounts ---------------------------------------------------------------------------------------------------


@pytest.mark.rule("R1.2-5")
def test_login_works_while_it_runs(swarmcafe: Commands, project: Project):
    """And then the work begins."""
    swarmcafe.configure(project.address)
    project.save({"verify.sh": "true"}, "a whole suite")
    with swarmcafe.serving() as serving:
        port = port_of(serving)
        place = {"channel": "help", "thread": None, "ticket": None}
        given = {"project": None, "place": place, "text": "What is an epic?", "id": uuid.uuid4().hex, "replaces": None}
        ask(port, "post", given)
        assert swarmcafe("login", "scripted", stdin="right").code == 0
        while "Fine" not in swarmcafe.told():
            assert serving.poll() is None
        serving.send_signal(signal.SIGINT)
        assert serving.wait(60) == 0


@pytest.mark.rule("R1.2-5")
def test_logout(tmp_path: Path):
    """Nobody starts to work with it any more, and that counts at once."""
    with together(tmp_path, "shop") as there:
        swarmcafe = Commands(there.root / "home")
        assert "The sign-in for scripted is removed" in swarmcafe("logout", "scripted").out
        assert there.home.sign_in("scripted") is None and there.home.sign_in("other") is not None
        message = there.asks("What is an epic?")
        there.until(lambda: len(there.thread(message)) == 2)
        assert "no account is connected for scripted" in there.thread(message)[1][1]
        said = swarmcafe("logout", "scripted")
    assert said.code == 1 and "no account is connected for scripted, only other" in said.err


def test_logout_from_github(swarmcafe: Commands):
    """One app for each owner, or all of it."""
    swarmcafe.configure(None)
    home = swarmcafe.home()
    for name in ("scripted", "github", "github:acme", "github:globex"):
        home.save_sign_in(name, "{}")
    assert "github:acme is removed" in swarmcafe("logout", "github", "Acme/shop").out
    assert list(home.sign_ins()) == ["scripted", "github", "github:globex"]
    said = swarmcafe("logout", "github", "acme/shop")
    assert said.code == 1 and "no account is connected for what acme has on GitHub" in said.err
    assert swarmcafe("logout", "github").code == 0 and list(home.sign_ins()) == ["scripted"]
    for words in (("my-token",), ("scripted", "my-token"), ("github", "my-token")):
        said = swarmcafe("logout", *words)
        assert said.code == 1 and "my-token" not in said.out + said.err
