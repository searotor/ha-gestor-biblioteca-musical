"""Change files of the library so that every change is complete, checked and reversible.

An edit is a list of files to replace, create or delete. The new versions are written in a
temporary folder of the library and checked; only when all are ready each one takes the
place of the old one, in a single step. What is needed to go back is kept outside.
"""

import os
import secrets
import shutil
from pathlib import Path

from . import guard, index, songs, tags
from .audio import CHUNK, audio_range, decoded_md5, hash_range
from .guard import Library, OpenLibrary
from .store import Store
from .tags import UnsupportedFile


class CannotEdit(Exception):
    """Nothing has changed. The reason and the file are shown to the person."""

    def __init__(self, reason: str, message: str = ""):
        super().__init__(reason)
        self.reason, self.message = reason, message


def _write(path: Path, data: bytes) -> None:
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _part(path: Path, start: int, end: int | None) -> bytes:
    with open(path, "rb") as f:
        f.seek(start)
        return f.read(-1 if end is None else end - start)


def _rebuild(head: Path, tail: Path, source: Path, audio: list[int], target: Path) -> None:
    """The same audio with other tags around."""
    with open(target, "wb") as out, open(source, "rb") as f:
        out.write(head.read_bytes())
        f.seek(audio[0])
        left = audio[1] - audio[0]
        while left > 0 and (data := f.read(min(CHUNK, left))):
            left -= len(data)
            out.write(data)
        out.write(tail.read_bytes())


def _copy(source: Path, target: Path) -> None:
    with open(source, "rb") as f, open(target, "wb") as out:
        shutil.copyfileobj(f, out, CHUNK)
        out.flush()
        os.fsync(out.fileno())


def _same_audio(one: Path, other: Path) -> bool:
    try:
        return hash_range(one, *audio_range(one)) == hash_range(other, *audio_range(other))
    except UnsupportedFile:
        return False


class Editor:
    def __init__(self, library: Library, data_dir: Path, store: Store, *, lyrics_files: bool = True,
                 reserved: int = 0):
        self.library, self.data_dir, self.store = library, Path(data_dir), store
        self.lyrics_files, self.reserved = lyrics_files, reserved
        self.plan_restore = None  # from whoever knows where the copies are

    def folder(self, ident: str) -> Path:
        return self.store.edit_folder(ident)

    # --- An edit, from beginning to end

    def run(self, edit: dict) -> None:
        plans = {"restore": self.plan_restore, "convert": self._plan_convert, "genre": self._plan_genre}
        self._batch(edit, "back", plans.get(edit["request"].get("kind"), self._plan_edit))

    def undo(self, edit: dict) -> None:
        self._batch(edit, "redo", self._plan_undo)

    def _batch(self, edit: dict, back: str, plan) -> None:
        ident = edit["id"]
        base = self.folder(ident)
        for name in (back, "work"):
            shutil.rmtree(base / name, ignore_errors=True)
            (base / name).mkdir(parents=True)
        record = {"kind": "edit", "id": ident, "back": back, "temp": f"{index.TEMP_PREFIX}{secrets.token_hex(8)}",
                  "ops": [], "dirs": [], "moving": False}
        with self.library.opened() as lib:
            self.store.journal(ident, record)
            guard.checkpoint("journal")
            try:
                lib.mkdir(record["temp"])
                details = plan(lib, edit, record)
                record["moving"], record["details"] = True, details
                self.store.journal(ident, record)
                guard.checkpoint("journal")
                self._move(lib, record, base / back)
            except (CannotEdit, UnsupportedFile):
                self._clean(lib, record)
                with self.store.change() as db:
                    self.store.close(db, ident)
                raise
            self._clean(lib, record)
        self._finish(edit, record)

    # --- What has to change

    def _plan_convert(self, lib: OpenLibrary, edit: dict, record: dict) -> list[dict]:
        from . import convert
        return convert.plan(self, lib, edit, record)

    def _plan_genre(self, lib: OpenLibrary, edit: dict, record: dict) -> list[dict]:
        """Change a genre in the songs of an album, whatever else has changed in them since it was asked."""
        request, base, details, left, gone = edit["request"], self.folder(edit["id"]), [], [], []
        for n, rel in enumerate(request["paths"]):
            self._progress(edit, n, len(request["paths"]))
            if not lib.exists(rel):
                gone.append(rel)
                continue
            try:
                seen = self._version(lib, rel)
                with lib.reading(rel) as path:
                    old = tags.read_fields(path, rel)
            except (UnsupportedFile, PermissionError):
                left.append(rel.rpartition("/")[2])  # one that cannot be read does not stop the others
                continue
            new = songs.genres_after(old["genres"], request["names"], request["to"])
            if not set(songs.genres_after(old["genres"], [], None)) & set(request["names"]):
                continue
            work = base / "work" / f"new{Path(rel).suffix.lower()}"
            self._room(lib, rel, base)
            lib.copy_out(rel, work)
            self._song(lib, record, base, rel, work, {"genres": new or None}, seen)
            details.append({"path": rel, "fields": self._detail(old, {"genres": new})})
        if gone and not record["ops"] and not left:
            raise CannotEdit("changed", gone[0])
        left += [rel.rpartition("/")[2] for rel in gone]
        if left:
            record["note"] = f"No se ha podido leer ni cambiar: {', '.join(left[:5])}{'…' if len(left) > 5 else ''}"
        if left and not record["ops"]:
            raise CannotEdit("unsupported", ", ".join(left[:5]))
        if not record["ops"]:  # somebody has done it by other means
            index.keep_up(self.store, index.reread, self.library, self.data_dir, request["paths"])
        return details

    def _plan_edit(self, lib: OpenLibrary, edit: dict, record: dict) -> list[dict]:
        request, base, details = edit["request"], self.folder(edit["id"]), []
        wanted_cover = request.get("cover")
        small = None
        if wanted_cover and wanted_cover["image"]:
            small = (base / "small.jpg").read_bytes()
        partial = index.partial_albums(self.data_dir, [s["path"] for s in request["songs"]], set(self.store.problems()))
        for n, song in enumerate(request["songs"]):
            self._progress(edit, n, len(request["songs"]))
            rel, guard_version = song["path"], song["version"]
            if not lib.exists(rel) or self._version(lib, rel) != guard_version:
                raise CannotEdit("changed", rel)
            wanted = {**request.get("fields", {}), **request.get("each", {}).get(rel, {})}
            work = base / "work" / f"new{Path(rel).suffix.lower()}"
            self._room(lib, rel, base)
            lib.copy_out(rel, work)
            now = tags.read_fields(work)
            changes = songs.derive(now, wanted, rel not in partial)
            changes |= {k: v for k, v in request.get("release", {}).get(rel, {}).items() if k in tags.FIELDS and (v or None) != (now.get(k) or None)}
            if wanted_cover and (now["cover"] or small and wanted_cover.get("embed")):
                changes["cover"] = small
            if changes:
                details.append({"path": rel, "fields": self._detail(now, changes)})
                self._song(lib, record, base, rel, work, changes, guard_version)
            if "lyrics" in wanted and (extra := songs.lyrics_file(rel)):
                text = wanted["lyrics"]
                if lib.exists(extra) or text and self.lyrics_files:
                    self._file(lib, record, base, extra, f"{text}\n".encode() if text else None)
        for target, names, main in (("cover", songs.COVER_NAMES, "cover.jpg"),
                                    ("artist_image", songs.ARTIST_NAMES, "artist.jpg")):
            if not (asked := request.get(target)):
                continue
            image = (base / "image.jpg").read_bytes() if asked["image"] else None
            for folder, seen in asked["folders"].items():
                found = songs.pictures(self.library, folder, names)
                if songs.folder_version(found) != seen:
                    raise CannotEdit("changed", folder)
                details.append({"path": folder, "fields": {target: [bool(found), bool(image)]}})
                there = [n for n, _, _ in found]
                if image and main not in [n.lower() for n in there]:
                    self._file(lib, record, base, f"{folder}/{main}", image)
                for name in there:  # any other would contradict the new one
                    same = image if image and name.lower().endswith((".jpg", ".jpeg")) else None
                    self._file(lib, record, base, f"{folder}/{name}", same)
        if not record["ops"]:
            raise CannotEdit("nothing")
        return details

    def _progress(self, edit: dict, done: int, total: int) -> None:
        if total > 1:
            self.store.update_edit(edit["id"], message=f"{done} de {total}")

    @staticmethod
    def _detail(now: dict, changes: dict) -> dict:
        """Before and after, short enough to show."""
        def brief(name, value):
            if name in ("cover", "lyrics"):
                return bool(value)
            return "; ".join(value) if isinstance(value, list) else value
        return {k: [brief(k, now.get(k)), brief(k, v)] for k, v in changes.items()
                if k in ("cover", "mb_albumid") or k in songs.EDITABLE}

    def _room(self, lib: OpenLibrary, rel: str, base: Path) -> None:
        with lib.reading(rel) as path:
            needed = 2 * path.stat().st_size
        self.room_for(base, needed)

    def room_for(self, base: Path, needed: int) -> None:
        if shutil.disk_usage(base).free - needed < self.reserved:
            raise CannotEdit("no_space_here")

    @staticmethod
    def _version(lib: OpenLibrary, rel: str) -> str:
        extra = songs.lyrics_file(rel)
        with lib.reading(rel) as path:
            return songs.version(path, Path(rel).suffix, lib.stat(extra) if extra and lib.exists(extra) else None)

    def _song(self, lib, record, base: Path, rel: str, work: Path, changes: dict, seen: str) -> None:
        """Change and check the local copy, so that the library only sees the finished file."""
        tags.check_changes(changes)
        original = work.with_name(f"old{work.suffix}")
        shutil.copyfile(work, original)
        touched = tags.touched_keys(tags.open_media(work), changes)
        old, audio = tags.snapshot(work), hash_range(work, *audio_range(work))
        decoded = decoded_md5(work)
        tags.apply_changes(work, changes)
        new = tags.snapshot(work, has_cover=changes.get("cover", True) is not None)
        lost = sorted({k for k, _ in (old - new) + (new - old) if k not in touched})
        if lost:
            raise CannotEdit("tags_at_risk", f"{rel}: {', '.join(lost)}")
        if hash_range(work, *audio_range(work)) != audio or decoded_md5(work) != decoded:
            raise CannotEdit("audio_at_risk", rel)
        self._add(lib, record, base, rel, original, work, seen)

    @staticmethod
    def same_sound(one: Path, other: Path, rel: str) -> None:
        if not _same_audio(one, other) or decoded_md5(one) != decoded_md5(other):
            raise CannotEdit("audio_at_risk", rel)

    def _file(self, lib, record, base: Path, rel: str, data: bytes | None) -> None:
        """Replace, create or delete a small file."""
        old = new = None
        if lib.exists(rel):
            old = base / "work" / "old"
            lib.copy_out(rel, old)
        if data is not None:
            new = base / "work" / "new"
            _write(new, data)
        if old and new and old.read_bytes() == data:
            return
        self._add(lib, record, base, rel, old, new)

    def _add(self, lib, record, base: Path, rel: str, old: Path | None, new: Path | None, seen=None) -> None:
        """Note a change down, with what is needed to go back, and leave the new version ready."""
        number, back = f"{len(record['ops']):04d}", base / record["back"]
        op = {"path": rel, "seen": seen, "before": old and hash_range(old), "after": new and hash_range(new),
              "audio": None}
        if old and new and Path(rel).suffix.lower() in tags.WRITABLE and _same_audio(old, new):
            start, end = audio_range(old)
            _write(back / f"{number}.head", _part(old, 0, start))
            _write(back / f"{number}.tail", _part(old, end, None))
            op["audio"] = list(audio_range(new))
        elif old:
            self.room_for(base, old.stat().st_size)
            _copy(old, back / f"{number}.content")
        if new:
            self._stage(lib, record, number, new, rel, op["after"])
        record["ops"].append(op)

    @staticmethod
    def _stage(lib: OpenLibrary, record: dict, number: str, source: Path, rel: str, digest: str) -> None:
        temp = f"{record['temp']}/{number}"
        lib.copy_in(source, temp)
        if lib.exists(rel):
            lib.copy_mode(rel, temp)
        if lib.digest(temp) != digest:
            raise OSError("lo escrito no coincide con lo esperado")

    def _plan_undo(self, lib: OpenLibrary, edit: dict, record: dict) -> list[dict]:
        base, back = self.folder(edit["id"]), self.folder(edit["id"]) / "back"
        if edit["request"].get("kind") == "convert":
            from .convert import before_undo
            before_undo(lib, edit)
        record["empty"] = edit["record"].get("dirs", [])[::-1]
        for number, op in enumerate(edit["record"]["ops"]):
            self._progress(edit, number, len(edit["record"]["ops"]))
            rel, work = op["path"], base / "work"
            suffix = Path(rel).suffix.lower()
            now = original = None
            if (lib.digest(rel) if lib.exists(rel) else None) != op["after"]:
                raise CannotEdit("changed_since", rel)
            if op["after"]:
                now = work / f"now{suffix}"
                self._room(lib, rel, base)
                lib.copy_out(rel, now)
            if op["before"]:
                original = work / f"original{suffix}"
                if op["audio"]:
                    _rebuild(back / f"{number:04d}.head", back / f"{number:04d}.tail", now, op["audio"], original)
                else:
                    shutil.copyfile(back / f"{number:04d}.content", original)
                if hash_range(original) != op["before"]:
                    raise CannotEdit("undo_damaged", rel)
            if "/" in rel and not lib.is_dir(rel.rpartition("/")[0]):
                raise CannotEdit("changed_since", rel)
            self._add(lib, record, base, rel, now, original)
        return []

    # --- The moment of changing

    def _move(self, lib: OpenLibrary, record: dict, back: Path, after_cut: bool = False) -> None:
        """Can be repeated. If a file is no longer what it was, everything goes back."""
        for folder in record.get("dirs", []):
            if not lib.is_dir(folder):
                lib.mkdir(folder)
        for number, op in enumerate(record["ops"]):
            rel, temp = op["path"], f"{record['temp']}/{number:04d}"
            try:
                if after_cut or not op["seen"]:
                    now = lib.digest(rel) if lib.exists(rel) else None
                    if now == op["after"]:
                        continue
                    same = now == op["before"]
                else:
                    # Its .lrc, if it changes too, comes after it in the list.
                    same = lib.exists(rel) and self._version(lib, rel) == op["seen"]
                if not same:
                    raise CannotEdit("changed", rel)
                if not op["after"]:
                    lib.unlink(rel)
                elif op["before"]:
                    lib.replace(temp, rel)
                else:
                    lib.rename_new(temp, rel)
            except (CannotEdit, FileExistsError, PermissionError) as err:
                # Waiting would not help with these, and an edit left half done would block the rest.
                self._go_back(lib, record, back, number)
                if isinstance(err, CannotEdit):
                    raise
                raise CannotEdit("not_allowed" if isinstance(err, PermissionError) else "changed", rel) from err
        self._drop_empty(lib, record.get("empty", []))

    @staticmethod
    def _drop_empty(lib: OpenLibrary, folders: list[str]) -> None:
        for folder in folders:
            if lib.is_dir(folder):
                lib.rmdir_if_empty(folder)

    def _go_back(self, lib: OpenLibrary, record: dict, back: Path, done: int) -> None:
        """Leave the files already changed as they were, unless somebody has changed them again."""
        if "returning" not in record:
            record["returning"] = done
            self.store.journal(record["id"], record)
        work = back.parent / "work"
        work.mkdir(exist_ok=True)
        for number in reversed(range(done)):
            op = record["ops"][number]
            rel, name = op["path"], f"{number:04d}"
            if (lib.digest(rel) if lib.exists(rel) else None) != op["after"]:
                continue
            if not op["before"]:
                lib.unlink(rel)
                continue
            original = work / f"original{Path(rel).suffix.lower()}"
            if op["audio"]:
                now = work / f"now{Path(rel).suffix.lower()}"
                lib.copy_out(rel, now)
                _rebuild(back / f"{name}.head", back / f"{name}.tail", now, op["audio"], original)
            else:
                shutil.copyfile(back / f"{name}.content", original)
            lib.unlink(f"{record['temp']}/{name}")
            self._stage(lib, record, name, original, rel, op["before"])
            if op["after"]:
                lib.replace(f"{record['temp']}/{name}", rel)
            else:
                lib.rename_new(f"{record['temp']}/{name}", rel)
        self._drop_empty(lib, record.get("dirs", [])[::-1])

    @staticmethod
    def _clean(lib: OpenLibrary, record: dict) -> None:
        """The temporary folder is ours: its name was noted down before creating it."""
        if lib.is_dir(record["temp"]):
            for name in lib.list(record["temp"]):
                lib.unlink(f"{record['temp']}/{name}")
            lib.rmdir_if_empty(record["temp"])

    def _finish(self, edit: dict, record: dict) -> None:
        """After changing everything. Can be repeated."""
        base, undoing = self.folder(edit["id"]), record["back"] == "redo"
        index.keep_up(self.store, index.changed, self.library, self.data_dir, record["ops"])
        guard.checkpoint("indexed")
        kept = {"ops": record["ops"], "details": record["details"], "dirs": record.get("dirs", [])}
        size = sum(f.stat().st_size for f in (base / "back").iterdir()) if (base / "back").is_dir() else 0
        who = edit["request"].get("undone_by") if undoing else [edit["user"], edit["user_name"]]
        with self.store.change() as db:
            if undoing:
                self.store.update_edit(edit["id"], db, state="undone", reason=None, message=None, size=0)
            else:
                self.store.update_edit(edit["id"], db, state="done", reason=None, message=record.get("note"), record=kept, size=size)
            if edit["request"].get("kind") == "convert" and not edit["request"].get("video"):
                self.store.count_others(1 if undoing else -1, db)
            if edit["request"].get("group"):
                self.store.group_ended({**edit, "state": "undoing" if undoing else "queued"}, db)
            elif edit["request"].get("kind") != "restore":  # that one is written down once, as a whole
                self.store.log(*who, "edit_undone" if undoing else "edited", edit["title"], None, db,
                               ref=f"cambio/{edit['id']}")
            self.store.close(db, edit["id"])
        for name in ("work", "redo", *(["back"] if undoing else [])):
            shutil.rmtree(base / name, ignore_errors=True)
        for name in ("image.jpg", "small.jpg"):
            (base / name).unlink(missing_ok=True)

    # --- After a cut

    def recover(self, ident: str, record: dict) -> None:
        edit, back = self.store.get_edit(ident), self.folder(ident) / record["back"]
        with self.library.opened() as lib:
            if record["moving"]:
                try:
                    if "returning" in record:  # the cut came while going back
                        self._go_back(lib, record, back, record["returning"])
                        raise CannotEdit("changed")
                    self._move(lib, record, back, after_cut=True)
                except CannotEdit:
                    self._clean(lib, record)
                    with self.store.change() as db:
                        self.store.close(db, ident)
                    raise
            self._clean(lib, record)
        if record["moving"]:
            self._finish(edit, record)
        else:
            with self.store.change() as db:
                self.store.close(db, ident)  # still in its turn: it will be tried again

