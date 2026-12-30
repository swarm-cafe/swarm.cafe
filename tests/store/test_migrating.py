"""An older database is copied, and then migrated completely or not at all."""

import os
import resource
import shutil
import signal
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from swarm_cafe.chat.search import refill
from swarm_cafe.core.inputs import StoryText, WriteEpic
from swarm_cafe.store.db import OlderSchema, Store, reading
from swarm_cafe.store.migrating import Migrated, MigrationFailed, NoCopy, bring_up_to_date, latest_copy
from swarm_cafe.store.versions import CHAIN, STEP_4, Chain, shape, shape_of, version_of
from tests.chat.conftest import ADA, Talk
from tests.support.chains import chain_of
from tests.support.running import Running

NOW = datetime(2026, 1, 5, 9, 30, tzinfo=UTC)
ONE = """
CREATE TABLE ticket (id INTEGER PRIMARY KEY, source TEXT, first INTEGER REFERENCES note (id)) STRICT;
CREATE TABLE note (
  id INTEGER PRIMARY KEY, ticket INTEGER NOT NULL REFERENCES ticket (id), text TEXT NOT NULL CHECK (text <> '')
) STRICT;
CREATE INDEX note_ticket ON note (ticket);
CREATE VIRTUAL TABLE words USING fts5 (text);
CREATE TRIGGER note_stays BEFORE DELETE ON note BEGIN SELECT RAISE (ABORT, 'a-note-stays'); END;
"""
TWO = ONE.replace("source TEXT", "origin TEXT") + "CREATE TABLE shelf (id INTEGER PRIMARY KEY) STRICT;\n"
THREE = TWO.replace("CHECK (text <> '')", "CHECK (text <> ''), size TEXT NOT NULL")
TICKETS = [(1, "Ada", 1), (2, None, None)]
NOTES = [(1, 1, "one"), (2, 1, "two")]


def two_steps(tmp_path: Path) -> Chain:
    second = "\n  - rename: {table: ticket, from: source, to: origin}\n  - add_table: {table: shelf}"
    third = "\n  - add_column: {table: note, column: size, start: normal}"
    return chain_of(tmp_path / "chain", ONE, (TWO, second), (THREE, third))


def write(path: Path) -> sqlite3.Connection:
    """As the swarm of version 1 left it. The connection is still open."""
    con = sqlite3.connect(path, isolation_level=None)
    con.execute("PRAGMA journal_mode = WAL")
    con.executescript(f"BEGIN;{ONE}PRAGMA user_version = 1;COMMIT;")
    con.execute("BEGIN")
    con.executemany("INSERT INTO ticket VALUES (?, ?, ?)", TICKETS)
    con.executemany("INSERT INTO note VALUES (?, ?, ?)", NOTES)
    con.execute("INSERT INTO words VALUES ('one')")
    con.execute("COMMIT")
    return con


@pytest.fixture
def path(tmp_path: Path) -> Path:
    path = tmp_path / "swarm.db"
    write(path).close()
    return path


def no_refill(con: sqlite3.Connection) -> None:
    raise AssertionError("the search index hasn't changed")


def migrate(
    path: Path, chain: Chain, now: datetime = NOW, after_each: Callable[[int], None] = lambda number: None
) -> Migrated | None:
    return bring_up_to_date(path, path.parent / "copies", now, refill=no_refill, chain=chain, after_each=after_each)


def content(path: Path) -> tuple[int, list[str]]:
    """The version and all that is saved."""
    with closing(sqlite3.connect(path)) as con:
        return con.execute("PRAGMA user_version").fetchone()[0], list(con.iterdump())


def is_migrated(path: Path, notes: list[tuple[int, int, str]] = NOTES) -> bool:
    with closing(sqlite3.connect(path)) as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        return (
            con.execute("PRAGMA user_version").fetchone()[0] == 3
            and shape(con) == shape_of(THREE)
            and con.execute("SELECT id, origin, first FROM ticket").fetchall() == TICKETS
            and con.execute("SELECT * FROM note").fetchall() == [(*note, "normal") for note in notes]
            and con.execute("SELECT text FROM words").fetchall() == [("one",)]
        )


def names(path: Path) -> list[str]:
    return sorted(file.name for file in (path.parent / "copies").iterdir())


def breaks(chain: Chain, statement: str) -> None:
    """The last migration ends with an error."""
    script = chain.folder / "0003.run.sql"
    script.write_text(script.read_text() + statement)


# ---- migrating ------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R11.1-1")
def test_a_database_is_migrated_over_several_versions_at_once(tmp_path: Path, path: Path):
    chain, before = two_steps(tmp_path), content(path)
    done = migrate(path, chain)
    assert done == Migrated(1, 3, tmp_path / "copies" / "2026-01-05-093000-version-1.db")
    assert done is not None and is_migrated(path) and content(done.copy) == before
    Store.open(path, chain=chain).close()


def test_a_failure_in_the_last_migration_undoes_the_first_too(tmp_path: Path, path: Path):
    chain, before = two_steps(tmp_path), content(path)
    breaks(chain, "INSERT INTO nowhere VALUES (1);\n")
    with pytest.raises(MigrationFailed, match="from version 1 to 3: no such table: nowhere") as failed:
        migrate(path, chain)
    assert content(path) == before == content(failed.value.copy)


def test_a_reference_to_nothing_undoes_everything(tmp_path: Path, path: Path):
    chain, before = two_steps(tmp_path), content(path)
    breaks(chain, "UPDATE note SET ticket = 7 WHERE id = 2;\n")
    with pytest.raises(MigrationFailed, match="note refers to rows of ticket that are missing"):
        migrate(path, chain)
    assert content(path) == before


def killed_after(statement: int, path: Path, chain: Chain) -> bool:
    """Whether a process that migrates came that far, and was killed there."""

    def kill(number: int) -> None:
        if number == statement:
            os.kill(os.getpid(), signal.SIGKILL)

    process = os.fork()
    if process == 0:
        try:
            migrate(path, chain, after_each=kill)
            os._exit(0)
        finally:
            os._exit(1)  # it must never go on with the tests
    _, status = os.waitpid(process, 0)
    assert os.WIFSIGNALED(status) or os.WEXITSTATUS(status) == 0
    return os.WIFSIGNALED(status)


@pytest.mark.rule("R11.1-1")
def test_a_process_killed_after_any_statement_leaves_the_old_database(tmp_path: Path, path: Path):
    chain, before = two_steps(tmp_path), content(path)
    statements = sum(len(chain.script(number)) for number in (2, 3)) + 1  # and the one that saves the version
    assert statements > 10
    for statement in range(1, statements + 1):
        assert killed_after(statement, path, chain)
        assert content(path) == before, f"after statement {statement}"
    assert not killed_after(statements + 1, path, chain)
    assert is_migrated(path) and len(names(path)) == 1


def test_what_is_only_in_the_wal_is_in_the_copy_and_stays(tmp_path: Path):
    """The swarm was killed, so nothing has moved its last messages into the database itself."""
    chain, path, killed = two_steps(tmp_path), tmp_path / "swarm.db", tmp_path / "killed"
    killed.mkdir()
    with closing(write(killed / "swarm.db")) as con:
        con.execute("INSERT INTO note VALUES (3, 2, 'the latest')")
        for end in ("", "-wal"):
            shutil.copyfile(killed / f"swarm.db{end}", f"{path}{end}")
    assert b"the latest" not in path.read_bytes() and b"the latest" in Path(f"{path}-wal").read_bytes()
    done = migrate(path, chain)
    assert done is not None and is_migrated(path, [*NOTES, (3, 2, "the latest")])
    assert names(path) == [done.copy.name]  # it's one file, and needs no other
    with closing(sqlite3.connect(done.copy)) as con:
        assert con.execute("SELECT id FROM note").fetchall() == [(1,), (2,), (3,)]


def test_a_reader_sees_the_old_state_to_its_end(tmp_path: Path, path: Path):
    chain = two_steps(tmp_path)
    old = Chain(tmp_path / "old", tmp_path / "old" / "0001.sql")
    old.folder.mkdir()
    old.schema.write_text(ONE)
    with reading(path, old) as con:  # a page of the version before
        assert migrate(path, chain) is not None
        assert [tuple(row) for row in con.execute("SELECT id, source, first FROM ticket")] == TICKETS
    assert is_migrated(path)


def test_the_result_has_to_have_the_shape_of_the_snapshot(tmp_path: Path, path: Path):
    chain, before = two_steps(tmp_path), content(path)
    breaks(chain, "DROP INDEX note_ticket;\n")
    with pytest.raises(MigrationFailed, match="the index note_ticket isn't as this version has it"):
        migrate(path, chain)
    assert content(path) == before


def test_a_search_index_that_changes_back_is_filled_again(tmp_path: Path, path: Path):
    """The versions in between have made it empty, though its definition is the same at the end."""
    other = ONE.replace("fts5 (text)", "fts5 (text, tokenize = 'porter')")
    last = f"{ONE}CREATE TABLE shelf (id INTEGER PRIMARY KEY) STRICT;\n"
    chain = chain_of(tmp_path / "chain", ONE, (other, ""), (ONE, ""), (last, "\n  - add_table: {table: shelf}"))
    filled: list[int] = []

    def fill(con: sqlite3.Connection) -> None:
        filled.append(con.execute("SELECT count(*) FROM words").fetchone()[0])
        con.execute("INSERT INTO words VALUES ('again')")

    assert bring_up_to_date(path, tmp_path / "copies", NOW, refill=fill, chain=chain) is not None
    assert filled == [0]
    with closing(sqlite3.connect(path)) as con:
        assert con.execute("SELECT text FROM words").fetchall() == [("again",)]


# ---- the copy -------------------------------------------------------------------------------------------------------


def test_the_copy_is_named_after_the_time_and_the_version(tmp_path: Path, path: Path):
    migrate(path, two_steps(tmp_path))
    assert names(path) == ["2026-01-05-093000-version-1.db"]


def add_note(path: Path, number: int) -> None:
    with closing(sqlite3.connect(path, isolation_level=None)) as con:
        con.execute("INSERT INTO note VALUES (?, 1, 'more')", (number,))


def test_no_copy_replaces_another(tmp_path: Path, path: Path):
    """Also not in the same second, as after the clock was put back."""
    chain = two_steps(tmp_path)
    breaks(chain, "INSERT INTO nowhere VALUES (1);\n")
    states: list[tuple[int, list[str]]] = []
    for number in range(3, 14):
        add_note(path, number)
        states.append(content(path))
        with pytest.raises(MigrationFailed) as failed:
            migrate(path, chain)
        assert latest_copy(tmp_path / "copies", [1]) == failed.value.copy
        assert content(failed.value.copy) == states[-1]
    assert len(names(path)) == len(states) == 11
    assert {"2026-01-05-093000-version-1.db", "2026-01-05-093000-version-1-2.db"} <= set(names(path))


def test_a_failed_start_repeated_keeps_one_copy(tmp_path: Path, path: Path):
    chain = two_steps(tmp_path)
    breaks(chain, "INSERT INTO nowhere VALUES (1);\n")

    def fails(minutes: int) -> Path:
        with pytest.raises(MigrationFailed) as failed:
            migrate(path, chain, NOW + timedelta(minutes=minutes))
        return failed.value.copy

    first = fails(0)
    assert fails(1) == fails(2) == first and names(path) == [first.name]
    add_note(path, 3)
    second = fails(3)
    assert names(path) == [first.name, second.name] and second.name == "2026-01-05-093300-version-1.db"


def test_a_copy_that_cant_be_finished_changes_nothing(tmp_path: Path, path: Path):
    chain = two_steps(tmp_path)
    with closing(sqlite3.connect(path, isolation_level=None)) as con:
        con.execute("INSERT INTO note VALUES (3, 1, ?)", ("long" * 50_000,))
    before, limits = content(path), resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024, limits[1]))  # as on a disk that gets full
    try:
        with pytest.raises(NoCopy, match="couldn't be copied"):
            migrate(path, chain)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, limits)
    assert content(path) == before and names(path) == []
    assert migrate(path, chain) is not None


def test_a_folder_that_cant_be_made_is_no_copy_either(tmp_path: Path, path: Path):
    before = content(path)
    (tmp_path / "copies").touch()
    with pytest.raises(NoCopy):
        migrate(path, two_steps(tmp_path))
    assert content(path) == before


def test_half_a_copy_of_a_killed_start_is_cleared_away(tmp_path: Path, path: Path):
    (tmp_path / "copies").mkdir()
    (tmp_path / "copies" / "unfinished.db").write_text("half")
    assert latest_copy(tmp_path / "copies", [1]) is None
    done = migrate(path, two_steps(tmp_path))
    assert done is not None and names(path) == [done.copy.name]


def test_a_copy_can_be_put_back(tmp_path: Path, path: Path):
    """As the texts say: the files that belong to the newer database go, or SQLite would mix the two."""
    chain, before = two_steps(tmp_path), content(path)
    done = migrate(path, chain)
    assert done is not None
    with closing(sqlite3.connect(path, isolation_level=None)) as con:  # it was killed, so its files are still there
        con.execute("INSERT INTO shelf VALUES (1)")
        kept = Path(f"{path}-wal").read_bytes()
    Path(f"{path}-wal").write_bytes(kept)
    shutil.copyfile(done.copy, path)
    for end in ("-wal", "-shm"):
        Path(f"{path}{end}").unlink(missing_ok=True)
    assert content(path) == before
    assert migrate(path, chain) == done and is_migrated(path)  # with the copy that is there already


# ---- what needs no migration ----------------------------------------------------------------------------------------


def test_a_new_and_a_current_database_get_no_copy(tmp_path: Path):
    chain, path = two_steps(tmp_path), tmp_path / "swarm.db"
    assert migrate(path, chain) is None and not path.exists()
    path.touch()  # it was killed before it had any table
    assert migrate(path, chain) is None
    Store.open(path, chain=chain).close()
    before = content(path)
    assert before[0] == 3 and migrate(path, chain) is None
    assert content(path) == before and not (tmp_path / "copies").exists()


def test_a_database_of_step_4_is_opened_and_gets_the_number_1(tmp_path: Path):
    path = tmp_path / "swarm.db"
    with closing(sqlite3.connect(path)) as con:
        con.executescript(f"{CHAIN.snapshot(1)}\nPRAGMA user_version = {STEP_4};")
    chain = chain_of(tmp_path / "chain", CHAIN.snapshot(1))
    with reading(path, chain) as con:
        assert version_of(con) == 1
    assert migrate(path, chain) is None
    Store.open(path, chain=chain).close()
    assert content(path)[0] == 1


def test_open_and_reading_refuse_an_older_one(tmp_path: Path, path: Path):
    chain, before = two_steps(tmp_path), path.read_bytes()
    for _ in range(2):  # and it isn't left locked
        with pytest.raises(OlderSchema, match=r"swarm\.db"):
            Store.open(path, chain=chain)
        with pytest.raises(OlderSchema, match=r"swarm\.db"), reading(path, chain):
            pass
    assert path.read_bytes() == before and not (tmp_path / "copies").exists()


# ---- the search -----------------------------------------------------------------------------------------------------


def test_the_search_is_refilled_as_if_it_had_been_written(running: Running):
    talk = Talk(running)
    first = talk.you("#dev", "The login page is slow")
    talk.you(first, "The login page is very slow", replaces=first)
    talk.says(ADA, "ticket", "Jörg's 'words'")
    story = StoryText("Sort by price", "Cheapest at the top", {1: "Equal prices keep their order", 2: "It's fast"})
    core = running.core
    epic, sorting = core.created(core.hand_in(WriteEpic(id="wish", title="Catalogue", text="Long", stories=(story,))))
    again = StoryText("Sort by name", "From A to Z", {1: "Accents don't matter"}, ticket=sorting)
    core.hand_in(WriteEpic(id="again", title="Shop", text="Short", stories=(again,), ticket=epic))
    rows = "SELECT rowid, title, text FROM chat_search ORDER BY rowid"
    before = running.all(rows)
    written = {-row[0] for row in before if row[0] < 0}
    assert {epic, sorting} <= written and len([row for row in before if row[0] > 0]) == 3
    with running.store.transaction() as con:
        con.execute("DELETE FROM chat_search")
        refill(con)
    after = running.all(rows)
    assert [row for row in after if row[0] > 0 or -row[0] in written] == before
    # those that the test has put into the database without the swarm are found now too
    assert {-row[0] for row in after if row[0] < 0} == {id for (id,) in running.all("SELECT id FROM ticket")}
