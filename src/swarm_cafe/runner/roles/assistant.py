"""The assistant in `#help`. It belongs to no project: it knows the documentation, the projects and the accounts, and
can add a project or adopt a repository."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from swarm_cafe.chat.chat import Chat, Newer, Post
from swarm_cafe.chat.reading import Message
from swarm_cafe.chat.team import ASSISTANT
from swarm_cafe.core.inputs import NotAllowed
from swarm_cafe.packaged import docs
from swarm_cafe.runner import request
from swarm_cafe.runner.agent import WENT_THROUGH
from swarm_cafe.runner.commands import Misused, Problems, as_number, listed
from swarm_cafe.runner.desk import Desk
from swarm_cafe.runner.talk import Command, Ending
from swarm_cafe.runner.tool import Reply

if TYPE_CHECKING:
    from swarm_cafe.projects.adding import Asked

FOUND = 12  # so many parts of the documentation
LONG = 1500  # characters of each

_OPTIONS = ("--branch", "--name", "--to")  # of `add`
REPLY = 'Use `swarm reply <message> "<text>"`, with the number of the message that you answer.'
ADD = (
    "Use `swarm add <address>`, with several addresses for one project that has several repositories. "
    "`--branch <branch>` after an address names its branch, and `--name <name>` says how the project is called. "
    "`--to <project>` adds them to a project that is there."
)
ADOPT = (
    "Use `swarm adopt <project> <repository>`, with the names that `swarm projects` shows. The repository can be left "
    "out when the project has only one."
)
FIND = "Use `swarm docs <words>`. It finds the parts of the documentation that have all of them."


class Knows(Protocol):
    """What the swarm says and does for it. It's called in threads that can wait."""

    def projects(self) -> str: ...

    def accounts(self) -> str: ...

    def add(self, asked: Sequence[Asked], name: str | None, to: str | None) -> Reply:
        """What came of it, in words. `to`: a project that is there. None: they become one, called `name`."""
        ...

    def adopt(self, project: str, repository: str | None) -> Reply:
        """`repository`: None for the only one."""
        ...


class Assists:
    """A session in which it answers all that you wrote since the last one."""

    name = ASSISTANT

    def __init__(self, knows: Knows, desk: Desk[Chat], messages: Sequence[Message], run: int):
        """`messages`: those that are new for it. `run`: the number of the session."""
        self._knows = knows
        self._desk = desk
        self._messages = messages
        self._run = run
        self._posts = 0
        self._reminded = False
        self.commands: Mapping[str, Command] = {
            "reply": self._reply,
            "projects": lambda words: Reply(True, knows.projects()),
            "accounts": lambda words: Reply(True, knows.accounts()),
            "add": self._add,
            "adopt": self._adopt,
            "docs": self._docs,
        }

    def request(self) -> str:
        """With what was written since it was started. It has seen that too then."""
        run = self._run

        def look(chat: Chat) -> tuple[list[tuple[int, list[Message]]], set[int]]:
            places = dict.fromkeys(message.place for message in self._messages)
            threads = [(place.thread or 0, chat.read(run, place)) for place in places]
            return threads, {message.id for message in chat.unanswered(run)}

        threads, must = self._desk.ask(look)
        team = self._desk.ask(lambda chat: chat.team)
        said = [
            "\n\n".join(
                [
                    f"### Thread {number}",
                    *(request.message(one, ASSISTANT, team, new=one.id in must, must=one.id in must) for one in there),
                ]
            )
            for number, there in threads
        ]
        text = (request.TEXTS / "assistant.md").read_text().strip()
        where = listed([f"`{one}`" for one in docs()])
        documentation = f"## The documentation\n\nIt's in {where}. You can only read it."
        return "\n\n".join([text, documentation, "## What is new", *said]) + "\n"

    def again(self) -> str:
        """Also what was written meanwhile."""
        return self.request()

    def stopped(self) -> Reply | Ending:
        left = [str(message.id) for message in self._desk.ask(lambda chat: chat.unanswered(self._run))]
        if not left:
            return WENT_THROUGH
        if self._reminded:
            return Ending("failed", f"it stopped without an answer to message {listed(left)}, also after a reminder")
        self._reminded = True
        how = " and ".join(f'`swarm reply {number} "<your answer>"`' for number in left)
        return Reply(True, f"You stopped, but the owner still waits for an answer. Give it now with {how}.")

    # ---- its commands -----------------------------------------------------------------------------------------------

    def _reply(self, words: list[str]) -> Reply:
        number, text = as_number(words[0]) if words else None, " ".join(words[1:]).strip()
        if number is None or not text:
            raise Misused(REPLY)
        place = self._desk.ask(lambda chat: chat.place_of(number))
        if place is None:
            return Reply(False, f"There is no message {number}. {REPLY}")
        self._posts += 1
        post = Post(f"help-{self._run}-{self._posts}", ASSISTANT, place, text, run=self._run)
        try:
            self._desk.ask(lambda chat: chat.hand_in(post))
        except Newer as error:
            team = self._desk.ask(lambda chat: chat.team)
            new = request.messages(error.messages, {}, ASSISTANT, team)
            todo = "If your answer still fits, send it again. Otherwise change it."
            return Reply(False, f"Nothing is sent yet. This was written meanwhile:\n\n{new}\n\n{todo}")
        except NotAllowed as error:
            return Reply(False, str(error))
        return Reply(True, "It's sent.")

    def _add(self, words: list[str]) -> Reply:
        from swarm_cafe.projects.adding import Asked

        wrong = Problems(ADD)
        asked: list[Asked] = []
        left = [part for word in words for part in _parts(word)]
        given: dict[str, str] = {}
        while left:
            word, *left = left
            if word in _OPTIONS:
                value, left = (left[0], left[1:]) if left else ("", [])
                if not value or word == "--branch" and not asked:
                    wrong.misused(f"{word} has nothing {'after' if not value else 'before'} it")
                elif word == "--branch":
                    asked[-1] = Asked(asked[-1].address, value)
                else:
                    given[word] = value
            elif word.startswith("--"):
                wrong.unknown([word])
            else:
                asked.append(Asked(word, None))
        if not asked:
            wrong.misused("the address is missing")
        if len(given) > 1:
            wrong.misused("--name is only for a new project, and --to for one that is there")
        wrong.done()
        return self._knows.add(asked, given.get("--name"), given.get("--to"))

    def _adopt(self, words: list[str]) -> Reply:
        if len(words) not in (1, 2):
            raise Misused(ADOPT)
        project, repository = (*words, None)[:2]
        assert project is not None
        return self._knows.adopt(project, repository)

    def _docs(self, words: list[str]) -> Reply:
        wanted = " ".join(words).casefold().split()
        if not wanted:
            raise Misused(FIND)
        found = [part for file in _files() for part in _sections(file) if all(one in part.casefold() for one in wanted)]
        if not found:
            return Reply(True, "Nothing in the documentation has all these words. Try fewer or other ones.")
        more = f"\n\n({len(found) - FOUND} more. More words find fewer.)" if len(found) > FOUND else ""
        return Reply(True, "\n\n".join(part[:LONG] for part in found[:FOUND]) + more)


def _parts(word: str) -> list[str]:
    name, equals, value = word.partition("=")
    return [name, value] if equals and name in _OPTIONS else [word]


def _files() -> list[Path]:
    return [file for folder in docs() for file in sorted(folder.rglob("*.md"))]


def _sections(file: Path) -> list[str]:
    """Each with its file, from one heading to the next."""
    found: list[list[str]] = [[]]
    for line in file.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            found.append([])
        found[-1].append(line)
    name = file.relative_to(docs()[0].parents[1])
    return [f"{name}:\n" + "\n".join(lines).strip() for lines in found if any(line.strip() for line in lines)]
