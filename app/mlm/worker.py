"""The only process that writes in the library. Does one thing at a time."""

import errno
import logging
import os
import shutil
import signal
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from . import activity, addition, arrived, identify, images, index, intake, online, pace, problems, repair, songs, tags
from .guard import Library, LibraryUnavailable, UnsafePath, writer_lock
from .editor import CannotEdit, Editor
from .folders import Folders
from .jobs import Jobs
from .importer import ChangedSince, Importer, NeedsPerson, NoRoomHere, retag
from .intake import Limits, Rejected
from .services import Services
from .settings import Settings
from .store import GROUPS, WAITING_PER_PERSON, Store
from .tags import UnsupportedFile

log = logging.getLogger("mlm.worker")
RETRY = 30
CHECK = 1  # seconds in a row looking for songs that cannot be read
REPAIR_TRIES = 3
EDIT_TRIES = 5
MAX_WAITS = 20  # for a service that asks to go slower, before importing without its lyrics
MAX_FAILED = 3
PAUSES = (60, 60, 120, 180, 180)  # between searches when a service is down: some ten minutes. beets already insists for half a minute each time


def _said(path: str) -> bool:
    """Whether its name can be written down. Those that are not in UTF-8 cannot be used from here."""
    try:
        return bool(path.encode())
    except UnicodeEncodeError:
        return False


class Worker:
    def __init__(self, library: Library, data_dir: Path, settings: Settings):
        self.library, self.data_dir, self.settings = library, Path(data_dir), settings
        self.store = Store(data_dir)
        self.services = Services(data_dir, self.store)
        pace.setup(data_dir)
        self.importer = Importer(library, data_dir, self.store, settings.reserved_space)
        self.editor = Editor(library, data_dir, self.store, lyrics_files=settings.lyrics_files,
                             reserved=settings.reserved_space)
        self.folders = Folders(library, data_dir, self.store, settings.reserved_space)
        vault = Library(settings.backup_path, library.require_mount, "la carpeta de las copias") if settings.backup_path else None
        self.jobs = Jobs(library, vault, self.store, settings, self.editor)
        self.checking = None  # the songs that are still to be looked at
        self.next_index = self.next_expiry = self.next_recovery = 0.0
        self.failed_recoveries, self.just_read, self.searched, self.dated = 0, False, False, False

    @contextmanager
    def exclusive(self):
        with writer_lock(self.data_dir):
            if self.store.meta("indexing"):  # it was cut while reading
                self.store.set_meta("refresh", True)
            self.store.drop_retired()
            yield self

    def run(self) -> None:
        with self.exclusive():
            stop = []
            signal.signal(signal.SIGTERM, lambda *a: stop.append(1))
            threading.Thread(target=self._heartbeat, daemon=True).start()
            threading.Thread(target=self._watch, daemon=True).start()
            while not stop and os.getppid() != 1:
                try:
                    busy = self.step()
                except Exception:
                    log.exception("fallo inesperado")
                    busy = False
                if not busy:
                    time.sleep(1)

    def _heartbeat(self) -> None:
        while True:
            try:
                self.store.set_meta("alive", time.time())
            except Exception:
                log.exception("no se ha podido anotar que sigue en marcha")
            time.sleep(10)

    def _watch(self) -> None:
        """People are told at once that the library is gone, even while a service is being waited for.
        Apart from the heartbeat: a folder of the network may take long to answer."""
        while True:
            time.sleep(5)
            try:
                self._library_state()
            except Exception:
                log.exception("no se pudo comprobar la biblioteca")

    # --- One step. Returns whether it did something, so there may be more to do.

    def step(self) -> bool:
        self.store.clean_staging()
        if time.monotonic() >= self.next_expiry:
            self.next_expiry = time.monotonic() + 3600
            self.store.expire_edits(self.settings.undo_days)
            shutil.rmtree(self.data_dir / "convert", ignore_errors=True)
            self.store.drop_repairs()
            self.jobs.clean()
        readable, writable = self._library_state()
        if writable and self.store.pending() and time.monotonic() >= self.next_recovery:
            try:
                for ident, record in self.store.pending():
                    if record["kind"] in ("edit", "folder"):
                        self._recover_edit(ident, record)
                self.importer.recover()
            except ChangedSince:
                self._undo_failed()
            except Exception as err:
                self.failed_recoveries += 1
                if isinstance(err, (LibraryUnavailable, OSError)) and self.failed_recoveries < 5:
                    log.warning("no se pudo terminar lo que quedó a medias: %s", err)
                    return False
                # Nothing else is written until it is finished, but the rest goes on and people are told.
                log.exception("no se pudo terminar lo que quedó a medias")
                self.next_recovery = time.monotonic() + RETRY
                self.store.set_meta("stuck", type(err).__name__)
            else:
                self.failed_recoveries = 0
                if self.store.meta("stuck"):
                    self.store.set_meta("stuck", None)
                return True
        if readable and self.store.meta("others") is None:  # until 0.1.0.dev3 they were not counted
            self.store.set_meta("others", index.count_music(self.library.root)[1])
        if readable and not self.dated and index.path_of(self.data_dir).exists():  # until 0.1.0.dev13 it was not noted
            self.dated = True
            if arrived.wanted(self.data_dir):
                index.dates(self.library, self.data_dir)
        if readable and self._index_wanted() and not self.just_read:
            self.just_read = True
            return self._index()
        # Writing needs the library, its index, and nothing left half done. It goes first:
        # a person has already decided, and MusicBrainz may take long to answer.
        if writable and index.path_of(self.data_dir).exists() and not self.store.pending() \
                and (self._edit() or self._fetch() or self._write() or self.jobs.write_step()):
            return True
        if self.just_read:  # between two readings, what people have already decided is written
            self.just_read = False
            if readable and self._index_wanted():
                return True
        # Both take long, so they take turns. What is asked again goes last: a service that does not answer keeps nobody waiting.
        def grouped():
            return writable and index.path_of(self.data_dir).exists() and not self.store.pending() and self._edit(grouped=True) \
                or not self.store.pending() and (self.jobs.read_step() or self.jobs.copy_step())  # nothing half done may get into a copy
        search = lambda: self._lookup() or readable and self._repair() or self._analyse()  # noqa: E731
        self.searched = not self.searched
        if (search() or grouped()) if self.searched else (grouped() or search()):
            return True
        self.store.search_again()
        return self._analyse(again=True) or readable and self._check()

    def _library_state(self) -> tuple[bool, bool]:
        status = {"ok": True, "readable": True, "error": None}
        try:
            self.library.require_readable()
        except LibraryUnavailable as err:
            status = {"ok": False, "readable": False, "error": str(err)}
        else:
            try:
                self.library.require_writable()
            except LibraryUnavailable as err:
                status = {"ok": False, "readable": True, "error": str(err)}
        if self.store.meta("library") != status:
            self.store.set_meta("library", status)
        return status["readable"], status["ok"]

    # --- Index

    def _index_wanted(self) -> bool:
        if time.monotonic() < self.next_index:
            return False
        return not index.path_of(self.data_dir).exists() or bool(self.store.meta("refresh")) \
            or (self.store.meta("index") or {}).get("format") != index.FORMAT

    def _index(self) -> bool:
        self.store.set_meta("indexing", True)
        self.store.set_meta("refresh", False)  # before reading: who asks from now on wants another reading
        try:
            log.info("empieza a leer la biblioteca")
            result = index.build_index(self.library, self.data_dir, self._tell_reading)
            self.store.remember(result.pop("lost"))
            self.store.set_meta("others", result["others"])
            log.info("biblioteca leída: %s álbumes y %s canciones, de %s archivos de música, en %s s",
                     *(result.get(k) for k in ("albums", "songs", "files", "seconds")))
            self.store.set_meta("index", result)
            self.store.set_meta("check", True)
            self.checking = None
            return True
        except Exception as err:
            log.exception("no se pudo crear el índice")
            self.store.set_meta("index", {**(self.store.meta("index") or {}), "error": type(err).__name__})
            self.store.set_meta("refresh", True)
            self.next_index = time.monotonic() + 300
            return False
        finally:
            self.store.set_meta("indexing", False)

    def _tell_reading(self, done: int, total: int) -> None:
        if done == 0:
            log.info("hay %s archivos de música", total)
        self.store.set_meta("indexing", {"done": done, "total": total})

    # --- Songs that cannot be read

    def _check(self) -> bool:
        """Look for them a little at a time, when there is nothing else to do. Those that have not changed are not opened again."""
        if self.store.check_wanted() or self.checking is None:
            # Something may have been moved half way, or the application may have been stopped: it begins again.
            if not self.store.check_wanted() and not self.store.meta("checking"):
                return False
            self.store.set_meta("checking", {"done": 0, "total": 0})
            self.store.set_meta("check", False)
            there, known = {p: at for p, at in problems.every(self.library) if _said(p)}, self.store.checked()
            self.library.require_readable()  # without it, they would all seem to be gone
            self.store.forget_checked(set(known) - set(there))
            self.checking = [[(p, seen) for p, seen in there.items() if known.get(p) != seen], 0]
        left, done = self.checking
        until, found = time.monotonic() + CHECK, []
        while done < len(left) and time.monotonic() < until:
            path, seen = left[done]
            done += 1
            problem = problems.look(self.library, path)
            if not problem or problem["cause"] != "gone":
                found.append((path, seen, problem))
        self.checking[1] = done
        self.library.require_readable()  # if it has gone meanwhile, what has been found may not be true
        self.store.note_checked(found)
        more = done < len(left)
        self.store.set_meta("checking", {"done": done, "total": len(left)} if more else None)
        if not more:
            self.checking = None
            if number := self.store.count_problems():
                log.info("hay %s archivos que no se pueden leer", number)
        return True

    def _repair(self) -> bool:
        """Prepare a song to take the place of another. Nothing changes in the library."""
        asked = self.store.next_repair()
        if asked is None:
            return False
        ident, asked["data"] = asked["id"], {**asked["data"], "tries": asked["data"].get("tries", 0) + 1}
        if asked["data"]["tries"] > REPAIR_TRIES:  # it may be what stops the application
            self.store.update_repair(ident, state="failed", reason="failed", was="queued")
            shutil.rmtree(repair.folder(self.data_dir, ident), ignore_errors=True)
            return True
        self.store.update_repair(ident, data=asked["data"], was="queued")
        try:
            made = repair.prepare(self.library, self.data_dir, self.settings.reserved_space, asked, self.store.remembered(asked["path"]))
            self.store.update_repair(ident, state="ready", reason=None, data={**asked["data"], **made}, was="queued")
        except repair.Hopeless as err:
            problem = problems.look(self.library, asked["path"]) or {}
            self.store.update_repair(ident, state="hopeless", reason=str(err), data={**asked["data"], **problem}, was="queued")
        except CannotEdit as err:
            self.store.update_repair(ident, state="failed", reason=err.reason, was="queued")
        except Exception:
            log.exception("no se pudo preparar la reparación")
            self.store.update_repair(ident, state="failed", reason="failed", was="queued")
        if (self.store.get_repair(ident) or {}).get("state") != "ready":
            shutil.rmtree(repair.folder(self.data_dir, ident), ignore_errors=True)
        return True

    # --- Analysing and identifying: only reads

    def _analyse(self, again: bool = False) -> bool:
        item = self.store.next(("queued", "joining"), again)
        if item is None:
            return False
        ident, folder = item["id"], self.store.staging(item["id"])
        try:
            if item["state"] == "joining":
                self._join(item)
            elif item["decision"].get("action") == "correct":
                self._correct(item)
            elif "tracks" not in item["data"]:
                self._examine(item, folder)
            else:
                self._identify(item)
        except Rejected as err:
            self._not_analysed(item, str(err))
        except Exception:
            log.exception("no se pudo analizar %s", ident)
            self._not_analysed(item, "Error inesperado al analizar los archivos")
        return True

    def _not_analysed(self, item: dict, message: str) -> None:
        """What was in the library is not removed: there may be no other copy."""
        if item["data"].get("undone") or "tracks" in item["data"]:
            self.store.update(item["id"], state="waiting", reason="not_analysed", message=message, decision={})
            return
        self.store.update(item["id"], state="rejected", message=message)
        self.store.log(item["user"], item["user_name"], "rejected", self._title(item), message)

    @staticmethod
    def _title(item: dict) -> str:
        return item["title"] or next((f["name"] for f in item["data"].get("files", [])), "")

    def _join(self, item: dict) -> None:
        """Put the songs with those of another waiting album."""
        ident, data, other = item["id"], item["data"], self.store.get(item["decision"]["into"])
        if not other or other["id"] == ident or other["state"] != "waiting" or "tracks" not in other["data"]:
            self.store.update(ident, state="waiting", reason="other_gone")
            return
        there = other["data"]
        (songs_there, films_there), (new_songs, new_films) = addition.parted(there), addition.parted(data)
        repeated = addition.clashes(songs_there, new_songs) + addition.taken([f["name"].rpartition("/")[2] for f in films_there], new_films)
        skipped = [c["stored"] for c in repeated]
        added, films = ([t for t in some if t["stored"] not in skipped] for some in (new_songs, new_films))
        if set(skipped) - set(item["decision"].get("skipped", [])) or not added and not films:
            why = "already_there" if set(skipped) - set(item["decision"].get("skipped", [])) else "nothing_new"
            self.store.update(ident, state="waiting", reason=why,
                              data={**data, "clashes": {"target": other["id"], "songs": repeated}})
            return
        kept = {t["stored"] for t in added}
        lyrics = [x for x in data["lyrics"] if x["track"] in kept]
        cover = None if there.get("cover") else data.get("cover")
        source, target = (self.store.staging(i) / "in" for i in (ident, other["id"]))

        owners = sorted({o for d in (data, there) for o in d.get("undone", [])})

        def link(stored: str) -> str:
            name = f"{ident[:12]}-{stored}"
            (target / name).unlink(missing_ok=True)  # from an earlier attempt that was cut
            os.link(source / stored, target / name)
            return name
        new = {t["stored"]: link(t["stored"]) for t in (*added, *films)}
        all_songs, all_films = ([*old, *({**t, "stored": new[t["stored"]]} for t in more)] for old, more in ((songs_there, added), (films_there, films)))
        merged = {
            **{k: v for k, v in there.items() if k not in ("duplicates", "clashes")}, "candidates": [], "tries": 0,
            "tracks": sorted(all_songs or all_films, key=lambda t: (t["disc"] or 0, t["track"] or 0, t["name"])),
            "films": all_films if all_songs else [], "extract": bool(there.get("extract") or data.get("extract")),
            "lyrics": [*there["lyrics"], *({**x, "stored": link(x["stored"]), "track": new[x["track"]]} for x in lyrics)],
            "cover": there.get("cover") or (cover and {**cover, "stored": link(cover["stored"])}),
            "files": [*there["files"], *data["files"]], "size": there.get("size", 0) + data.get("size", 0),
            "ignored": [*there.get("ignored", []), *data.get("ignored", [])],
            "extras": [*there.get("extras", []), *({**x, "stored": link(x["stored"])} for x in data.get("extras", []))],
            **({"undone": owners} if owners else {}),
        }
        if not self.store.joined(item, other, merged):
            self.store.update(ident, state="waiting", reason="other_gone")

    def _correct(self, item: dict) -> None:
        """Change the tags of the uploaded files, still outside the library, and look for the album again."""
        ident, data, decision = item["id"], item["data"], item["decision"]
        folder, new, problem = self.store.staging(ident), [], None
        words, asked = dict(data.get("words", {})), list(data.get("asked", []))
        apart, lyrics, cover = folder / "corrected", {x["track"]: x for x in data["lyrics"]}, data.get("cover")
        picture, small = decision.get("cover"), None
        if picture and picture["image"]:
            source = self.data_dir / "images" / picture["image"]
            if not (source / "small.jpg").exists():
                self.store.update(ident, state="waiting", reason="picture_gone", decision={})
                return
            small = (source / "small.jpg").read_bytes()
            cover = {"stored": f"cover-{picture['image'][:12]}", "name": "cover.jpg"}
            shutil.copyfile(source / "image.jpg", folder / "in" / cover["stored"])
        elif picture:
            cover = None
        for t in data["tracks"]:
            path = folder / "in" / t["stored"]
            wanted = {**decision["fields"], **decision["each"].get(t["stored"], {})}
            film = t.get("video")
            if film and not t["editable"]:  # nothing is written in it: what it says is only for its folder and its name
                now = {**dict.fromkeys(tags.FIELDS), **t}
                new.append({**t, **{k: v for k, v in songs.derive(now, {k: v for k, v in wanted.items() if k != "lyrics"}).items() if k in t}})
                continue
            now = tags.read_fields(path)
            changes = songs.derive(now, {k: v for k, v in wanted.items() if k != "lyrics"} if film else wanted)
            if picture and now["cover"]:
                changes["cover"] = small
            if changes:
                shutil.rmtree(apart, ignore_errors=True)
                apart.mkdir()
                try:
                    retag(path, apart / t["stored"], changes)
                except (NeedsPerson, UnsupportedFile) as err:
                    problem = f"{t['name']}: {getattr(err, 'message', err)}"
                    new.append(t)
                    continue
                os.replace(apart / t["stored"], path)
                t = (intake.describe_film if film else intake.describe)(path, t["name"])
            new.append(t)
            if "lyrics" in wanted and not film:
                words.pop(t["stored"], None)
                asked.append(t["stored"])  # what the person says is final, also that it has none
                old, text = lyrics.pop(t["stored"], None), wanted["lyrics"]
                if text and (old or self.settings.lyrics_files):
                    name = f"{Path(t['stored']).stem}-new.lrc"
                    (folder / "in" / name).unlink(missing_ok=True)
                    (folder / "in" / name).write_text(f"{text}\n")
                    lyrics[t["stored"]] = {"stored": name, "name": songs.sidecar(t["name"]), "track": t["stored"]}
        shutil.rmtree(apart, ignore_errors=True)
        new.sort(key=lambda t: (t["disc"] or 0, t["track"] or 0, t["name"]))
        data = {**data, "tracks": new, "lyrics": list(lyrics.values()), "cover": cover, "candidates": [],
                "words": words, "asked": [*asked, "cover"] if picture else asked,
                "clashes": None, "tries": 0, "corrected": True}
        if problem:
            self.store.update(ident, state="waiting", reason="tags_at_risk", message=problem, data=data, decision={})
        else:
            self.store.update(ident, title=self._name(data), data=data, decision={})

    def _examine(self, item: dict, folder: Path) -> None:
        s = self.settings
        found = intake.inspect(folder, item["data"]["files"],
                               Limits(s.max_unpacked, s.max_files, s.reserved_space))
        base = {k: item["data"][k] for k in ("files", "undone", "extract") if k in item["data"]}
        if found["damaged"] and not item["data"].get("undone"):
            base["damaged"] = found["damaged"]
        first, *others = found["albums"]
        # One ZIP can bring many, and each one is looked for.
        if others and len(others) + self.store.count(("queued", "waiting", "ready", "joining"), item["user"]) > WAITING_PER_PERSON:
            raise Rejected(f"Trae {len(found['albums'])} álbumes, y cada persona puede tener {WAITING_PER_PERSON} en espera como máximo. Súbelo en varias partes")
        extras = []
        for f in item["data"]["files"] if item["data"].get("undone") else []:
            if f["name"] in found["ignored"]:  # it was in the library, so it is not lost even if it cannot be read
                found["ignored"].remove(f["name"])
                extras.append({"stored": f"x{f['stored']}", "name": f["name"].rpartition("/")[2]})
                (folder / "in" / extras[-1]["stored"]).unlink(missing_ok=True)
                os.link(folder / "up" / f["stored"], folder / "in" / extras[-1]["stored"])
        with self.store.change() as db:
            for album in others:
                new = self.store.create_import(
                    item["user"], item["user_name"], db, state="queued", title=self._name(album),
                    created=item["created"], data={**base, **album, "size": self._size(folder / "in", album), "candidates": [], "ignored": []})
                target = self.store.staging(new) / "in"
                target.mkdir(parents=True)
                for name in self._stored(album):
                    os.link(folder / "in" / name, target / name)
            self.store.update(item["id"], db, title=self._name(first), data={
                **base, **first, "size": self._size(folder / "in", {**first, "extras": extras}), "extras": extras, "candidates": [], "ignored": found["ignored"]})
        shutil.rmtree(folder / "up", ignore_errors=True)

    @staticmethod
    def _stored(album: dict) -> list[str]:
        return [x["stored"] for x in (*album["tracks"], *album.get("films", []), *album["lyrics"], *filter(None, [album["cover"]]))]

    def _size(self, folder: Path, album: dict) -> int:
        return sum((folder / name).stat().st_size for name in (*self._stored(album), *(x["stored"] for x in album.get("extras", []))))

    @staticmethod
    def _name(album: dict) -> str:
        t = album["tracks"][0]
        artist = t["albumartist"] or t["artist"] or "Artista desconocido"
        return f"{artist} - {t['album'] or 'Álbum sin título'}"

    def _identify(self, item: dict) -> None:
        data, wanted = item["data"], item["decision"].get("release")
        if data["tracks"][0].get("video"):  # nobody knows about videos: a person says what they are
            there = self._already_there(data["tracks"], [])
            self.store.update(item["id"], state="waiting", reason="undone" if data.get("undone") else "duplicate" if there else "only_videos", message=None,
                              data={**data, "tries": 0, "candidates": [], "duplicates": there, "clashes": None})
            return
        limit = self.settings.threshold
        found, down = identify.search(self.services, identify.items_from(data["tracks"]), wanted)
        if down:
            tries = data.get("tries", 0) + 1
            again = tries <= len(PAUSES)
            # Meanwhile it waits as any other: a person may decide without it.
            self.store.update(item["id"], state="waiting", reason="service_down", not_before=time.time() + PAUSES[tries - 1] if again else 0,
                              message=f"No responde: {', '.join(down)}",
                              data={**data, "tries": tries if again else 0, "clashes": None, "candidates": [],
                                    "duplicates": self._already_there(data["tracks"], [])})
            return
        why = identify.ambiguity(found, limit) if self.services.order("metadata") or found else "no_services"
        there = self._already_there(data["tracks"], found)
        if there and why and not wanted:
            why = "duplicate"
            found += self._edition_there(data["tracks"], found, there)
        data = {**data, "tries": 0, "candidates": [c.as_dict() for c in found], "duplicates": there, "clashes": None}
        if wanted:
            why = "chosen_release" if found else "not_found"
        elif data.get("undone"):
            why = "undone"
        elif data.get("corrected") and not why:
            why = "corrected"  # somebody is looking at it: do not import it meanwhile
        elif data.get("damaged") and not why:
            why = "damaged_video"
        if why:
            self.store.update(item["id"], state="waiting", reason=why, message=None, data=data)
        else:
            self.store.update(item["id"], state="ready", reason=None, message=None, data=data,
                              decision={"action": "candidate", "release": found[0].release, "auto": True})

    def _already_there(self, tracks: list[dict], found: list) -> list[dict]:
        first = tracks[0]
        names = [(first["albumartist"] or first["artist"], first["album"])]
        names += [(c.artist, c.album) for c in found[:1]]
        releases = {c.release for c in found} | {t["mb_albumid"] for t in tracks if t.get("mb_albumid")}
        return index.known(self.data_dir, names, releases)

    def _edition_there(self, tracks: list[dict], found: list, there: list[dict]) -> list:
        """A few loose songs may not find their album, but the one there says which edition it is."""
        release = next((d["mb_albumid"] for d in there if d["mb_albumid"]), None)
        if not release or release in {c.release for c in found} or "musicbrainz" not in self.services.order("metadata"):
            return []
        try:
            return identify.identify(identify.items_from(tracks), release=release)
        except identify.ServiceUnavailable:
            return []  # they can still be added with their own tags

    # --- Editing

    def _edit(self, grouped: bool = False) -> bool:
        edit = self.store.next_edit(grouped)
        if edit is None:
            return False
        ident, tries = edit["id"], edit["request"].get("tries", 0)
        song = edit["request"].get("kind") in GROUPS and edit["state"] == "queued"
        if tries >= EDIT_TRIES:  # it cannot be read, or something kills us each time: the others go on
            self._edit_failed(edit, "unreadable")
            return True
        if song and not self.store.start_song(edit):
            return True
        try:
            who = self.folders if edit["request"].get("kind") == "folder" else self.editor
            (who.undo if edit["state"] == "undoing" else who.run)(edit)
        except (CannotEdit, UnsupportedFile) as err:
            self._edit_failed(edit, getattr(err, "reason", "unsupported"), getattr(err, "message", str(err)))
        except (LibraryUnavailable, OSError) as err:
            log.warning("no se pudo escribir en la biblioteca: %s", err)
            if getattr(err, "errno", None) in (errno.ENOSPC, errno.EDQUOT):
                self._edit_failed(edit, "no_space")
                return True
            if isinstance(err, PermissionError):
                self._edit_failed(edit, "not_allowed")
                return True
            if getattr(err, "errno", None) in (errno.ELOOP, errno.ENOTDIR, errno.ENOENT) and self._library_state()[1]:
                self._edit_failed(edit, "changed")
                return True
            tries += self._library_state()[1]  # if it is not there, it is not the fault of this change
            self.store.update_edit(ident, reason="library_down", not_before=time.time() + RETRY, request={**edit["request"], "tries": int(tries)})
            return False
        except Exception:
            log.exception("no se pudo editar %s", ident)
            self._edit_failed(edit, "failed")
        return True

    def _edit_failed(self, edit: dict, reason: str, message: str = "") -> None:
        """An undo that fails leaves the edit as it was, to try again."""
        state = "done" if edit["state"] == "undoing" else "failed"
        if state == "failed":
            if edit["request"].get("kind") not in ("restore", *GROUPS):
                self.store.log(edit["user"], edit["user_name"], "edit_failed", edit["title"], None, ref=f"cambio/{edit['id']}")
        # If they were not there already, that they are not there does not mean that it is solved.
        missing = {"missing": True} if state == "failed" and activity.missing(self.library, edit["request"]) else {}
        with self.store.change() as db:
            self.store.update_edit(edit["id"], db, state=state, reason=reason, message=message, request={**edit["request"], "tries": 0, **missing})
            self.store.group_ended(edit, db)
        if state == "failed":
            self.store.shrink(self.settings.undo_days)

    def _recover_edit(self, ident: str, record: dict) -> None:
        try:
            (self.folders if record["kind"] == "folder" else self.editor).recover(ident, record)
        except CannotEdit as err:
            edit = self.store.get_edit(ident)
            if edit["state"] in ("queued", "undoing"):
                self._edit_failed(edit, err.reason, err.message)

    # --- Asking about what is already in the library: only reads

    def _lookup(self) -> bool:
        """Which releases an album of the library may be. A person chooses later what to change."""
        asked = self.store.next_lookup()
        if asked is None:
            return False
        try:
            found = [songs.described(self.library, s["path"]) for s in asked["request"]["songs"]]
            answer, down = identify.search(self.services, identify.items_from(found), asked["request"].get("release"))
            self.store.answer_lookup(asked["id"], "service_down" if down and not answer else "done", [c.as_dict() for c in answer])
        except (OSError, UnsafePath, UnsupportedFile):
            self.store.answer_lookup(asked["id"], "unreadable")
        except Exception:
            log.exception("no se pudo identificar")
            self.store.answer_lookup(asked["id"], "failed")
        return True

    # --- The cover and lyrics that an upload lacks. Not finding them does not stop anything.

    def _fetch(self) -> bool:
        """One question each time, so that whoever is editing does not wait."""
        item = self.store.next(("ready",))
        covers, lyrics = (self.services.finds(k) and bool(self.services.order(k)) for k in ("covers", "lyrics"))
        if item is None or not (covers or lyrics):
            return False
        data, decision = item["data"], item["decision"]
        edition = decision.get("release") or "as_is"
        if data.get("fetched") == edition:
            return False
        if data.get("fetched"):  # somebody has chosen another edition since then: its cover is another
            found = (data.get("cover") or {}).get("stored") == "cover-found"
            data = {**data, "fetched": None, "cover": None if found else data.get("cover"),
                    "asked": [a for a in data.get("asked", []) if a != "cover"]}
        chosen = next((c for c in data.get("candidates", []) if c["release"] == decision.get("release")), None) \
            if decision["action"] == "candidate" else None
        tracks = [{**t, **((chosen and chosen["tracks"][n]) or {})} for n, t in enumerate(data["tracks"])]
        asked, has = data.get("asked", []), {x["track"] for x in data["lyrics"]}
        todo = [t for t in tracks if lyrics and t["stored"] not in asked and t["stored"] not in has and not t.get("has_lyrics") and not t.get("video")]
        release = tracks[0].get("mb_albumid") if online.is_uuid(tracks[0].get("mb_albumid")) else None
        cover = covers and "cover" not in asked and decision["action"] != "complete" and release and not data.get("cover") \
            and not any(t.get("has_cover") for t in data["tracks"])
        if not cover and not todo:
            self.store.update(item["id"], data={**data, "fetched": edition}, reason=None)
            return True
        folder = self.store.staging(item["id"]) / "in"
        try:
            if cover:
                data = {**data, "asked": [*asked, "cover"]}
                if found := self._found_cover(folder, release, tracks[0].get("mb_releasegroupid")):
                    data["cover"] = found
            else:
                t = todo[0]
                data = {**data, "asked": [*asked, t["stored"]]}
                words = online.lyrics(self.services, t["title"], t["artist"], t["album"], t["length"])
                if words and words["text"]:
                    data["words"] = {**data.get("words", {}), t["stored"]: words["text"]}
                    if self.settings.lyrics_files:
                        name = f"{Path(t['stored']).stem}-found.lrc"
                        (folder / name).write_text(f"{words['text']}\n")
                        data["lyrics"] = [*data["lyrics"], {"stored": name, "name": songs.sidecar(t["name"]), "track": t["stored"]}]
        except identify.ServiceUnavailable as err:
            waits = data.get("waits", 0) + 1
            if isinstance(err, pace.Wait) and err.seconds <= online.LONG_WAIT and waits <= MAX_WAITS:
                self.store.update(item["id"], reason="service_busy", not_before=time.time() + err.seconds,
                                  data={**item["data"], "waits": waits})  # the same question again, later
                return True
            log.warning("no se pudo buscar en Internet: %s", err)
            failed = data.get("failed", 0) + 1
            stop = not cover and (failed >= MAX_FAILED or isinstance(err, pace.Wait))  # do not wait again for each song
            done = ["cover"] if cover else [t["stored"] for t in data["tracks"]] if stop else [todo[0]["stored"]]
            data = {**data, "asked": [*asked, *done], "failed": failed}
        except Exception as err:  # it is a help: the album goes on without it
            log.warning("no se pudo buscar o guardar lo encontrado: %s", type(err).__name__)
            data = {**data, "fetched": edition}
        self.store.update(item["id"], data=data)
        return True

    def _found_cover(self, folder: Path, release: str, group: str | None) -> dict | None:
        """The first one that can be opened. If a service fails, the next one may have it."""
        failed = None
        for got in online.first_covers(self.services, release, group):
            if isinstance(got, Exception):
                failed = failed or got
                continue
            service, data = got
            raw = folder / "cover-raw"
            raw.write_bytes(data)
            try:
                images.to_jpeg(raw, folder / "cover-found")
                return {"stored": "cover-found", "name": "cover.jpg", "from": service}
            except UnsupportedFile:
                pass
            finally:
                raw.unlink()
        if failed:
            raise failed
        return None

    # --- Writing

    def _write(self) -> bool:
        item = self.store.next(("ready", "undoing", "discarding"))
        if item is None:
            return False
        ident = item["id"]
        try:
            if item["state"] == "undoing":
                self.importer.undo(item)
            elif item["state"] == "discarding":
                self.importer.discard(item)
            else:
                self.importer.run(item)
        except NeedsPerson as err:
            data = {**item["data"], **err.data}
            self.store.update(ident, state="waiting", reason=err.reason, message=err.message, data=data)
        except ChangedSince:
            self._undo_failed(ident)
        except NoRoomHere:
            self.store.update(ident, state="done" if item["state"] == "undoing" else "waiting", reason="no_space_here")
        except (LibraryUnavailable, OSError) as err:
            # It keeps its turn. `recover` cleans up before trying again.
            log.warning("no se pudo escribir en la biblioteca: %s", err)
            if getattr(err, "errno", None) in (errno.ENOSPC, errno.EDQUOT) and item["state"] == "ready":
                self.store.update(ident, state="waiting", reason="no_space")
                return True
            fails = item["decision"].get("fails", 0) + self._library_state()[1]  # if it is not there, it is not the fault of this album
            if item["state"] == "ready" and fails and (isinstance(err, PermissionError) or fails >= EDIT_TRIES):
                # What it was writing, if anything, is finished or reverted in the next step.
                self.store.update(ident, state="waiting", reason="not_allowed" if isinstance(err, PermissionError) else "failed")
                return True
            self.store.update(ident, reason="library_down", not_before=time.time() + RETRY, decision={**item["decision"], "fails": int(fails)})
            return False
        except Exception:
            log.exception("no se pudo importar %s", ident)
            # What it was writing, if anything, is finished or reverted in the next step.
            if item["state"] != "undoing" or not any(i == ident for i, _ in self.store.pending()):
                self.store.update(ident, state="done" if item["state"] == "undoing" else "waiting", reason="failed")
        return True

    def _undo_failed(self, ident: str | None = None) -> None:
        for one in [ident] if ident else [i for i, r in self.store.pending() if r["kind"] == "undo"]:
            with self.store.change() as db:
                self.store.update(one, db, state="done", reason="changed_since")
                self.store.close(db, one)
