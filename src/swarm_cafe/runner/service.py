"""Where a project is: on GitHub, or on any other remote. The swarm works with both in the same way.

Either can be away for hours. That is noticed here, with everything that is asked. It says nothing about any epic.
"""

import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from typing import Any, Literal, override

from swarm_cafe.connectors import heard, stand_in
from swarm_cafe.connectors.github import GitHub, pause
from swarm_cafe.connectors.github_api import ADDRESS, PAGE, Api
from swarm_cafe.connectors.github_token import Tokens, run_gh
from swarm_cafe.connectors.heard import Heard, heard_in
from swarm_cafe.connectors.merge_requests import (
    Approvals,
    Blocked,
    Checks,
    Merged,
    MergedAs,
    MergeRequests,
    Needs,
    News,
    Refused,
    SignInRefused,
    SignInsDamaged,
    SomebodyPushed,
    Unreachable,
    for_the_website,
)
from swarm_cafe.connectors.stand_in import StandIn, requests_in
from swarm_cafe.home import Home, ProjectHome
from swarm_cafe.repo.central import Access, host
from swarm_cafe.repo.remote import Remote
from swarm_cafe.repo.worktrees import Worktrees
from swarm_cafe.settings import Repository, Settings
from swarm_cafe.workflow.types import GATES

GIT = "https://github.com"
type Way = str  # each can fail alone: `api` and `git`, with the name of each repository
type Kind = Literal["away", "sign-in"]


# ---- whether it answers ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Outage:
    kind: Kind
    text: str  # what the last try said
    since: datetime
    last: datetime  # when it was tried last
    where: str | None  # what can't be reached, when that isn't the project's service
    of_all: bool = False  # the file with all sign-ins is damaged. You're told that apart, once


def first(outages: Sequence[Outage]) -> Outage:
    """The one that has gone on for longest. One that says something about its service comes before those that don't."""
    return min(outages, key=lambda one: (one.of_all, one.since))


class Contact:
    """What was noticed with everything that a service was asked, by any thread."""

    def __init__(self, clock: Callable[[], datetime]):
        self._clock = clock
        self._lock = threading.Lock()
        self._outages: dict[Way, Outage] = {}
        self._answered: set[str | None] = set()  # the services that did, since the start of the swarm

    def noted(self, way: Way, error: Exception | None, where: str | None = None) -> None:
        """None: it has answered, also when that was no. `where`: what was asked, unless it's the project's service."""
        with self._lock:
            before = self._outages.pop(way, None)
            if not isinstance(error, Unreachable | SignInRefused):
                self._answered.add(where)
                return
            kind: Kind = "away" if isinstance(error, Unreachable) else "sign-in"
            now = self._clock()
            since = before.since if before is not None and before.kind == kind else now
            self._outages[way] = Outage(
                kind, for_the_website(error), since, now, where, isinstance(error, SignInsDamaged)
            )

    def answered(self, where: str | None) -> bool:
        """Whether it has since the start of the swarm. None: the project's service."""
        with self._lock:
            return where in self._answered

    def outages(self) -> list[Outage]:
        """One for each service and kind."""
        with self._lock:
            each: set[tuple[str | None, Kind]] = {(one.where, one.kind) for one in self._outages.values()}
        found = [self.outage(kind, where) for where, kind in each]
        return [one for one in found if one is not None]

    def refusals(self) -> list[Outage]:
        """Of the sign-in, one for each way that is refused now."""
        with self._lock:
            return [one for one in self._outages.values() if one.kind == "sign-in" and not one.of_all]

    def outage(self, kind: Kind, *where: str | None) -> Outage | None:
        """The one that has gone on for longest. `where`: only of this service."""
        with self._lock:
            there = [one for one in self._outages.values() if one.kind == kind and (not where or one.where == where[0])]
        if not there:
            return None
        return replace(first(there), last=max(one.last for one in there))


@dataclass(frozen=True)
class Pauses:
    """In seconds. Tests have shorter ones."""

    first: float = 5  # after the first failure. Each one is twice as long as the one before
    longest: float = 300
    looks: Callable[[int], float] = pause  # between two looks at the pull requests, after so many that failed
    writes: float = 1  # between two writes, as GitHub wants it
    news: float = 60  # as long as it can take until the news comes that somebody else has pushed


# ---- GitHub ---------------------------------------------------------------------------------------------------------


class _Asked(Api):
    """It notes whether GitHub answers."""

    contact: Contact
    way: Way
    where: str | None  # as for `Contact.noted`

    @override
    def _call(
        self, verb: str, path: str, given: dict[str, Any] | None = None, tag: str | None = None
    ) -> tuple[dict[str, Any], Any]:
        try:
            answer = super()._call(verb, path, given, tag)
        except (Unreachable, SignInRefused, Refused) as error:
            self.contact.noted(self.way, error, self.where)
            raise
        self.contact.noted(self.way, None, self.where)
        return answer


class OnGitHub:
    """The way to one repository there. Git and the pull requests share the token, so a refused one is gone for both."""

    def __init__(
        self,
        home: Home,
        repository: str,
        clock: Callable[[], datetime],
        *,
        run: Callable[[list[str]], str] = run_gh,
        address: str = ADDRESS,
        page: int = PAGE,
        pauses: Pauses | None = None,
    ):
        """`address`: where GitHub is asked. A test's one has its repositories there too."""
        self.repository = repository
        self.pauses = pauses or Pauses()
        self.contact = Contact(clock)
        self.where: str | None = None  # how GitHub is called, when the project's first repository is somewhere else
        self.tokens = Tokens(home, repository.split("/")[0], run, clock, address)
        self._address = address
        self._page = page
        self._sign_in = f"swarmcafe login github{home.option}"
        git = GIT if address == ADDRESS else address
        self.access = Access(
            url=f"{git}/{repository}.git",
            service=git,
            token=self._token,
            forget=self.tokens.forget,
            sign_in=self._sign_in,
        )

    def _token(self) -> str:
        return self.tokens.for_repository(self.repository)

    def api(self) -> Api:
        given: dict[str, Any] = {"apart": self.pauses.writes, "page": self._page, "sign_in": self._sign_in}
        there = _Asked(self.repository, self._token, self._address, **given, forget=self.tokens.forget)
        there.contact, there.way, there.where = self.contact, f"api {self.repository}", self.where
        return there


# ---- what the swarm works with --------------------------------------------------------------------------------------


class There:
    """One repository of the project, on a remote that nothing more is known of. Its merge requests are only here."""

    remote: Remote | None = None  # for the branches that the swarm has there. None: it only changes main

    def __init__(self, name: str, where: str, requests: MergeRequests):
        """`name`: of the repository, in the project. `where`: how its service is called."""
        self.name = name
        self.where = where
        self.requests = requests

    def start(self) -> None:
        """From now on news comes."""

    def stop(self) -> None:
        """No news comes any more."""

    def leave(self, epic: int, *, merged: bool) -> bool:
        """Nothing of a finished epic stays there. Again, it changes nothing. False: its branch has commits of somebody
        else, so that stays."""
        return True

    def trouble(self) -> str | None:
        """Why no news comes, when it isn't an outage."""
        return None

    def link(self, epic: int) -> str | None:
        """Its merge request, as people find it from another one. None: there is none, or nobody else sees it."""
        return None


class Service:
    """All repositories of a project, there where they are. What names none is about the first one, which is the only
    one of most projects. Drafts are only there."""

    def __init__(
        self,
        there: Sequence[There],
        news: Mapping[str, Callable[[int], list[News]]],
        close: Callable[[], None],
        contact: Contact,
        pauses: Pauses,
    ):
        """`news`: what gives the news after a number, by the name under which it's known how far it was read."""
        self._there = {one.name: one for one in there}
        self._news = news
        self._close = close
        first = there[0]
        self.repository = first.name
        self.where = first.where
        self.requests = first.requests
        self.remote = first.remote
        self.on_github = tuple(one.name for one in there if one.remote is not None)
        self.contact = contact
        self.pauses = pauses
        # while main is compared with what the swarm knows, nothing is merged there, and the other way round
        self.moving_main = threading.Lock()
        self.only_here: set[str] = set()  # commits whose suite runs on this machine, since the project's CI doesn't
        self._said: set[str] = set()  # what keeps something waiting, while it does
        self._put_off: dict[int, tuple[float, datetime]] = {}  # epics in CI: the last pause, and when it's over
        self._refused: dict[int, tuple[str, int, datetime]] = {}  # epics in Release: why, how often, and until when

    def of(self, repository: str) -> There:
        return self._there[repository]

    def start(self) -> None:
        """From now on news comes."""
        for one in self._there.values():
            one.start()

    def stop(self) -> None:
        for one in self._there.values():
            one.stop()
        self._close()

    @property
    def sources(self) -> tuple[str, ...]:
        """The names of what gives news."""
        return tuple(self._news)

    def listen(self, source: str, after: int) -> list[News]:
        """What came after the news with this number, in all repositories."""
        found = self._news[source](after)
        return [one for news in found if (one := self._understood(news)) is not None]

    def _understood(self, news: News) -> News | None:
        """What is about commits is about versions of all repositories, but for what main became."""
        requests = self._there[news.repository].requests if news.repository in self._there else None
        if requests is None:
            return None  # its repository isn't in the project any more
        return requests.understood(news) if isinstance(requests, _OfVersions) else news

    def patiently[T](self, call: Callable[[], T], stopped: threading.Event) -> T | None:
        """Again and again while the service can't be reached, or doesn't let the swarm in. None: it was stopped."""
        wait = self.pauses.first
        while not stopped.is_set():
            try:
                return call()
            except Unreachable, SignInRefused:
                stopped.wait(wait)
                wait = min(wait * 2, self.pauses.longest)
        return None

    def put_off(self, epic: int, now: datetime) -> None:
        """Its work in CI has ended, since the service can't be reached or doesn't let the swarm in. That's instead of
        `patiently`, because whoever waits there keeps CI's only worktree from all others. The pauses are the same."""
        before = self._put_off.get(epic)
        wait = self.pauses.first if before is None else min(before[0] * 2, self.pauses.longest)
        self._put_off[epic] = wait, now + timedelta(seconds=wait)

    def went_through(self, epic: int) -> None:
        """The service did what its work in CI needed, so the next pause is a short one again."""
        self._put_off.pop(epic, None)

    def not_before(self, epic: int) -> datetime | None:
        """When its work in CI can be tried again. None: at once."""
        there = self._put_off.get(epic)
        return None if there is None else there[1]

    def refused(self, epic: int, why: str, now: datetime) -> int:
        """The service doesn't merge it. Gives back how often in a row that was the reason. The epic is back in Release
        in no time when nothing has changed, so the pauses before the next try grow."""
        before = self._refused.get(epic)
        times = before[1] + 1 if before is not None and before[0] == why else 1
        wait = min(self.pauses.first * 2 ** (times - 1), self.pauses.longest)
        self._refused[epic] = why, times, now + timedelta(seconds=wait)
        return times

    def merge_not_before(self, epic: int) -> datetime | None:
        """When its merge can be tried again. None: at once."""
        there = self._refused.get(epic)
        return None if there is None else there[2]

    def is_new(self, trouble: str) -> bool:
        """Whether nobody has said it yet. The same is tried again and again, and it's only said once."""
        if trouble in self._said:
            return False
        self._said.add(trouble)
        return True

    def is_over(self, trouble: str) -> None:
        self._said.discard(trouble)

    def leave(self, epic: int, *, merged: bool) -> list[str]:
        """Nothing of a finished epic stays there. Again, it changes nothing. Gives back the repositories where its
        branch has commits of somebody else, so that it stays."""
        return [one.name for one in self._there.values() if not one.leave(epic, merged=merged)]

    def trouble(self) -> str | None:
        """Why no news comes, when it isn't an outage."""
        return next((trouble for one in self._there.values() if (trouble := one.trouble()) is not None), None)


class _OfVersions(MergeRequests):
    """The merge requests of one repository, for an epic whose commits are versions of all of them. What somebody else
    has pushed is no version, so that stays a commit. So does what main becomes, since it does so only there."""

    def __init__(self, there: MergeRequests, worktrees: Worktrees, repository: str):
        self._there = there
        self._worktrees = worktrees
        self._repository = repository

    def _commit(self, version: str) -> str:
        return self._worktrees.commit_in(version, self._repository)

    def _pushed(self, epic: int, version: str) -> str:
        """It's known by its commit there from now on."""
        commit = self._commit(version)
        self._worktrees.versions.keep_pushed(epic, commit, version)
        return commit

    def _version(self, epic: int, commit: str) -> str:
        return self._worktrees.versions.of_pushed(epic, commit) or commit

    @override
    def open(
        self, id: str, epic: int, title: str, text: str, commit: str, base: str, *, waits_for_approval: bool = False,
        anew: bool = False,
    ) -> str:  # fmt: skip
        given = (id, epic, title, text, self._pushed(epic, commit), self._commit(base))
        return self._there.open(*given, waits_for_approval=waits_for_approval, anew=anew)

    @override
    def listen(self, after: int) -> list[News]:
        return [self.understood(news) for news in self._there.listen(after)]

    def understood(self, news: News) -> News:
        match news.what:
            case Approvals(commit):
                return replace(news, what=replace(news.what, commit=self._version(news.epic, commit)))
            case Merged(_, _, str(head)):
                return replace(news, what=replace(news.what, head=self._version(news.epic, head)))
            case _:
                return news

    @override
    def reply(self, id: str, epic: int, to: int, text: str) -> None:
        self._there.reply(id, epic, to, text)

    @override
    def merge(self, id: str, epic: int, commit: str, base: str) -> MergedAs | Blocked:
        return self._there.merge(id, epic, self._commit(commit), self._commit(base))

    @override
    def merged(self, id: str, epic: int, commit: str) -> None:
        self._there.merged(id, epic, self._commit(commit))

    @override
    def landed(self, epic: int) -> MergedAs | None:
        return self._there.landed(epic)

    @override
    def approved(self, epic: int) -> Approvals | None:
        return self._there.approved(epic)

    @override
    def close(self, epic: int) -> None:
        self._there.close(epic)

    @override
    def renew_approvals(self, epic: int, why: str) -> None:
        self._there.renew_approvals(epic, why)

    @override
    def checks(self, commit: str) -> Checks:
        return self._there.checks(self._commit(commit))

    @override
    def log(self, commit: str) -> str:
        return self._there.log(self._commit(commit))

    @override
    def run_again(self, commit: str) -> None:
        self._there.run_again(self._commit(commit))

    @override
    def draft(self, id: str, task: int, title: str, commit: str) -> str:
        return self._there.draft(id, task, title, self._commit(commit))

    @override
    def end_draft(self, task: int) -> None:
        self._there.end_draft(task)

    @override
    def drafts(self) -> list[int]:
        return self._there.drafts()

    @override
    def pushed(self, ticket: int) -> str | None:
        return self._there.pushed(ticket)

    @override
    def accept(self, ticket: int, theirs: str) -> None:
        self._there.accept(ticket, theirs)

    @override
    def put_back(self, ticket: int, theirs: str, ours: str | None) -> bool:
        return self._there.put_back(ticket, theirs, ours)

    @override
    def needs(self) -> Needs:
        return self._there.needs()


class _OnGitHub(There):
    def __init__(
        self, there: OnGitHub, requests: Heard, worktrees: Worktrees, repository: Repository, prefix: str,
        reached: Callable[[str], None], clock: Callable[[], datetime],
    ):  # fmt: skip
        central = worktrees.each[repository.name].central
        self.remote = remote = Remote(central)
        self._heard = requests
        self._repository = there.repository

        def push(commit: str, branch: str, expected: str | None) -> None:
            if not remote.push(commit, branch, expected):
                raise SomebodyPushed(f"{branch} in {there.repository} has commits of somebody else")
            reached("pushed")

        self._github = GitHub(
            there.api(), requests, there.repository, repository.merge, push, clock,
            main=repository.branch, prefix=prefix, reached=reached, looks=there.pauses.looks,
        )  # fmt: skip
        super().__init__(repository.name, "GitHub", _for(self._github, worktrees, repository.name))

    @override
    def start(self) -> None:
        self._github.start()

    @override
    def stop(self) -> None:
        self._github.stop()

    @override
    def leave(self, epic: int, *, merged: bool) -> bool:
        if not merged:
            self._github.close(epic)
        request = self._heard.request(epic)
        if request is None:
            return True  # it was never there
        assert self.remote is not None
        at = self.remote.at(request.branch)
        return at is None or at in request.ours and self.remote.delete(request.branch, at)

    @override
    def trouble(self) -> str | None:
        there = self._github.trouble
        if there is None or isinstance(there.error, Unreachable | SignInRefused):
            return None
        kind = "" if isinstance(there.error, Refused) else f"swarm.cafe has a bug: {type(there.error).__name__}: "
        return f"{kind}{there.error}"

    @override
    def link(self, epic: int) -> str | None:
        request = self._heard.request(epic)
        return None if request is None or request.number is None else f"{self._repository}#{request.number}"


def _for(requests: MergeRequests, worktrees: Worktrees, repository: str) -> MergeRequests:
    return requests if len(worktrees.each) == 1 else _OfVersions(requests, worktrees, repository)


def service_for(
    settings: Settings,
    home: ProjectHome,
    worktrees: Worktrees,
    github: Mapping[str, OnGitHub],
    reached: Callable[[str], None],
    clock: Callable[[], datetime],
    pauses: Pauses | None = None,
) -> Service:
    """`github`: the way to each repository there, by its name. The worktrees have to be made with the same ones.
    `pauses`: when there is none."""
    first = settings.repository.name
    its = "GitHub" if first in github else host(worktrees.central.project)
    contact = next(iter(github.values())).contact if github else Contact(clock)
    found: list[There] = []
    heard_there = heard_in(home.github, first) if github else None
    kept_here = requests_in(home.merge_requests, first) if set(worktrees.each) - set(github) else None
    for name, one in worktrees.each.items():
        central = one.central
        called = "The settings repository"
        there = "GitHub" if name in github else called if name == GATES else host(central.project)
        where = None if there == its else there
        central.noted = lambda error, way=f"git {name}", where=where: contact.noted(way, error, where)
        if name in github:
            assert heard_there is not None
            github[name].contact, github[name].where = contact, where
            repository = next(one for one in settings.repositories if one.name == name)
            given = (worktrees, repository, settings.branch_prefix, reached, clock)
            found.append(_OnGitHub(github[name], Heard(heard_there, name), *given))
        else:
            assert kept_here is not None
            found.append(There(name, there, _for(StandIn(kept_here, name, central.land), worktrees, name)))
    news: dict[str, Callable[[int], list[News]]] = {}
    if heard_there is not None:
        news["github"] = partial(heard.news_of_all, heard_there)
    if kept_here is not None:
        news["merge_requests"] = partial(stand_in.news_of_all, kept_here)

    def close() -> None:
        for file in (heard_there, kept_here):
            if file is not None:
                file.close()

    pauses = next(iter(github.values())).pauses if github else pauses or Pauses()
    return Service(found, news, close, contact, pauses)
