"""The genres: which ones there are, new ones, and changing one in all the songs that have it."""

import asyncio

from aiohttp import web

from . import index
from .names import similar
from .store import PER_HOUR, Busy
from .web import STORE, USER, USER_NAME, _allowed, _body, _writable, busy, can, fail, need

MAX_NAME, MAX_NAMES, MAX_GENRES = 100, 50, 2000
PER_EDIT = 100  # songs of a same album in one go


def _all(store) -> dict[str, dict]:
    """Those that some song has, and those that somebody has created."""
    empty = {"songs": 0, "fixed": 0, "albums": 0}
    return {**{name: empty for name in store.genres()}, **index.genres(store.data_dir)}


async def listing(request: web.Request):
    found = await asyncio.to_thread(_all, request.app[STORE])
    return web.json_response([{"name": name, **found[name]} for name in sorted(found, key=lambda n: (similar(n), n))])


def _name(text) -> str:
    name = " ".join("".join(c if c.isprintable() else " " for c in text).split()) if isinstance(text, str) else ""
    if not name or len(name) > MAX_NAME:
        raise fail(400, f"Escribe un nombre de hasta {MAX_NAME} letras")
    if ";" in name or "\\" in name:
        raise fail(400, "El nombre de un género no puede llevar punto y coma ni barra invertida")
    return name


async def create(request: web.Request):
    name = _name((await _body(request)).get("name"))

    def save():
        store = request.app[STORE]
        there = _all(store)
        if same := next((n for n in there if similar(n) == similar(name)), None):
            raise fail(409, f"Ya existe «{same}»", same=same)
        if len(there) >= MAX_GENRES:
            raise fail(409, "Hay demasiados géneros. Elimina antes los que no se usen")
        with store.change() as db:
            store.choose_genres(name, [], db)
            store.log(request[USER], request[USER_NAME], "genre_created", name, None, db)
    await asyncio.to_thread(save)
    return web.json_response({"name": name})


def _not_too_many(request: web.Request, files: int) -> None:
    """Said before asking, so that it does not end stopping all that this person had asked for."""
    before = 0 if can(request, "admin") else request.app[STORE].lately(request[USER])
    if before + files > PER_HOUR and not can(request, "admin"):
        also = f", y en la última hora ya has cambiado {before}" if before else ""
        raise fail(409, f"Son {files} archivos{also}. Para cambiar más de {PER_HOUR} en una hora hace falta un administrador de Home Assistant")


async def change(request: web.Request):
    """Some genres become another one, or none. `confirmed` is how many songs there were on the screen."""
    need(request, "manager")
    body = await _body(request)
    names, to = body.get("names"), body.get("to")
    if not isinstance(names, list) or not 0 < len(names) <= MAX_NAMES or not all(isinstance(n, str) for n in names) or type(body.get("confirmed")) is not int:
        raise fail(400, "Petición no válida")
    if to is not None and not isinstance(to, str):
        raise fail(400, "Petición no válida")
    if to is not None and to not in await asyncio.to_thread(_all, request.app[STORE]):
        to = _name(to)
    names = [n for n in dict.fromkeys(names) if n != to]
    if not names:
        raise fail(400, "Es el mismo nombre")

    def leave() -> str | None:
        store = request.app[STORE]
        there = _all(store)
        if not set(names) <= set(there):
            raise fail(409, "Los géneros han cambiado. Vuelve a mirar la lista")
        same = next((n for n in there if to and to not in there and n not in names and similar(n) == similar(to)), None)
        if same:
            raise fail(409, f"Ya existe «{same}». Si quieres juntarlos, une los dos")
        albums = index.with_genres(store.data_dir, set(names))
        total = sum(len(a["paths"]) for a in albums)
        if not total and any(there[n]["fixed"] for n in names):
            raise fail(409, "Solo lo tienen archivos que no se pueden editar por su formato, así que no se puede cambiar")
        _not_too_many(request, total)
        if total != body["confirmed"]:
            raise fail(409, "Los géneros han cambiado. Vuelve a mirar la lista", confirm=total)
        title = f"{', '.join(names)} → {to}" if to else f"{', '.join(names)}: eliminado"
        group = store.new_id() if total else None
        if total:
            _writable(store)
            wanted = {p for a in albums for p in a["paths"]}
            store.free(wanted)
            _allowed(request, total)
        with store.change() as db:
            if total:
                store.free(wanted, db)
            made = store.genres()
            store.choose_genres(to if made & set(names) or not total else None, names, db)
            for a in albums:
                for at in range(0, len(a["paths"]), PER_EDIT):
                    store.create_edit(store.new_id(), request[USER], request[USER_NAME], a["title"], {
                        "kind": "genre", "group": group, "group_title": title, "names": names, "to": to, "paths": a["paths"][at:at + PER_EDIT]}, db)
            if not total:
                store.log(request[USER], request[USER_NAME], "genre_changed", title, None, db)
        return group
    try:
        return web.json_response({"id": await asyncio.to_thread(leave)})
    except Busy as err:
        raise busy(err) from err


def _shown(store, ident: str) -> dict:
    edits = [e for e in store.group(ident) if e["request"]["kind"] == "genre"]
    if not edits:
        raise fail(404, "Ese cambio ya no existe")
    states, first = [e["state"] for e in edits], edits[0]
    return {"id": ident, "title": first["request"].get("group_title"), "user_name": first["user_name"], "created": first["created"],
            "albums": [{"title": e["title"], "state": e["state"], "reason": e["reason"], "message": e["message"], "songs": len(e["record"].get("ops", []))} for e in edits],
            "working": any(s in ("queued", "undoing") for s in states), "ended": sum(s not in ("queued", "undoing") for s in states),
            "waiting": len(store.not_begun(ident)), "undoable": "done" in states, "stopped": store.braked(first["user"]) and "queued" in states}


async def one(request: web.Request):
    need(request, "user")
    return web.json_response(await asyncio.to_thread(_shown, request.app[STORE], request.match_info["id"]))


async def undo(request: web.Request):
    need(request, "manager")

    def leave():
        store, ident = request.app[STORE], request.match_info["id"]
        _writable(store)
        shown = _shown(store, ident)
        if shown["working"]:
            raise fail(409, "Espera a que termine")
        store.free(store.group_paths([e for e in store.group(ident) if e["state"] == "done"]), but=ident)
        files = sum(a["songs"] for a in shown["albums"] if a["state"] == "done")
        _not_too_many(request, files)
        _allowed(request, files)
        if not store.undo_group(ident, request[USER], request[USER_NAME]):
            raise fail(409, "Ya no se puede deshacer. Revisa cómo ha quedado")
    try:
        await asyncio.to_thread(leave)
    except Busy as err:
        raise busy(err) from err
    return web.json_response({})


async def cancel(request: web.Request):
    need(request, "manager")

    def stop() -> int:
        _shown(request.app[STORE], request.match_info["id"])
        return request.app[STORE].cancel_group(request.match_info["id"])
    if not await asyncio.to_thread(stop):
        raise fail(409, "Ya no queda nada en espera")
    return web.json_response({})


def routes(key: str) -> list:
    return [web.get("/api/genres", listing), web.post("/api/genres", create), web.post("/api/genres/change", change),
            web.get(f"/api/genres/changes/{key}", one), web.post(f"/api/genres/changes/{key}/undo", undo), web.post(f"/api/genres/changes/{key}/cancel", cancel)]
