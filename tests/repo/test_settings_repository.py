"""The repository with the settings, and its remote."""

import subprocess
from pathlib import Path

import pytest

from swarm_cafe.home import Home
from swarm_cafe.projects.settings import write_project
from swarm_cafe.repo.git import GitFailed
from swarm_cafe.repo.settings_repository import BY_HAND, SYMLINK, File, SettingsRepository
from tests.repo.conftest import write
from tests.support.git_daemon import serve


def git(folder: Path, *args: str) -> str:
    who = ["-c", "user.name=Owner", "-c", "user.email=owner@example.com"]
    done = subprocess.run(["git", *who, *args], cwd=folder, check=True, capture_output=True, text=True)
    return done.stdout.strip()


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    write(tmp_path / "settings", {"shared.yaml": "{}\n"})
    return tmp_path / "settings"


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", "remote.git")
    return tmp_path / "remote.git"


def test_changes_by_hand_are_committed(folder: Path):
    there = SettingsRepository(folder)
    first = there.commit("The settings are new")
    assert first == git(folder, "rev-parse", "main") and there.commit("Nothing") is None
    write(folder, {"shared.yaml": "backup: null\n", "shop/project.yaml": "{}\n"})
    (folder / ".git/hooks").mkdir(exist_ok=True)
    write(folder, {".git/hooks/pre-commit": "#!/bin/sh\nexit 1\n"})
    (folder / ".git/hooks/pre-commit").chmod(0o755)
    second = there.commit("Changed by hand")
    assert second is not None and git(folder, "log", "--format=%s") == "Changed by hand\nThe settings are new"
    assert git(folder, "status", "--porcelain") == ""
    assert git(folder, "show", "--format=", "--name-only", second).split() == ["shared.yaml", "shop/project.yaml"]
    git(folder, "commit", "--quiet", "--no-verify", "--allow-empty", "-m", "Yours")  # you can use Git there too
    write(folder, {"shop/project.yaml": "author: null\n"})
    assert SettingsRepository(folder).commit("After yours") == git(folder, "rev-parse", "HEAD")


def test_each_kind_of_file_is_written_as_it_is(folder: Path):
    """Also one that is no text, and in place of another kind."""
    there, script = SettingsRepository(folder), File("100755", b"\xff\r\n")
    write(folder, {"shop/gates/check": "x\n", "shop/gates/old": "x\n"})
    there.commit("The settings are new")
    files = {"gates/check": script, "gates/old": File(SYMLINK, b"check"), "new/project.yaml": File("100644", b"{}\n")}
    there.put("shop", files, "Others")
    assert there.files("shop") == files and git(folder, "status", "--porcelain") == ""
    gates = folder / "shop/gates"
    assert (gates / "old").readlink() == Path("check") and (gates / "check").read_bytes() == script.data
    assert (gates / "check").stat().st_mode & 0o777 == 0o755
    assert {one.name for one in gates.iterdir()} == {"check", "old"}  # nothing is left beside them


def test_a_failed_push_stops_nothing(folder: Path, tmp_path: Path, remote: Path):
    assert SettingsRepository(folder).push() is None  # there is no remote
    nowhere = SettingsRepository(folder, "git://127.0.0.1:1/x.git")
    commit = nowhere.commit("The settings are new")
    wrong = nowhere.push()
    assert wrong is not None and wrong.startswith("The settings couldn't be pushed. 127.0.0.1 can't be reached")
    there = SettingsRepository(folder, serve(remote))
    assert there.push() is None and git(remote, "rev-parse", "main") == commit
    assert there.push() is None


def test_other_commits_on_the_remote(folder: Path, tmp_path: Path, remote: Path):
    there = SettingsRepository(folder, address := serve(remote))
    there.commit("The settings are new")
    assert there.push() is None
    git(tmp_path, "clone", "--quiet", str(remote), "other")
    write(tmp_path / "other", {"other.txt": "x\n"})
    git(tmp_path / "other", "add", "--all")
    git(tmp_path / "other", "commit", "--quiet", "-m", "From another machine")
    git(tmp_path / "other", "push", "--quiet")
    theirs = git(remote, "rev-parse", "main")
    write(folder, {"shared.yaml": "backup: null\n"})
    commit = there.commit("Changed by hand")
    wrong = there.push()
    assert wrong is not None and "has other commits, so nothing was pushed or overwritten" in wrong
    assert f"`git pull --rebase {address} main` in {folder}" in wrong
    assert git(remote, "rev-parse", "main") == theirs and git(folder, "rev-parse", "main") == commit
    git(folder, "pull", "--quiet", "--rebase", address, "main")  # as it says
    assert there.push() is None and git(remote, "log", "-1", "--format=%s", "main") == "Changed by hand"


@pytest.mark.rule("R9.4-1", "R9.4-3")
def test_one_repository_for_all_projects_and_no_sign_in(tmp_path: Path):
    home = Home(tmp_path / "home", "default")
    for name in ("shop", "blog"):
        write_project(home.project(name), f"repositories: []  # of {name}\n", "check: {}\n")
    for name in ("claude", "github"):
        home.save_sign_in(name, "a-secret")
    assert SettingsRepository(home.settings).commit(BY_HAND) is not None
    there = git(home.settings, "ls-tree", "-r", "--name-only", "HEAD").split()
    assert there == [f"{name}/{file}" for name in ("blog", "shop") for file in ("gates/gates.yaml", "project.yaml")]
    everything = git(home.settings, "log", "--all", "--patch")
    assert "of shop" in everything and "a-secret" not in everything


def test_a_read_only_folder_is_removed_too(folder: Path):
    """Such as one that somebody copied from a place where nothing may be changed. Nothing behind a link changes."""
    there = SettingsRepository(folder)
    away = folder.with_name("away")
    away.mkdir(mode=0o500)
    inside = folder / "shop" / "kept" / "deeper"
    inside.mkdir(parents=True)
    (inside / "gate").write_text("true")
    (inside / "link").symlink_to(away)
    there.commit("The project shop")
    (inside / "ignored").write_text("mine")
    (folder / "shop" / ".gitignore").write_text("ignored\n")
    for one in (inside, inside.parent):
        one.chmod(0o500)
    there.remove("shop", "The project shop is deleted")
    assert not (folder / "shop").exists() and away.stat().st_mode & 0o777 == 0o500


def test_what_you_change_while_the_rest_is_committed_is_not_overwritten(folder: Path, monkeypatch: pytest.MonkeyPatch):
    there = SettingsRepository(folder)
    there.commit("The settings are new")
    commit, file = there._commit, folder / "shared.yaml"  # pyright: ignore[reportPrivateUsage]

    def slowly(what: str) -> str | None:
        done = commit(what)
        if what == BY_HAND:
            file.write_text("yours: 1\n")
        return done

    monkeypatch.setattr(there, "_commit", slowly)
    there.write("shared.yaml", lambda was: (was or b"") + b"ours: 1\n", "One more")
    assert file.read_text() == "yours: 1\nours: 1\n"


def test_one_file_is_written_in_a_commit_of_its_own(folder: Path):
    there = SettingsRepository(folder)
    there.commit("The settings are new")
    write(folder, {"shop/project.yaml": "author: null\n", "shop/check": "1\n"})
    (folder / "shop/check").chmod(0o755)
    there.write("shop/check", lambda was: (was or b"") + b"2\n", "One more")
    assert git(folder, "log", "--format=%s", "-3").splitlines() == ["One more", BY_HAND, "The settings are new"]
    assert git(folder, "show", "--format=", "--name-only", "HEAD") == "shop/check"
    assert (folder / "shop/check").read_text() == "1\n2\n" and (folder / "shop/check").stat().st_mode & 0o777 == 0o755
    there.write("shop/check", lambda was: was or b"", "Nothing")
    assert git(folder, "log", "--format=%s", "-1") == "One more"

    there.write("shop/verify", lambda was: b"x\n" if was is None else was, "A new one")
    assert (folder / "shop/verify").read_text() == "x\n"
    (folder / ".git/index.lock").touch()
    for name in ("shop/check", "shop/other"):
        with pytest.raises(GitFailed):
            there.write(name, lambda _: b"3\n", "Never")
    assert (folder / "shop/check").read_text() == "1\n2\n" and not (folder / "shop/other").exists()
