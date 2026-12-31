"""The version of a release and how it is made, with a stand-in for git and gh."""

from datetime import date
from pathlib import Path

import pytest

from ci.release import AlreadyReleased, main, release, version

DAY = date(2026, 12, 26)
PACKAGE = Path("dist/swarm_cafe-0.0.0-py3-none-any.whl")


class Commands:
    """Stands in for git and gh: this commit, contained in these tags, and the other tags that there are."""

    def __init__(self, tags: list[str], others: list[str] | None = None) -> None:
        self.tags, self.others, self.ran = tags, others or [], list[list[str]]()

    def __call__(self, command: list[str]) -> str:
        self.ran.append(command)
        match command:
            case ["git", "rev-parse", "HEAD"]:
                return "abc123\n"
            case ["git", "tag", "--contains", "HEAD"]:
                return "\n".join(self.tags)
            case ["git", "tag"]:
                return "\n".join(self.tags + self.others)
            case ["gh", "release", "create", *_]:
                return ""
            case _:
                raise AssertionError(command)


def test_the_version_is_the_day_and_the_number_of_the_run():
    assert version(date(2026, 12, 26), 43) == "v2026.12.26.43"
    assert version(date(2027, 1, 5), 1) == "v2027.01.05.1"


def test_the_tested_commit_is_released_as_the_latest_with_notes_and_the_package():
    commands = Commands([])
    assert release(DAY, 43, commands, PACKAGE) == "v2026.12.26.43"
    created = ["gh", "release", "create", "v2026.12.26.43", str(PACKAGE), "--target", "abc123"]
    assert commands.ran[-1] == [*created, "--title", "swarm.cafe v2026.12.26.43", "--generate-notes", "--latest"]


def test_the_notes_start_at_the_last_release_of_swarm_cafe():
    """Not at the release that CQL is attached to, and not at one that only comes last in the alphabet."""
    tags = ["tools-cql-20261207", "v2026.12.26.9", "v2026.12.26.41", "v2026.12.25.50", "v2026.12.27.1-test"]
    commands = Commands([], tags)
    release(DAY, 43, commands, PACKAGE)
    created = commands.ran[-1]
    assert created[created.index("--notes-start-tag") + 1] == "v2026.12.26.41"


def test_a_commit_that_a_release_contains_isnt_released_again():
    commands = Commands(["v2026.12.26.41"])
    with pytest.raises(AlreadyReleased, match="v2026.12.26.41"):
        release(DAY, 43, commands, PACKAGE)
    assert not any(command[0] == "gh" for command in commands.ran)


def test_a_tag_that_is_no_version_doesnt_count_as_released():
    assert release(DAY, 43, Commands(["something", "v2026.12.26.1-test"]), PACKAGE) == "v2026.12.26.43"


def test_repeating_an_old_run_succeeds_and_says_why(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    commands = Commands(["v2026.12.26.41"])
    monkeypatch.setattr("ci.release.call", commands)
    assert main(["43", str(PACKAGE)]) == 0
    assert "v2026.12.26.41" in capsys.readouterr().out
    assert not any(command[0] == "gh" for command in commands.ran)


@pytest.mark.parametrize("arguments", [[], ["x"], ["x", str(PACKAGE)], ["43"]])
def test_without_a_number_and_a_package_nothing_is_released(monkeypatch: pytest.MonkeyPatch, arguments: list[str]):
    commands = Commands([])
    monkeypatch.setattr("ci.release.call", commands)
    with pytest.raises(SystemExit) as stopped:
        main(arguments)
    assert stopped.value.code not in (0, None)
    assert commands.ran == []
