"""Who has to look again: each open page waits here until something was saved."""

import threading


class Changes:
    """They're only counted. What has changed, a page finds out when it looks."""

    def __init__(self) -> None:
        self._last = 0
        self._more = threading.Condition()

    def changed(self) -> None:
        """From any thread. It never waits for a page."""
        with self._more:
            self._last += 1
            self._more.notify_all()

    def newer(self, than: int, patience: float) -> int:
        """Waits until there is a later one, but only so many seconds. Gives back the number of the last one."""
        with self._more:
            self._more.wait_for(lambda: self._last > than, patience)
            return self._last
