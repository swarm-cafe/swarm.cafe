"""`#help` and its assistant, with a scripted agent."""

import json
import os
import threading
from collections.abc import Generator, Sequence
from pathlib import Path

import pytest
import yaml

from swarm_cafe.chat import search
from swarm_cafe.chat.chat import Place
from swarm_cafe.connectors.merge_requests import Needs
from swarm_cafe.core.inputs import NotAllowed
from swarm_cafe.packaged import docs
from swarm_cafe.projects.help import leave
from swarm_cafe.projects.projects import Projects
from swarm_cafe.projects.secrets import looks_like_a_secret
from swarm_cafe.projects.store import Refusal
from swarm_cafe.settings import Repository
from tests.repo.conftest import Project
from tests.support.projects import Together, running, together
from tests.support.swarms import does, team

TOKEN = "sk-ant-oat01-" + "aB3dE5fG7h" * 5


@pytest.fixture
def there(tmp_path: Path) -> Generator[Together]:
    with together(tmp_path, "shop") as swarm:
        yield swarm


@pytest.fixture
def alone(tmp_path: Path) -> Generator[Together]:
    """Without a project, but with an account."""
    there = Together(tmp_path)
    there.sign_in()
    with running(there):
        yield there


def answered(there: Together, text: str, thread: int | None = None) -> str:
    """What is written in this thread after what you say."""
    message = there.asks(text, thread)
    there.until(lambda: len(there.thread(thread or message)) > (0 if thread is None else 2) + 1)
    return there.thread(thread or message)[-1][1]


def requests(there: Together) -> str:
    """All that was ever said to the assistant's model."""
    return "".join(file.read_text() for file in there.home.help.rglob("*.jsonl"))


# ---- every message gets an answer -----------------------------------------------------------------------------------


@pytest.mark.rule("R2.1-10", "R3.1-4", "R5.1-5")
@pytest.mark.parametrize("text", ["What is an epic?", "@human I only talk to myself", "What does @coder do?", "Thanks"])
def test_every_message_is_answered(alone: Together, text: str):
    first = alone.asks(text)
    alone.until(lambda: len(alone.thread(first)) == 2)
    assert alone.thread(first)[0] == ("human", text)
    assert alone.thread(first)[1] == ("assistant", "Fine")
    second = alone.asks("And now?", first)
    alone.until(lambda: len(alone.thread(first)) == 4)
    assert second != first
    alone.restart()
    alone.until(lambda: not alone.tick())
    assert len(alone.thread(first)) == 4


def test_one_that_was_written_when_it_was_killed(alone: Together):
    """The next start answers it, once."""
    message = alone.asks(f"Slowly\n{does('sleep 60')}")
    alone.until(lambda: alone.machine(None).left())
    alone.close()
    alone.open()
    with alone.shared.store.transaction() as con:
        ends = [row[0] for row in con.execute("SELECT how FROM run WHERE chat = 'session' ORDER BY id")]
    assert ends[0] == "interrupted" and message in [one.id for one in alone.outer.help.chat.messages(Place("help"))]


def test_one_that_it_cannot_answer(alone: Together):
    """You're told why, once."""
    fails = does('fail {"code": -32603, "message": "Broken"}')
    message = alone.asks(f"What is it?\n{fails}")

    runs = alone.machine(None).jobs
    for tries in range(2, 4):
        alone.until(lambda: not alone.tick())
        alone.clock.ahead += alone.minutes(6)
        alone.until(lambda tries=tries: len(runs) == tries)
    alone.until(lambda: len(alone.thread(message)) > 1)
    ((_, text),) = alone.thread(message)[1:]
    assert "I couldn't answer this" in text and "the agent broke" in text


@pytest.mark.rule("R3.1-4", "R11.2-6")
def test_without_an_account_code_answers(tmp_path: Path):
    there = Together(tmp_path)
    with running(there):
        there.until(lambda: there.told())
        (told,) = there.told()
        assert "Sign in under Settings, Accounts" in told
        message = there.asks("What is an epic?")
        there.until(lambda: len(there.thread(message)) == 2)
        assert there.thread(message)[1][0] == "assistant"
        assert "no account is connected" in there.thread(message)[1][1]
        assert "Settings, Accounts" in there.thread(message)[1][1]
        assert there.machine(None).begun == []  # no agent was started
        there.restart()
        there.tick()
        assert len(there.told()) == 3  # nothing is said twice
        there.sign_in()
        there.until(lambda: len(there.thread(message)) == 3)  # and now it's answered
        assert there.thread(message)[2] == ("assistant", "Fine")


def test_an_account_that_is_used_up(alone: Together):
    """The same, and it goes on once something else is saved."""
    alone.home.save_sign_in("scripted", "used-up")
    used_up = {"code": -32003, "message": "You've hit your session limit"}
    message = alone.asks(f"What is it?\n{does(f'fail {json.dumps(used_up)}\nswarm reply {{here}} Back')}")
    alone.until(lambda: len(alone.thread(message)) == 2)
    assert "is used up" in alone.thread(message)[1][1]
    runs = len(alone.machine(None).jobs)
    for _ in range(20):
        alone.tick()
    assert len(alone.machine(None).jobs) == runs
    alone.sign_in()
    alone.until(lambda: len(alone.thread(message)) == 3)
    assert alone.thread(message)[2][1] == "Back"


# ---- secrets --------------------------------------------------------------------------------------------------------


@pytest.mark.rule("R2.1-10")
def test_a_token_is_never_passed_on(alone: Together):
    said = answered(alone, f"Use this one please: {TOKEN} for claude")
    assert "Replace it" in said and "Settings, Accounts" in said
    assert answered(alone, "What did I say?") == "Fine"
    for file in alone.home.root.rglob("*"):
        if file.is_file():
            assert TOKEN.encode() not in file.read_bytes(), file
    messages = [text for _, text in alone.shared.help()]
    assert any(text == "Use this one please: ••• for claude" for text in messages)


def test_no_letter_has_a_token_in_it(alone: Together, monkeypatch: pytest.MonkeyPatch):
    """The swarm can be off for long, and then it stays there. So it's taken out before anything is written."""
    alone.close()
    given, seen, fsync = alone.post(f"Use this one please: {TOKEN} for claude"), list[bytes](), os.fsync

    def written(file: int) -> None:
        fsync(file)
        seen.extend(one.read_bytes() for one in alone.home.root.rglob("*") if one.is_file())

    with monkeypatch.context() as patched:
        patched.setattr(os, "fsync", written)
        leave(alone.home, given)
    assert any("•••".encode() in one for one in seen) and not any(TOKEN.encode() in one for one in seen)
    alone.open()
    alone.until(lambda: any("Replace it" in text for _, text in alone.shared.help()))
    assert ("human", "Use this one please: ••• for claude") in alone.shared.help()
    alone.until(lambda: not alone.tick())
    assert TOKEN not in requests(alone) and alone.machine(None).jobs == []  # code has answered it


@pytest.mark.parametrize(
    "text",
    [
        TOKEN,
        "ghp_" + "a1B2" * 9,
        "github_pat_" + "a1B2_" * 12,
        "glpat-" + "x1Y2z3" * 4,
        "https://me:s3cret@example.com/shop",
        "my password is hunter2hunter",
        "password: hunter2",
        "token=abcDEF123456",
        "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----",
        "try Zx81kLmQ9vBn27TyUoPw45GhJ6sDfE3r",
    ],
)
def test_what_looks_like_a_secret(text: str):
    assert looks_like_a_secret(text)


@pytest.mark.parametrize(
    "text",
    [
        "Where do I put a token?",
        "What is my password for?",
        "The password is wrong",
        "Commit 5a1f0c9be3d24c67a8f1e2d3c4b5a69788796a5b broke it",
        "Add https://github.com/acme/a-very-long-name-of-a-repository-2026 and git@github.com:acme/api.git",
        "src/swarm_cafe/projects/help_and_some_more_words_2.py",
        "123e4567-e89b-12d3-a456-426614174000",
    ],
)
def test_what_does_not(text: str):
    assert not looks_like_a_secret(text)


# ---- what it can do -------------------------------------------------------------------------------------------------


@pytest.mark.rule("R2.1-10")
def test_it_knows_the_projects_and_the_accounts(there: Together):
    there.home.save_sign_in("scripted", "agreed")
    there.asks(
        f"How are they?\n{does('swarm projects\nswarm accounts\nswarm docs epic merged\nswarm reply {here} So')}"
    )
    there.until(lambda: ("assistant", "So") in there.shared.help())
    printed = there.heard()
    assert "- shop: ready" in printed and there.projects["shop"].address in printed
    assert "- scripted: connected" in printed and "agreed" not in printed
    assert "docs/design/" in printed


@pytest.mark.rule("R2.1-10")
@pytest.mark.parametrize("reason", ["refused", "used up"])
def test_it_knows_which_accounts_cannot_be_used(tmp_path: Path, reason: str):
    """As anybody has noticed it. That is saved, so it's also known after a restart, until something ends it."""
    errors = {
        "refused": {"code": -32000, "message": "Authentication required"},
        "used up": {"code": -32003, "message": "You've hit your session limit"},
    }
    bob = {"name": "Bob", "role": "coder", "provider": "other", "model": "one"}
    with together(tmp_path, "shop", employees=[bob, *team()]) as there:

        def accounts(says: str) -> str:
            before = len(there.heard())
            there.asks(f"How are they?\n{does(f'swarm accounts\nswarm reply {{here}} {says}')}")
            there.until(lambda: ("assistant", says) in there.shared.help())
            return there.heard()[before:]

        assert "- other: connected" in accounts("One")
        lines = f"fail {json.dumps(errors[reason])}\nswarm message {{here}} Back"
        there["shop"].you("#general", f"@bob\n{does(lines)}")
        there.until(lambda: len(there.told()) == 3)  # beside what you asked, and its answer
        for says in ("Two", "Three"):
            said = accounts(says)
            assert f"- other: {reason} since " in said and "Settings, Accounts" in said
            assert "- scripted: connected" in said
            there.restart()
        there.home.save_sign_in("other", "a new one")
        there.until(lambda: any(text == "Back" for _, text in there["shop"].said("#general")))
        assert "- other: connected" in accounts("Four")


@pytest.mark.rule("R2.1-10")
def test_it_adds_a_project(alone: Together):
    api = Project(alone.root / "Web Api")
    lines = f"swarm add {api.address}\nswarm add {alone.root}/api\nswarm reply {{here}} Done"
    alone.asks(f"Add it\n{does(lines)}")
    alone.until(lambda: ("assistant", "Done") in alone.shared.help())
    assert alone.states() == {"web-api": "importing"}
    (one,) = alone.shown("web-api").repositories
    assert (one.name, one.address) == ("web-api", api.address)
    printed = alone.heard()
    assert "web-api is added" in printed
    assert "a local folder can't be a project" in printed


def test_commits_need_somebody_whose_they_are(alone: Together, monkeypatch: pytest.MonkeyPatch):
    """It's said when a project is added, and nothing of it is written before."""
    api, usual = Project(alone.root / "api"), alone.outer.new_settings
    api.save({"check.sh": "true\n", "verify.sh": "true\n"}, "a check")

    def without_author(repositories: Sequence[Repository]) -> str:
        return yaml.safe_dump(yaml.safe_load(usual(repositories)) | {"author": None})

    monkeypatch.setattr(alone.outer, "new_settings", without_author)
    git = alone.root / "gitconfig"
    git.touch()
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(git))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    alone.asks(f"Add it\n{does(f'swarm add {api.address}\nswarm reply {{here}} Not yet')}")
    alone.until(lambda: ("assistant", "Not yet") in alone.shared.help())
    printed = alone.heard()
    assert "git config --global user.name" in printed and "git config --global user.email" in printed
    assert alone.states() == {} and not (alone.home.settings / "api").exists()
    git.write_text("[user]\nname = Nora Lind\nemail = nora@example.com\n")
    alone.asks(f"Again\n{does(f'swarm add {api.address}\nswarm reply {{here}} Now')}")
    alone.until(lambda: ("assistant", "Now") in alone.shared.help())
    assert alone.states().keys() == {"api"}


def test_a_repository_that_is_added_needs_somebody_too(there: Together, monkeypatch: pytest.MonkeyPatch):
    """The project can be from before, when Git still knew it."""
    api = Project(there.root / "api")
    file = there.home.project("shop").settings / "project.yaml"
    file.write_text(yaml.safe_dump(yaml.safe_load(file.read_text()) | {"author": None}))
    git = there.root / "gitconfig"
    git.touch()
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(git))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    with there.adding(api) as found, pytest.raises(Refusal, match="git config --global user.name"):
        there.outer.extended("shop", found)
    assert not there.home.project("shop").importing.folder.exists()
    git.write_text("[user]\nname = Nora Lind\nemail = nora@example.com\n")
    with there.adding(api) as found:
        assert there.outer.extended("shop", found) == ("api",)


@pytest.mark.rule("R9.3-5")
@pytest.mark.parametrize("to", ["", " --to shop"], ids=["a project", "to a project"])
def test_what_main_requires_is_told(there: Together, monkeypatch: pytest.MonkeyPatch, to: str):
    """For each repository on GitHub. Nobody can say it for the others."""
    web, other = Project(there.root / "web"), Project(there.root / "other")
    network = there.outer.reach(threading.Event())
    needs = Needs(2, ("lint", "test"), True, False, frozenset({"rebase"}), known=True)
    monkeypatch.setattr(network, "needs", lambda address, branch: needs if address == web.address else None)
    monkeypatch.setattr(there.outer, "reach", lambda stop: network)
    lines = f"swarm add {web.address} {other.address}{to}\nswarm reply {{here}} Done"
    there.asks(f"Add them\n{does(lines)}")
    there.until(lambda: ("assistant", "Done") in there.shared.help())
    printed = there.heard()
    assert f"main of {web.address} requires 2 approvals, the checks lint and test and that it's up to date" in printed
    assert f"main of {other.address}" not in printed


def test_a_name_that_is_taken_gets_a_number(there: Together):
    """And you can give one."""
    (there.root / "other").mkdir()
    other, third = Project(there.root / "other" / "shop"), Project(there.root / "third")
    lines = f"swarm add {other.address}\nswarm add --name best {third.address}\nswarm add --name best {third.address} x"
    there.asks(f"Add them\n{does(lines)}")
    there.until(lambda: len(there.states()) == 3)
    assert there.states() == {"best": "importing", "shop": "ready", "shop-2": "importing"}


@pytest.mark.rule("R9.3-5")
def test_it_adds_a_repository_to_a_project(there: Together):
    """Which works on. What is wrong about it is said at once."""
    api, shop = Project(there.root / "api"), there.projects["shop"]
    api.save({"check.sh": "true\n", "verify.sh": "true\n"}, "a check")
    lines = [f"swarm add {api.address} --to {name}" for name in ("velvet", "shop", "shop")]
    lines += [f"swarm add {shop.address} --to shop", f"swarm add {api.address} --to shop --name x"]
    there.asks(f"Add it\n{does('\n'.join([*lines, 'swarm reply {here} Done']))}")
    there.until(lambda: ("assistant", "Done") in there.shared.help())
    printed = there.heard()
    assert "api will be in the project shop" in printed and "other repositories are being added to shop" in printed
    assert "there is no project velvet" in printed and "--name is only for a new project" in printed
    there.until(lambda: len(there.shown("shop").repositories) == 2 and there.is_open("shop"))
    assert there["shop"].settings.protected == ("shop/docs/design/**",)  # which was that of the only one


@pytest.mark.rule("R2.1-10")
def test_it_cannot_archive_delete_or_change_settings(there: Together):
    before = {file: file.read_bytes() for file in there.home.settings.glob("**/*.yaml")}
    lines = "\n".join(
        [
            *("swarm archive shop", "swarm unarchive shop", "swarm delete shop shop", "swarm settings shop"),
            *("swarm hand-in", "swarm epic", "swarm message 1 Hi", "swarm thread 1", "swarm search velvet"),
            "swarm reply {here} No",
        ]
    )
    there.asks(f"Remove it\n{does(lines)}")
    there.until(lambda: ("assistant", "No") in there.shared.help())
    assert there.states() == {"shop": "ready"}
    assert {file: file.read_bytes() for file in there.home.settings.glob("**/*.yaml")} == before
    printed = there.heard()
    assert printed.count("(exit code 1)") == 9 and printed.count("(exit code 0)") == 1


def test_it_sees_no_code_and_no_chat_of_a_project(there: Together):
    shop = there["shop"]
    shop.you("#general", "Velvet is a secret of the shop")
    there.until(lambda: shop.said("#general"))
    message = there.asks("What do you see?")
    there.until(lambda: len(there.thread(message)) == 2)
    machine = there.machine(None)
    room = next(one for one in machine.there.values() if one.name == "assistant")
    own = there.home.folder
    seen = [mount for mount in room.mounts if mount.source.is_relative_to(own / "projects")]
    assert seen == [] and own / "settings" not in [mount.source for mount in room.mounts]
    seen = [mount for mount in room.mounts if not mount.source.is_relative_to(own)]
    assert [(mount.source, mount.writable) for mount in seen] == [(one, False) for one in docs()]
    assert "elvet" not in requests(there)


# ---- who finds it ---------------------------------------------------------------------------------------------------


@pytest.mark.rule("R3.1-4", "R3.2-2", "R3.2-3", "R3.6-1")
def test_employees_do_not_find_help(there: Together):
    """A tag of one there brings nobody in, and it isn't in what they search or read."""
    message = there.asks("Velvet, @coder and @ada")
    there.until(lambda: len(there.thread(message)) == 2)
    shop = there["shop"]
    lines = (
        f"swarm search velvet\nswarm thread {message + 1000}\nswarm message '#help' Hello\nswarm message {{here}} So"
    )
    shop.you("#general", f"@ada\n{does(lines)}")
    there.until(lambda: any(text == "So" for _, text in shop.said("#general")))
    (session,) = shop.sessions("Ada")  # and none for what is in `#help`
    heard = shop.heard_in(session)
    assert "there is no channel #help" in heard
    assert "Velvet, @coder" not in heard and "Velvet, @coder" not in "".join(shop.told_in(session))
    with pytest.raises(NotAllowed):
        there.outer.help.chat.hand_in(there.post("Hello", author="Ada"))


def test_no_project_can_have_a_channel_with_its_name(tmp_path: Path):
    there = Together(tmp_path)
    there.add("shop", channels={"help": ["Ada"]})
    with running(there):
        assert there.states() == {"shop": "wrong"}
        assert "belongs to no project" in (there.shown("shop").why or "")


@pytest.mark.rule("R3.6-1")
def test_you_find_everything(there: Together):
    message = there.asks("Velvet for all")
    there.until(lambda: len(there.thread(message)) == 2)
    shop = there["shop"]
    shop.you("#general", "Velvet for the shop")
    there.until(lambda: shop.said("#general"))
    (found,) = there.outer.help.chat.find("velvet", 50)
    assert isinstance(found, search.Message) and found.text == "Velvet for all"
    with shop.store.transaction() as con:
        (other,) = search.find(con, "velvet", 50)
    assert isinstance(other, search.Message) and other.text == "Velvet for the shop"


def test_its_loop_ends_with_the_swarm(alone: Together):
    """Nothing of a session that runs is left."""
    alone.asks(f"Slowly\n{does('sleep 60')}")
    alone.until(lambda: alone.machine(None).left())
    alone.close()
    assert alone.machine(None).left() == [] and isinstance(alone.outer, Projects)
    alone.open()
