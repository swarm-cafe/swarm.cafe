"""The files in which the website leaves what you write, and how the swarm takes them in."""

import os
from collections.abc import Generator
from pathlib import Path

import pytest

from swarm_cafe import letters
from swarm_cafe.chat.chat import Place, Post, React, Seen
from swarm_cafe.chat.team import HUMAN
from tests.repo.conftest import Project
from tests.support.containers import Local
from tests.support.swarms import SwarmUnderTest, swarm


@pytest.fixture
def there(tmp_path: Path, project: Project) -> Generator[SwarmUnderTest]:
    with swarm(tmp_path, project, containers=Local(), says=[]) as there:
        yield there


def write(there: SwarmUnderTest, given: Post | React | Seen) -> None:
    letters.put(there.home.chat, letters.packed(given), given.id)


def files(there: SwarmUnderTest) -> list[str]:
    return [file.name for file in there.home.chat.iterdir()]


def test_a_file_that_is_read_twice_is_one_message(there: SwarmUnderTest):
    """As after a crash between saving it and removing the file."""
    write(there, Post("1", HUMAN, Place("general"), "Hello"))
    (file,) = there.home.chat.iterdir()
    text = file.read_text()
    there.tick()
    assert files(there) == []
    file.write_text(text)
    there.tick()
    assert files(there) == [] and there.all("SELECT text FROM chat_message") == [("Hello",)]


def test_after_a_crash_it_is_one_message(there: SwarmUnderTest):
    write(there, Post("1", HUMAN, Place("general"), "Hello"))
    there.kill("letter saved")
    assert len(files(there)) == 1
    there.restart()
    there.tick()
    assert files(there) == [] and there.all("SELECT text FROM chat_message") == [("Hello",)]


def test_what_the_swarm_refuses_is_said_and_removed(there: SwarmUnderTest):
    """The channel can be gone, for example, since the file was written."""
    write(there, Post("1", HUMAN, Place("sales"), "Any\nnews?"))
    write(there, React("2", HUMAN, 999, "👍"))
    write(there, Seen("3", Place("general", 999), 999))
    write(there, Post("4", HUMAN, Place("general"), "Hello"))
    there.tick()
    assert files(there) == [] and there.all("SELECT text FROM chat_message") == [("Hello",)]
    message, reaction, seen = [line for line in there.says if "isn't" in line and "since" in line]
    assert "there is no channel #sales" in message and "Its text is in #help" in message
    assert "Any" not in message and "news?" not in message  # it could have a secret in it
    assert "there is no message 999" in reaction and "👍" in reaction
    assert "999" in seen


def test_everything_comes_out_as_it_went_in(tmp_path: Path):
    given = [
        Post("1", HUMAN, Place("dev", 3), 'Zwei "Zeilen"\n🙂', replaces=4),
        Post("2", HUMAN, Place(ticket=7), "Hello"),
        React("3", HUMAN, 5, "👍"),
        Seen("4", Place("dev", 3), 9),
    ]
    for one in given:
        letters.put(tmp_path / "chat", letters.packed(one), one.id)
    assert [letters.unpacked(letter) for letter in letters.read(tmp_path / "chat")] == given


def test_they_keep_their_order(tmp_path: Path):
    """Also when they're written at the same moment, or the machine's clock is put back."""
    for number in range(20):
        letters.put(tmp_path / "chat", {"number": number}, f"{99 - number}")
        for file in (tmp_path / "chat").iterdir():
            os.utime(file, ns=(0, 0))
    there = letters.read(tmp_path / "chat")
    assert [(letter.id, letter.what["number"]) for letter in there] == [(f"{99 - n}", n) for n in range(20)]


def test_one_that_isnt_finished_or_is_gone_isnt_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The swarm can take one in while the website looks at them."""
    folder = tmp_path / "chat"
    assert letters.read(folder) == []
    for id in ("1", "2"):
        letters.put(folder, {}, id)
    (folder / ".half-1").write_text('{"text": "He')
    first = min(folder.glob("[0-9]*"))
    read = Path.read_text

    def taken_in(self: Path, encoding: str | None = None) -> str:
        if self == first:
            first.unlink()
        return read(self, encoding=encoding)

    monkeypatch.setattr(Path, "read_text", taken_in)
    assert [letter.id for letter in letters.read(folder)] == ["2"]
