"""Projects that can't start now, for a reason that passes while the swarm runs. You're told once."""

import json
import os
from collections.abc import Generator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import pytest

from swarm_cafe.repo.git import Git
from swarm_cafe.website.pages.accounts import accounts_shown
from swarm_cafe.website.pages.read import Read
from tests.support.fake_github import FakeGitHub
from tests.support.projects import Together, running
from tests.support.swarms import HAND_IN, SECRET

BOTH = ("api", "shop")
OPEN = {"api": "ready", "shop": "ready"}
OUT = {"api": "wrong", "shop": "wrong"}
WORKS = "The sign-in for GitHub works again, so everything goes on."


class OnGitHub:
    """Two projects there, with your own account. `gh` is a stand-in, so the real one never runs."""

    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch):
        programs = folder / "programs"
        programs.mkdir()
        self._token = programs / "token"
        (programs / "gh").write_text(f"#!/bin/sh\ncat '{self._token}'\n")
        (programs / "gh").chmod(0o755)
        monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{os.environ['PATH']}")
        self.there = Together(folder)
        for name in BOTH:
            address = f"https://github.com/acme/{name}"
            self.there.add(name, repositories=[{"name": name, "address": address, "branch": "main"}])
        first, second = (Git(self.there.projects[name].path / ".git") for name in BOTH)
        self.github = FakeGitHub(first, "acme/api")
        self.both = (self.github, self.github.also(second, "acme/shop"))
        self.there.github = self.github.url
        self.sign_in(self.github.token)

    def sign_in(self, token: str) -> None:
        self._token.write_text(token)
        self.there.home.save_sign_in("github", '{"way": "account"}')

    def sign_out(self) -> None:
        others = {name: SECRET for name in ("scripted", "other")}
        (self.there.home.folder / "sign-ins.json").write_text(json.dumps(others))

    def is_refused(self) -> None:
        """From now on GitHub takes another token."""
        self.github.token = "a-new-token"

    def is_away(self, away: bool) -> None:
        for one in self.both:
            one.away = away

    def may(self, scopes: str) -> None:
        """What GitHub says that the token may do."""
        for one in self.both:
            one.scopes = scopes

    @contextmanager
    def fetched(self) -> Generator[None]:
        """Both have their code, and the swarm is stopped inside."""
        self.there.close()
        yield
        self.there.open()


@pytest.fixture
def on_github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[OnGitHub]:
    there = OnGitHub(tmp_path, monkeypatch)
    with there.github:
        yield there


# ---- the sign-in for GitHub -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["refused", "missing"])
def test_projects_that_have_their_code_start_without_a_sign_in(on_github: OnGitHub, how: str):
    with running(on_github.there) as there:
        assert there.states() == OPEN and there.told() == []
        with on_github.fetched():
            on_github.is_refused() if how == "refused" else on_github.sign_out()
        assert there.states() == OPEN
        there.tick()
        there.tick()
        (told,) = there.told()
        assert told.startswith("The sign-in for GitHub doesn't work") and "Sign in under Settings, Accounts" in told
        there.restart()
        there.tick()
        assert there.states() == OPEN and there.told() == [told]

        on_github.sign_in(on_github.github.token)
        for name in BOTH:
            there[name].epic(f"echo 1 > one\n{HAND_IN}")  # it begins with the newest main
        there.until(lambda: len(there.told()) == 2)
        assert there.told() == [told, WORKS]


def test_github_refuses_the_new_sign_in_too(on_github: OnGitHub):
    """It's the same outage, which you know from `#help`. The accounts say so again once the new one was tried."""
    on_github.is_refused()

    def wrong() -> str | None:
        with Read(there.home, there.clock(), in_use=there.outer.in_use) as read:
            return accounts_shown(read).github_wrong

    with running(on_github.there) as there:
        there.tick()
        there.until(lambda: not there.works)
        (told,) = there.told()
        assert wrong() is not None
        there.clock.ahead += timedelta(minutes=1)
        there.home.save_sign_in("github", json.dumps({"way": "account", "since": there.clock().isoformat()}))
        assert wrong() is None  # nobody has tried it yet
        there.clock.ahead += timedelta(minutes=6)
        there.until(lambda: wrong() is not None)
        assert "Sign in again" in (wrong() or "") and there.told() == [told]
        on_github.sign_in(on_github.github.token)
        there.until(lambda: there.states() == OPEN and len(there.told()) == 2)
        assert there.told() == [told, WORKS] and wrong() is None


def test_a_damaged_file_with_the_sign_ins_is_told_once(on_github: OnGitHub):
    """GitHub's is in it too, but the message about the file says all that there is to do."""
    with running(on_github.there) as there:
        file = there.home.folder / "sign-ins.json"
        right = file.read_text()
        with on_github.fetched():
            file.write_text("{")
        for _ in range(3):
            there.clock.ahead += timedelta(minutes=6)
            there.until(lambda: not there.tick())
        (told,) = there.told()
        assert "sign-ins.json" in told and "Nobody can work until then" in told
        file.write_text(right)
        for name in BOTH:
            there[name].epic(f"echo 1 > one\n{HAND_IN}")
        there.until(lambda: not there.outer.refused().services)
        assert there.told() == [told]


@pytest.mark.parametrize("how", ["refused", "missing"])
def test_the_first_start_waits_for_a_sign_in(on_github: OnGitHub, how: str):
    """It's renewed while the swarm runs, and counts at once."""
    on_github.is_refused() if how == "refused" else on_github.sign_out()
    with running(on_github.there) as there:
        assert there.states() == OUT and "sign-in" in (there.shown("shop").why or "")
        there.tick()
        there.clock.ahead += timedelta(minutes=6)  # it's tried again, and that is no news
        there.tick()
        there.until(lambda: not there.works)
        (told,) = there.told()
        assert told.startswith("The sign-in for GitHub doesn't work") and there.states() == OUT
        on_github.sign_in(on_github.github.token)
        there.until(lambda: there.states() == OPEN and len(there.told()) == 2)
        assert there.told() == [told, WORKS]


def test_the_first_start_waits_for_github(on_github: OnGitHub):
    on_github.is_away(True)
    with running(on_github.there) as there:
        there.tick()
        assert there.states() == OUT and there.told() == []  # it can be over in a moment
        there.clock.ahead += timedelta(minutes=11)
        there.until(lambda: there.told())
        (told,) = there.told()
        assert told.startswith("GitHub can't be reached since ")
        on_github.is_away(False)
        there.clock.ahead += timedelta(minutes=6)
        there.until(lambda: there.states() == OPEN and len(there.told()) == 2)
        assert there.told() == [told, "GitHub can be reached again, so everything goes on."]


def test_an_account_without_the_right_for_workflows(on_github: OnGitHub):
    """Nobody would notice before a branch is pushed, so they wait although they have their code."""
    with running(on_github.there) as there:
        with on_github.fetched():
            on_github.may("repo")
        there.tick()
        (told,) = there.told()
        assert there.states() == OUT and "Sign in under Settings, Accounts" in told and "gh auth" not in told
        on_github.may("repo, workflow")
        there.clock.ahead += timedelta(minutes=6)
        there.until(lambda: there.states() == OPEN and len(there.told()) == 2)
        assert there.told() == [told, WORKS]


def test_one_repository_that_the_account_may_not_write_to(on_github: OnGitHub):
    """That is about one project, so the other one works."""
    on_github.github.person(on_github.github.me, "read")
    with running(on_github.there) as there:
        there.tick()
        (told,) = there.told()
        assert there.states() == {"api": "wrong", "shop": "ready"}
        assert told.startswith("The project api doesn't run") and "may not write to acme/api" in told
        assert "The swarm tries it again by itself" in told
        on_github.github.person(on_github.github.me, "write")
        there.clock.ahead += timedelta(minutes=6)
        there.until(lambda: there.states() == OPEN)
        assert there.told() == [told]


# ---- what else can pass ---------------------------------------------------------------------------------------------


def test_a_change_in_the_project_puts_it_right(tmp_path: Path):
    """What is wrong there is told once, however often it's tried. What is wrong in the settings waits for a start."""
    there = Together(tmp_path)
    there.add("api")
    shop = there.add("shop", main_branch="next")
    settings = there.home.project("api").settings / "project.yaml"
    right = settings.read_text()
    settings.write_text(right.replace("protected:", "protectde:"))
    with running(there):
        there.tick()
        about_api, about_shop = there.told()
        assert there.states() == OUT
        assert "there is no branch next" in about_shop and "The swarm tries it again by itself" in about_shop
        assert "protectde" in about_api and "The next start tries it again" in about_api
        for _ in range(3):
            there.clock.ahead += timedelta(minutes=6)
            there.tick()
            there.until(lambda: not there.works)
        assert there.told() == [about_api, about_shop] and there.states() == OUT

        settings.write_text(right)
        shop.git("branch", "next")
        there.clock.ahead += timedelta(minutes=6)
        there.until(lambda: there.states()["shop"] == "ready")
        assert there.states()["api"] == "wrong" and there.told() == [about_api, about_shop]


def test_an_archived_one_is_not_tried_again(on_github: OnGitHub):
    on_github.is_refused()
    with running(on_github.there) as there:
        there.tick()
        there.outer.archive("shop")
        on_github.sign_in(on_github.github.token)
        there.until(lambda: there.states()["api"] == "ready")
        there.until_settled("shop")
        assert there.states() == {"api": "ready", "shop": "archived"}
