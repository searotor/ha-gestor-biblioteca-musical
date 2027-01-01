"""The web part of the files in other formats: look at them, listen to them and ask for their conversion."""

import asyncio
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from aiohttp import web

from . import convert, index, problems, songs
from .folders import visible
from .guard import LibraryUnavailable, UnsafePath
from .store import Busy
from .tags import TYPES
from .web import CONFIRM_FILES, LIBRARY, MAX_EDIT, MIB, STORE, USER, USER_NAME, _allowed, _body, _number, _reading, _writable, busy, fail, need

LISTENERS = web.AppKey("listeners", dict)
AT_ONCE, PER_PERSON = 8, 3
CHUNK = 256 * 1024
VIDEO_SOUND = 0.2  # how much of a video is its sound, more or less
GROWTH = {"lossless": 1.1, "dsd": 1.5, "lossy": 1.5}  # how much space it may need, for each byte there is now


async def formats(request: web.Request):
    need(request, "user")

    def read():
        app = request.app
        found = convert.listing(app[LIBRARY], app[STORE].data_dir)
        app[STORE].set_meta("others", sum(not f["taken"] for f in found))
        return {"files": found, "targets": list(convert.TARGETS)}
    return web.json_response(await _reading(read))


def _asked(files) -> list[dict]:
    if not isinstance(files, list) or not files or any(not isinstance(f, dict) or not isinstance(f.get("path"), str) or not isinstance(f.get("version"), str) for f in files) \
            or len({f["path"] for f in files}) != len(files):
        raise fail(400, "Petición no válida")
    return files


async def films(request: web.Request):
    """The videos of an album, with what can be done so that Music Assistant plays them."""
    need(request, "user")
    ident = _number(request, "album")

    def read():
        app = request.app
        there = {s["path"]: s["editable"] for s in index.songs_of(app[STORE].data_dir, album=ident, limit=100000) if s["video"]}
        return {"videos": [{**f, "editable": there[f["path"]]} for f in convert.films(app[LIBRARY], list(there))]}
    return web.json_response(await _reading(read))


async def rename(request: web.Request):
    """M4V and MOV as MP4: only the name changes."""
    body, app = await _body(request), request.app
    files = _asked(body.get("files"))
    if len(files) > MAX_EDIT:
        raise fail(400, "Son demasiados archivos")

    def leave() -> str:
        store = app[STORE]
        _writable(store)
        there = {f["path"]: f for f in convert.films(app[LIBRARY], [f["path"] for f in files])}
        for f in files:
            now = there.get(f["path"])
            if not now or now["version"] != f["version"]:
                raise fail(409, "Algún archivo ha cambiado. Vuelve a mirar la lista")
            if not now["renamable"]:
                raise fail(400, "Solo se puede hacer con vídeos M4V y MOV")
            if now["occupied"]:
                raise fail(409, f"Ya hay un MP4 con el nombre de «{f['path'].rpartition('/')[2]}»")
        chosen = [{"path": f["path"], "new": f["path"][:f["path"].rindex(".")] + ".mp4", "version": f["version"]} for f in files]
        wanted = {p for f in chosen for p in (f["path"], f["new"])}
        if len({convert.same_name(f["new"]) for f in chosen}) != len(chosen):
            raise fail(409, "Dos de esos vídeos se llamarían igual")
        store.free(wanted)
        _allowed(request, len(chosen))
        ident = store.new_id()
        store.create_edit(ident, request[USER], request[USER_NAME], chosen[0]["path"].rpartition("/")[2] if len(chosen) == 1 else chosen[0]["path"].rpartition("/")[0],
                          {"kind": "folder", "action": "suffix", "files": chosen}, wanted=wanted)
        return ident
    return web.json_response({"id": await _reading(leave)})


async def start(request: web.Request):
    body, app = await _body(request, 8 * MIB), request.app
    files, to, film = _asked(body.get("files")), body.get("to"), body.get("videos", False)
    if to not in ("suggested", *convert.TARGETS) or type(body.get("rename", False)) is not bool or type(film) is not bool or film and to != "suggested":
        raise fail(400, "Petición no válida")
    if len(files) > MAX_EDIT:
        raise fail(400, f"Son demasiados archivos. Se pueden convertir hasta {MAX_EDIT} de una vez")
    if len(files) > CONFIRM_FILES and body.get("confirmed") != len(files):
        raise fail(409, "Hay que confirmarlo", confirm=len(files))

    def leave() -> str:
        store, library = app[STORE], app[LIBRARY]
        _writable(store)
        found = convert.films(library, [f["path"] for f in files]) if film else convert.listing(library, store.data_dir)
        there, chosen, taken = {f["path"]: f for f in found}, [], []
        for f in files:
            now = there.get(f["path"])
            if not now or now["version"] != f["version"]:
                raise fail(409, "Algún archivo ha cambiado. Vuelve a mirar la lista")
            if film:
                if now["sound"] in ("none", "several"):
                    raise fail(400, f"«{f['path'].rpartition('/')[2]}» {'no tiene sonido' if now['sound'] == 'none' else 'tiene varias pistas de sonido, y no se sabe cuál quieres'}")
                # Which kind of file it will be is not known for sure until it is opened.
                taken += [f"{f['path'][:-len(convert.suffix_of(f['path']))]}.{t}" for t in now["taken"]]
                chosen.append((now, "m4a"))
                continue
            if now["protected"]:
                raise fail(400, f"«{f['path'].rpartition('/')[2]}» está protegido y no se puede convertir")
            target = now["suggested"] if to == "suggested" else to
            if target in now["taken"]:
                taken.append(f"{f['path'][:-len(convert.suffix_of(f['path']))]}.{target}")
            chosen.append((now, target))
        # Two songs that only differ in their format would have the same name.
        names = [convert.same_name(f"{f['path'][:-len(convert.suffix_of(f['path']))]}.{t}") for f, t in chosen]
        if taken or len(set(names)) != len(names):
            if not body.get("rename"):
                raise fail(409, "Ya hay archivos con ese nombre", taken=taken or [f["path"] for (f, _), n in zip(chosen, names, strict=True) if names.count(n) > 1])
        needed = sum(min(f["size"], convert.SOUND) * VIDEO_SOUND if film else f["size"] * GROWTH[f["kind"]] for f, _ in chosen)
        if shutil.disk_usage(library.root).free < needed:
            raise fail(507, "No hay espacio suficiente en la biblioteca para los archivos nuevos. No se ha empezado")
        group, wanted = store.new_id(), {f["path"] for f, _ in chosen}
        store.free(wanted)
        _allowed(request, len(chosen))
        where = {f["path"].rpartition("/")[0] for f, _ in chosen}
        title = chosen[0][0]["path"].rpartition("/")[2] if len(chosen) == 1 else where.pop() or "Biblioteca" if len(where) == 1 else f"{len(chosen)} archivos"
        with store.change() as db:
            store.free(wanted, db)
            for f, target in chosen:
                store.create_edit(store.new_id(), request[USER], request[USER_NAME], f["path"].rpartition("/")[2], {
                    "kind": "convert", "group": group, "group_title": title, "path": f["path"], "version": f["version"],
                    "to": to if to in convert.TARGETS else None, "rename": body.get("rename", False), **({"video": True} if film else {})}, db)
        return group
    try:
        return web.json_response({"id": await _reading(leave)})
    except Busy as err:
        raise busy(err) from err


def _retirable(edits: list[dict]) -> list[dict]:
    """Those whose original is not needed any more. If it had chapters or an index of songs, it stays."""
    made = [e["record"]["details"][0] for e in edits if e["request"]["kind"] == "convert" and e["state"] in ("done", "expired")]
    return [d for d in made if not d.get("marks") and not d.get("video")]


def _shown(store, ident: str) -> dict:
    edits = store.group(ident)
    songs_, retired = [e for e in edits if e["request"]["kind"] == "convert"], [e for e in edits if e["request"]["kind"] == "folder"]
    if not songs_:
        raise fail(404, "Esa conversión ya no existe")
    out = []
    for e in songs_:
        d = next(iter(e["record"].get("details", [])), {})
        out.append({"path": e["request"]["path"], "state": e["state"], "reason": e["reason"], "message": e["message"],
                    **{k: d.get(k) for k in ("old_size", "new_size", "length", "identical", "lossless", "to", "marks")}, "new": d.get("path")})
    last = retired[-1] if retired else None
    states = [e["state"] for e in songs_]
    return {"id": ident, "title": songs_[0]["request"].get("group_title"), "video": bool(songs_[0]["request"].get("video")), "user_name": songs_[0]["user_name"], "created": songs_[0]["created"], "songs": out,
            "working": any(s in ("queued", "undoing") for s in states) or bool(last and last["state"] in ("queued", "undoing")),
            "ended": sum(s not in ("queued", "undoing") for s in states), "done": sum(s in ("done", "expired") for s in states),
            "retirable": len(_retirable(songs_)), "recoverable": bool(last and last["state"] == "done"),
            "waiting": len(store.not_begun(ident)), "undoable": "done" in states, "stopped": store.braked(songs_[0]["user"]) and "queued" in states,
            "originals": {"state": last["state"], "reason": last["reason"], "message": last["message"]} if last else None}


async def one(request: web.Request):
    need(request, "user")
    return web.json_response(await asyncio.to_thread(_shown, request.app[STORE], request.match_info["id"]))


async def undo(request: web.Request):
    def leave():
        store, ident = request.app[STORE], request.match_info["id"]
        _writable(store)
        if _shown(store, ident)["working"]:
            raise fail(409, "Espera a que termine")
        store.free(store.group_paths([e for e in store.group(ident) if e["state"] == "done"]), but=ident)
        _allowed(request, sum(len(e["request"].get("files", [])) or 1 for e in store.group(ident) if e["state"] == "done"))
        if not store.undo_group(ident, request[USER], request[USER_NAME]):
            raise fail(409, "Ya no se puede deshacer. Revisa cómo ha quedado")
    try:
        await asyncio.to_thread(leave)
    except Busy as err:
        raise busy(err) from err
    return web.json_response({})


async def cancel(request: web.Request):
    need(request, "user")

    def stop() -> int:
        _shown(request.app[STORE], request.match_info["id"])  # other groups ask for another level
        return request.app[STORE].cancel_group(request.match_info["id"])
    if not await asyncio.to_thread(stop):
        raise fail(409, "Ya no queda nada en espera")
    return web.json_response({})


async def retire(request: web.Request):
    """The originals to the trash. `files` is how many there were on the screen."""
    need(request, "manager")
    body = await _body(request)

    def leave():
        store, ident = request.app[STORE], request.match_info["id"]
        _writable(store)
        shown = _shown(store, ident)
        if shown["working"]:
            raise fail(409, "Espera a que termine")
        if shown["originals"] and shown["originals"]["state"] in ("done", "purged"):
            raise fail(409, "Los originales ya no están en su sitio")
        made = _retirable(store.group(ident))
        if not made or body.get("files") != len(made):
            raise fail(409, "Ha cambiado. Revisa cómo ha quedado")
        wanted = {p for d in made for p in (d["from"], d["path"])}
        store.free(wanted)
        _allowed(request, len(made), len(made))
        store.create_edit(store.new_id(), request[USER], request[USER_NAME], f"Originales de «{shown['title']}»", {
            "kind": "folder", "action": "retire", "group": ident, "files": [
                {"path": d["from"], "new": d["path"], "original": d["original"], "size": d["old_size"], "length": d["length"], "made": d.get("made")} for d in made]}, wanted=wanted)
    try:
        await asyncio.to_thread(leave)
    except Busy as err:
        raise busy(err) from err
    return web.json_response({})


def _range(header: str | None, size: int) -> tuple[int, int] | None:
    """The part that the player asks for. None if it makes no sense."""
    if not header or not (m := re.fullmatch(r"bytes=(\d{0,15})-(\d{0,15})", header.strip())) or not (m[1] or m[2]):
        return 0, size - 1
    first, last = (int(m[1]), min(int(m[2]) if m[2] else size - 1, size - 1)) if m[1] else (max(0, size - int(m[2])), size - 1)
    return (first, last) if first <= last else None


async def listen(request: web.Request):
    """A song or a video as it is, to play it in the browser. Nothing else, and only of the library."""
    app, rel = request.app, request.query.get("path", "")
    if not convert.PLAYABLE.get(convert.suffix_of(rel)) or not all(visible(p) for p in rel.split("/")):
        raise fail(404, "Ese archivo no se puede reproducir")

    def open_it():
        app[LIBRARY].require_readable()
        with app[LIBRARY].reading(rel) as path:
            return open(path, "rb")
    return await play(request, convert.suffix_of(rel), open_it)


def _mime(file, suffix: str) -> str:
    """What it is inside: the browser does not play a song with a wrong name."""
    kind = problems.sniff(Path(f"/proc/self/fd/{file.fileno()}")) if suffix in TYPES else None
    return kind and problems.KINDS[kind][2] or convert.PLAYABLE[suffix]


async def play(request: web.Request, suffix: str, open_it):
    app = request.app
    now = app[LISTENERS]["now"]
    if len(now) >= AT_ONCE or now.count(request[USER]) >= PER_PERSON:
        raise fail(429, "Se están reproduciendo demasiados archivos a la vez")
    now.append(request[USER])
    loop, threads = asyncio.get_running_loop(), app[LISTENERS]["threads"]
    file = None
    try:
        try:
            file = await loop.run_in_executor(threads, open_it)
            kind = await loop.run_in_executor(threads, _mime, file, suffix)
        except (LibraryUnavailable, UnsafePath, OSError, songs.Invalid) as err:
            raise fail(404, "Ese archivo ya no está") from err
        found = os.fstat(file.fileno())
        size, tag = found.st_size, f'"{found.st_size:x}-{found.st_mtime_ns:x}"'
        asked = request.headers.get("Range")
        if asked and request.headers.get("If-Range", tag) != tag:  # it has changed since: pieces of both would not fit
            asked = None
        part = _range(asked, size)
        if part is None:
            return web.Response(status=416, headers={"Content-Range": f"bytes */{size}"})
        response = web.StreamResponse(status=206 if asked else 200, headers={
            "Content-Type": kind, "Accept-Ranges": "bytes", "ETag": tag, "Content-Length": str(part[1] - part[0] + 1), "Content-Disposition": "inline"})
        if asked:
            response.headers["Content-Range"] = f"bytes {part[0]}-{part[1]}/{size}"
        await response.prepare(request)
        at = part[0]
        while at <= part[1]:
            data = await loop.run_in_executor(threads, os.pread, file.fileno(), min(CHUNK, part[1] - at + 1), at)
            if not data:
                break
            await asyncio.wait_for(response.write(data), 60)
            at += len(data)
        return response
    except (TimeoutError, ConnectionResetError):  # the browser goes away when somebody changes the song or moves along it
        return response
    finally:
        now.remove(request[USER])
        if file:
            file.close()


def routes(app: web.Application, key: str) -> list:
    app[LISTENERS] = {"now": [], "threads": ThreadPoolExecutor(3)}
    return [web.get("/api/formats", formats), web.get("/api/listen", listen), web.get("/api/videos", films), web.post("/api/videos/rename", rename), web.post("/api/conversions", start),
            web.get(f"/api/conversions/{key}", one), web.post(f"/api/conversions/{key}/undo", undo),
            web.post(f"/api/conversions/{key}/cancel", cancel), web.post(f"/api/conversions/{key}/retire", retire)]
