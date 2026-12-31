"""What you can do with your projects and accounts, on the website and with `swarmcafe login`.

Only the swarm changes its projects. So most of this checks what you want, and leaves it in a file as an order. The
swarm does it at once, or when it starts next, and says in `#help` what came of it when there is more to say.
"""

import re
import uuid
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from threading import Event
from typing import Literal

import yaml

from swarm_cafe import letters
from swarm_cafe.connectors.github_token import is_github, name_for
from swarm_cafe.connectors.merge_requests import Refused, SignInRefused, Unreachable, for_the_website
from swarm_cafe.home import Home, ProjectHome
from swarm_cafe.projects.accounts import Refusals
from swarm_cafe.projects.adding import (
    Asked,
    Branches,
    CanBeAdded,
    CanNot,
    Reach,
    branches_of,
    can_be_pushed,
    is_there,
    name_of,
    refused_at_once,
    try_out,
)
from swarm_cafe.projects.adding import Known as There
from swarm_cafe.projects.importing import names_for
from swarm_cafe.projects.looking import Looks
from swarm_cafe.projects.settings import repositories_of, repository_from, usual_tools, wrong_name
from swarm_cafe.projects.store import Known, ProjectState, Refusal, only_reading, projects
from swarm_cafe.providers import NoLogin, Provider
from swarm_cafe.repo.central import Central, github_repository
from swarm_cafe.repo.git import SAY_WHO, GitFailed, person_of_machine
from swarm_cafe.runner.commands import listed
from swarm_cafe.runner.containers import Containers
from swarm_cafe.runner.trial import trial
from swarm_cafe.settings import Repository
from swarm_cafe.store.versions import SHARED_CHAIN

CLOSED: tuple[ProjectState, ...] = ("importing", "import_failed", "archived", "deleting")  # no loop runs for these
# why a project is in its state while its remotes are asked whether it can come back. The next start asks them again
COMES_BACK = "You've unarchived it, and its remotes are asked whether they can be used"
_GOES = "You've asked to archive it"  # and the swarm hasn't done it yet


class RefusedAt(Refusal):
    """What you gave there is why."""

    def __init__(self, why: str, field: Literal["address", "name"]):
        super().__init__(why)
        self.field = field


type What = Literal["add", "add-repository", "adopt", "archive", "unarchive", "delete", "backup"]


@dataclass(frozen=True)
class RepositoryShown:
    name: str
    address: str
    adopted: bool


@dataclass(frozen=True)
class ProjectShown:
    name: str
    state: ProjectState | Literal["new"]  # new: only its settings are there, and the next start begins with it
    why: str | None  # it's in this state, when there is something to say about it
    repositories: tuple[RepositoryShown, ...]  # none, when its settings can't be read


# ---- what the swarm is asked to do ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Order:
    id: str
    what: What
    project: str = ""  # its name. Only a backup is about none
    repositories: tuple[Repository, ...] = ()  # that are added
    repository: str | None = None  # the one that is adopted. None: the only one
    typed: str = ""  # the name, to confirm that it's deleted
    address: str = ""  # of the backup

    def __str__(self) -> str:
        match self.what:
            case "add":
                return f"add {self.project}, with {listed([one.address for one in self.repositories])}"
            case "add-repository":
                return f"add {listed([one.address for one in self.repositories])} to {self.project}"
            case "adopt":
                return f"adopt {self.repository or 'the repository'} of {self.project}"
            case "backup":
                return f"back up the settings to {self.address}"
            case _:
                return f"{self.what} {self.project}"


def orders(home: Home) -> list[tuple[Order, Path]]:
    """What isn't done yet, the first one first, each with its file. Whoever has done one removes that."""
    found: list[tuple[Order, Path]] = []
    for letter in letters.read(home.orders):
        given = dict(letter.what)
        repositories = tuple(repository_from(one) for one in given.pop("repositories"))
        found.append((Order(letter.id, repositories=repositories, **given), letter.file))
    return found


# ---- the projects that are there ------------------------------------------------------------------------------------


class Register:
    """The projects, and what can be done with them now. The swarm and whoever leaves an order both ask it."""

    def __init__(
        self,
        home: Home,
        looks: Looks,
        saved: Callable[[], Mapping[str, Known]],
        coming: Callable[[], Sequence[Order]] = lambda: (),
    ):
        """`saved`: what the shared database has. `coming`: orders whose projects count as well."""
        self._home = home
        self._looks = looks
        self._saved = saved
        self._coming = coming

    def names(self) -> list[str]:
        return sorted({*self._saved(), *(there.name for there in self._home.projects())})

    def known(self, name: str) -> Known:
        """Raises `Refusal` when it isn't there, or not for long."""
        known = self._saved().get(name)
        if known is None:
            if name not in (names := self.names()):
                there = f"only {listed(names)}" if names else "and no other one either"
                raise Refusal(f"there is no project {name}, {there}")
            return Known(name, "ready", None, datetime.min)  # nobody has started it yet
        if known.state == "deleting":
            raise Refusal(f"{name} is being deleted")
        return known

    def will_be(self, name: str) -> Known:
        """As `known`, but once everything that still waits is done. The next order comes after that."""
        waits = self._waits(name)  # first, as the swarm saves what it has done before it removes the order
        if waits and waits[0].what == "add" and name not in self.names():
            its = Known(name, "importing", None, datetime.min)
        else:
            its = self.known(name)
        for one in waits:
            its = _after(its, one)
        if its.state == "deleting":
            raise Refusal(f"{name} is being deleted")
        return its

    def others(self, name: str) -> list[There]:
        """Whose repositories it may not have. Without a name, these are all."""
        found: list[There] = []
        new = [one for one in self._coming() if one.what == "add" and one.project != name]
        for other in self.names():
            settings, _ = self._looks.read(self._home.project(other), folders=True)
            if other != name and settings is not None:
                found.append(self._there(other, settings.repositories))
        return [*found, *(self._there(one.project, one.repositories) for one in new)]

    def _there(self, name: str, repositories: Sequence[Repository]) -> There:
        try:
            its = self.will_be(name)
        except Refusal:  # it was there a moment ago
            return There(name, False, _which(repositories), deleting=True)
        return There(name, its.state == "archived" and its.why != COMES_BACK, _which(repositories))

    def asked(self, name: str) -> list[Asked]:
        """Its repositories. Raises `Refusal`."""
        for one in self._waits(name):
            if one.what == "add":  # it has no settings yet
                return [Asked(its.address, its.branch) for its in one.repositories]
        there, wrong = self._looks.read(self._home.project(name), folders=True)
        if there is None:
            raise Refusal("\n".join(wrong))
        return [Asked(one.address, one.branch) for one in there.repositories]

    def shown(self, name: str, adopted: Sequence[str] | None = None) -> ProjectShown:
        """`adopted`: which of its repositories are, when somebody knows that already."""
        known = self._saved().get(name)
        its = _repositories(self._home.project(name), self._looks, adopted)
        return ProjectShown(name, *(("new", None) if known is None else (known.state, known.why)), its)

    # what can be done. Each raises `Refusal`

    def name_for(self, found: CanBeAdded, name: str | None) -> str:
        """How a new project with these repositories is called: like the first one, unless `name` says it."""
        if there := is_there([(one.address, one.branch) for one in found.repositories], self.others("")):
            raise RefusedAt(str(there), "address")
        taken = [*self.names(), *(one.project for one in self._new())]
        if name is None:
            return name_of(found.repositories[0].address, taken)
        if wrong := wrong_name(name):
            raise RefusedAt(wrong, "name")
        if name in taken:
            why = f"there is a project {name} already. Give it another name"
            if self._there(name, ()).deleting:
                why = f"{name} is being deleted. Give the new one another name, or add it once that is done"
            raise RefusedAt(why, "name")
        return name

    def can_be_extended(self, name: str) -> None:
        its = self.will_be(name)
        if its.why == COMES_BACK:
            raise Refusal(f"{name} is being unarchived. Add more once that is done")
        _has_to_be_imported(its, "Add more")
        waits = any(one.what == "add-repository" for one in self._waits(name))
        if waits or self._home.project(name).importing.wanted.exists():
            raise Refusal(f"other repositories are being added to {name}. Add more once that is done")

    def can_be_adopted(self, name: str, repository: str | None) -> None:
        """One that comes back can be: the swarm waits until it runs."""
        its = self.will_be(name)
        if its.why != COMES_BACK:
            _has_to_be_imported(its, "Adopt it")
        shown = self.shown(name).repositories
        names = [one.name for one in shown]
        if repository is None and len(names) > 1:
            raise Refusal(f"{name} has several repositories. Say which one: {listed(names)}")
        if repository is not None and names and repository not in names:
            if repository in self._being_added(name, names):
                raise Refusal(f"{repository} is still being added to {name}. Adopt it once that is done")
            raise Refusal(f"there is no repository {repository} in {name}, only {listed(names)}")
        for one in shown:
            if one.adopted and repository in (None, one.name):
                raise Refusal(f"{one.name} is adopted already")

    def _being_added(self, name: str, there: Sequence[str]) -> list[str]:
        """How the repositories are called that come into a project with these."""
        for one in self._waits(name):
            if one.what == "add-repository":
                return list(names_for([Asked(its.address, its.branch) for its in one.repositories], there))
        try:
            wanted = self._home.project(name).importing.wanted.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        return [one["name"] for one in yaml.safe_load(wanted)]

    def new_in(self, name: str, found: CanBeAdded) -> list[Repository]:
        """These repositories, as they are called in a project that is there."""
        self.can_be_extended(name)
        there, wrong = self._looks.read(self._home.project(name), folders=True)
        if there is None:
            raise Refusal("\n".join(wrong))
        if there.author is None:
            check_that_git_knows_you()
        asked = [Asked(one.address, one.branch) for one in found.repositories]
        names = names_for(asked, [one.name for one in there.repositories])
        new = [replace(one, name=its) for one, its in zip(found.repositories, names, strict=True)]
        for one in new:
            if is_there([(one.address, one.branch)], [There(name, False, _which([it])) for it in there.repositories]):
                raise Refusal(f"{one.address} with the branch {one.branch} is in {name} already")
        if same := is_there([(one.address, one.branch) for one in [*there.repositories, *new]], self.others(name)):
            raise Refusal(str(same))
        return new

    def can_come_back(self, name: str) -> CanNot | None:
        """What can be said without asking its remotes."""
        if self.will_be(name).state != "archived":
            raise Refusal(f"{name} isn't archived")
        return refused_at_once(self.asked(name), self.others(name))

    def can_be_deleted(self, name: str, typed: str) -> None:
        """`typed`: its name, as you typed it."""
        if self.will_be(name).state != "archived":
            raise Refusal(f"Only an archived project can be deleted. Archive {name} first")
        if typed != name:
            raise Refusal(f"Deleting {name} can't be undone. Type its name, {name}, to confirm it")

    def _new(self) -> list[Order]:
        return [one for one in self._coming() if one.what == "add"]

    def _waits(self, name: str) -> list[Order]:
        return [one for one in self._coming() if one.project == name]


def _after(its: Known, order: Order) -> Known:
    """What a project is once the swarm has done this. What it will refuse changes nothing."""
    match order.what:
        case "archive" if its.state != "archived" or its.why == COMES_BACK:
            return replace(its, state="archived", why=_GOES)
        case "unarchive" if its.state == "archived":
            return replace(its, why=COMES_BACK)
        case "adopt" if its.why == COMES_BACK:  # which waits until it runs
            return replace(its, state="ready", why=None)
        case "delete" if its.state == "archived":
            return replace(its, state="deleting", why=None)
        case _:
            return its


def _has_to_be_imported(its: Known, what: str) -> None:
    """`what`: you can do once it is. Raises `Refusal`."""
    if its.state in CLOSED:
        how = {"archived": "archived. Unarchive it first", "import_failed": "not imported yet"}
        raise Refusal(f"{its.name} is {how.get(its.state, f'still being imported. {what} once that is done')}")


def check_that_git_knows_you() -> None:
    """Whoever is asked has no `author` in the settings. Raises `Refusal`."""
    if person_of_machine() is None:
        why = "all commits are in your name, and Git doesn't know your name and address on this machine"
        raise Refusal(f"{why}. {SAY_WHO}, and then add it again")


def _which(repositories: Sequence[Repository]) -> frozenset[tuple[str, str]]:
    return frozenset((one.address, one.branch) for one in repositories)


def _repositories(project: ProjectHome, looks: Looks, adopted: Sequence[str] | None) -> tuple[RepositoryShown, ...]:
    settings, _ = looks.read(project, folders=True)
    if settings is None:
        return ()
    if adopted is None:
        adopted = adopted_of(project, settings.repositories)
    return tuple(RepositoryShown(one.name, one.address, one.name in adopted) for one in settings.repositories)


def adopted_of(project: ProjectHome, repositories: Sequence[Repository]) -> list[str]:
    """Which of all its repositories are, as main was fetched last. In any thread."""
    found: list[str] = []
    for at, one in enumerate(repositories):
        copy = Central(project.repository(one.name) if at else project.repo, one.address, one.branch, "")
        if copy.git.repo.exists() and copy.commit(copy.main) is not None and copy.is_adopted(copy.main):
            found.append(one.name)
    return found


def adopted_since(names: Collection[str], used: Sequence[Repository], now: Sequence[Repository]) -> set[str]:
    """Which are, also when they've got another name in the settings since the swarm started. `names`: of those that
    were then. `used`: all that it had then."""
    known = _which([one for one in used if one.name in names])
    return {*names, *(one.name for one in now if (one.address, one.branch) in known)}


# ---- what you can do ------------------------------------------------------------------------------------------------


class Yours:
    """Everything here works while the swarm runs and while it doesn't, and raises `Refusal`."""

    def __init__(self, home: Home, looks: Looks, stop: Event | None = None, left: Callable[[], None] = lambda: None):
        """`stop`: ends what waits for a remote. `left`: is called after each order."""
        self._home = home
        self._left = left
        self._looks = looks if stop is None else looks.until(stop)
        self._register = Register(home, looks, self.saved, lambda: [one for one, _ in orders(home)])

    def saved(self) -> dict[str, Known]:
        """What the swarm knows of each project. Nothing before its first start."""
        home = self._home
        with only_reading(home.shared_database, home.copies, home, SHARED_CHAIN) as con:
            return {} if con is None else projects(con)

    def branches(self, address: str) -> Branches:
        """From which you choose when you add this repository. Nothing is asked of the swarm."""
        found = branches_of(address, self._looks.reach())
        if isinstance(found, CanNot):
            raise RefusedAt(found.said, "address")
        return found

    def add(self, asked: Sequence[Asked], name: str | None) -> tuple[str, CanBeAdded]:
        """How the new project is called, and what was found about its repositories."""
        found = self._tried(asked, self._register.others(""))
        its = self._register.name_for(found, name)
        check_that_git_knows_you()
        self._leave("add", its, repositories=found.repositories)
        return its, found

    def add_repository(self, project: str, asked: Sequence[Asked]) -> tuple[tuple[str, ...], CanBeAdded]:
        """How they're called in the project, and what was found about them."""
        self._register.can_be_extended(project)
        found = self._tried(asked, ())
        new = self._register.new_in(project, found)
        self._leave("add-repository", project, repositories=found.repositories)
        return tuple(one.name for one in new), found

    def adopt(self, project: str, repository: str | None) -> None:
        """`repository`: None for the only one. The swarm says in `#help` which epic that is."""
        self._register.can_be_adopted(project, repository)
        self._leave("adopt", project, repository=repository)

    def archive(self, project: str) -> None:
        """The last thing that you say counts, so also one that is being unarchived."""
        its = self._register.will_be(project)
        if its.state == "archived" and its.why != COMES_BACK:
            raise Refusal(f"{project} is {'being archived' if its.why == _GOES else 'archived'} already")
        self._leave("archive", project)

    def unarchive(self, project: str) -> None:
        """Its remotes are asked by the swarm. When they can't be used, it stays archived, and `#help` says why."""
        if wrong := self._register.can_come_back(project):
            raise Refusal(str(wrong))
        if self._register.will_be(project).why == COMES_BACK:
            raise Refusal(f"{project} is being unarchived already")
        self._leave("unarchive", project)

    def delete(self, project: str, typed: str) -> None:
        """For good. `typed`: its name, as you typed it."""
        self._register.can_be_deleted(project, typed)
        self._leave("delete", project, typed=typed)

    def back_up(self, address: str) -> None:
        """Every change of the settings is pushed there from now on."""
        try:
            if wrong := can_be_pushed(address, self._looks.reach()):
                raise Refusal(str(wrong))
        except (Unreachable, SignInRefused, Refused, GitFailed) as error:
            raise Refusal(f"{address}: {for_the_website(error)}") from None
        self._leave("backup", address=address)

    def _tried(self, asked: Sequence[Asked], known: Sequence[There]) -> CanBeAdded:
        reach: Reach = self._looks.reach()
        found = try_out(asked, known, reach)
        if isinstance(found, CanNot):
            raise RefusedAt(str(found), "address")
        return found

    def _leave(
        self,
        what: What,
        project: str = "",
        *,
        repositories: Sequence[Repository] = (),
        repository: str | None = None,
        typed: str = "",
        address: str = "",
    ) -> None:
        order = Order(uuid.uuid4().hex, what, project, tuple(repositories), repository, typed, address)
        given = {**asdict(order), "repositories": repositories_of(repositories)}
        del given["id"]
        letters.put(self._home.orders, given, order.id)
        self._left()


def cannot_be_done(what: str) -> str:
    """How `#help` begins to say that an order was refused. `what`: the order, or how it begins."""
    return f"You asked to {what}"


def says_adopted(epic: int, project: str) -> str:
    return f"That is epic {epic} of {project}. It's Ready already, and goes through every step."


# ---- the accounts ---------------------------------------------------------------------------------------------------

_GITHUB = "https://github.com"
LIKE_THIS = f"Give it as owner/name, or its address, such as {_GITHUB}/<owner>/<name>"


def on_github(given: str) -> str | None:
    """`owner/name` of a repository, from that or from its address. None: it's something else."""
    return github_repository(given) or github_repository(f"{_GITHUB}/{given}")


def first_on_github(home: Home, looks: Looks) -> str | None:
    """Of the projects that are there. Whatever is wrong with their settings is for `check`."""
    for project in home.projects():
        settings, _ = looks.read(project)
        for one in () if settings is None else settings.repositories:
            if repository := github_repository(one.address):
                return repository
    return None


@dataclass(frozen=True)
class AccountShown:
    """No sign-in is in it."""

    name: str
    connected: bool
    trouble: str | None = None  # why it can't be used now


def accounts(home: Home, providers: Mapping[str, Provider], refused: Refusals) -> list[AccountShown]:
    """Those of all providers, and those of GitHub that are there. Raises `Damaged`."""
    there = home.sign_ins()
    found = [AccountShown(name, name in there, refused.providers.get(name)) for name in providers]
    return [*found, *(AccountShown(name, True) for name in there if is_github(name))]


def sign_in(
    home: Home,
    provider: Provider,
    containers: Containers,
    looks: Looks,
    say: Callable[[str], None],
    clock: Callable[[], datetime],
    ready: Callable[[], None],
    how: Callable[[], str],
    again: str,
    stop: Event | None = None,
) -> str | None:
    """Tries it with a small request before it's saved, and then it counts at once. Gives back why the account takes no
    work for now, if it doesn't.

    `ready`: what `how` needs, before anything that takes long. `how`: gets the sign-in, such as `Provider.login`, which
    needs no terminal: it shows a link and takes the code. `again`: what you do when it's refused. Once
    `stop` is set, nothing is saved. Raises `Refusal`, and `Damaged` before anything is asked."""
    tools = usual_tools()
    if problems := containers.problems():
        raise Refusal("\n".join(problems))
    home.sign_in(provider.name)
    try:
        ready()
        if problems := looks.build(containers, tools):  # before you sign in, so a failure doesn't cost you that
            raise Refusal("\n".join(problems))
        secret = how()
    except NoLogin as refused:
        raise Refusal(str(refused)) from None
    say(f"Trying it with a short request to {provider.cheapest.name}.")
    trouble = trial(provider, secret, home.trials, tools, containers, clock, stop)
    if stop is not None and stop.is_set():
        raise Refusal("it was cancelled, so it isn't saved")
    if trouble is not None and trouble.kind == "sign_in":
        raise Refusal(f"{provider.name} refused this sign-in, so it isn't saved: {trouble.text}\n{again}")
    if trouble is not None and trouble.kind == "passing":
        raise Refusal(f"the sign-in couldn't be tried, so it isn't saved: {trouble.text}\nTry it again later")
    home.save_sign_in(provider.name, secret)
    return None if trouble is None else trouble.text  # a used-up limit belongs to somebody, so the sign-in is right


def sign_out(home: Home, name: str, owner: str | None = None) -> list[str]:
    """Removes an account. For GitHub all of them, or only the app for what this owner has. Nobody starts to work with
    it any more. Gives back what was removed. Raises `Refusal` when there is none."""
    there = home.sign_ins()
    if owner is not None:
        gone = [one for one in there if one == name_for(owner)]
    elif is_github(name):
        gone = [one for one in there if is_github(one)]
    else:
        gone = [one for one in there if one == name]
    if not gone:
        others = f"only {listed(sorted(there))}" if there else "and no other one either"
        whose = name if owner is None else f"what {re.sub(r'[^\w.-]', '', owner)} has on GitHub"
        raise Refusal(f"no account is connected for {whose}, {others}")
    home.remove_sign_ins(gone)
    return gone


def disconnect(home: Home, name: str) -> None:
    """Removes only the sign-in with this very name, such as that of one app of GitHub. Raises `Refusal`."""
    if name not in home.sign_ins():
        raise Refusal("this account isn't connected any more")
    home.remove_sign_ins([name])
