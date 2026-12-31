"""`login` at a terminal, with a stand-in for Claude Code (tests/support/claude_program.py)."""

import json
import os
import shutil
from collections.abc import Callable, Generator, Mapping
from pathlib import Path
from threading import Event
from typing import Any

import pytest

from swarm_cafe.providers import REAL, claude_login
from swarm_cafe.providers.claude_login import Screen
from tests.support import commands
from tests.support.commands import Commands, Ended, Terminal, ctrl_c
from tests.support.swarms import Scripted

TOKEN = "sk-ant-oat01-" + "Ab3_-xYz90" * 9 + "-q7AA"
LINK = "https://claude.ai/oauth/authorize?code=true&client_id=9d1c&state=" + "s" * 300
BEFORE, AFTER = "\rYour OAuth token (valid for 1 year):\r\r\n\r\r\n", "\r\r\n\r\r\nStore this token securely.\r\r\n"
INSTALL = "Install Claude Code on this machine and try again, or run `claude setup-token` on another one"
AGAIN = "Run the same command again"


class SignsInToClaude(Scripted):
    """Only its agents are scripted."""

    def login(self, show: Callable[[str], None], ask: Callable[[str], str], stop: Event) -> str:
        return REAL["claude"].login(show, ask, stop)

    def ready_to_login(self) -> None:
        REAL["claude"].ready_to_login()


class AtATerminal(Commands):
    """`swarmcafe login`, with a folder on the `PATH` where `claude` is."""

    def __init__(self, root: Path, programs: Path):
        super().__init__(root)
        self.programs = programs
        self.terminal = Terminal()

    def providers(self, namespace: str) -> dict[str, Scripted]:
        there = super().providers(namespace)["scripted"]
        there.__class__ = SignsInToClaude
        return {"scripted": there}

    def login(
        self, when: Mapping[str, Callable[[], object]] | None = None, options: tuple[str, ...] = (), **play: Any
    ) -> Ended:
        (self.programs / "play.json").write_text(json.dumps(play))
        said = self("login", "scripted", *options, stdin=self.terminal.stdin, when=when)
        assert TOKEN not in said.out + said.err and TOKEN[:20] not in said.out + said.err
        assert self.left() == []
        return said

    @property
    def seen(self) -> dict[str, Any]:
        """By the program."""
        return json.loads((self.programs / "seen.json").read_text())

    def left(self) -> list[int]:
        """The processes of the program that still run."""
        if not (self.programs / "seen.json").exists():
            return []
        pid = self.seen["pid"]
        return [pid] if Path(f"/proc/{pid}").exists() else []

    @property
    def saved(self) -> str | None:
        return self.home().sign_in("scripted")


@pytest.fixture
def there(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[AtATerminal]:
    programs = tmp_path / "programs"
    programs.mkdir()
    shutil.copy(Path(commands.__file__).with_name("claude_program.py"), programs / "claude")
    (programs / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{programs}:{os.environ['PATH']}")
    monkeypatch.setattr(claude_login, "LIMIT", 20.0)
    monkeypatch.setattr(claude_login, "_PATIENCE", 0.3)
    swarmcafe = AtATerminal(tmp_path / "home", programs)
    swarmcafe.configure(None)
    try:
        yield swarmcafe
        assert not any(machine.left() for machine in swarmcafe.machines.values())
    finally:
        swarmcafe.terminal.close()
        for machine in swarmcafe.machines.values():
            machine.clean()


@pytest.mark.rule("R1.1-1")
def test_you_only_agree_in_the_browser(there: AtATerminal, monkeypatch: pytest.MonkeyPatch):
    for name in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "CLAUDE_CONFIG_DIR", "SCRIPTED_SIGN_IN"):
        monkeypatch.setenv(name, "not-for-the-program")
    monkeypatch.setenv("DISPLAY", ":7")
    said = there.login(draws=[BEFORE, TOKEN, AFTER])
    assert (said.code, said.err) == (0, "") and there.saved == TOKEN
    assert "Your browser opens" in said.out and "works, and it's saved" in said.out
    assert "open this link" not in said.out
    (job,) = there.machine().jobs  # it was tried
    assert TOKEN not in str(job)
    seen = there.seen
    assert seen["arguments"] == ["setup-token"] and seen["terminal"] and seen["columns"] > 1000
    assert "not-for-the-program" not in seen["variables"].values() and seen["variables"]["DISPLAY"] == ":7"
    assert not Path(seen["variables"]["CLAUDE_CONFIG_DIR"]).exists()  # its own, so the machine's sign-in stays as it is


def test_without_a_browser_the_link_is_shown_whole_and_the_code_is_typed_in(there: AtATerminal):
    typed = {"type it in here": lambda: there.terminal.type("  the-code#its-state\n")}
    said = there.login(typed, link=True, code="the-code#its-state", draws=[BEFORE, TOKEN, AFTER])
    assert said.code == 0 and there.saved == TOKEN
    assert f"open this link: {LINK}\n" in said.out


def test_enter_waits_until_a_slow_program_has_the_code(there: AtATerminal):
    typed = {"type it in here": lambda: there.terminal.type("a#b\n")}
    said = there.login(typed, link=True, code="a#b", reads_after=2, draws=[BEFORE, TOKEN, AFTER])
    assert said.code == 0 and there.saved == TOKEN


def test_a_wrong_code_can_be_typed_again(there: AtATerminal):
    typed = {
        "type it in here": lambda: there.terminal.type("half\n"),
        "look like the full code": lambda: there.terminal.type("half#other\n"),
    }
    said = there.login(typed, link=True, code="half#other", draws=[BEFORE, TOKEN, AFTER])
    assert said.code == 0 and there.saved == TOKEN
    assert said.out.count("Claude Code says: That does not look like the full code.") == 1


DRAWN: dict[str, list[str]] = {
    "in pieces": [BEFORE, TOKEN[:40], TOKEN[40:], AFTER],
    "colours in it": [BEFORE, f"\x1b[1m{TOKEN[:9]}\x1b[38;5;1", f"74m{TOKEN[9:50]}\x1b[0m{TOKEN[50:]}\x1b[39m", AFTER],
    "broken at 80 columns": [BEFORE, f"  {TOKEN[:78]}\r\r\n  {TOKEN[78:]}", AFTER],
    "only what changed": [BEFORE, f"{TOKEN[:30]}?{TOKEN[31:]}", f"\x1b[31G{TOKEN[30]}", AFTER],
    "over other text": [BEFORE, "Opening browser" * 20, "\r\x1b[K", TOKEN, AFTER],
    "and wiped away": [BEFORE, TOKEN, AFTER, "\x1b[2J\x1b[H", "Bye"],
    "and wiped away at once": [f"{BEFORE}{TOKEN}{AFTER}\x1b[2J\x1b[HBye"],
    "and half wiped away later": [BEFORE, TOKEN, "\x1b[30D\x1b[K"],
    "and written over at once": [f"{BEFORE}{TOKEN}\r{'Bye'.ljust(len(TOKEN))}"],
    "and wiped away from below at once": [f"{BEFORE}{TOKEN[:78]}\r\n{TOKEN[78:]}\x1b[2K\x1b[1A\x1b[2K\rBye"],
}


@pytest.mark.parametrize("draws", DRAWN.values(), ids=DRAWN)
def test_the_token_is_found_however_it_is_drawn(there: AtATerminal, draws: list[str]):
    said = there.login(draws=draws)
    assert said.code == 0 and there.saved == TOKEN


def test_a_program_that_doesnt_end_after_the_token_is_ended(there: AtATerminal):
    assert there.login(draws=[BEFORE, TOKEN, AFTER], stays=60, stubborn=True).code == 0
    assert there.saved == TOKEN


def no_program(there: AtATerminal, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(there.root))


def no_real_program(there: AtATerminal, monkeypatch: pytest.MonkeyPatch) -> None:
    (there.programs / "claude").write_text("#!/nowhere/at/all\n")


def nothing(there: AtATerminal, monkeypatch: pytest.MonkeyPatch) -> None:
    pass


def little_time(there: AtATerminal, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claude_login, "LIMIT", 1.0)


POLICY = ["\rThis policy does not permit it.\r\r\n", f"A secret {TOKEN[5:]} in it\r\r\n"]
REFUSED: list[tuple[Callable[[AtATerminal, pytest.MonkeyPatch], None], dict[str, Any], str, str]] = [
    (no_program, {}, "Claude Code isn't on this machine.", INSTALL),
    (no_real_program, {}, "Claude Code doesn't start: ", INSTALL),
    (nothing, {"draws": ["\rDone.\r\r\n"]}, "Claude Code ended without giving a token", AGAIN),
    (nothing, {"draws": POLICY, "exits": 0}, "ended without giving a token: ", AGAIN),
    (nothing, {"draws": POLICY, "exits": 3}, "failed with exit code 3: ", AGAIN),
    (little_time, {"stays": 60}, "nobody agreed within", AGAIN),
    (little_time, {"stays": 60, "stubborn": True}, "nobody agreed within", AGAIN),
]


@pytest.mark.rule("R1.1-5")
@pytest.mark.parametrize("case", REFUSED, ids=[f"{case[0].__name__}-{number}" for number, case in enumerate(REFUSED)])
def test_without_a_token_nothing_is_saved(
    there: AtATerminal,
    monkeypatch: pytest.MonkeyPatch,
    case: tuple[Callable[[AtATerminal, pytest.MonkeyPatch], None], dict[str, Any], str, str],
):
    breaks, play, wrong, possible = case
    there.home().save_sign_in("scripted", "the old one")
    breaks(there, monkeypatch)
    said = there.login(**play)
    assert said.code == 1 and wrong in said.err and possible in said.err
    assert ("setup-token" in said.err) == (possible == INSTALL)
    assert TOKEN[5:] not in said.err and ("exits" not in play or "This policy does not permit it." in said.err)
    assert there.saved == "the old one" and there.machine().jobs == []


def test_you_arent_asked_to_agree_before_the_image_is_ready(there: AtATerminal):
    there.machine().unbuildable = "no such tool"
    said = there.login(draws=[BEFORE, TOKEN, AFTER])
    assert said.code == 1 and "no such tool" in said.err
    assert "Your browser opens" not in said.out and not (there.programs / "seen.json").exists()


def test_a_missing_program_is_noticed_before_the_image_is_built(there: AtATerminal, monkeypatch: pytest.MonkeyPatch):
    there.machine().unbuildable = "no such tool"
    no_program(there, monkeypatch)
    said = there.login()
    assert said.code == 1 and "Claude Code isn't on this machine." in said.err and "no such tool" not in said.err


def test_a_refusal_never_leads_to_another_namespace(there: AtATerminal):
    there.configure(None, "shop")
    said = there.login(options=("--namespace", "shop"), draws=["\rDone.\r\r\n"])
    assert said.code == 1 and AGAIN in said.err and "swarmcafe login" not in said.err


def test_it_takes_ten_minutes_at_most():  # `there` gives it less
    assert claude_login.LIMIT == 600


@pytest.mark.parametrize("stubborn", [False, True])
def test_ctrl_c_ends_the_program_too(there: AtATerminal, stubborn: bool):
    said = there.login({"If no browser": ctrl_c}, link=True, stays=60, stubborn=stubborn)
    assert said.code == 130 and there.seen["pid"] and there.saved is None


WRAPPED: dict[str, tuple[str, str]] = {
    "whole, and a word below": (f"{TOKEN}\r\nDone", TOKEN),
    "whole and indented, and a word below": (f"  {TOKEN}\r\n  Done", TOKEN),
    "broken at 80": (f"{TOKEN[:80]}\r\n{TOKEN[80:]}", TOKEN),
    "broken at 80, with a margin": (f"  {TOKEN[:76]}\r\n  {TOKEN[76:]}", TOKEN),
    "broken at 100": (f"{TOKEN[:100]}\r\n{TOKEN[100:]}", TOKEN),
    "broken at 80, and a word below": (f"{TOKEN[:80]}\r\n{TOKEN[80:]}\r\nDone", TOKEN),
    "broken twice": (f"{TOKEN[:80]}\r\n{'x' * 80}\r\n{TOKEN[80:]}", TOKEN[:80] + "x" * 80 + TOKEN[80:]),
}


@pytest.mark.parametrize("case", WRAPPED.values(), ids=WRAPPED)
def test_only_a_line_as_long_as_a_terminal_is_wide_goes_on_in_the_next(case: tuple[str, str]):
    drawn, token = case
    screen = Screen(2000, 100)
    screen.feed(drawn.encode())
    assert screen.find(claude_login._TOKEN) == token


def test_a_screen_puts_together_what_moves_and_erases():
    screen = Screen(10, 3)
    screen.feed(b"one\r\ntwo\x1b[1A\x1b[1GO\x1b[1B\x1b[2K\rTWO\x1b[")
    screen.feed(b"2D--")
    assert screen.rows() == ["One", "T--"]
    screen.feed(b"\r\n0123456789ab")  # wraps, and the first row leaves the screen
    assert screen.rows() == ["One", "T--", "0123456789", "ab"]
    screen.feed("\x1b[Hé\x1b[1C\x1b]0;a title\x07!\x1b[2;4H\x1b[J".encode())
    assert screen.rows() == ["One", "é-!", "012"]
