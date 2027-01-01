"""Queue, waiting albums and history, in SQLite. Shared by the web and the worker.

States of an import:
  receiving -> queued -> waiting <-> queued, ready
  ready -> done, waiting      done -> undoing -> waiting
  waiting -> joining -> discarded (its songs are now in another waiting album), waiting
  waiting -> discarding -> discarded (it came out of the library: it goes to the trash)
  rejected, discarded: final

States of an edit:
  queued -> done, failed, purged      done -> undoing -> undone, done      done -> expired

States of a song that is being mended (outside the library), or of the one that will take its place:
  receiving -> queued -> ready, hopeless, failed      ready -> accepted
"""

import json
import re
import secrets
import shutil
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path


ENDED = ("rejected", "discarded")
# Edits that are made one after another as a single thing: where to follow it, and how it is called in the history.
GROUPS = {"convert": ("conversion", "conversion_undone", "converted", "convert_failed", "canciones"),
          "genre": ("generos", "genre_undone", "genre_changed", "genre_failed", "álbumes")}
WAITING_PER_PERSON = 100
PRIVATE = ("level", "braked", "released", "settings")  # of the history, only for who administers Home Assistant
KEEP_FILES = ("receiving", "queued", "waiting", "ready", "undoing", "joining", "discarding")
STOPPED = "Un administrador de Home Assistant ha detenido la restauración. Lo ya restaurado se puede deshacer"
PER_HOUR, GONE_PER_HOUR = 1000, 500  # files that a person can change, or take out of the library, before somebody looks
RELEASE = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# Why an album waits, when it is about what was found for it. None: it was not waiting.
FOUND = (None, "not_found", "low_similarity", "tracks_differ", "several_editions", "chosen_release", "other_service", "service_down")
FORGOTTEN = 7 * 86400  # without anybody touching it
LEVELS = ("viewer", "user", "manager")  # those of Home Assistant administrators are never kept
SCHEMA = """
CREATE TABLE IF NOT EXISTS imports (
    id TEXT PRIMARY KEY, created REAL NOT NULL, updated REAL NOT NULL, version INTEGER NOT NULL,
    state TEXT NOT NULL, reason TEXT, message TEXT, user TEXT NOT NULL, user_name TEXT NOT NULL,
    title TEXT, not_before REAL NOT NULL DEFAULT 0,
    data TEXT NOT NULL DEFAULT '{}', decision TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS imports_state ON imports (state, created);
CREATE TABLE IF NOT EXISTS journal (import TEXT PRIMARY KEY, record TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY, at REAL NOT NULL, user TEXT, user_name TEXT, action TEXT NOT NULL,
    title TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS edits (
    id TEXT PRIMARY KEY, created REAL NOT NULL, updated REAL NOT NULL, state TEXT NOT NULL, reason TEXT,
    message TEXT, user TEXT NOT NULL, user_name TEXT NOT NULL, title TEXT, size INTEGER NOT NULL DEFAULT 0,
    not_before REAL NOT NULL DEFAULT 0, request TEXT NOT NULL, record TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS edits_state ON edits (state, created);
CREATE TABLE IF NOT EXISTS lookups (
    id TEXT PRIMARY KEY, created REAL NOT NULL, state TEXT NOT NULL, request TEXT NOT NULL, result TEXT);
CREATE TABLE IF NOT EXISTS people (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, level TEXT, first REAL NOT NULL, last REAL NOT NULL,
    admin INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL, state TEXT NOT NULL,
    message TEXT, user TEXT, user_name TEXT NOT NULL, title TEXT, not_before REAL NOT NULL DEFAULT 0,
    data TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS spent (at REAL NOT NULL, user TEXT NOT NULL, files INTEGER NOT NULL, gone INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS genres (name TEXT PRIMARY KEY, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS checked (path TEXT PRIMARY KEY, seen TEXT NOT NULL, problem TEXT);
CREATE TABLE IF NOT EXISTS remembered (path TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS repairs (
    id TEXT PRIMARY KEY, batch TEXT NOT NULL, kind TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL, state TEXT NOT NULL,
    reason TEXT, user TEXT NOT NULL, user_name TEXT NOT NULL, path TEXT NOT NULL, version TEXT NOT NULL, data TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS noticed (user TEXT NOT NULL, key TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (user, key));
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def files_of(request: dict) -> set[str]:
    """What an edit was about: files, or folders with what was wanted for them."""
    if "asked" in request:
        return set(request["asked"])
    kind, action = request.get("kind", "edit"), request.get("action")
    if action == "purge":
        return {f"purge:{e}" for e in request.get("entries", [])}
    out = {s["path"] for s in request.get("songs", [])} | set(request.get("paths", [])) | {f["path"] for f in request.get("files", [])}
    out |= {f"{k}:{f}" for k in ("cover", "artist_image") for f in (request.get(k) or {}).get("folders", {})}
    return out | ({request["path"]} if kind in ("folder", "convert") and not out and request.get("path") else set())


def wanted_of(request: dict) -> set[str]:
    """What an edit was going to change in its files."""
    if "what" in request:
        return set(request["what"])
    if request.get("kind") == "genre":
        return {"genres"}
    parts = [request.get("fields") or {}, *(request.get("each") or {}).values(), *(request.get("release") or {}).values()]
    return {k for part in parts if isinstance(part, dict) for k in part} | {k for k in ("cover", "artist_image") if request.get(k)}


class Refused(Exception):
    """The message is shown to the person."""


class Busy(Exception):
    """Somebody is already changing that. `ref` says where to follow it."""

    def __init__(self, change: dict):
        super().__init__(change["ref"])
        self.ref, self.title = change["ref"], change["title"]


class Store:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        (self.data_dir / "staging").mkdir(exist_ok=True)
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            if "ref" not in [r["name"] for r in db.execute("PRAGMA table_info(history)")]:
                db.execute("ALTER TABLE history ADD COLUMN ref TEXT")
            if "user" not in [r["name"] for r in db.execute("PRAGMA table_info(lookups)")]:
                db.execute("ALTER TABLE lookups ADD COLUMN user TEXT")
            # Until 0.1.0.dev2 it did not say whose it was.
            db.execute("UPDATE imports SET data=json_set(data, '$.undone', json_array(user)) WHERE json_type(data, '$.undone')='true'")

    @contextmanager
    def _db(self):
        """One transaction: all or nothing."""
        db = sqlite3.connect(self.data_dir / "app.db", timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA synchronous=FULL")
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def change(self):
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    def staging(self, ident: str) -> Path:
        return self.data_dir / "staging" / ident

    # --- Imports

    def create_import(self, user: str, user_name: str, db=None, **values) -> str:
        ident, now = secrets.token_hex(16), time.time()
        row = {"id": ident, "created": now, "updated": now, "version": 1, "state": "receiving",
               "user": user, "user_name": user_name, **values}
        row = {k: json.dumps(v) if k in ("data", "decision") else v for k, v in row.items()}
        sql = f"INSERT INTO imports ({','.join(row)}) VALUES ({','.join('?' * len(row))})"
        if db:
            db.execute(sql, list(row.values()))
        else:
            with self.change() as db:
                db.execute(sql, list(row.values()))
        return ident

    @staticmethod
    def _item(row) -> dict | None:
        if row is None:
            return None
        return {**dict(row), "data": json.loads(row["data"]), "decision": json.loads(row["decision"])}

    def get(self, ident: str) -> dict | None:
        with self._db() as db:
            return self._item(db.execute("SELECT * FROM imports WHERE id=?", [ident]).fetchone())

    def imports(self, states: tuple = (), limit: int = 200) -> list[dict]:
        where = f"WHERE state IN ({','.join('?' * len(states))})" if states else ""
        with self._db() as db:
            rows = db.execute(f"SELECT * FROM imports {where} ORDER BY created DESC LIMIT ?",
                              [*states, limit]).fetchall()
        return [self._item(r) for r in rows]

    def count(self, states: tuple, user: str | None = None) -> int:
        with self._db() as db:
            return db.execute(f"SELECT count(*) FROM imports WHERE state IN ({','.join('?' * len(states))})"
                              + (" AND user=?" if user else ""), [*states, *([user] if user else [])]).fetchone()[0]

    def update(self, ident: str, db=None, **values) -> None:
        """For the worker, which is the only one changing an import that is not waiting."""
        values = {"updated": time.time()} | {k: json.dumps(v) if k in ("data", "decision") else v for k, v in values.items()}
        sql = f"UPDATE imports SET {','.join(f'{k}=?' for k in values)}, version=version+1 WHERE id=?"
        args = [*values.values(), ident]
        if db:
            db.execute(sql, args)
        else:
            with self.change() as db:
                db.execute(sql, args)

    def _move(self, ident: str, version: int | None, before: str, after: str, **values) -> bool:
        """Change the state only if nobody else did it first."""
        values = {"state": after, "reason": None, "message": None, "not_before": 0, **values}
        sql = (f"UPDATE imports SET {','.join(f'{k}=?' for k in values)}, updated=?, version=version+1 "
               "WHERE id=? AND state=?" + (" AND version=?" if version is not None else ""))
        args = [*values.values(), time.time(), ident, before] + ([version] if version is not None else [])
        with self.change() as db:
            return db.execute(sql, args).rowcount == 1

    def submit(self, ident: str, files: list[dict], extract: bool = False) -> bool:
        return self._move(ident, None, "receiving", "queued", data=json.dumps({"files": files, **({"extract": True} if extract else {})}))

    def decide(self, ident: str, version: int, decision: dict, user: str, user_name: str, manager: bool = False) -> bool:
        """What a person chose for a waiting album: candidate, as_is, complete, join, correct, search or discard."""
        action = decision["action"]
        after = {"candidate": "ready", "as_is": "ready", "complete": "ready", "join": "joining",
                 "search": "queued", "correct": "queued", "discard": "discarded"}[action]
        item = self.get(ident)
        if item is None or item["version"] != version:
            return False
        decision = {**decision, "user": user, "user_name": user_name}
        if item["data"].get("undone"):  # there may be no other copy of what came out of the library
            if action == "discard":
                if not manager and set(item["data"]["undone"]) != {user}:
                    raise Refused("Ese álbum estaba en la biblioteca y lo subió otra persona. Solo lo puede llevar a la papelera un administrador de la música")
                after = "discarding"
            if decision.get("skip"):
                raise Refused("Ese álbum estaba en la biblioteca y sus canciones no se pueden descartar por separado. "
                              "Puedes descartarlo entero: irá a la papelera")
        if (path := decision.get("replace")) and not any(
                d["path"] == path and d.get("folders") == 1 for d in (item or {"data": {}})["data"].get("duplicates", [])):
            return False
        if (decision.get("keep_both") or decision.get("replace")) and item:
            decision["accepted"] = [d["path"] for d in item["data"].get("duplicates", [])]
        data = item["data"]
        if "tracks" not in data and action not in ("search", "discard"):
            return False  # it could not be analysed
        if action == "complete" and decision["path"] not in [d["path"] for d in data.get("duplicates", [])]:
            return False  # only one of those on the screen
        if decision.pop("skip", False):
            shown = data.get("clashes") or {}
            same = shown.get("target") == decision.get("path", decision.get("into"))
            decision["skipped"] = [c["stored"] for c in shown["songs"]] if shown and same else []
        if not self._move(ident, version, "waiting", after, decision=json.dumps(decision)):
            return False
        if after == "discarded":
            self.log(user, user_name, "discarded", item["title"])
        return True

    def joined(self, item: dict, other: dict, data: dict) -> bool:
        """The songs of `item` are now in `other`, which starts again. False if `other` has changed."""
        release = other["decision"].get("release")
        with self.change() as db:
            moved = db.execute(
                "UPDATE imports SET state='queued', reason=NULL, message=NULL, not_before=0, data=?, decision=?, "
                "updated=?, version=version+1 WHERE id=? AND state='waiting' AND version=?",
                [json.dumps(data), json.dumps({"release": release} if release else {}), time.time(),
                 other["id"], other["version"]]).rowcount == 1
            if moved:
                who = item["decision"]
                self.update(item["id"], db, state="discarded", reason=None,
                            data={"files": item["data"]["files"], "joined": other["id"]})
                self.log(who.get("user"), who.get("user_name"), "joined", other["title"], None, db)
        return moved

    def drop_retired(self) -> None:
        """What was found by services that are no longer offered: their releases are not of MusicBrainz.
        The albums go on waiting. Before starting to work, so nobody is in the middle of anything."""
        def ours(release) -> bool:
            return not release or RELEASE.fullmatch(str(release)) is not None
        with self.change() as db:
            for row in db.execute("SELECT * FROM imports WHERE id NOT IN (SELECT import FROM journal)").fetchall():
                item = self._item(row)
                data, decision = item["data"], item["decision"]
                new = {k: item[k] for k in ("state", "reason", "message", "not_before", "updated")}
                if item["state"] == "queued" and decision.get("action") == "refresh":  # nobody decided it: the album had only been opened
                    before = decision.get("before") or {}
                    new |= {"state": "waiting", "reason": before.get("reason"), "message": before.get("message"), "updated": before.get("updated", item["updated"])}
                    decision = before.get("decision") or {}
                found, lost = data.get("candidates") or [], not ours(decision.get("release"))
                kept = [c for c in found if ours(c["release"])]
                if lost:
                    decision = {}
                    new["state"] = "waiting" if new["state"] in ("ready", "queued") else new["state"]
                if new["state"] == "waiting":
                    down = new["reason"] == "service_down" and "MusicBrainz" in (new["message"] or "") and not lost
                    if down:
                        new["message"] = "No responde: MusicBrainz"
                    elif lost and item["state"] != "waiting" or new["reason"] in FOUND and (lost or len(kept) < len(found) or new["reason"] in ("other_service", "service_down")):
                        # Without a date to search again: that could import what a person was going to decide.
                        new |= {"reason": "undone" if data.get("undone") else "low_similarity" if kept else "not_found", "message": None, "not_before": 0}
                new |= {"decision": json.dumps(decision), "data": json.dumps({
                    **{k: v for k, v in data.items() if k not in ("expired", "found_at")}, **({"candidates": kept} if found else {})})}
                if any(new[k] != row[k] for k in new):
                    db.execute(f"UPDATE imports SET {','.join(f'{k}=?' for k in new)}, version=version+1 WHERE id=?", [*new.values(), row["id"]])
            for row in db.execute("SELECT id, request, result FROM lookups").fetchall():
                releases = [json.loads(row["request"]).get("release"), *(c["release"] for c in json.loads(row["result"] or "null") or [])]
                if not all(map(ours, releases)):
                    db.execute("DELETE FROM lookups WHERE id=?", [row["id"]])

    def forgotten(self, user: str | None = None) -> dict:
        """Albums that have been waiting for long, those of a person or all of them."""
        with self._db() as db:
            found = db.execute("SELECT count(*), coalesce(sum(json_extract(data, '$.size')), 0) FROM imports WHERE state='waiting' AND updated<?"
                               + (" AND user=?" if user else ""), [time.time() - FORGOTTEN, *([user] if user else [])]).fetchone()
        return {"count": found[0], "size": found[1]}

    def request_undo(self, ident: str, version: int, user: str, user_name: str) -> bool:
        return self._move(ident, version, "done", "undoing",
                          decision=json.dumps({"user": user, "user_name": user_name}))

    def cancel(self, ident: str) -> bool:
        return self._move(ident, None, "receiving", "discarded")

    def wake(self, ident: str) -> None:
        with self.change() as db:
            db.execute("UPDATE imports SET not_before=0 WHERE id=?", [ident])

    def search_again(self) -> None:
        """The next album waiting for a service that did not answer, when it is time to ask again.
        Only one: until its turn comes, a person may decide about it."""
        with self._db() as db:
            due = db.execute("SELECT id, version, message FROM imports WHERE state='waiting' AND reason='service_down' AND not_before>0 AND not_before<=? "
                             # Not while another one is going to be put with it.
                             "AND id NOT IN (SELECT json_extract(decision, '$.into') FROM imports WHERE state='joining' AND json_extract(decision, '$.into') IS NOT NULL) ORDER BY created LIMIT 1", [time.time()]).fetchall()
        for row in due:
            self._move(row["id"], row["version"], "waiting", "queued", reason="service_down", message=row["message"])

    def next(self, states: tuple, again: bool = False) -> dict | None:
        """`again`: those of a service that did not answer, which are asked only when there is nothing else."""
        marks = ",".join("?" * len(states))
        with self._db() as db:
            return self._item(db.execute(
                f"SELECT * FROM imports WHERE state IN ({marks}) AND not_before<=? AND (state='queued' AND reason IS 'service_down')=? "
                "ORDER BY created LIMIT 1", [*states, time.time(), again]).fetchone())

    def receiving_repairs(self) -> int:
        """Bytes of the copies that are still coming."""
        with self._db() as db:
            there = [(r[0], json.loads(r[1])) for r in db.execute("SELECT id, data FROM repairs WHERE state='receiving'")]
        left = 0
        for ident, data in there:
            try:
                left += max(0, data["expected"] - (self.data_dir / "repairs" / ident / data["stored"]).stat().st_size)
            except FileNotFoundError:
                left += data["expected"]
        return left

    def forget_receiving(self) -> None:
        """Uploads do not survive a restart of the web part."""
        with self.change() as db:
            db.execute("UPDATE imports SET state='discarded', version=version+1 WHERE state='receiving'")
            db.execute("UPDATE jobs SET state='discarded' WHERE state='receiving'")

    def clean_staging(self) -> None:
        """Remove the files of finished imports. Only looks at names this program creates."""
        with self._db() as db:
            keep = {r[0] for r in db.execute(
                f"SELECT id FROM imports WHERE state IN ({','.join('?' * len(KEEP_FILES))})", KEEP_FILES)}
        for folder in (self.data_dir / "staging").iterdir():
            if folder.name not in keep:
                shutil.rmtree(folder, ignore_errors=True)

    # --- Edits of what is in the library

    def edit_folder(self, ident: str) -> Path:
        return self.data_dir / "edits" / ident

    @staticmethod
    def new_id() -> str:
        return secrets.token_hex(16)

    def create_edit(self, ident: str, user: str, user_name: str, title: str, request: dict, db=None, wanted: set[str] | None = None) -> None:
        """`wanted`: the files and folders that nobody else can be changing."""
        if db is None:
            with self.change() as db:
                return self.create_edit(ident, user, user_name, title, request, db, wanted)
        self.free(wanted, db)
        now = time.time()
        db.execute("INSERT INTO edits (id, created, updated, state, user, user_name, title, request) "
                   "VALUES (?,?,?,'queued',?,?,?,?)", [ident, now, now, user, user_name, title, json.dumps(request)])

    @staticmethod
    def _edit(row) -> dict | None:
        return row and {**dict(row), "request": json.loads(row["request"]), "record": json.loads(row["record"])}

    def get_edit(self, ident: str) -> dict | None:
        with self._db() as db:
            return self._edit(db.execute("SELECT * FROM edits WHERE id=?", [ident]).fetchone())

    # --- What is being changed now

    def saving(self, db=None, held: bool = False) -> list[dict]:
        """Changes that have been asked and have not ended, with the files and folders of each one.

        Those of somebody who has been stopped do not count, unless `held`: they may wait for days.
        """
        if db is None:
            with self._db() as db:
                return self.saving(db, held)
        row = db.execute("SELECT value FROM meta WHERE key='brakes'").fetchone()
        stopped, out = json.loads(row[0]) if row else {}, []
        for row in db.execute("SELECT * FROM edits WHERE state IN ('queued', 'undoing') ORDER BY created, rowid"):
            edit = self._edit(row)
            request, record, undoing = edit["request"], edit["record"], edit["state"] == "undoing"
            stop = edit["user"] in stopped and not undoing
            if stop and not held:
                continue
            kind, action = request.get("kind", "edit"), request.get("action")
            paths = {s["path"] for s in request.get("songs", [])} | set(request.get("paths", [])) | {f[k] for f in request.get("files", []) for k in ("path", "new")} \
                if action != "purge" else set()
            paths |= {op["path"] for op in record.get("ops", [])} | {p for g in record.get("groups", []) for p in g} if undoing else set()
            where = {request.get("path"), request.get("to")} if kind == "folder" and action != "purge" else set()
            where |= {f for k in ("cover", "artist_image") for f in (request.get(k) or {}).get("folders", {})}
            if kind == "convert":
                paths.add(request["path"])
            group = request.get("group") if kind in GROUPS or action == "retire" else None
            out.append({"id": edit["id"], "kind": action if kind == "folder" else kind, "state": edit["state"], "title": edit["title"],
                        "user_name": request["undone_by"][1] if undoing else edit["user_name"], "at": edit["updated"] if undoing else edit["created"],
                        "message": edit["message"], "reason": edit["reason"], "group": group, "job": request.get("job"),
                        "paths": paths, "folders": where - {None, ""}, "held": stop, "user": edit["user"], "created": edit["created"],
                        "ref": f"{GROUPS.get(kind, GROUPS['convert'])[0]}/{group}" if group else f"restauracion/{request['job']}" if request.get("job") else f"cambio/{edit['id']}"})
        for row in db.execute("SELECT * FROM imports WHERE state IN ('ready', 'undoing', 'discarding') ORDER BY created"):
            item = self._item(row)
            data, decision, undoing = item["data"], item["decision"], item["state"] == "undoing"
            where = {(data.get("imported") or {}).get("folder")} if undoing else {decision.get("path"), decision.get("replace")}
            out.append({"id": item["id"], "kind": "import", "state": item["state"], "title": item["title"], "user_name": decision.get("user_name") or item["user_name"],
                        "at": item["updated"], "message": item["message"], "reason": item["reason"], "group": None, "job": None, "paths": set(),
                        "folders": where - {None, ""}, "held": False, "user": item["user"], "created": item["created"], "ref": f"importacion/{item['id']}"})
        return out

    def free(self, wanted: set[str] | None, db=None, but: str | None = None) -> None:
        """`but`: a group that does not get in its own way."""
        if db is None:
            with self._db() as db:
                return self.free(wanted, db, but)
        from .index import touches, whole_albums
        if not wanted or not (now := [c for c in self.saving(db) if not but or c["group"] != but]):
            return
        wanted = whole_albums(self.data_dir, set(wanted))
        if one := next((c for c in now if touches(c, wanted)), None):
            raise Busy(one)

    # --- Groups: one edit for each song or album, and all of them together one change

    def group(self, ident: str, db=None) -> list[dict]:
        if db is None:
            with self._db() as db:
                return self.group(ident, db)
        return [self._edit(r) for r in db.execute(
            "SELECT * FROM edits WHERE json_extract(request, '$.group')=? ORDER BY created, rowid", [ident])]

    def group_ended(self, edit: dict, db) -> None:
        """Write it down once, when the last song ends."""
        kind = edit["request"].get("kind")
        if kind not in GROUPS:
            return
        ident, (where, undone, changed, failed, what) = edit["request"]["group"], GROUPS[kind]
        states = [e["state"] for e in self.group(ident, db) if e["request"]["kind"] == kind]
        if any(s in ("queued", "undoing") for s in states):
            return
        undoing = edit["state"] == "undoing"
        who = edit["request"].get("undone_by") if undoing else [edit["user"], edit["user_name"]]
        done = states.count("undone" if undoing else "done")
        title = edit["request"].get("group_title") or edit["title"]
        self.log(*who, undone if undoing else changed if done else failed, title,
                 f"{done} de {len(states)} {what}" if len(states) > 1 else None, db, ref=f"{where}/{ident}")

    def undo_group(self, ident: str, user: str, user_name: str) -> int:
        """First the originals come back from the trash, and then the new ones are taken away."""
        with self.change() as db:
            found = [e for e in self.group(ident, db) if e["state"] == "done"]
            self.free(self.group_paths(found), db, ident)
            for edit in found:
                self.update_edit(edit["id"], db, state="undoing", reason=None, message=None, not_before=0,
                                 request={**edit["request"], "undone_by": [user, user_name], "tries": 0})
        return len(found)

    @staticmethod
    def group_paths(edits: list[dict]) -> set[str]:
        return {p for e in edits for p in (e["request"].get("path"), *(op["path"] for op in e["record"].get("ops", [])),
                                           *(f[k] for f in e["request"].get("files", []) for k in ("path", "new"))) if p}

    def start_song(self, edit: dict) -> bool:
        """Count the attempts of a conversion. False if somebody has cancelled it meanwhile."""
        with self.change() as db:
            return db.execute("UPDATE edits SET request=json_set(request, '$.tries', ?) WHERE id=? AND state=?",
                              [edit["request"].get("tries", 0) + 1, edit["id"], edit["state"]]).rowcount == 1

    def not_begun(self, ident: str, db=None) -> list[dict]:
        """The songs whose turn has not come. One that was cut half way will be finished, whatever anybody says."""
        if db is None:
            with self._db() as db:
                return self.not_begun(ident, db)
        begun = {row[0] for row in db.execute("SELECT import FROM journal")}
        return [e for e in self.group(ident, db) if e["request"]["kind"] in GROUPS and e["state"] == "queued"
                and not e["request"].get("tries") and e["id"] not in begun]

    def cancel_group(self, ident: str) -> int:
        with self.change() as db:
            waiting = self.not_begun(ident, db)
            for edit in waiting:
                self.update_edit(edit["id"], db, state="failed", reason="cancelled", message=None)
            if waiting:
                self.group_ended(waiting[-1], db)
        return len(waiting)

    # --- Genres that somebody has created and may not have any song yet

    def genres(self) -> set[str]:
        with self._db() as db:
            return {r[0] for r in db.execute("SELECT name FROM genres")}

    def choose_genres(self, add: str | None, drop: list[str], db) -> None:
        for name in drop:
            db.execute("DELETE FROM genres WHERE name=?", [name])
        if add:
            db.execute("INSERT OR IGNORE INTO genres VALUES (?,?)", [add, time.time()])

    def count_others(self, more: int, db) -> None:
        row = db.execute("SELECT value FROM meta WHERE key='others'").fetchone()
        db.execute("INSERT OR REPLACE INTO meta VALUES ('others', ?)", [json.dumps(max(0, (json.loads(row[0]) or 0 if row else 0) + more))])

    def next_edit(self, grouped: bool = False) -> dict | None:
        """The groups apart, because they are long and can wait."""
        with self._db() as db:
            return self._edit(db.execute("SELECT * FROM edits WHERE state IN ('queued', 'undoing') AND not_before<=? "
                                         "AND NOT (state='queued' AND user IN (SELECT key FROM json_each("
                                         "coalesce((SELECT value FROM meta WHERE key='brakes'), '{}')))) "
                                         "AND (coalesce(json_extract(request, '$.kind'), '') IN ('convert', 'genre'))=? "
                                         "ORDER BY created, rowid LIMIT 1", [time.time(), grouped]).fetchone())

    def update_edit(self, ident: str, db=None, **values) -> None:
        values = {k: json.dumps(v) if k in ("request", "record") else v for k, v in values.items()}
        sql, args = f"UPDATE edits SET {','.join(f'{k}=?' for k in values)}, updated=? WHERE id=?", [*values.values(), time.time(), ident]
        if db:
            db.execute(sql, args)
        else:
            with self.change() as db:
                db.execute(sql, args)

    def request_edit_undo(self, ident: str, user: str, user_name: str, anyway: bool = False) -> bool:
        edit = self.get_edit(ident)
        if not edit:
            return False
        with self.change() as db:
            if edit["state"] == "done":
                self.free(self.touched(edit), db)
            return db.execute(
                "UPDATE edits SET state='undoing', reason=NULL, message=NULL, not_before=0, updated=?, request=? "
                "WHERE id=? AND state='done'",
                [time.time(), json.dumps({**edit["request"], "undone_by": [user, user_name], "tries": 0, "anyway": anyway}), ident]).rowcount == 1

    @staticmethod
    def touched(edit: dict) -> set[str]:
        record = edit["record"]
        return {op["path"] for op in record.get("ops", [])} | {p for g in record.get("groups", []) for p in g} \
            | {d[k] for d in record.get("details", []) for k in ("from", "to") if d.get(k) and d[k] != "_papelera"}

    def waiting_size(self, user: str) -> int:
        """Bytes of the files of a person that are waiting."""
        with self._db() as db:
            # Once opened, what it takes; before that, what was received.
            return db.execute("SELECT coalesce(sum(coalesce(json_extract(data, '$.size'), (SELECT sum(json_extract(f.value, '$.size')) "
                              "FROM json_each(imports.data, '$.files') f))), 0) FROM imports "
                              f"WHERE user=? AND state IN ({','.join('?' * len(KEEP_FILES))})", [user, *KEEP_FILES]).fetchone()[0]

    def holding(self) -> list[tuple[str, str, str]]:
        """The uploads whose files are kept, and of whom."""
        with self._db() as db:
            return [tuple(r) for r in db.execute(f"SELECT id, user, user_name FROM imports WHERE state IN ({','.join('?' * len(KEEP_FILES))}) ORDER BY created DESC", KEEP_FILES)]

    def pending_edits(self, user: str | None = None) -> int:
        with self._db() as db:
            return db.execute("SELECT count(DISTINCT coalesce(json_extract(request, '$.group'), id)) FROM edits WHERE state IN ('queued', 'undoing')" + (" AND user=?" if user else ""),
                              [user] if user else []).fetchone()[0]

    # --- The brake: an account that changes too much in a short time stops until somebody looks

    def brakes(self) -> list[dict]:
        return [{"person": k, **v, "queued": self.pending_edits(k)} for k, v in self.meta("brakes", {}).items()]

    def braked(self, user: str) -> bool:
        return user in self.meta("brakes", {})

    def lately(self, user: str) -> int:
        """How many files this person has asked to change in the last hour."""
        with self._db() as db:
            return db.execute("SELECT coalesce(sum(files), 0) FROM spent WHERE user=? AND at>?", [user, time.time() - 3600]).fetchone()[0]

    def spend(self, user: str, user_name: str, files: int, gone: int = 0) -> bool:
        """False if it is too much. What was already waiting to be done also stops."""
        now = time.time()
        with self.change() as db:
            row = db.execute("SELECT value FROM meta WHERE key='brakes'").fetchone()
            brakes = json.loads(row[0]) if row else {}
            if user in brakes:
                return False
            db.execute("DELETE FROM spent WHERE at<?", [now - 3600])
            before = db.execute("SELECT coalesce(sum(files), 0), coalesce(sum(gone), 0) FROM spent WHERE user=?", [user]).fetchone()
            if before[0] + files > PER_HOUR or before[1] + gone > GONE_PER_HOUR:
                row = db.execute("SELECT value FROM meta WHERE key=?", [f"pass:{user}"]).fetchone()
                free = json.loads(row[0]) if row else None
                db.execute("DELETE FROM meta WHERE key=?", [f"pass:{user}"])  # only once
                if free and now < free["until"] and files <= free["files"] and gone <= free["gone"]:
                    return True
                brakes[user] = {"name": user_name, "at": now, "files": before[0] + files, "gone": before[1] + gone,
                                "asked": [files, gone]}
                db.execute("INSERT OR REPLACE INTO meta VALUES ('brakes', ?)", [json.dumps(brakes)])
                self.log(user, user_name, "braked", f"{before[0] + files} archivos en menos de una hora", None, db)
                return False
            db.execute("INSERT INTO spent VALUES (?,?,?,?)", [now, user, files, gone])
        return True

    def release(self, person: str, drop: bool, user: str, user_name: str) -> None:
        with self.change() as db:
            row = db.execute("SELECT value FROM meta WHERE key='brakes'").fetchone()
            brakes = json.loads(row[0]) if row else {}
            found = brakes.pop(person, None)
            if found is None:
                return
            db.execute("INSERT OR REPLACE INTO meta VALUES ('brakes', ?)", [json.dumps(brakes)])
            db.execute("DELETE FROM spent WHERE user=?", [person])
            if not drop:  # what was asked may be too much by itself, and now somebody has seen it
                asked = found.get("asked", [0, 0])
                db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", [f"pass:{person}", json.dumps(
                    {"until": time.time() + 86400, "files": asked[0], "gone": asked[1]})])
            else:
                db.execute("DELETE FROM meta WHERE key=?", [f"pass:{person}"])
                for job in db.execute("SELECT id, title FROM jobs WHERE state='restoring' AND user=?", [person]).fetchall():
                    db.execute("UPDATE jobs SET state='failed', message=?, updated=? WHERE id=?", [STOPPED, time.time(), job["id"]])
                    self.log(person, found["name"], "restore_failed", job["title"], STOPPED, db, ref=f"restauracion/{job['id']}")
                now = time.time()
                db.execute("UPDATE edits SET state='failed', reason='stopped', updated=? WHERE state='queued' AND user=? "
                           "AND id NOT IN (SELECT import FROM journal)", [now, person])
                for row in db.execute("SELECT * FROM edits WHERE state='failed' AND reason='stopped' AND user=? AND updated=? AND json_extract(request, '$.kind') IN ('convert', 'genre') "
                                      "GROUP BY json_extract(request, '$.group')", [person, now]).fetchall():
                    self.group_ended(self._edit(row), db)
            self.log(user, user_name, "released", found["name"], None, db)

    def _shrink(self, db, days: int) -> None:
        """A request can be large, and nobody needs it once the edit has ended."""
        for row in db.execute("SELECT id, state, request FROM edits WHERE state IN ('failed', 'expired', 'undone', 'purged') AND length(request)>1000").fetchall():
            request = json.loads(row["request"])
            if "asked" in request:
                continue
            kept = {k: v for k, v in request.items() if k in ("kind", "action", "job", "batch", "undone_by", "group", "path", "to", "group_title")}
            if row["state"] == "failed":  # to know whether it is done later
                kept |= {"asked": sorted(files_of(request)), "what": sorted(wanted_of(request)), "missing": request.get("missing", False)}
            db.execute("UPDATE edits SET request=? WHERE id=?", [json.dumps(kept), row["id"]])
        db.execute("DELETE FROM edits WHERE state='failed' AND updated<? AND json_extract(request, '$.job') IS NULL", [time.time() - days * 86400])

    def shrink(self, days: int) -> None:
        with self.change() as db:
            self._shrink(db, days)

    def trashed(self) -> list[dict]:
        with self._db() as db:
            return [self._edit(r) for r in db.execute(
                "SELECT * FROM edits WHERE state='done' AND json_extract(record, '$.trash') IS NOT NULL")]

    def returned(self) -> dict[str, tuple[str, float]]:
        """What was in the place of a song that has come back, and since when it is in the trash."""
        with self._db() as db:
            return {r[0]: (r[1], r[2]) for r in db.execute("SELECT json_extract(record, '$.returned'), title, updated FROM edits WHERE state='undone' AND json_extract(record, '$.returned') IS NOT NULL")}

    def purged(self, entries: list[str], db) -> None:
        for entry in entries:
            db.execute("UPDATE edits SET state='purged', updated=? WHERE json_extract(record, '$.trash')=? "
                       "AND state IN ('done', 'undoing')", [time.time(), entry])

    def last_edit(self) -> float:
        with self._db() as db:
            return db.execute("SELECT coalesce(max(updated), 0) FROM edits WHERE state IN ('done', 'undone')").fetchone()[0]

    def undo_size(self) -> int:
        with self._db() as db:
            return db.execute("SELECT coalesce(sum(size), 0) FROM edits WHERE state='done'").fetchone()[0]

    def expire_edits(self, days: int) -> None:
        """Old edits can no longer be undone. Also removes what no edit needs."""
        with self.change() as db:
            db.execute("UPDATE edits SET state='expired', size=0 WHERE state='done' AND updated<? "
                       "AND json_extract(record, '$.trash') IS NULL",  # the trash only empties when somebody asks
                       [time.time() - days * 86400])
            self._shrink(db, days)
            keep = {r[0] for r in db.execute("SELECT id FROM edits WHERE state IN ('queued', 'undoing', 'done')")}
        folder = self.data_dir / "edits"
        for one in folder.iterdir() if folder.is_dir() else []:
            # A new one is a moment without its row.
            if one.name not in keep and time.time() - one.stat().st_mtime > 3600:
                shutil.rmtree(one, ignore_errors=True)

    # --- Questions to MusicBrainz about albums of the library. Only the worker asks, at its pace.

    def create_lookup(self, request: dict, user: str | None = None) -> str:
        ident, now = self.new_id(), time.time()
        with self.change() as db:
            db.execute("DELETE FROM lookups WHERE created<?", [now - 86400])
            db.execute("INSERT INTO lookups (id, created, state, request, user) VALUES (?,?,'queued',?,?)", [ident, now, json.dumps(request), user])
        return ident

    @staticmethod
    def _lookup(row) -> dict | None:
        return row and {**dict(row), "request": json.loads(row["request"]), "result": json.loads(row["result"] or "null")}

    def queued_lookups(self, user: str) -> int:
        with self._db() as db:
            return db.execute("SELECT count(*) FROM lookups WHERE state='queued' AND user=?", [user]).fetchone()[0]

    def get_lookup(self, ident: str) -> dict | None:
        with self._db() as db:
            return self._lookup(db.execute("SELECT * FROM lookups WHERE id=?", [ident]).fetchone())

    def next_lookup(self) -> dict | None:
        with self._db() as db:
            return self._lookup(db.execute("SELECT * FROM lookups WHERE state='queued' ORDER BY created LIMIT 1").fetchone())

    def answer_lookup(self, ident: str, state: str, result=None) -> None:
        with self.change() as db:
            db.execute("UPDATE lookups SET state=?, result=? WHERE id=?", [state, json.dumps(result), ident])

    # --- Songs that cannot be read

    def checked(self) -> dict[str, str]:
        with self._db() as db:
            return dict(db.execute("SELECT path, seen FROM checked").fetchall())

    def note_checked(self, found: list[tuple[str, str, dict | None]], db=None) -> None:
        if db is None:
            with self.change() as db:
                return self.note_checked(found, db)
        db.executemany("INSERT OR REPLACE INTO checked VALUES (?,?,?)", [(p, seen, json.dumps(problem) if problem else None) for p, seen, problem in found])
        db.executemany("DELETE FROM remembered WHERE path=?", [[p] for p, _, problem in found if not problem])  # the song says it itself

    def forget_checked(self, paths, db=None) -> None:
        if db is None:
            with self.change() as db:
                return self.forget_checked(paths, db)
        db.executemany("DELETE FROM checked WHERE path=?", [[p] for p in paths])

    def remember(self, songs: dict[str, dict]) -> None:
        """What was in some songs that cannot be read any more: the index forgets them."""
        with self.change() as db:
            db.executemany("INSERT OR REPLACE INTO remembered VALUES (?,?)", [(p, json.dumps(d)) for p, d in songs.items()])

    def remembered(self, path: str) -> dict:
        with self._db() as db:
            row = db.execute("SELECT data FROM remembered WHERE path=?", [path]).fetchone()
        return json.loads(row[0]) if row else {}

    def problems(self) -> dict[str, dict]:
        with self._db() as db:
            return {r["path"]: json.loads(r["problem"]) for r in db.execute("SELECT path, problem FROM checked WHERE problem IS NOT NULL ORDER BY path")}

    def check_wanted(self) -> bool:
        """None: it has never been done, as after updating the application."""
        return self.meta("check") in (None, True)

    def count_problems(self) -> int:
        with self._db() as db:
            return db.execute("SELECT count(*) FROM checked WHERE problem IS NOT NULL").fetchone()[0]

    def create_repairs(self, kind: str, state: str, user: str, user_name: str, files: list[dict], data: dict) -> tuple[str, list[str]]:
        batch, now, made = self.new_id(), time.time(), [self.new_id() for _ in files]
        with self.change() as db:
            db.executemany("INSERT INTO repairs (id, batch, kind, created, updated, state, user, user_name, path, version, data) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                           [[i, batch, kind, now, now, state, user, user_name, f["path"], f["version"], json.dumps(data)] for i, f in zip(made, files, strict=True)])
        return batch, made

    @staticmethod
    def _repair(row) -> dict | None:
        return row and {**dict(row), "data": json.loads(row["data"])}

    def repairs(self, batch: str) -> list[dict]:
        with self._db() as db:
            return [self._repair(r) for r in db.execute("SELECT * FROM repairs WHERE batch=? ORDER BY rowid", [batch])]

    def get_repair(self, ident: str) -> dict | None:
        with self._db() as db:
            return self._repair(db.execute("SELECT * FROM repairs WHERE id=?", [ident]).fetchone())

    def next_repair(self) -> dict | None:
        with self._db() as db:
            return self._repair(db.execute("SELECT * FROM repairs WHERE state='queued' ORDER BY created, rowid LIMIT 1").fetchone())

    def waiting_repairs(self, user: str) -> int:
        with self._db() as db:
            return db.execute("SELECT count(*) FROM repairs WHERE user=? AND state IN ('receiving', 'queued', 'ready')", [user]).fetchone()[0]

    def update_repair(self, ident: str, db=None, **values) -> bool:
        """`was`: only if it is still in that state."""
        if db is None:
            with self.change() as db:
                return self.update_repair(ident, db, **values)
        was = values.pop("was", None)
        values = {k: json.dumps(v) if k == "data" else v for k, v in values.items()}
        return db.execute(f"UPDATE repairs SET {','.join(f'{k}=?' for k in values)}, updated=? WHERE id=? AND (? IS NULL OR state=?)",
                          [*values.values(), time.time(), ident, was, was]).rowcount == 1

    def drop_repairs(self, batch: str | None = None) -> None:
        """Those of a batch, or those that nobody has decided in a day. Nothing of them is in the library."""
        with self.change() as db:
            if batch:
                db.execute("DELETE FROM repairs WHERE batch=?", [batch])
            else:
                db.execute("DELETE FROM repairs WHERE updated<? OR state='receiving' AND updated<?", [time.time() - 86400, time.time() - 6 * 3600])
            keep = {r[0] for r in db.execute("SELECT id FROM repairs WHERE state NOT IN ('hopeless', 'failed', 'accepted')")}
        where = self.data_dir / "repairs"
        for one in where.iterdir() if where.is_dir() else []:
            # A new one is a moment without its row.
            if one.name not in keep and (batch or time.time() - one.stat().st_mtime > 3600):
                shutil.rmtree(one, ignore_errors=True)

    # --- People and what each one can do. The level goes with the identifier: names change.

    def person(self, user: str, name: str, admin: bool = False) -> str:
        """The level of who is asking. Whoever comes for the first time can only look.

        `admin` is only noted to show it in the list: what they can do is decided in every request.
        """
        now = time.time()
        with self._db() as db:
            row = db.execute("SELECT name, level, last, admin FROM people WHERE id=?", [user]).fetchone()
        if row is None or row["name"] != name or row["admin"] != admin or now - row["last"] > 3600:
            with self.change() as db:
                db.execute("INSERT INTO people (id, name, first, last, admin) VALUES (?,?,?,?,?) "
                           "ON CONFLICT (id) DO UPDATE SET name=excluded.name, last=excluded.last, admin=excluded.admin",
                           [user, name, now, now, admin])
        return row["level"] if row and row["level"] in LEVELS else LEVELS[0]

    def people(self) -> list[dict]:
        """`level` is None while nobody has decided."""
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM people ORDER BY level IS NOT NULL, first DESC")]

    def set_level(self, person: str, level: str, before: str | None, user: str, user_name: str) -> bool:
        """The change and its record go together. False if somebody has changed it meanwhile."""
        with self.change() as db:
            row = db.execute("SELECT name, level FROM people WHERE id=?", [person]).fetchone()
            if row is None or row["level"] != before:
                return False
            db.execute("UPDATE people SET level=? WHERE id=?", [level, person])
            self.log(user, user_name, "level", row["name"], json.dumps([before or LEVELS[0], level]), db)
        return True

    # --- Copies and restorations. See `jobs`.

    @staticmethod
    def _job(row) -> dict | None:
        if row is None:
            return None
        data = json.loads(row["data"])
        return {**dict(row), "data": data, "updated_scope": (data.get("scope"), data.get("only"), data.get("asked"))}

    def create_job(self, kind: str, state: str, user: str | None, user_name: str, title: str, data: dict) -> str:
        ident, now = self.new_id(), time.time()
        with self.change() as db:
            db.execute("INSERT INTO jobs (id, kind, created, updated, state, user, user_name, title, data) VALUES (?,?,?,?,?,?,?,?,?)",
                       [ident, kind, now, now, state, user, user_name, title, json.dumps(data)])
        return ident

    def get_job(self, ident: str) -> dict | None:
        with self._db() as db:
            return self._job(db.execute("SELECT * FROM jobs WHERE id=?", [ident]).fetchone())

    def jobs(self, kind: str, limit: int = 50) -> list[dict]:
        with self._db() as db:
            return [self._job(r) for r in db.execute("SELECT * FROM jobs WHERE kind=? ORDER BY created DESC LIMIT ?", [kind, limit])]

    def jobs_in(self, kind: str, state: str) -> list[dict]:
        with self._db() as db:
            return [self._job(r) for r in db.execute("SELECT * FROM jobs WHERE kind=? AND state=? ORDER BY created", [kind, state])]

    def next_job(self, kind: str, states: tuple) -> dict | None:
        """In that order of states."""
        with self._db() as db:
            for state in states:
                # A restoration of somebody who has been stopped must not keep the rest waiting.
                if row := db.execute("SELECT * FROM jobs WHERE kind=? AND state=? AND not_before<=? AND NOT (state='restoring' AND user IN "
                                     "(SELECT key FROM json_each(coalesce((SELECT value FROM meta WHERE key='brakes'), '{}')))) "
                                     "ORDER BY created LIMIT 1",
                                     [kind, state, time.time()]).fetchone():
                    return self._job(row)
        return None

    def update_job(self, ident: str, db=None, **values) -> None:
        if db is None:
            with self.change() as db:
                return self.update_job(ident, db, **values)
        values = {k: json.dumps(v) if k == "data" else v for k, v in values.items()}
        db.execute(f"UPDATE jobs SET {','.join(f'{k}=?' for k in values)}, updated=? WHERE id=?", [*values.values(), time.time(), ident])

    def move_job(self, ident: str, before: tuple, after: str, data: dict, **values) -> bool:
        """What a person asks. False if it is no longer possible."""
        with self.change() as db:
            row = db.execute("SELECT state, data FROM jobs WHERE id=?", [ident]).fetchone()
            if row is None or row["state"] not in before:
                return False
            self.update_job(ident, db, state=after, message=None, not_before=0, data={**json.loads(row["data"]), **data}, **values)
        return True

    def job_edits(self, ident: str) -> list[dict]:
        with self._db() as db:
            return [self._edit(r) for r in db.execute("SELECT * FROM edits WHERE json_extract(request, '$.job')=? ORDER BY created, rowid", [ident])]

    # --- Journal: what is being done in the library, to finish or revert it after a cut

    def journal(self, ident: str, record: dict) -> None:
        with self.change() as db:
            db.execute("INSERT OR REPLACE INTO journal VALUES (?,?)", [ident, json.dumps(record)])

    def pending(self) -> list[tuple[str, dict]]:
        with self._db() as db:
            return [(r[0], json.loads(r[1])) for r in db.execute("SELECT import, record FROM journal")]

    @staticmethod
    def close(db, ident: str) -> None:
        db.execute("DELETE FROM journal WHERE import=?", [ident])

    # --- History and shared values

    def log(self, user, user_name, action: str, title: str | None, detail: str | None = None, db=None,
            ref: str | None = None):
        sql = "INSERT INTO history (at, user, user_name, action, title, detail, ref) VALUES (?,?,?,?,?,?,?)"
        args = [time.time(), user, user_name, action, title, detail, ref]
        if db:
            db.execute(sql, args)
        else:
            with self.change() as db:
                db.execute(sql, args)

    def history(self, limit: int = 200) -> list[dict]:
        with self._db() as db:
            return [dict(r) for r in db.execute(
                "SELECT at, user_name, action, title, detail, ref FROM history ORDER BY id DESC LIMIT ?", [limit])]

    def ended(self, actions: tuple, since: float, limit: int, user: str | None = None) -> tuple[list[dict], int]:
        """The last changes of those kinds, and the number of the last thing of all."""
        with self._db() as db:
            rows = db.execute(f"SELECT * FROM history WHERE at>? AND action IN ({','.join('?' * len(actions))}) AND (? IS NULL OR user=?) ORDER BY id DESC LIMIT ?",
                              [since, *actions, user, user, limit])
            return [dict(r) for r in rows], db.execute("SELECT coalesce(max(id), 0) FROM history").fetchone()[0]

    def done_since(self, since: float) -> list[dict]:
        """In order. With `details`: what each one has done to files and folders."""
        with self._db() as db:
            return [{"updated": r["updated"], "request": json.loads(r["request"]), "details": json.loads(r["details"] or "[]")} for r in db.execute(
                "SELECT updated, request, CASE WHEN json_extract(request, '$.kind')='folder' THEN json_extract(record, '$.details') END AS details "
                "FROM edits WHERE state IN ('done', 'expired') AND updated>? ORDER BY updated", [since])]

    def noticed(self, user: str) -> dict[str, float]:
        """What this person has seen or accepted of what could not be done."""
        with self._db() as db:
            return {r["key"]: r["at"] for r in db.execute("SELECT key, at FROM noticed WHERE user=?", [user])}

    def notice(self, user: str, keys: dict[str, float], before: float) -> None:
        with self.change() as db:
            db.execute("DELETE FROM noticed WHERE at<?", [before])
            db.executemany("INSERT INTO noticed VALUES (?,?,?) ON CONFLICT (user, key) DO UPDATE SET at=max(at, excluded.at)", [(user, k, at) for k, at in keys.items()])

    def not_undone(self, user: str, since: float) -> list[dict]:
        """What this person wanted to undo and could not be. Of a group, once."""
        with self._db() as db:
            edits = [self._edit(r) for r in db.execute("SELECT * FROM edits WHERE state='done' AND reason IS NOT NULL AND updated>?", [since])]
            items = [self._item(r) for r in db.execute("SELECT * FROM imports WHERE state='done' AND reason IS NOT NULL AND updated>?", [since])]
        out = {f"cambio/{e['id']}": {**{k: e[k] for k in ("title", "reason")}, "at": e["updated"], "user_name": e["request"]["undone_by"][1]}
               for e in edits if (e["request"].get("undone_by") or [None])[0] == user and e["request"].get("kind") not in ("restore", *GROUPS)}
        out |= {f"importacion/{i['id']}": {**{k: i[k] for k in ("title", "reason")}, "at": i["updated"], "user_name": i["decision"].get("user_name") or i["user_name"]}
                for i in items if i["decision"].get("user") == user}
        return [{**one, "ref": ref} for ref, one in out.items()]

    def last_history(self) -> int:
        with self._db() as db:
            return db.execute("SELECT coalesce(max(id), 0) FROM history").fetchone()[0]

    def history_since(self, ident: int) -> list[dict]:
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT id, action, ref FROM history WHERE id>? ORDER BY id", [ident])]

    def meta(self, key: str, default=None):
        with self._db() as db:
            row = db.execute("SELECT value FROM meta WHERE key=?", [key]).fetchone()
        return json.loads(row[0]) if row else default

    def set_meta(self, key: str, value) -> None:
        with self.change() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", [key, json.dumps(value)])
