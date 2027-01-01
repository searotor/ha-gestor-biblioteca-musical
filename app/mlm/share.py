"""A link to listen to an album or a song in the application of Music Assistant.

The link gives access to nothing: it only has a number that the server of the house understands. Which album it is, is decided
by where its files are, never by its name. If there is a doubt there is no link.
"""

import asyncio
import re

from aiohttp import web

from . import index, videos
from .guard import UnsafePath
from .music_assistant import MusicAssistant, searches, titled
from .names import similar
from .playlists import Failed
from .web import LIBRARY, MA, SETTINGS, STORE, USER, fail

LINK = "https://www.music-assistant.io/app/play?uri=library%3A%2F%2F{kind}%2F{number}&player=local"
TIME = 15  # seconds
MAX_LOOKED = 20  # albums with a name like that
MAX_PATH, MAX_DEEP = 4096, 30
MISSING = "Music Assistant todavía no tiene {}. Prueba dentro de unos minutos"
UNCLEAR = "No se puede saber cuál es en Music Assistant"
JOINED = "Music Assistant lo ha juntado con otra edición o con otro álbum, y no se puede saber cuál sonaría"
SHARING = web.AppKey("sharing", set)


def number_of(uri, kind: str) -> int | None:
    """What Music Assistant answers is not to be trusted: only its own library, and only digits."""
    found = re.fullmatch(rf"library://{kind}/([1-9][0-9]{{0,8}})", uri) if isinstance(uri, str) else None
    return int(found[1]) if found else None


def place(path: str, known: set[str]) -> tuple[str, str | None]:
    """Music Assistant may look at a folder that has the library inside: what comes before, and the path in the library."""
    at = 0 if len(path) <= MAX_PATH else -1
    while at >= 0:
        if path[at:] in known:
            return path[:at], path[at:]
        at = path.find("/", at) + 1 or -1
    return "", None


class Finder:
    def __init__(self, client: MusicAssistant, known: set[str], album: dict, library):
        self.client, self.known, self.album, self.library = client, known, album, library
        self.ours = {s["path"]: s for s in album["songs"]}

    async def _albums(self) -> list[int]:
        """Those that may be, the most alike first."""
        title, artist, found = self.album["album"] or "", self.album["albumartist"] or "", {}
        for text in searches(title):
            for one in await self.client.ask("music/albums/library_items", search=text, limit=500):
                if number := number_of(one["uri"], "album"):
                    found[number] = (not titled(one, title), similar(artist) not in [similar(a["name"]) for a in one["artists"]])
        return sorted(found, key=found.get)[:MAX_LOOKED]

    def _files(self, track: dict) -> list[tuple[str, str, str | None]]:
        """Where its files are: source, what comes before, and the path in the library or None."""
        return [(m["provider_instance"], *place(m["item_id"], self.known)) for m in track["provider_mappings"]
                if m["provider_domain"].startswith("filesystem")]

    def _another(self, before: str, path: str) -> bool:
        """A folder of the library may have inside the same names, and not have been read yet."""
        parts = before.strip("/").split("/")
        if len(parts) > MAX_DEEP:
            return True
        for n in range(len(parts)):
            try:
                if self.library.resolve("/".join([*parts[n:], path])).exists():
                    return True
            except (OSError, UnsafePath, ValueError):
                pass
        return False

    async def _only_ours(self, files: list) -> None:
        if any(path is not None and path not in self.ours for _, _, path in files):
            raise fail(409, JOINED)
        if any(path is None for _, _, path in files) or len({f[:2] for f in files}) > len({f[0] for f in files}):
            raise fail(409, UNCLEAR)
        for before, path in {f[1]: f[2] for f in files if f[1]}.items():
            if await asyncio.to_thread(self._another, before, path):
                raise fail(409, UNCLEAR)

    async def find(self, song: dict | None = None) -> tuple[int, int]:
        """The number of the album, or that of one of its songs, and how many songs of the album it does not have."""
        albums, tracks, foreign = {}, {}, False
        for number in await self._albums():
            listed = await self.client.ask("music/albums/album_tracks", item_id=str(number), provider_instance_id_or_domain="library",
                                           in_library_only=True, limit=0)
            files = [(t, self._files(t)) for t in listed]
            if any(path in self.ours for _, some in files for _, _, path in some):
                albums[number] = [f for _, some in files for f in some]
                foreign = foreign or not all(some for _, some in files)  # from another service
                for track, some in files:
                    if song and song["path"] in [path for _, _, path in some]:
                        tracks[track["uri"]] = some
        found = tracks if song else albums
        if not found:
            raise fail(404, MISSING.format("esta canción" if song else "este álbum"))
        for files in found.values():
            await self._only_ours(files)
        if len(found) > 1:
            raise fail(409, UNCLEAR)
        [(one, files)] = found.items()
        if not song:
            if foreign:
                raise fail(409, JOINED)
            there = {path for _, _, path in files}
            return one, sum(p not in there and (not s["video"] or "." + p.rpartition(".")[2].lower() in videos.KNOWN_BY_PLAYERS) for p, s in self.ours.items())
        same = {(s["disc"], s["track"], similar(s["title"] or "")) for s in (self.ours[path] for _, _, path in files)}
        if len(same) > 1:
            raise fail(409, UNCLEAR)
        if not (number := number_of(one, "track")):
            raise Failed("Music Assistant ha dado una respuesta inesperada")
        return number, 0


async def _look(request: web.Request, kind: str, mark) -> tuple[int, int]:
    """The number in Music Assistant of what is asked for, and how many songs are missing there.

    `mark` is what the page was showing: the number that comes with it may now be of something else."""
    app, ident, data = request.app, int(request.match_info["id"]), request.app[STORE].data_dir

    def read():
        album, song = ident, None
        if kind == "track":
            album = next((s["album_id"] for s in index.songs_of(data, idents=[ident])), None)
        found = index.album(data, album) if album is not None else None
        if found and kind == "track":
            song = next((s for s in found["songs"] if s["id"] == ident), None)
        return found, song, index.known_paths(data) if found else set()
    if not (app[SETTINGS].ma_url and app[SETTINGS].ma_token):
        raise fail(404, "No hay ninguna clave de Music Assistant puesta")
    album, song, known = await asyncio.to_thread(read)
    if not album or kind == "track" and not song:
        raise fail(404, "Ya no está en la biblioteca")
    if mark != (song or album)["mark"]:
        raise fail(409, "La biblioteca ha cambiado desde que abriste esta página. Vuelve a abrir el álbum")
    try:
        client = app[MA].get("one")
        if not client or not client.session or client.session.closed:
            raise Failed("Music Assistant no responde")
        async with asyncio.timeout(TIME):
            return await Finder(client, known, album, app[LIBRARY]).find(song)
    except TimeoutError:
        raise fail(502, "Music Assistant no responde") from None
    except Failed as err:
        raise fail(502, str(err)) from None
    except (KeyError, TypeError, AttributeError, ValueError, RecursionError):
        raise fail(502, "Music Assistant ha dado una respuesta inesperada") from None


class _Alone:
    """One at a time for each person."""

    def __init__(self, request: web.Request):
        self.now, self.user = request.app[SHARING], request[USER]

    def __enter__(self):
        if self.user in self.now:
            raise fail(429, "Espera a que termine lo que ya has pedido")
        self.now.add(self.user)

    def __exit__(self, *_):
        self.now.discard(self.user)


def _link(kind: str):
    async def link(request: web.Request):
        with _Alone(request):
            number, missing = await _look(request, kind, request.query.get("mark"))
        return web.json_response({"url": LINK.format(kind=kind, number=number), "missing": missing})
    return link


def routes(app: web.Application) -> list:
    app[SHARING] = set()
    return [web.get(rf"/api/{what}/{{id:\d{{1,9}}}}/share", _link(kind)) for what, kind in (("albums", "album"), ("songs", "track"))]
