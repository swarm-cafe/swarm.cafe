"""The database: one file, opened by one process, changed only in transactions."""

import fcntl
import re
import sqlite3
import time
from collections.abc import Callable, Generator, Iterable
from contextlib import contextmanager
from pathlib import Path
from types import TracebackType
from typing import IO, Self

from swarm_cafe.store.versions import CHAIN, Chain, OtherSchema, version_of

SCHEMA = CHAIN.schema
# how a ticket comes into being; every other move is a transition of its machine
CREATED = [("epic", "", "created", "backlog"), ("story", "", "created", "backlog"), ("task", "", "created", "ready")]


class StoreInUse(Exception):
    """Another process has opened this database. `holder` is what that one says about itself, or ''."""

    def __init__(self, path: Path, holder: str):
        who = f" ({holder})" if holder else ""
        super().__init__(f"{path} is already open in another process{who}. Only one can use it at a time.")
        self.holder = holder


class OlderSchema(OtherSchema):
    """The database can be migrated, and hasn't been yet."""

    def __init__(self, path: Path):
        super().__init__(f"{path} doesn't have the tables of this version of swarm.cafe yet.")


class Refused(Exception):
    """A constraint with a name refused a change. `assumption` is that name."""

    def __init__(self, assumption: str):
        super().__init__(assumption)
        self.assumption = assumption


def take_lock(path: Path, holder: str) -> IO[str]:
    """Nobody else can open this database until the lock is closed. Raises `StoreInUse`."""
    file = Path(f"{path}.lock")
    file.parent.mkdir(parents=True, exist_ok=True)
    lock = file.open("a")
    try:
        _lock(lock)
        lock.truncate(0)
        lock.write(holder)
        lock.flush()
    except BlockingIOError:
        lock.close()
        raise StoreInUse(path, file.read_text()) from None
    except BaseException:
        lock.close()
        raise
    return lock


def _lock(lock: IO[str]) -> None:
    """Tries it for a moment, since a program that has just been started can still have that of a swarm that is
    gone, for an instant."""
    for _ in range(5):
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            time.sleep(0.01)
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)


class Store:
    """An open database. Use `open`, not the constructor."""

    def __init__(self, con: sqlite3.Connection, lock: IO[str] | None, on_commit: Callable[[], None]):
        self._con = con
        self._lock = lock
        self._on_commit = on_commit
        self._names = _names(con)

    @classmethod
    def open(
        cls,
        path: Path,
        *,
        on_commit: Callable[[], None] = lambda: None,
        holder: str = "",
        lock: IO[str] | None = None,
        chain: Chain = CHAIN,
    ) -> Self:
        """`on_commit` runs after every transaction that was saved. `holder` tells others who has the lock.

        `lock`: the caller has it already, from `take_lock`, and also lets go of it. Raises `OtherSchema`, which is
        `OlderSchema` for a database that has to be migrated first.
        """
        own = take_lock(path, holder) if lock is None else None
        try:
            con = _connect(path, chain)
            try:
                return cls(con, own, on_commit)
            except BaseException:
                con.close()
                raise
        except BaseException:
            if own is not None:
                own.close()
            raise

    def close(self) -> None:
        self._con.close()
        if self._lock is not None:
            self._lock.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, kind: type[BaseException] | None, error: BaseException | None, at: TracebackType | None) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection]:
        """Everything inside is saved together, or nothing of it."""
        self._con.execute("BEGIN IMMEDIATE")
        try:
            yield self._con
            self._con.execute("COMMIT")
        except BaseException as error:
            if self._con.in_transaction:  # SQLite may have ended it already, on a full disk for example
                self._con.execute("ROLLBACK")
            name = self._refused_by(error)
            if name is None:
                raise
            raise Refused(name) from error
        self._on_commit()

    def allow(self, moves: Iterable[tuple[str, str, str, str]]) -> None:
        """The moves that exist, each with its level, the state it leaves, its name and the state it leads to."""
        with self.transaction() as con:
            con.execute("DELETE FROM defined_move")
            con.executemany("INSERT INTO defined_move VALUES (?, ?, ?, ?)", [*CREATED, *moves])

    def _refused_by(self, error: BaseException) -> str | None:
        if not isinstance(error, sqlite3.IntegrityError):
            return None
        if error.sqlite_errorname == "SQLITE_CONSTRAINT_TRIGGER":
            return str(error)
        return self._names.get(str(error))


@contextmanager
def reading(path: Path, chain: Chain = CHAIN) -> Generator[sqlite3.Connection]:
    """Everything as it is at one moment, also while another process has it open. Nothing can be changed.

    Raises `OtherSchema` like `Store.open`.
    """
    con = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, isolation_level=None)
    try:
        con.row_factory = sqlite3.Row
        con.execute("BEGIN")
        if version_of(con, chain) != chain.last():
            raise OlderSchema(path)
        yield con
    finally:
        con.close()


@contextmanager
def empty() -> Generator[sqlite3.Connection]:
    """What a database has before the first start, in memory."""
    con = sqlite3.connect(":memory:", isolation_level=None)
    try:
        con.row_factory = sqlite3.Row
        con.executescript(SCHEMA.read_text())
        yield con
    finally:
        con.close()


def _connect(path: Path, chain: Chain) -> sqlite3.Connection:
    con = sqlite3.connect(path, isolation_level=None)
    try:
        con.row_factory = sqlite3.Row
        found, last = version_of(con, chain), chain.last()
        if found not in (0, last):
            raise OlderSchema(path)
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA synchronous = FULL")
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA recursive_triggers = ON")  # so REPLACE can't remove what is kept
        if found == 0:
            schema = chain.schema.read_text(encoding="utf-8")
            con.executescript(f"BEGIN IMMEDIATE;\n{schema}\nPRAGMA user_version = {last};\nCOMMIT;")
        elif con.execute("PRAGMA user_version").fetchone()[0] != last:  # it's from before the versions had numbers
            con.execute(f"PRAGMA user_version = {last}")
        return con
    except BaseException:
        con.close()
        raise


def _names(con: sqlite3.Connection) -> dict[str, str]:
    """The names of the constraints, by what SQLite says when one refuses something. Of an index it says the columns."""
    names: dict[str, str] = {}
    for kind, name, table, sql in con.execute("SELECT type, name, tbl_name, sql FROM sqlite_schema").fetchall():
        if kind == "table":
            for check in re.findall(r'CONSTRAINT "?([\w-]+)"? CHECK', sql):
                names[f"CHECK constraint failed: {check}"] = check
        elif kind == "index" and sql is not None and sql.startswith("CREATE UNIQUE INDEX"):
            columns = ", ".join(f"{table}.{row['name']}" for row in con.execute(f'PRAGMA index_info("{name}")'))
            names[f"UNIQUE constraint failed: {columns}"] = name
    return names
