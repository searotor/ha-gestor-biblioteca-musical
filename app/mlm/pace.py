"""Never ask a service faster than it allows, counting the web part and the worker together."""

import email.utils
import fcntl
import time
from pathlib import Path

from .identify import ServiceUnavailable

# Seconds between two questions. LRCLIB publishes about 45 a minute for whoever does not register.
INTERVALS = {"musicbrainz": 1.1, "lrclib": 1.5, "fanarttv": 0.5}
PATIENCE = 10  # more than this is not waited here: whoever asks is told how long
LONGEST, UNSAID = 3600, 30

_folder: Path | None = None
sleep, clock = time.sleep, time.time  # tests replace them


class Wait(ServiceUnavailable):
    """It is not down: it asks to come back later."""

    def __init__(self, seconds: float):
        super().__init__(f"pide esperar {round(seconds)} s")
        self.seconds = max(1, round(seconds))


def setup(data_dir: Path) -> None:
    global _folder
    _folder = Path(data_dir) / "pace"
    _folder.mkdir(exist_ok=True)


def _next(service: str, change) -> float:
    """Read and change, without anybody in between, when the next question may be made."""
    if _folder is None:
        return 0.0
    with open(_folder / service, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        try:
            free = float(f.read() or 0)
        except ValueError:
            free = 0.0
        now = clock()
        free = free if now <= free <= now + LONGEST + 60 else now  # the clock may have been changed
        new, answer = change(now, free)
        f.truncate(0)
        f.write(repr(new))
        return answer


def turn(service: str) -> None:
    """Wait for a turn. If there are too many before, say so instead of taking one."""
    def take(now, free):
        wait = free - now
        return (free, -wait) if wait > PATIENCE else (free + INTERVALS.get(service, 0), wait)
    wait = _next(service, take)
    if wait < 0:
        raise Wait(-wait)
    if wait:
        sleep(wait)


def hold(service: str, asked: str | None) -> float:
    """The service has said to stop. Nobody asks it again until then."""
    seconds = UNSAID
    try:
        seconds = float(asked)
    except (TypeError, ValueError):
        try:
            seconds = email.utils.parsedate_to_datetime(asked).timestamp() - clock()
        except (TypeError, ValueError, IndexError):
            pass
    seconds = min(LONGEST, max(1.0, seconds)) if seconds == seconds else UNSAID
    _next(service, lambda now, free: (max(free, now + seconds), 0.0))
    return seconds
