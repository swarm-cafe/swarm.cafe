import fcntl
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from swarm_cafe.store.db import OtherSchema, Refused, Store, StoreInUse
from tests.support.world import World, defined_moves, event, take

OPENS = """
import sys
from pathlib import Path
from swarm_cafe.store.db import Store, StoreInUse
try:
    Store.open(Path(sys.argv[1]))
except StoreInUse as error:
    print(error)
    sys.exit(3)
"""


def second_process(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-c", OPENS, str(path)], capture_output=True, text=True, timeout=30)


def events(store: Store) -> int:
    with store.transaction() as con:
        return con.execute("SELECT count(*) FROM event").fetchone()[0]


def test_a_second_process_is_refused_and_the_first_goes_on(tmp_path: Path):
    path = tmp_path / "swarm.db"
    with Store.open(path) as store:
        second = second_process(path)
        assert second.returncode == 3, second.stderr
        assert str(path) in second.stdout and "another process" in second.stdout
        with pytest.raises(StoreInUse):
            Store.open(path)
        with store.transaction() as con:
            event(con)
        assert events(store) == 1
    assert second_process(path).returncode == 0


def test_what_was_saved_is_there_after_opening_again(tmp_path: Path):
    with Store.open(tmp_path / "swarm.db") as store, store.transaction() as con:
        event(con)
    with Store.open(tmp_path / "swarm.db") as store:
        assert events(store) == 1


@pytest.mark.parametrize("change", ["PRAGMA user_version = 7", "PRAGMA user_version = 0"])
def test_a_database_with_another_schema_is_refused(tmp_path: Path, change: str):
    path = tmp_path / "swarm.db"
    Store.open(path).close()
    con = sqlite3.connect(path)
    con.execute(change)
    con.close()
    for _ in range(2):  # and it isn't left locked
        with pytest.raises(OtherSchema, match=r"swarm\.db"):
            Store.open(path)


def test_an_error_inside_rolls_everything_back(tmp_path: Path):
    with Store.open(tmp_path / "swarm.db") as store:
        with pytest.raises(ZeroDivisionError), store.transaction() as con:
            event(con)
            _ = 1 / 0
        assert events(store) == 0
        with pytest.raises(sqlite3.IntegrityError, match="NOT NULL"), store.transaction() as con:
            event(con)
            con.execute("INSERT INTO event (at) VALUES (NULL)")
        assert events(store) == 0


def test_on_commit_runs_only_after_a_commit(tmp_path: Path):
    path = tmp_path / "swarm.db"
    seen: list[int] = []

    def saved() -> None:
        reader = sqlite3.connect(path)
        seen.append(reader.execute("SELECT count(*) FROM event").fetchone()[0])
        reader.close()

    with Store.open(path, on_commit=saved) as store:
        assert seen == []
        with store.transaction() as con:
            event(con)
            assert seen == []
        assert seen == [1]
        with pytest.raises(ZeroDivisionError), store.transaction() as con:
            event(con)
            _ = 1 / 0
        assert seen == [1]


def test_every_table_is_strict(tmp_path: Path):
    with Store.open(tmp_path / "swarm.db") as store, store.transaction() as con:
        tables = [row for row in con.execute("PRAGMA table_list") if row["type"] == "table"]
        own = [row for row in tables if not row["name"].startswith("sqlite_")]
        assert len(own) > 10
        assert [row["name"] for row in own if not row["strict"]] == []


def test_settings_of_the_connection(tmp_path: Path):
    with Store.open(tmp_path / "swarm.db") as store, store.transaction() as con:
        settings = {name: con.execute(f"PRAGMA {name}").fetchone()[0] for name in ("foreign_keys", "journal_mode")}
        assert settings == {"foreign_keys": 1, "journal_mode": "wal"}
        assert con.execute("PRAGMA synchronous").fetchone()[0] == 2


def test_only_the_moves_of_the_last_start_are_defined(tmp_path: Path):
    world = World()
    epic = world.epic("ready")
    with Store.open(tmp_path / "swarm.db") as store:
        store.allow(defined_moves())
        world.save(store)
        store.allow(move for move in defined_moves() if move[2] != "started")
        with pytest.raises(Refused, match="move-is-defined"), store.transaction() as con:
            take(con, epic, "started", "in_progress")


def test_it_is_free_once_whoever_had_it_closes_it(tmp_path: Path):
    path = tmp_path / "swarm.db"
    with Store.open(path, holder="the first"):
        with pytest.raises(StoreInUse, match="the first"):
            Store.open(path)
    Store.open(path).close()


def test_a_look_at_the_lock_keeps_nobody_out(tmp_path: Path):
    """Another process can have it for an instant, and somebody can open the database just then."""
    path = tmp_path / "swarm.db"
    Store.open(path).close()
    with Path(f"{path}.lock").open() as looking:
        fcntl.flock(looking, fcntl.LOCK_SH)
        done = threading.Timer(0.01, lambda: fcntl.flock(looking, fcntl.LOCK_UN))
        done.start()
        Store.open(path).close()
        done.join()
