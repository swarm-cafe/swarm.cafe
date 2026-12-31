"""`login` without a terminal, `check` and `remove`, and what all commands refuse."""

import os
import re
import shutil
import signal
import sqlite3
import stat
import subprocess
from collections.abc import Callable, Generator
from contextlib import closing
from itertools import takewhile
from pathlib import Path

import pytest
import yaml

from checks import stamp
from swarm_cafe.cli import main
from swarm_cafe.projects.settings import read_shared
from swarm_cafe.projects.store import ProjectState, shared_store
from swarm_cafe.providers import REAL
from swarm_cafe.repo.git import Git
from swarm_cafe.runner.containers import Job
from swarm_cafe.runner.machine import machine_of
from swarm_cafe.settings import SHARED
from swarm_cafe.store.db import Store, take_lock
from tests.repo.conftest import Project
from tests.support.commands import Commands, ctrl_c
from tests.support.fake_github import FakeGitHub
from tests.support.git_daemon import serve
from tests.support.swarms import SwarmUnderTest, configure


@pytest.fixture
def ready(swarmcafe: Commands, project: Project) -> Commands:
    """Nothing is missing."""
    swarmcafe.configure(project.address)
    swarmcafe.home().save_sign_in("scripted", "right")
    return swarmcafe


# ---- login ----------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R1.1-1")
def test_login_tries_the_sign_in_before_it_saves_it(swarmcafe: Commands, project: Project):
    swarmcafe.configure(project.address)
    home = swarmcafe.home()
    wrong = swarmcafe("login", "scripted", stdin="wrong\n")
    assert wrong.code == 1 and home.sign_in("scripted") is None
    assert "Authentication required" in wrong.err and "Run `swarmcafe login scripted` at a terminal" in wrong.err
    assert "Authentication required: wrong" not in wrong.err + wrong.out  # that's the token
    good = swarmcafe("login", "scripted", stdin="  right\n")
    assert good.code == 0 and good.err == ""
    assert home.sign_in("scripted") == "right" and "right" not in good.out
    (job, _) = swarmcafe.machine().jobs
    assert "wrong" not in str(job)
    assert {file.suffix for file in home.trials.iterdir()} <= {"", ".ndjson"}
    assert [file for file in home.trials.glob("auth-*") if file.is_dir()] == []


def test_login_keeps_the_old_sign_in_when_the_new_one_is_wrong(ready: Commands):
    assert ready("login", "scripted", stdin="wrong").code == 1
    assert ready.home().sign_in("scripted") == "right"


@pytest.mark.parametrize(
    ("given", "code"), [("scripted my-token", 1), ("scripted --token=my-token", 2), ("--token my-token", 2)]
)
def test_a_token_in_the_command_isnt_repeated(ready: Commands, given: str, code: int):
    said = ready("login", *given.split())
    assert said.code == code and "my-token" not in said.out + said.err
    assert re.search("never (takes )?a token", said.err)


@pytest.mark.parametrize(
    ("given", "code"), [("login my-token", 1), ("my-token", 2), ("--help=my-token", 2), ("--=my-token", 2)]
)
def test_a_token_in_the_wrong_place_isnt_repeated(ready: Commands, given: str, code: int):
    said = ready(*given.split())
    assert said.code == code and said.err != "" and "my-token" not in said.out + said.err


@pytest.mark.parametrize("command", ["auth", "chat", "tickets", "projects", "configure"])
def test_what_the_website_does_is_no_command(ready: Commands, command: str):
    said = ready(command, "scripted", stdin="another")
    assert said.code == 2 and said.out == ""
    assert "there is no such command" in said.err and "{login,logout,check,serve,remove}" in said.err
    assert ready.home().sign_in("scripted") == "right"


def test_nothing_names_a_command_that_is_gone():
    read = (".py", ".md", ".yaml", ".toml", ".sql", ".json")
    gone = re.compile(r"swarmcafe[\s\"']+(auth|chat|tickets|projects|configure)\b")
    files = [file for file in (stamp.ROOT / "src/swarm_cafe").rglob("*") if file.suffix in read]
    assert len(files) > 50 and [str(file) for file in files if gone.search(file.read_text())] == []


def test_login_needs_no_project(swarmcafe: Commands):
    swarmcafe.configure(None)
    assert swarmcafe("login", "scripted", stdin="right").code == 0


def test_login_when_the_provider_is_busy_or_used_up(ready: Commands):
    """A used-up limit belongs to somebody, so the sign-in is right. Of a busy provider nobody knows."""
    busy = ready("login", "scripted", stdin="busy")
    assert busy.code == 1 and "Overloaded" in busy.err and "again" in busy.err
    assert ready.home().sign_in("scripted") == "right"
    used_up = ready("login", "scripted", stdin="used-up")
    assert used_up.code == 0 and "limit" in used_up.out
    assert ready.home().sign_in("scripted") == "used-up"


# ---- check ----------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R1.1-3")
def test_check_says_what_is_ready_and_what_isnt(ready: Commands):
    good = ready("check")
    assert good.code == 0
    lines = [line for line in good.out.splitlines() if ": " in line]
    abouts = ["settings", "Docker", "project", "employees", "whole suite", "sign-in for scripted", "tools"]
    assert [line.split(": ")[0] for line in lines] == abouts
    assert all(": ready" in line for line in lines)
    assert ready.machine().jobs == []

    file = ready.project().settings / "project.yaml"
    file.write_text(file.read_text().replace("provider: scripted", "provider: other"))
    ready.machine().unbuildable = "no such package: jsut"
    bad = ready("check")
    assert bad.code == 1
    assert "sign-in for other: there is none. Run `swarmcafe login other`" in bad.out
    assert "no such package: jsut" in bad.out and "Docker: ready" in bad.out


def why_not(there: Commands, command: str) -> str:
    """What is wrong with the project. The swarm starts without it, and says so in `#help`."""
    if command == "check":
        said = there("check")
        assert said.code == 1
        return said.out
    said = there.start()
    assert (said.code, said.err) == (0, "") and "The project shop doesn't run" in said.out
    assert there.machine().jobs == []
    return there.told()


def lines_to_add(said: str, begin: str) -> str:
    """What is indented below the line that says so."""
    below = said[said.index(begin) :].splitlines()[1:]
    return "\n".join(takewhile(lambda line: line.startswith("  "), below)) + "\n"


@pytest.mark.parametrize("command", ["check", "serve"])
def test_roles_that_nobody_has_are_named_with_the_lines_to_add(ready: Commands, project: Project, command: str):
    ada = {"name": "CI agent", "role": "coder", "provider": "scripted", "model": "one high"}
    ready.configure(project.address, employees=[ada])
    told = why_not(ready, command)
    assert str(ready.project().settings / "project.yaml") in told
    assert "employees: nobody is product_manager, dev_lead, qa_lead, ci_agent" in told
    given = yaml.safe_load(lines_to_add(told, "employees: nobody is"))
    assert [one["role"] for one in given] == ["product_manager", "dev_lead", "qa_lead", "ci_agent"]
    ready.configure(project.address, employees=[ada, *given])  # they fit beside those that are there
    assert ready("check").code == 0


@pytest.mark.parametrize("command", ["check", "serve"])
def test_a_missing_command_for_the_whole_suite_is_told_with_the_lines_to_add(
    ready: Commands, project: Project, command: str
):
    project.git("rm", "--quiet", "swarm.yaml")  # which says that the project has all of it
    project.git("commit", "--quiet", "-m", "Not adopted")
    ready.configure(project.address, protected=[])  # only an adopted one can have such files
    told = why_not(ready, command)
    assert "verify: there is no command for it" in told
    file = ready.project().settings / "gates" / "verify"
    assert str(file) in told
    file.write_text(lines_to_add(told, "verify: there is no command for it"))
    assert ready("check").code == 0


def test_a_project_with_several_repositories_is_ready(ready: Commands, project: Project, tmp_path: Path):
    """Each of them is looked at, and the gates of all."""
    api = Project(tmp_path / "api")
    there = [{"name": "web", "address": project.address}, {"name": "api", "address": api.address}]
    ready.configure(project.address, repositories=there, protected=[])
    (ready.project().settings / "gates" / "verify").write_text("true\n")
    said = ready("check")
    assert said.code == 0
    assert f"project: ready, shop, {project.address}\n" in said.out and f"shop, {api.address}\n" in said.out
    assert "whole suite: ready, (cd web && just verify) && sh gates/verify\n" in said.out

    api.save({"swarm.yaml": "chekc: {}"}, "Adopted")
    said = ready("check")
    assert said.code == 1 and "gates: api/swarm.yaml: chekc" in said.out


def test_commits_need_somebody_whose_they_are(
    ready: Commands, project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    ready.configure(project.address, author=None)
    (tmp_path / "gitconfig").touch()
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    said = ready("check")
    assert said.code == 1 and "author: all commits are in your name, and Git doesn't know it" in said.out
    assert "Run `git config --global user.name" in said.out
    (tmp_path / "gitconfig").write_text("[user]\nname = Nora Lind\nemail = nora@example.com\n")
    assert ready("check").code == 0


def test_a_remote_that_cant_be_reached_is_only_told(ready: Commands, project: Project):
    """The swarm starts without it too, and tries it again by itself."""
    assert f"project: ready, shop, {project.address}\n" in ready("check").out
    ready.configure(NOBODY)
    said = ready("check")
    assert said.code == 0 and f"project: ready, shop, {NOBODY}, but it couldn't be tried now: " in said.out


@pytest.mark.parametrize("state", ["archived", "deleting"])
def test_check_leaves_out_what_is_archived_or_being_deleted(ready: Commands, state: ProjectState):
    """Its remote can be gone, and nobody needs its image any more."""
    home = ready.home()
    configure(home, NOBODY, name="old", main_branch=7)
    said = ready("check")
    assert said.code == 1 and "The project old:" in said.out and "The project shop:" in said.out
    with take_lock(home.shared_database, "") as lock, closing(shared_store(home, lock, ready.clock, print)) as shared:
        shared.comes_to("old", state)
    ready.machine().built.clear()
    said = ready("check")
    assert (said.code, said.err) == (0, "") and "not looked at: old\n" in said.out
    assert "The project" not in said.out and said.out.count("tools: ready") == 1  # the other one is alone now
    with closing(sqlite3.connect(home.shared_database)) as con:
        con.execute("PRAGMA user_version = 99")
    assert "The project old:" in ready("check").out  # nobody can tell, so it's looked at all


def test_check_goes_on_after_wrong_settings(ready: Commands):
    ready.configure(NOBODY, limits={"coders": 0}, main_branch=7)
    ready.machine().wrong = ["Docker: it isn't running. Start Docker"]
    said = ready("check")
    assert said.code == 1
    assert "limits.coders: 0 isn't allowed" in said.out and "repositories[0].branch: 7 isn't text" in said.out
    assert "Docker: it isn't running" in said.out


def test_a_new_namespace_gets_its_settings(tmp_path: Path, swarmcafe: Commands):
    """And is told where they are. Those are for Claude, which isn't there in these tests."""
    said = swarmcafe("check", "--namespace", "new")
    settings = tmp_path / "home" / "new" / "settings"
    assert (settings / "shared.yaml").read_text() == SHARED and str(settings) in said.out
    assert read_shared(SHARED, REAL).limits.coders == 2 and "project: there is none" in said.out


def test_check_goes_on_after_damaged_sign_ins(ready: Commands):
    damaged_sign_ins(ready)
    said = ready("check")
    assert said.code == 1 and said.err == ""
    assert "sign-in for scripted: " in said.out and "sign-ins.json is damaged" in said.out
    assert "tools: ready" in said.out


# ---- a project on GitHub --------------------------------------------------------------------------------------------


@pytest.fixture
def github(ready: Commands, project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[FakeGitHub]:
    """Everything is as `check` wants it. `gh` is a stand-in, so the real one never runs."""
    programs = tmp_path / "programs"
    programs.mkdir()
    (programs / "gh").write_text("#!/bin/sh\necho a-token\n")
    (programs / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{programs}:{os.environ['PATH']}")
    ready.home().save_sign_in("github", '{"way": "account"}')
    with FakeGitHub(Git(project.path / ".git")) as fake:
        ready.github = fake.url
        fake.strict, fake.required_checks = True, ("test",)
        on_github(ready)
        yield fake


def on_github(there: Commands, **settings: str) -> None:
    there.configure("git@github.com:acme/shop.git", "default", **settings)


@pytest.mark.usefixtures("github")
def test_a_project_on_github_is_ready(ready: Commands):
    said = ready("check")
    assert (said.code, said.err) == (0, "")
    assert "project: ready, shop, git@github.com:acme/shop.git" in said.out and "merging on GitHub: ready\n" in said.out
    assert said.out.count("merging on GitHub") == 1


@pytest.mark.usefixtures("github")
def test_a_project_on_github_is_served(ready: Commands, project: Project):
    said = ready("serve", when={"The swarm default is running": ctrl_c})
    assert (said.code, said.err) == (0, "")
    central = ready.project().repo
    fetched = subprocess.run(
        ["git", f"--git-dir={central}", "rev-parse", "origin/main"], check=True, capture_output=True, text=True
    )
    assert fetched.stdout.strip() == project.git("rev-parse", "main")


@pytest.mark.parametrize(
    ("merge", "allowed", "how"),
    [
        ("rebase", {"merge"}, "Set it to commit, or allow rebase merging in https://github.com/acme/shop/settings"),
        ("commit", {"rebase", "squash"}, "Set it to rebase, or allow merge commits in https://github.com/acme/shop"),
    ],
)
def test_a_way_to_merge_that_the_repository_doesnt_allow(
    ready: Commands, github: FakeGitHub, merge: str, allowed: set[str], how: str
):
    on_github(ready, merge=merge)
    github.methods = allowed
    for command in ("check", "serve"):
        assert f"merge: {merge} is something that acme/shop doesn't allow. {how}" in why_not(ready, command)
    github.methods = {"merge", "squash"}  # an epic is one commit, so a squash is as good as a rebase
    assert ready("check").code == 0


def test_a_main_branch_that_isnt_on_github(ready: Commands, github: FakeGitHub):
    on_github(ready, main_branch="trunk")
    said = ready("check")
    assert said.code == 1 and "branch: there is no branch trunk in acme/shop. Set it to" in said.out


def hints(there: Commands) -> list[str]:
    """Each has to say what to do, and none makes `check` fail."""
    said = there("check")
    assert said.code == 0 and "merging on GitHub: ready\n" in said.out
    return [line for line in said.out.splitlines() if line.startswith("merging on GitHub: ") and "ready" not in line]


def test_what_github_should_better_require(ready: Commands, github: FakeGitHub):
    where = "https://github.com/acme/shop/settings/rules"
    github.strict = False
    (up_to_date,) = hints(ready)
    assert "Require branches to be up to date before merging" in up_to_date and where in up_to_date
    github.strict, github.required_checks = True, ()
    (checks,) = hints(ready)
    assert "Require status checks to pass" in checks and where in checks
    assert "your machine may be all that tests" in checks
    github.required_checks, github.dismisses_stale, github.required_approvals = ("test",), True, 1
    on_github(ready, approval="merge_request")
    (approvals,) = hints(ready)
    assert "every push ends the approvals" in approvals and "turn off" in approvals and where in approvals


@pytest.mark.rule("R7.4-4")
def test_approvals_on_github_have_to_fit_the_settings(ready: Commands, github: FakeGitHub):
    """An epic never needs two kinds of approval, and never waits for one that GitHub doesn't ask for."""
    rules = "https://github.com/acme/shop/settings/rules"
    on_github(ready, approval="merge_request")
    for command in ("check", "serve"):
        (line,) = [one for one in why_not(ready, command).splitlines() if "approval: " in one]
        assert "main requires no approvals" in line and rules in line and "none or owner" in line
    github.required_approvals = 1
    assert hints(ready) == []
    on_github(ready, approval="owner")
    said = ready("check")
    (line,) = [one for one in said.out.splitlines() if "approval: " in one]
    assert said.code == 1 and "main requires approvals on GitHub" in line and "merge_request" in line and rules in line
    on_github(ready, approval="none")
    (hint,) = hints(ready)
    assert "every epic waits for them all the same" in hint and "merge_request" in hint
    github.required_approvals = 0
    assert hints(ready) == []


def test_verify_cant_only_run_in_a_ci_that_nothing_requires(ready: Commands, github: FakeGitHub):
    """Nothing would guarantee that it ran at all."""
    on_github(ready)
    file = ready.project().settings / "project.yaml"
    file.write_text(file.read_text() + "where: project\n")
    said = ready("check")
    assert said.code == 0, said.out
    github.required_checks = ()
    said = ready("check")
    assert said.code == 1 and "where: verify can't run only in the project's CI" in said.out
    assert "Require status checks to pass" in said.out and "machine" in said.out
    github.classic_protection, github.may_read_protection = True, False  # nobody can tell
    assert ready("check").code == 1


def test_what_this_sign_in_cant_see(ready: Commands, github: FakeGitHub):
    github.classic_protection, github.may_read_protection = True, False
    (said,) = hints(ready)
    assert "this sign-in can't see all that main requires" in said and "Somebody who manages the repository" in said
    assert "approval" not in said
    on_github(ready, approval="merge_request")
    (said,) = hints(ready)
    assert "at least one approval, since `approval` is merge_request" in said and "/settings/rules" in said


@pytest.mark.parametrize("where", ["elsewhere", "github"])
def test_a_project_with_lfs_on_a_machine_without_it(
    ready: Commands, project: Project, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, where: str
):
    if where == "github":
        request.getfixturevalue("github")
    there = shutil.which
    monkeypatch.setattr("shutil.which", lambda name: None if name == "git-lfs" else there(name))
    said = ready("check")
    assert said.code == 0 and "LFS" not in said.out
    project.save({".gitattributes": "*.png filter=lfs\n"}, "Pictures")
    for command in ("check", "serve"):
        told = why_not(ready, command)
        assert ": it keeps files in Git LFS" in told and "sudo apt install git-lfs" in told
    monkeypatch.undo()
    if where == "elsewhere":
        said = ready("check")
        assert said.code == 0 and "LFS" not in said.out


def test_check_while_github_is_away(ready: Commands, github: FakeGitHub):
    github.away = True
    said = ready("check")
    assert said.code == 0 and "merging on GitHub: ready, but it couldn't be tried now" in said.out


# ---- refusals -------------------------------------------------------------------------------------------------------


def no_project(there: Commands) -> None:
    there.configure(None)


NOBODY = "git://127.0.0.1:9/shop.git"  # no server is there


def a_folder(there: Commands) -> None:
    there.configure(str(there.root.parent / "project"))


def no_branch(there: Commands) -> None:
    there.configure(serve(there.root.parent / "project" / ".git"), main_branch="develop")


def only_reading(there: Commands) -> None:
    there.configure(serve(there.root.parent / "project" / ".git", pushing=False))


def no_docker(there: Commands) -> None:
    there.machine().wrong = ["Docker: it isn't running. Start Docker"]


def no_sign_in(there: Commands) -> None:
    (there.home().folder / "sign-ins.json").unlink()


def damaged_sign_ins(there: Commands) -> None:
    (there.home().folder / "sign-ins.json").write_text('{"scripted": "right')


def wrong_settings(there: Commands) -> None:
    there.configure(NOBODY, limits={"coders": 0})


def cache_over_the_worktrees(there: Commands) -> None:
    there.configure(NOBODY, tools={"caches": {str(there.home().root): "x"}})


def no_text(there: Commands) -> None:
    (there.project().settings / "project.yaml").write_bytes(b"project: \xff\xfe")


def other_tables(there: Commands) -> None:
    """From before step 4."""
    with Store.open(there.project().database) as store, store.transaction() as con:
        con.execute("PRAGMA user_version = 12345678")


def nothing(there: Commands) -> None:
    pass


CASES: list[tuple[Callable[[Commands], None], str, str, str]] = [
    (no_docker, "serve", "Docker: it isn't running", "Start Docker"),
    (no_docker, "login scripted", "Docker: it isn't running", "Start Docker"),
    (damaged_sign_ins, "login scripted", "sign-ins.json is damaged", "Remove it"),
    (wrong_settings, "serve", "limits.coders: 0 isn't allowed", "it has to be 1 or more"),
    (nothing, "login nobody", "there is no such provider", "only scripted, other"),
    (nothing, "login scripted", "there was no token on standard input", "Run `swarmcafe login scripted` at a terminal"),
    (nothing, "serve --namespace a/b", "'a/b' can't be the name of a namespace", "Use letters, digits"),
    (nothing, "remove --namespace x", "there is no namespace x", "There is default"),
    (nothing, "dance", "there is no such command", "{login,logout,check,serve,remove}"),
    (nothing, "check now", "more than `check` takes", "usage: swarmcafe"),
    (nothing, "", "are required: command", "usage: swarmcafe"),
]


@pytest.mark.rule("R1.1-5")
@pytest.mark.parametrize("case", CASES, ids=[f"{case[0].__name__}-{case[1]}" for case in CASES])
def test_every_refusal_says_how_to_fix_it(ready: Commands, case: tuple[Callable[[Commands], None], str, str, str]):
    """Those of a swarm that is running are in test_serve.py."""
    breaks, command, wrong, to_do = case
    breaks(ready)
    said = ready(*command.split())
    assert said.code == (2 if to_do.startswith(("usage", "{")) else 1)
    assert wrong in said.err and to_do in said.err
    assert ready.machine().jobs == []


ONE_IS_OUT: list[tuple[Callable[[Commands], None], str, str]] = [
    (a_folder, "a local folder can't be a project", "Push it to a remote"),
    (no_branch, "there is no branch develop", "Give one that is there"),
    (only_reading, "you can read it, but not push", "service not enabled"),
    (damaged_sign_ins, "sign-ins.json is damaged", "Remove it"),
    (cache_over_the_worktrees, "can't be a package folder, since the swarm's own", "Choose another path"),
    (no_text, "isn't text in UTF-8", "Correct it in"),
    (other_tables, "made with other tables", "`swarmcafe remove --namespace default`"),
]


@pytest.mark.rule("R1.1-5", "R1.2-1")
@pytest.mark.parametrize("case", ONE_IS_OUT, ids=[case[0].__name__ for case in ONE_IS_OUT])
def test_a_project_that_cant_start_says_how_to_fix_it(
    ready: Commands, case: tuple[Callable[[Commands], None], str, str]
):
    """The swarm starts without it."""
    breaks, wrong, to_do = case
    breaks(ready)
    said = ready.start()
    assert (said.code, said.err) == (0, "") and wrong in said.out
    assert wrong in ready.told() and to_do in ready.told()
    assert ready.machine().jobs == []


def test_the_swarm_starts_without_a_project_and_without_an_account(ready: Commands):
    no_sign_in(ready)
    said = ready.start()
    how = "sign-in for scripted: there is none. Run `swarmcafe login scripted`"
    assert (said.code, said.err) == (0, "") and how in said.out and "doesn't run" not in said.out
    checked = ready("check")
    assert checked.code == 0 and how in checked.out
    no_project(ready)
    said = ready("check")
    how = 'Add one on the website, which "swarmcafe serve" starts'
    assert said.code == 0 and f"project: there is none. {how}" in said.out


# ---- namespaces -----------------------------------------------------------------------------------------------------


def test_a_command_to_run_names_the_namespace(ready: Commands, project: Project):
    ready.configure(project.address, "other")
    said = ready("check", "--namespace", "other")
    assert "Run `swarmcafe login scripted --namespace other`" in said.out


@pytest.mark.rule("R8.1-1")
def test_namespaces_share_nothing(tmp_path: Path, ready: Commands, project: Project):
    ready.configure(project.address, "other", branch_prefix="others/")
    assert ready("login", "scripted", "--namespace", "other", stdin="another").code == 0
    assert ready.home().sign_in("scripted") == "right" and ready.home("other").sign_in("scripted") == "another"
    first = SwarmUnderTest(ready.root, ready.machine(), [])
    first.open()
    first.epic("true")
    first.until(lambda: first.git("for-each-ref", "refs/heads"))  # it has taken the task
    first.close()
    assert ready("serve", "--namespace", "other", when={"is running": ctrl_c}).code == 0
    with Store.open(ready.project("other").database) as store, store.transaction() as con:
        assert con.execute("SELECT count(*) FROM ticket").fetchone()[0] == 0
    assert list((ready.project("other").repo / "refs" / "heads").rglob("*")) == []
    assert ready.machine("other").jobs != ready.machine().jobs


@pytest.mark.rule("R1.1-6", "R8.1-3", "R11.4-2")
def test_remove_takes_everything_and_says_what(ready: Commands, project: Project):
    home = ready.project()
    ready.configure(project.address, "other")
    ready.home("other").save_sign_in("scripted", "another")
    there = SwarmUnderTest(ready.root, ready.machine(), [])
    there.open()
    (task,) = there.tasks(there.epic("true"))
    there.until(lambda: "failed" in there.ends(task))
    there.close()
    assert ready("serve", when={"is running": ctrl_c}).code == 0
    assert list(home.runs.iterdir()) != [] and list(home.worktrees.iterdir()) != []  # serving removes no records
    slot = home.slots / "check" / "1.lock"
    slot.parent.mkdir(parents=True, exist_ok=True)
    slot.touch()
    before = {path: path.read_bytes() for path in ready.home("other").folder.rglob("*") if path.is_file()}
    locked = home.caches / "go" / "module"  # as Go leaves its packages
    locked.mkdir(parents=True)
    (locked / "file").touch()
    os.chmod(locked, stat.S_IRUSR | stat.S_IXUSR)

    said = ready("remove")
    assert said.code == 0 and said.err == ""
    assert not home.of.folder.exists() and slot.exists()
    assert {path: path.read_bytes() for path in ready.home("other").folder.rglob("*") if path.is_file()} == before
    assert ready.machine().images == [] and ready.machine("other").images == ["the image"]
    for part in ("the image", str(home.of.folder), "settings", "sign-ins", "tickets", "records", "worktrees"):
        assert part in said.out
    assert project.git("status", "--porcelain") == ""

    again = ready("remove")
    assert again.code == 1 and "there is no namespace default" in again.err
    assert not home.of.folder.exists()


def test_remove_ends_what_a_killed_swarm_left_on_the_machine(ready: Commands):
    left = machine_of(ready.home(), os.environ).start(
        Job("verify-1-1", ("sleep", "1000"), ready.home().folder, {}, {}), lambda line: None
    )
    said = ready("remove")
    assert said.code == 0 and "verify-1-1" in said.out
    assert left.wait(60) == -signal.SIGKILL


def test_remove_also_works_when_the_settings_and_tables_are_wrong(ready: Commands):
    wrong_settings(ready)
    other_tables(ready)
    assert ready("remove").code == 0
    assert not ready.home().folder.exists()


def test_remove_leaves_everything_when_docker_isnt_there(ready: Commands):
    no_docker(ready)
    said = ready("remove")
    assert said.code == 1 and "Start Docker" in said.err
    assert ready.home().sign_in("scripted") == "right"


def test_the_real_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert main(["remove", "--namespace", "x"]) == 1
    assert "there is no namespace x" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []
