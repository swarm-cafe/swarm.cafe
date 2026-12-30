"""The import of a project, with a scripted agent: what it hands in is tried for real."""

import json
import os
import shutil
import time
from collections.abc import Generator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml

from swarm_cafe.connectors.merge_requests import Needs, Refused
from swarm_cafe.home import write_whole
from swarm_cafe.projects.adding import Asked, CanBeAdded, Network
from swarm_cafe.projects.importing import Import, Imported, names_for, with_changes
from swarm_cafe.projects.secrets import has_a_known_secret
from swarm_cafe.projects.settings import with_value_at
from swarm_cafe.repo.git import Git
from swarm_cafe.runner.roles.importer import handed_in, raw
from swarm_cafe.settings import Repository, Tools
from swarm_cafe.store.versions import Chain
from tests.repo.conftest import Project
from tests.support.git_daemon import daemon
from tests.support.git_over_http import git_over_http
from tests.support.projects import Together, running
from tests.support.slow_remote import slowly
from tests.support.ssh import Ssh
from tests.support.swarms import CHECK, HAND_IN, HOLD, VERIFY, does, gives, own_gates, says

USUAL: dict[str, Any] = {
    "check": "cd shop\nsh check.sh",
    "verify": "cd shop\nsh verify.sh",
    "requirements": "Every merge needs a ticket number. Found in CONTRIBUTING.md",
}
BOTH: dict[str, list[str]] = {"shop": [], "api": []}  # what they need of each other
# a check that waits until there is a file `go`
HOLD_ON_DISK = "touch {0}/held; while [ ! -e {0}/go ]; do sleep 0.02; done"
POINTER = "version https://git-lfs.github.com/spec/v1\noid sha256:{}\nsize 5\n".format("ab" * 32)


@pytest.fixture
def there(tmp_path: Path) -> Generator[Together]:
    """Without a project, but with an account."""
    there = Together(tmp_path)
    there.sign_in()
    with running(there):
        yield there


def tries(**others: Any) -> str:
    """Hands this in, and is told what the two gates said."""
    return f'{gives("import.json", USUAL | others)}\nswarm try "$HOME/import.json"'


def project(there: Together, name: str = "shop", **files: str) -> Project:
    there.projects[name] = made = Project(there.root / name)
    made.save({"check.sh": CHECK, "verify.sh": VERIFY, **files}, "a check")
    return made


def failed(there: Together, name: str = "shop") -> str:
    """What you're told in the end."""
    there.until(lambda: there.states()[name] == "import_failed")
    return there.told()[-1]


def ready(there: Together, name: str = "shop") -> str:
    there.until(lambda: there.is_open(name))
    assert there.states()[name] == "ready"
    return next(text for text in reversed(there.told()) if name in text)


def everything(one: Project) -> tuple[str, str, str]:
    """All branches, tags and files of a repository."""
    return one.git("for-each-ref"), one.git("status", "--porcelain", "--ignored"), one.git("ls-files", "--stage")


# ---- it works -------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.3-1", "R9.3-6")
def test_ready_after_both_pass(there: Together):
    """You're told what each runs and how long it took, and then epics are built with that."""
    shop = project(there)
    there.imports(shop, script=tries(branch_prefix="feature/"))
    assert there.states() == {"shop": "importing"}
    said = ready(there)
    assert "sh check.sh" in said and "sh verify.sh" in said and said.count("took") == 2
    settings = there.home.project("shop").settings
    assert (settings / "gates" / "check").read_text() == "cd shop\nsh check.sh\n"
    assert "ticket number" in (settings / "requirements.md").read_text()
    assert there["shop"].settings.branch_prefix == "feature/"
    one = there["shop"]
    epic = one.epic(f"echo 1 > one\n{HAND_IN}")
    there.until(lambda: one.state(epic) == "done")
    assert "Swarm-" not in shop.git("log", "--format=%B") and "one" in shop.git("ls-files").split()


@pytest.mark.rule("R9.3-1")
def test_nothing_in_the_repositories_changed(there: Together):
    """What the agent changes there is never what is tried, and it gets nowhere."""
    shop = project(there)
    before = everything(shop)
    lines = (
        f"echo mine > shop/a.txt\necho mine > shop/more.txt\n{tries(check='cd shop\ngrep two a.txt\n! ls more.txt')}"
    )
    there.imports(shop, script=lines)
    ready(there)
    assert everything(shop) == before
    assert not (there.home.folder / "imports").exists() or not list((there.home.folder / "imports").iterdir())


@pytest.mark.rule("R9.3-1")
def test_a_gate_that_writes_into_the_repository_is_sent_back(there: Together):
    shop = project(there)
    writes = tries(check="cd shop\necho x > new.txt")
    itself = tries(check="echo more >> gates/check")
    there.imports(shop, script="\n".join([writes, itself, tries()]))
    ready(there)
    heard = there.heard_in_import("shop")
    assert "shop/new.txt" in heard and "gates/check" in heard and heard.count("work on a copy") == 2


@pytest.mark.rule("R9.3-1")
def test_a_gate_that_fails_and_writes_is_sent_back(there: Together):
    """Its tests can't be handed in as failing either, whichever of the two it is, until no gate changes anything."""
    shop = project(there, bad="yes")
    names = f'{gives("failing.json", {"tests": ["test_velvet"]})}\nswarm failing "$HOME/failing.json"'
    both = tries(verify="cd shop\necho x > late.txt; exit 1")
    lines = [tries(check="cd shop\necho x > new.txt; exit 1"), names, both, names, names]
    lines += [tries(check="true", verify="cd shop\necho x > last.txt; exit 1"), names]
    there.imports(shop, script="\n".join([*lines, tries(), names, names]))
    assert "test_velvet" in ready(there)
    heard = there.heard_in_import("shop")
    assert all(f"shop/{name}.txt" in heard for name in ("new", "late", "last"))
    assert heard.count("work on a copy, and try it again") == 3
    assert (there.home.project("shop").settings / "gates" / "verify").read_text() == "cd shop\nsh verify.sh\n"


def test_what_belongs_to_it_is_there(there: Together):
    """Its support files, its tools, and how long each may be silent."""
    shop = project(there)
    script = tries(
        check="sh gates/support/lint.sh",
        support={"lint.sh": "cd shop && sh check.sh\n"},
        tools={"setup": ["true"], "caches": {"LINT": "lint"}},
        silence_minutes={"verify": 45},
    )
    there.imports(shop, script=script)
    ready(there)
    settings = there["shop"].settings
    assert settings.tools.setup == ("true",) and settings.tools.caches == {"LINT": "lint"}
    assert settings.gates["verify"].silence.total_seconds() == 45 * 60


def test_what_is_wrong_with_the_file_is_no_correction(there: Together):
    shop = project(there)
    wrong = [tries(check=""), tries(tools={"base": 3}), tries(support={"../../x": "y"}), tries(branch_prefix="a b")]
    there.imports(shop, script="\n".join([*wrong * 2, tries()]))
    ready(there)
    heard = there.heard_in_import("shop")
    assert heard.count("Nothing is handed in yet") == 8 and "tools.base" in heard and "../../x" in heard


@pytest.mark.rule("R9.3-1")
def test_without_any_tests(there: Together):
    """The two run what there is, and you're told."""
    there.imports(project(there), script=tries(tests=False))
    assert "no tests" in ready(there)


# ---- it doesn't -----------------------------------------------------------------------------------------------------


def test_five_corrections_and_no_more(there: Together):
    shop = project(there)
    gives_up = "swarm give-up 'I tried make and ninja. A compiler for Fortran is missing'"
    there.imports(shop, script="\n".join([*[tries(check="echo no; exit 1")] * 8, gives_up]))
    said = failed(there)
    assert "I tried make and ninja. A compiler for Fortran is missing" in said and "Answer here" in said
    heard = there.heard_in_import("shop")
    assert heard.count("check failed") == 6 and heard.count("no corrections are left") == 3
    assert not (there.home.project("shop").settings / "gates" / "check").exists()


def test_an_agent_that_only_stops(there: Together):
    """It's reminded once. Then somebody else tries it, and after the third one you're told."""
    there.imports(project(there), script="true\nnext turn\ntrue")
    for _ in range(3):
        there.until(lambda: not there.tick())
        there.clock.ahead += there.minutes(6)
    assert "it stopped without" in failed(there)
    assert there.heard_in_import("shop").count("$ true") == 6


@pytest.mark.rule("R4.2-3", "R9.3-4")
def test_tests_that_fail_on_main(there: Together):
    """One epic with one story that names them. It's Ready at once, and nothing else starts."""
    shop = project(there, broken="yes")
    names = gives("failing.json", {"tests": ["test_velvet", "test_silk"]})
    there.imports(shop, script=f'{tries()}\n{names}\nswarm failing "$HOME/failing.json"\n')
    said = ready(there)
    assert "test_velvet" in said and "first epic" in said
    one = there["shop"]
    ((epic,),) = one.all("SELECT id FROM ticket WHERE level = 'epic'")
    stories = one.all("SELECT id FROM ticket WHERE epic = ? AND level = 'story'", epic)
    assert len(stories) == 1
    shown = one.core.shown(stories[0][0])
    assert shown is not None and "test_velvet" in shown.text and "test_silk" in shown.text
    there.until(lambda: one.state(epic) != "backlog")
    assert one.core.not_agreed(epic) is None
    other = one.agreed()
    for _ in range(40):
        there.tick()
    assert one.state(other) == "ready"
    one.cancel(epic)
    there.until(lambda: one.state(other) != "ready")


def test_failing_tests_have_to_fail_first(there: Together):
    """And the whole suite is always tried before that."""
    shop = project(there, bad="yes")
    names = f'{gives("failing.json", {"tests": ["test_velvet"]})}\nswarm failing "$HOME/failing.json"'
    there.imports(shop, script=f"{names}\n{tries(verify='cd shop\necho the whole suite; exit 1')}\n{names}\n{names}")
    ready(there)
    heard = there.heard_in_import("shop")
    assert "nothing has failed yet" in heard and "the whole suite" in heard


@pytest.mark.rule("R9.3-1")
def test_a_missing_tool_on_your_machine(there: Together):
    shop = project(there)
    needs = f"{tries(verify='no-such-tool')}\nswarm needs 'no-such-tool, from https://example.com/tool'"
    there.imports(shop, script=f"{needs}\nnext run\n{tries()}")
    said = failed(there)
    assert "https://example.com/tool" in said and "Install" in said and "Answer here" in said


@pytest.mark.rule("R9.3-1")
def test_nothing_is_missing_before_the_whole_suite_has_failed(there: Together):
    """Check runs in its container, so that it fails says nothing about your machine."""
    shop = project(there)
    needs = "swarm needs 'velvet, from https://example.com/velvet'"
    lines = [tries(check="exit 1"), needs, needs, tries(check="exit 1", verify="no-such-tool"), needs, needs]
    there.imports(shop, script="\n".join(lines))
    assert "https://example.com/velvet" in failed(there)
    heard = there.heard_in_import("shop")
    assert heard.count("verify wasn't tried yet") == 2 and heard.count("verify hasn't failed") == 1


ADDRESS = "postgres://me:velvet@{}/shop"


def test_a_secret_is_in_nothing_that_you_are_told(there: Together):
    """Whichever command it's handed in with. The database of a test on this machine has none."""
    shop, secret = project(there), ADDRESS.format("db.example.com")
    names = f'{gives("failing.json", {"tests": [secret]})}\nswarm failing "$HOME/failing.json"'
    lines = [tries(missing=[f"Is it {secret}?"]), names, f"swarm needs '{secret}'", f"swarm give-up '{secret}'"]
    own = f"export DB={ADDRESS.format('localhost:5432')} DB2={ADDRESS.format('127.0.0.1')}\ncd shop\nsh check.sh"
    there.imports(shop, script="\n".join([*lines, tries(check=own)]))
    ready(there)
    assert there.heard_in_import("shop").count("there is a password or a token in it") == 4
    assert "db.example.com" not in "".join(there.told())


@pytest.mark.parametrize("where", ["localhost.example.com", "localhost-2", "127.0.0.12", "localhost:x@example.com"])
def test_another_machine_is_not_this_one(where: str):
    assert has_a_known_secret(ADDRESS.format(where))


def test_your_answer_starts_it_again(there: Together):
    """The next agent knows all that you've said."""
    shop = project(there)
    script = f"swarm give-up 'No password'\nnext run\nswarm give-up 'No user'\nnext run\n{tries()}"
    there.imports(shop, script=script)
    for answer in ("Use the velvet one", "Silk is the user"):
        failed(there)
        there.asks(answer, there.thread_of("import_failed shop"))
        there.until(lambda: there.states()["shop"] != "import_failed")
    ready(there)
    last = there.requests_of_import("shop")[-1]
    assert "Use the velvet one" in last and "Silk is the user" in last and "No user" in last


def test_an_answer_while_the_swarm_was_off(there: Together):
    """Or right before it was."""
    there.imports(project(there), script=f"swarm give-up 'No password'\nnext run\n{tries()}")
    failed(there)
    message = there.post("Try it now", there.thread_of("import_failed shop"))
    there.outer.help.write(message)
    there.restart()
    ready(there)


def test_killed_in_the_middle(there: Together):
    """The next start begins again."""
    there.imports(project(there), script=f"{HOLD}\nnext run\n{tries()}")
    there.until_held()
    there.close()
    assert there.machine(None).left() == []
    there.open()
    assert there.states() == {"shop": "importing"}
    ready(there)
    assert len(there.requests_of_import("shop")) == 2


def test_it_waits_for_an_account(tmp_path: Path):
    there = Together(tmp_path)
    with running(there):
        there.imports(project(there), script=tries())
        there.until(lambda: "Settings, Accounts" in (there.shown("shop").why or ""))
        assert there.states() == {"shop": "importing"} and there.machine(None).begun == []
        there.sign_in()
        ready(there)


# ---- what the project requires --------------------------------------------------------------------------------------


@pytest.mark.rule("R9.3-6")
def test_only_missing_requirements_are_asked(there: Together):
    """Once, in the project's own chat, and it doesn't wait for that."""
    there.imports(project(there), script=tries(missing=["Who approves a merge?"]))
    ready(there)
    one = there["shop"]
    there.until(lambda: one.said("#general"))
    assert [(who, "Who approves a merge?" in text) for who, text in one.said("#general")] == [("Dev", True)]
    epic = one.epic(f"echo 1 > one\n{HAND_IN}")
    there.until(lambda: one.state(epic) == "done")
    there.restart()
    there.tick()
    assert len(there["shop"].said("#general")) == 1


@pytest.mark.rule("R9.3-6")
def test_the_agent_is_told_what_github_requires(there: Together, monkeypatch: pytest.MonkeyPatch):
    """Of each repository, and each time it's imported. When GitHub doesn't say it, the import goes on without."""
    shop, api, web = project(there), project(there, "api"), project(there, "web")
    needs = Needs(2, ("lint",), False, False, frozenset({"rebase"}), known=True)

    def asked(_: Network, address: str, branch: str) -> Needs | None:
        if address == web.address:
            raise Refused("Not Found")
        return needs if address == shop.address else None

    last = tries(verify="cd api\nsh check.sh", needs={**BOTH, "web": []})
    there.imports(shop, script=f"{tries()}\nnext run\n{last}")
    monkeypatch.setattr(Network, "needs", asked)
    ready(there)
    with there.adding(api) as found:
        repository = replace(found.repositories[0], name="web", address=web.address)
        both = CanBeAdded((*found.repositories, repository), (None, None))
    there.outer.extended("shop", both)
    there.until(lambda: len(there.requests_of_import("shop")) == 2 and len(there.shown("shop").repositories) == 3)
    for request in there.requests_of_import("shop"):
        said = request.partition("## What GitHub requires")[2]
        assert f"main of {shop.address} requires 2 approvals and the check lint" in said
        assert "belongs into the requirements" in said
        assert api.address not in said and web.address not in said


@pytest.mark.rule("R9.3-6")
def test_requirements_are_learned_from_what_you_say_on_an_epic(there: Together):
    """The product manager answers there, and tags the dev lead."""
    there.imports(project(there), script=tries())
    ready(there)
    one = there["shop"]
    epic = one.written()
    adds = 'swarm require "Velvet approves each merge" --source "the owner"'
    tags = f"swarm message {{here}} \"$(printf '@dev Velvet approves\\n\\n```sh\\n{adds}\\n```\\n')\""
    one.you(f"#{epic}", f"Velvet approves each merge\n\n{says({'agreed': False})}\n\n{does(tags)}\n")
    file = there.home.project("shop").settings / "requirements.md"
    there.until(lambda: "Velvet approves each merge (the owner)" in file.read_text())
    (session,) = one.sessions("Pam")
    assert "tag the dev_lead" in " ".join(one.told_in(session)[0].split())


@pytest.mark.rule("R9.3-6")
def test_requirements_are_learned_from_a_refused_merge(there: Together):
    """The dev lead hears of it, and adds what you say. From then on it's in the work of all."""
    shop = project(there)
    there.imports(shop, script=tries())
    ready(there)
    hook = shop.path / ".git" / "hooks" / "pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho 'protected branch: velvet has to approve' >&2\nexit 1\n")
    hook.chmod(0o755)
    one = there["shop"]
    epic = one.epic(f"echo 1 > one\n{HAND_IN}")

    def told() -> str:
        return "".join(one.told_in(one.sessions("Dev")[0]))

    there.until(lambda: one.state(epic) == "blocked" and one.sessions("Dev") and told())
    assert "velvet has to approve" in told()
    right = "swarm require 'Velvet approves each merge' --source 'the owner, on epic 1'"
    token = "swarm require 'Velvet approves with ghp_abcdefghijklmnopqrstuvwx' --source 'the owner'"
    lines = f"swarm require 'Velvet approves each merge'\n{token}\n{right}"
    one.you(f"#{epic}", f"@dev Velvet approves them\n{does(lines)}\n")
    file = there.home.project("shop").settings / "requirements.md"
    there.until(lambda: "Velvet approves each merge (the owner, on epic 1)" in file.read_text())
    assert "ticket number" in file.read_text() and file.read_text().count("Velvet") == 1
    assert "ghp_" not in Git(there.home.settings / ".git").run("log", "-p").decode()
    assert any("there is a password or a token in it" in one.heard_in(run) for run in one.sessions("Dev"))
    hook.unlink()
    other = one.epic(f"echo 2 > two\n{HAND_IN}")
    there.until(lambda: one.state(other) == "done")
    assert "Velvet approves each merge" in one.requests(one.tasks(other)[0])[0]


# ---- what is changed meanwhile --------------------------------------------------------------------------------------

THREE = "- One (a.md)\n- Two (b.md)\n- Three (c.md)"


@pytest.mark.parametrize(
    ("found", "before", "now", "wanted"),
    [
        ("A\nB", "A", "A", "A B"),  # nobody changed anything
        ("B", "A", "A", "B"),  # it was left out on purpose
        ("A\nB", "A", "A\nC", "A C B"),
        ("X\nY", "A", "A\nC\nD", "X Y C D"),
        ("A\nB\nC", "A\nB", "A\nB2", "A B2 C"),
        ("A\nB\nC", "A\nB", "B", "B C"),
        ("A\nB", "A", "", "B"),
        ("A", "", "A\nC", "A C"),
        ("A\n\nB", "A", "C\nA", "A  B C"),
    ],
)
def test_requirements_that_were_changed_stay(found: str, before: str, now: str, wanted: str):
    """Also when it's killed right after it, and saved once more."""
    once = with_changes(found, before, now)
    assert once.splitlines() == wanted.split(" ")
    assert with_changes(found, before, once) == once


def test_what_was_handed_in_can_be_handed_in_again():
    tools = {"base": "debian", "setup": ["install jq"], "caches": {"CARGO_HOME": "cargo"}}
    quiet = {"check": 5, "verify": 45}
    given: dict[str, Any] = USUAL | {"support": {"one.sh": "echo 1\n"}, "tools": tools, "silence_minutes": quiet}
    given |= {"missing": ["Who?"], "tests": False, "branch_prefix": "feature/", "needs": {"a": ["b"], "b": []}}
    there = raw(json.dumps(given))
    silence = {gate: timedelta(minutes=minutes) for gate, minutes in quiet.items()}
    of_tools = Tools("debian", ("install jq",), {"CARGO_HOME": "cargo"})
    found = Imported(there.check, there.verify, there.support, of_tools, silence, there.requirements, ("Who?",))
    assert json.loads(handed_in(replace(found, branch_prefix="feature/", has_tests=False, needs=there.needs))) == given
    assert raw(handed_in(found)).branch_prefix is None


@pytest.mark.rule("R9.3-6", "R9.4-1")
def test_requirements_that_come_while_it_is_imported_again(there: Together):
    """From the dev lead and by hand, as does everything else that you change in the settings."""
    more = tries(requirements=f"{THREE}\n- Four (d.md)", verify="cd api\nsh check.sh", needs=BOTH)
    there.imports(project(there), script=f"{tries(requirements=THREE)}\nnext run\n{HOLD}\n{more}")
    ready(there)
    there.extends("shop", project(there, "api"))
    there.until_held()
    settings, one = there.home.project("shop").settings, there["shop"]
    file = settings / "requirements.md"
    one.you("#general", f"@dev Velvet approves\n{does("swarm require 'Velvet approves' --source 'the owner'")}\n")
    there.until(lambda: "Velvet" in file.read_text())
    file.write_text(file.read_text().replace("- One (a.md)\n", "").replace("Two (b.md)", "Two, but not on Friday"))
    text = (settings / "project.yaml").read_text()
    text = with_value_at(with_value_at(text, ("approval",), "owner"), ("branch_prefix",), "mine/")
    (settings / "project.yaml").write_text(text)
    there.let_go()
    there.until(lambda: len(there.shown("shop").repositories) == 2 and there.is_open("shop"))
    lines = ["- Three (c.md)", "- Velvet approves (the owner)", "- Four (d.md)", "- Two, but not on Friday"]
    assert file.read_text().splitlines() == lines
    assert (there["shop"].settings.approval, there["shop"].settings.branch_prefix) == ("owner", "mine/")
    assert len(there.requests_of_import("shop")) == 2  # nobody had to look at it again


def test_a_prefix_that_you_choose_while_it_is_imported(there: Together):
    there.imports(project(there), script=f"{HOLD}\n{tries(branch_prefix='feature/')}")
    there.until_held()
    file = there.home.project("shop").settings / "project.yaml"
    file.write_text(with_value_at(file.read_text(), ("branch_prefix",), "mine/"))
    there.let_go()
    ready(there)
    assert there["shop"].settings.branch_prefix == "mine/"


@pytest.mark.rule("R9.4-4")
def test_an_epic_changes_the_gates_while_it_is_imported_again(there: Together):
    """The next agent brings both together, and what comes of it is tried before it's saved."""
    known = there.home.project("shop").importing.known
    last = tries(check="cd shop\nsh check.sh\ntest -e a.txt # both", needs=BOTH)
    both = f"cat {known}/gates/check {known}/import.json\n{last}"
    script = f"{tries()}\nnext run\n{HOLD}\n{tries(check='cd shop\nsh check.sh # again', needs=BOTH)}\nnext run\n{both}"
    there.imports(project(there), script=script)
    ready(there)
    there.extends("shop", project(there, "api"))
    there.until_held()
    one = there["shop"]
    epic = one.epic(f"echo '# of the epic' >> ../gates/check\n{HAND_IN}", repositories=["gates"])
    there.until(lambda: one.state(epic) == "done")
    gates = there.home.project("shop").settings / "gates"
    assert "# of the epic" in (gates / "check").read_text()
    there.let_go()
    there.until(lambda: len(there.shown("shop").repositories) == 2 and there.is_open("shop"))
    assert (gates / "check").read_text() == "cd shop\nsh check.sh\ntest -e a.txt # both\n"
    _, second, third = there.requests_of_import("shop")
    assert "What was found before" not in second
    assert "What was found before" in third and "\n- `check`\n\nStart" in third
    heard = there.heard_in_import("shop")
    assert "# of the epic" in heard and "sh check.sh # again" in heard and heard.count("The project is imported") == 3


@pytest.mark.parametrize("later", [False, True])
def test_gates_that_change_right_before_it_is_saved(there: Together, monkeypatch: pytest.MonkeyPatch, later: bool):
    """Nothing of the project runs any more then. It works on while they're brought together."""
    settings, real, seen = there.home.project("shop").settings, Import.save, list[str]()

    def save(self: Import, holder: str, chain: Chain) -> None:
        if self.new is not later and not seen:
            seen.append("changed")
            write_whole(settings / "gates" / "gates.yaml", "check: {silence_minutes: 7}\n", 0o644)
        real(self, holder, chain)

    monkeypatch.setattr(Import, "save", save)
    more: dict[str, Any] = {"needs": BOTH} if later else {}
    last = tries(silence_minutes={"check": 7, "verify": 8}, **more)
    first = f"{tries()}\nnext run\n" if later else ""
    there.imports(project(there), script=f"{first}{tries(**more)}\nnext run\n{HOLD}\n{last}")
    if later:
        ready(there)
        there.extends("shop", project(there, "api"))
    there.until_held()
    assert "silence_minutes: 7" in (settings / "gates" / "gates.yaml").read_text()
    assert there.states() == {"shop": "ready" if later else "importing"} and there.is_open("shop") is later
    assert not (settings / "gates" / "verify").exists() or later
    there.let_go()
    there.until(lambda: len(there.shown("shop").repositories) == 1 + later and there.is_open("shop"))
    text = yaml.safe_load((settings / "gates" / "gates.yaml").read_text())
    assert (text["check"]["silence_minutes"], text["verify"]["silence_minutes"]) == (7, 8)
    assert "`gates.yaml`\n\nStart" in there.requests_of_import("shop")[-1]
    assert sum("import" in told and "couldn't" in told for told in there.told()) == 0


def test_repositories_that_you_change_while_it_is_imported_again(there: Together):
    """What you wrote stays, and it's tried with them too."""
    all_three = tries(check="test -e web/a.txt && test -e api/a.txt && test -e shop/a.txt", needs={**BOTH, "web": []})
    there.imports(project(there), script=f"{tries()}\nnext run\n{HOLD}\n{tries(needs=BOTH)}\nnext run\n{all_three}")
    ready(there)
    there.extends("shop", project(there, "api"))
    there.until_held()
    web, file = project(there, "web"), there.home.project("shop").settings / "project.yaml"
    its = yaml.safe_load(file.read_text())["repositories"]
    changed = [its[0] | {"merge": "commit"}, its[0] | {"name": "web", "address": web.address}]
    file.write_text(with_value_at(file.read_text(), ("repositories",), changed))
    there.let_go()
    there.until(lambda: len(there.shown("shop").repositories) == 3 and there.is_open("shop"))
    found = yaml.safe_load(file.read_text())["repositories"]
    assert [(one["name"], one["merge"]) for one in found][:2] == [("shop", "commit"), ("web", "rebase")]
    assert found[2]["name"] == "api" and len(there.requests_of_import("shop")) == 3
    assert "Its repositories were changed" in there.requests_of_import("shop")[-1]


@pytest.mark.rule("R7.4-11")
def test_what_the_repositories_need_of_each_other(there: Together):
    """It's asked for when there are several, checked, saved, and learned again with the next one."""
    first = f"{tries()}\n{tries(needs={'shop': ['api']})}\n{tries(needs={'shop': ['api'], 'api': ['shop']})}"
    needs = {"shop": ["api"], "api": []}
    more = {"shop": ["api"], "api": ["prices"], "prices": []}
    script = f"{first}\n{tries(needs={**needs, 'web': []})}\n{tries(needs=needs)}\nnext run\n{tries(needs=more)}"
    there.imports(project(there), project(there, "api"), name="shop", script=script)
    said = ready(there)
    heard = there.heard_in_import("shop")
    assert "needs: say which other repositories shop and api needs" in heard
    assert "needs: say which other repositories api needs" in heard and "That is a circle" in heard
    assert "needs.web: there is no such repository, only shop, api" in heard
    assert "merged in this order: api, shop." in said and "- `shop`: needs `api`" in said
    file = there.home.project("shop").settings / "project.yaml"
    assert [one["needs"] for one in yaml.safe_load(file.read_text())["repositories"]] == [["api"], []]
    assert there["shop"].settings.needs == {"shop": ("api",), "api": ()}
    assert "What is known about what they need" not in there.requests_of_import("shop")[0]
    there.extends("shop", project(there, "prices"))
    there.until(lambda: len(there.shown("shop").repositories) == 3 and there.is_open("shop"))
    again = there.requests_of_import("shop")[-1]
    assert "- `shop`: needs `api`\n- `api`: needs no other one\n- `prices`: nobody has said" in again
    assert there["shop"].settings.needs == {"shop": ("api",), "api": ("prices",), "prices": ()}


def test_needs_that_you_change_while_it_is_imported_again(there: Together):
    """The next agent is told them, and nothing of yours is lost."""
    script = f"{tries()}\nnext run\n{HOLD}\n{tries(needs=BOTH)}\nnext run\n{tries(needs=BOTH | {'shop': ['api']})}"
    there.imports(project(there), script=script)
    ready(there)
    there.extends("shop", project(there, "api"))
    there.until_held()
    file = there.home.project("shop").settings / "project.yaml"
    its = yaml.safe_load(file.read_text())["repositories"]
    file.write_text(with_value_at(file.read_text(), ("repositories",), [its[0] | {"needs": []}]))
    there.let_go()
    there.until(lambda: len(there.shown("shop").repositories) == 2 and there.is_open("shop"))
    assert there["shop"].settings.needs == {"shop": ("api",), "api": ()}


# ---- other repositories ---------------------------------------------------------------------------------------------


@pytest.mark.rule("R9.3-1")
def test_an_adopted_repository_is_used_as_it_is(there: Together):
    shop = project(there, **own_gates())
    before = everything(shop)
    there.imports(shop, script=f"{tries()}\n{tries(check='', verify='')}")
    said = ready(there)
    assert "just check" in said and "just verify" in said
    assert "the repository is adopted" in there.heard_in_import("shop")
    gates = there.home.project("shop").settings / "gates"
    assert not (gates / "check").exists() and not (gates / "verify").exists()
    assert everything(shop) == before and there.shown("shop").repositories[0].adopted


@pytest.mark.rule("R9.3-1", "R9.3-5")
def test_a_repository_is_added_later(there: Together):
    """The project works on until it's done."""
    there.imports(
        project(there), script=f"{tries()}\nnext run\n{HOLD}\n{tries(verify='cd api\nsh check.sh', needs=BOTH)}"
    )
    ready(there)
    api = project(there, "api")
    there.extends("shop", api)
    there.until_held()
    one = there["shop"]
    epic = one.epic(f"echo 1 > one\n{HAND_IN}")
    there.until(lambda: one.state(epic) == "done")
    assert [one.name for one in there.shown("shop").repositories] == ["shop"]
    there.let_go()
    there.until(lambda: len(there.shown("shop").repositories) == 2 and there.is_open("shop"))
    assert there.states() == {"shop": "ready"}
    assert (there.home.project("shop").settings / "gates" / "verify").read_text() == "cd api\nsh check.sh\n"
    one = there["shop"]
    assert one.state(epic) == "done"
    other = one.epic(f"echo 1 > shop/two\n{HAND_IN}")
    there.until(lambda: one.state(other) == "done")


def written(there: Together, address: str, needs: str = "[]") -> str:
    """The repositories of a project as you could write them, with what has a default left out."""
    text = f"""\
repositories:
  # the shop itself
  - name: shop  # not the old one
    address: {address}  # on this machine
    # nothing yet
    needs: {needs}
# until here
"""
    file = there.home.project("shop").settings / "project.yaml"
    own = yaml.safe_load(file.read_text())
    others = yaml.safe_dump({key: value for key, value in own.items() if key not in ("repositories", "protected")})
    file.write_text(f"protected: &none []  # none\n{text}{others}")
    return file.read_text()


@pytest.mark.rule("R9.3-5")
def test_your_comments_stay_when_a_repository_is_added(there: Together):
    """Only the new one is written, and all other lines stay as you wrote them."""
    there.imports(project(there), script=f"{tries()}\nnext run\n{tries(needs=BOTH)}")
    ready(there)
    before = written(there, there.projects["shop"].address)
    api = project(there, "api")
    there.extends("shop", api)
    there.until(lambda: len(there.shown("shop").repositories) == 2 and there.is_open("shop"))
    new = f"  - name: api\n    address: {api.address}\n    branch: main\n    merge: rebase\n    needs: []\n"
    after = (there.home.project("shop").settings / "project.yaml").read_text()
    assert after == before.replace("# until here\n", f"{new}# until here\n")


def test_repositories_that_are_written_in_a_way_that_cannot_be_changed(there: Together):
    """Nothing in the file changes, you're told what to do, and after that it goes on."""
    there.imports(project(there), script=f"{tries()}\nnext run\n{tries(needs=BOTH)}")
    ready(there)
    address = there.projects["shop"].address
    before = written(there, address, needs="*none")
    there.extends("shop", project(there, "api"))
    there.until(lambda: any("Answer here" in text for text in there.told()))
    said = there.told()[-1]
    assert "`repositories` in project.yaml" in said and "without & and *" in said and "works on as before" in said
    assert (there.home.project("shop").settings / "project.yaml").read_text() == before
    written(there, address)
    there.asks("I've changed it", there.thread_of("import_failed shop"))
    there.until(lambda: len(there.shown("shop").repositories) == 2 and there.is_open("shop"))


def test_one_that_is_added_later_and_cannot_be_imported(there: Together):
    """The project stays as it is, and your answer tries it again."""
    there.imports(project(there), script=f"{tries()}\nnext run\nswarm give-up 'No'\nnext run\n{tries(needs=BOTH)}")
    ready(there)
    there.extends("shop", project(there, "api"))
    there.until(lambda: any("Answer here" in text for text in there.told()))
    assert there.is_open("shop") and there.states() == {"shop": "ready"}
    there.restart()
    there.until(lambda: not there.tick())
    assert [one.name for one in there.shown("shop").repositories] == ["shop"]
    there.asks("Again", there.thread_of("import_failed shop"))
    there.until(lambda: len(there.shown("shop").repositories) == 2 and there.is_open("shop"))


def test_two_repositories_with_the_same_name(there: Together):
    """The second one is called differently, and neither is over the other."""
    for folder in ("a", "b"):
        (there.root / folder).mkdir()
    one, other = project(there, "a/api", which="a"), project(there, "b/api", which="b")
    given = [Asked(one.address.removesuffix("/.git"), None), Asked(other.address.removesuffix("/.git"), "main")]
    assert names_for(given, ()) == ("api", "api-2")
    assert names_for(given, ("api", "api-2")) == ("api-3", "api-4")
    check = "test $(cat api/which) = a && test $(cat api-2/which) = b"
    there.imports(one, other, name="shop", script=tries(check=check, verify=check, needs={"api": [], "api-2": []}))
    ready(there)
    assert [one.name for one in there.shown("shop").repositories] == ["api", "api-2"]


# ---- the first fetch ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("later", [False, True])
def test_a_repository_that_is_refused_leaves_nothing(there: Together, monkeypatch: pytest.MonkeyPatch, later: bool):
    if later:
        there.imports(project(there), script=tries())
        ready(there)
    program = shutil.which
    monkeypatch.setattr("shutil.which", lambda name: None if name == "git-lfs" else program(name))
    files = {".gitattributes": "*.png filter=lfs\n", "one.png": POINTER}
    pictures = project(there, "pictures", **files)
    if later:
        there.extends("shop", pictures)
    else:
        there.imports(pictures, name="pictures")
    there.until(lambda: any("sudo apt install git-lfs" in text for text in there.told()))
    there.until(lambda: "pictures" not in there.states())
    assert there.states() == ({"shop": "ready"} if later else {})
    assert not (there.home.settings / "pictures").exists() and not (there.home.folder / "projects/pictures").exists()
    assert not list((there.home.folder / "imports").glob("*"))
    if later:
        assert [one.name for one in there.shown("shop").repositories] == ["shop"]
    said = there.told()
    if later:  # tried once more, it's refused once more, and you're told once more
        there.extends("shop", pictures)
    else:
        there.imports(pictures, name="pictures")
    there.until(lambda: len(there.told()) > len(said))
    there.until(lambda: not there.tick())
    assert there.told() == [*said, said[-1]]


@pytest.mark.parametrize("later", [False, True])
def test_lfs_that_the_server_doesnt_have(there: Together, monkeypatch: pytest.MonkeyPatch, later: bool):
    """You're told what the server said, and nothing is left behind."""
    if later:
        there.imports(project(there), script=tries())
        ready(there)
    ssh = Ssh(there.root)
    monkeypatch.setenv("PATH", f"{ssh.programs}{os.pathsep}{os.environ['PATH']}")
    pictures = project(there, "pictures", **{".gitattributes": "*.png filter=lfs\n", "one.png": POINTER})
    (there.root / "server").mkdir()
    behind = there.root / "server" / "shop.git"  # as the stand-in for its program wants it
    pictures.git("clone", "--quiet", "--bare", str(pictures.path), str(behind))
    found = CanBeAdded((Repository("pictures", f"git@example.com:{behind}", "main", "rebase"),), (None,))
    with git_over_http(there.root / "server", "a-token") as server:
        server.files_fail = 404
        ssh.has_lfs(server)
        if later:
            there.outer.extended("shop", found)
        else:
            there.outer.added(found, "pictures")
        there.until(lambda: any("batch response" in text for text in there.told()))
        there.until(lambda: "pictures" not in there.states() and not list((there.home.folder / "imports").glob("*")))
        assert any("/info/lfs/objects/batch" in asked for asked in server.asked)
    said = there.told()[-1]
    assert "Repository or object not found" in said and ("works on as before" if later else "isn't added") in said
    assert there.states() == ({"shop": "ready"} if later else {})
    assert not (there.home.settings / "pictures").exists() and not (there.home.folder / "projects/pictures").exists()
    if later:
        assert [one.name for one in there.shown("shop").repositories] == ["shop"]


def test_a_large_repository_without_partial_fetch(there: Together, monkeypatch: pytest.MonkeyPatch):
    """It has as long as it needs, while something of it comes."""
    monkeypatch.setattr("swarm_cafe.projects.importing.SILENCE", 1.0)
    shop = project(there)
    (shop.path / "big").write_bytes(os.urandom(600_000))
    shop.git("add", "--all")
    shop.git("commit", "--quiet", "-m", "One big file")
    with slowly(shop.address, 0.08) as address:
        there.script("shop", tries())
        found = CanBeAdded((Repository("shop", address, "main", "rebase"),), (None,))
        begun = time.monotonic()
        there.outer.added(found, "shop")
        there.until(lambda: there.requests_of_import("shop"))
        assert time.monotonic() - begun > 2
        ready(there)


def test_a_fetch_that_stands_still_is_tried_again(there: Together, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("swarm_cafe.projects.importing.SILENCE", 1.0)
    shop = project(there)
    (shop.path / "big").write_bytes(os.urandom(300_000))
    shop.git("add", "--all")
    shop.git("commit", "--quiet", "-m", "One big file")
    with slowly(shop.address, 0.0, stops_after=100_000) as address:
        there.outer.added(CanBeAdded((Repository("shop", address, "main", "rebase"),), (None,)), "shop")
        there.until(lambda: "nothing for 1 seconds" in (there.shown("shop").why or ""))
        assert there.states() == {"shop": "importing"}


def test_a_remote_that_is_away(there: Together):
    """That passes, so it's tried again."""
    shop = project(there)
    its = str(shop.path / ".git")
    with there.adding(shop) as found:
        daemon().gone.add(its)
        there.script("shop", tries())
        there.outer.added(found, "shop")
    there.until(lambda: "can't be reached" in (there.shown("shop").why or ""))
    daemon().gone.discard(its)
    assert there.states() == {"shop": "importing"}
    there.clock.ahead += there.minutes(6)
    ready(there)


# ---- it ends early --------------------------------------------------------------------------------------------------


def test_archived_while_it_is_imported(there: Together):
    """Unarchived, it begins again."""
    there.imports(project(there), script=f"{HOLD}\nnext run\n{HOLD}\nnext run\n{tries()}")
    there.until_held()
    there.outer.archive("shop")
    there.until(lambda: not there.tick())
    assert there.machine(None).left() == [] and there.states() == {"shop": "archived"}
    assert there.outer.unarchive("shop") is None
    there.until_held()
    there.outer.archive("shop")
    there.outer.delete("shop", "shop")
    there.until(lambda: there.states() == {})
    assert not list((there.home.folder / "imports").glob("*")) and not there.home.project("shop").folder.exists()


@pytest.mark.parametrize("runs", [False, True], ids=["afterwards", "while it is imported"])
def test_its_images_go_with_the_project(there: Together, *, runs: bool):
    """Also the one that only its import has needed."""
    shop, own = project(there), {"setup": ["true"]}
    script = tries(check="exit 1", tools={"setup": ["false"]})
    script += "\n" + tries(check="sleep 600" if runs else "true", tools=own)
    there.imports(shop, script=script)
    if runs:
        there.until(lambda: len(there.machine("shop").built) == 2 and there.machine(None).left())
    else:
        ready(there)
        assert len(there.machine("shop").built) == 2  # the project has the one that its import has built
    there.outer.archive("shop")
    there.until(lambda: not there.tick())
    assert there.machine("shop").built == [] and there.machine(None).left() == []
    there.outer.delete("shop", "shop")
    there.until(lambda: there.states() == {})
    assert there.machine("shop").built == []
    assert not [tools for tools in there.machine(None).built if tools.setup in (("true",), ("false",))]


def test_a_check_of_the_import_outlives_the_loop_of_its_project(there: Together):
    """Whose containers are removed when it ends."""
    there.imports(
        project(there), script=f"{tries()}\nnext run\n{tries(check=HOLD_ON_DISK.format(there.root), needs=BOTH)}"
    )
    ready(there)
    there.extends("shop", project(there, "api"))
    there.until((there.root / "held").exists)
    there.machine("shop").clean()
    (there.root / "go").touch()
    there.until(lambda: len(there.shown("shop").repositories) == 2 and there.is_open("shop"))
    assert "couldn't run" not in there.heard_in_import("shop")


def test_it_knows_nothing_of_another_project(there: Together):
    there.add("velvet")
    there.restart()
    there.imports(project(there), script=tries())
    ready(there)
    (request,) = there.requests_of_import("shop")
    assert "velvet" not in request and "`shop`" in request
    room = next(one for one in there.machine(None).rooms if one.name.startswith("importer"))
    for mount in room.mounts:
        assert "velvet" not in str(mount.source) and not there.home.settings.is_relative_to(mount.source)


def test_a_sign_in_is_never_in_what_it_leaves(there: Together):
    """Also when the agent hands it in."""
    there.imports(project(there), script=tries(requirements='Sign in with a "secret" of Ada, says CONTRIBUTING.md'))
    ready(there)
    for file in there.home.settings.rglob("*"):
        if file.is_file():
            assert b'a "secret" of Ada' not in file.read_bytes(), file
    Git(there.home.settings / ".git").run("fsck")
    assert json.dumps(there.told()).count("of Ada") == 0
