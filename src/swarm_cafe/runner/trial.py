"""Tries a sign-in with one short request, in a container of its own. No swarm has to run for that."""

import secrets
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from threading import Event

from swarm_cafe.providers import Provider, Trouble
from swarm_cafe.runner.ask_model import ask_model
from swarm_cafe.runner.containers import Containers, package_folders
from swarm_cafe.settings import Tools

REQUEST = "Reply with OK"


def trial(
    provider: Provider,
    secret: str,
    folder: Path,
    tools: Tools,
    containers: Containers,
    clock: Callable[[], datetime],
    stop: Event | None = None,
) -> Trouble | None:
    """None: it works. `stop`: nobody needs to know it any more. Raises `ContainersFailed` and `BuildFailed`. What is
    said about it is kept in `folder`."""
    name = f"auth-{secrets.token_hex(4)}"
    packages, _ = package_folders(folder / "cache", tools)
    container = containers.begin(name, folder / name, packages, containers.build(tools))
    try:
        there = (folder / "cache", tools, container, folder / f"{name}.ndjson", clock, stop or Event())
        said = ask_model(REQUEST, name, provider.cheapest, provider, secret, *there)
    finally:
        container.stop()
    return said if isinstance(said, Trouble) else None
