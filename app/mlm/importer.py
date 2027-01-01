"""Put an album in the library in one step, and take it out again.

The album is copied to a temporary folder inside the library, checked and renamed. The
journal says what was being done, so after a cut it is finished or removed.
"""

import errno
import secrets
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from . import addition, arrived, guard, index, tags, videos
from .audio import audio_range, decoded_md5, hash_range
from .editor import CannotEdit
from .intake import Rejected
from .folders import do, look, parents, trash_steps, turned
from .guard import TRASH, Library, OpenLibrary
from .names import VARIOUS, safe_file, safe_name, same_name, similar
from .store import Store
from .tags import UnsupportedFile

SOUNDS_TIME = 900  # of all the videos of an import: meanwhile nothing else is written


class NeedsPerson(Exception):
    """The album goes back to wait, saying why."""

    def __init__(self, reason: str, message: str = "", **data):
        super().__init__(reason)
        self.reason, self.message, self.data = reason, message, data


class ChangedSince(Exception):
    pass


@dataclass(frozen=True)
class Plan:
    artist: str
    album: str
    release: str | None
    files: list[tuple[str, str]]  # stored name, name in the library
    changes: dict[str, dict]
    films: list[dict]  # with the data they will have


def album_fields(track: dict) -> dict:
    return {k: track.get(k) for k in (
        "album", "albumartist", "albumartists", "albumartist_sort", "year", "mb_albumid",
        "mb_releasegroupid", "mb_albumartistids", "comp")}


def make_plan(data: dict, decision: dict) -> Plan:
    tracks = data["tracks"]
    changes = {}
    if decision["action"] == "candidate":
        chosen = next((c for c in data["candidates"] if c["release"] == decision["release"]), None)
        if chosen is None:
            raise NeedsPerson("choose_again")
        common = next(album_fields(t) for t in chosen["tracks"] if t)
        new = []
        for old, found in zip(tracks, chosen["tracks"], strict=True):
            changes[old["stored"]] = {k: v for k, v in (found or common).items() if k in tags.FIELDS}
            new.append({**old, **(found or common)})
        tracks = new
    for stored, words in data.get("words", {}).items():
        changes.setdefault(stored, {})["lyrics"] = words
    first = tracks[0]
    artists = {t["artist"] for t in tracks if t["artist"]}
    artist = first["albumartist"] or (artists.pop() if len(artists) == 1 else VARIOUS if artists else "")
    if not artist or not first["album"]:
        raise NeedsPerson("missing_data", "Faltan el artista o el álbum en las etiquetas")
    several = len({t["disc"] or 1 for t in tracks}) > 1
    files = name_files(data, tracks, several)
    if data.get("cover"):
        files.append((data["cover"]["stored"], "cover.jpg"))
    films = data.get("films", [])
    files += _as_they_are(films, [n for _, n in files])
    files += _as_they_are(data.get("extras", []), [n for _, n in files])
    common = album_fields(first)
    for f in films:
        changes[f["stored"]] = film_changes(f, {**common, "albumartist": artist})
    disc = only_disc(tracks)
    return Plan(artist, first["album"], first.get("mb_albumid") or None, files, changes, [
        {**f, "disc": f["disc"] or disc, **{k: v for k, v in common.items() if v}, **{k: v for k, v in changes.get(f["stored"], {}).items() if v}} for f in (tracks if first.get("video") else films)])


def _cover_from(data: dict, files) -> str | None:
    """Who had the cover that has been put, if nobody chose it."""
    return (data.get("cover") or {}).get("from") if "cover.jpg" in files else None


def only_disc(songs: list[dict]) -> int | None:
    """If all the songs are of the same disc, what comes out of a video is too."""
    found = {s.get("disc") for s in songs if not s.get("video")}
    return found.pop() if len(found) == 1 else None


def film_changes(film: dict, common: dict) -> dict:
    """A video says that it is of the album it goes with, or Music Assistant would put it apart. The rest, only if it says nothing."""
    if not film.get("editable"):
        return {}
    wanted = {k: v for k, v in common.items() if v}
    wanted |= {} if film["title"] else {"title": Path(film["name"]).stem}
    wanted |= {"artist": common["albumartist"]} if not film["artist"] and common.get("albumartist") else {}
    return {k: v for k, v in wanted.items() if film.get(k) != v}


def name_files(data: dict, tracks: list[dict], several: bool, taken: list[str] = ()) -> list[tuple[str, str]]:
    """Songs and lyrics, without repeating a name nor using one that is taken."""
    used, files, stems = {same_name(Path(n).stem) for n in taken}, [], {}
    for t in tracks:
        number = f"{t['track']:02d} " if t["track"] else ""
        if several and number:
            number = f"{t['disc'] or 1}-{number}"
        title = t["title"] or Path(t["name"]).stem
        stem = base = f"{number}{safe_name(title)}"
        n = 2
        while same_name(stem) in used:
            stem, n = f"{base} ({n})", n + 1
        used.add(same_name(stem))
        stems[t["stored"]] = stem
        files.append((t["stored"], stem + Path(t["stored"]).suffix))
    return files + [(x["stored"], stems[x["track"]] + ".lrc") for x in data.get("lyrics", []) if x["track"] in stems]


def _as_they_are(files: list[dict], taken: list[str]) -> list[tuple[str, str]]:
    """Videos, and what came out of the library and is not understood: with the name they had."""
    used, out = {same_name(n) for n in taken}, []
    for x in files:
        name = safe_file(x["name"])
        stem, suffix, n = Path(name).stem, Path(name).suffix, 1
        while same_name(name := f"{stem} ({n}){suffix}" if n > 1 else f"{stem}{suffix}") in used:
            n += 1
        used.add(same_name(name))
        out.append((x["stored"], name))
    return out


def retag(source: Path, target: Path, changes: dict) -> None:
    """Write tags in a private copy and check that nothing else changed."""
    shutil.copyfile(source, target)
    if not changes:
        return
    touched = tags.touched_keys(tags.open_media(target), changes)
    old, decoded = tags.snapshot(target), decoded_md5(target)
    audio = hash_range(target, *audio_range(target))
    tags.apply_changes(target, changes)
    new = tags.snapshot(target, has_cover=changes.get("cover", True) is not None)
    lost = sorted({k for k, _ in (old - new) + (new - old) if k not in touched})
    if lost:
        raise NeedsPerson("tags_at_risk", f"Se perderían etiquetas: {', '.join(lost)}")
    if hash_range(target, *audio_range(target)) != audio or decoded_md5(target) != decoded:
        raise NeedsPerson("tags_at_risk", "Escribir las etiquetas alteraría el audio")


class NoRoomHere(Exception):
    """In Home Assistant, not in the library. Nothing has changed."""


class Importer:
    def __init__(self, library: Library, data_dir: Path, store: Store, reserved: int = 0):
        self.library, self.data_dir, self.store, self.reserved = library, Path(data_dir), store, reserved

    def _room(self, needed: int) -> None:
        """Never fill the disk Home Assistant lives on."""
        if shutil.disk_usage(self.data_dir).free - needed < self.reserved:
            raise NoRoomHere

    # --- Importing

    def run(self, item: dict) -> None:
        if item["decision"]["action"] == "complete":
            return self._complete(item)
        plan = make_plan(item["data"], item["decision"])
        with self.library.opened() as lib:
            artist, album = self._destination(lib, plan, item)
        out, files, sounds = self._prepare(item, plan.files, plan.changes, plan.films)

        with self.library.opened() as lib:
            record = {
                "kind": "import", "temp": f"{index.TEMP_PREFIX}{secrets.token_hex(8)}",
                "artist": artist, "folder": f"{artist}/{album}", "files": files,
                "new_artist": not lib.is_dir(artist), "title": f"{plan.artist} - {plan.album}", **sounds, "cover_from": _cover_from(item["data"], files),
            }
            if path := item["decision"].get("replace"):
                record["replaces"] = self._replaced(lib, path)
                # Songs loose in the folder of the artist: that whole folder leaves.
                record["new_artist"] |= same_name(path) == same_name(artist)
            if lib.exists(record["folder"]) and same_name(record["folder"]) != same_name(path or ""):
                raise NeedsPerson("duplicate")
            self.store.journal(item["id"], record)
            guard.checkpoint("journal")
            try:
                self._copy(lib, out, record)
                for step in record["replaces"]["steps"] if path else []:
                    do(lib, step)  # the old one leaves when the new one is already there, checked
                if record["new_artist"]:
                    lib.mkdir(artist)
                lib.rename_new(record["temp"], record["folder"])
            except (FileExistsError, CannotEdit) as err:
                self._revert(lib, record)
                self._close(item["id"])
                raise NeedsPerson("duplicate") from err
        self._finish(item["id"], record)

    def _replaced(self, lib: OpenLibrary, path: str) -> dict:
        """The album that goes to the trash. Only if its folder has nothing else."""
        if not lib.is_dir(path):
            raise NeedsPerson("folder_gone")
        groups = index.groups_in(self.data_dir, path)
        if len(groups) != 1:
            raise NeedsPerson("shared_folder")
        seen = look(self.library, self.data_dir, "delete", path)
        entry, steps = trash_steps(lib, path)
        return {"path": path, "steps": steps, "trash": entry, "groups": groups, "edit": self.store.new_id(),
                "details": [{k: seen[k] for k in ("action", "from", "to", "files", "size")}]}

    def _prepare(self, item: dict, names: list[tuple[str, str]], changes: dict, films: list[dict], present: list[str] = ()) -> tuple[Path, dict, dict]:
        """The files as they will be in the library, still outside it."""
        folder = self.store.staging(item["id"])
        out = folder / "out"
        shutil.rmtree(out, ignore_errors=True)
        self._room(sum((folder / "in" / stored).stat().st_size for stored, _ in names))
        out.mkdir()
        try:
            return self._made(item, folder, names, changes, films, present)
        except Exception:
            shutil.rmtree(out, ignore_errors=True)  # it may be the space that is missing
            raise

    def _made(self, item: dict, folder: Path, names: list[tuple[str, str]], changes: dict, films: list[dict], present: list[str]) -> tuple[Path, dict, dict]:
        out, stored_films = folder / "out", {f["stored"] for f in films}
        try:
            for stored, name in names:
                try:
                    retag(folder / "in" / stored, out / name, changes.get(stored, {}))
                except (NeedsPerson, UnsupportedFile, subprocess.TimeoutExpired):
                    if stored not in stored_films:
                        raise
                    shutil.copyfile(folder / "in" / stored, out / name)  # a video with an unusual structure goes as it is
        except UnsupportedFile as err:
            raise NeedsPerson("tags_at_risk", str(err)) from err
        sounds = self._sounds(folder, dict(names), films, present) if item["data"].get("extract") and films else {}
        return out, {name: hash_range(out / name) for name in [*(name for _, name in names), *sounds.get("extracted", [])]}, sounds

    def _sounds(self, folder: Path, names: dict[str, str], films: list[dict], present: list[str]) -> dict:
        """The sound of the videos, in songs. If one cannot be taken out, the album does not stop for that."""
        from . import convert
        used, made, failed = {same_name(n) for n in (*names.values(), *present)}, [], []
        work, end = folder / "sound", time.monotonic() + SOUNDS_TIME
        for f in films:
            name = names[f["stored"]]
            source = folder / "out" / name
            shutil.rmtree(work, ignore_errors=True)
            work.mkdir()
            try:
                if time.monotonic() > end:
                    raise CannotEdit("no_time")
                self._room(min(source.stat().st_size, convert.SOUND))
                room = min(convert.LARGEST, shutil.disk_usage(work).free - self.reserved)
                sure = {k: f[k] for k in ("title", "artist", "artists", "album", "albumartist", "albumartists", "year", "track", "disc", "genres", "mb_albumid", "comp") if f.get(k)}
                with convert.until(end):
                    new = convert.make(source, videos.DEMUXERS[Path(f["stored"]).suffix], name, work, room, film=True, sure=sure)
                stem, n = Path(name).stem, 1
                while same_name(song := f"{stem} ({n}).{new['to']}" if n > 1 else f"{stem}.{new['to']}") in used:
                    n += 1
                used.add(same_name(song))
                shutil.move(new["out"], folder / "out" / song)
                made.append(song)
            except NoRoomHere:
                failed.append({"name": f["name"], "reason": "no_space_here"})
            except (CannotEdit, UnsupportedFile, Rejected, subprocess.TimeoutExpired) as err:
                late = time.monotonic() > end
                failed.append({"name": f["name"], "reason": "no_time" if late else getattr(err, "reason", "failed")})
        shutil.rmtree(work, ignore_errors=True)
        (folder / "out" / "cover").unlink(missing_ok=True)
        return {"extracted": made, "not_extracted": failed}

    @staticmethod
    def _copy(lib: OpenLibrary, out: Path, record: dict) -> None:
        lib.mkdir(record["temp"])
        for name, digest in record["files"].items():
            lib.copy_in(out / name, f"{record['temp']}/{name}")
            if lib.digest(f"{record['temp']}/{name}") != digest:
                raise OSError("lo escrito no coincide con lo esperado")

    def _destination(self, lib: OpenLibrary, plan: Plan, item: dict) -> tuple[str, str]:
        """Folder names, reusing the artist folder. Any doubt about duplicates goes to a person."""
        wanted, title = safe_name(plan.artist), safe_name(plan.album)
        same = [n for n in lib.list() if same_name(n) == same_name(wanted)]
        artist = wanted if wanted in same or not same else same[0]
        if same and not lib.is_dir(artist):
            raise NeedsPerson("duplicate", "Ya existe algo que no es una carpeta con el nombre del artista")
        there = {same_name(n): n for n in lib.list(artist)} if same else {}

        found = index.duplicates(self.data_dir, plan.artist, plan.album, plan.release)
        if there.get(same_name(title)):
            path = f"{artist}/{there[same_name(title)]}"
            if path not in [d["path"] for d in found]:
                found.append({"path": path, "album": plan.album, "albumartist": plan.artist,
                              "tracks": None, "formats": [], "year": None, "folders": 1})
        decision = item["decision"]
        accepted = decision.get("accepted", []) if decision.get("keep_both") or decision.get("replace") else []
        if any(d["path"] not in accepted for d in found):
            raise NeedsPerson("duplicate", duplicates=found)
        there = {k: n for k, n in there.items() if f"{artist}/{n}" != decision.get("replace")}
        name, n = title, 2
        while same_name(name) in there:
            name, n = f"{title} [{n}]", n + 1
        return artist, name

    def _close(self, ident: str) -> None:
        with self.store.change() as db:
            self.store.close(db, ident)

    def _finish(self, ident: str, record: dict) -> None:
        """After the rename. Can be repeated."""
        audio = [f"{record['folder']}/{n}" for n in record["files"] if not n.endswith((".lrc", ".jpg"))]
        def note():
            if record["kind"] == "complete":
                index.add_songs(self.library, self.data_dir, record["folder"], audio)
                return
            if old := record.get("replaces"):
                index.remove(self.library, self.data_dir, old["groups"][0])
            arrived.came(self.data_dir, audio, ident)
            index.add_album(self.library, self.data_dir, audio)
        index.keep_up(self.store, note)
        guard.checkpoint("indexed")
        item = self.store.get(ident)
        who = item["decision"].get("user") or item["user"], item["decision"].get("user_name") or item["user_name"]
        kept = {k: item["data"].get(k) for k in ("files", "tracks", "films", "ignored")}
        kept |= {k: record.get(k, []) for k in ("extracted", "not_extracted")}
        kept["owners"] = item["data"].get("undone") or [item["user"]]
        if skipped := record.get("skipped"):
            kept["ignored"] = [*(kept["ignored"] or []), *(t["name"] for t in [*kept["tracks"], *(kept["films"] or [])] if t["stored"] in skipped)]
            kept |= {k: [t for t in kept[k] or [] if t["stored"] not in skipped] for k in ("tracks", "films")}
        with self.store.change() as db:
            self.store.update(ident, db, state="done", reason=None, message=None, title=record["title"],
                              data={**kept, "imported": record})
            if old := record.get("replaces"):
                self.store.create_edit(old["edit"], *who, f"{old['path']}", {"kind": "folder", "action": "delete", "path": old["path"]}, db)
                self.store.update_edit(old["edit"], db, state="done", record={
                    "action": "delete", **{k: old[k] for k in ("steps", "groups", "details", "trash")}})
                self.store.log(*who, "trashed", old["path"], f"Sustituido por {record['title']}", db, ref=f"cambio/{old['edit']}")
            self.store.log(*who, "completed" if record["kind"] == "complete" else "imported", record["title"], record["folder"] + (f"\nCarátula de {record['cover_from']}" if record.get("cover_from") else ""), db)
            self.store.close(db, ident)

    def _revert(self, lib: OpenLibrary, record: dict) -> None:
        """Remove what an unfinished import left. Only touches names from the journal."""
        if lib.is_dir(record["temp"]):
            for name in record["files"]:
                lib.unlink(f"{record['temp']}/{name}")
            lib.rmdir_if_empty(record["temp"])
        if record["new_artist"] and lib.is_dir(record["artist"]):
            lib.rmdir_if_empty(record["artist"])
        for step in reversed(record["replaces"]["steps"] if record.get("replaces") else []):
            try:
                if step["do"] == "move" and lib.exists(step["to"]):
                    for made in parents(lib, step["path"]):
                        do(lib, made)
                do(lib, turned(step))
            except (CannotEdit, FileExistsError):
                pass  # emptied, or its place is taken: it stays in the trash

    # --- Adding songs to an album that is already there

    def _complete(self, item: dict) -> None:
        """Copy apart, check, and only then move each file in. Never replaces one."""
        data, decision = item["data"], item["decision"]
        path = decision["path"]
        shown = next((d for d in data.get("duplicates", []) if d["path"] == path), None)
        if shown is None:
            raise NeedsPerson("duplicate")
        with self.library.opened() as lib:
            present, there = self._songs_there(lib, path, shown["album"])
        common = {k: addition.usual(there, k) for k in addition.ALBUM_FIELDS}
        _, films = addition.parted(data)
        songs = [] if data["tracks"][0].get("video") else addition.described(data, common["mb_albumid"])
        repeated = addition.clashes(there, songs) + addition.taken(present, films)
        if any(c["stored"] not in decision.get("skipped", []) for c in repeated):
            raise NeedsPerson("already_there", clashes={"target": path, "songs": repeated})
        skipped = [c["stored"] for c in repeated]
        songs, films = ([s for s in some if s["stored"] not in skipped] for some in (songs, films))
        if not songs and not films:
            raise NeedsPerson("nothing_new")

        changes = {s["stored"]: self._changes(item["id"], s, there, common) for s in songs}
        changes |= {f["stored"]: film_changes(f, common) for f in films}
        for stored in changes.keys() & data.get("words", {}).keys():
            changes[stored]["lyrics"] = data["words"][stored]
        several = any((s.get("disc") or 1) > 1 for s in (*there, *songs))
        names = name_files(data, songs, several, present)
        if data.get("cover") and not {Path(n).stem.lower() for n in present} & addition.COVER_STEMS:
            names.append((data["cover"]["stored"], "cover.jpg"))
        names += _as_they_are(films, [*present, *(n for _, n in names)])
        names += _as_they_are(data.get("extras", []), [*present, *(n for _, n in names)])
        out, files, sounds = self._prepare(item, names, changes, [
            {**f, "disc": f["disc"] or only_disc(there), **{k: v for k, v in common.items() if v}, **{k: v for k, v in changes[f["stored"]].items() if v}} for f in films], present)

        with self.library.opened() as lib:
            record = {
                "kind": "complete", "temp": f"{index.TEMP_PREFIX}{secrets.token_hex(8)}", "moving": False,
                "artist": path.split("/")[0], "folder": path, "files": files, "new_artist": False,
                "skipped": skipped, **sounds, "title": f"{common['albumartist'] or shown['albumartist']} - {common['album']}", "cover_from": _cover_from(data, files),
            }
            if not lib.is_dir(path):
                raise NeedsPerson("folder_gone")
            self.store.journal(item["id"], record)
            guard.checkpoint("journal")
            self._copy(lib, out, record)
            record["moving"] = True
            self.store.journal(item["id"], record)
            guard.checkpoint("journal")
            try:
                self._move_in(lib, record)
            except FileExistsError as err:
                self._take_back(lib, record)
                self._close(item["id"])
                raise NeedsPerson("name_taken") from err
            except OSError as err:
                if err.errno != errno.EOPNOTSUPP:
                    raise
                self._take_back(lib, record)
                self._close(item["id"])
                raise NeedsPerson("not_supported") from err
        self._finish(item["id"], record)

    def _songs_there(self, lib: OpenLibrary, path: str, album: str) -> tuple[list[str], list[dict]]:
        """Everything in the folder, and the songs of that album, read from the files themselves."""
        if not lib.is_dir(path):
            raise NeedsPerson("folder_gone")
        if index.folders_of(self.data_dir, path) > 1:
            raise NeedsPerson("several_folders")
        present = lib.list(path)
        songs = []
        for name in present:
            if Path(name).suffix.lower() in addition.AUDIO:
                try:
                    with lib.reading(f"{path}/{name}") as file:
                        if videos.is_video(file, name):
                            continue
                        songs.append(addition.read_song(file, name))
                except UnsupportedFile as err:
                    self.library.require_readable()  # or it may be the network
                    raise NeedsPerson("unreadable", name) from err
        songs = [s for s in songs if s["album"] is None or similar(s["album"]) == similar(album)]
        if not songs and any(videos.is_video(self.library.root / path / n) for n in present):  # an album of videos
            known = index.near(self.data_dir, next(f"{path}/{n}" for n in present if videos.is_video(self.library.root / path / n)))
            return present, [{**dict.fromkeys((*addition.ALBUM_FIELDS, *addition.SONG_FIELDS, *addition.TOTALS)), "name": "", "album": album, "albumartist": known.get("albumartist"), "year": known.get("year")}]
        if not any(s["album"] for s in songs):
            raise NeedsPerson("folder_gone")
        return present, songs

    def _changes(self, ident: str, song: dict, there: list[dict], common: dict) -> dict:
        wanted = dict(common)
        if song["release"]:
            wanted |= {k: song.get(k) for k in addition.SONG_FIELDS if song.get(k)}
        elif song.get("mb_albumid") != common["mb_albumid"]:
            wanted["mb_releasetrackid"] = None  # it belongs to another edition
        same_disc = [s for s in there if (s.get("disc") or 1) == (song.get("disc") or 1) and s["tracktotal"]]
        discs = [s for s in there if s["disctotal"]]
        if same_disc:
            wanted["tracktotal"] = addition.usual(same_disc, "tracktotal")
        if discs:
            wanted["disctotal"] = addition.usual(discs, "disctotal")
        now = addition.read_song(self.store.staging(ident) / "in" / song["stored"])
        return {k: v for k, v in wanted.items() if (v or None) != now[k]}

    @staticmethod
    def _move_in(lib: OpenLibrary, record: dict) -> None:
        """Can be repeated: each file is in one place or in the other."""
        for name in record["files"]:
            if lib.exists(f"{record['temp']}/{name}"):
                lib.rename_new(f"{record['temp']}/{name}", f"{record['folder']}/{name}")
        lib.rmdir_if_empty(record["temp"])

    def _take_back(self, lib: OpenLibrary, record: dict) -> None:
        """Leave the album as it was. Only removes files that this import moved in."""
        for name, digest in record["files"].items():
            path = f"{record['folder']}/{name}"
            if record["moving"] and not lib.exists(f"{record['temp']}/{name}") and lib.exists(path) \
                    and lib.digest(path) == digest:
                lib.unlink(path)
        self._revert(lib, record)

    def _recover_complete(self, ident: str, record: dict) -> None:
        with self.library.opened() as lib:
            def whole(folder, name):
                path = f"{folder}/{name}"
                return lib.exists(path) and lib.digest(path) == record["files"][name]
            # Once every song was copied and checked, going on is safe.
            finish = record["moving"] and lib.is_dir(record["folder"])
            for name in record["files"]:
                if not finish:
                    break
                inside = whole(record["folder"], name)
                if inside and lib.exists(f"{record['temp']}/{name}"):
                    lib.unlink(f"{record['temp']}/{name}")  # cut between linking and removing
                elif not inside:
                    finish = whole(record["temp"], name) and not lib.exists(f"{record['folder']}/{name}")
            if finish:
                self._move_in(lib, record)
            else:
                self._take_back(lib, record)
        if finish:
            self._finish(ident, record)
        else:
            self._close(ident)

    # --- Undoing

    def undo(self, item: dict, record: dict | None = None) -> None:
        """Move the album from the library back to the waiting list. Can be repeated."""
        ident = item["id"]
        if record is None:
            record = {**item["data"]["imported"], "kind": "undo",
                      "temp": f"{index.TEMP_PREFIX}{secrets.token_hex(8)}"}
            with self.library.opened() as lib:
                self._room(sum(lib.stat(path).st_size for n in record["files"] if lib.exists(path := f"{record['folder']}/{n}")))
        back = self.store.staging(ident) / "up"
        back.mkdir(parents=True, exist_ok=True)
        listed = []
        with self.library.opened() as lib:
            for n, (name, digest) in enumerate(list(record["files"].items())):
                if name in record.get("extracted", []) and not record.get("gone") and not (back / f"{n:04d}").exists() \
                        and not any(lib.exists(f"{record[k]}/{name}") for k in ("folder", "temp")):
                    continue  # somebody has deleted a song made of a video: it can be made again
                if not record.get("gone"):
                    self._recover(lib, record, name, digest, back / f"{n:04d}")
                if name in record.get("extracted", []):  # it can be made again
                    continue
                listed.append({"stored": f"{n:04d}", "name": name, "size": (back / f"{n:04d}").stat().st_size})
            self.store.journal(ident, record)
            guard.checkpoint("journal")
            if lib.is_dir(record["folder"]) and not record.get("gone"):
                if set(lib.list(record["folder"])) == set(record["files"]) and not lib.exists(record["temp"]):
                    lib.rename_new(record["folder"], record["temp"])  # disappears at once
                else:
                    for name, digest in record["files"].items():
                        path = f"{record['folder']}/{name}"
                        if lib.exists(path):
                            if lib.digest(path) != digest:
                                raise ChangedSince(path)
                            lib.unlink(path)
                    lib.rmdir_if_empty(record["folder"])
            if record.get("replaces"):
                # From here on what is in that folder may be the old album.
                record["gone"] = True
                self.store.journal(ident, record)
                guard.checkpoint("journal")
            self._revert(lib, record)
            old = record.get("replaces")
            back = old and lib.is_dir(old["path"]) and not lib.exists(old["steps"][-1]["to"])
        audio = [f"{record['folder']}/{n}" for n in record["files"]]
        def note():
            arrived.went(self.data_dir, ident)
            index.remove(self.library, self.data_dir, audio)
            if back:
                index.restore(self.library, self.data_dir, old["groups"])
        index.keep_up(self.store, note)
        guard.checkpoint("indexed")
        who = item["decision"].get("user"), item["decision"].get("user_name")
        with self.store.change() as db:
            self.store.update(ident, db, state="queued", reason=None, message=None,
                              data={"files": listed, "undone": item["data"].get("owners") or [item["user"]],
                                    **({"extract": True} if record.get("extracted") or record.get("not_extracted") else {})}, decision={})
            self.store.log(*who, "undone", item["title"], record["folder"], db)
            if back:
                self.store.update_edit(old["edit"], db, state="undone")
            self.store.close(db, ident)

    @staticmethod
    def _recover(lib: OpenLibrary, record: dict, name: str, digest: str, target: Path) -> None:
        """Have a checked copy out of the library before deleting anything in it."""
        for folder in (record["folder"], record["temp"]):
            if lib.exists(f"{folder}/{name}"):
                lib.copy_out(f"{folder}/{name}", target)
                break
        if not target.exists() or hash_range(target) != digest:
            target.unlink(missing_ok=True)
            raise ChangedSince(name)

    # --- Discarding what came out of the library: to the trash, never straight to nothing

    def discard(self, item: dict) -> None:
        ident, data = item["id"], item["data"]
        if data.get("tracks"):
            where, tracks = self.store.staging(ident) / "in", data["tracks"]
            first = tracks[0]
            names = name_files(data, tracks, len({t["disc"] or 1 for t in tracks}) > 1)
            if data.get("cover"):
                names.append((data["cover"]["stored"], "cover.jpg"))
            names += _as_they_are([*data.get("films", []), *data.get("extras", [])], [n for _, n in names])
            path = f"{safe_name(first['albumartist'] or first['artist'] or VARIOUS)}/{safe_name(first['album'] or 'Álbum sin título')}"
        else:  # it could not be analysed again: with the names it had
            where, names = self.store.staging(ident) / "up", [(f["stored"], safe_file(f["name"])) for f in data["files"]]
            path = f"{VARIOUS}/{safe_name(item['title'] or 'Álbum sin título')}"
        with self.library.opened() as lib:
            entry, steps = trash_steps(lib, path)
            record = {"kind": "discard", "temp": f"{index.TEMP_PREFIX}{secrets.token_hex(8)}", "artist": "", "new_artist": False,
                      "files": {name: hash_range(where / stored) for stored, name in names}, "folder": path, "trash": entry, "steps": steps,
                      "size": sum((where / stored).stat().st_size for stored, _ in names), "edit": self.store.new_id()}
            self.store.journal(ident, record)
            guard.checkpoint("journal")
            lib.mkdir(record["temp"])
            for stored, name in names:
                lib.copy_in(where / stored, f"{record['temp']}/{name}")
                if lib.digest(f"{record['temp']}/{name}") != record["files"][name]:
                    raise OSError("lo escrito no coincide con lo esperado")
            for step in steps[:-1]:
                do(lib, step)
            lib.rename_new(record["temp"], steps[-1]["to"])
        self._discarded(ident, record)

    def _discarded(self, ident: str, record: dict) -> None:
        item = self.store.get(ident)
        who = item["decision"]["user"], item["decision"]["user_name"]
        songs = [f"{record['folder']}/{n}" for n in record["files"] if Path(n).suffix.lower() in {*tags.TYPES, *videos.KINDS}]
        with self.store.change() as db:
            self.store.update(ident, db, state="discarded", reason=None, message=None, data={"files": item["data"]["files"]})
            self.store.create_edit(record["edit"], *who, record["folder"], {"kind": "folder", "action": "delete", "path": record["folder"]}, db)
            self.store.update_edit(record["edit"], db, state="done", record={
                "action": "delete", "steps": record["steps"], "groups": [songs], "trash": record["trash"],
                "details": [{"action": "delete", "from": record["folder"], "to": TRASH, "files": len(record["files"]), "size": record["size"]}]})
            self.store.log(*who, "trashed", record["folder"], None, db, ref=f"cambio/{record['edit']}")
            self.store.close(db, ident)

    def _recover_discard(self, ident: str, record: dict) -> None:
        with self.library.opened() as lib:
            done = lib.exists(record["steps"][-1]["to"])
            if not done:
                self._revert(lib, record)
                for step in reversed(record["steps"][:-1]):
                    do(lib, turned(step))
        if done:
            self._discarded(ident, record)
        else:
            self._close(ident)  # still in its turn: it will be tried again

    # --- After a cut

    def recover(self) -> None:
        for ident, record in self.store.pending():
            if record["kind"] in ("edit", "folder"):
                continue
            item = self.store.get(ident)
            if record["kind"] == "discard":
                self._recover_discard(ident, record)
                continue
            if record["kind"] == "undo":
                self.undo(item, record)
                continue
            if record["kind"] == "complete":
                self._recover_complete(ident, record)
                continue
            with self.library.opened() as lib:
                published = not lib.exists(record["temp"]) and all(
                    lib.exists(f"{record['folder']}/{n}") and lib.digest(f"{record['folder']}/{n}") == d
                    for n, d in record["files"].items()) and (
                    not record.get("replaces") or lib.exists(record["replaces"]["steps"][-1]["to"]))
                if not published:
                    self._revert(lib, record)
            if published:
                self._finish(ident, record)
            else:
                self._close(ident)  # still in its turn: it will be tried again
