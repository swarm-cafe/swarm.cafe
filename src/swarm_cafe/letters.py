"""What you write, on its way to the swarm: files that the website leaves in a folder, and the swarm takes in."""

import json
import os
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from swarm_cafe.chat.reading import Place
from swarm_cafe.chat.saving import Post, React, Seen

_KINDS: Mapping[str, type[Post | React | Seen]] = {"post": Post, "react": React, "seen": Seen}


@dataclass(frozen=True)
class Letter:
    id: str
    what: Mapping[str, Any]
    file: Path

    @property
    def written(self) -> datetime:
        return datetime.fromtimestamp(int(self.file.name.partition("-")[0]) / 1e9, UTC)


def put(folder: Path, what: Mapping[str, Any], id: str) -> None:
    """All of it or nothing. It comes after every letter that is still there."""
    folder.mkdir(parents=True, exist_ok=True)
    handle, half = tempfile.mkstemp(dir=folder, prefix=".half-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump({"id": id, "what": what}, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        # the file system knows when it was written. Two letters of one moment or a clock put back don't matter
        last = max((int(there.name.partition("-")[0]) for there in _files(folder)), default=0)
        time = max(os.stat(half).st_mtime_ns, last + 1)
        os.replace(half, folder / f"{time:020}-{id}.json")
    except BaseException:
        os.unlink(half)
        raise
    there = os.open(folder, os.O_DIRECTORY)
    try:
        os.fsync(there)  # else its name can be lost with the machine's power
    finally:
        os.close(there)


def read(folder: Path) -> list[Letter]:
    """In the order they were written. Whoever has saved one removes its file."""
    found: list[Letter] = []
    for file in _files(folder):
        try:
            there = json.loads(file.read_text(encoding="utf-8"))
        except FileNotFoundError:  # the swarm has taken it in just now
            continue
        found.append(Letter(there["id"], there["what"], file))
    return found


def _files(folder: Path) -> list[Path]:
    """Without those that are only half written."""
    return sorted(folder.glob("[0-9]*-*.json"))


# ---- what the chat gets ---------------------------------------------------------------------------------------------


def packed(given: Post | React | Seen) -> dict[str, Any]:
    """For `put`, which gets its ID beside it."""
    kind = next(name for name, one in _KINDS.items() if isinstance(given, one))
    there = asdict(given)
    del there["id"]
    return {"kind": kind, **there}


def unpacked(letter: Letter) -> Post | React | Seen:
    there = dict(letter.what)
    kind = _KINDS[there.pop("kind")]
    if "place" in there:
        there["place"] = Place(**there["place"])
    return kind(id=letter.id, **there)
