"""A swarm in a process of its own, as `swarmcafe serve` starts it, with scripted agents. The tests that use its website
in a real browser are in web/whole/."""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator, Mapping
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, override

import pytest
import yaml

from checks import stamp
from swarm_cafe.home import write_whole
from swarm_cafe.runner.containers import Containers
from tests.cli.test_login import AFTER, BEFORE, TOKEN, SignsInToClaude
from tests.repo.conftest import Project
from tests.support import commands
from tests.support.commands import Commands, read_until
from tests.support.swarms import CHECK, PATIENCE, SECRET, VERIFY, Scripted, own_gates
from website import npm

CODE = "the-code#its-state"  # that the page of Claude gives you
LONGEST = 240  # seconds for one file with tests


class Several(Commands):
    """With containers of its own for each project, as Docker has them."""

    @override
    def containers(self, namespace: str, project: str | None) -> Containers:
        return self.machine(f"{namespace} {project}")


class WithBrowser:
    """The swarm, and what a test in the browser can have done with it: each is a request to `/<what>`."""

    def __init__(self, commands: Commands, namespace: str):
        self.commands = commands
        self.namespace = namespace
        self.home = commands.home(namespace)
        self.said: list[str] = []
        self.does: dict[str, Callable[..., None]] = {
            "kill": self.kill,
            "start": self.start,
            "held": self.until_held,
            "go": self.let_go,
        }
        self._serving = ExitStack()
        self._process: subprocess.Popen[str] | None = None
        self._port = _free_port()

    @property
    def address(self) -> str:
        return f"http://localhost:{self._port}"

    # ---- the swarm --------------------------------------------------------------------------------------------------

    def configure(self, project: Project | None, **others: Any) -> None:
        """Another one too, when it has another `name`."""
        if project is not None:
            project.save({"check.sh": CHECK, "verify.sh": VERIFY, **own_gates()}, "a check")
        self.commands.configure(None if project is None else project.address, self.namespace, **others)
        shared = yaml.safe_load(self.home.shared.read_text())
        write_whole(self.home.shared, yaml.safe_dump({**shared, "port": self._port}), 0o644)

    def start(self) -> None:
        self._process = process = self._serving.enter_context(self.commands.serving(self.namespace))
        self.said.append(read_until(process, "The website is at"))
        self.said.append(read_until(process, "is running"))
        threading.Thread(target=self._listen, args=(process,), daemon=True).start()

    def _listen(self, process: subprocess.Popen[str]) -> None:
        """Or it would wait once nobody has read what it says."""
        assert process.stdout is not None
        try:
            self.said.extend(process.stdout)
        except ValueError:  # it was closed
            pass

    def kill(self) -> None:
        self._serving.close()
        self._process = None

    def stop(self) -> None:
        """With Ctrl-C, which has to end it well."""
        if self._process is not None:
            self._process.send_signal(signal.SIGINT)
            assert self._process.wait(60) == 0, self.said
        self.kill()

    # ---- its agents -------------------------------------------------------------------------------------------------

    @property
    def _scripted(self) -> Path:
        folder = self.home.project("shop").caches / "scripted"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def script(self, role: str, ticket: int, lines: str) -> None:
        """What this role does for this ticket, without anything about it in the ticket's text."""
        (self._scripted / f"script-{ticket}-{role}").write_text(lines)

    def until_held(self, name: str) -> None:
        end = time.monotonic() + PATIENCE
        while not (self._scripted / f"held-{name}").exists():
            assert time.monotonic() < end, f"nobody waits at {name}: {self.said}"
            time.sleep(0.02)

    def let_go(self, name: str) -> None:
        (self._scripted / f"go-{name}").touch()

    # ---- the browser ------------------------------------------------------------------------------------------------

    def browse(self, file: str, **more: str) -> None:
        """Runs web/whole/<file>.spec.ts, all of whose tests have to pass."""
        helper = _Helper(self.does)
        serving = threading.Thread(target=helper.serve_forever, args=(0.05,), daemon=True)
        serving.start()
        where = {"ADDRESS": self.address, "HELPER": f"http://localhost:{helper.server_port}", **more}
        command = [sys.executable, "-m", "website", "whole", f"{file}.spec.ts"]
        try:
            with subprocess.Popen(
                command,
                cwd=stamp.ROOT,
                env={**os.environ, **where},
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,  # so that the browser ends with it
            ) as playing:
                try:
                    out, _ = playing.communicate(timeout=LONGEST)
                finally:
                    _end(playing)
        finally:
            helper.shutdown()
            helper.server_close()
            serving.join()
        assert playing.returncode == 0, f"{out}\nThe swarm said:\n{''.join(self.said)}"


def _end(process: subprocess.Popen[str]) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass  # all of it has ended


class _Helper(ThreadingHTTPServer):
    """Does what a test in the browser asks for. It's another website too, whose page has nothing on it."""

    daemon_threads = True

    def __init__(self, does: Mapping[str, Callable[..., None]]):
        self.does = does
        super().__init__(("127.0.0.1", 0), _Asked)


class _Asked(BaseHTTPRequestHandler):
    server: _Helper  # pyright: ignore[reportIncompatibleVariableOverride]

    def do_GET(self) -> None:
        self._answer(200, "<!doctype html><title>Another website</title>", "text/html")

    def do_POST(self) -> None:
        given = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        try:
            self.server.does[self.path.removeprefix("/")](**given)
        except Exception as error:  # the test in the browser fails with it
            return self._answer(500, repr(error))
        self._answer(200, "")

    def _answer(self, status: int, text: str, kind: str = "text/plain") -> None:
        content = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    @override
    def log_message(self, format: str, *args: Any) -> None:
        pass


def _free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as there:
        return there.getsockname()[1]


def hold(name: str) -> str:
    """A line of a script that waits until the test lets it `go`."""
    return f'touch "$SCRIPTED/held-{name}"; while [ ! -e "$SCRIPTED/go-{name}" ]; do sleep 0.02; done'


class WithClaude(Several):
    """Whoever signs in there does it with a stand-in for Claude Code. Only the agents are scripted."""

    @override
    def providers(self, namespace: str) -> dict[str, Scripted]:
        there = super().providers(namespace)
        there["scripted"].__class__ = SignsInToClaude
        return there


@contextmanager
def with_browser(commands: Commands, namespace: str) -> Generator[WithBrowser]:
    """It isn't started yet. At the end, nothing of it may be left."""
    commands.site = npm.site()
    there = WithBrowser(commands, namespace)
    for project in (None, "shop", "bakery"):  # so that it's known what to look for when the swarm is gone
        commands.containers(namespace, project)
    try:
        yield there
        there.stop()
        assert not [left for machine in commands.machines.values() if (left := machine.left())]
    finally:
        there.kill()
        for machine in commands.machines.values():
            machine.clean()


@pytest.fixture
def swarm(tmp_path: Path, request: pytest.FixtureRequest) -> Generator[WithBrowser]:
    """It isn't started yet, and has no project."""
    with with_browser(Several(tmp_path / "home"), request.node.name.removeprefix("test_")) as there:
        for provider in ("scripted", "other"):
            there.home.save_sign_in(provider, SECRET)
        yield there


@pytest.fixture
def shop(swarm: WithBrowser, project: Project) -> WithBrowser:
    """With one project, which runs."""
    swarm.configure(project)
    swarm.start()
    return swarm


@pytest.fixture
def empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[WithBrowser]:
    """It runs, without a project and without an account."""
    programs = tmp_path / "programs"
    programs.mkdir()
    shutil.copy(Path(commands.__file__).with_name("claude_program.py"), programs / "claude")
    (programs / "claude").chmod(0o755)
    play = {"link": True, "code": CODE, "draws": [BEFORE, TOKEN, AFTER]}
    (programs / "play.json").write_text(json.dumps(play))
    monkeypatch.setenv("PATH", f"{programs}:{os.environ['PATH']}")
    with with_browser(WithClaude(tmp_path / "home"), "empty") as there:
        there.configure(None)
        there.start()
        yield there


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project(tmp_path / "project")
