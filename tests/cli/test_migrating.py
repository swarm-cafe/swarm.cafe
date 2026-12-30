"""What the commands do with a database of another version."""

import os
import signal
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest

from swarm_cafe import letters
from swarm_cafe.chat.chat import Place, Post
from swarm_cafe.chat.team import HUMAN
from swarm_cafe.core.core import Core
from swarm_cafe.core.inputs import WriteEpic
from swarm_cafe.projects.store import Refusal
from swarm_cafe.store.db import Store, take_lock
from swarm_cafe.website.pages import Read, page
from tests.support.chains import after_ours, ours
from tests.support.commands import Commands, ctrl_c


@pytest.fixture
def ready(ready: Commands, tmp_path: Path) -> Commands:
    """swarm.cafe was updated: its version is 3, and the database still has version 1."""
    with Store.open(ready.project().database, chain=ours(tmp_path / "ours")) as store:
        Core(store, ready.clock).hand_in(WriteEpic(id="wish", title="A shop", text="With carts"))
    ready.chain = after_ours(tmp_path / "chain")
    return ready


def version(there: Commands) -> int:
    with closing(sqlite3.connect(there.project().database)) as con:
        return con.execute("PRAGMA user_version").fetchone()[0]


def give_version(there: Commands, number: int) -> None:
    with closing(sqlite3.connect(there.project().database)) as con:
        con.execute(f"PRAGMA user_version = {number}")


@pytest.mark.rule("R11.1-1")
def test_serve_migrates_and_says_so(ready: Commands):
    title = "SELECT title FROM version"
    said = ready("serve", when={"is running": ctrl_c})
    assert (said.code, said.err) == (0, "")
    [copy] = ready.project().copies.iterdir()
    told = (
        f"The database was brought from version 1 to 3. The copy from before is {copy}. It's kept until you remove it."
    )
    assert told in said.out.splitlines()
    assert version(ready) == 3
    with closing(sqlite3.connect(copy)) as before, closing(sqlite3.connect(ready.project().database)) as after:
        assert before.execute(title).fetchall() == after.execute(title).fetchall() != []
        # the definition of the search index has changed, so it was filled again
        assert after.execute("SELECT count(*) FROM chat_search").fetchone() == (1,)
    wish = Post("another", HUMAN, Place("product"), "I'd like a cart")
    letters.put(ready.project().chat, letters.packed(wish), wish.id)
    again = ready("serve", when={"for you: epic #2, I'd like a cart": ctrl_c})  # it works with what it migrated
    assert again.code == 0 and "The database was" not in again.out
    assert list(ready.project().copies.iterdir()) == [copy]


def wrong_settings(there: Commands) -> None:
    there.configure("git://127.0.0.1:9/shop.git", limits={"coders": 0})


def no_docker(there: Commands) -> None:
    there.machine().wrong = ["Docker: it isn't running. Start Docker"]


def no_branch(there: Commands) -> None:
    there.configure("git://127.0.0.1:9/shop.git", main_branch=7)


def no_image(there: Commands) -> None:
    there.machine().unbuildable = "no such package: jsut"


@pytest.mark.rule("R1.2-3")
@pytest.mark.parametrize(("breaks", "code"), [(wrong_settings, 1), (no_docker, 1), (no_branch, 0), (no_image, 0)])
def test_nothing_is_migrated_while_something_is_wrong(ready: Commands, breaks: Callable[[Commands], None], code: int):
    breaks(ready)
    assert ready.start().code == code
    assert version(ready) == 1 and not ready.project().copies.exists()
    assert is_free(ready)


def test_a_page_never_migrates(ready: Commands):
    """Only the swarm does, and the website says why it has nothing to show."""
    no_image(ready)
    assert ready.start().code == 0
    before = ready.project().database.read_bytes()
    with pytest.raises(Refusal) as refused, Read(ready.home(), ready.clock(), chain=ready.chain) as read:
        page(read, "/p/shop/board/epics")
    assert "Run `swarmcafe serve` first" in str(refused.value)
    assert ready.project().database.read_bytes() == before
    assert not ready.project().copies.exists()


def is_free(there: Commands) -> bool:
    """Nobody has kept its database open."""
    take_lock(there.project().database, "a test").close()
    return True


def refusal(there: Commands) -> str:
    """The swarm starts without this project, and says so in `#help`."""
    said = there.start()
    assert (said.code, said.err) == (0, "") and "The project shop doesn't run" in said.out
    return there.told().split("The project shop doesn't run")[-1]


def test_a_newer_database_says_to_update(ready: Commands):
    give_version(ready, 7)
    ready.machine().unbuildable = "no such package: jsut"
    said = refusal(ready)
    assert "newer version of swarm.cafe. Update swarm.cafe" in said
    assert "jsut" not in said  # nothing else is looked at


def test_a_withdrawn_version_says_which_copy_to_put_back(ready: Commands):
    database = ready.project().database
    assert ready("serve", when={"is running": ctrl_c}).code == 0
    [copy] = ready.project().copies.iterdir()
    for file in ready.chain.folder.glob("0003.*"):  # it was wrong, and version 4 is there instead
        file.rename(file.with_name(file.name.replace("0003", "0004")))
    said = refusal(ready)
    assert "withdrawn" in said
    for part in (copy, f"{database}-wal", f"{database}-shm"):
        assert str(part) in said
    copy.unlink()
    said = refusal(ready)
    assert str(ready.project().copies) in said and "swarmcafe remove" in said


def test_a_failed_migration_says_what_and_where_the_copy_is(ready: Commands):
    script = ready.chain.folder / "0003.run.sql"
    right = script.read_text()
    script.write_text(right + "INSERT INTO nowhere VALUES (1);\n")
    said = refusal(ready)
    [copy] = ready.project().copies.iterdir()
    assert "no such table: nowhere" in said and "Nothing in it has changed" in said and str(copy) in said
    assert version(ready) == 1 and is_free(ready)
    script.write_text(right)
    assert ready("serve", when={"is running": ctrl_c}).code == 0
    assert version(ready) == 3 and list(ready.project().copies.iterdir()) == [copy]


def test_without_a_copy_nothing_is_migrated(ready: Commands):
    ready.project().copies.touch()  # so there can't be a folder
    said = refusal(ready)
    assert "couldn't be copied" in said and "room" in said
    assert version(ready) == 1 and is_free(ready)


def test_ctrl_c_during_the_migration_changes_nothing(ready: Commands, monkeypatch: pytest.MonkeyPatch):
    def refill(con: sqlite3.Connection) -> None:
        os.kill(os.getpid(), signal.SIGINT)
        con.execute("SELECT 1")
        time.sleep(1)  # it's done beside the loop, which hears of the stop meanwhile

    with monkeypatch.context() as patched:
        patched.setattr("swarm_cafe.chat.search.refill", refill)
        said = ready("serve")
    assert said.code == 0 and "is running" not in said.out
    assert version(ready) == 1 and is_free(ready)


def test_a_damaged_database_says_how_to_put_a_copy_back(ready: Commands):
    database = ready.project().database
    database.write_bytes(b"no database at all" * 1000)
    said = refusal(ready)
    assert "ut back a copy that works" in said
    assert f"{database}-wal" in said and f"{database}-shm" in said


def test_remove_names_the_copies(ready: Commands):
    assert ready("serve", when={"is running": ctrl_c}).code == 0
    assert ready.project().copies.exists()
    said = ready("remove")
    assert said.code == 0 and "the copies of its database" in said.out
    assert not ready.home().folder.exists()
