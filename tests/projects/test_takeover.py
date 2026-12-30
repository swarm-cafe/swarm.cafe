"""A namespace of step 6, which had one project, becomes one with several. They were recorded with that version."""

import os
import re
import signal
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Generator, Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
import yaml

from checks import stamp
from swarm_cafe.projects.store import Refusal
from swarm_cafe.projects.takeover import is_from_before, take_over
from swarm_cafe.repo.git import Git
from swarm_cafe.store.db import take_lock
from swarm_cafe.website.pages import Read, page
from tests.repo.conftest import Project
from tests.support.commands import Commands, ctrl_c
from tests.support.fake_github import FakeGitHub
from tests.support.gates import Clock
from tests.support.git_daemon import serve
from tests.support.projects import Together, running
from tests.support.recorded import OF_STEP_6, unpack_namespace

DONE, OPEN, FIRST, SECOND = 1, 4, 6, 7  # the epics, and the tasks of the open one


@pytest.fixture
def programs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`gh` is a stand-in, so the real one never runs."""
    folder = tmp_path / "programs"
    folder.mkdir()
    (folder / "gh").write_text("#!/bin/sh\necho a-token\n")
    (folder / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:{os.environ['PATH']}")


@pytest.fixture
def on_github(tmp_path: Path, programs: None) -> Generator[Together]:
    unpack_namespace("github", tmp_path)
    project = Project.at(tmp_path / "project", "https://github.com/acme/shop")
    with FakeGitHub(Git(project.path / ".git")) as fake:
        fake.required_checks = ("verify",)
        fake.before = 1  # that of the finished epic
        fake.ci = lambda commit: fake.check("verify", commit, "success")
        there = Together(tmp_path, github=fake.url)
        there.projects["shop"] = project
        yield there


@pytest.fixture
def in_a_folder(tmp_path: Path) -> Together:
    unpack_namespace("folder", tmp_path)
    return Together(tmp_path)


def rows(database: Path) -> dict[str, list[tuple[Any, ...]]]:
    """Of every table that people know, with the names of the columns."""
    with closing(sqlite3.connect(database)) as con:
        tables = [
            name
            for _, name, kind, *_ in con.execute("PRAGMA table_list")
            if kind == "table" and not name.startswith(("sqlite_", "chat_search"))
        ]
        found: dict[str, list[tuple[Any, ...]]] = {}
        for table in tables:
            asked = con.execute(f'SELECT * FROM "{table}"')
            names = [column[0] for column in asked.description]
            found[table] = [tuple(zip(names, row, strict=True)) for row in asked]
        return found


def all_there(before: Mapping[str, list[tuple[Any, ...]]], after: Mapping[str, list[tuple[Any, ...]]]) -> None:
    """Each row with all that it had. It can have more columns now."""
    for table, had in before.items():
        if table == "defined_move":  # which moves there are belongs to the version, and is written at each start
            continue
        now = [dict(row) for row in after[table]]
        for row in had:
            assert any(all(one.get(name) == value for name, value in row) for one in now), (table, row)


def files(folder: Path) -> dict[str, bytes]:
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


# ---- what was recorded ----------------------------------------------------------------------------------------------

INVENTED = {"Owner", "Ada", "somebody", "swarm"}  # who the recorded commits are from


def everything(which: str, folder: Path) -> Generator[tuple[str, bytes]]:
    """What a recorded namespace has as it is in the repository: its files, and what is packed in them."""
    with tarfile.open(OF_STEP_6 / f"{which}.tar.gz") as tar:
        for one in tar.getmembers():
            yield f"the entry of {one.name}", " ".join((one.name, one.linkname, one.uname, one.gname)).encode()
        tar.extractall(folder, filter="data")
    for path in sorted(folder.rglob("*")):
        name = str(path.relative_to(folder))
        if path.is_file() and not path.is_symlink():
            yield name, path.read_bytes()
            if path.suffix == ".db":  # a long text is in several places of the file
                yield f"the rows of {name}", repr(rows(path)).encode()
        elif (path / "objects").is_dir():
            command = ["git", f"--git-dir={path}", "cat-file", "--batch-all-objects", "--batch"]
            yield f"the objects of {name}", subprocess.run(command, check=True, capture_output=True).stdout


def of_this_machine() -> list[re.Pattern[bytes]]:
    """Whom Git takes your commits for here, and your home folder."""
    found = [re.compile(re.escape(os.fsencode(Path.home())) + rb"/")]
    for key in ("user.name", "user.email"):
        asked = ["git", "config", "--get-all", key]
        said = subprocess.run(asked, cwd=stamp.ROOT, check=False, capture_output=True, text=True).stdout
        for value in {line.strip() for line in said.splitlines()} - INVENTED - {""}:
            found.append(re.compile(rb"(?<!\w)" + re.escape(value.encode()) + rb"(?!\w)", re.IGNORECASE))
    return found


@pytest.mark.parametrize("which", ["github", "folder"])
def test_nobody_real_is_in_what_was_recorded(tmp_path: Path, which: str):
    """The message leaves out what was found, since the log of the CI can be public."""
    there = dict(everything(which, tmp_path))
    for part in ("project/.git/logs/HEAD", "the objects of project/.git"):
        assert b"Owner <owner@example.com>" in there[part]  # it looks into them
    assert "the rows of home/default/swarm.db" in there
    real = of_this_machine()
    assert [name for name, data in there.items() if any(one.search(data) for one in real)] == []


# ---- on GitHub ------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R11.1-1")
def test_on_github(on_github: Together):
    """It goes on at once, also with what was unfinished."""
    old = on_github.home.folder
    config = (old / "config.yaml").read_text()
    with running(on_github) as there:
        home, shop = there.home.project("shop"), there["shop"]
        assert there.states() == {"shop": "ready"} and there.told() == []
        assert (home.settings / "config.yaml.old").read_text() == config and not (old / "config.yaml").exists()
        assert yaml.safe_load(there.home.shared.read_text()) == {
            "limits": {"coders": 2, "answer_minutes": 20},
            "slots": {"verify": 2},
        }
        project = yaml.safe_load((home.settings / "project.yaml").read_text())
        assert project["repositories"] == [
            {"name": "shop", "address": "https://github.com/acme/shop", "branch": "main"}
        ]
        assert project["protected"] == ["docs/design/**"] and project["employees"][0]["name"] == "Ada"
        gates = yaml.safe_load((home.settings / "gates" / "gates.yaml").read_text())
        assert gates == {"check": {"silence_minutes": 9}, "tools": {"caches": {"SCRIPTED": "scripted"}}}
        assert (home.settings / "gates" / "check").read_text() == "cd shop || exit 1\nsh check.sh\n"
        assert (home.settings / "gates" / "verify").read_text() == "cd shop || exit 1\nsh verify.sh\n"
        assert sorted(path.name for path in old.iterdir() if not path.is_symlink()) == [
            *("projects", "settings", "shared.db", "shared.db-shm", "shared.db-wal", "shared.db.lock"),
            "sign-ins.json",
        ]
        assert shop.state(DONE) == "done"
        there.until(lambda: shop.state(OPEN) == "done")
        assert ("You", "Nobody has read this yet") in [
            ("You" if author == "human" else author, text) for author, text in shop.said("#dev")
        ]
        assert "half" in there.projects["shop"].git("ls-tree", "--name-only", "main").split()
        assert shop.requests(FIRST) != []  # the files of old runs are found where they were


@pytest.mark.rule("R11.1-1")
def test_nothing_is_lost(on_github: Together):
    old = on_github.home.folder
    before, runs = rows(old / "swarm.db"), files(old / "runs")
    refs = on_github_refs(old / "repo.git")
    heard = rows(old / "github.db")
    with running(on_github) as there:
        home = there.home.project("shop")
        all_there(before, rows(home.database))
        assert files(home.runs).items() >= runs.items()
        assert heard["request"] != []
        all_there(heard, rows(home.github))
        assert on_github_refs(home.repo).items() >= refs.items()
        copies = sorted(home.copies.iterdir())
        assert copies != [] and rows(copies[0]) == before


def on_github_refs(repository: Path) -> dict[str, str]:
    command = ["git", f"--git-dir={repository}", "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads"]
    said = subprocess.run(command, check=True, capture_output=True, text=True).stdout
    return dict(line.split() for line in said.splitlines())


def test_facts_from_the_lines(on_github: Together):
    """What the messages say about the commits of open epics is in the database from then on, and is read only once."""
    query = "SELECT DISTINCT ticket, employee, unfinished FROM commit_fact ORDER BY ticket, unfinished"
    with running(on_github) as there:
        shop = there["shop"]
        known = shop.all(query)
        assert (FIRST, "Ada", 0) in known and (SECOND, "Ada", 1) in known
        assert not [ticket for ticket, *_ in known if ticket in (DONE, 3)]
        count = shop.one("SELECT count(*) FROM commit_fact")
        there.restart()
        assert there["shop"].one("SELECT count(*) FROM commit_fact") == count


# ---- in a folder ----------------------------------------------------------------------------------------------------


def test_a_folder_waits_for_its_remote(in_a_folder: Together, tmp_path: Path):
    folder = Project.at(tmp_path / "project", str(tmp_path / "project"))
    with running(in_a_folder) as there:
        (name,) = there.states()  # as its folder is called
        assert there.states() == {"project": "needs_remote"}
        home = there.home.project(name)
        (told,) = there.told()
        file = home.settings / "project.yaml"
        assert "needs a remote" in told and str(file) in told and "Push it to a remote" in told
        assert not there.tick() and there.machine(name).jobs == []
        there.restart()
        assert len(there.told()) == 1

        # what is in it can be read all the same
        with Read(there.home, there.clock(), in_use=there.outer.in_use) as read:
            board, dev = page(read, f"/p/{name}/board/epics"), page(read, f"/p/{name}/channels/dev")
        assert "An epic" in str(board) and "Hello all" in str(dev)

        # one that doesn't have what the folder has
        empty = Project(tmp_path / "another")
        right = file.read_text()
        file.write_text(right.replace(folder.address, empty.address))
        there.restart()
        assert there.states() == {name: "needs_remote"} and "doesn't have what main has" in there.told()[-1]
        assert empty.address in there.told()[-1] and there.machine(name).jobs == []

        bare = tmp_path / "remote.git"
        subprocess.run(["git", "clone", "--quiet", "--bare", str(folder.path), str(bare)], check=True)
        file.write_text(right.replace(folder.address, serve(bare)))
        there.restart()
        assert there.states() == {name: "ready"}
        there.until(lambda: there[name].state(OPEN) == "done")


def test_the_folder_is_not_touched(in_a_folder: Together, tmp_path: Path):
    before = files(tmp_path / "project")
    with running(in_a_folder) as there:
        there.tick()
        there.restart()
        there.tick()
    assert files(tmp_path / "project") == before


# ---- crashes and refusals -------------------------------------------------------------------------------------------

RECORDED = {"github": "on_github", "folder": "in_a_folder"}  # with the fixture that unpacks each


def points_of(which: str) -> list[str]:
    """Every point that taking it over reaches, as a run of it says."""
    points: list[str] = []
    with tempfile.TemporaryDirectory(prefix="swarm-cafe-") as folder:
        unpack_namespace(which, Path(folder))
        take_over(Together(Path(folder)).home, Clock()(), "", lambda _: None, points.append)
    return points


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    if metafunc.function is test_killed_at_every_point:
        metafunc.parametrize(("which", "point"), [(which, point) for which in RECORDED for point in points_of(which)])


def test_killed_at_every_point(request: pytest.FixtureRequest, which: str, point: str):
    """The next start goes on where it stopped."""
    before_it: Together = request.getfixturevalue(RECORDED[which])
    home = before_it.home
    before, runs = rows(home.folder / "swarm.db"), files(home.folder / "runs")
    code = f"from tests.projects.test_takeover import die; die({str(before_it.root)!r}, {point!r})"
    done = subprocess.run([sys.executable, "-c", code], cwd=stamp.ROOT, capture_output=True, text=True, timeout=60)
    assert done.returncode == -signal.SIGKILL, done.stdout + done.stderr
    assert is_from_before(home)
    with running(before_it) as there:
        (name,) = there.states()
        project = home.project(name)
        all_there(before, rows(project.database))
        assert files(project.runs).items() >= runs.items() and not is_from_before(home)
        if which == "folder":
            assert there.states() == {"project": "needs_remote"}
            assert Git(project.repo).run("rev-parse", "refs/swarm/in-folder").strip()  # what its remote has to have
        else:
            assert there.states() == {"shop": "ready"}
            there.until(lambda: there[name].state(OPEN) == "done")


def die(root: str, point: str) -> None:
    def reached(there: str) -> None:
        if there == point:
            os.kill(os.getpid(), signal.SIGKILL)

    take_over(Together(Path(root)).home, Clock()(), "", print, reached)


def test_an_older_swarm_that_still_runs_is_left_alone(in_a_folder: Together):
    home = in_a_folder.home
    before = files(home.folder)
    with take_lock(home.folder / "swarm.db", "the older one"), pytest.raises(Refusal, match="the older one"):
        take_over(home, Clock()(), "", print)
    assert files(home.folder).items() >= {name: data for name, data in before.items() if "lock" not in name}.items()


def test_wrong_settings_of_before_are_told_and_nothing_moves(in_a_folder: Together):
    home = in_a_folder.home
    config = home.folder / "config.yaml"
    config.write_text("project: [\n")
    with pytest.raises(Refusal, match="config.yaml isn't a group of settings"):
        take_over(home, Clock()(), "", print)
    config.write_text("project: https://ada:secret@example.com/shop.git\n")
    with pytest.raises(Refusal, match="there is a password in it") as refused:
        take_over(home, Clock()(), "", print)
    assert "secret" not in str(refused.value) and (home.folder / "swarm.db").exists()


def test_one_that_never_had_a_project(tmp_path: Path):
    home = Together(tmp_path).home
    home.folder.mkdir(parents=True)
    (home.folder / "config.yaml").write_text("project: null\nlimits:\n  coders: 3\n")
    take_over(home, Clock()(), "", print)
    assert yaml.safe_load(home.shared.read_text()) == {"limits": {"coders": 3}} and home.projects() == []
    assert not is_from_before(home)


def test_check_says_to_start_the_swarm_first(in_a_folder: Together, tmp_path: Path):
    swarmcafe = Commands(tmp_path / "home")
    said = swarmcafe("check")
    assert said.code == 1 and "Run `swarmcafe serve` first" in said.err
    said = swarmcafe("serve", when={"is running": ctrl_c})
    assert said.code == 0 and "What was here is the project" in said.out and "needs a remote" in said.out
