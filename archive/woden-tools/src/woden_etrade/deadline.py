"""Hard total deadline for one command, plus a watchdog backstop.

The soft deadline is checked before each request and before each sleep. The
watchdog is one short-lived helper thread. It ends the process with the timeout
exit code if the soft deadline fails to stop a slow call. The main code always
stops and joins it before exit, so no thread stays behind.
"""

import os
import threading

from . import clock, config, output
from .errors import DeadlineExceeded


class Deadline:
    def __init__(self, seconds: float = config.DEFAULT_DEADLINE):
        self.seconds = seconds
        self._end = clock.monotonic() + seconds

    def remaining(self) -> float:
        return self._end - clock.monotonic()

    def check(self) -> None:
        if self.remaining() <= 0:
            raise DeadlineExceeded(f"command deadline of {self.seconds:g} s passed")

    def sleep(self, seconds: float) -> None:
        """Sleep, but fail at once if the sleep would pass the deadline."""
        if seconds >= self.remaining():
            raise DeadlineExceeded(f"command deadline of {self.seconds:g} s passed")
        clock.sleep(seconds)


class Watchdog:
    def __init__(
        self,
        seconds: float,
        exit_fn=os._exit,
        *,
        error: str = "timeout",
        reason: str | None = None,
        exit_code: int = config.EXIT_NETWORK,
    ):
        self._exit = exit_fn
        self._seconds = seconds
        self._error = error
        self._reason = reason or f"command did not finish within {seconds:g} s; stopped"
        self._exit_code = exit_code
        self._lock = threading.Lock()
        self._done = False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="watchdog", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def _run(self) -> None:
        if self._stop.wait(self._seconds):
            return  # the command ended in time
        with self._lock:
            if self._done:
                return
            self._done = True
            output.write_error(self._error, self._reason)
            self._exit(self._exit_code)

    def disarm(self) -> None:
        """Call before writing stdout. After this the watchdog cannot fire."""
        with self._lock:
            self._done = True

    def stop(self) -> None:
        self.disarm()
        self._stop.set()
        if self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join()
