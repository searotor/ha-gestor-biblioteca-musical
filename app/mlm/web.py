"""The web part: who you are, uploads, and what is in the library. Never writes in it."""

import asyncio
import io
import json
import logging
import os
import re
import shutil
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote

from aiohttp import web

from . import VERSION, activity, folders, images, index, online, pace, problems, songs, space
from .guard import Library, LibraryUnavailable, UnsafePath
from .identify import NotARelease, ServiceUnavailable, parse_release
from .intake import is_junk
from .names import similar
from .settings import Settings
from .services import SERVICES, Invalid, Services
from .store import LEVELS, PRIVATE, WAITING_PER_PERSON, Busy, Refused, Store
from .supervisor import Supervisor
from .tags import UnsupportedFile

INGRESS_PROXY = "172.30.32.2"
PORT = 8099
ADMIN_GROUP = "system-admin"
MIB = 1024 ** 2
UPLOAD_EXPIRY = 6 * 3600
UPLOADS_PER_PERSON = 3
MAX_COVER = 20 * MIB
PAGE = 60
STATIC = Path(__file__).parent / "static"
APP = Path(__file__).parents[1]
SOURCE = ("mlm", "translations", "Dockerfile", "apparmor.txt", "config.yaml", "requirements.txt", "requirements.lock", "icon.png", "logo.png",
          "LICENSE", "README.md", "DOCS.md", "CHANGELOG.md", "LICENCIAS.md")
IDENTITY_HEADERS = ("X-Remote-User-Id", "X-Remote-User-Groups")
HISTORY_LIMIT = 200
CONFIRM_FILES, MAX_EDIT = 100, 500
IMAGE_EXPIRY = 6 * 3600
READ_AGAIN = 600  # seconds
QUEUED_PER_PERSON = 50
SIZE_PER_PERSON = 5  # times the largest upload
TRASH_DAYS = 7  # before that, only an administrator of Home Assistant can delete for good

PROXY = web.AppKey("proxy", str)
SETTINGS = web.AppKey("settings", Settings)
STORE = web.AppKey("store", Store)
LIBRARY = web.AppKey("library", Library)
CHOSEN = web.AppKey("chosen", Services)
UPLOADS = web.AppKey("uploads", dict)
USER = web.RequestKey("user", str)
USER_NAME = web.RequestKey("user_name", str)
LEVEL = web.RequestKey("level", str)
VAULT = web.AppKey("vault", Library)
DOWNLOADS = web.AppKey("downloads", dict)
PICTURES = web.AppKey("pictures", ThreadPoolExecutor)  # opening songs to look for theirs must not leave the rest without threads
IN_USE = web.AppKey("in_use", dict)
MA = web.AppKey("ma", dict)  # the connection with Music Assistant, once it is there
SUPERVISOR = web.AppKey("supervisor", Supervisor)
PACKED = web.AppKey("packed", dict)  # its own code, ready to download
ORDER = (*LEVELS, "admin")
IN_USE_EXPIRY = 45

log = logging.getLogger("mlm.web")


def fail(status: int, message: str, **more) -> web.HTTPException:
    kinds = {400: web.HTTPBadRequest, 401: web.HTTPUnauthorized, 403: web.HTTPForbidden,
             404: web.HTTPNotFound, 502: web.HTTPBadGateway, 409: web.HTTPConflict, 429: web.HTTPTooManyRequests,
             503: web.HTTPServiceUnavailable, 507: web.HTTPInsufficientStorage}
    body = json.dumps({"error": message, **more})
    if status == 413:
        return web.HTTPRequestEntityTooLarge(0, 0, text=body, content_type="application/json")
    return kinds[status](text=body, content_type="application/json")


def busy(err: Busy) -> web.HTTPException:
    return fail(409, f"Se están guardando otros cambios en «{err.title}». Espera a que terminen", saving=err.ref)


# --- The door -----------------------------------------------------------------------------------

@web.middleware
async def gate(request: web.Request, handler):
    """Every request passes here, including static files and unknown paths."""
    peer = request.transport.get_extra_info("peername") if request.transport else None
    if not peer or peer[0] != request.app[PROXY]:
        raise fail(403, "Solo se puede entrar desde Home Assistant")
    if any(len(request.headers.getall(name, ())) > 1 for name in IDENTITY_HEADERS):
        raise fail(400, "Identidad ambigua")
    user = request.headers.get("X-Remote-User-Id", "").strip()
    if not user:
        raise fail(401, "Home Assistant no ha dicho quién eres")
    groups = request.headers.get("X-Remote-User-Groups", "")
    request[USER] = user
    request[USER_NAME] = _name(request.headers.get("X-Remote-User-Display-Name")
                                 or request.headers.get("X-Remote-User-Name") or "Alguien")
    # What Home Assistant says is never kept, so that taking it away there has effect.
    admin = request.app[SUPERVISOR].trusted and ADMIN_GROUP in [g.strip() for g in groups.split(",")]
    level = await asyncio.to_thread(request.app[STORE].person, user, request[USER_NAME], admin)
    request[LEVEL] = "admin" if admin else level
    if request.method not in ("GET", "HEAD"):
        # Other sites cannot add this header without a permission we never give.
        if request.headers.get("X-MLM-Request") != "1" \
                or request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            raise fail(403, "Petición de otra página")
        # Here and not in each handler, so that none can forget it. Some ask for more.
        need(request, "user")
    return await handler(request)


async def _headers(request: web.Request, response: web.StreamResponse) -> None:
    """In every answer, also in errors and downloads."""
    response.headers.update({
        "Content-Security-Policy":
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'self'; base-uri 'none'; "
            "form-action 'none'; object-src 'none'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
    })
    response.headers.setdefault("Cache-Control", "no-store")


def can(request: web.Request, level: str) -> bool:
    return ORDER.index(request[LEVEL]) >= ORDER.index(level)


def need(request: web.Request, level: str) -> None:
    if not can(request, level):
        raise fail(403, {
            "user": "Solo puedes consultar. Pide permiso a un administrador de Home Assistant",
            "manager": "Eso solo lo puede hacer un administrador de la música",
            "admin": "Eso solo lo puede hacer un administrador de Home Assistant"}[level])


def _name(raw: str) -> str:
    text = unquote(raw.encode("utf-8", "surrogateescape").decode("utf-8", "replace"))
    return "".join(c for c in text if c.isprintable())[:100]


async def _body(request: web.Request, limit: int = MIB) -> dict:
    raw = bytearray()
    async for part in request.content.iter_chunked(MIB):
        raw += part
        if len(raw) > limit:
            raise fail(413, "Petición demasiado grande")
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise fail(400, "Petición no válida")
    return data


def _number(request: web.Request, name: str, default: int = 0) -> int:
    text = request.query.get(name, str(default))
    if not re.fullmatch(r"\d{1,9}", text):
        raise fail(400, "Petición no válida")
    return int(text)


# --- Reading --------------------------------------------------------------------------------------

async def page(request: web.Request):
    return web.FileResponse(STATIC / "index.html")


def _copy_failed(store: Store) -> str | None:
    """Why the last full copy could not be made. Nobody looks at a scheduled one."""
    last = next((j for j in store.jobs("copy") if j["data"]["type"] == "full"), None)
    return last["message"] if last and (last["state"] == "failed" or last["data"].get("tries")) else None


def _place(root: Path) -> dict:
    """The folder that has been chosen, and those there are: a wrong name is the usual mistake."""
    try:
        there = sorted(e.name for e in os.scandir("/media") if e.is_dir())[:20] if root.parts[1:2] == ("media",) else []
    except OSError:
        there = []
    return {"chosen": str(root), "there": there}


async def status(request: web.Request):
    store, settings = request.app[STORE], request.app[SETTINGS]

    def collect():
        return {
            "version": VERSION, "user": request[USER_NAME], "level": request[LEVEL],
            "newcomers": sum(p["level"] is None and not p["admin"] for p in store.people()) if can(request, "admin") else 0,
            "library": store.meta("library"), "index": store.meta("index"),
            "indexing": bool(store.meta("indexing")), "reading": store.meta("indexing") or None,
            "path": _place(settings.library_path) if can(request, "admin") else None, "refresh": bool(store.meta("refresh")),
            "worker": time.time() - (store.meta("alive") or 0) < 30,
            "waiting": store.count(("waiting",)), "others": store.meta("others") or 0, "problems": store.count_problems(),
            "latest": index.latest(store.data_dir),
            "services": {k: [SERVICES[i].name for i in request.app[CHOSEN].order(k)] for k in ("metadata", "covers", "lyrics")},
            "working": store.count(("queued", "ready", "undoing", "joining", "discarding")) + store.pending_edits(),
            "brakes": store.brakes() if can(request, "admin") else None, "braked": store.braked(request[USER]),
            "stuck": bool(store.meta("stuck")),
            "supervisor": None if request.app[SUPERVISOR].trusted else {"version": request.app[SUPERVISOR].version},
            "ma": store.meta("ma"), "ma_genres": store.meta("ma_genres") if can(request, "manager") else None, "ma_on": bool(settings.ma_url and settings.ma_token),
            "copy_failed": _copy_failed(store) if can(request, "manager") else None, "edited": store.last_edit(), "undo": {"days": settings.undo_days, "size": store.undo_size()},
            "free": (free := shutil.disk_usage(store.data_dir).free), "low": can(request, "manager") and free < space.LOW,
            "fits": max(0, min(settings.max_upload, (free - settings.reserved_space) // 3)),  # a ZIP takes three times what it is
            "forgotten": store.forgotten(None if can(request, "manager") else request[USER]),
            "terms": request.app[CHOSEN].pending() if can(request, "admin") else [],
            "limits": {"edit": MAX_EDIT, "upload": settings.max_upload, "files": settings.max_files},
        }
    return web.json_response(await asyncio.to_thread(collect))


async def albums(request: web.Request):
    data, query = request.app[STORE].data_dir, request.query.get("q", "")[:200]
    artist, offset = request.query.get("artist"), _number(request, "offset")
    missing = request.query.get("missing") or None
    order, genre = request.query.get("order") or "artista", request.query.get("genre") or None
    years = re.fullmatch(r"(\d{1,4})-(\d{1,4})", request.query["years"]) if request.query.get("years") else None
    if missing and missing not in index.MISSING or order not in index.ORDERS or request.query.get("years") and not years:
        raise fail(400, "Petición no válida")
    if missing and (request.app[STORE].meta("index") or {}).get("format") != index.FORMAT:
        raise fail(503, "Se está volviendo a leer la biblioteca. Prueba dentro de unos minutos")
    found = await asyncio.to_thread(index.albums, data, query, artist, PAGE + 1, offset, missing, order,
                                    genre and genre[:200], years and (int(years[1]), int(years[2])))
    titles = await asyncio.to_thread(index.songs, data, query) if query.strip() and not offset and not (missing or genre or years) else []
    await asyncio.to_thread(_mark_saving, request.app[STORE], found)
    return web.json_response({"albums": found[:PAGE], "more": len(found) > PAGE, "songs": titles})


async def facets(request: web.Request):
    return web.json_response(await asyncio.to_thread(index.facets, request.app[STORE].data_dir))


async def license_text(request: web.Request):
    return web.FileResponse(APP / "LICENSE", headers={"Content-Type": "text/plain; charset=utf-8"})


async def source(request: web.Request):
    """The licence gives whoever uses the application the right to its code: this very one."""
    def pack() -> bytes:
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for path in sorted(p for name in SOURCE for p in ([APP / name] if (APP / name).is_file() else (APP / name).rglob("*"))):
                if path.is_file() and "__pycache__" not in path.parts:
                    z.write(path, f"music_library_manager/{path.relative_to(APP)}")
        return out.getvalue()
    packed = request.app[PACKED]
    if not packed:
        packed["zip"] = await asyncio.to_thread(pack)
    return web.Response(body=packed["zip"], content_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="music_library_manager-{VERSION}.zip"'})


async def artists(request: web.Request):
    found = await asyncio.to_thread(index.artists, request.app[STORE].data_dir, request.query.get("q", "")[:200])
    return web.json_response(found)


def _mark_saving(store: Store, found: list[dict]) -> None:
    """Which ones are being changed now, and where to follow it."""
    now = store.saving()
    where = index.albums_in(store.data_dir, now, {a["id"] for a in found}) if now else {}
    for a in found:
        a["saving"] = where.get(a["id"])


def _album(request: web.Request) -> dict:
    found = index.album(request.app[STORE].data_dir, int(request.match_info["id"]))
    if found is None:
        raise fail(404, "Ese álbum ya no está en el índice")
    _mark_saving(request.app[STORE], [found])
    wrong = request.app[STORE].problems()
    found["songs"] = [{**s, "problem": wrong.get(s["path"], {}).get("cause")} for s in found["songs"]]
    return found


async def album(request: web.Request):
    return web.json_response(await asyncio.to_thread(_album, request))


async def cover(request: web.Request):
    def read() -> bytes | None:
        from . import tags
        found, library = _album(request), request.app[LIBRARY]
        try:
            library.require_readable()
            names = songs.pictures(library, found["path"], songs.COVER_NAMES) if found["path"] else []
            for name, size, _ in sorted(names, key=lambda n: not n[0].lower().startswith("cover.")):
                if size <= MAX_COVER:
                    with library.reading(f"{found['path']}/{name}") as path:
                        return path.read_bytes()
            first = min(found["songs"], key=lambda s: (s["video"], not s["editable"]))  # the first that can have one
            with library.reading(rel := first["path"]) as path:
                return tags.open_media(path, rel).art
        except (LibraryUnavailable, UnsafePath, OSError, tags.UnsupportedFile):
            return None

    return _picture(await asyncio.get_running_loop().run_in_executor(request.app[PICTURES], read), "Sin carátula")


def _picture(data: bytes | None, missing: str) -> web.Response:
    kind = data and {b"\xff\xd8": "image/jpeg", b"\x89P": "image/png"}.get(data[:2])
    if not kind:
        raise fail(404, missing)
    return web.Response(body=data, content_type=kind, headers={"Cache-Control": "private, max-age=3600"})


SHOWN = ("id", "created", "updated", "version", "state", "reason", "message", "user_name", "title")


async def imports(request: web.Request):
    found = await asyncio.to_thread(request.app[STORE].imports)
    return web.json_response([{k: i[k] for k in SHOWN} for i in found
                              if i["state"] not in ("receiving", "discarded")])


def _parts(store: Store, item: dict) -> list[dict]:
    """Other waiting uploads that look like the same album."""
    def keys(data: dict) -> set:
        titles = {similar(t["album"]) for t in data.get("tracks", []) if t.get("album")}
        return titles | {c["release"] for c in data.get("candidates", [])}
    mine = keys(item["data"])
    return [{"id": o["id"], "title": o["title"], "user_name": o["user_name"], "created": o["created"],
             "tracks": len(o["data"]["tracks"]) + len(o["data"].get("films", []))}
            for o in store.imports(("waiting",))
            if o["id"] != item["id"] and "tracks" in o["data"] and mine & keys(o["data"])]


async def one_import(request: web.Request):
    item = await asyncio.to_thread(request.app[STORE].get, request.match_info["id"])
    if item is None:
        raise fail(404, "Esa importación no existe")
    data = {k: item["data"].get(k) for k in ("tracks", "candidates", "duplicates", "clashes", "ignored", "cover", "joined", "corrected", "films", "extract", "extracted", "not_extracted", "damaged")}
    data["folder"] = (item["data"].get("imported") or {}).get("folder")
    data["cover_from"] = (item["data"].get("imported") or item["data"].get("cover") or {}).get("cover_from" if item["data"].get("imported") else "from")
    data["replaced"] = bool((item["data"].get("imported") or {}).get("replaces"))
    data["undone"] = bool(item["data"].get("undone"))
    data["parts"] = await asyncio.to_thread(_parts, request.app[STORE], item) if item["state"] == "waiting" else []
    data["again"] = item["not_before"] if item["state"] == "waiting" and item["reason"] == "service_down" and item["not_before"] else None
    data["chosen"] = {k: item["decision"].get(k) for k in ("action", "release", "auto")}
    return web.json_response({**{k: item[k] for k in SHOWN}, **data})


def _waiting(request: web.Request) -> tuple[dict, Path]:
    item = request.app[STORE].get(request.match_info["id"])
    if item is None or item["state"] != "waiting" or "tracks" not in item["data"]:
        raise fail(404, "Ese álbum ya no está en espera")
    return item, request.app[STORE].staging(item["id"]) / "in"


async def waiting_cover(request: web.Request):
    def read() -> bytes | None:
        from . import tags
        item, folder = _waiting(request)
        try:
            if item["data"].get("cover"):
                return (folder / item["data"]["cover"]["stored"]).read_bytes()
            return tags.open_media(folder / item["data"]["tracks"][0]["stored"]).art
        except (OSError, UnsupportedFile):
            return None
    return _picture(await asyncio.get_running_loop().run_in_executor(request.app[PICTURES], read), "Sin carátula")


async def waiting_lyrics(request: web.Request):
    def read() -> dict:
        from . import tags
        item, folder = _waiting(request)
        files, out = {x["track"]: x["stored"] for x in item["data"]["lyrics"]}, {}
        for stored in (t["stored"] for t in item["data"]["tracks"]):
            try:
                text = tags.read_fields(folder / stored)["lyrics"]
                text = text or item["data"].get("words", {}).get(stored)
                if not text and stored in files:
                    text = (folder / files[stored]).read_bytes()[:songs.MAX_LYRICS].decode("utf-8-sig", "replace")
                out[stored] = text or None
            except (OSError, UnsupportedFile):
                out[stored] = None
        return out
    return web.json_response(await asyncio.to_thread(read))


async def history(request: web.Request):
    found = await asyncio.to_thread(request.app[STORE].history, HISTORY_LIMIT)
    return web.json_response([h for h in found if h["action"] not in PRIVATE or can(request, "admin")])


async def queue(request: web.Request):
    """What is being done now, in its order, and what has just ended."""
    def read():
        store, user, level = request.app[STORE], request[USER], ORDER.index(request[LEVEL])
        # In this order, what ends meanwhile is in both, and never in none.
        return {"now": activity.now(store, user, level, can(request, "admin")), **activity.recent(store, request.app[LIBRARY], user, level)}
    return web.json_response(await asyncio.to_thread(read))


async def queue_seen(request: web.Request):
    """Up to where this person has seen what could not be done, in whatever device."""
    at = (await _body(request)).get("at")
    if type(at) not in (int, float) or not 0 < at < 1e11:
        raise fail(400, "Petición no válida")
    await asyncio.to_thread(activity.saw, request.app[STORE], request[USER], at)
    return web.json_response({})


async def queue_accept(request: web.Request):
    """`keys`: those that were on the screen. One that has just failed is still told."""
    body = await _body(request)
    keys = body.get("keys", "")
    if not isinstance(keys, list) or len(keys) > 100 or not all(isinstance(k, str) for k in keys):
        raise fail(400, "Petición no válida")
    await asyncio.to_thread(activity.accept, request.app[STORE], request.app[LIBRARY], request[USER], ORDER.index(request[LEVEL]), keys)
    return web.json_response({})


# --- Changing: leaves a request for the worker ------------------------------------------------------

async def decide(request: web.Request):
    body, ident = await _body(request, 8 * MIB), request.match_info["id"]
    action = body.get("action")
    if action not in ("candidate", "as_is", "complete", "join", "correct", "search", "discard") or type(body.get("version")) is not int \
            or any(type(body.get(k, False)) is not bool for k in ("keep_both", "skip")) \
            or action == "complete" and not isinstance(body.get("path"), str) \
            or body.get("replace") is not None and (not isinstance(body["replace"], str) or body.get("keep_both")) \
            or action == "join" and not isinstance(body.get("into"), str):
        raise fail(400, "Petición no válida")
    decision = {"action": action, "keep_both": body.get("keep_both", False)}
    if action in ("candidate", "as_is") and body.get("replace"):
        need(request, "manager")
        decision["replace"] = body["replace"]
    if action in ("complete", "join"):
        key = "path" if action == "complete" else "into"
        decision = {"action": action, key: body[key], "skip": body.get("skip", False)}
    if action == "correct":
        decision = {"action": action, **_wanted(body, songs.CORRECTABLE)}
        if picture := body.get("cover"):
            image = picture.get("image", "") if isinstance(picture, dict) else ""
            if not (image is None or re.fullmatch(r"[0-9a-f]{32}", str(image))):
                raise fail(400, "Petición no válida")
            decision["cover"] = {"image": image}
    if action in ("candidate", "search") and body.get("release"):
        try:
            decision["release"] = parse_release(str(body["release"]))
        except NotARelease as err:
            raise fail(400, str(err)) from err
    elif action == "candidate":
        raise fail(400, "Falta la edición")
    if action == "search" and decision.get("release"):
        await asyncio.to_thread(_usable, request.app[CHOSEN])
    if decision.get("replace"):
        await asyncio.to_thread(_replacing, request, ident, decision["replace"])
    try:
        done = await asyncio.to_thread(request.app[STORE].decide, ident, body["version"], decision,
                                       request[USER], request[USER_NAME], can(request, "manager"))
    except Refused as err:
        raise fail(403, str(err)) from err
    if not done:
        raise fail(409, "Otra persona se ha adelantado. Revisa cómo ha quedado")
    return web.json_response({})


def _replacing(request: web.Request, ident: str, path: str) -> None:
    item = request.app[STORE].get(ident) or {"data": {}}
    old = next((d for d in item["data"].get("duplicates", []) if d["path"] == path), {})
    _allowed(request, old.get("tracks") or 1, old.get("tracks") or 1)


async def undo(request: web.Request):
    body = await _body(request)
    item = await asyncio.to_thread(request.app[STORE].get, request.match_info["id"])
    if item and (item["data"].get("imported") or {}).get("replaces"):
        need(request, "manager")  # it also moves the album that was replaced
    if item and item["state"] == "done" and item["version"] == body.get("version"):
        gone = len((item["data"].get("imported") or {}).get("files", []))
        await asyncio.to_thread(_allowed, request, gone, gone)
    if type(body.get("version")) is not int or not item or item["version"] != body["version"] or not await asyncio.to_thread(
            request.app[STORE].request_undo, request.match_info["id"], body["version"],
            request[USER], request[USER_NAME]):
        raise fail(409, "Ya no se puede deshacer. Revisa cómo ha quedado")
    return web.json_response({})


async def refresh(request: web.Request):
    def ask():
        store = request.app[STORE]
        last = max((store.meta("index") or {}).get("at", 0), store.meta("asked_to_read", 0))  # one may take longer than the pause
        if not can(request, "manager") and (store.meta("indexing") or time.time() - last < READ_AGAIN):
            raise fail(429, "La biblioteca se está leyendo, o se ha leído hace muy poco. Espera unos minutos")
        store.set_meta("asked_to_read", time.time())
        store.set_meta("refresh", True)
    await asyncio.to_thread(ask)
    return web.json_response({})


# --- Editing what is in the library: also a request for the worker ---------------------------------------

def _wanted(body: dict, allowed: tuple) -> dict:
    """What to change in all the songs, and what in each one."""
    fields, each = body.get("fields", {}), body.get("each", {})
    if not isinstance(fields, dict) or not isinstance(each, dict) or len(each) > MAX_EDIT \
            or any(not isinstance(v, dict) for v in each.values()) \
            or any(k not in allowed for one in (fields, *each.values()) for k in one):
        raise fail(400, "Petición no válida")
    try:
        fields, each = songs.clean(fields), {k: songs.clean(v) for k, v in each.items() if v}
    except songs.Invalid as err:
        raise fail(400, str(err)) from err
    return {"fields": fields, "each": each}


def _picture_folders(data: Path, scope: dict) -> tuple[str, list[str], set]:
    """Where the picture of an album or an artist goes."""
    if "album" in scope:
        return "cover", index.cover_folders(data, scope["album"]), songs.COVER_NAMES
    folder = index.artist_folder(data, scope["artist"])
    return "artist_image", [folder] if folder else [], songs.ARTIST_NAMES


def _picture_state(library: Library, data: Path, scope: dict) -> dict:
    kind, folders, names = _picture_folders(data, scope)
    found = {f: songs.pictures(library, f, names) for f in folders}
    return {"kind": kind, "folders": {f: songs.folder_version(x) for f, x in found.items()},
            "has": any(found.values())}


async def editable(request: web.Request):
    """What the songs say now, with a version that tells whether they change meanwhile."""
    app, q = request.app, request.query
    need(request, "user")
    album, artist = _number(request, "album") if "album" in q else None, q.get("artist")
    idents = q.get("songs")
    if idents is not None and not re.fullmatch(r"\d{1,9}(,\d{1,9}){0,499}", idents) \
            or sum(x is not None for x in (album, artist, idents)) != 1:
        raise fail(400, "Petición no válida")

    def read():
        from . import web_repair
        data, library = app[STORE].data_dir, app[LIBRARY]
        found = index.songs_of(data, album=album, artist=artist, limit=MAX_EDIT + 1,
                               idents=[int(i) for i in idents.split(",")] if idents else None)
        if not found:
            raise fail(404, "Esas canciones ya no están en el índice")
        if len(found) > MAX_EDIT:
            raise fail(400, f"Son demasiadas canciones. Se pueden editar hasta {MAX_EDIT} de una vez")
        with app[STORE].change() as db:  # what is on the screen would be old by the time it is saved
            app[STORE].free({s["path"] for s in found}, db)
        library.require_readable()
        out, broken, left = [], [], [s["path"] for s in found if not s["editable"]]
        for s in found:
            if not s["editable"]:
                continue
            try:
                out.append({"id": s["id"], "video": s["video"], **songs.read(library, s["path"])})
            except (UnsupportedFile, UnsafePath, OSError):
                if s["video"]:
                    left.append(s["path"])
                    continue
                library.require_readable()  # it may be the library what has gone
                broken.append({"id": s["id"], **web_repair.broken(library, s["path"])})
        if not out and not broken:
            raise fail(409, "Ninguno de esos archivos se puede editar")
        scope = {"album": album} if album is not None else {"artist": artist} if artist is not None else None
        app[STORE].note_checked([(b["path"], at, {k: b[k] for k in ("cause", "kind")}) for b in broken
                                 if b["cause"] not in ("gone", "lyrics") and (at := problems.seen(library, b["path"]))])
        return {"songs": out, "left": left, "broken": broken, "picture": scope and _picture_state(library, data, scope)}
    try:
        return web.json_response(await asyncio.to_thread(read))
    except LibraryUnavailable as err:
        raise fail(503, f"No se puede editar: {err}") from err
    except Busy as err:
        raise busy(err) from err


async def artist_image(request: web.Request):
    def read() -> bytes | None:
        library = request.app[LIBRARY]
        try:
            library.require_readable()
            folder = index.artist_folder(request.app[STORE].data_dir, request.query.get("artist", ""))
            for name, size, _ in songs.pictures(library, folder, songs.ARTIST_NAMES) if folder else []:
                if size <= MAX_COVER:
                    with library.reading(f"{folder}/{name}") as path:
                        return path.read_bytes()
        except (LibraryUnavailable, UnsafePath, OSError):
            pass
        return None
    return _picture(await asyncio.to_thread(read), "Sin foto")


@contextmanager
def _new_image(app: web.Application):
    """A place for a picture. It is removed if something goes wrong, or later if no edit uses it."""
    folder = app[STORE].data_dir / "images"
    folder.mkdir(exist_ok=True)
    for old in folder.iterdir():
        if time.time() - old.stat().st_mtime > IMAGE_EXPIRY:
            shutil.rmtree(old, ignore_errors=True)
    if shutil.disk_usage(folder).free - images.MAX_BYTES < app[SETTINGS].reserved_space:
        raise fail(507, "No hay espacio suficiente en Home Assistant")
    ident = Store.new_id()
    here = folder / ident
    here.mkdir()
    try:
        yield ident, here
    except BaseException as err:
        shutil.rmtree(here, ignore_errors=True)
        if isinstance(err, UnsupportedFile):
            raise fail(400, str(err)) from err
        raise


async def _converted(here: Path) -> None:
    await asyncio.to_thread(images.convert, here / "original", here / "image.jpg", here / "small.jpg")
    (here / "original").unlink()


async def image_upload(request: web.Request):
    """Receive a picture and leave it converted. It is used when an edit asks for it."""
    size = 0
    with _new_image(request.app) as (ident, here):
        with open(here / "original", "wb") as f:
            async for data in request.content.iter_chunked(MIB):
                size += len(data)
                if size > images.MAX_BYTES:
                    raise fail(413, f"La imagen supera el máximo de {images.MAX_BYTES // MIB} MB")
                await asyncio.to_thread(f.write, data)
        await _converted(here)
    return web.json_response({"id": ident})


def _readable(library: Library, path: str) -> bool:
    try:
        return bool(songs.read(library, path))
    except (UnsupportedFile, UnsafePath, OSError):
        return False


async def edit_start(request: web.Request):
    body = await _body(request, 8 * MIB)
    wanted, listed, picture = _wanted(body, songs.EDITABLE), body.get("songs", []), body.get("picture")
    if not isinstance(listed, list) or any(
            not isinstance(s, dict) or not isinstance(s.get("path"), str) or not isinstance(s.get("version"), str)
            for s in listed):
        raise fail(400, "Petición no válida")
    paths = [s["path"] for s in listed]
    if len(set(paths)) != len(paths) or not set(wanted["each"]) <= set(paths):
        raise fail(400, "Petición no válida")
    if picture is not None:
        scope = picture.get("scope") if isinstance(picture, dict) else None
        if not isinstance(scope, dict) or not isinstance(picture.get("folders"), dict) \
                or not (list(scope) == ["album"] and type(scope["album"]) is int
                        or list(scope) == ["artist"] and isinstance(scope["artist"], str)) \
                or type(picture.get("embed", False)) is not bool \
                or not (picture.get("image") is None or re.fullmatch(r"[0-9a-f]{32}", str(picture["image"]))):
            raise fail(400, "Petición no válida")
    app = request.app
    total = len(paths) + len(picture["folders"] if picture else [])
    if not paths and not picture:
        raise fail(400, "No hay nada que cambiar")
    if total > MAX_EDIT + 20:
        raise fail(400, f"Son demasiadas canciones. Se pueden editar hasta {MAX_EDIT} de una vez")
    if total > CONFIRM_FILES and body.get("confirmed") != total:
        raise fail(409, "Hay que confirmarlo", confirm=total)

    def leave() -> str:
        store, data = app[STORE], app[STORE].data_dir
        if not (store.meta("library") or {}).get("ok"):
            raise fail(503, "La biblioteca no está disponible para escribir. No se ha cambiado nada")
        if index.unknown(data, paths):
            raise fail(409, "Alguna canción ya no está en la biblioteca. Vuelve a abrir el álbum")
        store.free({*paths, *(picture["folders"] if picture else [])})
        _allowed(request, total)
        ident, asked = store.new_id(), {**wanted, "songs": [{k: s[k] for k in ("path", "version")} for s in listed]}
        if picture:
            kind, folders, _ = _picture_folders(data, picture["scope"])
            if set(picture["folders"]) != set(folders):
                raise fail(409, "Las carpetas han cambiado. Vuelve a abrir el álbum")
            there = index.songs_of(data, album=picture["scope"]["album"]) if kind == "cover" else []
            # A video may say that it can be edited and not be possible: then the screen leaves it out.
            # Neither do those that cannot be read keep the others from having it.
            missing = [s["path"] for s in there if s["editable"] and not s["video"] and s["path"] not in paths]
            if any(_readable(app[LIBRARY], p) for p in missing) or kind == "cover" and set(paths) - {s["path"] for s in there}:
                raise fail(409, "Las canciones del álbum han cambiado. Vuelve a abrirlo")
            asked[kind] = {"image": bool(picture.get("image")), "folders": picture["folders"],
                           # Without a folder of its own the cover can only be inside the songs.
                           "embed": picture.get("embed", False) or not folders}
            if picture.get("image"):
                source, target = data / "images" / picture["image"], store.edit_folder(ident)
                if not (source / "small.jpg").is_file():
                    raise fail(409, "La imagen ha caducado. Vuelve a elegirla")
                target.mkdir(parents=True)
                for name in ("image.jpg", "small.jpg"):
                    shutil.copyfile(source / name, target / name)
        store.create_edit(ident, request[USER], request[USER_NAME],
                          index.title_of(data, paths, (picture or {}).get("scope")), asked, wanted={*paths, *(picture["folders"] if picture else [])})
        return ident
    try:
        return web.json_response({"id": await asyncio.to_thread(leave)})
    except Busy as err:
        raise busy(err) from err


async def one_edit(request: web.Request):
    app = request.app
    found = await asyncio.to_thread(app[STORE].get_edit, request.match_info["id"])
    if found is None:
        raise fail(404, "Ese cambio no existe")
    out = {k: found[k] for k in ("id", "created", "updated", "state", "reason", "message", "user_name", "title", "size")}
    out["details"] = found["record"].get("details", [])
    out["files"] = len(found["record"].get("ops", []))
    out["group"] = found["request"].get("group")
    out["kind"], out["trash"] = found["request"].get("kind", "edit"), bool(found["record"].get("trash"))
    # What is in the trash can come back until somebody empties it.
    out["until"] = found["updated"] + app[SETTINGS].undo_days * 86400 if found["state"] == "done" and not out["trash"] else None
    return web.json_response(out)


def _touched(edit: dict) -> int:
    record = edit["record"]
    return len(record.get("ops", [])) or sum(d.get("files", 0) for d in record.get("details", []))


async def edit_undo(request: web.Request):
    found = await asyncio.to_thread(request.app[STORE].get_edit, request.match_info["id"])
    if found and found["request"].get("kind") == "restore":
        raise fail(409, "Es parte de una restauración: se deshace entera")
    if found and found["request"].get("group") and found["request"].get("action") != "retire":  # the originals may come back alone
        raise fail(409, "Es parte de un cambio más grande: se deshace entero")
    if found and found["request"].get("kind", "edit") != "edit" and found["request"].get("action") != "suffix":
        need(request, "manager")
    try:
        if found and found["state"] == "done":
            await asyncio.to_thread(request.app[STORE].free, request.app[STORE].touched(found))
            await asyncio.to_thread(_allowed, request, _touched(found))
        done = await asyncio.to_thread(request.app[STORE].request_edit_undo, request.match_info["id"], request[USER], request[USER_NAME], request.query.get("anyway") == "1")
    except Busy as err:
        raise busy(err) from err
    if not done:
        raise fail(409, "Ya no se puede deshacer. Revisa cómo ha quedado")
    return web.json_response({})


# --- People ------------------------------------------------------------------------------------------------

async def people(request: web.Request):
    need(request, "admin")
    return web.json_response(await asyncio.to_thread(request.app[STORE].people))


async def set_level(request: web.Request):
    need(request, "admin")
    body = await _body(request)
    person, level, before = body.get("person"), body.get("level"), body.get("before")
    if not isinstance(person, str) or level not in LEVELS or before not in (None, *LEVELS):
        raise fail(400, "Petición no válida")
    if not await asyncio.to_thread(request.app[STORE].set_level, person, level, before, request[USER], request[USER_NAME]):
        raise fail(409, "Otra persona lo ha cambiado. Revisa cómo ha quedado")
    return web.json_response({})


# --- Services: only an administrator of Home Assistant -----------------------------------------------------

async def services(request: web.Request):
    need(request, "admin")
    shown = await asyncio.to_thread(request.app[CHOSEN].shown)
    return web.json_response({**shown, "library": str(request.app[SETTINGS].library_path)})


def _noted(request: web.Request, what: str) -> None:
    request.app[STORE].log(request[USER], request[USER_NAME], "settings", what)


async def services_save(request: web.Request):
    need(request, "admin")
    body = await _body(request)

    def save():
        for change in request.app[CHOSEN].choose(body):
            _noted(request, change)
    try:
        await asyncio.to_thread(save)
    except Invalid as err:
        raise fail(400, str(err)) from err
    return web.json_response({})


async def service_key(request: web.Request):
    """The key only comes in: no answer has it."""
    need(request, "admin")
    body = await _body(request)
    ident, key = body.get("service"), body.get("key")
    if ident not in SERVICES if isinstance(ident, str) else True:
        raise fail(400, "Petición no válida")
    if key is not None and not isinstance(key, str):
        raise fail(400, "Petición no válida")

    def save():
        request.app[CHOSEN].set_key(ident, key.strip() if key is not None else None)
        _noted(request, f"{SERVICES[ident].name}: clave {'guardada' if key is not None else 'eliminada'}")
    try:
        await asyncio.to_thread(save)
    except Invalid as err:
        raise fail(400, str(err)) from err
    return web.json_response({})


async def service_accept(request: web.Request):
    """Who uses the key of a service accepts its conditions. It is written down who and when."""
    need(request, "admin")
    body = await _body(request)
    ident, read = body.get("service"), body.get("read")
    if not isinstance(ident, str) or not isinstance(read, str):
        raise fail(400, "Petición no válida")

    def save():
        request.app[CHOSEN].accept(ident, read)
        _noted(request, f"{SERVICES[ident].name}: condiciones aceptadas, revisadas el {'-'.join(reversed(read.split('-')))}")
    try:
        await asyncio.to_thread(save)
    except Invalid as err:
        raise fail(409, str(err)) from err
    return web.json_response({})


async def used_space(request: web.Request):
    need(request, "manager")
    return web.json_response(await asyncio.to_thread(space.used, request.app[STORE], request.app[SETTINGS].reserved_space))


async def service_check(request: web.Request):
    need(request, "admin")
    ident = (await _body(request)).get("service")
    if not isinstance(ident, str) or ident not in SERVICES:
        raise fail(400, "Petición no válida")
    key = await asyncio.to_thread(request.app[CHOSEN].key, ident)
    if SERVICES[ident].needs_key and not key:
        raise fail(409, "Falta la clave")
    chosen = request.app[CHOSEN]
    if not chosen.accepted(ident) and ident not in chosen.order(SERVICES[ident].kind):
        raise fail(409, "Antes de usarlo hay que aceptar sus condiciones")
    try:
        await asyncio.to_thread(online.check, ident, key)
    except pace.Wait as err:
        return web.json_response({"ok": False, "why": f"Responde, pero pide esperar {err.seconds} segundos"})
    except online.BadKey:
        return web.json_response({"ok": False, "why": "No acepta la clave"})
    except ServiceUnavailable as err:
        log.warning("%s no responde: %s", SERVICES[ident].name, err)
        return web.json_response({"ok": False, "why": "No responde"})
    return web.json_response({"ok": True})


async def in_use(request: web.Request):
    """Say what this person has open and learn who else has it. It is a warning, not a lock."""
    body, now, using = await _body(request), time.monotonic(), request.app[IN_USE]
    what = body.get("what")
    if not isinstance(what, str) or not 0 < len(what) <= 1000:
        raise fail(400, "Petición no válida")
    for key, (_, at) in list(using.items()):
        if now - at > IN_USE_EXPIRY:
            del using[key]
    if body.get("leave"):
        using.pop((what, request[USER]), None)
    elif len(using) < 1000:
        using[what, request[USER]] = (request[USER_NAME], now)
    return web.json_response({"others": [name for (w, user), (name, _) in using.items() if w == what and user != request[USER]]})


# --- Folders and trash ------------------------------------------------------------------------------------

async def _reading(call, *args):
    """Something that looks at the library now, and may find it unmounted or with something odd."""
    try:
        return await asyncio.to_thread(call, *args)
    except songs.Invalid as err:
        raise fail(400, str(err)) from err
    except Busy as err:
        raise busy(err) from err
    except LibraryUnavailable as err:
        raise fail(503, f"La biblioteca no está disponible: {err}") from err
    except OSError as err:
        log.warning("no se pudo leer la carpeta: %s", err)
        raise fail(503, "No se puede leer esa carpeta ahora") from err


def _look(app: web.Application, action: str, path: str, to: str | None) -> dict:
    app[LIBRARY].require_readable()
    seen = folders.look(app[LIBRARY], app[STORE].data_dir, action, path, to)
    if seen["files"] > MAX_EDIT:
        raise songs.Invalid(f"Esa carpeta tiene {seen['files']} archivos. Se pueden mover hasta {MAX_EDIT} de una vez: hazlo por partes")
    return seen


async def folder_list(request: web.Request):
    need(request, "manager")

    def read():
        request.app[LIBRARY].require_readable()
        return folders.listing(request.app[LIBRARY], request.query.get("path", ""))
    return web.json_response(await _reading(read))


async def folder_look(request: web.Request):
    need(request, "manager")
    q = request.query
    if q.get("action") not in ("create", "move", "delete"):
        raise fail(400, "Petición no válida")
    return web.json_response(await _reading(_look, request.app, q["action"], q.get("path", ""), q.get("to")))


def _writable(store: Store) -> None:
    if not (store.meta("library") or {}).get("ok"):
        raise fail(503, "La biblioteca no está disponible para escribir. No se ha cambiado nada")


def _allowed(request: web.Request, files: int, gone: int = 0) -> None:
    """Before leaving a change for the worker: neither too many at once, nor too many in a short time."""
    store = request.app[STORE]
    if store.pending_edits(request[USER]) >= QUEUED_PER_PERSON:
        raise fail(429, "Tienes muchos cambios sin terminar. Espera a que acaben")
    if shutil.disk_usage(store.data_dir).free < request.app[SETTINGS].reserved_space:
        raise fail(507, "No hay espacio suficiente en Home Assistant")
    # Who can release the brake would only be stopped by the screen that asks twice.
    if not can(request, "admin") and not store.spend(request[USER], request[USER_NAME], files, gone):
        raise fail(429, BRAKED)


BRAKED = ("Se han pedido muchos cambios en poco tiempo y se han detenido por seguridad. "
          "Un administrador de Home Assistant tiene que revisarlo en «Configuración»")


async def brake_release(request: web.Request):
    need(request, "admin")
    body = await _body(request)
    if not isinstance(body.get("person"), str) or type(body.get("drop")) is not bool:
        raise fail(400, "Petición no válida")
    await asyncio.to_thread(request.app[STORE].release, body["person"], body["drop"], request[USER], request[USER_NAME])
    return web.json_response({})


async def folder_change(request: web.Request):
    need(request, "manager")
    body, app = await _body(request), request.app
    action, path, to = body.get("action"), body.get("path"), body.get("to")
    if action not in ("create", "move", "delete") or not isinstance(path, str) or not isinstance(body.get("version"), str) \
            or not isinstance(to, str) and (to is not None or action == "move"):
        raise fail(400, "Petición no válida")

    def leave() -> str:
        store = app[STORE]
        _writable(store)
        seen = _look(app, action, path, to)
        if seen["version"] != body["version"]:
            raise fail(409, "La carpeta ha cambiado. Vuelve a mirar qué hay dentro")
        if seen["files"] > CONFIRM_FILES and body.get("confirmed") != seen["files"]:
            raise fail(409, "Hay que confirmarlo", confirm=seen["files"])
        store.free({path, *([to] if to else [])})
        _allowed(request, seen["files"], seen["files"] if action == "delete" else 0)
        ident = store.new_id()
        store.create_edit(ident, request[USER], request[USER_NAME], path,
                          {"kind": "folder", "action": action, "path": path, "to": to, "version": seen["version"]},
                          wanted={path, *([to] if to else [])})
        return ident
    return web.json_response({"id": await _reading(leave)})


def _aged(one: dict) -> dict:
    return {**one, "recent": time.time() - (one["at"] or time.time()) < TRASH_DAYS * 86400}


async def trash_list(request: web.Request):
    def read():
        request.app[LIBRARY].require_readable()
        return [_aged(t) for t in folders.trash(request.app[LIBRARY], request.app[STORE])]
    need(request, "manager")
    return web.json_response(await _reading(read))


async def trash_empty(request: web.Request):
    """The only thing that deletes for good. Says how many files, so that it is what was on the screen."""
    need(request, "manager")
    body, app = await _body(request), request.app
    entries, files = body.get("entries"), body.get("files")
    if not isinstance(entries, list) or not entries or not all(isinstance(e, str) for e in entries) or type(files) is not int:
        raise fail(400, "Petición no válida")

    def leave() -> str:
        store = app[STORE]
        _writable(store)
        app[LIBRARY].require_readable()
        there = {t["entry"]: _aged(t) for t in folders.trash(app[LIBRARY], store)}
        if not set(entries) <= set(there) or sum(there[e]["files"] for e in set(entries)) != files:
            raise fail(409, "La papelera ha cambiado. Vuelve a mirar qué hay dentro")
        if not can(request, "admin") and any(there[e]["recent"] for e in entries):
            raise fail(403, f"Lo que lleva menos de {TRASH_DAYS} días en la papelera solo lo puede borrar un administrador de Home Assistant")
        _allowed(request, files, files)
        ident, chosen = store.new_id(), sorted(set(entries))
        title = there[chosen[0]]["title"] if len(chosen) == 1 else f"{len(chosen)} elementos de la papelera"
        store.create_edit(ident, request[USER], request[USER_NAME], title,
                          {"kind": "folder", "action": "purge", "path": folders.TRASH, "entries": chosen, "files": files})
        return ident
    return web.json_response({"id": await _reading(leave)})


# --- Covers, lyrics and releases from the Internet -------------------------------------------------------

async def _asking(call, *args):
    try:
        return await asyncio.to_thread(call, *args)
    except pace.Wait as err:
        raise fail(429, "El servicio pide ir más despacio. Hay que esperar un poco", wait=err.seconds) from err
    except ServiceUnavailable as err:
        log.warning("un servicio no responde: %s", err)
        raise fail(502, "El servicio no responde. Prueba más tarde") from err


def _one_of(request: web.Request, *names: str) -> str:
    found = [n for n in names if n in request.query]
    if len(found) != 1 or not re.fullmatch(r"\d{1,9}|[0-9a-f]{32}", request.query[found[0]]):
        raise fail(400, "Petición no válida")
    return found[0]


async def cover_search(request: web.Request):
    """Pictures of the edition of an album, in the library or waiting."""
    need(request, "user")
    which, store = _one_of(request, "album", "import"), request.app[STORE]

    def editions() -> list[tuple]:
        if which == "album":
            return [index.release_of(store.data_dir, _number(request, "album"))]
        item = store.get(request.query["import"])
        if item is None or "tracks" not in item["data"]:
            raise fail(404, "Ese álbum ya no está en espera")
        tracks = [next(filter(None, c["tracks"]), {}) for c in item["data"].get("candidates", [])[:1]] + item["data"]["tracks"][:1]
        return [(t.get("mb_albumid"), t.get("mb_releasegroupid")) for t in tracks]
    release, group = next((e for e in await asyncio.to_thread(editions) if e[0]), (None, None))
    if not release:
        return web.json_response({"known": False, "covers": [], "down": []})
    found, down = await _asking(online.covers, request.app[CHOSEN], release, group)
    if down and not found:
        raise fail(502, "No responde: " + "; ".join(down))
    return web.json_response({"known": True, "covers": found, "down": down})


async def _online_picture(request: web.Request, ref: str, size: int) -> bytes | None:
    chosen, service = request.app[CHOSEN], "fanarttv" if ref.startswith("fanarttv/") else "coverartarchive"
    if service not in await asyncio.to_thread(chosen.order, "covers"):
        raise fail(409, "Ese servicio está desactivado")
    return await _asking(online.picture, ref, size, await asyncio.to_thread(chosen.key, service))


async def cover_picture(request: web.Request):
    need(request, "user")
    ref = request.query.get("ref", "")
    if not online.REF.fullmatch(ref):
        raise fail(400, "Petición no válida")
    return _picture(await _online_picture(request, ref, 250), "Sin imagen")


async def cover_take(request: web.Request):
    """Bring the chosen picture, as if it had been uploaded."""
    ref = (await _body(request)).get("ref")
    if not isinstance(ref, str) or not online.REF.fullmatch(ref):
        raise fail(400, "Petición no válida")
    data = await _online_picture(request, ref, 1200)
    if not data:
        raise fail(404, "Esa imagen ya no está")
    with _new_image(request.app) as (ident, here):
        await asyncio.to_thread((here / "original").write_bytes, data)
        await _converted(here)
    return web.json_response({"id": ident})


async def lyrics_search(request: web.Request):
    need(request, "user")
    which, store = _one_of(request, "song", "import"), request.app[STORE]

    def song() -> dict | None:
        if which == "song":
            return index.song(store.data_dir, _number(request, "song"))
        item = store.get(request.query["import"])
        return next((t for t in item["data"].get("tracks", []) if t["stored"] == request.query.get("file")), None) if item else None
    one = await asyncio.to_thread(song)
    if not one:
        raise fail(404, "Esa canción ya no está")
    found = await _asking(online.lyrics, request.app[CHOSEN], one["title"], one["artist"], one["album"], one["length"])
    return web.json_response(found or {"text": None, "synced": False, "instrumental": False})


def _usable(chosen: Services) -> None:
    if not chosen.order("metadata"):
        raise fail(409, "No hay ningún servicio de información activado. Un administrador de Home Assistant puede hacerlo en «Configuración»")


async def lookup_start(request: web.Request):
    """Leave the question for the worker, which asks at the pace of the services."""
    body, app = await _body(request), request.app
    if type(body.get("album")) is not int:
        raise fail(400, "Petición no válida")
    asked = {"album": body["album"]}
    if body.get("release"):
        try:
            asked["release"] = parse_release(str(body["release"]))
        except NotARelease as err:
            raise fail(400, str(err)) from err

    def leave() -> str:
        data, library = app[STORE].data_dir, app[LIBRARY]
        _usable(app[CHOSEN])
        if app[STORE].queued_lookups(request[USER]) >= QUEUED_PER_PERSON:
            raise fail(429, "Tienes muchas búsquedas sin terminar. Prueba dentro de un rato")
        # Only the songs: no service knows how the videos of an album are.
        found = [s for s in index.songs_of(data, album=asked["album"], limit=MAX_EDIT + 1) if s["editable"] and not s["video"]]
        if not found or len(found) > MAX_EDIT:
            raise fail(404, "Ese álbum ya no está en el índice" if not found else "Ese álbum tiene demasiadas canciones")
        library.require_readable()
        asked["songs"], asked["unread"] = [], []
        for s in found:
            try:
                asked["songs"].append(songs.read(library, s["path"]))
            except (UnsupportedFile, UnsafePath, FileNotFoundError, PermissionError):
                asked["unread"].append(s["path"])
        if not asked["songs"]:
            raise fail(409, "No se puede leer ninguna de sus canciones. Mira qué les pasa en «Archivos con problemas»")
        return app[STORE].create_lookup(asked, request[USER])
    return web.json_response({"id": await _reading(leave)})


async def one_lookup(request: web.Request):
    need(request, "user")
    found = await asyncio.to_thread(request.app[STORE].get_lookup, request.match_info["id"])
    if found is None:
        raise fail(404, "Esa búsqueda ha caducado. Repítela")
    kept = ("title", "artist", "albumartist", "album", "year", "track", "disc", "comp")
    names = {k: found["request"].get(k) for k in ("album", "release")}
    return web.json_response({"state": found["state"], **names, "candidates": found["result"] or [], "unread": found["request"].get("unread", []), "songs": [
        {"path": s["path"], "fields": {k: s["fields"][k] for k in kept}} for s in found["request"]["songs"]]})


async def lookup_accept(request: web.Request):
    """Turn what a person has accepted into an edit. The values are the ones the worker found."""
    body, app = await _body(request, 8 * MIB), request.app
    accept = body.get("accept")
    if not isinstance(accept, dict) or not isinstance(body.get("release"), str) or type(body.get("link")) is not bool or any(
            not isinstance(v, list) or any(n not in songs.ACCEPTABLE for n in v if isinstance(n, str)) or not all(isinstance(n, str) for n in v)
            for v in accept.values()):
        raise fail(400, "Petición no válida")

    def leave() -> str:
        store = app[STORE]
        _writable(store)
        found = store.get_lookup(request.match_info["id"])
        chosen = found and next((c for c in found["result"] or [] if c["release"] == body["release"]), None)
        if not chosen:
            raise fail(404, "Esa búsqueda ha caducado. Repítela")
        there, tags = found["request"]["songs"], {}
        if not set(accept) <= {s["path"] for s in there}:
            raise fail(400, "Petición no válida")
        for s, track in zip(there, chosen["tracks"], strict=True):
            if track and (new := songs.accepted(track, accept.get(s["path"], []), body["link"])):
                tags[s["path"]] = new
        if not tags:
            raise fail(400, "No has elegido ningún cambio")
        if len(tags) > CONFIRM_FILES and body.get("confirmed") != len(tags):
            raise fail(409, "Hay que confirmarlo", confirm=len(tags))
        if index.unknown(store.data_dir, list(tags)):
            raise fail(409, "Alguna canción ya no está en la biblioteca. Vuelve a abrir el álbum")
        store.free(set(tags))
        _allowed(request, len(tags))
        ident = store.new_id()
        store.create_edit(ident, request[USER], request[USER_NAME], index.title_of(store.data_dir, list(tags), {"album": 0}),
                          {"songs": [{k: s[k] for k in ("path", "version")} for s in there if s["path"] in tags], "release": tags}, wanted=set(tags))
        return ident
    try:
        return web.json_response({"id": await asyncio.to_thread(leave)})
    except Busy as err:
        raise busy(err) from err


# --- Uploads ------------------------------------------------------------------------------------------

def _expire(app: web.Application) -> None:
    for ident, u in list(app[UPLOADS].items()):
        if not u["busy"] and time.monotonic() - u["touched"] > UPLOAD_EXPIRY:
            del app[UPLOADS][ident]
            app[STORE].cancel(ident)


def promised(app: web.Application) -> int:
    """What is still to come of everything that has been accepted."""
    store = app[STORE]
    return sum(f["size"] - f["received"] for u in list(app[UPLOADS].values()) for f in list(u["files"])) + store.receiving_repairs()


async def upload_start(request: web.Request):
    app = request.app
    _expire(app)
    # Without waiting for anything between looking and taking the place.
    if sum(u["user"] == request[USER] for u in app[UPLOADS].values()) >= UPLOADS_PER_PERSON:
        raise fail(429, "Ya tienes varias subidas en curso")
    place = object()
    app[UPLOADS][place] = {"user": request[USER], "files": [], "busy": True, "touched": time.monotonic()}
    try:
        if await asyncio.to_thread(app[STORE].count, ("queued", "waiting", "ready", "joining"), request[USER]) >= WAITING_PER_PERSON:
            raise fail(429, "Tienes muchos álbumes en espera. Decide antes qué hacer con ellos")
        if await asyncio.to_thread(app[STORE].waiting_size, request[USER]) >= SIZE_PER_PERSON * app[SETTINGS].max_upload:
            raise fail(429, "Lo que tienes en espera ocupa demasiado. Decide antes qué hacer con ello")
        ident = await asyncio.to_thread(app[STORE].create_import, request[USER], request[USER_NAME])
    finally:
        del app[UPLOADS][place]
    (app[STORE].staging(ident) / "up").mkdir(parents=True)
    app[UPLOADS][ident] = {"user": request[USER], "files": [], "busy": False, "touched": time.monotonic()}
    return web.json_response({"id": ident})


def _own(request: web.Request, ident: str | None = None) -> dict:
    upload = request.app[UPLOADS].get(ident or request.match_info["id"])
    if upload is None or upload["user"] != request[USER]:
        raise fail(404, "Subida desconocida")
    if upload["busy"]:
        raise fail(409, "Esa subida está recibiendo otra parte")
    return upload


async def upload_file(request: web.Request):
    upload, settings = _own(request), request.app[SETTINGS]
    body = await _body(request)
    name, size = body.get("name"), body.get("size")
    if type(size) is not int or size < 0 or not isinstance(name, str) or not name.strip() or len(name) > 1000:
        raise fail(400, "Petición no válida")
    name = name.replace("\\", "/").replace("\0", "")
    if is_junk(name):
        return web.json_response({"skip": True})
    others = await asyncio.to_thread(promised, request.app)  # from here on nothing waits, so that two at once do not pass
    if request.app[UPLOADS].get(request.match_info["id"]) is not upload:
        raise fail(404, "Subida desconocida")
    if len(upload["files"]) >= settings.max_files:
        raise fail(413, f"Demasiados archivos (máximo {settings.max_files})")
    if sum(f["size"] for f in upload["files"]) + size > settings.max_upload:
        raise fail(413, f"La subida supera el máximo de {settings.max_upload // MIB} MB")
    folder = request.app[STORE].staging(request.match_info["id"]) / "up"
    if shutil.disk_usage(folder).free - others - size < settings.reserved_space:
        raise fail(507, "No hay espacio suficiente en Home Assistant")
    number = len(upload["files"])
    stored = f"{number:04d}"
    (folder / stored).touch(exist_ok=False)
    upload["files"].append({"stored": stored, "name": name, "size": size, "received": 0})
    upload["touched"] = time.monotonic()
    return web.json_response({"file": number})


async def upload_part(request: web.Request):
    """Append one part. A part that fails leaves the file as it was, so it can be retried."""
    upload, number = _own(request), int(request.match_info["file"])
    if number >= len(upload["files"]):
        raise fail(404, "Archivo desconocido")
    entry = upload["files"][number]
    if request.query.get("offset") != str(entry["received"]):
        raise fail(409, "Posición inesperada", received=entry["received"])
    path = request.app[STORE].staging(request.match_info["id"]) / "up" / entry["stored"]
    upload["busy"], received, done = True, entry["received"], False
    try:
        with open(path, "r+b") as f:
            f.seek(received)
            async for data in request.content.iter_chunked(MIB):
                received += len(data)
                if received > entry["size"]:
                    raise fail(413, "Ha llegado más de lo anunciado")
                await asyncio.to_thread(f.write, data)
        done = True
    finally:
        upload["busy"] = False
        upload["touched"] = time.monotonic()
        if not done:
            os.truncate(path, entry["received"])
    entry["received"] = received
    return web.json_response({"received": received})


async def upload_finish(request: web.Request):
    upload, ident = _own(request), request.match_info["id"]
    extract = (await _body(request)).get("extract", False) if request.body_exists else False
    if type(extract) is not bool or request.app[UPLOADS].get(ident) is not upload:
        raise fail(400, "Petición no válida")
    if not upload["files"]:
        raise fail(400, "No has subido ningún archivo")
    if any(f["received"] != f["size"] for f in upload["files"]):
        raise fail(409, "La subida está incompleta")
    del request.app[UPLOADS][ident]
    files = [{k: f[k] for k in ("stored", "name", "size")} for f in upload["files"]]
    await asyncio.to_thread(request.app[STORE].submit, ident, files, extract)
    return web.json_response({"id": ident})


async def upload_cancel(request: web.Request):
    _own(request)
    del request.app[UPLOADS][request.match_info["id"]]
    await asyncio.to_thread(request.app[STORE].cancel, request.match_info["id"])
    return web.json_response({})


async def _threads(app: web.Application) -> None:
    """A slow network folder keeps some busy, and the door needs one in every request."""
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(32))


def create_app(data_dir: Path, settings: Settings, *, library: Library | None = None,
               trusted_proxy: str = INGRESS_PROXY) -> web.Application:
    app = web.Application(middlewares=[gate])
    app[PROXY], app[SETTINGS], app[STORE] = trusted_proxy, settings, Store(data_dir)
    app[LIBRARY] = library or Library(settings.library_path)
    app[UPLOADS], app[IN_USE], app[MA], app[PACKED] = {}, {}, {}, {}
    app[SUPERVISOR] = Supervisor(trusted_proxy == INGRESS_PROXY)
    if not app[SUPERVISOR].trusted:
        app.cleanup_ctx.append(app[SUPERVISOR].watch)
    app[DOWNLOADS] = {"now": [], "threads": ThreadPoolExecutor(3)}
    app[PICTURES] = ThreadPoolExecutor(3)
    app[VAULT] = Library(settings.backup_path, app[LIBRARY].require_mount, "la carpeta de las copias") if settings.backup_path else None
    app[CHOSEN] = Services(data_dir, app[STORE])
    pace.setup(data_dir)
    app[STORE].forget_receiving()
    app.on_response_prepare.append(_headers)
    app.on_startup.append(_threads)
    key = r"{id:[0-9a-f]{32}}"
    from . import share, web_convert, web_copies, web_genres, web_repair
    app.add_routes(share.routes(app))
    app.add_routes(web_genres.routes(key))
    app.add_routes(web_copies.routes(key))
    app.add_routes(web_convert.routes(app, key))
    app.add_routes(web_repair.routes(app, key))
    app.add_routes([
        web.get("/", page),
        web.get("/api/status", status),
        web.get("/api/albums", albums),
        web.get("/api/artists", artists),
        web.get("/api/facets", facets),
        web.get("/license", license_text),
        web.get("/source", source),
        web.get(r"/api/albums/{id:\d{1,9}}", album),
        web.get(r"/api/albums/{id:\d{1,9}}/cover", cover),
        web.get("/api/imports", imports),
        web.get(f"/api/imports/{key}", one_import),
        web.get(f"/api/imports/{key}/cover", waiting_cover),
        web.get(f"/api/imports/{key}/lyrics", waiting_lyrics),
        web.get("/api/history", history),
        web.get("/api/queue", queue),
        web.post("/api/queue/seen", queue_seen),
        web.post("/api/queue/accept", queue_accept),
        web.get("/api/services", services),
        web.post("/api/services", services_save),
        web.post("/api/services/key", service_key),
        web.post("/api/services/check", service_check),
        web.post("/api/services/accept", service_accept),
        web.get("/api/space", used_space),
        web.get("/api/editable", editable),
        web.get("/api/artist-image", artist_image),
        web.get(f"/api/edits/{key}", one_edit),
        web.get("/api/folders", folder_list),
        web.get("/api/folders/look", folder_look),
        web.get("/api/trash", trash_list),
        web.get("/api/covers", cover_search),
        web.get("/api/covers/picture", cover_picture),
        web.get("/api/lyrics", lyrics_search),
        web.get(f"/api/lookups/{key}", one_lookup),
        web.get("/api/people", people),
        web.post("/api/people", set_level),
        web.post("/api/in-use", in_use),
        web.post("/api/brakes", brake_release),
        web.post("/api/folders", folder_change),
        web.post("/api/trash/empty", trash_empty),
        web.post("/api/covers/take", cover_take),
        web.post("/api/lookups", lookup_start),
        web.post(f"/api/lookups/{key}/accept", lookup_accept),
        web.post("/api/images", image_upload),
        web.post("/api/edits", edit_start),
        web.post(f"/api/edits/{key}/undo", edit_undo),
        web.post(f"/api/imports/{key}/decide", decide),
        web.post(f"/api/imports/{key}/undo", undo),
        web.post("/api/index/refresh", refresh),
        web.post("/api/uploads", upload_start),
        web.post(f"/api/uploads/{key}/files", upload_file),
        web.post(rf"/api/uploads/{key}/files/{{file:\d{{1,4}}}}", upload_part),
        web.post(f"/api/uploads/{key}/finish", upload_finish),
        web.post(f"/api/uploads/{key}/cancel", upload_cancel),
        web.static("/static", STATIC),
    ])
    return app
