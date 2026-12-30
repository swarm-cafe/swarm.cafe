"""Commits what you change in the settings, and pushes each commit of them to the remote that you name as `backup`.

A push has a thread of its own, since the remote can take long to answer. One that fails stops nothing.
"""

import threading
from collections.abc import Callable
from pathlib import Path

from swarm_cafe.home import Home
from swarm_cafe.projects.looking import Looks
from swarm_cafe.repo.central import github_repository
from swarm_cafe.repo.git import GitFailed, Person, person_of_machine
from swarm_cafe.repo.settings_repository import BY_HAND, MAIN, SettingsRepository

type _Seen = tuple[int, int] | None


class Backup:
    def __init__(self, home: Home, address: str | None, looks: Looks, tell: Callable[[str, str], None]):
        """`tell`: you're told each key once."""
        self._home = home
        self._looks = looks
        self._named = False  # there is another remote, once nothing is pushed to the one before
        self._address = address
        self._point_to(address)
        self._branch = home.settings / ".git" / "refs" / "heads" / MAIN
        self._tell = tell
        self._seen: _Seen = None
        self._pushing: threading.Thread | None = None
        self._failed: str | None = None

    def _point_to(self, address: str | None) -> None:
        repository = None if address is None else github_repository(address)
        access = None if repository is None else self._looks.on_github(repository).access
        self._settings = SettingsRepository(self._home.settings, address, access, _person(self._home, self._looks))
        self._wanted = address is not None

    def name(self, address: str | None) -> None:
        """You've named this remote, and it's in the settings already. `look` pushes there. None: you want no backup."""
        self._address, self._named = address, True

    def begin(self) -> None:
        """What was changed while no swarm ran, also when it's wrong: what was there before is in the history."""
        self._commit(BY_HAND)
        self._push()

    def _commit(self, what: str) -> None:
        try:
            self._settings.commit(what)
        except GitFailed as failed:
            self._tell(f"settings not committed: {failed}", f"The settings couldn't be committed. {failed}")

    @property
    def settings(self) -> SettingsRepository:
        return self._settings

    def look(self) -> None:
        """Pushes when there is a new commit, and tells what went wrong with the last push."""
        if self._pushing is not None:
            if self._pushing.is_alive():
                return
            self._say_how_it_went(self._pushing)
        if self._named:
            self._point_to(self._address)
            self._named = False
            self._push()
        elif _seen(self._branch) != self._seen:
            self._push()

    def stop(self) -> None:
        if self._pushing is not None:
            self._say_how_it_went(self._pushing)

    def _say_how_it_went(self, pushing: threading.Thread) -> None:
        pushing.join()  # it ends by itself when the remote doesn't answer
        self._pushing = None
        if self._failed is not None:
            self._tell(f"backup since {self._settings.pushed}: {self._failed}", self._failed)

    def _push(self) -> None:
        self._seen = _seen(self._branch)
        if not self._wanted:
            return

        def push() -> None:
            self._failed = self._settings.push()

        self._pushing = threading.Thread(target=push, name="backup of the settings")
        self._pushing.start()


def _seen(file: Path) -> _Seen:
    """Changes with every commit, and is cheap to look at."""
    try:
        there = file.stat()
    except FileNotFoundError:
        return None
    return there.st_mtime_ns, there.st_ino


def _person(home: Home, looks: Looks) -> Person | None:
    """Whose name these commits have: yours, as this machine or one of the projects knows it."""
    if (person := person_of_machine()) is not None:
        return person
    found = (looks.read(project)[0] for project in home.projects())
    return next((one.author for one in found if one is not None and one.author is not None), None)
