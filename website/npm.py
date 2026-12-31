"""Installs what the website needs, runs its scripts and builds its pages and its Storybook.

Installing and building are skipped when nothing has changed.

The parts of a gate run side by side and all come through here, so whatever writes a folder holds a lock on it.
"""

import fcntl
import os
import shutil
import subprocess
import threading
import time
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZipFile

from checks import stamp

WEB = stamp.ROOT / "web"
CACHE = stamp.ROOT / ".cache/website"
STORYBOOK = CACHE / "storybook"
PAGE = CACHE / "page"  # reviews/server.py delivers it
SITE = CACHE / "site"  # and the swarm itself this one
BUILT = "src/swarm_cafe/website/built"  # what the package brings along. swarm_cafe/packaged.py finds it
DOCUMENTS = ["design", "architecture"]  # which the assistant reads
# globs from web/. They pass over folders with a dot, so .storybook is named itself
BUILDS_READ = ["package.json", "package-lock.json", "tsconfig.json", "vite.config.ts", "src/**/*"]
STORYBOOK_READS = [*BUILDS_READ, ".storybook/*"]
PAGE_READS = [*BUILDS_READ, "review.html"]
SITE_READS = [*BUILDS_READ, "index.html"]
QUIET = 15.0  # seconds until a running command shows again that it still runs. A gate ends one that says nothing


class NpmFailed(Exception):
    pass


def install(web: Path = WEB) -> None:
    """Installs the packages of the lock file, unless they are there already."""
    wanted = f"{node_version()} {stamp.digest(['package-lock.json'], web)}"
    installed = web / "node_modules/.installed"  # npm deletes the whole folder first, and this file with it
    with locked("install"):
        if _read(installed) == wanted:
            return
        with _shown("Installing the website's packages"):
            code = call(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], web)
        if code != 0:
            raise NpmFailed("npm ci failed, see above")
        installed.write_text(wanted)


def run(script: str, *arguments: str, settings: Mapping[str, str] | None = None) -> int:
    """Runs a script of web/package.json, with these environment variables, and returns its exit code."""
    install()
    return call(["npm", "run", "--silent", script, "--", *arguments], WEB, settings)


def storybook(web: Path = WEB, into: Path = STORYBOOK) -> Path:
    """Builds the Storybook, unless it's there already and nothing it reads has changed."""
    return _built("The Storybook", ["storybook", "--", "--output-dir"], STORYBOOK_READS, web, into)


def page(web: Path = WEB, into: Path = PAGE) -> Path:
    """Builds the review page, unless it's there already and nothing it reads has changed."""
    return _built("The review page", ["page", "--", "--emptyOutDir", "--outDir"], PAGE_READS, web, into)


def site(web: Path = WEB, into: Path = SITE) -> Path:
    """Builds the website, unless it's there already and nothing it reads has changed."""
    return _built("The website", ["site", "--", "--emptyOutDir", "--outDir"], SITE_READS, web, into)


def package(into: Path = stamp.ROOT / BUILT) -> Path:
    """Puts the built website and the documents into the folder that `uv build` takes along. In a checkout, that folder
    has to go afterwards: while it's there, the swarm uses it instead of the website that was built last."""
    built = site()
    shutil.rmtree(into, ignore_errors=True)
    shutil.copytree(built, into / "site", ignore=shutil.ignore_patterns(".built"))
    for name in DOCUMENTS:
        shutil.copytree(stamp.ROOT / "docs" / name, into / "docs" / name)
    return into


def packed(wheel: Path) -> None:
    """Fails when the website isn't in this package."""
    with ZipFile(wheel) as package:
        if f"{BUILT.removeprefix('src/')}/site/index.html" not in package.namelist():
            how = "Build it with `just build`, not with `uv build` alone"
            raise NpmFailed(f"{wheel.name} has no website in it. {how}")


def _built(what: str, script: list[str], reads: list[str], web: Path, into: Path) -> Path:
    install(web)
    wanted = f"{node_version()} {stamp.digest(reads, web)}"
    built = into / ".built"
    with locked(f"build-{into.name}"):
        if _read(built) == wanted:
            return into
        built.unlink(missing_ok=True)
        with _shown(f"{what} is being built"):
            code = call(["npm", "run", "--silent", *script, str(into)], web)
        if code != 0:
            raise NpmFailed(f"{what} couldn't be built, see above")
        built.write_text(wanted)
    return into


def node_version() -> str:
    try:
        return subprocess.run(["node", "--version"], capture_output=True, text=True, check=True).stdout.strip()
    except FileNotFoundError:
        raise NpmFailed("The website needs Node, which isn't installed.") from None


def call(command: list[str], folder: Path, settings: Mapping[str, str] | None = None) -> int:
    quiet = {"STORYBOOK_DISABLE_TELEMETRY": "1", "NPM_CONFIG_UPDATE_NOTIFIER": "false"}
    return subprocess.run(
        command, cwd=folder, env={**os.environ, **quiet, **(settings or {})}, stdin=subprocess.DEVNULL
    ).returncode


@contextmanager
def _shown(what: str) -> Generator[None]:
    """Says what is being done, and again every QUIET seconds until it has ended."""
    started, ended = time.monotonic(), threading.Event()

    def repeat() -> None:
        while not ended.wait(QUIET):
            print(f"{what} … {time.monotonic() - started:.0f} s", flush=True)

    print(what, flush=True)
    repeating = threading.Thread(target=repeat, daemon=True)
    repeating.start()
    try:
        yield
    finally:
        ended.set()
        repeating.join()


def _read(file: Path) -> str | None:
    return file.read_text() if file.exists() else None


@contextmanager
def locked(name: str) -> Generator[None]:
    """Only one process at a time is in here with this name."""
    CACHE.mkdir(parents=True, exist_ok=True)
    with (CACHE / f"{name}.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # until the file is closed
        yield
