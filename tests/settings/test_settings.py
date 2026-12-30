"""What each setting means, and what is refused. How the files belong together is in tests/projects."""

import ast
import re
from collections.abc import Callable, Mapping
from datetime import timedelta
from pathlib import Path
from threading import Event
from typing import Any

import pytest
import yaml

from swarm_cafe.chat.team import Member
from swarm_cafe.projects.settings import read_project, read_shared
from swarm_cafe.providers import REAL, Provider, Trouble
from swarm_cafe.settings import (
    GATES_YAML,
    PROJECT,
    SHARED,
    Employee,
    Gate,
    Model,
    Person,
    Repository,
    Settings,
    Wrong,
    models_in,
)
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, ENGINEERING_MANAGER, PRODUCT_MANAGER, QA_LEAD


class Scripted:
    name = "scripted"
    models = ("script",)
    efforts = ()
    secret_variable = "SCRIPTED_TOKEN"
    cheapest = Model("scripted", "script", None)

    def login(self, show: Callable[[str], None], ask: Callable[[str], str], stop: Event) -> str:
        return "a token"

    def ready_to_login(self) -> None:
        pass

    def agent(self, model: Model) -> list[str]:
        return ["scripted", model.name]

    def trouble(self, line: Mapping[str, Any]) -> Trouble | None:
        return None


BOTH: dict[str, Provider] = {**REAL, "scripted": Scripted()}


NO_BRANCHES = ("a/", "x.lock", "x.lock/a", "a.", "a/.b", "a..b", "a//b", "HEAD")


ONE = "repositories=[{'name': 'shop', 'address': 'https://github.com/acme/shop'}]"
ELSEWHERE = "repositories=[{'name': 'shop', 'address': 'ssh://git@example.com/shop'}]"


def changed(*changes: str) -> tuple[str, str, str]:
    """The three default files after changes such as `limits.coders=0`. Each finds its file by itself."""
    files: list[dict[str, Any]] = [yaml.safe_load(text) for text in (SHARED, PROJECT, GATES_YAML)]
    for change in (ONE, *changes):
        path, _, value = change.partition("=")
        *way, last = [int(key) if key.isdigit() else key for key in path.split(".")]
        first = (way or [last])[0]
        place: Any = next((file for file in files if first in file), files[1])
        for key in way:
            place = place[key]
        place[last] = ast.literal_eval(value)
    shared, project, gates = (yaml.safe_dump(file, sort_keys=False) for file in files)
    return shared, project, gates


def read(files: tuple[str, str, str], providers: Mapping[str, Provider] = REAL, swarm: Path | None = None) -> Settings:
    shared, project, gates = files
    return read_project("shop", project, gates, read_shared(shared, providers), providers, adopted=None, swarm=swarm)


def problems(files: tuple[str, str, str]) -> tuple[str, ...]:
    """Without the names of the files."""
    with pytest.raises(Wrong) as wrong:
        read(files)
    return tuple(re.sub(r"^\S+\.yaml: ", "", problem) for problem in wrong.value.problems)


@pytest.mark.rule("R8.1-2")
def test_the_default_files_are_valid():
    settings = read(changed())
    (repository,) = settings.repositories
    assert (settings.repository, repository.branch, settings.author) == (repository, "main", None)
    assert (settings.branch_prefix, settings.protected) == ("swarm/", ())
    assert settings.limits.coders == 2
    assert settings.limits.coder == timedelta(minutes=60)
    assert settings.limits.answer == timedelta(minutes=15)
    assert (settings.limits.plan, settings.limits.ci) == (timedelta(minutes=30), timedelta(minutes=180))
    assert (settings.approval, settings.transitions) == ("none", Model("claude", "sonnet", "low"))
    assert settings.gates == {
        "check": Gate("just check", 1, timedelta(minutes=10), "container"),
        "verify": Gate(None, 1, timedelta(minutes=30), "machine"),
    }
    assert (settings.tools.base, settings.tools.setup, settings.tools.caches) == ("debian:trixie-slim", (), {})


def test_the_port_of_the_website():
    def port(text: str) -> int:
        return read_shared(text, REAL).port

    assert (port(SHARED), port(""), port("port: 1024"), port("port: 65535")) == (4747, 4747, 1024, 65535)
    assert problems(changed("port=1023")) == ("port: 1023 isn't allowed, it has to be 1024 or more",)
    assert problems(changed("port=65536")) == ("port: 65536 isn't allowed, it has to be 65535 or less",)
    assert problems(changed("port='4747'")) == ("port: '4747' isn't a number",)


@pytest.mark.rule("R2.2-2", "R2.2-3")
def test_a_difficulty_picks_the_default_providers_model():
    high, medium = Model("claude", "fable", "high"), Model("claude", "opus", "high")
    assert read(changed()).employees == (
        Employee("product manager", PRODUCT_MANAGER, high),
        Employee("dev lead", DEV_LEAD, high),
        Employee("coder", CODER, medium),
        Employee("QA lead", QA_LEAD, high),
        Employee("CI agent", CI_AGENT, medium),
    )
    providers = "providers={'claude': {}, 'scripted': {'difficulties': {'medium': 'script', 'high': 'script'}}}"
    other = read(changed("default_provider='scripted'", "transitions='script'", providers), BOTH)
    assert {employee.model for employee in other.employees} == {Model("scripted", "script", None)}


def test_the_models_are_shown_also_of_settings_with_mistakes():
    shown = models_in(PROJECT)
    assert shown["product manager"] == Model("claude", "fable", "high") and shown["coder"].name == "opus"
    given = """
    providers: {claude: {difficulties: {hard: opus}}}
    employees:
      - {name: Ada, role: coder, difficulty: hard}
      - {name: Bo, role: nothing, provider: other, model: big max}
      - {name: Cy, difficulty: gone}
      - {name: [7], model: 5}
      - 7
    """
    assert models_in(given) == {"Ada": Model("claude", "opus", None), "Bo": Model("other", "big", "max")}
    assert models_in("employees: {") == models_in("7") == models_in("providers: 7\nemployees: 7") == {}


def test_a_model_for_transitions_that_is_left_out_is_the_providers_cheapest():
    """The default file names one of Claude's."""
    project = "\n".join([ONE.replace("=", ": "), "default_provider: scripted", "employees: []"])
    assert read(("", project, ""), BOTH).transitions == Model("scripted", "script", None)
    assert problems(changed("transitions='gpt'")) == (
        "transitions: claude has no model 'gpt', only fable, opus, sonnet, haiku",
    )


@pytest.mark.rule("R2.1-8")
def test_an_employee_can_have_a_personality():
    text = changed("employees.2.personality='Patient, and likes tables'")
    assert [employee.personality for employee in read(text).employees[1:3]] == ["", "Patient, and likes tables"]
    assert problems(changed("employees.2.personality=3")) == ("employees[2].personality: 3 isn't text",)


def test_all_roles_that_nobody_has_are_named():
    """An epic needs all of them, but not the engineering manager."""
    one = {"name": "Ada", "role": CODER, "difficulty": "low"}
    missing = read(changed(f"employees={[one]}")).missing_roles()
    assert missing == [PRODUCT_MANAGER, DEV_LEAD, QA_LEAD, CI_AGENT]
    assert read(changed()).missing_roles() == []


def test_you_can_approve_every_merge():
    assert read(changed("approval='owner'")).approval == "owner"


@pytest.mark.rule("R7.4-4")
def test_your_colleagues_can_approve_on_the_pull_request():
    there = read(changed("approval='merge_request'"))
    assert there.approval == "merge_request"
    (folder,) = problems(changed(ELSEWHERE, "approval='merge_request'"))
    assert folder.startswith("approval: 'merge_request' is for a project on GitHub") and "Set it to owner" in folder


@pytest.mark.rule("R7.4-1")
def test_merge_is_rebase_or_commit():
    assert read(changed()).repository.merge == "rebase"
    assert read(changed("repositories.0.merge='commit'")).repository.merge == "commit"
    squash = problems(changed("repositories.0.merge='squash'"))
    assert squash == ("repositories[0].merge: there is no 'squash', only rebase, commit",)


def test_difficulties_can_be_renamed():
    one = {"name": "Ada", "role": CODER, "difficulty": "quick"}
    text = changed("providers.claude.difficulties={'quick': 'sonnet'}", f"employees={[one]}")
    assert read(text).employees[0].model == Model("claude", "sonnet", None)


@pytest.mark.rule("R2.2-4")
def test_a_model_needs_its_provider():
    text = changed("employees=[{'name': 'Ada', 'role': 'coder', 'model': 'opus'}]")
    assert problems(text) == ("employees[0]: model needs provider beside it",)


@pytest.mark.parametrize(
    ("beside", "says"),
    [
        ({"provider": "claude"}, "employees[0]: provider needs model beside it"),
        ({}, "employees[0]: needs difficulty, or provider and model"),
        (
            {"difficulty": "medium", "provider": "claude", "model": "opus"},
            "employees[0]: has difficulty beside provider and model, and only one of the two is allowed",
        ),
    ],
)
def test_an_employee_has_one_way_to_its_model(beside: dict[str, str], says: str):
    assert problems(changed(f"employees={[{'name': 'Ada', 'role': 'coder', **beside}]}")) == (says,)


@pytest.mark.rule("R2.2-1")
def test_any_provider_and_model():
    employees = [
        {"name": "Ada", "role": "coder", "provider": "claude", "model": "fable xhigh"},
        {"name": "Bob", "role": "coder", "provider": "scripted", "model": "script"},
    ]
    models = [employee.model for employee in read(changed(f"employees={employees}"), BOTH).employees]
    assert models == [Model("claude", "fable", "xhigh"), Model("scripted", "script", None)]


@pytest.mark.rule("R9.2-1")
def test_protected_files_come_from_the_settings():
    assert read(changed("protected=['docs/design/**', 'LICENSE']")).protected == ("docs/design/**", "LICENSE")


def test_everything_else_comes_from_the_settings_too():
    settings = read(
        changed(
            "repositories.0.address='git@example.com:me/shop.git'",
            "author={'name': 'Ada', 'address': 'ada@example.com'}",
            "slots.verify=3",
            "tools.setup=['apt-get install -y just']",
            "tools.caches={'CARGO_HOME': 'cargo', '/nix': 'nix', '/opt/sdk': 'sdk'}",
        )
    )
    assert settings.repository == Repository("shop", "git@example.com:me/shop.git", "main", "rebase")
    assert settings.author == Person("Ada", "ada@example.com")
    verify = settings.gates["verify"]
    assert verify == Gate(None, 3, timedelta(minutes=30), "machine")
    assert settings.tools.setup == ("apt-get install -y just",)
    assert settings.tools.caches == {"CARGO_HOME": "cargo", "/nix": "nix", "/opt/sdk": "sdk"}


@pytest.mark.parametrize("path", ["/srv", "/srv/swarms", "/srv/swarms/default/worktrees/epic-1"])
def test_no_package_folder_hides_the_worktrees(path: str):
    with pytest.raises(Wrong) as wrong:
        read(changed(f"tools.caches={{{path!r}: 'x'}}"), swarm=Path("/srv/swarms"))
    (problem,) = wrong.value.problems
    assert problem.startswith(
        f"shop/gates/gates.yaml: tools.caches: {path} can't be a package folder, since the swarm's own files are in"
    )


@pytest.mark.parametrize("address", ["ssh://git@example.com/x", "https://example.com/x", "git@example.com:x.git"])
def test_an_address_without_a_password_is_fine(address: str):
    assert read(changed(f"repositories.0.address={address!r}")).repository.address == address


def test_where_the_whole_suite_runs():
    for there, where in ((), "machine"), (("where='project'",), "project"):
        gates = read(changed(*there)).gates
        assert (gates["verify"].where, gates["check"].where) == (where, "container")
    (elsewhere,) = problems(changed(ELSEWHERE, "where='project'"))
    assert elsewhere.startswith("where: 'project' is for a project on GitHub")


@pytest.mark.parametrize(
    ("main", "prefix"), [("release/2.0", "swarm/"), ("x.locked", "x.lock"), ("a-", "a."), ("HEAD/a", "HEAD")]
)
def test_branches_that_git_allows(main: str, prefix: str):
    settings = read(changed(f"repositories.0.branch={main!r}", f"branch_prefix={prefix!r}"))
    assert (settings.repository.branch, settings.branch_prefix) == (main, prefix)


@pytest.mark.parametrize("role", [PRODUCT_MANAGER, DEV_LEAD, CODER, QA_LEAD, CI_AGENT, ENGINEERING_MANAGER])
def test_an_employee_can_have_any_role_of_the_workflow(role: str):
    employee, *_ = read(changed(f"employees.0.role={role!r}")).employees
    assert employee.role == role


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ("limits.coders=0", "limits.coders: 0 isn't allowed, it has to be 1 or more"),
        ("limits.coders=True", "limits.coders: True isn't a number"),
        ("limits.coders=1.5", "limits.coders: 1.5 isn't a whole number"),
        (
            "limits.coder_minutes=99999999999",
            "limits.coder_minutes: 99999999999 isn't allowed, it has to be 525600 or less",
        ),
        ("slots.check=-1", "slots.check: -1 isn't allowed, it has to be 1 or more"),
        ("limits.coder_minutes='sixty'", "limits.coder_minutes: 'sixty' isn't a number"),
        ("limits=3", "limits: 3 isn't a group of settings"),
        ("employees.0.difficulty='hard'", "employees[0].difficulty: there is no 'hard', only high, medium, low"),
        ("employees.0.role='cook'", "employees[0].role: there is no 'cook', only product_manager, dev_lead, coder"),
        ("employees.0.name='a <b>'", "employees[0].name: 'a <b>' isn't allowed"),
        (
            "providers.claude.difficulties.high='opus huge'",
            "no effort 'huge', only low, medium, high, xhigh, max",
        ),
        ("providers.claude.difficulties.high='gpt'", "claude has no model 'gpt', only fable, opus, sonnet, haiku"),
        (
            "providers.claude.difficulties.high='opus high now'",
            "providers.claude.difficulties.high: 'opus high now'",
        ),
        ("providers.codex={}", "providers.codex: there is no such provider, only claude"),
        ("default_provider='codex'", "default_provider: there is no provider 'codex', only claude"),
        ("colour='red'", "colour: there is no such setting"),
        ("check.colour='red'", "check.colour: there is no such setting, only silence_minutes"),
        ("check.command='just check'", "check.command: there is no such setting"),
        ("slots.lint=1", "slots.lint: there is no such setting, only check, verify"),
        ("verify.silence_minutes=0", "verify.silence_minutes: 0 isn't allowed"),
        ("where='moon'", "where: there is no 'moon', only machine, project"),
        ("assistant.model='gpt'", "assistant.model: claude has no model 'gpt'"),
        (
            "importer={'provider': 'codex', 'model': 'x'}",
            "importer.provider: there is no provider 'codex'",
        ),
        ("importer={'provider': 'claude'}", "importer.model: is missing"),
        ("backup='https://me:secret@example.com/x'", "backup: there is a password in it"),
        ("author={'name': 'Ada'}", "author.address: is missing"),
        ("author={'name': 'A <b>', 'address': 'x'}", "author.name: 'A <b>' isn't allowed"),
        ("repositories=[]", "repositories: there are none"),
        ("repositories=[{'name': 'shop'}]", "repositories[0].address: is missing"),
        ("repositories.0.name='gates'", "repositories[0].name: 'gates' can't be a name, since the gates' own folder"),
        ("approval='boss'", "approval: there is no 'boss', only none, owner, merge_request"),
        ("limits.plan_minutes=0", "limits.plan_minutes: 0 isn't allowed, it has to be 1 or more"),
        ("tools.caches={'CARGO_HOME': '../..'}", "tools.caches.CARGO_HOME: '../..' can't be the name of a folder"),
        ("tools.caches={'A B': 'x'}", "tools.caches: 'A B' can't be the name of a variable"),
        ("tools.caches={'nix/store': 'x'}", "tools.caches: 'nix/store' can't be the name of a variable"),
        ("tools.caches={'/nix': '/nix'}", "tools.caches./nix: '/nix' can't be the name of a folder"),
        *(
            (f"tools.caches={{{path!r}: 'x'}}", f"tools.caches: {path!r} isn't the full path of a folder")
            for path in ("/nix/", "//nix", "/nix/../etc", "/./nix", "/a\nb")
        ),
        *(
            (f"tools.caches={{{path!r}: 'x'}}", f"tools.caches: {path} can't be a package folder, since the container")
            for path in ("/", "/usr", "/usr/local/bin", "/etc", "/lib64", "/proc", "/dev/shm", "/var", "/var/tmp/x")
        ),
        *(
            (f"tools.caches={{{path!r}: 'x'}}", f"tools.caches: {path} can't be a package folder, since the container")
            for path in ("/tmp", "/run", "/run/swarm", "/home", "/home/agent", "/home/agent/x", "/opt", "/opt/swarm")
        ),
        ("tools.caches={'/nix': 'a', '/nix/store': 'b'}", "tools.caches: /nix/store is inside of /nix"),
        ("branch_prefix=''", "branch_prefix: '' can't begin the name of a branch"),
        ("repositories.0.branch=None", "repositories[0].branch: has no value"),
        *(
            (f"repositories.0.branch={name!r}", f"].branch: {name!r} can't be the name of a branch")
            for name in NO_BRANCHES
        ),
        *((f"branch_prefix={name!r}", f"branch_prefix: {name!r} can't begin") for name in ("x.lock/", "a/.", "/a")),
        ("protected='docs/**'", "protected: 'docs/**' isn't a list"),
        ("protected=[1]", "protected[0]: 1 isn't text"),
        *(
            (f"repositories.0.address={address!r}", "repositories[0].address: there is a password in it")
            for address in ("https://me:secret@example.com/x", "https://secret@example.com/x", "ssh://me:secret@a/x")
        ),
        ("repositories.0.address={'https://me:secret@example.com/x': 1}", "address: isn't the address of a Git"),
        ("repositories.0.branch='https://me:secret@example.com/x'", "branch: 'https://***@example.com/x' can't be"),
        ("protected='https://me:my secret/@example.com'", "protected: 'https://***@example.com' isn't a list"),
        ("limits.coders=['ssh://secret@example.com']", "limits.coders: ['ssh://***@example.com'] isn't a number"),
        ("tools={'https://me:secret@example.com': 1}", "tools.https://***@example.com: there is no such setting"),
    ],
)
def test_what_is_wrong_says_where_and_what_would_be_right(change: str, says: str):
    (problem,) = problems(changed(change))
    assert says in problem
    assert "secret" not in problem


def test_two_employees_cant_have_one_name():
    one = {"name": "Ada", "role": "coder", "difficulty": "low"}
    assert problems(changed(f"employees={[one, one]}")) == ("employees[1].name: 'Ada' is there twice",)


def people(*names: str, role: str = CODER) -> str:
    """A change that makes these the only employees."""
    return f"employees={[{'name': name, 'role': role, 'difficulty': 'low'} for name in names]}"


@pytest.mark.rule("R3.1-1", "R3.1-2")
def test_channels_and_who_is_in_them():
    team = read(changed()).team
    everyone = ("product manager", "dev lead", "coder", "QA lead", "CI agent")
    assert team.channels == {
        "general": everyone,
        "product": ("product manager",),
        "dev": ("dev lead", "coder", "QA lead", "CI agent"),
        "instructions": (),
    }
    assert team.limit == 50
    assert team.members[3] == Member("QA lead", QA_LEAD, "qa-lead")
    own = read(changed("channels={'help-2': ['coder', 'dev lead', 'coder']}", "limits.thread_messages=7")).team
    assert own.channels == {"general": everyone, "help-2": ("coder", "dev lead"), "instructions": ()}
    assert own.limit == 7


KEYS = ("repositories", "employees")


def test_the_default_channels_leave_out_who_isnt_there():
    """Also when they are written out, as in the file of a new namespace. Beside one of your own too."""
    left = ("dev lead", "coder")
    for text in (
        changed(people(*left)),
        ("", yaml.safe_dump({key: yaml.safe_load(changed(people(*left))[1])[key] for key in KEYS}), ""),
    ):
        channels = read(text).team.channels
        assert (channels["product"], channels["dev"]) == ((), left)
    more = read(changed(people(*left), "channels.extra=['coder']")).team.channels
    assert (more["dev"], more["extra"]) == (left, ("coder",))


def test_the_tag_of_an_employee():
    team = read(changed(people("Jörg  Müller", "Dr. Ada", "engineering manager", role=ENGINEERING_MANAGER))).team
    assert [member.tag for member in team.members] == ["jörg-müller", "dr.-ada", "engineering-manager"]
    assert team.tagged("JÖRG-MÜLLER") == team.members[0]
    assert team.tagged("coder") is None
    assert team.tagged("human") is None


ONLY = "only lowercase letters, digits and - can be in it, and it begins with a letter"


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ("channels={'general': ['coder']}", "channels.general: is always there, with everyone in it. Leave it out"),
        ("channels={'help': ['coder']}", "channels.help: belongs to no project, you talk to the assistant there"),
        ("channels={'instructions': []}", "channels.instructions: is always there, and only you write in it"),
        ("channels={'Dev': ['coder']}", f"channels: 'Dev' can't be the name of a channel, {ONLY}"),
        ("channels={'2nd': ['coder']}", f"channels: '2nd' can't be the name of a channel, {ONLY}"),
        ("channels={'dev': ['cook']}", "channels.dev[0]: there is no employee 'cook', only product manager, dev lead"),
        ("channels={'dev': 'coder'}", "channels.dev: 'coder' isn't a list"),
        ("channels=['dev']", "channels: ['dev'] isn't a group of settings"),
        ("limits.thread_messages=0", "limits.thread_messages: 0 isn't allowed, it has to be 1 or more"),
        (people("QA lead", "qa-lead"), "employees[1].name: 'qa-lead' has the same tag as 'QA lead', @qa-lead"),
        (people("Human"), "employees[0].name: 'Human' isn't allowed, @human is you"),
        (people("Ada (night)"), "employees[0].name: 'Ada (night)' can't be tagged, so use letters, digits"),
        (
            people("Engineering Manager"),
            "employees[0].name: 'Engineering Manager' isn't allowed for a coder, only for the engineering_manager",
        ),
    ],
)
def test_what_is_wrong_with_channels_and_names(change: str, says: str):
    (problem,) = problems(changed(change))
    assert says in problem


def test_your_own_channel_names_only_who_is_there():
    text = changed(people("coder"), "channels={'dev': ['coder', 'CI agent']}")
    assert problems(text) == ("channels.dev[1]: there is no employee 'CI agent', only coder",)


def test_all_problems_come_at_once():
    text = changed("check.silence_minutes=0", "colour='red'", "approval='boss'", "employees.0.difficulty='hard'")
    assert len(problems(text)) == 4
    with pytest.raises(Wrong, match=r"(?s)silence.*colour"):
        read(text)


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("where: machine\nprotected: 'https://me:secret@example.com\n", "line 3"),
        ("where: machine\nprotected: [secret\nlimits: 1\n", "line 3"),
        ("- secret\n", "the file isn't a group of settings"),
        ("where: secret\x07\n", "isn't valid YAML"),
        ("where: 2026-13-45\n", "isn't valid YAML"),
        ("where: !https://me:secret@example.com x\n", "line 1"),
    ],
)
def test_broken_yaml_says_the_line(text: str, says: str):
    for files in (text, "", ""), ("", text, ""), ("", ONE.replace("=", ": "), text):
        (problem,) = problems(files)
        assert says in problem
        assert "secret" not in problem
