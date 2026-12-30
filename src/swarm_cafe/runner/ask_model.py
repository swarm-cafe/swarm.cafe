"""One short request to a model, in a container without a project. It knows nothing about what it's for.

The container can answer several at once: each has a folder of its own there, for all that it writes.
"""

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from threading import Event
from typing import Any, cast

from swarm_cafe.home import remove_folder
from swarm_cafe.providers import Provider, Trouble
from swarm_cafe.runner.containers import Container, Job, package_folders
from swarm_cafe.runner.image import INSIDE, LIVES, PYTHON
from swarm_cafe.runner.record import Record
from swarm_cafe.runner.tool import Reply, Request, Tool
from swarm_cafe.settings import Model, Tools

LOOK = 0.1  # seconds between two looks at whether it has to stop
LONGEST = 120.0  # seconds that an answer may take


def ask_model(
    request: str,
    name: str,
    model: Model,
    provider: Provider,
    secret: str,
    caches: Path,
    tools: Tools,
    container: Container,
    record: Path,
    clock: Callable[[], datetime],
    stop: Event,
) -> str | Trouble:
    """What it answers, or why there is no answer.

    `name`: of its job and its folder, so no other request has it. `caches`: where the package
    folders are. `record`: the file that keeps what is said.
    """
    folder, inside = container.folder / name, f"{LIVES}/{name}"
    for part in ("work", "home", "tmp"):
        (folder / part).mkdir(parents=True)
    kept = Record(record, secret)
    trouble: Trouble | None = None
    said: list[str] = []
    codes: list[object] = []  # with which the request ended

    def handle(given: Request) -> Reply:
        nonlocal trouble
        match given.verb:
            case "request":
                return Reply(True, request)
            case "line":
                message = kept.heard(str(given.arguments.get("text", "")))
                trouble = provider.trouble(message) or trouble
                said.append(_text(message))
                return Reply(True, "")
            case "turn-ended":
                codes.append(given.arguments.get("code"))
                return Reply(True, "", ends=True)
            case verb:
                return Reply(False, f"There is nothing to do with {verb} here.")

    def heard(line: str) -> None:
        kept.heard(line)

    _, variables = package_folders(caches, tools)
    job = Job(
        name=name,
        command=(PYTHON, f"{INSIDE}/agent.py", model.effort or "", *provider.agent(model)),
        folder=Path(inside, "work"),
        variables={
            **variables,
            "SWARM_SOCKET": f"{inside}/socket",
            "HOME": f"{inside}/home",
            "TMPDIR": f"{inside}/tmp",
        },
        secrets={provider.secret_variable: secret},
    )
    try:
        tool = Tool(folder / "socket", handle)
        try:
            running = container.run(job, heard)
            try:
                started = clock()
                while (ended := running.wait(LOOK)) is None and not stop.is_set():
                    if (clock() - started).total_seconds() > LONGEST:
                        break
            finally:
                running.kill()
        finally:
            tool.close()
        if codes == [0]:
            kept.say("ended", clock(), how="handed_in", why="it has answered")
            return kept.clean("".join(said))
        if trouble is None or stop.is_set():
            why = "the agent broke" if ended is not None else f"it didn't answer for {LONGEST:.0f} seconds"
            trouble = Trouble("passing", "it was stopped" if stop.is_set() else f"{why}. {record} says more", None)
        if stop.is_set():
            kept.say("ended", clock(), how="interrupted")
        else:  # as its run ends (`because_of`)
            kept.say("ended", clock(), how="failed" if trouble.kind == "passing" else "interrupted", why=trouble.text)
        return replace(trouble, text=kept.clean(trouble.text))
    finally:
        kept.close()
        try:
            remove_folder(folder)
        except OSError:
            pass  # it goes with the container


def _text(message: dict[str, Any]) -> str:
    """The part of its answer that is in this message."""
    try:
        update = message["params"]["update"]
        if message["method"] == "session/update" and update["sessionUpdate"] == "agent_message_chunk":
            return cast(str, update["content"]["text"])
    except KeyError, TypeError:
        pass
    return ""
