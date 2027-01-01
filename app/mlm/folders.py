"""Create, rename, move and delete folders of the library, and take them out of the trash.

Everything is a list of small steps that can be repeated and turned back. Deleting a folder
with something inside is moving it to the trash.
"""

import contextlib
import os
import secrets
import shutil
import time
from pathlib import Path

from . import guard, index, problems, songs
from .audio import hash_range
from .editor import CannotEdit
from .guard import TRASH, Library, OpenLibrary, UnsafePath, split
from .names import safe_name, same_name
from .store import Store
from .tags import TYPES
from .videos import is_video

SHOWN = 200  # names of what is inside something of the trash
# What is done with a song that cannot be read, or with any other one by one: how the history calls it.
FIXES = {"repair": "song_repaired", "swap": "song_replaced", "bin": "song_trashed"}
HIDDEN = {TRASH, "System Volume Information", "lost+found", "@eaDir", "#recycle", "$RECYCLE.BIN"}


def visible(name: str) -> bool:
    return name not in HIDDEN and not name.startswith((".", index.TEMP_PREFIX))


def _where(library: Library, path: str) -> Path:
    """An existing folder that a person may touch."""
    try:
        parts = split(path) if path else []
        found = library.resolve(path) if path else library.root
    except UnsafePath:
        raise songs.Invalid("Esa carpeta no se puede usar") from None
    if not all(visible(p) for p in parts) or not found.is_dir():
        raise songs.Invalid("Esa carpeta ya no está en la biblioteca")
    return found


def listing(library: Library, path: str) -> dict:
    """What is in a folder, one level."""
    folders, files, films, where = [], [], [], _where(library, path)
    for entry in sorted(os.scandir(where), key=lambda e: same_name(e.name)):
        if visible(entry.name):
            (folders if entry.is_dir(follow_symlinks=False) else files).append(entry.name)
            if entry.is_file(follow_symlinks=False) and is_video(where / entry.name):
                films.append(entry.name)
    return {"path": path, "folders": folders, "files": files, "videos": films}


def _content(root: Path) -> list[tuple[str, int, int]]:
    found = []

    def broken(err):
        raise err
    for where, _, names in os.walk(root, onerror=broken):
        for name in names:
            st = os.lstat(os.path.join(where, name))
            found.append((os.path.relpath(os.path.join(where, name), root), st.st_size, st.st_mtime_ns))
    return found


def _new_name(name: str) -> None:
    good = safe_name(name)
    if name != good:
        raise songs.Invalid(f"Ese nombre puede dar problemas en la red o en Music Assistant. Prueba con «{good}»")


def look(library: Library, data_dir: Path, action: str, path: str, to: str | None = None) -> dict:
    """What would happen. `version` tells whether the content changes before doing it."""
    if action == "create":
        parent, _, name = path.rpartition("/")
        there = os.listdir(_where(library, parent))
        _new_name(name)
        if any(same_name(n) == same_name(name) for n in there):
            raise songs.Invalid("Ya existe algo con ese nombre")
        return {"action": action, "from": None, "to": path, "files": 0, "songs": 0, "albums": 0, "size": 0, "version": ""}
    if not path:
        raise songs.Invalid("La carpeta de la biblioteca no se puede cambiar")
    content = _content(_where(library, path))
    if action == "move":
        parent, _, name = (to or "").rpartition("/")
        if to == path or not name:
            raise songs.Invalid("Escribe un nombre o un sitio distinto")
        if f"{parent}/".startswith(f"{path}/"):
            raise songs.Invalid("Una carpeta no se puede mover dentro de sí misma")
        there = os.listdir(_where(library, parent))
        _new_name(name)
        old_parent, _, old_name = path.rpartition("/")
        if any(same_name(n) == same_name(name) and not (parent == old_parent and n == old_name) for n in there):
            raise songs.Invalid("Ya existe algo con ese nombre en el destino. No se sobrescribe ni se mezcla")
    groups = index.groups_in(data_dir, path)
    return {"action": action, "from": path, "to": to if action == "move" else TRASH if content else None,
            "files": len(content), "size": sum(c[1] for c in content), "songs": sum(map(len, groups)),
            "albums": len(groups), "version": songs.folder_version(content)}


def trash_steps(lib: OpenLibrary, path: str) -> tuple[str, list[dict]]:
    """A place of its own in the trash, keeping the original path so that a person understands it."""
    entry = f"{time.strftime('%Y-%m-%d')} {secrets.token_hex(4)}"
    steps, at = [], ""
    for part in [TRASH, entry, *path.split("/")[:-1]]:
        at = f"{at}/{part}" if at else part
        if not lib.is_dir(at):
            steps.append({"do": "mkdir", "path": at})
    return entry, [*steps, {"do": "move", "path": path, "to": f"{at}/{path.split('/')[-1]}"}]


def _seen(lib: OpenLibrary, path: str) -> str:
    st = lib.stat(path)
    return f"{st.st_size}-{st.st_mtime_ns}"


def turned(step: dict, strict: bool = False) -> dict:
    """The step that goes back. A folder that we made stays if somebody put something in it."""
    if step["do"] == "move":
        return {"do": "move", "path": step["to"], "to": step["path"]}
    return {"do": "rmdir", "path": step["path"], "strict": strict} if step["do"] == "mkdir" \
        else {"do": "mkdir", "path": step["path"]}


def do(lib: OpenLibrary, step: dict) -> None:
    """Can be repeated."""
    path = step["path"]
    if step["do"] == "mkdir":
        if not lib.is_dir(path):
            if lib.exists(path):
                raise CannotEdit("occupied", path)
            lib.mkdir(path)
    elif step["do"] == "rmdir":
        if lib.is_dir(path) and not lib.rmdir_if_empty(path) and step["strict"]:
            raise CannotEdit("not_empty", path)
    else:
        here, there = lib.exists(path), lib.exists(step["to"])
        if here and there:
            raise CannotEdit("occupied", step["to"])
        if not here and not there:
            raise CannotEdit("folder_gone", path)
        if here:
            lib.rename_new(path, step["to"])


def parents(lib: OpenLibrary, path: str) -> list[dict]:
    """What has to be made so that something can go back to its place."""
    parts = path.split("/")[:-1]
    return [{"do": "mkdir", "path": p} for n in range(1, len(parts) + 1) if not lib.is_dir(p := "/".join(parts[:n]))]


class Folders:
    def __init__(self, library: Library, data_dir: Path, store: Store, reserved: int = 0):
        self.library, self.data_dir, self.store, self.reserved = library, Path(data_dir), store, reserved

    def run(self, edit: dict) -> None:
        request = edit["request"]
        if request["action"] == "purge":
            return self._purge(edit)
        if request["action"] == "retire":
            return self._retire(edit)
        if request["action"] == "suffix":
            return self._suffix(edit)
        if request["action"] in FIXES:
            return self._fix(edit)
        action, path, to = request["action"], request["path"], request.get("to")
        with self.library.opened() as lib:
            try:
                seen = look(self.library, self.data_dir, action, path, to)
            except songs.Invalid as err:
                raise CannotEdit("invalid", str(err)) from err
            if seen["version"] != request["version"]:
                raise CannotEdit("changed_folder", path)
            record = {"kind": "folder", "undoing": False, "action": action, "groups": index.groups_in(self.data_dir, path),
                      "details": [{k: seen[k] for k in ("action", "from", "to", "files", "size")}], "trash": None}
            if action == "create":
                record["steps"] = [{"do": "mkdir", "path": path}]
            elif action == "move" and same_name(path) == same_name(to):
                # Only the capitals change: many shares see it as the same name.
                middle = f"{index.TEMP_PREFIX}{secrets.token_hex(8)}"
                record["steps"] = [{"do": "move", "path": path, "to": middle}, {"do": "move", "path": middle, "to": to}]
            elif action == "move":
                record["steps"] = [{"do": "move", "path": path, "to": to}]
            elif seen["files"]:
                record["trash"], record["steps"] = trash_steps(lib, path)
            else:
                record["steps"] = self._empty(lib, path)
            self._follow(lib, edit["id"], record)
        self._finish(edit, record)

    def _retire(self, edit: dict) -> None:
        """The originals of songs already converted."""
        from .convert import retire
        files = edit["request"]["files"]
        with self.library.opened() as lib:
            entry, steps = retire(lib, files, self.data_dir / "convert", self.reserved)
            record = {"kind": "folder", "undoing": False, "action": "retire", "groups": [[f["path"] for f in files]], "trash": entry, "steps": steps,
                      "details": [{"action": "delete", "from": f["path"], "to": TRASH, "files": 1, "size": f["size"]} for f in files]}
            self._follow(lib, edit["id"], record)
        self._finish(edit, record)

    def _suffix(self, edit: dict) -> None:
        """A video that is an MP4 inside with another name: Music Assistant only knows it by its name."""
        from .convert import seen
        from .videos import RENAMED, is_video
        files = edit["request"]["files"]
        with self.library.opened() as lib:
            for f in files:
                if not lib.exists(f["path"]) or seen(lib.stat(f["path"])) != f["version"]:
                    raise CannotEdit("changed", f["path"])
                if Path(f["path"]).suffix.lower() not in RENAMED or f["new"] != f["path"][:f["path"].rindex(".")] + ".mp4":
                    raise CannotEdit("not_an_mp4", f["path"])
                with lib.reading(f["path"]) as path:
                    if not is_video(path, f["new"]):
                        raise CannotEdit("not_an_mp4", f["path"])
                parent = f["path"].rpartition("/")[0]
                if any(same_name(n) == same_name(f["new"].rpartition("/")[2]) for n in lib.list(parent)):
                    raise CannotEdit("occupied", f["new"])
            record = {"kind": "folder", "undoing": False, "action": "suffix", "groups": [[f["path"] for f in files]], "trash": None,
                      "steps": [{"do": "move", "path": f["path"], "to": f["new"]} for f in files],
                      "details": [{"action": "suffix", "from": f["path"], "to": f["new"], "files": 1, "size": lib.stat(f["path"]).st_size} for f in files]}
            self._follow(lib, edit["id"], record)
        self._finish(edit, record)

    def _fix(self, edit: dict) -> None:
        """A song goes to the trash and, if there is one, the new one takes its place."""
        from .repair import new_place
        request, ident = edit["request"], edit["id"]
        old, action = request["files"][0]["path"], request["action"]
        with self.library.opened() as lib:
            if not lib.exists(old) or lib.digest(old) != request["original"] if request.get("original") else not lib.exists(old) or _seen(lib, old) != request["version"]:
                raise CannotEdit("changed", old)
            size = lib.stat(old).st_size
            entry, steps = trash_steps(lib, old)
            record = {"kind": "folder", "undoing": False, "action": action, "trash": entry, "groups": [[old]], "careful": True}
            if action == "bin":
                beside, stem = songs.lyrics_file(old), same_name(Path(old).stem)
                alone = not any(same_name(Path(n).stem) == stem and n != Path(old).name and Path(n).suffix.lower() != ".lrc" for n in lib.list(old.rpartition("/")[0]))
                if beside and alone and lib.exists(beside):
                    steps.append({"do": "move", "path": beside, "to": f"{steps[-1]['to'].rpartition('/')[0]}/{beside.rpartition('/')[2]}"})
                new = None
            else:
                source = self.store.edit_folder(ident) / request["made"]["file"]
                if not source.is_file() or hash_range(source) != request["made"]["digest"]:
                    raise CannotEdit("repaired_gone", old)
                new, temp = new_place(lib, old, source.suffix), f"{index.TEMP_PREFIX}{secrets.token_hex(8)}"
                # Its name is written down before it is made, so that after a cut it can be taken away.
                self.store.journal(ident, {"kind": "folder", "preparing": temp})
                guard.checkpoint("journal")
                lib.mkdir(temp)
                lib.copy_in(source, f"{temp}/new")
                lib.copy_mode(old, f"{temp}/new")
                if lib.digest(f"{temp}/new") != request["made"]["digest"]:
                    raise OSError("lo escrito no coincide con lo esperado")
                record |= {"temp": temp, "made": request["made"]["digest"], "groups": [[old, new]]}
                steps += [{"do": "move", "path": f"{temp}/new", "to": new}, {"do": "rmdir", "path": temp, "strict": False}]
            record |= {"steps": steps, "details": [{"action": action, "from": old, "to": new or TRASH, "files": 1, "size": size, "filled": (request.get("made") or {}).get("filled")}]}
            self._follow(lib, ident, record)
        self._finish(edit, record)

    def _unfix(self, lib: OpenLibrary, edit: dict) -> dict:
        """The one that was there comes back, and the one that took its place goes to the trash: nothing is lost."""
        old, d = edit["record"], edit["record"]["details"][0]
        moves = [turned(s) for s in reversed(old["steps"]) if s["do"] != "rmdir" and not (old.get("temp") and s["path"].startswith(old["temp"]))]
        steps = parents(lib, d["from"])
        if d["to"] != TRASH:
            there = lib.exists(d["to"])
            if (not there or lib.digest(d["to"]) != old["made"]) and not edit["request"].get("anyway"):
                raise CannotEdit("edited_since", d["to"])
            if there:  # whatever has been done to it goes to the trash with it
                entry, more = trash_steps(lib, d["to"])
                old, steps = {**old, "returned": entry}, steps + more
        return {**old, "kind": "folder", "undoing": True, "steps": [*steps, *moves]}

    def _empty(self, lib: OpenLibrary, path: str) -> list[dict]:
        """A folder without files may have other empty ones inside."""
        inside = [step for name in lib.list(path) for step in self._empty(lib, f"{path}/{name}")]
        return [*inside, {"do": "rmdir", "path": path, "strict": True}]

    def undo(self, edit: dict) -> None:
        old = edit["record"]
        with self.library.opened() as lib:
            if old["action"] in FIXES:
                record = self._unfix(lib, edit)
                self._follow(lib, edit["id"], record)
                return self._finish(edit, record)
            steps = [turned(s, old["action"] == "create") for s in reversed(old["steps"])]
            missing = []
            for step in steps:
                if step["do"] == "move" and not step["to"].startswith(index.TEMP_PREFIX):
                    missing += parents(lib, step["to"])
            record = {**old, "kind": "folder", "undoing": True, "steps": [*missing, *steps]}
            self._follow(lib, edit["id"], record)
        self._finish(edit, record)

    def _follow(self, lib: OpenLibrary, ident: str, record: dict) -> None:
        self.store.journal(ident, record)
        guard.checkpoint("journal")
        done = record.get("returning")
        try:
            for n, step in enumerate(record["steps"] if done is None else []):
                if n < record.get("at", 0):
                    continue
                done = n
                if record.get("careful") and n != record.get("at", 0):
                    # Two of them may use the same name, so after a cut they cannot begin again from the first one.
                    record["at"] = n
                    self.store.journal(ident, record)
                    guard.checkpoint("journal")
                after = record["steps"][n + 1:n + 2]
                if after and after[0]["path"] == step.get("to") and not lib.exists(step["to"]) \
                        and not lib.exists(step["path"]) and lib.exists(after[0]["to"]):
                    continue  # after a cut: it has already gone through the name in between
                try:
                    do(lib, step)
                except PermissionError:
                    if step["do"] != "rmdir" or step["strict"]:
                        raise  # an empty folder that cannot be taken away is no reason to undo what is done
        except (CannotEdit, FileExistsError, PermissionError) as err:
            self._back(lib, ident, record, done)
            if isinstance(err, CannotEdit):
                raise
            raise CannotEdit("not_allowed" if isinstance(err, PermissionError) else "occupied") from err
        if "returning" in record:
            self._back(lib, ident, record, record["returning"])
            raise CannotEdit("changed_folder")

    def _back(self, lib: OpenLibrary, ident: str, record: dict, done: int) -> None:
        """After a cut it goes on from where it was: a step done twice could take the original for the new one."""
        record["returning"] = done
        self.store.journal(ident, record)
        guard.checkpoint("journal")
        for n in reversed(range(done)):
            step = record["steps"][n]
            try:
                do(lib, turned(step))
            except (CannotEdit, FileExistsError):
                pass  # somebody has put something there: it stays where it is, whole
            except PermissionError:
                if step["do"] == "move":
                    raise  # it has to go back: it will be tried again
            record["returning"] = n
            self.store.journal(ident, record)
            guard.checkpoint("journal")
        self._clear(lib, None if record["undoing"] else record.get("temp"), record.get("made"))
        with self.store.change() as db:
            self.store.close(db, ident)

    @staticmethod
    def _clear(lib: OpenLibrary, temp: str | None, made: str | None = None) -> None:
        """`made`: nothing else is deleted. Without it, only this application can have put it there."""
        if temp and lib.is_dir(temp):
            for name in lib.list(temp):
                if not made or lib.digest(f"{temp}/{name}") == made:
                    lib.unlink(f"{temp}/{name}")
            with contextlib.suppress(PermissionError):
                lib.rmdir_if_empty(temp)

    def recover(self, ident: str, record: dict) -> None:
        with self.library.opened() as lib:
            if "preparing" in record:  # nothing has been touched yet: it will be tried again
                self._clear(lib, record["preparing"])
                with self.store.change() as db:
                    self.store.close(db, ident)
                return
            self._follow(lib, ident, record)
        self._finish(self.store.get_edit(ident), record)

    def _finish(self, edit: dict, record: dict) -> None:
        """Can be repeated."""
        undoing, action, groups = record["undoing"], record["action"], record["groups"]
        if action == "move":
            path, to = record["details"][0]["from"], record["details"][0]["to"]
            index.keep_up(self.store, index.moved, self.library, self.data_dir, *((to, path) if undoing else (path, to)))
        elif action == "suffix":
            pairs = [(d["from"], d["to"]) for d in record["details"]]
            index.keep_up(self.store, index.renamed, self.library, self.data_dir, [(b, a) for a, b in pairs] if undoing else pairs)
        elif action == "retire" and undoing:
            index.keep_up(self.store, index.back, self.library, self.data_dir, groups[0])
        elif action == "delete" and undoing:
            index.keep_up(self.store, index.restore, self.library, self.data_dir, groups)
        elif action in FIXES:
            gone, came = [d["from"] for d in record["details"]], [d["to"] for d in record["details"] if d["to"] != TRASH]
            if undoing:
                gone, came = came, gone
            if known := index.remembered(self.data_dir, gone[0]) if gone else {}:
                self.store.remember({record["details"][0]["from"]: known})
            index.keep_up(self.store, index.swapped, self.library, self.data_dir, gone, came)
            self.store.forget_checked(gone)
            self.store.note_checked([(p, at, problems.look(self.library, p)) for p in came if Path(p).suffix.lower() in TYPES and (at := problems.seen(self.library, p))])
        elif action in ("delete", "retire"):
            index.keep_up(self.store, index.remove, self.library, self.data_dir, [f for g in groups for f in g])
        if action not in FIXES:
            self.store.set_meta("check", True)  # those that cannot be read may be in another place now
        guard.checkpoint("indexed")
        kept = {k: record[k] for k in ("steps", "action", "groups", "details", "trash", "temp", "made", "careful") if k in record}
        name = FIXES.get(action) or {"create": "folder_created", "move": "folder_moved", "retire": "trashed", "suffix": "video_renamed", "delete": "trashed" if record["trash"] else "folder_deleted"}[action]
        who = edit["request"].get("undone_by") if undoing else [edit["user"], edit["user_name"]]
        with self.store.change() as db:
            if undoing:
                self.store.update_edit(edit["id"], db, state="undone", reason=None, message=None, record={**edit["record"], **{k: record[k] for k in ("returned",) if k in record}})
            else:
                self.store.update_edit(edit["id"], db, state="done", reason=None, message=None, record=kept)
            self.store.log(*who, "edit_undone" if undoing else name, edit["title"], None, db, ref=f"cambio/{edit['id']}")
            self.store.close(db, edit["id"])
        if action in FIXES:
            shutil.rmtree(self.store.edit_folder(edit["id"]), ignore_errors=True)

    # --- Emptying the trash: the only thing here that cannot be undone

    def _purge(self, edit: dict) -> None:
        entries = edit["request"]["entries"]
        with self.library.opened() as lib:
            for entry in entries:
                try:
                    lib.remove_from_trash(entry)
                except (UnsafePath, PermissionError) as err:
                    raise CannotEdit("not_emptied", entry) from err
        with self.store.change() as db:
            self.store.purged(entries, db)
            self.store.update_edit(edit["id"], db, state="purged", reason=None, message=None,
                                   record={"details": [{"action": "purge", "files": edit["request"]["files"]}]})
            self.store.log(edit["user"], edit["user_name"], "purged", edit["title"], None, db, ref=f"cambio/{edit['id']}")


def trash(library: Library, store: Store) -> list[dict]:
    """What is in the trash now, whoever put it there."""
    where = library.root / TRASH
    if where.is_symlink() or not where.is_dir():
        return []
    known, returned = {e["record"].get("trash"): e for e in store.trashed()}, store.returned()
    out = []
    for name in sorted(os.listdir(where), reverse=True):
        one = where / name
        content = _content(one) if one.is_dir() and not one.is_symlink() else [(name, one.lstat().st_size, 0)]
        edit = known.get(name)
        out.append({"entry": name, "files": len(content), "size": sum(c[1] for c in content),
                    "list": sorted(c[0] for c in content)[:SHOWN],
                    "edit": edit and edit["id"], "title": edit["title"] if edit else returned[name][0] if name in returned else name, "returned": name in returned,
                    "user_name": edit and edit["user_name"], "replaced": bool(edit) and edit["record"].get("action") in ("repair", "swap"), "at": edit["created"] if edit else returned[name][1] if name in returned else None})
    return out
