"""What the application is doing, for whoever looks at the queue. Only reads."""

import os
import time

from .guard import TRASH, LibraryUnavailable
from .store import GROUPS, Store, files_of, wanted_of

RECENT, SHOWN = 15 * 60, 5  # what has just ended
FAILED, KEPT = 86400, 10  # what a person asked and was not done, so that it is not missed
OPENS = {"generos": 1, "conversion": 1, "restauracion": 2, "copias": 2}  # level needed to look at each one; the rest, anybody
UNITS = {"convert": "song", "genre": "album", "restore": "part", "read": "file"}
PICTURES = ("cover:", "artist_image:")
WAITING = ("queued", "undoing")
# What does not come from the queue is only in the history.
ENDED = ("imported", "completed", "joined", "undone", "discarded", "genre_changed", "genre_undone", "genre_failed", "edited", "edit_undone", "edit_failed", "converted",
         "conversion_undone", "convert_failed", "folder_created", "folder_moved", "video_renamed", "folder_deleted", "trashed", "song_repaired", "song_replaced", "song_trashed", "purged", "copied", "copy_failed",
         "restored", "restore_undone", "restore_failed")

SEVERAL = ("genre_changed", "genre_undone", "converted", "conversion_undone", "restored", "restore_undone")  # may be half done


def _one(ref: str, kind: str, title: str, user_name: str, at: float, **more) -> dict:
    return {"ref": ref, "kind": kind, "state": "queued", "title": title, "user_name": user_name, "at": at, "message": None, "reason": None,
            "begun": False, "blocked": False, "held": False, "done": None, "total": None, "unit": UNITS.get(kind), "current": None, **more}


def _turn(c: dict, idle: bool = False) -> int:
    """When the worker will take it. The same order as in `Worker.step`: what is long lets the rest go first.

    `idle`: a restoration between two parts. The next one goes after everything else that is short."""
    if c["held"]:
        return 9
    if c["kind"] in GROUPS:
        return 4
    return {"read": 0, "import": 2, "compare": 5, "copy": 6}.get(c["kind"], 3 if idle else 1)


def _restoration(store: Store, job: dict, held: bool) -> tuple[int, float, dict]:
    undoing, writing = job["state"] == "undoing", job["state"] in ("restoring", "undoing")
    parts = store.job_edits(job["id"]) if writing else []
    part = next((e for e in parts if e["state"] in WAITING), None)
    progress = job["data"].get("progress") or {}
    done, total = progress.get("done"), progress.get("total") if writing else None
    if undoing:
        done, total = (sum(e["state"] in some for e in parts) for some in (("undone",), ("undone", "undoing", "done")))
    down = bool(part) and part["reason"] == "library_down"
    one = _one(f"restauracion/{job['id']}", "restore" if writing else "compare", job["title"], job["data"]["undone_by"][1] if undoing else job["user_name"],
               job["updated"] if undoing else job["created"], state=job["state"], held=held, blocked=held or down or bool(job["message"]),
               message=job["message"], reason="library_down" if down else None, begun=not held, done=done, total=total)
    return _turn(one, writing and part is None), part["created"] if part else job["created"], one


def now(store: Store, user: str, level: int, admin: bool) -> list[dict]:
    """The first one is what is being done, or what is next."""
    out: dict[str, tuple] = {}

    def add(ref, turn, created, one):
        out.setdefault(ref, (turn, created, one))

    reading = store.meta("indexing")
    if reading or store.meta("refresh"):
        failed = not reading and bool((store.meta("index") or {}).get("error"))
        add("biblioteca", 0, 0, _one("biblioteca", "read", "Leer la biblioteca", "", None, begun=bool(reading), blocked=failed, **(reading if isinstance(reading, dict) else {})))

    # Between two parts of a restoration there is nothing written down, but it has not ended.
    for state in ("restoring", "undoing", "comparing", "checking"):
        for job in store.jobs_in("restore", state):
            held = state == "restoring" and store.braked(job["user"])
            if held and not (admin or job["user"] == user):
                continue
            turn, created, one = _restoration(store, job, held)
            add(one["ref"], turn, created, one)

    for c in store.saving(held=True):
        if c["ref"] in out or c["held"] and not (admin or c["user"] == user):
            continue
        one = _one(c["ref"], c["kind"], c["title"], c["user_name"], c["at"], state=c["state"], message=c["message"], reason=c["reason"], held=c["held"],
                   blocked=c["held"] or c["reason"] == "library_down")
        if c["group"] and c["kind"] in GROUPS:
            parts = [e for e in store.group(c["group"]) if e["request"]["kind"] == c["kind"]]
            if c["state"] == "undoing":  # those that were never done are not a part of it
                parts = [e for e in parts if e["state"] in ("undoing", "undone") or e["state"] == "done" and e["reason"]]
            left = [e for e in parts if e["state"] in WAITING]
            one |= {"title": parts[0]["request"].get("group_title") or c["title"], "done": len(parts) - len(left), "total": len(parts),
                    "current": left[0]["title"] if left else None, "blocked": c["held"] or any(e["reason"] == "library_down" for e in left)}
            one["begun"] = 0 < one["done"] and not c["held"]
        add(c["ref"], _turn(one), c["created"], one)

    for n, job in enumerate(store.jobs_in("copy", "running") + store.jobs_in("copy", "queued")):
        progress, full = job["data"].get("progress") or {}, job["data"]["type"] == "full"
        one = _one("copias", "copy", job["title"], job["user_name"], job["created"], state=job["state"], message=job["message"], blocked=bool(job["message"]),
                   begun=job["state"] == "running", done=progress.get("done"), total=progress.get("size" if full else "total"), unit="byte" if full and progress else "file")
        add(f"copias {n}", _turn(one), n, one)

    found = [one for _, _, one in sorted(out.values(), key=lambda c: c[:2])]
    # Who cannot open it does not see its messages either: they may say where the copies are.
    return [c if level >= OPENS.get(c["ref"].partition("/")[0], 0) else {**c, "ref": None, "message": None} for c in found]


def _outcome(store: Store, r: dict) -> str:
    """How it ended: done, partial, cancelled or failed. The history says of something half done that it was done."""
    where, _, ident = (r["ref"] or "").partition("/")
    parts = store.group(ident) if where in ("generos", "conversion") else store.job_edits(ident) if where == "restauracion" else []
    lost = {e["reason"] for e in parts if e["state"] == "failed"} - {"nothing"}
    if r["action"].endswith("_failed"):
        return "cancelled" if lost == {"cancelled"} else "failed"
    if r["action"].endswith("_undone"):
        return "partial" if any(e["state"] == "done" and e["reason"] for e in parts) else "done"
    return "partial" if lost - {"cancelled"} else "done"


def _there(library, name: str) -> bool:
    """In doubt, yes. The cover of a folder is there while its folder is."""
    try:
        os.lstat(library.root / (name.partition(":")[2] if name.startswith(PICTURES) else name))
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, ValueError):
        pass
    return True


def missing(library, request: dict) -> bool:
    try:
        library.require_readable()
    except (LibraryUnavailable, OSError):
        return False
    return request.get("action") not in ("create", "purge") and any(not _there(library, f) for f in files_of(request))


def _covers(later: dict, one: dict) -> bool:
    """Whether it does the same, or more. What it changes in the tags may be asked in several ways."""
    kinds = [r.get("kind", "edit") for r in (later, one)]
    if set(kinds) <= {"edit", "genre"}:
        return bool(wanted_of(one)) and wanted_of(one) <= wanted_of(later)
    return kinds[0] == kinds[1] and later.get("action") == one.get("action")


def _left(name: str, edit: dict, later: list[dict]) -> str | None:
    """How that file is called now, if what was wanted has not been done to it later. None if it has, or it was taken away or replaced."""
    mark, name = (name[:name.index(":") + 1], name.partition(":")[2]) if name.startswith(PICTURES) else ("", name)
    for o in later:
        if o["updated"] <= edit["updated"]:
            continue
        if _covers(o["request"], edit["request"]) and mark + name in files_of(o["request"]):
            return None
        for d in o["details"]:
            old, new = d.get("from"), d.get("to")
            if old and new and (name == old or name.startswith(f"{old}/")):
                if new == TRASH or d.get("action") in ("repair", "swap"):
                    return None
                name = new + name[len(old):]
    return mark + name


def _solved(store: Store, library, r: dict, later) -> bool:
    """Whether what could not be done has been done later, or there is nothing left to do it to. In doubt, no."""
    where, _, ident = (r["ref"] or "").partition("/")
    if r["action"] == "copy_failed":
        return any(j["state"] == "done" and j["updated"] > r["at"] and j["title"] == r["title"] for j in store.jobs("copy"))
    if where == "cambio" and r["action"] == "edit_failed":
        failed = [store.get_edit(ident)]
    elif where in ("generos", "conversion") and not r["action"].endswith("_undone"):
        failed = [e for e in store.group(ident) if e["state"] == "failed" and e["reason"] not in ("nothing", "cancelled")]
    else:
        return False
    if not failed or any(e is None or e["state"] != "failed" or not files_of(e["request"]) for e in failed):
        return False
    left = [(e, now) for e in failed for f in files_of(e["request"]) if (now := _left(f, e, later()))]
    if any(e["request"].get("missing") or e["request"].get("action") in ("create", "purge") for e, _ in left):
        return False
    try:
        if left:  # what is not there cannot be told from a library that is not there
            library.require_readable()
        return not any(_there(library, f) for _, f in left)
    except (LibraryUnavailable, OSError):
        return False


def _wrong(store: Store, library, user: str, level: int) -> list[dict]:
    """What this person asked and was not done, if it still matters and they have not accepted it."""
    since, accepted, read = time.time() - FAILED, store.noticed(user), []

    def later() -> list[dict]:
        if not read:
            read.append(store.done_since(since))
        return read[0]
    mine, _ = store.ended(tuple(a for a in ENDED if a.endswith("_failed") or a in SEVERAL), since, 20, user)
    wrong = [{**p, "key": f"h{r['id']}"} for r in mine if f"h{r['id']}" not in accepted and (p := _past(store, r, user, level))["outcome"] in ("failed", "partial") and not _solved(store, library, r, later)]
    # The history says nothing of what could not be undone: it stays as it was.
    wrong += [{**_past(store, {**r, "id": None, "action": "undo_failed", "detail": None, "user": user}, user, level), "key": key}
              for r in store.not_undone(user, since) if (key := f"{r['ref']} {r['at']}") not in accepted]
    return sorted(wrong, key=lambda r: -r["at"])


def accept(store: Store, library, user: str, level: int, keys: list[str]) -> None:
    """This person does not need to be told any more. The history keeps it."""
    there = {r["key"] for r in _wrong(store, library, user, level)}
    store.notice(user, {k: time.time() for k in there if k in keys}, time.time() - 2 * FAILED)


def saw(store: Store, user: str, at: float) -> None:
    store.notice(user, {"seen": min(at, time.time())}, time.time() - 2 * FAILED)


def recent(store: Store, library, user: str, level: int) -> dict:
    """What has just ended, what this person asked and was not done, and the number of the last thing in the history."""
    rows, last = store.ended(ENDED, time.time() - RECENT, SHOWN)
    wrong = _wrong(store, library, user, level)
    left = {r["id"] for r in wrong}
    past = [p for p in (_past(store, r, user, level) for r in rows) if not p["mine"] or p["outcome"] not in ("failed", "partial") or p["id"] in left]
    return {"recent": past, "failed": wrong[:KEPT], "last": last, "seen": store.noticed(user).get("seen", 0)}


def _past(store: Store, r: dict, user: str, level: int) -> dict:
    needs = 2 if r["action"] in ("copied", "copy_failed") else OPENS.get((r["ref"] or "").partition("/")[0], 0)
    allowed = level >= needs
    return {**{k: r[k] for k in ("id", "at", "user_name", "action", "title")}, "detail": r["detail"] if allowed else None, "reason": r.get("reason"),
            "outcome": "failed" if r["action"] == "undo_failed" else _outcome(store, r), "mine": r["user"] == user, "ref": r["ref"] if allowed else None}
