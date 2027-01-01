"""The web part of the songs that cannot be read: which ones there are, mend them, replace them or take them to the trash."""

import asyncio
import os
import shutil
from pathlib import Path

from aiohttp import web

from . import index, problems, repair, tags
from .folders import visible
from .guard import UnsafePath
from .store import Busy
from .web import LIBRARY, MIB, SETTINGS, STORE, USER, USER_NAME, _allowed, _body, _reading, _writable, busy, fail, need, promised
from .web_convert import _asked, play

AT_ONCE, WAITING = 100, 200  # songs of one request, and those of a person that nobody has decided yet
RECEIVING = web.AppKey("receiving", set)
LYRICS = {"cause": "lyrics", "kind": None}  # the song is well, and the file with its words is not


def broken(library, path: str) -> dict:
    """Of a song that could not be read."""
    return {"path": path, **(problems.look(library, path) or LYRICS)}


async def listing(request: web.Request):
    """Each one is looked at again: somebody may have mended it by other means."""
    need(request, "user")
    store, library = request.app[STORE], request.app[LIBRARY]

    def read():
        library.require_readable()
        noted = store.problems()
        places, out, saving = index.places(store.data_dir), [], {p for c in store.saving() for p in c["paths"]}
        for path in noted:
            at, problem = problems.seen(library, path), problems.look(library, path)
            if at and not problem:
                store.note_checked([(path, at, None)])
            if at and problem and problem["cause"] != "gone":
                place = places.get(path, {})
                out.append({"path": path, **problem, "size": int(at.partition("-")[0]), "version": at, "album": place.get("album"), "title": place.get("title"), "saving": path in saving})
        return {"files": out, "checking": store.meta("checking") or store.check_wanted()}
    return web.json_response(await _reading(read))


def _chosen(app, files: list[dict], only_broken: bool = True) -> None:
    """They are still as they were on the screen."""
    library = app[LIBRARY]
    library.require_readable()
    for f in files:
        name = f["path"].rpartition("/")[2]
        try:
            good = all(visible(p) for p in f["path"].split("/")) and Path(f["path"]).suffix.lower() in tags.TYPES and library.resolve(f["path"]).is_file()
        except UnsafePath:
            good = False
        if not good:
            raise fail(400, "Petición no válida")
        if problems.seen(library, f["path"]) != f["version"]:
            raise fail(409, f"«{name}» ha cambiado. Vuelve a mirar la lista")
        if only_broken and not problems.look(library, f["path"]):
            raise fail(409, f"«{name}» ya se puede leer. Vuelve a mirar la lista")


def _not_too_many(request: web.Request, more: int) -> None:
    if request.app[STORE].waiting_repairs(request[USER]) + more > WAITING:
        raise fail(429, "Tienes muchas reparaciones sin decidir. Decide antes qué hacer con ellas")


async def start(request: web.Request):
    """Look at them and prepare a mended copy of each one. Nothing changes in the library."""
    need(request, "manager")
    files = _asked((await _body(request)).get("files"))
    if len(files) > AT_ONCE:
        raise fail(400, f"Son demasiados archivos. Se pueden reparar hasta {AT_ONCE} de una vez")

    def leave() -> str:
        _chosen(request.app, files)
        _not_too_many(request, len(files))
        return request.app[STORE].create_repairs("repair", "queued", request[USER], request[USER_NAME], files, {})[0]
    return web.json_response({"id": await _reading(leave)})


async def one(request: web.Request):
    need(request, "manager")
    store = request.app[STORE]

    def read():
        found = store.repairs(request.match_info["id"])
        if not found:
            raise fail(404, "Esa reparación ya no existe. Vuelve a empezar")
        kept = ("cause", "kind", "identical", "same", "length", "old_length", "missing", "rough", "filled", "no_cover", "to_convert", "differs", "partial", "lost_marks", "size", "old_size", "name", "taken", "edit")
        return {"swap": found[0]["kind"] == "swap", "user_name": found[0]["user_name"], "working": any(r["state"] == "queued" for r in found), "files": [
            {**{k: r[k] for k in ("id", "path", "state", "reason")}, **{k: r["data"].get(k) for k in kept}} for r in found]}
    return web.json_response(await asyncio.to_thread(read))


def doubtful(data: dict) -> bool:
    """A person has to say yes to this one, not only to all of them together."""
    return data.get("same") is False or any(data.get(k) for k in ("missing", "rough", "differs", "taken", "partial", "lost_marks"))


async def accept(request: web.Request):
    """The new ones take the place of the originals, that go to the trash. `sure`: those with a warning that a person has accepted."""
    need(request, "manager")
    body, app = await _body(request), request.app
    wanted, sure = body.get("files"), body.get("sure", [])
    if not all(isinstance(x, list) and all(isinstance(i, str) for i in x) for x in (wanted, sure)) or not wanted or len(set(wanted)) != len(wanted):
        raise fail(400, "Petición no válida")

    def leave() -> list[str]:
        store = app[STORE]
        _writable(store)
        there = {r["id"]: r for r in store.repairs(request.match_info["id"])}
        chosen = [there.get(i) for i in wanted]
        if not all(chosen) or any(r["state"] != "ready" for r in chosen):
            raise fail(409, "Ha cambiado. Revisa cómo ha quedado")
        if any(doubtful(r["data"]) and r["id"] not in sure for r in chosen):
            raise fail(409, "Alguno no ha quedado igual. Escúchalo y confírmalo")
        paths = {r["path"] for r in chosen}
        store.free(paths)
        _allowed(request, len(chosen), len(chosen))
        made = []
        with store.change() as db:
            store.free(paths, db)
            for r in chosen:
                ident, d = store.new_id(), r["data"]
                target = store.edit_folder(ident)
                target.mkdir(parents=True)
                store.create_edit(ident, request[USER], request[USER_NAME], r["path"].rpartition("/")[2], {
                    "kind": "folder", "action": r["kind"], "files": [{"path": r["path"], "new": f"{r['path'].rpartition('/')[0]}/{d['name']}".lstrip("/")}], "original": d["original"],
                    "made": {"file": d["out"], "digest": d["made"], "filled": d["filled"]}}, db)
                if not store.update_repair(r["id"], db, state="accepted", data={**d, "edit": ident}, was="ready"):
                    raise fail(409, "Ha cambiado. Revisa cómo ha quedado")
                os.link(repair.folder(store.data_dir, r["id"]) / d["out"], target / d["out"])  # at once, whatever its size
                made.append(ident)
        for r in chosen:
            shutil.rmtree(repair.folder(store.data_dir, r["id"]), ignore_errors=True)
        return made
    try:
        return web.json_response({"edits": await asyncio.to_thread(leave)})
    except Busy as err:
        raise busy(err) from err
    except FileNotFoundError as err:
        raise fail(409, "La copia ha caducado. Vuelve a empezar") from err


async def discard(request: web.Request):
    need(request, "manager")
    await asyncio.to_thread(request.app[STORE].drop_repairs, request.match_info["id"])
    return web.json_response({})


async def bin_them(request: web.Request):
    """To the trash, one by one, so that each one can come back."""
    need(request, "manager")
    body = await _body(request)
    files = _asked(body.get("files"))
    if len(files) > AT_ONCE or body.get("confirmed") != len(files):
        raise fail(400, "Petición no válida")

    def leave() -> list[str]:
        store = request.app[STORE]
        _writable(store)
        _chosen(request.app, files)
        paths, made = {f["path"] for f in files}, []
        store.free(paths)
        _allowed(request, len(files), len(files))
        with store.change() as db:
            store.free(paths, db)
            for f in files:
                made.append(store.new_id())
                store.create_edit(made[-1], request[USER], request[USER_NAME], f["path"].rpartition("/")[2],
                                  {"kind": "folder", "action": "bin", "version": f["version"], "files": [{"path": f["path"], "new": f["path"]}]}, db)
        return made
    return web.json_response({"edits": await _reading(leave)})


async def swap_start(request: web.Request):
    """A good copy of a song is going to be uploaded, in parts."""
    need(request, "manager")
    body, app = await _body(request), request.app
    file, name, size = body.get("file"), body.get("name"), body.get("size")
    if not isinstance(name, str) or type(size) is not int or size <= 0:
        raise fail(400, "Petición no válida")
    suffix = os.path.splitext(name)[1].lower()
    if suffix not in tags.TYPES:
        raise fail(400, "La copia tiene que ser un archivo FLAC, M4A o MP3")
    if size > app[SETTINGS].max_upload:
        raise fail(413, f"La subida supera el máximo de {app[SETTINGS].max_upload // MIB} MB")
    [file] = _asked([file])

    def leave() -> dict:
        store = app[STORE]
        _chosen(app, [file])
        _not_too_many(request, 1)
        if shutil.disk_usage(store.data_dir).free - promised(app) - 3 * size < app[SETTINGS].reserved_space:
            raise fail(507, "No hay espacio suficiente en Home Assistant")
        batch, [ident] = store.create_repairs("swap", "receiving", request[USER], request[USER_NAME], [{k: file[k] for k in ("path", "version")}], {"stored": f"up{suffix}", "expected": size})
        repair.folder(store.data_dir, ident).mkdir(parents=True)
        (repair.folder(store.data_dir, ident) / f"up{suffix}").touch()
        return {"id": batch, "part": ident}
    return web.json_response(await _reading(leave))


async def swap_part(request: web.Request):
    """Append one part. If it fails, the file stays as it was, so that it can be sent again."""
    need(request, "manager")
    app, ident = request.app, request.match_info["id"]
    store, taking = app[STORE], app[RECEIVING]
    found = await asyncio.to_thread(store.get_repair, ident)
    if not found or found["state"] != "receiving" or found["user"] != request[USER]:
        raise fail(404, "Esa subida ya no existe")
    if ident in taking:
        raise fail(409, "Ya se está recibiendo una parte")
    path, total = repair.folder(store.data_dir, ident) / found["data"]["stored"], found["data"]["expected"]
    taking.add(ident)
    try:
        if await asyncio.to_thread(lambda: shutil.disk_usage(store.data_dir).free - promised(app)) < app[SETTINGS].reserved_space:
            raise fail(507, "No hay espacio suficiente en Home Assistant")
        before = received = path.stat().st_size
        if _number_of(request) != before:
            raise fail(409, "Posición inesperada", received=before)
        done = False
        try:
            with open(path, "ab") as f:
                async for data in request.content.iter_chunked(MIB):
                    received += len(data)
                    if received > total:
                        raise fail(413, "Ha llegado más de lo anunciado")
                    await asyncio.to_thread(f.write, data)
            done = True
        finally:
            if not done and path.exists():
                os.truncate(path, before)
        await asyncio.to_thread(lambda: store.update_repair(ident, state="queued" if received == total else "receiving", was="receiving"))
    except FileNotFoundError as err:
        raise fail(404, "Esa subida ya no existe") from err
    finally:
        taking.discard(ident)
    return web.json_response({"received": received})


def _number_of(request: web.Request) -> int:
    text = request.query.get("offset", "")
    if not text.isascii() or not text.isdigit() or len(text) > 12:
        raise fail(400, "Petición no válida")
    return int(text)


async def listen(request: web.Request):
    """The new one, before it is in the library."""
    need(request, "manager")
    store = request.app[STORE]
    found = await asyncio.to_thread(store.get_repair, request.match_info["id"])
    if not found or found["state"] != "ready":
        raise fail(404, "Esa copia ya no está")
    path = repair.folder(store.data_dir, found["id"]) / found["data"]["out"]
    return await play(request, path.suffix, lambda: open(path, "rb"))


def routes(app: web.Application, key: str) -> list:
    app[RECEIVING] = set()
    return [web.get("/api/problems", listing), web.post("/api/problems/trash", bin_them), web.post("/api/repairs", start), web.get(f"/api/repairs/{key}", one),
            web.post(f"/api/repairs/{key}/accept", accept), web.post(f"/api/repairs/{key}/discard", discard), web.get(f"/api/repairs/{key}/listen", listen),
            web.post("/api/replacements", swap_start), web.post(f"/api/replacements/{key}", swap_part)]
