"""Signs in to Claude: runs `claude setup-token` in a pseudo-terminal and takes the token out of what it draws.

Seen with Claude Code 2.1.357: it opens the browser and gets the answer on a local port. After a few seconds it also
shows the link, and asks for the code that the page gives you when the browser can't reach that port. It draws with
escape sequences and only what has changed, so its output is put together here as a terminal does it. How it prints the
token hasn't been seen, since that takes somebody's agreement. The program only has the texts around it: "Your OAuth
token (valid for" and "Store this token securely."
"""

import codecs
import fcntl
import os
import re
import select
import shutil
import struct
import subprocess
import tempfile
import termios
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import pairwise
from threading import Event

from swarm_cafe.providers import NoLogin

LIMIT = 600.0  # seconds that signing in may take
_WIDTH, _HEIGHT = 2000, 100  # wide enough that neither the link nor the token wraps
_STEADY = 1.0  # seconds without a change after which something is drawn to its end
_USUAL = (80, 100, 120)  # columns of a terminal, at which a program can break lines by itself
_MARGIN = 4  # columns that it can leave free there
_TURN = 0.1
_PATIENCE = 3.0  # seconds that the program gets to end
_SHOWN = 3.0  # seconds that it gets to show what you typed
_TOKEN = re.compile(r"sk-ant-oat\d\d-[\w-]{20,}", re.ASCII)
_LINK = re.compile(r"https://\S+/oauth/\S+")
_STEPS = re.compile(rb"(?=[\x00-\x1f\x7f])")  # whatever wipes or moves begins with one of these
_MAYBE_SECRET = re.compile(r"\S{20,}")

# what it needs to run, to reach Claude and to open your browser. Nothing else, so no other sign-in either
_NEEDED = (
    *("PATH", "HOME", "USER", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR"),
    *("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy"),
    *("NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "SSL_CERT_DIR"),
    *("BROWSER", "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS"),
    *("XDG_RUNTIME_DIR", "XDG_CURRENT_DESKTOP", "XDG_DATA_DIRS", "XDG_CONFIG_DIRS", "XDG_CONFIG_HOME"),
    *("WSL_DISTRO_NAME", "WSL_INTEROP"),
)

_INSTALL = (
    "Install Claude Code on this machine and try again, or run `claude setup-token` on another one and give this "
    "command the token on standard input"
)
_AGAIN = "Run the same command again"  # it isn't named, since only `swarmcafe` knows its options
_INSTALL_THERE = "Install it there, and try again"
_TRY_AGAIN = "Try it again"


def program() -> str:
    """Where Claude Code is. Raises `NoLogin`."""
    there = shutil.which("claude")
    if there is None:
        on_the_website = f"Claude Code isn't on the machine that the swarm runs on. {_INSTALL_THERE}"
        raise NoLogin(f"Claude Code isn't on this machine. {_INSTALL}", on_the_website)
    return there


def login(show: Callable[[str], None], ask: Callable[[str], str], stop: Event) -> str:
    """The token. Raises `NoLogin`. How `show`, `ask` and `stop` work is said at `Provider.login`."""
    claude = program()
    # with a folder of its own for settings, it doesn't touch the sign-in that Claude Code has on this machine
    with tempfile.TemporaryDirectory(prefix="swarmcafe-login-", ignore_cleanup_errors=True) as folder:
        variables = {name: os.environ[name] for name in _NEEDED if name in os.environ}
        variables |= {"TERM": "xterm-256color", "CLAUDE_CONFIG_DIR": folder}
        ours, its = os.openpty()
        try:
            try:
                fcntl.ioctl(its, termios.TIOCSWINSZ, struct.pack("HHHH", _HEIGHT, _WIDTH, 0, 0))
                process = subprocess.Popen(
                    [claude, "setup-token"],
                    stdin=its,
                    stdout=its,
                    stderr=its,
                    cwd=folder,
                    env=variables,
                    start_new_session=True,  # Ctrl-C is for `swarmcafe`, which ends it
                )
            except OSError as failed:
                why = f"Claude Code doesn't start: {failed}"
                raise NoLogin(f"{why}. {_INSTALL}", f"{why}. {_INSTALL_THERE}") from None
            finally:
                os.close(its)
            try:
                show("Your browser opens. Agree there that the swarm may use your Claude account.")
                return _Login(process, ours, show, ask, stop).token()
            finally:
                _end(process)
        finally:
            os.close(ours)


def _end(process: subprocess.Popen[bytes]) -> None:
    """Only the program itself: a browser that it started stays open."""
    process.terminate()
    try:
        process.wait(_PATIENCE)
    except subprocess.TimeoutExpired:
        pass
    finally:
        process.kill()
        process.wait()


@dataclass
class _Steady:
    """What was seen last, as soon as it hasn't changed for a while."""

    seen: str | None = None
    since: float = 0

    def look(self, now: float, seen: str | None) -> str | None:
        if seen is not None and seen != self.seen:
            self.seen, self.since = seen, now
        return self.seen if now - self.since >= _STEADY else None


class _Login:
    def __init__(
        self,
        process: subprocess.Popen[bytes],
        terminal: int,
        show: Callable[[str], None],
        ask: Callable[[str], str],
        stop: Event,
    ):
        self._process = process
        self._terminal = terminal
        self._show = show
        self._ask = ask
        self._stop = stop
        self._screen = Screen(_WIDTH, _HEIGHT)
        self._token: str | None = None  # the last one drawn, even when it's wiped away again
        self._told: set[str] = set()  # lines of the program that you know or don't have to

    def token(self) -> str:
        until = time.monotonic() + LIMIT
        token, link, answer = _Steady(), _Steady(), _Steady()
        asking = typed = False
        while (now := time.monotonic()) < until:
            if self._stop.is_set():
                raise NoLogin("it was cancelled")
            ended = self._process.poll() is not None  # before reading, so nothing it wrote is missed
            self._read(_TURN)
            found = token.look(now, self._token)
            if found or ended and (found := token.seen):
                return found
            if ended:
                why = self._why()
                raise NoLogin(f"{why}\n{_AGAIN}", f"{why}\n{_TRY_AGAIN}")
            if not asking and (there := link.look(now, self._screen.find(_LINK))):
                self._show(f"If no browser has opened, open this link: {there}")
                asking = True
            if asking and (line := self._ask("If the page gives you a code, type it in here and press Enter.")):
                self._told.update(self._sentences())
                self._type(line.strip())
                typed = True
            if typed and (said := answer.look(now, "\n".join(self._sentences()))):
                for sentence in said.splitlines():
                    if sentence not in self._told:
                        self._told.add(sentence)
                        self._show(f"Claude Code says: {sentence}")
        why = f"nobody agreed within {LIMIT / 60:.0f} minutes"
        raise NoLogin(f"{why}. {_AGAIN}", f"{why}. {_TRY_AGAIN}")

    def _read(self, wait: float) -> None:
        """Everything that is there. Its end isn't the program's: a browser can hold the terminal too."""
        while select.select([self._terminal], [], [], wait)[0]:
            try:
                there = os.read(self._terminal, 65536)
            except OSError:  # nobody has the terminal any more
                there = b""
            if not there:
                time.sleep(wait)
                return
            self._draw(there)
            wait = 0

    def _draw(self, output: bytes) -> None:
        """Looks for the token after each step, since a later one can wipe it away."""
        for step in _STEPS.split(output):
            self._screen.feed(step)
            found = self._screen.find(_TOKEN)
            if found and len(found) > len(self._token or ""):  # a shorter one can be half wiped away
                self._token = found
        found = self._screen.find(_TOKEN)
        if found and not (self._token or "").startswith(found):  # else that's what is left of it
            self._token = found

    def _type(self, line: str) -> None:
        def shown() -> int:
            return sum(row.count(line) for row in self._screen.rows()) if line else 0

        before = shown()  # the same one can be there from an earlier try
        try:
            os.write(self._terminal, line.encode())
            # Enter in the same piece would be a part of the text, so the program has to have shown the text before
            until = time.monotonic() + _SHOWN
            while line and time.monotonic() < until and shown() <= before:
                self._read(_TURN)
            os.write(self._terminal, b"\r")
        except OSError:
            pass  # it has ended, which the next turn sees

    def _sentences(self) -> list[str]:
        """What it says in words, without anything that could be secret."""
        rows = [" ".join(_MAYBE_SECRET.sub("…", row).split()).lstrip("✘✗×·*> ") for row in self._screen.rows()]
        return [row for row in rows if len(re.findall(r"[^\W\d_]{2,}", row)) >= 3]

    def _why(self) -> str:
        code = self._process.returncode
        how = f"failed with exit code {code}" if code else "ended without giving a token"
        said = [sentence for sentence in self._sentences() if sentence not in self._told][-3:]
        return f"Claude Code {how}{': ' if said else ''}{' '.join(said)}"


_PIECE = re.compile(
    r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # titles and the targets of links
    r"|\x1b[P^_X][^\x1b]*\x1b\\"
    r"|\x1b\[(?P<given>[0-?]*)[ -/]*(?P<move>[@-~])"
    r"|\x1b[ -/]+[0-~]"
    r"|\x1b(?P<short>[0-OQ-WYZ`-~\\])"
    r"|(?P<control>[\x00-\x1a\x1c-\x1f\x7f])"
    r"|(?P<text>[^\x00-\x1f\x7f]+)"
)


def _broken(line: str) -> bool:
    """Whether it's as long as a line that goes on in the next one. A shorter or longer one just ends."""
    return any(width - _MARGIN <= len(line) <= width for width in _USUAL)


@dataclass
class Screen:
    """What a terminal shows after some output, as far as programs that draw lines of text need it."""

    width: int
    height: int
    _rows: dict[int, dict[int, str]] = field(default_factory=dict[int, dict[int, str]])
    _row: int = 0
    _column: int = 0
    _top: int = 0  # the first row that's on the screen. Those above it are kept
    _saved: tuple[int, int] = (0, 0)
    _rest: str = ""  # the beginning of an escape sequence

    def __post_init__(self) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def feed(self, output: bytes) -> None:
        there = self._rest + self._decoder.decode(output)
        at = 0
        while at < len(there):
            piece = _PIECE.match(there, at)
            if piece is None:
                break
            at = piece.end()
            if text := piece["text"]:
                self._write(text)
            elif control := piece["control"]:
                self._control(control)
            elif move := piece["move"]:
                self._move(move, piece["given"])
            elif piece["short"] == "7":
                self._saved = self._row, self._column
            elif piece["short"] == "8":
                self._row, self._column = self._saved
        self._rest = there[at:]

    def rows(self) -> list[str]:
        last = max(self._rows, default=-1)
        return [self._text(row).rstrip() for row in range(last + 1)]

    def find(self, wanted: re.Pattern[str]) -> str | None:
        """The last one. When its line is broken at its end, it goes on in the next one, if that is only one word."""
        rows = self.rows()
        for number in range(len(rows) - 1, -1, -1):
            if (there := wanted.search(rows[number])) is None:
                continue
            found = there[0]
            if there.end() < len(rows[number]):
                return found
            for line, more in pairwise(rows[number:]):
                whole = wanted.fullmatch(found + more.strip())
                if not _broken(line) or not more.strip() or whole is None:
                    break
                found = whole[0]
            return found
        return None

    def _text(self, row: int) -> str:
        cells = self._rows.get(row, {})
        return "".join(cells.get(column, " ") for column in range(max(cells, default=-1) + 1))

    def _write(self, text: str) -> None:
        for letter in text:
            if self._column >= self.width:
                self._column = 0
                self._down()
            self._rows.setdefault(self._row, {})[self._column] = letter
            self._column += 1

    def _down(self) -> None:
        self._row += 1
        self._top = max(self._top, self._row - self.height + 1)

    def _control(self, control: str) -> None:
        match control:
            case "\n":
                self._down()
            case "\r":
                self._column = 0
            case "\b":
                self._column = max(0, self._column - 1)
            case "\t":
                self._column = min(self.width - 1, self._column // 8 * 8 + 8)
            case _:
                pass

    def _move(self, move: str, given: str) -> None:
        if given[:1] in ("<", "=", ">", "?"):
            return  # settings of the terminal
        numbers = [int(number) if number.isdecimal() else 0 for number in given.split(";")]
        first = numbers[0]
        many = max(1, first)
        bottom = self._top + self.height - 1
        match move:
            case "A" | "F":
                self._row = max(self._top, self._row - many)
            case "B" | "E":
                self._row = min(bottom, self._row + many)
            case "C":
                self._column = min(self.width - 1, self._column + many)
            case "D":
                self._column = max(0, min(self._column, self.width - 1) - many)
            case "G" | "`":
                self._column = min(self.width, many) - 1
            case "d":
                self._row = min(bottom, self._top + many - 1)
            case "H" | "f":
                self._row = min(bottom, self._top + many - 1)
                self._column = min(self.width, max(1, numbers[1] if len(numbers) > 1 else 1)) - 1
            case "J":
                self._erase_rows(first)
            case "K":
                self._erase_cells(first, self._column)
            case "X":
                cells = self._rows.get(self._row, {})
                for column in range(self._column, self._column + many):
                    cells.pop(column, None)
            case "s":
                self._saved = self._row, self._column
            case "u":
                self._row, self._column = self._saved
            case _:
                pass  # colours
        if move in ("E", "F"):
            self._column = 0

    def _erase_rows(self, which: int) -> None:
        """0: from here on, 1: until here, 2: the screen, 3: what is above it."""
        first = {0: self._row + 1, 1: self._top, 2: self._top, 3: 0}.get(which, 0)
        after = {1: self._row, 3: self._top}.get(which)
        for row in [row for row in self._rows if row >= first and (after is None or row < after)]:
            del self._rows[row]
        if which < 2:
            self._erase_cells(which, self._column)

    def _erase_cells(self, which: int, here: int) -> None:
        """0: from here on, 1: until here, 2: the line."""
        cells = self._rows.get(self._row, {})
        for column in [one for one in cells if which == 2 or (one >= here if which == 0 else one <= here)]:
            del cells[column]
