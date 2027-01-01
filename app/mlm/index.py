"""The index of the library: beets builds it, the web part only reads it."""

import contextlib
import hashlib
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from . import arrived, videos
from .guard import TRASH, Library, UnsafePath
from .intake import plain_env
from .names import same_name, similar
from .tags import BOXED, TYPES

log = logging.getLogger("mlm.index")
TIMEOUT = 6 * 3600
TEMP_PREFIX = "_mlm-"
PATIENCE = 30  # seconds. With several screens open on a slow machine, reading may take longer than the 5 that beets waits
FORMAT = 3  # an index of another format is built again


def _config(root: Path, work: Path) -> dict:
    return {
        "directory": str(root),
        "library": str(work / "library.db"),
        "statefile": str(work / "state.pickle"),
        "plugins": [],
        "ignore": [".*", "*~", f"{TEMP_PREFIX}*", TRASH, "System Volume Information", "lost+found",
                   "@eaDir", "#recycle", "$RECYCLE.BIN"],
        "import": {
            "copy": False, "move": False, "link": False, "hardlink": False, "reflink": False,
            "delete": False, "write": False, "autotag": False, "resume": False,
            "incremental": False, "quiet": True, "duplicate_action": "keep",
        },
    }


def path_of(data_dir: Path) -> Path:
    return Path(data_dir) / "library.db"


def count_music(root: Path) -> tuple[int, int, list[str]]:
    """The files that beets will read, those in other formats that have not been converted yet, and which are videos."""
    from .convert import FORMATS
    from .folders import visible
    total, others, films = 0, 0, []
    for where, folders, names in os.walk(root):
        folders[:] = [f for f in folders if visible(f)]
        names = [n for n in names if visible(n)]
        seen = {n for n in names if not os.path.islink(os.path.join(where, n)) and videos.is_video(Path(where, n))}
        films += [os.path.relpath(os.path.join(where, n), root) for n in sorted(seen)]
        total += len(seen)
        there = [(same_name(stem), suffix.lower()) for stem, suffix in map(os.path.splitext, (n for n in names if n not in seen))]
        done = {stem for stem, suffix in there if suffix in TYPES}
        total += sum(suffix in TYPES or suffix in FORMATS and FORMATS[suffix].indexed for _, suffix in there)
        others += sum(suffix in FORMATS and stem not in done for stem, suffix in there)
    return total, others, films


def _read_so_far(work: Path) -> int:
    try:
        with contextlib.closing(sqlite3.connect(f"file:{work / 'library.db'}?mode=ro", uri=True, timeout=1)) as db:
            return db.execute("SELECT count(*) FROM items").fetchone()[0]
    except sqlite3.Error:
        return 0  # not created yet, or busy


def build_index(library: Library, data_dir: Path, tell=lambda done, total: None, timeout: float = TIMEOUT) -> dict:
    """Build a new index apart, without writing in the library, and swap it in when complete."""
    library.require_readable()
    work = Path(data_dir) / "index.new"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    (work / "config.yaml").write_text(json.dumps(_config(library.root, work)))  # JSON is valid YAML
    started = time.monotonic()
    env = plain_env(BEETSDIR=str(work), HOME=str(work), PYTHONUTF8="1")
    beets = [sys.executable, "-m", "mlm.reader"]
    if any(os.scandir(library.root)):
        command = [*beets, "import", "--quiet", "--noautotag", "--nocopy", "--nowrite", str(library.root)]
    else:
        command = [*beets, "stats"]  # creates an empty index
    total, others, films = count_music(library.root)
    tell(0, total)
    with subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.PIPE, text=True, cwd=Path(__file__).parents[1]) as beets:
        try:
            while True:
                try:
                    problems = beets.communicate(timeout=2)[1]
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() - started > timeout:
                        raise
                    tell(_read_so_far(work), total)
        except BaseException:
            beets.kill()
            raise
    if beets.returncode:
        raise RuntimeError(f"beets: {problems[-1000:]}")
    library.require_readable()  # it may have been unmounted half way

    _add_videos(library, work, films)
    db = sqlite3.connect(work / "library.db")
    try:
        _note_covers(db, library)
        items = db.execute("SELECT count(*) FROM items").fetchone()[0]
        found = db.execute("SELECT count(*) FROM albums").fetchone()[0]
    finally:
        db.close()
    dates(library, data_dir, work)
    db = sqlite3.connect(work / "library.db")
    try:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.execute("PRAGMA journal_mode=DELETE")
    finally:
        db.close()
    lost = _lost(library, data_dir, work)
    os.replace(work / "library.db", path_of(data_dir))
    shutil.rmtree(work)
    return {"format": FORMAT, "at": time.time(), "albums": found, "songs": items, "files": max(total, items), "others": others,
            "seconds": round(time.monotonic() - started, 1), "lost": lost}


def dates(library: Library, data_dir: Path, where: Path | None = None) -> None:
    """Without them there is still a library: only that order is wrong until the next time."""
    try:
        arrived.stamp(library, data_dir, where)
    except (sqlite3.Error, OSError, ValueError):
        log.exception("no se pudo anotar desde cuándo está cada álbum")


def _lost(library: Library, before: Path, now: Path) -> dict[str, dict]:
    """What the last reading knew of the songs that are still there and cannot be read any more."""
    if not path_of(before).exists():
        return {}
    try:
        gone = known_paths(before) - known_paths(now)
        with _read(before) as db:
            return {path: _said(row) for row in db.execute("SELECT * FROM items") if (path := _text(row["path"])) in gone
                    and (library.root / path).is_file()} if gone else {}
    except (sqlite3.Error, OSError, KeyError, IndexError, ValueError):
        return {}  # one of another version, or damaged: a new one is being made


def _note_covers(db: sqlite3.Connection, library: Library, only: set[int] | None = None) -> None:
    """beets does not say which albums have a cover. One file per album is enough to know."""
    from . import songs, tags
    db.execute("CREATE TABLE IF NOT EXISTS mlm_covers (album_id INTEGER PRIMARY KEY, has INTEGER NOT NULL)")
    rows = db.execute("SELECT album_id, coalesce(min(CASE WHEN format != 'Vídeo' THEN path END), min(path)) FROM items WHERE album_id IS NOT NULL GROUP BY album_id").fetchall()
    for ident, path in rows:
        if only is not None and ident not in only:
            continue
        rel = os.path.relpath(_text(path), library.root) if os.path.isabs(_text(path)) else _text(path)
        has = False
        try:
            has = bool("/" in rel and songs.pictures(library, rel.rpartition("/")[0], songs.COVER_NAMES)
                       or tags.open_media(library.resolve(rel)).art)
        except (OSError, tags.UnsupportedFile, UnsafePath):
            pass
        db.execute("INSERT OR REPLACE INTO mlm_covers VALUES (?,?)", [ident, has])
    db.commit()


def _add_videos(library: Library, data_dir: Path, films: list[str]) -> None:
    """beets reads the sound of some videos, and nothing of the others."""
    with _beets(library, data_dir) as lib, lib.transaction():
        if not films:
            return
        there = {_text(i.path): i for i in lib.items()}
        near, read, unread = _near(there.values()), {}, {}
        for rel in films:
            if item := there.get(str(library.root / rel)):
                item.format = videos.NAME
                item.store()
                read.setdefault(rel.rpartition("/")[0], []).append(item)
            else:
                unread.setdefault(rel.rpartition("/")[0], []).append(_unread(library, rel))
        for folder, some in read.items():  # beets has made an album of those that are in a folder of their own
            at = os.fsencode(str(library.root / folder))
            if videos.APART.fullmatch(folder.rpartition("/")[2]) and len(near.get(at, [])) == len(some):
                before = {i.album_id for i in some}
                near.pop(at)
                _place_videos(lib, library, folder, some, near)
                for ident in before:
                    if (album := lib.get_album(ident)) and not len(album.items()):
                        album.remove(delete=False, with_items=False)
        for folder, some in unread.items():
            _place_videos(lib, library, folder, some, near)


def _near(items) -> dict[bytes, list[int]]:
    """The albums of the files of each folder."""
    out: dict[bytes, list[int]] = {}
    for item in items:
        if item.album_id:
            out.setdefault(os.path.dirname(item.path), []).append(item.album_id)
    return out


def _unread(library: Library, rel: str):
    """A video whose tags nobody can read is known by its name and its folders."""
    from beets.library import Item
    parts = rel.split("/")
    return Item(path=os.fsencode(str(library.root / rel)), title=Path(rel).stem, format=videos.NAME, length=0.0,
                album=parts[-2] if len(parts) > 1 else "", albumartist=parts[-3] if len(parts) > 2 else "", artist=parts[-3] if len(parts) > 2 else "")


def _place_videos(lib, library: Library, folder: str, new: list, albums: dict[bytes, list[int]]) -> None:
    """With the album of their folder, if it is clear which one, or as another album."""
    up, _, name = folder.rpartition("/")
    for where in (folder, up) if up and videos.APART.fullmatch(name) else (folder,):
        at = os.fsencode(str(library.root / where))
        near = albums.get(at, [])
        if near and (where == folder or len(set(near)) == 1):
            for item in new:
                item.album_id = max(set(near), key=near.count)
                item.store() if item.id else lib.add(item)
            break
    else:
        lib.add_album(new)
    albums.setdefault(os.fsencode(str(library.root / folder)), []).extend(i.album_id for i in new)


def _refresh_covers(library: Library, data_dir: Path, folders: set[str]) -> None:
    db = sqlite3.connect(path_of(data_dir), timeout=30)
    try:
        near = {r[0] for r in db.execute("SELECT album_id, path FROM items WHERE album_id IS NOT NULL")
                if os.path.relpath(_text(r[1]), library.root if os.path.isabs(_text(r[1])) else ".").rpartition("/")[0] in folders}
        _note_covers(db, library, near)
        db.execute("DELETE FROM mlm_covers WHERE album_id NOT IN (SELECT id FROM albums)")
        db.commit()
    finally:
        db.close()
    dates(library, data_dir)


# --- Changes made by the worker ---------------------------------------------------------------

def keep_up(store, call, *args) -> None:
    """The files are already in their place, so nothing here may stop the worker: it can always read everything again."""
    try:
        call(*args)
    except Exception:
        log.exception("no se pudo poner al día el índice; se volverá a leer la biblioteca")
        store.set_meta("refresh", True)


def _songs(library: Library, files: list[str]) -> list:
    """Those that can be read. A damaged file is still a file of the person."""
    from beets.library import Item, ReadError
    out = []
    for f in files:
        film = videos.is_video(library.root / f)
        if film and Path(f).suffix.lower() not in BOXED:  # nothing limits what reading the others may take
            out.append(_unread(library, f))
            continue
        try:
            out.append(Item.from_path(os.fsencode(str(library.root / f))))
            if film:
                out[-1].format = videos.NAME
        except ReadError:
            if film:
                out.append(_unread(library, f))
                continue
            log.warning("no se puede leer una canción: no aparecerá en la biblioteca")
    return out


@contextmanager
def _beets(library: Library, data_dir: Path):
    import beets
    from beets.library import Library as BeetsLibrary
    beets.config["timeout"] = PATIENCE  # if it gives up, the whole library has to be read again
    lib = BeetsLibrary(str(path_of(data_dir)), str(library.root))
    try:
        with lib.music_dir_context():
            yield lib
    finally:
        lib._close()


def _items_in(lib, library: Library, files: list[str]) -> list:
    wanted = {os.fsencode(str(library.root / f)) for f in files}
    return [i for i in lib.items() if i.path in wanted]


def remove(library: Library, data_dir: Path, files: list[str]) -> None:
    """Forget files. Does not touch them."""
    with _beets(library, data_dir) as lib:
        for item in _items_in(lib, library, files):
            item.remove(delete=False, with_album=True)


def add_album(library: Library, data_dir: Path, files: list[str]) -> None:
    """Can be repeated: what was there is replaced."""
    remove(library, data_dir, files)
    with _beets(library, data_dir) as lib:
        if new := _songs(library, files):
            lib.add_album(sorted(new, key=lambda i: i.format == videos.NAME))  # the data of the album are those of the first
    _refresh_covers(library, data_dir, {f.rpartition("/")[0] for f in files})


def add_songs(library: Library, data_dir: Path, folder: str, files: list[str]) -> None:
    """Add them to the album of that folder. Can be repeated."""
    remove(library, data_dir, files)
    with _beets(library, data_dir) as lib:
        where = os.fsencode(str(library.root / folder))
        near = [i for i in lib.items() if os.path.dirname(i.path) == where]
        new = _songs(library, files)
        films = [i for i in new if i.format == videos.NAME]
        new = [i for i in new if i.format != videos.NAME]
        _add_songs(lib, near, new)
        if films:
            _place_videos(lib, library, folder, films, _near(lib.items()))
    _refresh_covers(library, data_dir, {folder})


def _add_songs(lib, near: list, new: list) -> None:
    if not new:
        return
    same = [i.album_id for i in near if i.album_id and similar(i.album) == similar(new[0].album)]
    alone = not same and near and all(i.format == videos.NAME for i in near)  # the first song of an album of videos
    same = same or [i.album_id for i in near if alone and i.album_id]
    if not same:
        lib.add_album(new)
    for item in new if same else []:
        item.album_id = max(set(same), key=same.count)
        lib.add(item)
    if alone and same:
        _agree(lib, max(set(same), key=same.count))


def _agree(lib, ident: int) -> None:
    """The data of an album are those that most of its songs have."""
    from beets.library import Album
    album = lib.get_album(ident)
    items = list(album.items())
    items = [i for i in items if i.format != videos.NAME] or items
    for key in Album.item_keys:
        values = [i.get(key) for i in items]
        album[key] = max(values, key=values.count)
    album.store(inherit=False)


def reread(library: Library, data_dir: Path, files: list[str]) -> None:
    """Take again from the files what somebody has edited. Can be repeated."""
    from beets.library import ReadError
    with _beets(library, data_dir) as lib:
        touched = set()
        for item in _items_in(lib, library, files):
            if item.format == videos.NAME and Path(_text(item.path)).suffix.lower() not in BOXED:
                continue
            try:
                item.read()
            except ReadError:
                log.warning("no se puede leer una canción que ha cambiado")
                continue
            if videos.is_video(Path(_text(item.path))):
                item.format = videos.NAME
            item.store()
            touched.add(item.album_id)
        for ident in touched - {None}:
            _agree(lib, ident)
    _refresh_covers(library, data_dir, {f.rpartition("/")[0] for f in files})


def changed(library: Library, data_dir: Path, ops: list[dict]) -> None:
    """After writing files: some are new, others are gone. Can be repeated."""
    audio = [op for op in ops if (suffix := Path(op["path"]).suffix.lower()) in TYPES or suffix in videos.KINDS]
    if gone := [op["path"] for op in audio if not op["after"]]:
        remove(library, data_dir, gone)
    new: dict[str, list] = {}
    for op in audio:
        if not op["before"]:
            new.setdefault(op["path"].rpartition("/")[0], []).append(op["path"])
    for folder, files in new.items():
        add_songs(library, data_dir, folder, files)
    reread(library, data_dir, [op["path"] for op in ops if op["before"] and op["after"] or op not in audio])


def renamed(library: Library, data_dir: Path, pairs: list[tuple[str, str]]) -> None:
    """Some files have another name. Can be repeated."""
    arrived.renamed(data_dir, pairs)
    names = {os.fsencode(str(library.root / old)): os.fsencode(str(library.root / new)) for old, new in pairs}
    with _beets(library, data_dir) as lib, lib.transaction():
        for item in lib.items():
            if new := names.get(item.path):
                item.path = new
                item.store()


def moved(library: Library, data_dir: Path, old: str, new: str) -> None:
    """The songs of a folder are now in another. Can be repeated."""
    arrived.moved(data_dir, old, new)
    before, after = (os.fsencode(str(library.root / p)) + b"/" for p in (old, new))
    with _beets(library, data_dir) as lib, lib.transaction():
        for item in lib.items():
            if item.path.startswith(before):
                item.path = after + item.path[len(before):]
                item.store()


def restore(library: Library, data_dir: Path, groups: list[list[str]]) -> None:
    """Know again the albums that come back. Can be repeated."""
    for files in groups:
        there = [f for f in files if (library.root / f).is_file()]
        if there:
            add_album(library, data_dir, there)


def back(library: Library, data_dir: Path, files: list[str]) -> None:
    """Know again some songs, each one with the album of its folder. Can be repeated."""
    folders: dict[str, list] = {}
    for f in files:
        if (library.root / f).is_file():
            folders.setdefault(f.rpartition("/")[0], []).append(f)
    for folder, some in folders.items():
        add_songs(library, data_dir, folder, some)


# --- Reading ----------------------------------------------------------------------------------

@contextmanager
def _read(data_dir: Path):
    path = path_of(data_dir)
    if not path.exists():
        yield None
        return
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=PATIENCE)
    db.row_factory = sqlite3.Row
    db.create_function("similar", 1, similar, deterministic=True)
    db.create_function("first_genre", 1, lambda text: similar((genres_of(text) or [""])[0]), deterministic=True)
    db.create_function("has_genre", 2, lambda text, one: one in map(similar, genres_of(text)), deterministic=True)
    try:
        yield db
    finally:
        db.close()


def _text(path: bytes) -> str:
    return os.fsencode(path).decode("utf-8", "surrogateescape") if isinstance(path, str) \
        else path.decode("utf-8", "surrogateescape")


MAX_WORDS = 8  # in a search: each one is looked for in every song
GENRES = "\\\u2400"  # what beets writes between several


def genres_of(text: str | None) -> list[str]:
    return [g.strip() for one in (text or "").split(GENRES) for g in one.split(";") if g.strip()]


_ALBUMS = """
SELECT a.id, a.album, a.albumartist, a.year, a.added, a.genres, a.mb_albumid, a.comp, count(i.id) AS tracks,
       group_concat(DISTINCT i.format) AS formats, sum(i.length) AS length,
       avg(i.bitrate) AS bitrate, max(i.bitdepth) AS bitdepth, max(i.samplerate) AS samplerate,
       coalesce(min(CASE WHEN i.format != 'Vídeo' THEN i.path END), min(i.path)) AS path, sum(i.format = 'Vídeo') AS videos
FROM albums a JOIN items i ON i.album_id = a.id {where} GROUP BY a.id
ORDER BY {order}similar(a.albumartist), a.year, similar(a.album), a.id LIMIT ? OFFSET ?"""

ORDERS = {
    "artista": "", "titulo": "similar(a.album), ",
    "recientes": "coalesce(a.year, 0) DESC, ", "antiguos": "NOT coalesce(a.year, 0), a.year, ",
    "nuevos": "a.added DESC, ", "primeros": "a.added, ",
    "genero": "first_genre(a.genres) = '', first_genre(a.genres), ",
}


def _album(row) -> dict:
    out = dict(row)
    out["formats"] = sorted((out["formats"] or "").split(","))
    out["genres"] = genres_of(out["genres"])
    out["path"] = _text(out["path"]).rpartition("/")[0]
    return out


MISSING = {
    "caratula": "a.id NOT IN (SELECT album_id FROM mlm_covers WHERE has)",
    "año": "NOT coalesce(a.year, 0)",
    "letras": "EXISTS (SELECT 1 FROM items x WHERE x.album_id = a.id AND x.format != 'Vídeo' AND coalesce(x.lyrics, '') = '')",
}


def albums(data_dir: Path, query: str = "", artist: str | None = None, limit: int = 100000,
           offset: int = 0, missing: str | None = None, order: str = "artista", genre: str | None = None,
           years: tuple[int, int] | None = None) -> list[dict]:
    where, args = [MISSING[missing]] if missing else [], []
    for word in query.split()[:MAX_WORDS]:
        where.append("instr(similar(a.album) || ' ' || similar(a.albumartist) || ' ' || coalesce(a.year, '') "
                     "|| ' ' || similar(a.genres), ?)")
        args.append(similar(word))
    if artist is not None:
        where.append("a.albumartist = ?")
        args.append(artist)
    if genre is not None:
        where.append("EXISTS (SELECT 1 FROM items x WHERE x.album_id = a.id AND x.genres != '' AND has_genre(x.genres, ?))")
        args.append(similar(genre))
    if years is not None:
        where.append("a.year BETWEEN ? AND ?")
        args.extend(years)
    sql = _ALBUMS.format(order=ORDERS[order], where="WHERE " + " AND ".join(where) if where else "")
    with _read(data_dir) as db:
        return [_album(r) for r in db.execute(sql, [*args, limit, offset])] if db else []


def latest(data_dir: Path) -> dict | None:
    """The album that has been imported last, of those that are still there."""
    with _read(data_dir) as db:
        try:
            row = db and db.execute("SELECT a.id, a.album, a.albumartist, m.at FROM mlm_imported m JOIN albums a ON a.id = m.album_id ORDER BY m.at DESC, a.id DESC LIMIT 1").fetchone()
        except sqlite3.OperationalError:
            return None  # an index of before, that has not been dated yet
    return dict(row) if row else None


def facets(data_dir: Path) -> dict:
    """The genres and years there are, to choose from them, with how many albums each has."""
    with _read(data_dir) as db:
        rows = db.execute("SELECT year FROM albums").fetchall() if db else []
        songs = db.execute("SELECT DISTINCT album_id, genres FROM items WHERE genres != '' AND album_id IS NOT NULL").fetchall() if db else []
    written, years, theirs = {}, Counter(r["year"] for r in rows if r["year"]), {}
    for row in songs:
        theirs.setdefault(row["album_id"], {}).update({similar(g): g for g in genres_of(row["genres"])})
    for there in theirs.values():
        for key, name in there.items():
            written.setdefault(key, Counter())[name] += 1
    return {"genres": [{"name": names.most_common(1)[0][0], "albums": names.total()} for _, names in sorted(written.items())],
            "years": [{"year": y, "albums": n} for y, n in sorted(years.items(), reverse=True)]}


def genres(data_dir: Path) -> dict[str, dict]:
    """How each genre is written, with the songs and albums that have it."""
    with _read(data_dir) as db:
        rows = db.execute("SELECT path, format, album_id, genres FROM items WHERE genres != ''").fetchall() if db else []
    out: dict[str, dict] = {}
    for r in rows:
        for name in set(genres_of(r["genres"])):
            one = out.setdefault(name, {"songs": 0, "fixed": 0, "albums": set()})
            one["songs" if editable(_text(r["path"]), r["format"]) else "fixed"] += 1
            one["albums"].add(r["album_id"])
    return {name: {**one, "albums": len(one["albums"])} for name, one in out.items()}


def with_genres(data_dir: Path, names: set[str]) -> list[dict]:
    """The songs that can be edited and have one of them, album by album."""
    found: dict = {}
    with _read(data_dir) as db:
        for r in db.execute("SELECT i.path, i.format, i.album_id, i.genres, a.album, a.albumartist FROM items i LEFT JOIN albums a ON a.id = i.album_id "
                            "WHERE i.genres != '' ORDER BY i.album_id, i.path") if db else []:
            if names & set(genres_of(r["genres"])) and editable(_text(r["path"]), r["format"]):
                found.setdefault(r["album_id"], {"title": f"{r['albumartist'] or 'Artista desconocido'} - {r['album'] or 'Sin título'}", "paths": []})["paths"].append(_text(r["path"]))
    return list(found.values())


def artists(data_dir: Path, query: str = "") -> list[dict]:
    with _read(data_dir) as db:
        return [dict(r) for r in db.execute(
            "SELECT albumartist AS name, count(*) AS albums FROM albums "
            "WHERE instr(similar(albumartist), ?) GROUP BY albumartist ORDER BY similar(albumartist)",
            [similar(query) if query.strip() else ""])] if db else []


def songs(data_dir: Path, query: str, limit: int = 100) -> list[dict]:
    where = " AND ".join(["instr(similar(title) || ' ' || similar(artist), ?)"] * len(query.split()[:MAX_WORDS]))
    with _read(data_dir) as db:
        return [dict(r) for r in db.execute(
            f"SELECT id, album_id, title, artist, album, length FROM items WHERE {where} "
            "ORDER BY similar(title) LIMIT ?", [*map(similar, query.split()[:MAX_WORDS]), limit])] if db and where else []


def album(data_dir: Path, ident: int) -> dict | None:
    with _read(data_dir) as db:
        row = db and db.execute(_ALBUMS.format(order="", where="WHERE a.id = ?"), [ident, 1, 0]).fetchone()
        if not row:
            return None
        tracks = db.execute(
            "SELECT id, title, artist, disc, track, length, format, bitrate, path, "
            "lyrics IS NOT NULL AND lyrics != '' AS has_lyrics "
            "FROM items WHERE album_id = ? ORDER BY format = 'Vídeo' AND NOT coalesce(track, 0), disc, track, path", [ident]).fetchall()
    shown = _album(row)
    return {**shown, "mark": mark(shown["path"], shown["albumartist"], shown["album"]), "songs": [{**dict(t), "path": _text(t["path"]), "mark": mark(_text(t["path"])), "video": t["format"] == videos.NAME,
                                       "editable": editable(_text(t["path"]), t["format"])} for t in tracks]}


def mark(*what) -> str:
    """Tells one thing from another in the page: reading the library again may give its number to something else."""
    return hashlib.sha256(json.dumps(what).encode()).hexdigest()[:16]


def _folders(db, ident: int) -> set[str]:
    """Where its songs are. Its videos may be apart."""
    rows = db.execute("SELECT path, format FROM items WHERE album_id=?", [ident]).fetchall()
    return {_text(r[0]).rpartition("/")[0] for r in [r for r in rows if r[1] != videos.NAME] or rows}


def known(data_dir: Path, names: list[tuple[str, str]], releases: set[str]) -> list[dict]:
    """Albums with one of those (artist, title) or one of those MusicBrainz releases."""
    keys = {(similar(artist), similar(title)) for artist, title in names if artist and title}
    found = [a for a in albums(data_dir) if a["mb_albumid"] and a["mb_albumid"] in releases
             or (similar(a["albumartist"]), similar(a["album"])) in keys]
    with _read(data_dir) as db:
        return [{**a, "folders": len(_folders(db, a["id"]))} for a in found]


def duplicates(data_dir: Path, artist: str, title: str, release: str | None) -> list[dict]:
    return known(data_dir, [(artist, title)], {release} if release else set())


def folders_of(data_dir: Path, path: str) -> int:
    """In how many folders is the album that has songs in that one."""
    with _read(data_dir) as db:
        return max((len(_folders(db, a["id"])) for a in albums(data_dir) if a["path"] == path), default=1)


def editable(path: str, format: str) -> bool:
    """Whether this application knows how to change its tags."""
    suffix = Path(path).suffix.lower()
    return suffix in TYPES or format == videos.NAME and suffix in BOXED


def songs_of(data_dir: Path, *, album: int | None = None, artist: str | None = None,
             idents: list[int] | None = None, limit: int = 501) -> list[dict]:
    """Which files a person wants to edit."""
    if album is not None:
        where, args = "i.album_id = ?", [album]
    elif artist is not None:
        where, args = "a.albumartist = ?", [artist]
    else:
        where, args = f"i.id IN ({','.join('?' * len(idents))})", idents
    with _read(data_dir) as db:
        return [{"id": r["id"], "album_id": r["album_id"], "path": _text(r["path"]), "video": r["format"] == videos.NAME,
                 "editable": editable(_text(r["path"]), r["format"])} for r in db.execute(
            f"SELECT i.id, i.album_id, i.path, i.format FROM items i LEFT JOIN albums a ON a.id = i.album_id WHERE {where} "
            "ORDER BY i.album_id, i.format = 'Vídeo' AND NOT coalesce(i.track, 0), i.disc, i.track, i.path LIMIT ?", [*args, limit])] if db else []


def cover_folders(data_dir: Path, ident: int) -> list[str]:
    """Folders with songs of that album and of no other: there a picture is only its own."""
    with _read(data_dir) as db:
        owners: dict[str, set] = {}
        for path, album_id in db.execute("SELECT path, album_id FROM items") if db else []:
            owners.setdefault(_text(path).rpartition("/")[0], set()).add(album_id)
        mine = _folders(db, ident) if db else set()
    return sorted(f for f, who in owners.items() if f and who == {ident} and f in mine)


def artist_folder(data_dir: Path, name: str) -> str | None:
    """The first level folder with all the albums of that artist and nothing else."""
    with _read(data_dir) as db:
        rows = [(_text(p), a) for p, a in db.execute(
            "SELECT i.path, a.albumartist FROM items i LEFT JOIN albums a ON a.id = i.album_id")] if db else []
    mine = {p.split("/")[0] for p, a in rows if a == name and p.count("/") >= 2}
    if len(mine) != 1:
        return None
    folder = mine.pop()
    return folder if all(a == name for p, a in rows if p.startswith(f"{folder}/")) else None


def unknown(data_dir: Path, paths: list[str]) -> set[str]:
    """Those that are not songs of the library, or cannot be edited."""
    with _read(data_dir) as db:
        there = {_text(r[0]) for r in db.execute("SELECT path, format FROM items") if editable(_text(r[0]), r[1])} if db else set()
    return set(paths) - there


def lengths(data_dir: Path) -> dict[str, float]:
    with _read(data_dir) as db:
        return {_text(r[0]): r[1] for r in db.execute("SELECT path, length FROM items")} if db else {}


def whole_albums(data_dir: Path, paths: set[str]) -> set[str]:
    """The same, with the rest of the songs of their albums."""
    groups: dict = {}
    with _read(data_dir) as db:
        for path, ident in db.execute("SELECT path, album_id FROM items WHERE album_id IS NOT NULL") if db else []:
            groups.setdefault(ident, set()).add(_text(path))
    return set(paths).union(*(g for g in groups.values() if g & paths))


def albums_in(data_dir: Path, changes: list[dict], idents: set[int]) -> dict[int, str]:
    """Of those albums, the ones that somebody is changing now, and where to follow it."""
    out: dict[int, str] = {}
    with _read(data_dir) as db:
        for path, ident in db.execute("SELECT path, album_id FROM items") if db and changes else []:
            if ident in idents and ident not in out:
                out |= {ident: c["ref"] for c in changes if touches(c, {_text(path)})}
    return out


def _with_folders(paths: set[str]) -> set[str]:
    """And all the folders they are in."""
    parts = [p.split("/") for p in paths]
    return {"/".join(p[:n]) for p in parts for n in range(1, len(p) + 1)}


def touches(change: dict, paths: set[str]) -> bool:
    """Whether a change has to do with some of these files or folders, or with something inside them."""
    return bool(_with_folders(change["paths"] | change["folders"]) & paths or _with_folders(paths) & change["folders"])


def partial_albums(data_dir: Path, paths: list[str], but: set[str] = frozenset()) -> set[str]:
    """Those whose album has other songs that are not in the list. `but`: those that could not be in it."""
    chosen, groups, films = set(paths), {}, {}
    with _read(data_dir) as db:
        for path, ident, form in db.execute("SELECT path, album_id, format FROM items") if db else []:
            if editable(_text(path), form) and _text(path) not in but or _text(path) in chosen:  # the others will never be in the list
                (films if form == videos.NAME else groups).setdefault(ident, set()).add(_text(path))
    for ident, some in films.items():  # they only count if there is nothing else
        groups[ident] = groups[ident] | some & chosen if ident in groups else some
    return {p for group in groups.values() if group & chosen and group - chosen for p in group & chosen}


def title_of(data_dir: Path, paths: list[str], scope: dict | None = None) -> str:
    """How to call an edit in the history."""
    chosen = set(paths)
    with _read(data_dir) as db:
        rows = [r for r in db.execute(
            "SELECT i.path, i.title, i.album_id, a.album, a.albumartist FROM items i LEFT JOIN albums a ON a.id = i.album_id")
            if _text(r["path"]) in chosen] if db else []
    artists = {r["albumartist"] for r in rows if r["albumartist"]}
    if scope and "artist" in scope or len({r["album_id"] for r in rows}) != 1:
        return (scope or {}).get("artist") or (artists.pop() if len(artists) == 1 else "Varios álbumes")
    name = f"{rows[0]['albumartist'] or 'Artista desconocido'} - {rows[0]['album'] or 'Sin título'}"
    return f"{name}: {rows[0]['title']}" if len(rows) == 1 and not scope and rows[0]["title"] else name


def groups_in(data_dir: Path, folder: str) -> list[list[str]]:
    """The songs inside a folder, album by album."""
    found: dict = {}
    with _read(data_dir) as db:
        for path, ident in db.execute("SELECT path, album_id FROM items ORDER BY path") if db else []:
            if _text(path).startswith(f"{folder}/"):
                found.setdefault(ident, []).append(_text(path))
    return list(found.values())


def albums_near(data_dir: Path, path: str) -> list[dict]:
    """The albums of a song, or those with songs inside a folder."""
    with _read(data_dir) as db:
        rows = db.execute("SELECT i.path, a.album, a.albumartist FROM items i JOIN albums a ON a.id = i.album_id") if db else []
        found = {(r["albumartist"], r["album"]) for r in rows if _text(r["path"]) == path or _text(r["path"]).startswith(f"{path}/")}
    return [{"albumartist": artist, "album": title} for artist, title in sorted(found)]


def near(data_dir: Path, path: str) -> dict:
    """What the album of a file says, for a song that comes from it. If it says nothing, its folders do: artist/album."""
    parts = path.split("/")[:-1]
    if len(parts) > 1 and videos.APART.fullmatch(parts[-1]):
        parts.pop()
    title, artist = parts[-1] if parts else None, parts[-2] if len(parts) > 1 else None
    with _read(data_dir) as db:
        for r in db.execute("SELECT i.path, i.title, i.artist, i.track, i.disc, a.album, a.albumartist, a.year, a.comp, a.mb_albumid, "
                            "(SELECT max(s.disc) FROM items s WHERE s.album_id = a.id AND s.format != 'Vídeo' HAVING min(s.disc) = max(s.disc)) AS only_disc FROM items i JOIN albums a ON a.id = i.album_id") if db else []:
            if _text(r["path"]) == path:
                whose = r["albumartist"] or r["artist"] or artist
                return {"album": r["album"] or title, "albumartist": whose, "artist": r["artist"] or (None if r["comp"] else whose),
                        "year": r["year"], "mb_albumid": r["mb_albumid"], "comp": bool(r["comp"]) or None, "disc": r["only_disc"] or None}
    return {}


def remembered(data_dir: Path, path: str) -> dict:
    """What the last reading of a song found in it, for when it cannot be read any more."""
    with _read(data_dir) as db:
        row = next((r for r in db.execute("SELECT * FROM items") if _text(r["path"]) == path), None) if db else None
    return _said(row) if row is not None else {}


def _said(row) -> dict:
    from . import tags
    row, fields = dict(row), {}
    for name in tags.FIELDS - {"cover"}:
        if not (value := row.get(name)):
            continue
        if name in tags.LIST_FIELDS:
            value = genres_of(value) if name == "genres" else [v for v in value.split(GENRES) if v]
        fields[name] = bool(value) if name == "comp" else value
    return {"fields": fields, "length": row.get("length") or 0, "album_id": row["album_id"]}


def swapped(library: Library, data_dir: Path, gone: list[str], came: list[str]) -> None:
    """Some songs have taken the place of others. Can be repeated."""
    if len(gone) == len(came):
        arrived.renamed(data_dir, list(zip(gone, came)))
    remove(library, data_dir, gone)
    back(library, data_dir, came)


def places(data_dir: Path) -> dict[str, dict]:
    """The number and album of each song, by its path."""
    with _read(data_dir) as db:
        return {_text(r["path"]): {"song": r["id"], "album": r["album_id"], "title": r["title"]} for r in db.execute("SELECT id, album_id, title, path FROM items")} if db else {}


def known_paths(data_dir: Path) -> set[str]:
    with _read(data_dir) as db:
        return {_text(r[0]) for r in db.execute("SELECT path FROM items")} if db else set()


def release_of(data_dir: Path, ident: int) -> tuple[str | None, str | None]:
    """The MusicBrainz identifiers of an album: release and release group."""
    with _read(data_dir) as db:
        row = db and db.execute("SELECT mb_albumid, mb_releasegroupid FROM albums WHERE id=?", [ident]).fetchone()
    return (row[0] or None, row[1] or None) if row else (None, None)


def song(data_dir: Path, ident: int) -> dict | None:
    with _read(data_dir) as db:
        row = db and db.execute("SELECT title, artist, album, length FROM items WHERE id=?", [ident]).fetchone()
    return dict(row) if row else None
