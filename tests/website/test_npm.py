"""When npm and Storybook run again, with a stand-in for the commands."""

import time
from collections.abc import Callable
from pathlib import Path

import pytest

from website import npm


class Commands:
    """Notes each command, and leaves behind what the real one would."""

    def __init__(self) -> None:
        self.ran: list[list[str]] = []
        self.node = "v26.7.0"
        self.code = 0
        self.seconds = 0.0

    def call(self, command: list[str], folder: Path) -> int:
        self.ran.append(command)
        time.sleep(self.seconds)
        if self.code == 0 and command[:2] == ["npm", "ci"]:
            (folder / "node_modules").mkdir(exist_ok=True)
        if self.code == 0 and {"storybook", "page", "site"} & {*command}:
            Path(command[-1]).mkdir(parents=True, exist_ok=True)
        return self.code

    def count(self, word: str) -> int:
        return sum(word in command for command in self.ran)


@pytest.fixture
def commands(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Commands:
    stand_in = Commands()
    monkeypatch.setattr(npm, "call", stand_in.call)
    monkeypatch.setattr(npm, "node_version", lambda: stand_in.node)
    monkeypatch.setattr(npm, "CACHE", tmp_path / "cache")
    return stand_in


@pytest.fixture
def web(tmp_path: Path) -> Path:
    folder = tmp_path / "web"
    (folder / "src").mkdir(parents=True)
    (folder / ".storybook").mkdir()
    (folder / "package-lock.json").write_text("{}")
    (folder / "index.html").write_text("<!doctype html>")
    (folder / "review.html").write_text("<!doctype html>")
    (folder / "src/theme.css").write_text(":root {}")
    (folder / ".storybook/preview.tsx").write_text("export default {}")
    return folder


def test_a_second_install_starts_no_npm(commands: Commands, web: Path):
    npm.install(web)
    assert commands.ran == [["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"]]
    npm.install(web)
    assert len(commands.ran) == 1


def test_a_long_command_shows_that_it_still_runs(
    commands: Commands, web: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """A gate ends a build that says nothing for a minute."""
    assert npm.QUIET <= 20
    monkeypatch.setattr(npm, "QUIET", 0.05)
    commands.seconds = 0.5
    npm.storybook(web, tmp_path / "built")
    said = capsys.readouterr().out
    assert said.count("Installing the website's packages … ") >= 2
    assert said.count("The Storybook is being built … ") >= 2
    time.sleep(0.2)
    assert capsys.readouterr().out == ""  # it has ended


def test_a_changed_lock_file_or_another_node_installs_again(commands: Commands, web: Path):
    npm.install(web)
    (web / "package-lock.json").write_text('{"changed": true}')
    npm.install(web)
    assert len(commands.ran) == 2
    commands.node = "v27.0.0"
    npm.install(web)
    assert len(commands.ran) == 3


def test_a_failed_install_is_tried_again(commands: Commands, web: Path):
    commands.code = 1
    with pytest.raises(npm.NpmFailed, match="npm ci failed"):
        npm.install(web)
    commands.code = 0
    npm.install(web)
    assert len(commands.ran) == 2


def test_without_node_it_says_what_is_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(npm.NpmFailed, match="The website needs Node, which isn't installed."):
        npm.node_version()


type Build = Callable[[Path, Path], Path]


@pytest.mark.parametrize(
    ("build", "script", "changed"),
    [
        (npm.storybook, "storybook", "src/theme.css"),
        (npm.storybook, "storybook", ".storybook/preview.tsx"),
        (npm.page, "page", "src/theme.css"),
        (npm.page, "page", "review.html"),
        (npm.site, "site", "src/theme.css"),
        (npm.site, "site", "index.html"),
    ],
)
def test_it_is_only_built_again_when_something_it_reads_changed(
    commands: Commands, web: Path, tmp_path: Path, build: Build, script: str, changed: str
):
    into = tmp_path / "built"
    assert build(web, into) == into
    build(web, into)
    assert commands.count(script) == 1
    (web / changed).write_text("changed")
    build(web, into)
    assert commands.count(script) == 2


@pytest.mark.parametrize(
    ("build", "script", "other"),
    [
        (npm.page, "page", ".storybook/preview.tsx"),
        (npm.page, "page", "index.html"),
        (npm.site, "site", "review.html"),
    ],
)
def test_a_page_is_not_built_again_for_a_change_of_another_one(
    commands: Commands, web: Path, tmp_path: Path, build: Build, script: str, other: str
):
    build(web, tmp_path / "built")
    (web / other).write_text("changed")
    build(web, tmp_path / "built")
    assert commands.count(script) == 1


@pytest.mark.parametrize(("build", "script"), [(npm.storybook, "storybook"), (npm.page, "page"), (npm.site, "site")])
def test_a_failed_build_is_tried_again(commands: Commands, web: Path, tmp_path: Path, build: Build, script: str):
    npm.install(web)
    commands.code = 1
    for _ in range(2):
        with pytest.raises(npm.NpmFailed, match="couldn't be built"):
            build(web, tmp_path / "built")
    assert commands.count(script) == 2


@pytest.mark.parametrize("pattern", sorted({*npm.STORYBOOK_READS, *npm.PAGE_READS, *npm.SITE_READS}))
def test_every_file_a_build_reads_is_there(pattern: str):
    assert list(npm.WEB.glob(pattern))
