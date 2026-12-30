"""What a page is made from: its address, and the databases for one look at it."""

from collections.abc import Mapping
from contextlib import ExitStack
from datetime import datetime
from sqlite3 import Connection
from types import TracebackType
from typing import Self
from urllib.parse import parse_qs, unquote

from swarm_cafe.chat.team import Team
from swarm_cafe.home import Home
from swarm_cafe.projects.changing import InUse
from swarm_cafe.projects.store import Known, ProjectState, Refusal, only_reading, projects
from swarm_cafe.settings import team_of
from swarm_cafe.store.versions import CHAIN, SHARED_CHAIN, Chain
from swarm_cafe.website.data import SignInShown

IMPORTS: tuple[ProjectState, ...] = (
    "importing",
    "import_failed",
)  # nobody works there yet, and it can still be removed


def way(address: str) -> list[str]:
    """The names in an address. It comes as it is in the browser, where they are encoded."""
    return [unquote(part) for part in address.partition("?")[0].strip("/").split("/")]


def asked(address: str, name: str) -> str | None:
    """What stands behind this name after the `?`."""
    return parse_qs(address.partition("?")[2]).get(name, [None])[-1]


def number(text: str | None) -> int | None:
    """None: no message, ticket or run can have it."""
    return int(text) if text is not None and text.isascii() and text.isdecimal() and len(text) <= 18 else None


class Read:
    """The databases for one look at a page. Each is opened read-only when it's needed, and all are closed afterwards.

    Raises `Refusal` for one that can't be read, also at the end."""

    def __init__(
        self,
        home: Home,
        now: datetime,
        chain: Chain = CHAIN,
        in_use: InUse | None = None,
        signing_in: Mapping[str, SignInShown] | None = None,
    ):
        """`chain`: that of the projects' databases. `in_use`: the settings with which the swarm runs. `signing_in`: how
        far each sign-in is that goes on, by the account."""
        self.home = home
        self.in_use = in_use or InUse({})
        self.now = now
        self.signing_in = signing_in or {}
        self._chain = chain
        self._open = ExitStack[bool | None]()
        self._there: dict[str | None, Connection | None] = {}

    def __enter__(self) -> Self:
        return self

    def __exit__(self, kind: type[BaseException] | None, error: BaseException | None, at: TracebackType | None) -> None:
        self._open.__exit__(kind, error, at)

    def shared(self) -> Connection | None:
        """None: there is none yet."""
        if None not in self._there:
            home = self.home
            opened = only_reading(home.shared_database, home.copies, home, SHARED_CHAIN)
            self._there[None] = self._open.enter_context(opened)
        return self._there[None]

    def known(self, project: str) -> Known | None:
        """None: there is no such project. A name from an address leads nowhere else before this has found it."""
        con = self.shared()
        return None if con is None else projects(con).get(project)

    def team(self, project: str) -> Team:
        return team_of(self.home.project(project))

    def project(self, project: str) -> Connection | None:
        """Of one that is `known`. None: it has none yet, or its first import hasn't ended."""
        if (known := self.known(project)) is None:
            raise Refusal(f"There is no project {project}")
        if known.state in IMPORTS:
            return None
        if project not in self._there:
            its = self.home.project(project)
            opened = only_reading(its.database, its.copies, self.home, self._chain)
            self._there[project] = self._open.enter_context(opened)
        return self._there[project]
