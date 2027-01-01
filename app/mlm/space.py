"""What the application takes on the disk of Home Assistant, and whose it is."""

import os
import shutil
from pathlib import Path

GIB = 1024 ** 3
LOW = 3 * GIB  # people are told before it stops at the reserved space
PARTS = {"undo": ("edits",), "copies": ("copies", "restores"), "repairs": ("repairs",), "index": ("library.db", "app.db", "app.db-wal", "app.db-shm")}


def taken(path: Path, seen: set | None = None) -> int:
    """Each file once: the albums of a ZIP share theirs while they wait. Something may disappear meanwhile."""
    total, left = 0, [str(path)]
    seen = set() if seen is None else seen
    while left:
        where = left.pop()
        try:
            stat = os.lstat(where)
            if os.path.isdir(where) and not os.path.islink(where):
                left += [e.path for e in os.scandir(where)]
            elif (stat.st_dev, stat.st_ino) not in seen:
                seen.add((stat.st_dev, stat.st_ino))
                total += stat.st_size
        except OSError:
            pass
    return total


def used(store, reserved: int) -> dict:
    data, disk, waiting, seen = store.data_dir, shutil.disk_usage(store.data_dir), {}, set()
    for ident, user, name in store.holding():
        mine = waiting.setdefault(user, {"name": name, "count": 0, "size": 0})
        mine["count"] += 1
        mine["size"] += taken(store.staging(ident), seen)
    out = {"waiting": sum(w["size"] for w in waiting.values()), **{k: sum(taken(data / n, seen) for n in names) for k, names in PARTS.items()}}
    total = taken(data)
    return {"free": disk.free, "disk": disk.total, "reserved": reserved, "low": LOW, "total": total,
            "parts": {**out, "rest": max(0, total - sum(out.values()))}, "people": sorted(waiting.values(), key=lambda w: -w["size"])}
