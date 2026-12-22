"""One change to a course's index at a time, however many sessions are open on it."""

import functools
import hashlib
import os
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from course_copilot.errors import CourseCopilotError

WAIT = 40.0  # seconds; longer than a hook spends on it
_held: set[str] = set()


class IndexBusy(CourseCopilotError):
    """Another session is changing the index."""


def _grab(file: int) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(file, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


@contextmanager
def index_lock(root: Path) -> Iterator[None]:
    """Hold the course's index. The lock is outside the course, which may be synced, and ends with the process."""
    key = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:24]
    if key in _held:  # by a caller, in this process
        yield
        return
    path = Path(tempfile.gettempdir()) / "course-copilot-hooks" / f"{key}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    file = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        until = time.monotonic() + WAIT
        while not _grab(file):
            if time.monotonic() > until:
                raise IndexBusy("another session is updating this course's index; try again in a moment")
            time.sleep(0.05)
        _held.add(key)
        try:
            yield
        finally:
            _held.discard(key)
    finally:
        os.close(file)


def locked(change: Callable) -> Callable:
    """For a function whose first argument is the course's folder and that changes its index."""
    @functools.wraps(change)
    def held(root: Path, *args, **kwargs):
        with index_lock(root):
            return change(root, *args, **kwargs)
    return held
