"""Since when each song is in the library, and which album was the last to be imported.

beets notes when it has read each one, and that changes whenever everything is read again. This stays: it goes with the
file when it is moved, and with the album when songs are added to it. Nothing is written in the library.
"""

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

# `own`: that import brought it. If not, it is of the same album. `arrived_before`: what was known of that name before an import.
TABLES = """
CREATE TABLE IF NOT EXISTS arrived (path BLOB PRIMARY KEY, at REAL NOT NULL, import TEXT, own INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS arrived_before (path BLOB, by TEXT, at REAL NOT NULL, import TEXT, own INTEGER NOT NULL, PRIMARY KEY (path, by));
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
OLDEST = 631152000  # 1990. A file from before has no date of its own


@contextmanager
def _db(data_dir: Path):
    db = sqlite3.connect(Path(data_dir) / "app.db", timeout=30, isolation_level=None)
    try:
        db.executescript(TABLES)
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
        except BaseException:
            db.execute("ROLLBACK")
            raise
        db.execute("COMMIT")
    finally:
        db.close()


def came(data_dir: Path, files: list[str], ident: str) -> None:
    """An import has brought them. Can be repeated. What was known of those names is kept, in case it is undone."""
    now = time.time()
    with _db(data_dir) as db:
        for f in map(os.fsencode, files):
            db.execute("INSERT OR IGNORE INTO arrived_before SELECT path, ?, at, import, own FROM arrived WHERE path=? AND NOT (own AND import IS ?)", [ident, f, ident])
            db.execute("INSERT INTO arrived VALUES (?,?,?,1) ON CONFLICT (path) DO UPDATE SET at=excluded.at, import=excluded.import, own=1 WHERE NOT (own AND import IS excluded.import)", [f, now, ident])


def went(data_dir: Path, ident: str) -> None:
    """That import has been undone. Can be repeated. Songs that came later to its album keep their date."""
    with _db(data_dir) as db:
        db.execute("DELETE FROM arrived WHERE import=? AND own", [ident])
        db.execute("INSERT OR IGNORE INTO arrived SELECT path, at, import, own FROM arrived_before WHERE by=?", [ident])
        db.execute("DELETE FROM arrived_before WHERE by=?", [ident])
        db.execute("UPDATE arrived SET import=NULL WHERE import=?", [ident])


def _follow(db, pairs: list[tuple[bytes, bytes]]) -> None:
    """The date goes with the file. The old name keeps it too: it may come back to it."""
    for old, new in pairs:
        if old != new:
            db.execute("INSERT OR REPLACE INTO arrived SELECT ?, at, import, own FROM arrived WHERE path=?", [new, old])
            db.execute("INSERT OR REPLACE INTO arrived_before SELECT ?, by, at, import, own FROM arrived_before WHERE path=?", [new, old])


def renamed(data_dir: Path, pairs: list[tuple[str, str]]) -> None:
    with _db(data_dir) as db:
        _follow(db, [(os.fsencode(old), os.fsencode(new)) for old, new in pairs])


def moved(data_dir: Path, old: str, new: str) -> None:
    before, after = (os.fsencode(p) + b"/" for p in (old, new))
    with _db(data_dir) as db:
        there = [r[0] for r in db.execute("SELECT path FROM arrived WHERE path>=? AND path<?", [before, before[:-1] + b"0"])]
        _follow(db, [(p, after + p[len(before):]) for p in there])


def wanted(data_dir: Path) -> bool:
    """Until 0.1.0.dev13 it was not noted."""
    with _db(data_dir) as db:
        return not db.execute("SELECT 1 FROM meta WHERE key='dated'").fetchone()


def _imports(db) -> list[tuple[bytes, float, str]]:
    """The folder where each import is now, the last ones first, for those of before this was noted."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='imports'").fetchone():
        return []
    moves = []
    for at, record in db.execute("SELECT updated, record FROM edits WHERE state='done' AND json_extract(request, '$.kind')='folder' AND json_extract(request, '$.action')='move' ORDER BY updated"):
        moves += [(at, d["from"], d["to"]) for d in json.loads(record).get("details", []) if d.get("from") and d.get("to")]
    out = []
    for ident, at, folder in db.execute("SELECT id, updated, json_extract(data, '$.imported.folder') FROM imports WHERE state='done' AND json_extract(data, '$.imported.kind')='import' ORDER BY updated DESC"):
        for when, old, new in moves if folder else []:
            if when > at and (folder == old or folder.startswith(f"{old}/")):
                folder = new + folder[len(old):]
        if folder:
            out.append((os.fsencode(folder) + b"/", at, ident))
    return out


def _trashed(db) -> list[tuple[bytes, str, float]]:
    """What is in the trash and may come back: its name, where it is now and when it went there."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='edits'").fetchone():
        return []
    out = []
    for at, record in db.execute("SELECT updated, record FROM edits WHERE state='done' AND json_extract(record, '$.trash') IS NOT NULL ORDER BY updated DESC"):
        record = json.loads(record)
        steps = [s for s in record.get("steps", []) if s.get("do") == "move" and s.get("path")]
        for f in (f for g in record.get("groups", []) for f in g):
            if step := next((s for s in steps if f == s["path"] or f.startswith(f"{s['path']}/")), None):
                out.append((os.fsencode(f), step["to"] + f[len(step["path"]):], at))
    return out


def _written(path: Path, now: float) -> float:
    try:
        at = path.stat().st_mtime
    except (OSError, ValueError):
        return now
    return at if OLDEST < at < now else now


def stamp(library, data_dir: Path, where: Path | None = None) -> None:
    """Give each album of the index the date of its oldest song. `where`: an index that is not in use yet."""
    now, root = time.time(), os.fsencode(str(library.root)) + b"/"
    own = sqlite3.connect(Path(where or data_dir) / "library.db", timeout=30)
    try:
        albums: dict[int, list[bytes]] = {}
        for ident, path in own.execute("SELECT album_id, path FROM items WHERE album_id IS NOT NULL"):
            albums.setdefault(ident, []).append(os.fsencode(path).removeprefix(root))
        with _db(data_dir) as db:
            known = {p: (at, who) for p, at, who in db.execute("SELECT path, at, import FROM arrived")}
            # The first time, or with another library, the files are what there is to go by.
            first = not db.execute("SELECT 1 FROM meta WHERE key='dated'").fetchone() or not any(p in known for paths in albums.values() for p in paths)
            brought, trashed = (_imports(db), _trashed(db)) if first else ([], [])
        # Looking at the files may take long, and meanwhile nobody waits to write. Only the worker writes the dates.
        new, before, dates = [], [], {}
        by = lambda p: next(((at, who) for folder, at, who in brought if p.startswith(folder)), None)  # noqa: E731
        for ident, paths in albums.items():
            beside = min((known[p] for p in paths if p in known), key=lambda d: (d[0], d[1] is None), default=None)
            for p in paths:
                if p not in known:
                    mine = by(p)
                    known[p] = mine or beside or (_written(library.root / os.fsdecode(p), now) if first else now, None)
                    new.append((p, *known[p], bool(mine)))
            dates[ident] = min((known[p] for p in paths), key=lambda d: (d[0], d[1] is None))
        for p, at_trash, at in trashed:
            taken = known.get(p, (0, None))[1]  # something imported has its name now: it comes back if that is undone
            date = next(((when, who) for folder, when, who in brought if p.startswith(folder) and who != taken and when <= at), None) \
                or (_written(library.root / at_trash, at), None)
            if p not in known:
                known[p] = date
                new.append((p, *date, date[1] is not None))
            elif taken:
                before.append((p, taken, *date, date[1] is not None))
        with _db(data_dir) as db:
            db.executemany("INSERT OR IGNORE INTO arrived VALUES (?,?,?,?)", new)
            db.executemany("INSERT OR IGNORE INTO arrived_before VALUES (?,?,?,?,?)", before)
            if albums:
                db.execute("INSERT OR REPLACE INTO meta VALUES ('dated', 'true')")
        with own:
            own.execute("CREATE TABLE IF NOT EXISTS mlm_imported (album_id INTEGER PRIMARY KEY, at REAL NOT NULL)")
            own.execute("DELETE FROM mlm_imported")
            own.executemany("INSERT INTO mlm_imported VALUES (?,?)", [(i, at) for i, (at, who) in dates.items() if who])
            own.executemany("UPDATE albums SET added=? WHERE id=? AND added IS NOT ?", [(at, i, at) for i, (at, _) in dates.items()])
    finally:
        own.close()
