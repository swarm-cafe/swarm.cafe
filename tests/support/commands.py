"""The commands of `swarmcafe` as somebody types them, with scripted agents and a stand-in for Docker."""

import io
import os
import pickle
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO, override
from unittest.mock import patch

import yaml

from checks import stamp
from swarm_cafe.cli import run
from swarm_cafe.home import Home, ProjectHome
from swarm_cafe.projects.projects import Projects
from swarm_cafe.runner.containers import BuildFailed, Containers, ContainersFailed, Image, Job, Mount, Process
from swarm_cafe.runner.desk import Desk
from swarm_cafe.runner.docker import Docker, DockerContainer
from swarm_cafe.settings import SHARED, Tools
from swarm_cafe.store.db import reading
from swarm_cafe.store.versions import CHAIN, SHARED_CHAIN
from swarm_cafe.website.changes import Changes
from swarm_cafe.website.files import files
from swarm_cafe.website.server import Website
from tests.support.containers import Local, Room
from tests.support.gates import Clock
from tests.support.projects import WithScripted
from tests.support.swarms import Scripted, configure, scripted

USUAL_PORT = yaml.safe_load(SHARED)["port"]


class OnAFreePort(Website):
    """Unless the settings name one, since many tests run beside each other, and maybe a real swarm."""

    def __init__(
        self, home: Home, projects: Desk[Projects], changes: Changes, port: int, files: Path, *others: Any, **more: Any
    ):
        super().__init__(home, projects, changes, 0 if port == USUAL_PORT else port, files, *others, **more)


class Machine(Local):
    """What Docker does for one namespace, and what can be wrong with it."""

    def __init__(self) -> None:
        super().__init__()
        self.wrong: list[str] = []
        self.unbuildable = ""
        self.stuck = False  # it doesn't end what it's told to
        self.images = ["the image"]

    def problems(self) -> list[str]:
        return self.wrong

    def build(self, tools: Tools) -> Image:
        if self.unbuildable:
            raise BuildFailed(self.unbuildable)
        return super().build(tools)

    def begin(self, name: str, folder: Path, mounts: tuple[Mount, ...], image: Image) -> Room:
        room = super().begin(name, folder, mounts, image)
        run = room.run

        def stuck(job: Job, on_line: Callable[[str], None]) -> Process:
            process = run(job, on_line)
            process.kill = lambda: time.sleep(60)
            return process

        if self.stuck:
            room.run = stuck
        return room

    def clean(self) -> list[str]:
        if self.wrong:
            raise ContainersFailed("it isn't running. Start Docker")
        return super().clean()

    def remove_images(self) -> list[str]:
        removed, self.images = self.images, []
        return removed


@dataclass(frozen=True)
class Ended:
    code: int
    out: str
    err: str


class Screen(io.StringIO):
    """Does something the first time that a text is printed."""

    def __init__(self, reactions: Mapping[str, Callable[[], object]]):
        super().__init__()
        self._reactions = dict(reactions)

    def write(self, text: str, /) -> int:
        for awaited in [awaited for awaited in self._reactions if awaited in text]:
            self._reactions.pop(awaited)()
        return super().write(text)


class Terminal:
    """Where somebody types."""

    def __init__(self) -> None:
        self._hands, its = os.openpty()
        self.stdin = os.fdopen(its)

    def type(self, text: str) -> None:
        os.write(self._hands, text.encode())

    def close(self) -> None:
        self.stdin.close()
        os.close(self._hands)


class Commands:
    def __init__(self, root: Path, machine: Machine | None = None):
        self.root = root
        self.machines = {"default": machine or Machine()}
        self.clock = Clock()
        self.chain = CHAIN
        self.github = "http://127.0.0.1:9"  # nobody is there, so no test reaches the real one
        self.site: Path | None = root.parent / "site"  # no test needs a page of it. None: the one that is built

    def machine(self, namespace: str = "default") -> Machine:
        return self.machines.setdefault(namespace, Machine())

    def home(self, namespace: str = "default") -> Home:
        return Home(self.root, namespace)

    def project(self, namespace: str = "default") -> ProjectHome:
        return self.home(namespace).project("shop")

    def configure(self, project: str | None, namespace: str = "default", **others: Any) -> None:
        configure(self.home(namespace), project, **others)

    def __call__(
        self, *arguments: str, stdin: str | TextIO = "", when: Mapping[str, Callable[[], object]] | None = None
    ) -> Ended:
        """`when` something is printed, something happens."""
        out, err = Screen(when or {}), io.StringIO()
        typed = io.StringIO(stdin) if isinstance(stdin, str) else stdin
        code = self._run(list(arguments), out, err, typed)
        return Ended(code, out.getvalue(), err.getvalue())

    def start(self, namespace: str = "default") -> Ended:
        """`serve` until everything has started, and then it's stopped."""
        return self("serve", "--namespace", namespace, when={"is running": ctrl_c})

    def told(self, namespace: str = "default") -> str:
        """What you were told in `#help`."""
        with reading(self.home(namespace).shared_database, SHARED_CHAIN) as con:
            return "\n".join(row["text"] for row in con.execute("SELECT text FROM chat_message ORDER BY id"))

    def containers(self, namespace: str, project: str | None) -> Containers:
        return self.machine(namespace)

    def providers(self, namespace: str) -> dict[str, Scripted]:
        return scripted(Home(self.root.parent / "agents", "default").project("shop"))

    @contextmanager
    def serving(self, namespace: str = "default") -> Generator[subprocess.Popen[str]]:
        """`serve` in a process of its own."""
        file = self.root.parent / "commands"
        file.write_bytes(pickle.dumps(self))
        code = f"from tests.support.commands import serve; serve({str(file)!r}, {namespace!r})"
        command = [sys.executable, "-c", code]
        with subprocess.Popen(command, cwd=stamp.ROOT, stdout=subprocess.PIPE, text=True) as process:
            try:
                yield process
            finally:
                process.kill()

    def serve(self, namespace: str) -> int:
        return self._run(["serve", "--namespace", namespace], sys.stdout, sys.stderr, sys.stdin)

    def _run(self, arguments: list[str], out: TextIO, err: TextIO, stdin: TextIO) -> int:
        named = arguments.index("--namespace") + 1 if "--namespace" in arguments else None
        providers = self.providers("default" if named is None else "".join(arguments[named : named + 1]))
        # `Projects` for those that are added
        with (
            patch("swarm_cafe.cli.Projects", WithScripted),
            patch("swarm_cafe.cli.Website", OnAFreePort),
            patch("swarm_cafe.cli.files", files if self.site is None else lambda: self.site),
        ):
            return run(
                arguments,
                root=self.root,
                containers=self.containers,
                providers=providers,
                clock=self.clock,
                out=out,
                err=err,
                stdin=stdin,
                chain=self.chain,
                github=self.github,
            )


class WithAgent(Docker):
    """Its containers belong to no project, so they have none of its package folders. They see the scripted agent all
    the same, as the image has the real ones."""

    def __init__(self, namespace: str, agent: Path):
        super().__init__(namespace, None, (os.getuid(), os.getgid()))
        self._agent = agent

    @override
    def begin(self, name: str, folder: Path, mounts: tuple[Mount, ...], image: Image) -> DockerContainer:
        return super().begin(name, folder, (*mounts, Mount(self._agent, writable=True)), image)


class RealCommands(Commands):
    """With Docker. The scripted agents are where the containers of a namespace see them."""

    def containers(self, namespace: str, project: str | None) -> Containers:
        if project is None:
            return WithAgent(namespace, self.project(namespace).caches / "scripted")
        return Docker(namespace, project, (os.getuid(), os.getgid()))

    def providers(self, namespace: str) -> dict[str, Scripted]:
        return scripted(self.project(namespace))


def serve(file: str, namespace: str) -> None:
    sys.exit(pickle.loads(Path(file).read_bytes()).serve(namespace))


def ctrl_c() -> None:
    os.kill(os.getpid(), signal.SIGINT)


def read_until(process: subprocess.Popen[str], text: str) -> str:
    """The line with it."""
    assert process.stdout is not None
    for line in process.stdout:
        if text in line:
            return line
    raise AssertionError(f"it ended without saying {text!r}")
