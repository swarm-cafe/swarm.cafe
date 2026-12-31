"""What the settings of a swarm and of its projects mean, and how a value in them is read.

The files are read in projects/settings.py, once at the start.
"""

import posixpath
import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import timedelta
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Literal, cast
from urllib.parse import urlsplit

import yaml

from swarm_cafe.chat.team import (
    GENERAL,
    HELP,
    HUMAN,
    INSTRUCTIONS,
    MANAGER,
    NOBODY,
    Team,
    can_be_tagged,
    tag_of,
)
from swarm_cafe.repo.central import github_repository, is_address
from swarm_cafe.repo.git import Person
from swarm_cafe.workflow.order import wrong_needs
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, ENGINEERING_MANAGER, GATES, PRODUCT_MANAGER, QA_LEAD

if TYPE_CHECKING:
    from swarm_cafe.home import ProjectHome
    from swarm_cafe.providers import Provider

SHARED = """\
limits:                          # for all projects together
  coders: 2                      # at once
  coder_minutes: 60
  answer_minutes: 15             # answers and reviews
  plan_minutes: 30               # plans, and starting an epic
  ci_minutes: 180                # what the CI agent does for an epic
  thread_messages: 50            # between employees without a word from you

slots:                           # of the gates on this machine, over all swarms
  check: 1
  verify: 1

assistant:                       # who answers in #help
  provider: claude
  model: sonnet medium
importer:                        # who finds out how a new project is checked
  provider: claude
  model: opus high

backup: null                     # the address of a private repository, which gets a copy of these settings
port: 4747                       # of the website, on this machine only
"""

PROJECT = """\
repositories: []                 # each with name, address, branch (main), merge (rebase, or commit: a merge commit)
                                 # and needs: the names of those that have to be merged before it
author: null                     # name and address of who the commits are from. Without it, what your Git has

branch_prefix: swarm/
protected: []                    # globs, such as docs/design/**. With several repositories, each begins with one's name
approval: none                   # or: owner. You approve every merge. Or: merge_request, your colleagues do on GitHub
where: machine                   # the whole suite. Or: project. Then it only runs in the project's CI on GitHub
transitions: sonnet low          # the default provider's model that decides yes-or-no questions

default_provider: claude
providers:
  claude:
    difficulties:                # any names; an employee's difficulty is looked up here
      high: fable high
      medium: opus high
      low: sonnet medium

employees:                       # at least one for each role
  - name: product manager
    role: product_manager
    difficulty: high             # or: provider: claude, model: opus xhigh
    personality: ""              # any text
  - name: dev lead
    role: dev_lead
    difficulty: high
  - name: coder
    role: coder
    difficulty: medium
  - name: QA lead
    role: qa_lead
    difficulty: high
  - name: CI agent
    role: ci_agent
    difficulty: medium

channels:                        # everyone is in #general
  product: [product manager]
  dev: [dev lead, coder, QA lead, CI agent]
"""

GATES_YAML = """\
check:
  silence_minutes: 10            # how long it may print nothing
verify:
  silence_minutes: 30

tools:
  base: debian:trixie-slim       # a Debian or Ubuntu image with the project's tools
  setup: []                      # shell lines, run as root when the image is built
  caches: {}                     # variable: name, such as CARGO_HOME: cargo. Or a fixed path: name, such as /nix: nix
"""

ROLES = (PRODUCT_MANAGER, DEV_LEAD, CODER, QA_LEAD, CI_AGENT, ENGINEERING_MANAGER)
NEEDED = (PRODUCT_MANAGER, DEV_LEAD, CODER, QA_LEAD, CI_AGENT)  # without one of these, no epic gets to its end
# what can be said about one of them
REPOSITORY = ("name", "address", "branch", "merge", "needs")
EMPLOYEE = ("name", "role", "difficulty", "provider", "model", "personality")
YEAR = 365 * 24 * 60  # in minutes, the longest time that can be set

GONE = ("name_servers",)  # settings of versions before. A file that still has one is read as if it hadn't

# what a container needs for itself, so no package folder is mounted over it or in it
_SYSTEM = (
    *(
        "/bin",
        "/boot",
        "/dev",
        "/etc",
        "/lib",
        "/lib32",
        "/lib64",
        "/libx32",
        "/proc",
        "/root",
        "/sbin",
        "/sys",
        "/usr",
    ),
    *("/home/agent", "/opt/swarm", "/run", "/tmp", "/var"),
)

NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")  # of a project or a repository
SCRIPTS = ("check", "verify")  # in the folder `gates`, each runs the gate with its name
_NAMED = "Only lowercase letters, digits and single hyphens between them can be in it"
_FOLDER = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*")
_CHANNEL = re.compile(r"[a-z][a-z0-9-]*")
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_BRANCH = re.compile(r"(?!HEAD$|.*(\.\.|//|/\.|\.lock(/|$)))[A-Za-z0-9_]([A-Za-z0-9._/-]*[A-Za-z0-9_-])?")
_PERSON = re.compile(r"[^<>\x00-\x1f\x7f]*[^<>\s\x00-\x1f\x7f][^<>\x00-\x1f\x7f]*")  # Git's authors have no < and >
_SECRET = re.compile(r"//.*@", re.DOTALL)  # in an address; rather too much of it than too little


class Wrong(Exception):
    """Everything that is wrong with the files, each with its file and its place in it. A password in an address is
    hidden."""

    def __init__(self, *problems: str):
        problems = tuple(map(_without_password, problems))
        super().__init__("\n".join(problems))
        self.problems = problems


def _without_password(text: str) -> str:
    return _SECRET.sub("//***@", text)


@dataclass(frozen=True)
class Problem:
    """Something that is wrong in a file."""

    place: str  # the setting, such as `employees[0].name`. Empty: the file can't be read at all
    why: str


@dataclass(frozen=True)
class Model:
    provider: str
    name: str
    effort: str | None  # None: the provider's own default


@dataclass(frozen=True)
class Employee:
    name: str
    role: str
    model: Model
    personality: str = ""  # any text


@dataclass(frozen=True)
class Gate:
    command: str | None  # None: it still has to be set, which only `verify` allows
    slots: int
    silence: timedelta  # how long it may print nothing
    where: Literal["container", "machine", "project"] = "container"  # project: in its own CI


@dataclass(frozen=True)
class Limits:
    coders: int
    coder: timedelta
    answer: timedelta  # also for reviews
    plan: timedelta  # also for starting an epic
    ci: timedelta
    thread_messages: int  # between employees without a word from you


@dataclass(frozen=True)
class Tools:
    base: str
    setup: tuple[str, ...]
    caches: Mapping[str, str]  # an environment variable or a path in the container, and the name of the folder there


@dataclass(frozen=True)
class Repository:
    name: str  # in its project
    address: str
    branch: str  # its main one
    merge: Literal["rebase", "commit"]  # how an epic gets into that
    needs: tuple[str, ...] | None = None  # the others that are merged before it. None: nobody has said it


@dataclass(frozen=True)
class Shared:
    """What all projects of a swarm have together."""

    limits: Limits
    slots: Mapping[str, int]  # of each gate
    assistant: Model
    importer: Model
    backup: str | None  # the address of the settings' own remote
    port: int  # of the website


@dataclass(frozen=True)
class Settings:
    """Of one project."""

    name: str
    repositories: tuple[Repository, ...]
    author: Person | None  # None: whoever Git on this machine says
    branch_prefix: str
    protected: tuple[str, ...]
    approval: Literal["none", "owner", "merge_request"]  # of the epics that are created from now on
    transitions: Model  # decides yes-or-no questions
    employees: tuple[Employee, ...]
    team: Team  # the same employees, as the chat knows them
    limits: Limits
    gates: Mapping[str, Gate]
    tools: Tools

    @property
    def repository(self) -> Repository:
        """The first one."""
        return self.repositories[0]

    @property
    def needs(self) -> dict[str, tuple[str, ...]]:
        """Of each repository of which it's known."""
        return {one.name: one.needs for one in self.repositories if one.needs is not None}

    def missing_roles(self) -> list[str]:
        """Those that an epic needs and nobody has."""
        there = {employee.role for employee in self.employees}
        return [role for role in NEEDED if role not in there]


_SHARED: dict[str, Any] = yaml.safe_load(SHARED)
_PROJECT: dict[str, Any] = yaml.safe_load(PROJECT)
_GATES: dict[str, Any] = yaml.safe_load(GATES_YAML)


@lru_cache(maxsize=64)
def team_in(text: str) -> Team:
    """The one that a `project.yaml` names, as far as it can be read. It's for whoever only shows it, and doesn't say
    what is wrong."""
    reader = Reader({})
    if (found := reader.parsed(text, _PROJECT)) is None:
        return NOBODY
    roles: dict[str, str] = {}
    for one in reader.items("employees", found[0]["employees"]):
        given = cast(dict[object, object], one) if isinstance(one, dict) else {}
        if isinstance(name := given.get("name"), str) and name.strip():
            roles[name] = str(given.get("role"))
    reader.names = [*roles]
    channels = found[0]["channels"]
    return replace(Team.of(roles, reader.channels(channels)), unknown=not isinstance(channels, dict))


def team_of(project: ProjectHome) -> Team:
    """As its settings name it. Without readable ones, only what every project has."""
    try:
        return team_in((project.settings / "project.yaml").read_text(encoding="utf-8"))
    except OSError, UnicodeDecodeError:
        return NOBODY


def models_of(project: ProjectHome) -> Mapping[str, Model]:
    """As `models_in`, from its settings."""
    try:
        return models_in((project.settings / "project.yaml").read_text(encoding="utf-8"))
    except OSError, UnicodeDecodeError:
        return {}


@lru_cache(maxsize=64)
def models_in(text: str) -> Mapping[str, Model]:
    """With which model each employee of a `project.yaml` works, as far as it can be read. Like `team_in`, it's only for
    showing it."""
    reader = Reader({})
    if (parsed := reader.parsed(text, _PROJECT)) is None:
        return {}
    there, _ = parsed
    default = reader.text("default_provider", there["default_provider"])
    usual = _PROJECT["providers"].get(default, {"difficulties": {}})
    its = reader.group("providers", reader.named("providers", there["providers"]).get(default), usual)
    levels = reader.named("difficulties", its["difficulties"])
    found: dict[str, Model] = {}
    for one in reader.items("employees", there["employees"]):
        given = reader.named("employees", one)
        name, difficulty = given.get("name"), given.get("difficulty")
        is_named = difficulty is None
        provider = given.get("provider") if is_named else default
        model = given.get("model") if is_named else levels.get(str(difficulty))
        if isinstance(name, str) and isinstance(provider, str) and isinstance(model, str) and model.strip():
            first, *effort = model.split()
            found[name] = Model(provider, first, " ".join(effort) or None)
    return found


class Reader:
    """Reads on after a problem, so that all of them come at once. `file`: the one that is read now."""

    def __init__(self, providers: Mapping[str, Provider], swarm: Path | None = None, folders: bool = False):
        """`swarm`: the folder of all namespaces. The worktrees are in it, so no package folder may hide it in a
        container. `folders`: a project from before can still be in one, to be read."""
        self.providers = providers
        self.swarm = swarm
        self.folders = folders
        self.file = ""
        self.problems: list[str] = []
        self.found: list[Problem] = []  # the same ones
        self.names: list[str] = []  # of all employees, also of those with something wrong

    def parsed(self, text: str, usual: Mapping[str, Any]) -> tuple[dict[str, Any], set[str]] | None:
        """A file whose settings are those of `usual`, and which of them are in it. None: nothing in it can be read.

        The parser's own message would show the line, which can have a password in it."""
        try:
            given: object = yaml.safe_load(text)
        except yaml.MarkedYAMLError as error:
            where = "" if error.problem_mark is None else f" in line {error.problem_mark.line + 1}"
            self.wrong("", f"the file isn't valid YAML{where}: {error.problem}")
            return None
        except yaml.YAMLError, ValueError:
            why = "it has a character or a value that can't be read"
            self.wrong("", f"the file isn't valid YAML: {why}")
            return None
        if given is not None and not isinstance(given, dict):
            first = next(iter(usual))
            self.wrong("", f"the file isn't a group of settings, such as `{first}:`")
            return None
        known = {name: value for name, value in cast(dict[object, object], given or {}).items() if name not in GONE}
        return self.group("", known, usual), {name for name in known if isinstance(name, str)}

    def shared(self, text: str) -> Shared | None:
        if (found := self.parsed(text, _SHARED)) is None:
            return None
        there, given = found
        limits = self.group("limits", there["limits"], _SHARED["limits"])
        slots = self.group("slots", there["slots"], _SHARED["slots"])
        backup = there["backup"]
        return Shared(
            limits=Limits(
                coders=self.number("limits.coders", limits["coders"]),
                coder=self.minutes("limits.coder_minutes", limits["coder_minutes"]),
                answer=self.minutes("limits.answer_minutes", limits["answer_minutes"]),
                plan=self.minutes("limits.plan_minutes", limits["plan_minutes"]),
                ci=self.minutes("limits.ci_minutes", limits["ci_minutes"]),
                thread_messages=self.number("limits.thread_messages", limits["thread_messages"]),
            ),
            slots={gate: self.number(f"slots.{gate}", number) for gate, number in slots.items()},
            assistant=self.models("assistant", there["assistant"], "assistant" in given),
            importer=self.models("importer", there["importer"], "importer" in given),
            backup=None if backup is None else self.address("backup", backup, unsafe_address),
            port=self.number("port", there["port"], least=1024, most=65535),  # the ones before are the system's
        )

    def project(
        self,
        name: str,
        text: str,
        shared: Shared,
        gates: Mapping[str, Gate],
        tools: Tools,
        adopted: Collection[str] | None,
    ) -> Settings | None:
        """`gates`: without where the whole suite runs, which only this file says. `adopted`: None for all of them."""
        if (found := self.parsed(text, _PROJECT)) is None:
            return None
        there, given = found
        repositories = self.repositories(there["repositories"])
        employees = self.employees(there)
        verify = replace(gates["verify"], where=self.where(there["where"], repositories))
        return Settings(
            name=name,
            repositories=repositories,
            author=self.author(there["author"]),
            branch_prefix=self.branch("branch_prefix", there["branch_prefix"], "epic-1", "begin the name of a branch"),
            protected=self.protected(there["protected"], repositories, adopted),
            approval=self.approval(there["approval"], repositories),
            transitions=self.transitions(there, "transitions" in given),
            employees=employees,
            team=Team.of(
                {employee.name: employee.role for employee in employees},
                self.channels(there["channels"]),
                shared.limits.thread_messages,
            ),
            limits=shared.limits,
            gates={**gates, "verify": verify},
            tools=tools,
        )

    def gates(self, text: str, slots: Mapping[str, int]) -> tuple[dict[str, Gate], Tools]:
        """The commands are the usual ones."""
        there, _ = self.parsed(text, _GATES) or (_GATES, set[str]())
        tools = self.group("tools", there["tools"], _GATES["tools"])
        found: dict[str, Gate] = {}
        for name, command in ("check", "just check"), ("verify", None):
            given = self.named(name, there[name])
            if "where" in given:
                self.wrong(f"{name}.where", "isn't allowed here, only you change that, in project.yaml")
            gate = self.group(name, {key: one for key, one in given.items() if key != "where"}, _GATES[name])
            found[name] = Gate(command, slots[name], self.minutes(f"{name}.silence_minutes", gate["silence_minutes"]))
        return found, Tools(
            base=self.text("tools.base", tools["base"]),
            setup=self.texts("tools.setup", tools["setup"]),
            caches=self.caches(tools["caches"]),
        )

    # ---- the parts --------------------------------------------------------------------------------------------------

    def name(self, place: str, value: object) -> str:
        """Of a repository or a project."""
        text = self.text(place, value)
        if text and not NAME.fullmatch(text):
            self.wrong(place, f"{text!r} can't be a name. {_NAMED}")
        elif text == GATES:
            self.wrong(place, f"{text!r} can't be a name, since the gates' own folder is called that")
        return text

    def address(self, place: str, value: object, wrong: Callable[[str], tuple[str, str] | None]) -> str:
        """What was given is never repeated, since it can have a password in it. `wrong`: why it can't be there."""
        if not isinstance(value, str) or not value.strip():
            self.wrong(place, "isn't the address of a Git repository")
            return ""
        if why := wrong(value):
            self.wrong(place, ". ".join(why))
        return value

    def repositories(self, value: object) -> tuple[Repository, ...]:
        found: list[Repository] = []
        for at, one in enumerate(self.items("repositories", value)):
            place = f"repositories[{at}]"
            usual = dict.fromkeys(REPOSITORY, _MISSING) | {"branch": "main", "merge": "rebase", "needs": None}
            given = self.group(place, one, usual)
            name, address = self.name(f"{place}.name", given["name"]), given["address"]
            wrong = unsafe_address if self.folders else wrong_address
            if address is _MISSING:
                self.wrong(f"{place}.address", "is missing")
            if name and any(other.name == name for other in found):
                self.wrong(f"{place}.name", f"{name!r} is there twice")
            repository = Repository(
                name=name,
                address="" if address is _MISSING else self.address(f"{place}.address", address, wrong),
                branch=self.branch(f"{place}.branch", given["branch"], "", "be the name of a branch"),
                merge=self.merge(f"{place}.merge", given["merge"]),
                needs=None if given["needs"] is None else self.texts(f"{place}.needs", given["needs"]),
            )
            if any((other.address, other.branch) == (repository.address, repository.branch) for other in found):
                self.wrong(place, "is the same repository and branch as one before it")
            found.append(repository)
        names = [one.name for one in found]
        for name, why in wrong_needs(names, {one.name: one.needs or () for one in found}):
            self.wrong(f"repositories[{names.index(name)}].needs", why)
        if not found and isinstance(value, list):
            self.wrong("repositories", "there are none, and a project needs one at least")
        return tuple(found)

    def author(self, value: object) -> Person | None:
        if value is None:
            return None
        given = self.group("author", value, {"name": _MISSING, "address": _MISSING})
        person = Person(self.text("author.name", given["name"]), self.text("author.address", given["address"]))
        for key, text in ("name", person.name), ("address", person.address):
            if text and not _PERSON.fullmatch(text):
                self.wrong(f"author.{key}", f"{text!r} isn't allowed, it has no line breaks and no < or >")
        return person

    def protected(
        self, value: object, repositories: tuple[Repository, ...], adopted: Collection[str] | None
    ) -> tuple[str, ...]:
        """An imported repository has nothing of the swarm in it, so its files can't be protected."""
        globs = self.texts("protected", value)
        names = [repository.name for repository in repositories]
        for at, glob in enumerate(globs):
            where = names[0] if len(names) == 1 else glob.split("/")[0]
            if glob and names and where not in names:
                self.wrong(f"protected[{at}]", f"{glob!r} has to begin with the name of a repository, {_only(names)}")
            elif glob and names and adopted is not None and where not in adopted:
                self.wrong(f"protected[{at}]", f"{where} is only imported, so adopt it first")
        return globs

    def approval(
        self, value: object, repositories: tuple[Repository, ...]
    ) -> Literal["none", "owner", "merge_request"]:
        if value == "owner":
            return "owner"
        if value == "merge_request":
            if any(github_repository(repository.address) for repository in repositories):
                return "merge_request"
            why = "is for a project on GitHub, and nobody can approve anything elsewhere"
            self.wrong("approval", f"'merge_request' {why}. Set it to owner, and you approve every merge")
        elif value != "none":
            self.choice("approval", value, ("none", "owner", "merge_request"))
        return "none"

    def merge(self, place: str, value: object) -> Literal["rebase", "commit"]:
        if value == "commit":
            return "commit"
        if value != "rebase":
            self.choice(place, value, ("rebase", "commit"))
        return "rebase"

    def choice(self, place: str, value: object, there: tuple[str, ...]) -> None:
        """Says what's wrong with a value that is none of `there`."""
        text = self.text(place, value)
        if text and text not in there:
            self.wrong(place, f"there is no {text!r}, {_only(there)}")

    def transitions(self, there: Mapping[str, Any], given: bool) -> Model:
        """The default file names one of its own default provider. Another provider has its cheapest instead."""
        default = there["default_provider"]
        provider = self.providers.get(default) if isinstance(default, str) else None
        if provider is None:  # which is said where the employees' models are looked up
            return Model("", "", None)
        if not given and default != _PROJECT["default_provider"]:
            return provider.cheapest
        return self.model("transitions", there["transitions"], provider) or provider.cheapest

    def employees(self, there: Mapping[str, Any]) -> tuple[Employee, ...]:
        difficulties = self.difficulties(there["providers"])
        default = self.text("default_provider", there["default_provider"])
        if default and default not in self.providers:
            self.wrong("default_provider", f"there is no provider {default!r}, {_only(self.providers)}")
        found: list[Employee] = []
        for at, one in enumerate(self.items("employees", there["employees"])):
            place = f"employees[{at}]"
            keys: dict[str, Any] = dict.fromkeys(EMPLOYEE)
            given = self.group(place, one, keys)
            name = self.text(f"{place}.name", given["name"])
            if name and not _PERSON.fullmatch(name):
                self.wrong(f"{place}.name", f"{name!r} isn't allowed, a name has no line breaks and no < or >")
            role = self.text(f"{place}.role", given["role"])
            if name and _PERSON.fullmatch(name):
                self.tag(f"{place}.name", name, role)
            self.names.append(name)
            if role and role not in ROLES:
                self.wrong(f"{place}.role", f"there is no {role!r}, {_only(ROLES)}")
            model = self.employees_model(place, given, default, difficulties)
            personality = given["personality"]
            if personality is not None and not isinstance(personality, str):
                self.wrong(f"{place}.personality", f"{personality!r} isn't text")
                personality = None
            if model is not None:
                found.append(Employee(name, role, model, (personality or "").strip()))
        return tuple(found)

    def tag(self, place: str, name: str, role: str) -> None:
        """Everybody is called by a tag of their own, which comes from the name."""
        tag = tag_of(name)
        same = next((other for other in self.names if tag_of(other) == tag), None)
        if name in self.names:
            self.wrong(place, f"{name!r} is there twice")
        elif same is not None:
            self.wrong(place, f"{name!r} has the same tag as {same!r}, @{tag}")
        elif tag == HUMAN:
            self.wrong(place, f"{name!r} isn't allowed, @{HUMAN} is you")
        elif tag == tag_of(MANAGER) and role in ROLES and role != ENGINEERING_MANAGER:
            self.wrong(place, f"{name!r} isn't allowed for a {role}, only for the {ENGINEERING_MANAGER}")
        elif not can_be_tagged(name):
            self.wrong(place, f"{name!r} can't be tagged, so use letters, digits, spaces and hyphens")

    def channels(self, value: object) -> dict[str, tuple[str, ...]]:
        """Those of the default file name its own employees. Whoever of them isn't there is left out."""
        found: dict[str, tuple[str, ...]] = {}
        for channel, given in self.named("channels", value).items():
            place = f"channels.{channel}"
            if channel == GENERAL:
                self.wrong(place, "is always there, with everyone in it. Leave it out")
            elif channel == INSTRUCTIONS:
                self.wrong(place, "is always there, and only you write in it. Leave it out")
            elif channel == HELP:
                self.wrong(place, "belongs to no project, you talk to the assistant there. Choose another name")
            elif not _CHANNEL.fullmatch(channel):
                only = "only lowercase letters, digits and - can be in it, and it begins with a letter"
                self.wrong("channels", f"{channel!r} can't be the name of a channel, {only}")
            else:
                usual = given == _PROJECT["channels"].get(channel)
                names = self.texts(place, given)
                for at, name in enumerate(names):
                    if name and name not in self.names and not usual:
                        there = tuple(one for one in self.names if one)
                        self.wrong(f"{place}[{at}]", f"there is no employee {name!r}, {_only(there)}")
                found[channel] = tuple(name for name in dict.fromkeys(names) if name in self.names)
        return found

    def employees_model(
        self, place: str, given: Mapping[str, Any], default: str, difficulties: Mapping[str, Mapping[str, Model | None]]
    ) -> Model | None:
        difficulty, provider, model = (given[key] for key in ("difficulty", "provider", "model"))
        if difficulty is not None and (provider is not None or model is not None):
            self.wrong(place, "has difficulty beside provider and model, and only one of the two is allowed")
        elif difficulty is not None:
            name = self.text(f"{place}.difficulty", difficulty)
            known = difficulties.get(default, {})
            if name in known:
                return known[name]
            if name and default in self.providers:
                self.wrong(f"{place}.difficulty", f"there is no {name!r}, {_only(known)}")
        elif provider is None and model is None:
            self.wrong(place, "needs difficulty, or provider and model")
        elif provider is None:
            self.wrong(place, "model needs provider beside it")
        elif model is None:
            self.wrong(place, "provider needs model beside it")
        else:
            name = self.text(f"{place}.provider", provider)
            if name in self.providers:
                return self.model(f"{place}.model", model, self.providers[name])
            if name:
                self.wrong(f"{place}.provider", f"there is no provider {name!r}, {_only(self.providers)}")
        return None

    def difficulties(self, value: object) -> dict[str, dict[str, Model | None]]:
        """Of each provider. None is a model that is wrong, which has been said already."""
        found: dict[str, dict[str, Model | None]] = {}
        for name, given in self.named("providers", value).items():
            place = f"providers.{name}"
            if name not in self.providers:
                self.wrong(place, f"there is no such provider, {_only(self.providers)}")
                continue
            usual = _PROJECT["providers"].get(name, {"difficulties": {}})
            levels = self.named(f"{place}.difficulties", self.group(place, given, usual)["difficulties"])
            found[name] = {
                level: self.model(f"{place}.difficulties.{level}", model, self.providers[name])
                for level, model in levels.items()
            }
        return found

    def model(self, place: str, value: object, provider: Provider) -> Model | None:
        text = self.text(place, value)
        if not text:
            return None
        name, *efforts = text.split()
        if len(efforts) > 1:
            self.wrong(place, f"{text!r} isn't a model, or a model and its effort")
        elif name not in provider.models:
            self.wrong(place, f"{provider.name} has no model {name!r}, {_only(provider.models)}")
        elif efforts and efforts[0] not in provider.efforts:
            self.wrong(place, f"{provider.name} has no effort {efforts[0]!r}, {_only(provider.efforts)}")
        else:
            return Model(provider.name, name, efforts[0] if efforts else None)
        return None

    def models(self, place: str, value: object, is_given: bool) -> Model:
        """One with its provider. When the default file's provider isn't there, it's the first one's cheapest."""
        given = self.group(place, value, {"provider": _MISSING, "model": _MISSING})
        usual = next(iter(self.providers.values())).cheapest
        if not is_given and given["provider"] not in self.providers:
            return usual
        name = self.text(f"{place}.provider", given["provider"])
        if name in self.providers:
            return self.model(f"{place}.model", given["model"], self.providers[name]) or usual
        if name:
            self.wrong(f"{place}.provider", f"there is no provider {name!r}, {_only(self.providers)}")
        return usual

    def where(self, value: object, repositories: tuple[Repository, ...]) -> Literal["machine", "project"]:
        """No repository's own CI has several of them together."""
        if value != "project":
            self.choice("where", value, ("machine", "project"))
        elif len(repositories) > 1:
            why = "is for a project with one repository, since no repository's own CI has all of them together"
            self.wrong("where", f"'project' {why}. Set it to machine")
        elif not repositories or github_repository(repositories[0].address):
            return "project"
        else:
            why = "is for a project on GitHub, and this one has no CI of its own there"
            self.wrong("where", f"'project' {why}. Set it to machine")
        return "machine"

    def caches(self, value: object) -> dict[str, str]:
        found: dict[str, str] = {}
        for variable, given in self.named("tools.caches", value).items():
            place = f"tools.caches.{variable}"
            if variable.startswith("/"):
                self.fixed_path(variable, found)
            elif not _VARIABLE.fullmatch(variable):
                self.wrong("tools.caches", f"{variable!r} can't be the name of a variable")
                continue
            found[variable] = self.text(place, given)
            if found[variable] and not _FOLDER.fullmatch(found[variable]):
                self.wrong(place, _no_folder(found[variable]))
        return found

    def fixed_path(self, path: str, others: Iterable[str]) -> None:
        """Where a package folder is in the container. `others`: those before it."""
        if posixpath.normpath(path) != path or path.startswith("//") or not path.isprintable():
            self.wrong("tools.caches", f"{path!r} isn't the full path of a folder. Write it like /nix")
            return
        cannot = f"{path} can't be a package folder, since"
        if self.swarm is not None and _overlap(path, str(self.swarm)):
            self.wrong("tools.caches", f"{cannot} the swarm's own files are in {self.swarm}. Choose another path")
        elif needed := next((one for one in _SYSTEM if _overlap(path, one)), None):
            self.wrong("tools.caches", f"{cannot} the container needs {needed} for itself. Choose another path")
        elif other := next((one for one in others if one.startswith("/") and _overlap(path, one)), None):
            inner, outer = sorted((path, other), key=len, reverse=True)
            self.wrong("tools.caches", f"{inner} is inside of {outer}, which is a package folder already. Remove one")

    # ---- values -----------------------------------------------------------------------------------------------------

    def wrong(self, place: str, what: str) -> None:
        """`place`: empty when it's about the whole file."""
        self.problems.append(": ".join(part for part in (self.file, place, what) if part))
        self.found.append(Problem(_without_password(place), _without_password(what)))

    def named(self, place: str, value: object) -> dict[str, object]:
        """A group whose names you choose."""
        if value is None:
            return {}
        if not isinstance(value, dict):
            self.wrong(place, f"{value!r} isn't a group of settings")
            return {}
        given = cast(dict[object, object], value)
        for key in given:
            if not isinstance(key, str):
                self.wrong(place, f"the name {key!r} isn't text. Put it in quotes")
        return {key: one for key, one in given.items() if isinstance(key, str)}

    def group(self, place: str, value: object, usual: Mapping[str, Any]) -> dict[str, Any]:
        """A group whose names are those of `usual`, which also has what is left out."""
        given = self.named(place, value)
        for key in [key for key in given if key not in usual]:
            self.wrong(f"{place}.{key}" if place else key, f"there is no such setting, {_only(usual)}")
        # An empty group or list has its default. A single value without one is wrong, which `text` and `number` say
        empty = {key for key, one in given.items() if one is None and isinstance(usual.get(key), dict | list)}
        return {key: given[key] if key in given and key not in empty else usual[key] for key in usual}

    def items(self, place: str, value: object) -> list[object]:
        if isinstance(value, list):
            return cast(list[object], value)
        self.wrong(place, f"{value!r} isn't a list")
        return []

    def texts(self, place: str, value: object) -> tuple[str, ...]:
        return tuple(self.text(f"{place}[{at}]", one) for at, one in enumerate(self.items(place, value)))

    def text(self, place: str, value: object) -> str:
        """Empty when something is wrong with it."""
        if value is _MISSING:
            self.wrong(place, "is missing")
        elif value is None or isinstance(value, str) and not value.strip():
            self.wrong(place, "has no value")
        elif not isinstance(value, str):
            self.wrong(place, f"{value!r} isn't text")
        else:
            return value
        return ""

    def branch(self, place: str, value: object, rest: str, use: str) -> str:
        """`rest` is what comes after it in the name of a branch."""
        if isinstance(value, str) and not (value and _BRANCH.fullmatch(value + rest)):
            self.wrong(place, f"{value!r} can't {use}")
            return ""
        return self.text(place, value)

    def number(self, place: str, value: object, most: int | None = None, least: int = 1) -> int:
        if value is None:
            self.wrong(place, "has no value")
        elif isinstance(value, float):
            self.wrong(place, f"{value!r} isn't a whole number")
        elif not isinstance(value, int) or isinstance(value, bool):
            self.wrong(place, f"{value!r} isn't a number")
        elif value < least:
            self.wrong(place, f"{value} isn't allowed, it has to be {least} or more")
        elif most is not None and value > most:
            self.wrong(place, f"{value} isn't allowed, it has to be {most} or less")
        else:
            return value
        return least

    def minutes(self, place: str, value: object) -> timedelta:
        return timedelta(minutes=self.number(place, value, most=YEAR))


_MISSING = object()


ONLY_REMOTES = (
    "a local folder can't be a project",
    "Push it to a remote, such as GitHub or a server of your own, and give the address there",
)


def is_folder(address: str) -> bool:
    return not is_address(address) or address.lower().startswith("file:")


def wrong_address(address: str) -> tuple[str, str] | None:
    """Why no project can be there, and what to do about it."""
    return ONLY_REMOTES if is_folder(address) else unsafe_address(address)


def unsafe_address(address: str) -> tuple[str, str] | None:
    """What was given isn't repeated, since it can have a password in it."""
    try:
        secret = has_secret(address)
    except ValueError:
        return "it isn't the address of a Git repository", "Give it as `git clone` takes it"
    if secret:
        how = "Outside of GitHub, your machine's SSH access is used"
        return "there is a password in it, which agents could read, so leave the password out", how
    return None


def has_secret(address: str) -> bool:
    """Whether a password is in it, or a token in place of the name. Raises `ValueError` when it can't be read."""
    if "//" not in address:  # such as `git@host:path`, where no password can be, but somebody can put one
        return ":" in (before := address.rpartition("@")[0]) and "/" not in before
    there = urlsplit(address)
    return there.password is not None or there.scheme in ("http", "https") and "@" in there.netloc


def _only(there: Mapping[str, Any] | Collection[str]) -> str:
    return f"only {', '.join(there)}" if there else "there are none"


def _overlap(one: str, other: str) -> bool:
    """They are the same folder, or one is inside of the other."""
    first, second = PurePosixPath(one), PurePosixPath(other)
    return first.is_relative_to(second) or second.is_relative_to(first)


def _no_folder(name: str) -> str:
    return (
        f"{name!r} can't be the name of a folder, only letters, digits, -, _ and . can be in it, and no . at the start"
    )
