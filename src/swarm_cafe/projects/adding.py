"""Whether repositories can become a project. Plain code asks each remote, and nothing is saved here or changed there.

What is asked over the network is in `Reach`, and `Network` is the real one.
"""

import queue
import re
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol
from urllib.parse import unquote

from swarm_cafe.connectors.github_api import ADDRESS
from swarm_cafe.connectors.github_token import run_gh
from swarm_cafe.connectors.merge_requests import Needs, Refused, SignInRefused, Unreachable, for_the_website
from swarm_cafe.home import Home
from swarm_cafe.repo.central import Central, github_repository, in_one_line
from swarm_cafe.repo.git import GitFailed, Stopped
from swarm_cafe.runner.commands import listed
from swarm_cafe.runner.service import OnGitHub
from swarm_cafe.settings import Repository, wrong_address
from swarm_cafe.workflow.types import GATES

LIMIT = 30.0  # seconds for each check
_CLEANS_UP = 2.0  # seconds
HEAD = "HEAD"


@dataclass(frozen=True)
class Asked:
    address: str
    branch: str | None  # None: the remote's default branch


@dataclass(frozen=True)
class Known:
    """A project that is there already."""

    project: str
    archived: bool
    repositories: frozenset[tuple[str, str]]  # address and branch
    deleting: bool = False


class Reach(Protocol):
    """What is asked over the network. All of it can raise `Unreachable`, `SignInRefused`, `Refused` and `GitFailed`."""

    def branches(self, address: str) -> Mapping[str, str]:
        """The commit of each branch, and as `HEAD` the name of the default one."""
        ...

    def may_push(self, address: str) -> str | None:
        """None, or why not."""
        ...

    def needs(self, address: str, branch: str) -> Needs | None:
        """What the branch requires. None: it isn't on GitHub, so nobody can say."""
        ...


@dataclass(frozen=True)
class CanBeAdded:
    repositories: tuple[Repository, ...]
    required: tuple[Needs | None, ...]  # None: not on GitHub

    def requirements(self) -> str:
        """What the branches require before something is merged into them, in words. Empty: nobody can say."""
        there = zip(self.repositories, self.required, strict=True)
        return " ".join(_required(one, needs) for one, needs in there if needs is not None)


@dataclass(frozen=True)
class CanNot:
    address: str
    why: str
    how: str | None = None  # what puts it right

    @property
    def said(self) -> str:
        """Without the address, for where that is seen anyway."""
        more = "" if self.how is None or self.how in self.why else f". {self.how}"
        return f"{self.why}{more}"

    def __str__(self) -> str:
        return f"{self.address}: {self.said}"


@dataclass(frozen=True)
class Branches:
    """Of a repository that can be used."""

    names: tuple[str, ...]  # the default one first
    usual: str | None  # the default one. None: the remote names none


def try_out(asked: Sequence[Asked], known: Sequence[Known], reach: Reach, limit: float = LIMIT) -> CanBeAdded | CanNot:
    """`limit`: the seconds for each check. One repository that is refused refuses all."""
    if wrong := refused_at_once(asked, known):
        return wrong
    found: list[Repository] = []
    required: list[Needs | None] = []
    for one in asked:
        try:
            branch, needs = look_at(one, reach, limit)
        except CannotBe as wrong:
            return wrong.why
        except Stopped:
            raise
        except (Unreachable, SignInRefused, Refused, GitFailed) as error:
            return _because_of(one.address, error)
        if any(_same(one.address, branch) == _same(other.address, other.branch) for other in found):
            return CanNot(one.address, f"the branch {branch} of it was given twice. Give it once")
        found.append(Repository(name_of(one.address, [other.name for other in found]), one.address, branch, "rebase"))
        required.append(needs)
    if there := is_there([(one.address, one.branch) for one in found], known):
        return there
    return CanBeAdded(tuple(found), tuple(required))


def _because_of(address: str, error: Exception) -> CanNot:
    link = error.fix if isinstance(error, SignInRefused) and (error.fix or "").startswith("https://") else None
    return CanNot(address, in_one_line(for_the_website(error)), link)


def branches_of(address: str, reach: Reach, limit: float = LIMIT) -> Branches | CanNot:
    """Which ones can be chosen, when the swarm can read the repository and push to it. `limit`: as for `try_out`."""
    if wrong := wrong_address(address):
        return CanNot(hidden(address), *wrong)
    try:
        there = _with_commits(address, reach, limit)
        if why := _within(limit, lambda: reach.may_push(address)):
            return CanNot(address, why)
    except CannotBe as wrong:
        return wrong.why
    except Stopped:
        raise
    except (Unreachable, SignInRefused, Refused, GitFailed) as error:
        return _because_of(address, error)
    usual = there.get(HEAD)
    names = sorted(there.keys() - {HEAD}, key=lambda name: (name != usual, name))
    return Branches(tuple(names), usual if usual in names else None)


def _with_commits(address: str, reach: Reach, limit: float) -> Mapping[str, str]:
    """As `Reach.branches`. Raises `CannotBe` when there are none."""
    there = _within(limit, lambda: reach.branches(address))
    if not there.keys() - {HEAD}:
        raise CannotBe(CanNot(address, "it has no commit yet. Push one first"))
    return there


def refused_at_once(asked: Sequence[Asked], known: Sequence[Known]) -> CanNot | None:
    """What can be said before anybody is asked over the network. None: nothing."""
    for one in asked:
        if wrong := wrong_address(one.address):
            return CanNot(hidden(one.address), *wrong)
    given = [(one.address, one.branch) for one in asked if one.branch is not None]
    return is_there(given, known) if len(given) == len(asked) else None


def _required(repository: Repository, needs: Needs) -> str:
    what: list[str] = []
    if needs.approvals:
        what.append(f"{needs.approvals} approval{'' if needs.approvals == 1 else 's'}")
    if needs.checks:
        what.append(f"the check{'' if len(needs.checks) == 1 else 's'} {listed(needs.checks)}")
    if needs.up_to_date:
        what.append("that it's up to date with the branch")
    where = f"{repository.branch} of {repository.address}"
    if not needs.known:
        seen = f" It sees: {listed(what)}." if what else ""
        return f"This sign-in can't see all that {where} requires before a merge.{seen}"
    return f"Before a merge, {where} requires {listed(what) if what else 'neither approvals nor checks'}."


def can_be_pushed(address: str, reach: Reach, limit: float = LIMIT) -> CanNot | None:
    """Whether a remote can get something that isn't a project, which can still be empty. Raises what `reach` does."""
    if wrong := wrong_address(address):
        return CanNot(hidden(address), *wrong)
    _within(limit, lambda: reach.branches(address))
    why = _within(limit, lambda: reach.may_push(address))
    return None if why is None else CanNot(address, why)


class CannotBe(Exception):
    def __init__(self, why: CanNot):
        super().__init__(str(why))
        self.why = why


def look_at(one: Asked, reach: Reach, limit: float = LIMIT) -> tuple[str, Needs | None]:
    """The branch, and what it requires. Raises `CannotBe`, and what `reach` does."""
    address = one.address

    def no(why: str, how: str | None = None) -> CannotBe:
        return CannotBe(CanNot(address, why, how))

    branches = _with_commits(address, reach, limit)
    branch = one.branch or branches.get(HEAD)
    if branch is None:
        raise no("it names no default branch. Say which one the swarm works for")
    if branch not in branches:
        raise no(f"there is no branch {branch}. Give one that is there")
    if wrong := _within(limit, lambda: reach.may_push(address)):
        raise no(wrong)
    needs = _within(limit, lambda: reach.needs(address, branch))
    if needs is not None and not needs.methods & {"rebase", "squash"}:
        repository = github_repository(address)
        where = f"https://github.com/{repository}/settings"
        why = f"GitHub allows neither rebase nor squash merging for {branch}, and an epic is merged as one commit"
        raise no(f'{why}. Turn on "Allow rebase merging" at {where}, and in the rules of {branch}', where)
    return branch, needs


def _within[T](limit: float, ask: Callable[[], T]) -> T:
    """Whoever doesn't answer in time isn't waited for. Git is ended then too, and only gets to clean up."""
    answers: queue.Queue[tuple[T | None, BaseException | None]] = queue.Queue()

    def run() -> None:
        try:
            answers.put((ask(), None))
        except BaseException as error:
            answers.put((None, error))

    asks = threading.Thread(target=run, daemon=True)
    asks.start()
    try:
        answer, error = answers.get(timeout=limit)
    except queue.Empty:
        asks.join(_CLEANS_UP)
        raise _too_slow(limit) from None
    if error is not None:
        raise error
    return answer  # pyright: ignore[reportReturnType]


def _too_slow(limit: float) -> Unreachable:
    return Unreachable(f"it didn't answer within {limit:g} seconds. Try it again later")


def is_there(asked: Sequence[tuple[str, str]], known: Sequence[Known]) -> CanNot | None:
    """Only exactly the same ones are. One of them can be in several projects, such as a shared library."""
    these = {_same(*one) for one in asked}
    for project in known:
        if these == {_same(*one) for one in project.repositories}:
            name = project.project
            why = f"{name} is archived, unarchive it" if project.archived else f"it's there already as {name}"
            if project.deleting:
                why = f"it's there as {name}, which is being deleted. Add it again once that is done"
            return CanNot(asked[0][0], why)
    return None


def _same(address: str, branch: str) -> tuple[str, str]:
    """An address can be written in several ways."""
    if repository := github_repository(address):
        return f"github.com/{repository.lower()}", branch
    return address.rstrip("/").removesuffix(".git"), branch


def name_of(address: str, taken: Sequence[str] = ()) -> str:
    """Of a repository or a project in the settings, after the last part of its address."""
    last = unquote(re.split(r"[/:]", address.rstrip("/").removesuffix(".git").rstrip("/"))[-1])
    name = re.sub(r"[^a-z0-9]+", "-", last.lower()).strip("-") or "repository"
    number, found = 1, name
    while found in taken or found == GATES:
        number += 1
        found = f"{name}-{number}"
    return found


def hidden(address: str) -> str:
    """Without what stands before the machine's name, since that can be a password."""
    return re.sub(r"(?<=//)[^/]*@" if "//" in address else r"^[^/]*@", "", address)


# ---- over the network -----------------------------------------------------------------------------------------------


class Network:
    """What it needs on this machine is in a folder that is gone afterwards."""

    def __init__(
        self,
        home: Home,
        clock: Callable[[], datetime],
        github: str = ADDRESS,
        *,
        run: Callable[[list[str]], str] = run_gh,
        limit: float = LIMIT,
        stop: threading.Event | None = None,
    ):
        """`github`: where it's asked. `run`: how `gh` is. `stop`: ends what waits for a remote."""
        self._home = home
        self._clock = clock
        self._github = github
        self._run = run
        self._limit = limit
        self._stop = stop

    def branches(self, address: str) -> Mapping[str, str]:
        with self._central(address) as central:
            said = central.reach("ls-remote", "--symref", "--", central.project, HEAD, "refs/heads/*").decode()
        found: dict[str, str] = {}
        for line in said.splitlines():
            what, _, name = line.partition("\t")
            if name == HEAD and what.startswith("ref: "):
                found[HEAD] = what.removeprefix("ref: refs/heads/")
            elif name.startswith("refs/heads/"):
                found[name.removeprefix("refs/heads/")] = what
        return found

    def may_push(self, address: str) -> str | None:
        if there := self._on_github(address):
            there.tokens.try_it(there.repository)
            return None
        with self._central(address) as central:
            commit = central.commit_tree(central.git.run("mktree").decode().strip(), (), "Try it out\n")
            branch = f"refs/heads/swarm-cafe-{uuid.uuid4().hex[:8]}"  # a new one, and it never gets there
            try:
                central.reach("push", "--dry-run", "--", central.project, f"{commit}:{branch}")
            except (GitFailed, SignInRefused) as refused:
                return f"you can read it, but not push: {in_one_line(for_the_website(refused))}"
        return None

    def needs(self, address: str, branch: str) -> Needs | None:
        there = self._on_github(address)
        return None if there is None else there.api().needs(branch)

    def _on_github(self, address: str) -> OnGitHub | None:
        repository = github_repository(address)
        if repository is None:
            return None
        return OnGitHub(self._home, repository, self._clock, run=self._run, address=self._github)

    @contextmanager
    def _central(self, address: str) -> Generator[Central]:
        """For one check: all of its commands end when its time is up."""
        until = time.monotonic() + self._limit
        there = self._on_github(address)
        with tempfile.TemporaryDirectory(prefix="swarm-cafe-") as folder:
            repo = Path(folder) / "repo.git"
            repo.mkdir()
            access = None if there is None else there.access
            central = Central(repo, address, "main", "swarm/", access, self._limit, stop=self._stop, until=until)
            central.git.run("init", "--quiet", "--bare", "--template=")
            try:
                yield central
            except GitFailed, Unreachable:  # Git only says that it was ended
                if time.monotonic() >= until:
                    raise _too_slow(self._limit) from None
                raise
