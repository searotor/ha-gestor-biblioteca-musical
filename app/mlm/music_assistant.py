"""Tell Music Assistant that something has changed, so that it does not wait for its own schedule.

Optional: without a key nothing is asked. It never holds up a change, which is already saved:
if Music Assistant does not answer, it is tried again later.
"""

import asyncio
import json
import logging
import re
import time
from functools import partial

import aiohttp

from . import index
from .names import similar
from .playlists import Failed, Playlists
from .store import Store

log = logging.getLogger("mlm.ma")
# What changes files that Music Assistant reads.
ACTIONS = {"imported", "completed", "undone", "edited", "edit_undone", "folder_moved", "video_renamed", "converted", "conversion_undone", "genre_changed", "genre_undone", "trashed", "song_repaired", "song_replaced", "song_trashed", "restored", "restore_undone"}
PICTURES = {"cover", "artist_image"}
FORBIDDEN = 22  # its code for "you do not have permission"
CALM, RETRY, MAX_RETRY = 5, 30, 1800
SYNC_TIME = 1800
MAX_ANSWER = 32 * 1024 ** 2
MAX_REFRESHED = 100
LOOK, LOOK_SOON = 900, 60  # how often the genres are looked at, and while there is something to say or it has just been told
PASS_ON = "propagate_track_genres"


def searches(title: str) -> list[str]:
    """What to look for. It keeps "(Deluxe Edition)" apart from the name, and takes what goes before " - " for the artist."""
    pieces = [p.strip() for p in re.split(r"\([^()]*\)|\[[^\[\]]*\]", title) if p.strip()] or [title]
    longest = max(pieces, key=len)
    return [t for t in dict.fromkeys([longest.replace(" - ", " "), *[p.strip() for p in longest.split(" - ")]]) if t]


def titled(found: dict, title: str) -> bool:
    return similar(title) in (similar(found["name"]), similar(f"{found['name']} {found.get('version') or ''}"))


def _plain(name: str) -> str:
    """Its "Música electrónica" is what others call "Electrónica"."""
    return similar(re.sub(r"^m[uú]sica\s+(?=\S)", "", name.strip(), flags=re.I))


class MusicAssistant:
    def __init__(self, store: Store, url: str, token: str):
        self.store, self.url, self.token = store, url.rstrip("/"), token
        self.lists = Playlists(self)
        self.session: aiohttp.ClientSession | None = None

    async def ask(self, command: str, timeout: float = 120, language: str | None = None, **args):
        try:
            async with self.session.post(
                    f"{self.url}/api", json={"message_id": "1", "command": command, "args": args}, allow_redirects=False,
                    headers={"Authorization": f"Bearer {self.token}", **({"Accept-Language": language} if language else {})}, timeout=aiohttp.ClientTimeout(total=timeout)) as r:
                if r.status == 401:
                    raise Failed("Music Assistant no acepta la clave. Puede haber caducado")
                raw = bytearray()
                async for part in r.content.iter_chunked(65536):
                    raw += part
                    if len(raw) > MAX_ANSWER:
                        raise Failed("Music Assistant ha dado una respuesta inesperada")
                try:
                    answer = json.loads(raw or b"null")
                except (ValueError, RecursionError):
                    raise Failed("Music Assistant ha dado una respuesta inesperada") from None
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            raise Failed("Music Assistant no responde") from err
        if isinstance(answer, dict) and answer.get("error_code"):
            if answer["error_code"] == FORBIDDEN:
                raise Failed("La clave de Music Assistant no permite sincronizar. Tiene que ser de un administrador de Music Assistant")
            raise Failed("Music Assistant no ha podido hacerlo")
        if r.status != 200:
            raise Failed("Music Assistant ha dado una respuesta inesperada")
        return answer

    # --- What has changed since the last time

    def pending(self) -> tuple[int, list[dict]]:
        """Up to where the history has been read, and what is new in it. The first time there is nothing to tell."""
        last, seen = self.store.last_history(), self.store.meta("ma_seen")
        if seen is None:
            self.store.set_meta("ma_seen", last)
            return last, []
        rows = [h for h in self.store.history_since(seen) if h["action"] in ACTIONS]
        return last, rows

    def pictures(self, rows: list[dict]) -> tuple[list[tuple[str, str]], list[str]]:
        """Albums (artist, title) and artists whose picture has changed: a sync does not notice those."""
        albums, artists = {}, {}
        for row in rows:
            what, _, ident = (row["ref"] or "").rpartition("/")
            edits = self.store.job_edits(ident) if what == "restauracion" else [e for e in [self.store.get_edit(ident)] if e]
            for one in [d for e in edits for d in e["record"].get("details", [])]:
                if changed := PICTURES & set(one.get("fields", {})):
                    for a in index.albums_near(self.store.data_dir, one["path"]):
                        albums[a["albumartist"], a["album"]] = True
                        if "artist_image" in changed:
                            artists[a["albumartist"]] = True
        return list(albums)[:MAX_REFRESHED], list(artists)[:MAX_REFRESHED]

    def moves(self, since: int | None) -> tuple[int, list[tuple[str, str]]]:
        """Up to where the history has been read, and what has been moved or renamed since then, in order."""
        last, out = self.store.last_history(), []
        for row in self.store.history_since(self.store.meta("ma_seen") if since is None else since):
            if row["id"] > last:
                break
            if row["action"] not in ("folder_moved", "song_repaired", "song_replaced", "edit_undone"):
                continue
            edit = self.store.get_edit((row["ref"] or "").rpartition("/")[2])
            if edit and edit["request"].get("kind") == "folder" and edit["request"].get("action") in ("move", "repair", "swap"):
                old, new = (edit["record"]["details"][0][k] for k in ("from", "to"))
                if old == new:
                    continue
                out.append((new, old) if row["action"] == "edit_undone" else (old, new))
        return last, out

    # --- Telling

    async def tell(self, albums: list[tuple[str, str]], artists: list[str]) -> None:
        sources = [p["instance_id"] for p in await self.ask("config/providers")
                   if str(p.get("domain", "")).startswith("filesystem")]
        if not sources:
            raise Failed("Music Assistant no tiene ninguna carpeta de música configurada")
        await self._wait(await self.ask("music/sync", providers=sources))
        await self.lists.note(sources, self.moves)
        await self.lists.mend()
        for artist, title in albums:
            there = {}
            for text in searches(title):
                there |= {found["uri"]: found for found in await self.ask("music/albums/library_items", search=text, limit=50)}
            for uri, found in there.items():
                if titled(found, title) and similar(artist) in [similar(a["name"]) for a in found.get("artists", [])]:
                    await self._refresh(uri)
        for artist in artists:
            for found in await self.ask("music/artists/library_items", search=artist, limit=50):
                if similar(found["name"]) == similar(artist):
                    await self._refresh(found["uri"])

    async def _refresh(self, uri: str) -> None:
        await self.ask("metadata/update_metadata", item=uri, force_refresh=True, timeout=300)

    async def _wait(self, tasks: list[dict]) -> None:
        until = time.monotonic() + SYNC_TIME
        for task in tasks or []:
            while (await self.ask("tasks/get", task_id=task["id"]))["status"] in ("pending", "running"):
                if time.monotonic() > until:
                    raise Failed("Music Assistant sigue sincronizando")
                await asyncio.sleep(1)

    # --- How it shares out the genres. It is only looked at: a person changes it there.

    async def genres(self) -> dict:
        """`off`: folders whose albums and artists do not get the genres of their songs. `twins`: genres that a person
        would call the same and it has apart, so that some things go to one and some to the other."""
        off, twins = [], []
        for one in await self.ask("config/providers", language="es") or []:
            if one.get("domain") != "filesystem_local" or not one.get("enabled", True):
                continue
            try:
                if await self.ask("config/providers/get_value", instance_id=one["instance_id"], key="content_type") not in (None, "music"):
                    continue
            except Failed:
                pass  # another version may not say it
            try:
                if await self.ask("config/providers/get_value", instance_id=one["instance_id"], key=PASS_ON) is False:
                    off.append(str(one.get("name") or one.get("default_name") or ""))
            except Failed:
                pass
        ask = partial(self.ask, "music/genres/library_items", language="es", limit=5000, content_type="music")
        used, same = {g["item_id"] for g in await ask(hide_empty=True) or []}, {}
        for g in await ask(hide_empty=False) or []:
            same.setdefault(_plain(g["name"]), []).append(g)
        for group in same.values():
            if len(group) > 1 and any(g["item_id"] in used for g in group):
                twins.append(sorted(str(g["name"]) for g in group))
        return {"off": off[:20], "twins": twins[:20]}

    async def look_at_genres(self) -> None:
        try:
            found = await self.genres()
        except Failed:
            return  # it is said elsewhere if it does not answer
        except (KeyError, TypeError, AttributeError):
            log.warning("Music Assistant ha dado unos géneros que no se entienden")
            found = {"off": [], "twins": []}
        if found != self.store.meta("ma_genres"):
            await asyncio.to_thread(self.store.set_meta, "ma_genres", found)

    # --- For ever

    async def step(self) -> bool:
        """Tell what is new, if there is something. What arrives meanwhile is for the next time."""
        last, rows = await asyncio.to_thread(self.pending)
        if rows:
            await self.tell(*await asyncio.to_thread(self.pictures, rows))
        elif self.store.meta("ma_seen") == last:
            return await self.lists.mend()
        await asyncio.to_thread(self.store.set_meta, "ma_seen", last)
        return bool(rows)

    async def run(self) -> None:
        wait, look = RETRY, 0.0
        async with aiohttp.ClientSession(trust_env=False) as self.session:
            while True:
                try:
                    if await self.step():
                        await asyncio.to_thread(self.store.set_meta, "ma", {"at": time.time(), "error": None})
                        look = time.monotonic() + LOOK_SOON  # it shares them out a little after reading
                    wait = RETRY
                    if time.monotonic() >= look:
                        await self.look_at_genres()
                        look = time.monotonic() + (LOOK_SOON if any((self.store.meta("ma_genres") or {}).values()) else LOOK)
                    await asyncio.sleep(CALM)
                except Exception as err:
                    if not isinstance(err, Failed):
                        log.exception("no se pudo avisar a Music Assistant")
                    text = str(err) if isinstance(err, Failed) else "No se ha podido avisar a Music Assistant"
                    log.warning("%s", text)
                    await asyncio.to_thread(self.store.set_meta, "ma", {"at": time.time(), "error": text})
                    await asyncio.sleep(wait)
                    wait = min(2 * wait, MAX_RETRY)


async def keep_telling(app) -> None:
    """For `cleanup_ctx`."""
    from .web import MA, SETTINGS, STORE
    settings, store = app[SETTINGS], app[STORE]
    if not (settings.ma_url and settings.ma_token):
        store.set_meta("ma", None)
        store.set_meta("ma_seen", None)
        store.set_meta("ma_lists", None)
        store.set_meta("ma_genres", None)
        yield
        return
    app[MA]["one"] = one = MusicAssistant(store, settings.ma_url, settings.ma_token)
    task = asyncio.create_task(one.run())
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
