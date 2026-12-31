"""Looks at whether everything is ready that a swarm and each of its projects need, before any work starts."""

import copy
import tempfile
import threading
from collections.abc import Callable, Collection, Generator, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from itertools import count
from pathlib import Path

from swarm_cafe.connectors.github_api import ADDRESS
from swarm_cafe.connectors.github_token import LacksRights, is_github
from swarm_cafe.connectors.merge_requests import Needs, Refused, SignInRefused, SignInsDamaged, Unreachable
from swarm_cafe.home import Damaged, Home, ProjectHome
from swarm_cafe.projects.adding import Asked, CannotBe, Network, Reach, look_at
from swarm_cafe.projects.settings import settings_of, shared_of
from swarm_cafe.projects.takeover import OLD
from swarm_cafe.providers import Provider
from swarm_cafe.repo.central import ADOPTED, github_repository, host
from swarm_cafe.repo.git import SAY_WHO, GitFailed, person_of_machine
from swarm_cafe.repo.worktrees import Worktrees, worktrees_of
from swarm_cafe.runner.commands import NAMES
from swarm_cafe.runner.containers import BuildFailed, Containers, ContainersFailed
from swarm_cafe.runner.gates import VERIFY, GatesThere, gates_in
from swarm_cafe.runner.service import OnGitHub
from swarm_cafe.settings import Repository, Settings, Tools, Wrong
from swarm_cafe.workflow.types import GATES

GITHUB = "GitHub"


@dataclass(frozen=True)
class Look:
    """At one of the things that a swarm needs."""

    about: str
    problems: list[str]
    ready: str = ""  # more about it when there is no problem
    hints: tuple[str, ...] = ()  # what would be better. It's ready all the same
    can_wait: bool = False  # a project starts all the same, and only waits where it needs this
    trouble: Unreachable | SignInRefused | None = None  # with a service. When it's away, that is no problem here
    where: str = ""  # how that service is called
    noticed: bool = True  # a project that runs hears of the trouble too, and waits. So one that has its code can start
    for_all: bool = False  # the swarm tells it once for all projects, and they start all the same
    outside: bool = False  # it can pass by itself, or with a change outside of the project's settings


def service_of(address: str) -> str:
    """How the service with this repository is called."""
    return GITHUB if github_repository(address) is not None else host(address)


def _wrong_way_to_merge(needs: Needs, settings: Settings, repository: str) -> str | None:
    """An epic is one commit, so a squash gives the same as a rebase."""
    if settings.repository.merge == "commit" and "merge" not in needs.methods:
        how = "Set it to rebase, or allow merge commits"
    elif settings.repository.merge == "rebase" and not needs.methods & {"rebase", "squash"}:
        how = "Set it to commit, or allow rebase merging"
    else:
        return None
    there = f"in https://github.com/{repository}/settings and in the rules of {settings.repository.branch}"
    return f"merge: {settings.repository.merge} is something that {repository} doesn't allow. {how} {there}"


def _verify_runs_nowhere(needs: Needs, settings: Settings, repository: str) -> str | None:
    """Without a required check, an epic can be merged although nothing ran in the project's CI."""
    if settings.gates[VERIFY].where != "project" or needs.checks:
        return None
    main = settings.repository.branch
    why = f"as far as this sign-in can see, {main} requires no checks, so nothing would guarantee that it ran at all"
    how = (
        f'Choose "Require status checks to pass" at https://github.com/{repository}/settings/rules, and add the '
        "checks, or set it to machine"
    )
    return f"where: verify can't run only in the project's CI: {why}. {how}"


def _wrong_approval(needs: Needs, settings: Settings, repository: str) -> str | None:
    """An epic needs one kind of approval at most, and what GitHub requires is always one. When this sign-in can't see
    all that is required, `_better_on_github` says what to look for."""
    main, where = settings.repository.branch, f"https://github.com/{repository}/settings/rules"
    if settings.approval == "owner" and needs.approvals:
        why = f"{main} requires approvals on GitHub, so every merge would need yours too"
        how = f"Set it to merge_request, or turn off the required approvals of {main} at {where}"
        return f"approval: owner doesn't fit. {why}. {how}"
    if settings.approval == "merge_request" and not needs.approvals and needs.known:
        why = f"as far as this sign-in can see, {main} requires no approvals, so nobody would be asked for one"
        how = f'Choose "Require a pull request before merging" with at least one approval at {where}'
        return f"approval: merge_request can't work: {why}. {how}, or set it to none or owner"
    return None


def _better_on_github(needs: Needs, settings: Settings, repository: str) -> tuple[str, ...]:
    """Each with what to do, unless it's only to be known."""
    main, where = settings.repository.branch, f"https://github.com/{repository}/settings/rules"
    if not needs.known:
        who = "Somebody who manages the repository can look"
        approvals = ""
        if settings.approval == "merge_request" and not needs.approvals:
            approvals = ". It also has to require at least one approval, since `approval` is merge_request"
        return (
            f"merging on GitHub: this sign-in can't see all that {main} requires. {who} at {where}: {main} should "
            f"require the project's checks, and that a branch is up to date before it's merged{approvals}",
        )
    hints: list[str] = []
    if not needs.up_to_date:
        why = "Otherwise something can come into it in the same moment, and nobody has tested both together"
        how = f'Choose "Require branches to be up to date before merging" at {where}'
        hints.append(f"merging on GitHub: {main} should only take what was tested with the latest {main}. {why}. {how}")
    if not needs.checks:
        why = "Otherwise a pull request can be merged although they fail, and your machine may be all that tests"
        how = f'Choose "Require status checks to pass" at {where}, and add the checks'
        hints.append(f"merging on GitHub: {main} should require the checks of the project's CI. {why}. {how}")
    if needs.approvals and settings.approval == "none":
        why = f"{main} requires approvals, so every epic waits for them all the same, although `approval` is none"
        hints.append(f"merging on GitHub: {why}. Set it to merge_request, and the settings say so too")
    if needs.approvals and needs.stale_dismissed:
        why = "So when an epic has to go through CI again, it has to be approved again"
        how = f'If you don\'t want that, turn off "Dismiss stale pull request approvals" at {where}'
        hints.append(f"merging on GitHub: every push ends the approvals. {why}. {how}")
    return tuple(hints)


SUITE = "whole suite"  # what the look at it is about


class Looks:
    def __init__(
        self,
        home: Home,
        providers: Mapping[str, Provider],
        clock: Callable[[], datetime],
        say: Callable[[str], None],
        github: str = ADDRESS,
        only_coders: bool = False,
    ):
        """`only_coders`: nobody else is asked for, and no command for the whole suite."""
        self._home = home
        self._providers = providers
        self._clock = clock
        self._say = say
        self._github = github
        self._only_coders = only_coders
        self._stop: threading.Event | None = None

    def until(self, stop: threading.Event) -> Looks:
        """The same ones, but once this is set, nothing waits for a remote any more. What they gave ends then too."""
        those = copy.copy(self)
        those._stop = stop
        return those

    def shared(self, containers: Containers) -> Generator[Look]:
        """What all projects need."""
        yield Look("settings", self.read(None)[1], str(self._home.settings))
        yield Look("Docker", containers.problems())

    def project(self, project: ProjectHome, containers: Containers) -> Generator[Look]:
        """Everything that has to be ready before its work can start. What depends on something wrong is left out.

        When there are no problems, `containers` has its image.
        """
        settings, wrong = self.read(project)
        if settings is None:
            yield Look("settings", wrong)
            return
        for one in settings.repositories:
            ready = f"{project.name}, {one.address}"
            if github_repository(one.address) is None and not self._only_coders:  # those push nothing
                yield self._remote_look(one, ready)
            else:
                yield Look("project", [], ready)
        if problems := self._nobody_to_commit(project, settings):
            yield Look("author", problems, outside=True)
        gates, problems = self._gates_now(project, settings)
        if problems:
            yield Look("gates", problems, outside=True)  # they can be in the project itself
        if not self._only_coders:
            yield Look("employees", self._missing_roles(project, settings))
            if gates is not None:
                suite = [] if gates.verify is not None else self._missing_suite(project, settings)
                yield Look(SUITE, suite, gates.verify or "")
            elif not problems:
                yield Look(SUITE, [], "but it couldn't be looked at now")
        used = {employee.model.provider for employee in settings.employees}
        for provider in sorted(used if self._only_coders else used | {settings.transitions.provider}):
            about = f"sign-in for {provider}"
            try:
                there, wrong = self._home.sign_in(provider) is not None, list[str]()
            except Damaged as damaged:
                there, wrong = True, [f"{about}: {damaged}"]
            if there:  # trying it again would cost a request each time
                yield Look(about, wrong, "it worked when it was saved", outside=True, for_all=True)
            else:
                how = f"Run `swarmcafe login {provider}{self._home.option}`"
                yield Look(about, [f"{about}: there is none. {how}"], can_wait=True)
        reached = any(github_repository(one.address) is None for one in settings.repositories)
        for one in settings.repositories:
            if repository := github_repository(one.address):
                there = self.on_github(repository)
                sign_in = self._github_look(there)
                yield sign_in
                if not sign_in.problems:
                    reached = True
                    yield self._merging_look(there, settings, one)
        if reached and (problems := self._missing_lfs(project, settings)):
            yield Look("Git LFS", problems, outside=True)
        if not containers.problems():
            how = f"Correct `tools` in {project.settings / 'gates' / 'gates.yaml'}. "
            problems = self.build(containers, settings.tools, how)
            stopped = self._stop is not None and self._stop.is_set()  # then nobody waits for another image
            if not problems and not stopped and gates is not None and gates.tools != settings.tools:
                how = f"Correct `tools` in the {ADOPTED} of the project. "
                problems = self.build(containers, gates.tools, how)
            yield Look("tools", problems, outside=True)  # it also needs the network

    def on_github(self, repository: str) -> OnGitHub:
        return OnGitHub(self._home, repository, self._clock, address=self._github)

    def reach(self) -> Reach:
        """How a remote is asked whether it can be used."""
        return Network(self._home, self._clock, self._github, stop=self._stop)

    def _github_look(self, there: OnGitHub) -> Look:
        about = "sign-in for github"
        try:
            if not any(is_github(name) for name in self._home.sign_ins()):
                how = f"Run `swarmcafe login github{self._home.option}`"
                wrong = "there is no sign-in for GitHub"
                none = SignInRefused(f"{wrong}. {how}", on_the_website=wrong)
                return Look(about, [f"{about}: there is none. {how}"], trouble=none, where=GITHUB)
            there.tokens.try_it(there.repository)
            return Look(about, [], "it works")
        except Damaged as damaged:
            trouble = SignInsDamaged(str(damaged), on_the_website=damaged.on_the_website)
            return Look(about, [f"{about}: {damaged}"], trouble=trouble, where=GITHUB)
        except LacksRights as lacks:  # nobody would notice before something is pushed
            if not lacks.everywhere:
                return Look(about, [f"{about}: {lacks}"], outside=True)
            return Look(about, [f"{about}: {lacks}"], trouble=lacks, where=GITHUB, noticed=False)
        except SignInRefused as refused:
            return Look(about, [f"{about}: {refused}"], trouble=refused, where=GITHUB)
        except Unreachable as away:
            return Look(about, [], f"but it couldn't be tried now: {away}", trouble=away, where=GITHUB)

    def _merging_look(self, there: OnGitHub, settings: Settings, one: Repository) -> Look:
        """Whether GitHub would merge an epic, and what the project should better require there."""
        about, main, repository = "merging on GitHub", one.branch, there.repository
        try:
            api = there.api()
            if api.branch(main) is None:
                how = "Set it to one that exists"
                return Look(about, [f"branch: there is no branch {main} in {repository}. {how}"], outside=True)
            needs = api.needs(main)
        except Unreachable as away:
            return Look(about, [], f"but it couldn't be tried now: {away}", trouble=away, where=GITHUB)
        except SignInRefused as refused:
            return Look(about, [f"{about}: {refused}"], trouble=refused, where=GITHUB)
        except Refused as refused:
            return Look(about, [f"{about}: {refused}"], outside=True)
        looks = [_wrong_way_to_merge, _wrong_approval]
        if one == settings.repository:  # its CI is the one that runs the suite
            looks.insert(1, _verify_runs_nowhere)
        settings = replace(settings, repositories=(one,))
        all_of_it = [wrong(needs, settings, repository) for wrong in looks]
        if problems := [one for one in all_of_it if one is not None]:
            return Look(about, problems, outside=True)
        return Look(about, [], hints=_better_on_github(needs, settings, repository))

    def _missing_lfs(self, project: ProjectHome, settings: Settings) -> list[str]:
        """Nothing is said about it when all is well, since most projects don't need it."""
        try:
            return self.worktrees(project, settings).lfs_problems()
        except Unreachable, SignInRefused, GitFailed:
            return []  # the other looks say what is wrong, or `serve` does when it fetches main

    def _nobody_to_commit(self, project: ProjectHome, settings: Settings) -> list[str]:
        if settings.author is not None or person_of_machine() is not None:
            return []
        how = f"{SAY_WHO}, or give them as `author` in {project.settings / 'project.yaml'}"
        return [f"author: all commits are in your name, and Git doesn't know it on this machine. {how}"]

    def _gates_now(self, project: ProjectHome, settings: Settings) -> tuple[GatesThere | None, list[str]]:
        """As main and the settings have them now, and what is wrong with them. None: they can't be looked at, and other
        looks say why."""
        repositories = [one.name for one in settings.repositories]
        with tempfile.TemporaryDirectory(prefix="swarm-cafe-") as folder:
            try:
                each = self.worktrees(project, settings).each
                there = {name: each[name].central.newest_only(Path(folder) / name) for name in repositories}
            except Unreachable, SignInRefused, GitFailed:
                return None, []

            def text(repository: str, name: str) -> str | None:
                if repository != GATES:
                    return there[repository].text(there[repository].main, name)
                file = project.settings / GATES / name
                return file.read_text(errors="replace") if file.exists() else None

            try:
                gates = gates_in(text, [*repositories, *([GATES] if GATES in each else [])], settings, project)
                adopted = [name for name, one in there.items() if one.is_adopted(one.main)]
                return gates, self.wrongly_protected(project, adopted)
            except Wrong as wrong:
                return None, [f"gates: {problem}. Correct it there" for problem in wrong.problems]

    def _remote_look(self, one: Repository, ready: str) -> Look:
        """What would keep it from being added."""
        about, where = "project", service_of(one.address)
        try:
            look_at(Asked(one.address, one.branch), self.reach())
        except Unreachable as away:
            return Look(about, [], f"{ready}, but it couldn't be tried now: {away}", trouble=away, where=where)
        except SignInRefused as refused:
            return Look(about, [f"{about}: {refused}"], trouble=refused, where=where)
        except (CannotBe, GitFailed) as wrong:
            return Look(about, [f"{about}: {wrong}"], outside=True)
        return Look(about, [], ready)

    def has_code(self, project: ProjectHome) -> bool:
        """Whether its repositories were all fetched once, so that it can start without their services."""
        settings, _ = self.read(project)
        if settings is None:
            return False
        each = [one.central for name, one in self.worktrees(project, settings).each.items() if name != GATES]
        return all(one.git.repo.exists() and one.commit(one.main) is not None for one in each)

    def _missing_roles(self, project: ProjectHome, settings: Settings) -> list[str]:
        """The lines to add are right as they are: with a model that these settings have already."""
        if not (roles := settings.missing_roles()):
            return []
        model = settings.employees[0].model if settings.employees else settings.transitions
        taken = {employee.name for employee in settings.employees}
        lines: list[str] = []
        for role in roles:
            others = (f"{NAMES[role]} {number}" for number in count(2))
            name = NAMES[role] if NAMES[role] not in taken else next(name for name in others if name not in taken)
            lines += [
                f"  - name: {name}",
                f"    role: {role}",
                f"    provider: {model.provider}",
                f"    model: {model.name}{f' {model.effort}' if model.effort else ''}",
            ]
        wrong = f"employees: nobody is {', '.join(roles)}, and without them no epic gets to its end"
        how = f"Add these lines to `employees` in {project.settings / 'project.yaml'}, with any names and models:"
        return ["\n".join([f"{wrong}. {how}", *lines])]

    def _missing_suite(self, project: ProjectHome, settings: Settings) -> list[str]:
        wrong = "verify: there is no command for it, and without one no epic can be tested and merged"
        how = (
            f"Write the one that runs the project's whole suite into {project.settings / 'gates' / 'verify'}, such as:"
        )
        runs = " && ".join(f"(cd {one.name} && just verify)" for one in settings.repositories)
        return [f"{wrong}. {how}\n  {runs}"]

    def read(self, project: ProjectHome | None, *, folders: bool = False) -> tuple[Settings | None, list[str]]:
        """The settings, or what's wrong with them. Without a project, it's only about what all of them share.

        `folders`: also those of a project that is still in one, which can only be read."""
        try:
            if project is None:
                shared_of(self._home, self._providers)
                return None, []
            return settings_of(project, self._providers, folders=folders), []
        except Wrong as wrong:
            return None, [f"settings: {problem}. Correct it in {self._home.settings}" for problem in wrong.problems]

    def wrongly_protected(self, project: ProjectHome, adopted: Collection[str]) -> list[str]:
        """Protected files of a repository that isn't among these. A project from before there were imports has all its
        gates in its settings and may protect its files as before."""
        if (project.settings / OLD).exists():
            return []
        try:
            settings_of(project, self._providers, folders=True, adopted=adopted)
        except Wrong as wrong:
            return [f"settings: {problem}. Correct it in {self._home.settings}" for problem in wrong.problems]
        return []

    def worktrees(
        self, project: ProjectHome, settings: Settings, github: Mapping[str, OnGitHub] | None = None
    ) -> Worktrees:
        """`github`: the ways to its repositories there, when somebody has them already."""
        there = self.each_on_github(settings) if github is None else github
        return worktrees_of(project, settings, {name: one.access for name, one in there.items()}, self._stop)

    def each_on_github(self, settings: Settings) -> dict[str, OnGitHub]:
        """The way to each repository there, by its name in the project."""
        return {
            one.name: self.on_github(repository)
            for one in settings.repositories
            if (repository := github_repository(one.address)) is not None
        }

    def build(self, containers: Containers, tools: Tools, how: str = "") -> list[str]:
        """The problems with it. `how`: what to do about them."""
        self._say("Getting the image with the tools ready. The first time, that takes a few minutes.")
        try:
            containers.build(tools)
        except (BuildFailed, ContainersFailed) as failed:
            return [f"tools: the image can't be built. {how}The end of what Docker said:\n{failed}"]
        return []
