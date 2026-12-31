"""The package brings the website and the documents of the assistant along, so installing it needs no Node."""

import http.client
import os
import shutil
import signal
import socket
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from zipfile import ZipFile

import pytest

from checks import stamp
from swarm_cafe import packaged
from swarm_cafe.home import Home
from swarm_cafe.projects.store import Refusal
from swarm_cafe.website import files
from tests.support.commands import read_until
from website import npm
from website.__main__ import main

INSIDE = "swarm_cafe/website/built"
# omc has an environment of its own, and uv would use that
CLEAN = {name: value for name, value in os.environ.items() if name not in ("UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV")}


def source(folder: Path) -> Path:
    """All that the package is built from, as a checkout has it."""
    shutil.copytree(stamp.ROOT / "src", folder / "src", ignore=shutil.ignore_patterns("__pycache__", "built"))
    for name in ("pyproject.toml", "README.md"):
        shutil.copyfile(stamp.ROOT / name, folder / name)
    return folder


def build(folder: Path) -> Path:
    command = ["uv", "build", "--quiet", "--out-dir", str(folder / "dist")]
    subprocess.run(command, cwd=folder, env=CLEAN, check=True)
    (wheel,) = (folder / "dist").glob("*.whl")
    return wheel


@pytest.fixture(scope="module")
def wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = source(tmp_path_factory.mktemp("package"))
    npm.package(folder / npm.BUILT)
    return build(folder)


def test_the_package_has_the_website_and_the_documents(wheel: Path):
    npm.packed(wheel)
    with ZipFile(wheel) as package:
        names = [
            name.removeprefix(f"{INSIDE}/")
            for name in package.namelist()
            if name.startswith(f"{INSIDE}/") and name[-1] != "/"
        ]
        page = package.read(f"{INSIDE}/site/index.html").decode()
    assets = [name.removeprefix("site") for name in names if name.startswith("site/assets/")]
    scripts = [name for name in assets if name.endswith(".js")]
    assert scripts and any(name in page for name in scripts)
    for font in ("inter", "jetbrains-mono"):
        assert any(name.startswith(f"/assets/{font}-latin-400") and name.endswith(".woff2") for name in assets)
    documents = {
        str(file.relative_to(stamp.ROOT))
        for folder in ("design", "architecture")
        for file in (stamp.ROOT / "docs" / folder).rglob("*.md")
    }
    assert {name for name in names if name.startswith("docs/")} == documents != set()
    assert not [name for name in names if name.endswith(("review.html", ".map", ".built"))]


def test_a_package_without_the_website_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    built = build(source(tmp_path))
    assert main(["packed", str(built)]) == 1
    assert capsys.readouterr().err == (
        f"{built.name} has no website in it. Build it with `just build`, not with `uv build` alone\n"
    )


@pytest.fixture
def nothing_built(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The root of a checkout in which nothing was built."""
    monkeypatch.setattr(packaged, "PACKAGED", tmp_path / "built")
    monkeypatch.setattr(packaged, "CHECKOUT", tmp_path)
    return tmp_path


def test_a_checkout_has_the_website_once_it_is_built(nothing_built: Path):
    with pytest.raises(Refusal) as refused:
        files.files()
    assert str(refused.value) == "The website isn't built. Run `just build` first"
    site = nothing_built / ".cache/website/site"
    site.mkdir(parents=True)
    with pytest.raises(Refusal):  # such as after a build that failed
        files.files()
    (site / "index.html").touch()
    assert files.files() == site
    site = nothing_built / "built/site"
    site.mkdir(parents=True)
    (site / "index.html").touch()
    assert files.files() == site


def test_the_documents_are_those_of_the_package_or_the_checkout(nothing_built: Path):
    with pytest.raises(Refusal, match="documentation"):
        packaged.docs()
    for root in (nothing_built, nothing_built / "built"):
        both = root / "docs/design", root / "docs/architecture"
        for folder in both:
            folder.mkdir(parents=True)
        assert packaged.docs() == both


# ---- installed ------------------------------------------------------------------------------------------------------


def run(*command: str | Path, env: Mapping[str, str] | None = None) -> str:
    done = subprocess.run([str(word) for word in command], cwd=stamp.ROOT, capture_output=True, text=True, env=env)
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.mark.slow
def test_an_installed_package_serves_the_website_without_node(wheel: Path, tmp_path: Path):
    environment = tmp_path / "environment"
    python = environment / "bin/python"
    # what it needs is in uv's cache, since the environment of these tests has it too
    sync = ["uv", "sync", "--quiet", "--frozen", "--offline", "--no-dev", "--no-install-project"]
    run(*sync, "--python", sys.executable, env={**CLEAN, "UV_PROJECT_ENVIRONMENT": str(environment)})
    run("uv", "pip", "install", "--quiet", "--offline", "--python", python, "--no-deps", wheel, env=CLEAN)

    programs = tmp_path / "programs"
    programs.mkdir()
    git = shutil.which("git")
    assert git is not None
    (programs / "git").symlink_to(git)
    (programs / "docker").write_text("#!/bin/sh\n")  # it's there, and has no containers
    (programs / "docker").chmod(0o755)
    settings = {"HOME": str(tmp_path), "PATH": str(programs)}
    assert shutil.which("node", path=settings["PATH"]) is None

    found = run(python, "-I", "-c", "from swarm_cafe.packaged import docs; print(*docs(), sep='\\n')")
    folders = [Path(line) for line in found.splitlines()]
    assert [folder.name for folder in folders] == ["design", "architecture"]
    assert all(folder.is_relative_to(environment) and any(folder.glob("*.md")) for folder in folders)

    home = Home(tmp_path / ".swarmcafe", "installed")
    home.create()
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    home.shared.write_text(home.shared.read_text().replace("port: 4747", f"port: {port}"))
    command = [environment / "bin/swarmcafe", "serve", "--namespace", "installed"]
    with subprocess.Popen(command, cwd=tmp_path, env=settings, stdout=subprocess.PIPE, text=True) as swarm:
        try:
            assert read_until(swarm, "The website is at").endswith(f"http://localhost:{port}\n")
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
            connection.request("GET", "/help", headers={"Host": f"localhost:{port}"})
            answer = connection.getresponse()
            assert answer.status == 200
            with ZipFile(wheel) as package:
                assert answer.read() == package.read(f"{INSIDE}/site/index.html")
            connection.close()
            read_until(swarm, "is running")
            swarm.send_signal(signal.SIGINT)
            assert swarm.wait(60) == 0
        finally:
            swarm.kill()
