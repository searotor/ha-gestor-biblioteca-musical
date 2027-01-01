"""The web part of the copies: asks the worker for them, and sends the music straight to whoever downloads it."""

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import threading
from urllib.parse import quote

from aiohttp import web

from . import copies, restore
from .guard import LibraryUnavailable, UnsafePath, split
from .names import safe_name
from .store import Store
from .web import DOWNLOADS, LIBRARY, SETTINGS, STORE, UPLOADS, USER, USER_NAME, VAULT, _allowed, _body, _own, _reading, _touched, _writable, fail, need

log = logging.getLogger("mlm.web")
JOB = ("id", "created", "updated", "state", "message", "user_name", "title")
ACTIVE = ("queued", "running")
MAX_DOWNLOADS = 3


def _shown(job: dict, *keys: str) -> dict:
    return {**{k: job[k] for k in JOB}, **{k: job["data"].get(k) for k in keys}}


def manager(handler):
    """Only for who manages the music. Says so before looking at anything."""
    async def guarded(request: web.Request):
        need(request, "manager")
        return await handler(request)
    return guarded


def _vault(app: web.Application) -> dict | None:
    vault = app[VAULT]
    if vault is None:
        return None
    out = {"path": str(vault.root), "error": None, "versions": [], "free": None}
    try:
        vault.require_writable()
        space = os.statvfs(vault.root)
        out |= {"versions": copies.versions(vault.root), "free": space.f_bavail * space.f_frsize}
    except (LibraryUnavailable, OSError) as err:
        out["error"] = str(err) if isinstance(err, LibraryUnavailable) else "no se puede leer"
    return out


@manager
async def overview(request: web.Request):
    app = request.app

    def read():
        store, settings = app[STORE], app[SETTINGS]
        return {"vault": _vault(app), "days": settings.backup_days, "keep": settings.backup_keep,
                "copies": [{**_shown(j, "type", "size", "files", "songs", "progress", "ask", "omitted", "omitted_count", "unrestorable", "unchanged"),
                            "there": (store.data_dir / "copies" / f"{j['id']}.zip").is_file()} for j in store.jobs("copy", 20)],
                "restores": [_shown(j, "scope") for j in store.jobs("restore", 20) if j["state"] not in ("receiving", "discarded")]}
    return web.json_response(await asyncio.to_thread(read))


def _listed(app: web.Application, path: str) -> tuple[list, str]:
    library = app[LIBRARY]
    library.require_readable()
    try:
        root = library.resolve(path) if path else library.root
        if path and (not all(map(copies.visible, split(path))) or not root.is_dir()):
            raise UnsafePath(path)
    except UnsafePath as err:
        raise fail(404, "Esa carpeta ya no está") from err
    found = [(f"{path}/{f[0]}" if path else f[0], *f[1:]) for f in copies.walk(root)]
    return found, hashlib.sha256(repr(found).encode("utf-8", "surrogateescape")).hexdigest()[:16]


def _part_size(app: web.Application) -> int:
    """Smaller than what can be uploaded, to be able to restore it."""
    return int(app[SETTINGS].max_upload * .9)


@manager
async def size(request: web.Request):
    """How much there is to copy, before asking for it."""
    app, path = request.app, request.query.get("path", "")

    def read():
        found, version = _listed(app, path)
        out = {"files": len(found), "size": sum(f[1] for f in found), "version": version,
               "parts": [{"files": len(p), "size": sum(f[1] for f in p), "first": p[0][0], "last": p[-1][0]}
                         for p in copies.split_parts(found, _part_size(app))]}
        if app[VAULT] and not path:
            try:
                there = copies.versions(app[VAULT].root)
                old = {f["path"]: (f["size"], f["mtime"]) for f in copies.read_list(app[VAULT].root, there[0])["files"]} if there else {}
                out["pending"] = sum(f[1] for f in found if old.get(f[0]) != (f[1], f[2]))
            except (copies.CopyFailed, OSError):
                pass
        return out
    return web.json_response(await _reading(read))


@manager
async def start(request: web.Request):
    body, app = await _body(request), request.app
    kind = body.get("type")
    if kind not in ("light", "full") or type(body.get("force", False)) is not bool:
        raise fail(400, "Petición no válida")
    if kind == "full" and app[VAULT] is None:
        raise fail(409, "No hay una carpeta configurada para las copias completas")

    if body.get("force"):
        need(request, "admin")  # it is what tells a mistake or an attack from a real change

    def leave() -> str:
        store = app[STORE]
        if any(j["state"] in ACTIVE and j["data"]["type"] == kind for j in store.jobs("copy")):
            raise fail(409, "Ya hay una copia en marcha")
        return store.create_job("copy", "queued", request[USER], request[USER_NAME], "Copia ligera" if kind == "light" else "Copia completa",
                                {"type": kind, "force": body.get("force", False)})
    return web.json_response({"id": await asyncio.to_thread(leave)})


@manager
async def light_file(request: web.Request):
    job = await asyncio.to_thread(request.app[STORE].get_job, request.match_info["id"])
    path = request.app[STORE].data_dir / "copies" / f"{request.match_info['id']}.zip"
    if not job or job["kind"] != "copy" or not path.is_file():
        raise fail(404, "Esa copia ya no está")
    return web.FileResponse(path, headers={  # can be resumed
        "Content-Type": "application/zip", "Content-Disposition": f'attachment; filename="copia-ligera-{copies.stamp(job["created"])}.zip"'})


class _Pipe:
    """What the ZIP writes in another thread goes out through the connection, at its pace."""

    def __init__(self, response: web.StreamResponse, loop):
        self.response, self.loop, self.gone, self.held = response, loop, threading.Event(), bytearray()

    def write(self, data) -> int:
        self.held += data
        if len(self.held) >= 256 * 1024:
            self.flush(True)
        return len(data)

    def flush(self, now: bool = False) -> None:
        if self.gone.is_set():
            raise copies.CopyFailed("La descarga se ha cortado")
        if now and self.held:
            data, self.held = bytes(self.held), bytearray()
            asyncio.run_coroutine_threadsafe(self.response.write(data), self.loop).result(600)


@manager
async def download(request: web.Request):
    """An album, an artist, or a part of the library. Nothing is kept here."""
    app, q = request.app, request.query
    path, part = q.get("path", ""), q.get("part", "1")
    if not re.fullmatch(r"\d{1,4}", part):
        raise fail(400, "Petición no válida")
    found, version = await _reading(_listed, app, path)
    parts, n = copies.split_parts(found, _part_size(app)), int(part)
    if q.get("version") != version:
        raise fail(409, "La biblioteca ha cambiado desde que se calcularon las partes. Vuelve a la pantalla de copias")
    if not 0 < n <= len(parts):
        raise fail(404, "Esa parte no existe")
    name = safe_name(path.replace("/", " - ") or "biblioteca").replace('"', "") + (f" ({n} de {len(parts)})" if len(parts) > 1 else "")
    going = app[DOWNLOADS]["now"]
    if len(going) >= MAX_DOWNLOADS or request[USER] in going:
        raise fail(429, "Ya hay una descarga en marcha. Espera a que acabe")
    going.append(request[USER])
    try:
        return await _send(request, parts[n - 1], name)
    finally:
        going.remove(request[USER])


async def _send(request: web.Request, part: list, name: str) -> web.StreamResponse:
    app, plain = request.app, name.encode("ascii", "ignore").decode() or "copia"
    response = web.StreamResponse(headers={
        "Content-Type": "application/zip", "Cache-Control": "no-store",
        "Content-Disposition": f"attachment; filename=\"{plain}.zip\"; filename*=UTF-8''{quote(name)}.zip"})
    await response.prepare(request)
    pipe = _Pipe(response, asyncio.get_running_loop())

    def send():
        copies.stream_zip(app[LIBRARY], part, pipe)
        pipe.flush(True)
    try:
        # In threads of their own: a slow download must not leave the rest without any.
        await asyncio.get_running_loop().run_in_executor(app[DOWNLOADS]["threads"], send)
    except BaseException as err:
        # Cut it: an ordinary end would look like a good download.
        pipe.gone.set()
        if request.transport:
            request.transport.abort()
        if not isinstance(err, Exception):
            raise
        log.warning("descarga sin terminar: %s", copies.failure(err))
        return response
    await response.write_eof()
    return response


# --- Restoring ----------------------------------------------------------------------------------------------

@manager
async def restore_start(request: web.Request):
    body, app = await _body(request), request.app
    source = {k: body[k] for k in ("vault", "copy", "upload") if k in body}
    if len(source) != 1 or not all(isinstance(v, str) for v in source.values()):
        raise fail(400, "Petición no válida")
    store = app[STORE]
    [(kind, value)] = source.items()
    if kind == "upload":
        return web.json_response({"id": await _uploaded(request, value)})

    def leave() -> str:
        if kind == "vault":
            if app[VAULT] is None or value not in copies.versions(app[VAULT].root):
                raise fail(404, "Esa copia ya no está")
            title = f"Copia completa del {_day(value)}"
        else:
            job = store.get_job(value)
            if not job or job["kind"] != "copy" or not (store.data_dir / "copies" / f"{value}.zip").is_file():
                raise fail(404, "Esa copia ya no está")
            title = f"Copia ligera del {_day(copies.stamp(job['created']))}"
        return store.create_job("restore", "checking", request[USER], request[USER_NAME], title, {"source": source})
    return web.json_response({"id": await _reading(leave)})


def _day(stamp: str) -> str:
    return f"{stamp[8:10]}/{stamp[5:7]}/{stamp[:4]}, {stamp[11:13]}:{stamp[13:15]}"


async def _uploaded(request: web.Request, ident: str) -> str:
    """Take for this what arrived as an upload."""
    app = request.app
    upload = _own(request, ident)
    files = upload["files"]
    if len(files) != 1 or not files[0]["name"].lower().endswith(".zip"):
        raise fail(400, "Tiene que ser el ZIP de una copia")
    if files[0]["received"] != files[0]["size"]:
        raise fail(409, "La subida está incompleta")
    del app[UPLOADS][ident]

    def take() -> str:
        store: Store = app[STORE]
        new = store.create_job("restore", "receiving", request[USER], request[USER_NAME], files[0]["name"].rpartition("/")[2][:200], {"source": {"zip": True}})
        folder = store.data_dir / "restores" / new
        folder.mkdir(parents=True)
        os.replace(store.staging(ident) / "up" / files[0]["stored"], folder / "copy.zip")
        store.cancel(ident)
        store.move_job(new, ("receiving",), "checking", {})
        return new
    return await asyncio.to_thread(take)


def _job(request: web.Request) -> dict:
    job = request.app[STORE].get_job(request.match_info["id"])
    if not job or job["kind"] != "restore":
        raise fail(404, "Esa restauración no existe")
    return job


@manager
async def one_restore(request: web.Request):
    def read():
        job, store = _job(request), request.app[STORE]
        edits = store.job_edits(job["id"])
        return {**_shown(job, "kind", "made", "scope", "only", "found", "progress", "songs", "files", "ignored", "changes"),
                "parts": [{"id": e["id"], "title": e["title"], "state": e["state"], "reason": e["reason"], "message": e["message"]} for e in edits][:300],
                "undoable": any(e["state"] == "done" for e in edits)}
    return web.json_response(await asyncio.to_thread(read))


@manager
async def contents(request: web.Request):
    """The artists and albums of a copy, to choose one."""
    def read():
        job = _job(request)
        try:
            found = json.loads((request.app[STORE].data_dir / "restores" / job["id"] / "index.json").read_text())
        except OSError as err:
            raise fail(404, "Esa copia ya no está disponible") from err
        count: dict[str, int] = {}
        for one in found["songs"] or found["files"]:
            parts = one["path"].split("/")[:-1]
            for n in range(1, min(len(parts), 2) + 1):
                count["/".join(parts[:n])] = count.get("/".join(parts[:n]), 0) + 1
        return [{"path": p, "files": n} for p, n in sorted(count.items())]
    return web.json_response(await asyncio.to_thread(read))


def _moved(done: bool) -> web.Response:
    if not done:
        raise fail(409, "Ya no se puede. Revisa cómo ha quedado")
    return web.json_response({})


@manager
async def compare(request: web.Request):
    body = await _body(request)
    scope, only = body.get("scope", ""), body.get("only")
    if not isinstance(scope, str) or only not in restore.ONLY:
        raise fail(400, "Petición no válida")
    job = await asyncio.to_thread(_job, request)
    if only and job["data"].get("kind") != "ligera":
        raise fail(400, "Petición no válida")
    return _moved(await asyncio.to_thread(request.app[STORE].move_job, job["id"], ("open", "ready", "failed"), "comparing", {
        "scope": scope, "only": only, "found": None, "asked": Store.new_id()}))


@manager
async def confirm(request: web.Request):
    """`total` is what the person has seen on the screen."""
    body, app = await _body(request), request.app
    changes, total = body.get("changes"), body.get("total")
    if type(changes) is not bool or type(total) is not int or type(body.get("damaged", False)) is not bool:
        raise fail(400, "Petición no válida")

    def leave() -> bool:
        _writable(app[STORE])
        job = _job(request)
        found = job["data"].get("found") or {}
        if job["state"] != "ready" or not total or total != found["add"]["files"] + (found["change"]["files"] if changes else 0):
            raise fail(409, "La comparación ha cambiado. Revísala otra vez")
        if found["damaged"]["files"] and not body.get("damaged"):
            raise fail(409, "Hay archivos dañados en la copia. No se ha cambiado nada")
        _allowed(request, total)
        (app[STORE].data_dir / "restores" / job["id"] / "batches.json").unlink(missing_ok=True)
        return app[STORE].move_job(job["id"], ("ready",), "restoring", {"changes": changes, "next": 0, "last": None, "bad": []},
                                   user=request[USER], user_name=request[USER_NAME])  # from now on it is of whoever says yes
    return _moved(await _reading(leave))


@manager
async def restore_undo(request: web.Request):
    def leave() -> bool:
        _writable(request.app[STORE])
        done = [e for e in request.app[STORE].job_edits(_job(request)["id"]) if e["state"] == "done"]
        _allowed(request, sum(map(_touched, done)))
        return request.app[STORE].move_job(_job(request)["id"], ("done", "failed"), "undoing",
                                           {"undone_by": [request[USER], request[USER_NAME]], "tried": []})
    return _moved(await asyncio.to_thread(leave))


@manager
async def discard(request: web.Request):
    def leave() -> bool:
        ident = _job(request)["id"]
        done = request.app[STORE].move_job(ident, ("checking", "open", "comparing", "ready"), "discarded", {})
        if done:
            shutil.rmtree(request.app[STORE].data_dir / "restores" / ident, ignore_errors=True)
        return done
    return _moved(await asyncio.to_thread(leave))


def routes(key: str) -> list:
    return [
        web.get("/api/copies", overview), web.post("/api/copies", start), web.get("/api/copies/size", size),
        web.get("/api/copies/download", download), web.get(f"/api/copies/{key}/file", light_file),
        web.post("/api/restores", restore_start), web.get(f"/api/restores/{key}", one_restore),
        web.get(f"/api/restores/{key}/contents", contents), web.post(f"/api/restores/{key}/compare", compare),
        web.post(f"/api/restores/{key}/start", confirm), web.post(f"/api/restores/{key}/undo", restore_undo),
        web.post(f"/api/restores/{key}/discard", discard),
    ]
