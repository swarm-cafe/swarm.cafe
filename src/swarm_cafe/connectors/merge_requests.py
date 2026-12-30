"""What the swarm needs from a service with merge requests.

Every write carries an ID of ours: with the same one again, as after a crash, nothing happens twice.
Only `open` can come again with something new, and then that counts.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal, Protocol

NONE_COMES = timedelta(minutes=10)  # without any check, so there is no CI that would run


class Unreachable(Exception):
    """The service can't be reached now. It says nothing about the epic."""


class SignInRefused(Exception):
    """The sign-in doesn't work any more. Its text says which command fixes it, or `fix` has that or a link alone."""

    def __init__(self, text: str, fix: str | None = None, on_the_website: str | None = None):
        """`on_the_website`: only what is wrong, for whoever signs in there, when `text` names a command."""
        super().__init__(text)
        self.fix = fix
        self.on_the_website = text if on_the_website is None else on_the_website


class SignInsDamaged(SignInRefused):
    """The file with all of them is, so it says nothing about the one for this service."""


ACCOUNTS = "Settings, Accounts"  # where you sign in on the website
SIGN_IN_THERE = f"Sign in under {ACCOUNTS}"


def for_the_website(error: Exception) -> str:
    """What is wrong and what to do, for whoever reads it there and not at a terminal."""
    if not isinstance(error, SignInRefused) or error.on_the_website == str(error):
        return str(error)
    if isinstance(error, SignInsDamaged):  # which says it already
        return error.on_the_website
    return f"{error.on_the_website}. {SIGN_IN_THERE}"


class Refused(Exception):
    """The service has answered, and the answer is no. Its text is what it said."""


class NotYet(Refused):
    """The same will be possible soon, so it's worth another try."""


class SomebodyPushed(Exception):
    """The branch has commits of somebody else, so nothing was pushed over them. `listen` says whose they are."""


@dataclass(frozen=True)
class Comment:
    author: str
    text: str
    lines: str = ""  # the file and the lines it's about, such as `shop/cart.py:3-5`


@dataclass(frozen=True)
class ChangesRequested:
    """A review that requests changes, with what it says about single lines. Without any words, the text is empty."""

    author: str
    text: str


@dataclass(frozen=True)
class Withdrawn:
    """This author's review doesn't request changes any more: it was dismissed, or they have approved since."""

    author: str


@dataclass(frozen=True)
class Approvals:
    """Whether all approvals that are needed are there for this commit."""

    commit: str
    ok: bool
    needed: bool = True  # whether the service requires any


@dataclass(frozen=True)
class Merged:
    commit: str
    by: str | None = None  # None: the swarm
    head: str | None = field(default=None, compare=False)  # what the branch was then, when that's known


@dataclass(frozen=True)
class Interfered:
    """Somebody else changed the branch, or closed the merge request."""

    what: Literal["commits", "closed", "branch_deleted"]
    by: str
    commit: str | None  # what the branch is now, after commits
    commits: tuple[str, ...]  # their titles, the oldest first


@dataclass(frozen=True)
class News:
    number: int  # later news has a higher one
    epic: int  # or the task of a draft, which only has news about what somebody did to it
    what: Comment | ChangesRequested | Withdrawn | Approvals | Merged | Interfered
    repository: str = ""  # the name of the one it's in, in the project


@dataclass(frozen=True)
class MergedAs:
    commit: str  # what main is with it


@dataclass(frozen=True)
class Blocked:
    """It can't be merged as it is, and trying again doesn't change that."""

    why: str
    refused: bool = False  # by the service itself, which can go on doing so whatever the swarm does


@dataclass(frozen=True)
class Checks:
    """What the project's CI says about a commit. When main requires some checks, only those count."""

    commit: str
    # none: no check has appeared. running: also while a required one is missing. failed: one that counts has, and none
    # that counts is running. A required one can still be missing then, and one that doesn't count can still run
    state: Literal["none", "running", "passed", "failed"]
    failed: tuple[str, ...]  # their names
    since: datetime  # when a check came or changed last. Without any, since when the swarm waits for one
    looked: datetime | None = field(default=None, compare=False)  # when the service said so last. None: never
    required: tuple[str, ...] | None = None  # what main required then, so what `state` is about. None: nobody knows yet


@dataclass(frozen=True)
class Needs:
    """What main requires before something is merged into it."""

    approvals: int
    checks: tuple[str, ...]
    up_to_date: bool  # nothing is merged that wasn't tested with the latest main
    stale_dismissed: bool  # every push ends the approvals
    methods: frozenset[Literal["merge", "rebase", "squash"]]
    known: bool  # False: this account may not read all of it


class MergeRequests(Protocol):
    """Every method that reaches the service can raise `Unreachable`, `SignInRefused` and `Refused`."""

    def open(
        self, id: str, epic: int, title: str, text: str, commit: str, base: str, *, waits_for_approval: bool = False,
        anew: bool = False,
    ) -> str:  # fmt: skip
        """Gives back its number. An epic has one, so what is there already is updated to what is given now.

        Also with the same ID: after a fix in CI it comes again with the new commit. One that was closed is opened
        again. `waits_for_approval`: the epic isn't merged without one there, so `listen` also says when the service
        requires none. `anew`: it was merged, and the epic has changed again, so it gets another one. Raises
        `SomebodyPushed`."""
        ...

    def listen(self, after: int) -> list[News]:
        """What came after the news with this number, the oldest first."""
        ...

    def reply(self, id: str, epic: int, to: int, text: str) -> None:
        """Answers the comment with this number."""
        ...

    def merge(self, id: str, epic: int, commit: str, base: str) -> MergedAs | Blocked:
        """`commit` gets into main, but only while that's still at `base`. What was merged with this ID stays merged.

        What main becomes has the same content, and can be another commit."""
        ...

    def merged(self, id: str, epic: int, commit: str) -> None:
        """The swarm was killed during `merge`, and has found that main has this commit. For a service that doesn't see
        that itself."""
        ...

    def landed(self, epic: int) -> MergedAs | None:
        """Whether the service has merged what was opened last, for the time after a crash. With commits of somebody
        else in it, that's something else, and `listen` tells about it."""
        ...

    def approved(self, epic: int) -> Approvals | None:
        """What `listen` told last, when that is about what was opened last. The commit is always one of this
        repository. Never over the network."""
        ...

    def close(self, epic: int) -> None:
        """Without a merge. Again, it changes nothing."""
        ...

    def renew_approvals(self, epic: int, why: str) -> None:
        """Withdraws the approvals, and asks the same people again, also those who had requested changes.

        Where it may not withdraw them, it says so there, and only later ones count."""
        ...

    def checks(self, commit: str) -> Checks:
        """As heard last, never over the network."""
        ...

    def log(self, commit: str) -> str:
        """The ends of the failed jobs' logs."""
        ...

    def run_again(self, commit: str) -> None:
        """Only the failed jobs. Raises `NotYet` while others of the same run go on."""
        ...

    def draft(self, id: str, task: int, title: str, commit: str) -> str:
        """A merge request that is only for the project's CI, on a branch of its own. Gives back its number.

        A task has one, and it's updated like that of an epic. Its comments and approvals don't count."""
        ...

    def end_draft(self, task: int) -> None:
        """Closes it and removes its branch. Again, it changes nothing."""
        ...

    def drafts(self) -> list[int]:
        """The tasks whose draft hasn't ended yet, also from before a crash. Never over the network."""
        ...

    def pushed(self, ticket: int) -> str | None:
        """What the swarm has put on the branch of an epic or of a task's draft last, or has accepted there. None:
        nothing so far. Never over the network."""
        ...

    def accept(self, ticket: int, theirs: str) -> None:
        """This commit of somebody else is on the branch and may be: the ticket has it, or doesn't need it. So the next
        push goes over it, but not over anything newer."""
        ...

    def put_back(self, ticket: int, theirs: str, ours: str | None) -> bool:
        """The branch is at `ours` again instead of this commit of somebody else, and its merge request is open. Without
        `ours`, the next push does that. Again, it changes nothing.

        False: there is something newer of somebody else, so nothing has changed, and `listen` tells about it."""
        ...

    def needs(self) -> Needs: ...
