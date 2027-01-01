"""Bring back what a copy has. A copy may be damaged or made to do harm: it is checked before
anything else, and a ZIP is only opened for the first time in a process with limits.

First it is compared with the library, which only reads. What a person accepts becomes a series
of edits, so a cut or an undo work as with any other change.
"""

import hashlib
import json
import os
import stat
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from . import copies, songs, tags, videos
from .audio import CHUNK, audio_range, hash_range
from .copies import MAX_INDEX, MAX_ZONE, MUSIC, good_path, good_size
from .editor import CannotEdit, Editor
from .folders import visible
from .guard import Library, OpenLibrary, UnsafePath, split
from .intake import Rejected, _check_name, limited, limited_child
from .tags import UnsupportedFile

BATCH_FILES, BATCH_SIZE = 100, 512 * 1024 ** 2
MAX_ENTRIES, MAX_TOTAL = 400_000, 64 * 1024 ** 3
SHOWN = 200
ADMITTED = {".flac", ".m4a", ".mp3", ".wav", ".wma", ".ogg", ".oga", ".opus", ".aif", ".aiff", ".ape", ".wv", ".dsf",
            ".dff", ".mka", ".aac", ".mp4", ".m4b", ".mpc", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".lrc", ".txt", ".cue",
            ".log", ".m3u", ".m3u8", ".pls", ".nfo", ".pdf", *videos.KINDS}
ONLY = {None: None, "covers": "cover", "lyrics": "lyrics"}
SIGNS = {".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff", ".png": b"\x89PNG\r\n\x1a\n", ".gif": b"GIF8", ".webp": b"RIFF", ".pdf": b"%PDF"}
TEXTS = {".lrc", ".txt", ".cue", ".log", ".m3u", ".m3u8", ".pls", ".nfo"}
NOT_WHOLE = "La copia está incompleta o dañada. No se ha cambiado nada"


# --- Runs in the limited process: everything a ZIP says is checked here --------------------------------------

def _digest(z: zipfile.ZipFile, name: str) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with z.open(name) as f:
        while data := f.read(CHUNK):
            digest.update(data)
            size += len(data)
    return digest.hexdigest(), size


def _inside(path) -> bool:
    try:
        return isinstance(path, str) and all(map(visible, split(path)))
    except UnsafePath:
        return False


def _real(z: zipfile.ZipFile, name: str, suffix: str) -> bool:
    """Whether the beginning is that of its type."""
    with z.open(name) as f:
        head = f.read(4096)
    if suffix in SIGNS:
        return head.startswith(SIGNS[suffix]) and (suffix != ".webp" or head[8:12] == b"WEBP")
    return suffix not in TEXTS or b"\0" not in head or head[:2] in (b"\xff\xfe", b"\xfe\xff")


def _is_sha(text) -> bool:
    return isinstance(text, str) and len(text) == 64 and not set(text) - set("0123456789abcdef")


def tidy(raw: dict) -> dict:
    """Keep only what is expected from the list of a copy."""
    if not isinstance(raw, dict) or raw.get("format") != copies.FORMAT or raw.get("kind") not in ("ligera", "completa"):
        raise Rejected("No es una copia de esta aplicación, o es de una versión más nueva")
    files = [{"path": f["path"], "size": f["size"], "sha256": f["sha256"]} for f in raw["files"]]
    found = [{"path": s["path"], "audio": s["audio"], "zones": s["zones"], "parts": s["parts"], "cover": s.get("cover"),
              "lyrics": (s.get("fields") or {}).get("lyrics")} for s in raw.get("songs", [])]
    paths = [one["path"] for one in (*files, *found)]
    if len(paths) != len(set(paths)):
        raise Rejected(NOT_WHOLE)
    if not all(map(_inside, paths)):
        raise Rejected("La copia contiene una ruta no permitida")
    odd = [p for p in paths if not good_path(p)]  # one of them does not spoil the rest
    files, found = ([one for one in group if good_path(one["path"])] for group in (files, found))
    if not all(_is_sha(f["sha256"]) and type(f["size"]) is int for f in files) or not all(
            _is_sha(s["audio"]) and len(s["zones"]) == len(s["parts"]) == 2 and all(map(_is_sha, s["zones"]))
            and all(_is_sha(p) for zone in s["parts"] for p in zone)
            and Path(s["path"]).suffix.lower() in tags.WRITABLE for s in found):
        raise Rejected(NOT_WHOLE)
    return {"kind": raw["kind"], "created": float(raw["created"]), "files": files, "songs": found,
            "ignored": [p.encode("utf-8", "replace").decode() for p in odd[:100]]}


def check_zip(path: Path, untrusted: bool) -> dict:
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            for e in infos:
                _check_name(e.orig_filename)
                if e.flag_bits & 1:
                    raise Rejected("El ZIP tiene contraseña")
                if stat.S_IFMT(e.external_attr >> 16) not in (0, stat.S_IFREG, stat.S_IFDIR):
                    raise Rejected("El ZIP contiene enlaces o archivos especiales")
            names = {e.filename: e.file_size for e in infos}
            if len(infos) > MAX_ENTRIES or len(names) != len(infos) or sum(names.values()) > MAX_TOTAL:
                raise Rejected("La copia tiene un contenido desmedido o repetido")
            if copies.INDEX not in names or names[copies.INDEX] > MAX_INDEX:
                raise Rejected("Ese ZIP no es una copia de esta aplicación")
            found = tidy(json.loads(z.read(copies.INDEX)))
            prefix = "archivos" if found["kind"] == "ligera" else MUSIC
            out = []
            for f in found["files"]:
                if found["kind"] == "ligera" and not good_size(f["path"], names.get(f"{prefix}/{f['path']}", 0)):
                    raise Rejected("La copia tiene un contenido desmedido o repetido")
                if _digest(z, f"{prefix}/{f['path']}") != (f["sha256"], f["size"]):
                    raise Rejected(NOT_WHOLE)
                suffix = Path(f["path"]).suffix.lower()
                if found["kind"] == "ligera":
                    good = suffix == ".lrc" or f["path"].rpartition("/")[2].lower() in copies.EXTRAS
                else:
                    good = suffix in ADMITTED
                if untrusted and not (good and _real(z, f"{prefix}/{f['path']}", suffix)):
                    out.append(f["path"])
            left = set(out)
            found["files"] = [f for f in found["files"] if f["path"] not in left]
            found["ignored"] = [*found["ignored"], *out][:100]
            seen = {}
            for s in found["songs"]:
                for wanted, parts in zip(s["zones"], s["parts"]):
                    whole, total = hashlib.sha256(), 0
                    for p in parts:
                        name = next((n for n in (f"zonas/{p}", f"imagenes/{p}") if n in names), None)
                        total += names[name] if name else 0
                        if not name or total > MAX_ZONE:
                            raise Rejected(NOT_WHOLE)
                        data = z.read(name)
                        whole.update(data)
                        if p not in seen:
                            seen[p] = hashlib.sha256(data).hexdigest() == p
                        if not seen[p]:
                            raise Rejected(NOT_WHOLE)
                    if whole.hexdigest() != wanted:
                        raise Rejected(NOT_WHOLE)
            return found
    except Rejected:
        raise
    except Exception as err:
        raise Rejected(NOT_WHOLE) from err


def _run(folder: Path, job: dict) -> dict:
    if job["what"] == "zip":
        (folder / "index.json").write_text(json.dumps(check_zip(Path(job["path"]), job["untrusted"])))
        return {}
    try:  # one song, before it goes near the library
        path = Path(job["path"])
        tags.read_fields(path)
        audio_range(path)
        return {}
    except UnsupportedFile as err:
        if path.suffix.lower() in tags.TYPES:
            raise Rejected(str(err)) from err
        return {}  # a video that cannot be edited may be perfectly well: it is enough that reading it does no harm


# --- Where the files of a copy are -----------------------------------------------------------------------------

class Damaged(Exception):
    pass


class ZipSource:
    """A ZIP already checked."""

    def __init__(self, path: Path, untrusted: bool):
        self.path, self.untrusted = path, untrusted

    def locate(self, entry: dict) -> str:
        return f"{MUSIC}/{entry['path']}"

    def fetch(self, at: str, sha: str, target: Path, size: int) -> None:
        with zipfile.ZipFile(self.path) as z, z.open(at) as f:
            _copy(f, sha, target, size)

    def zone(self, parts: list[str]) -> bytes:
        with zipfile.ZipFile(self.path) as z:
            there = set(z.namelist())
            return b"".join(z.read(f"zonas/{p}" if f"zonas/{p}" in there else f"imagenes/{p}") for p in parts)


class VaultSource:
    """The network folder of the full copies."""
    untrusted = False

    def __init__(self, vault: Library, version: str):
        self.vault, self.version = vault, version

    def locate(self, entry: dict) -> str:
        for place in copies.places(self.vault.root, self.version, entry["path"]):
            try:
                path = self.vault.resolve(place)
                if path.is_file() and path.stat().st_size == entry["size"] and hash_range(path) == entry["sha256"]:
                    return place
            except (UnsafePath, FileNotFoundError):
                pass
        self.vault.require_readable()  # is it the file or the whole folder?
        raise Damaged(entry["path"])

    def fetch(self, at: str, sha: str, target: Path, size: int) -> None:
        # A copy made meanwhile may have moved it.
        rel = at.split("/", 1)[1] if at.startswith(f"{MUSIC}/") else at.split("/", 2)[2]
        for place in (at, *copies.places(self.vault.root, self.version, rel)):
            try:
                with self.vault.reading(place) as path, open(path, "rb") as f:
                    return _copy(f, sha, target, size)
            except (UnsafePath, FileNotFoundError, Damaged):
                pass
        self.vault.require_readable()
        raise Damaged(rel)


def _copy(source, sha: str, target: Path, size: int) -> None:
    digest, left = hashlib.sha256(), size
    with open(target, "wb") as out:
        while data := source.read(CHUNK):
            left -= len(data)
            if left < 0:
                raise Damaged(str(target.name))
            digest.update(data)
            out.write(data)
    if digest.hexdigest() != sha:
        raise Damaged(str(target.name))


# --- Comparing: only reads. Generators, so that the worker can do other things between one file and the next ----

def within(path: str, scope: str) -> bool:
    return not scope or path == scope or path.startswith(f"{scope}/")


def _there(library: Library, rel: str) -> Path | None | bool:
    """The file, None if there is nothing, or False if something else is in the way."""
    try:
        at = library.root
        for n, part in enumerate(parts := split(rel)):
            at = at / part
            st = os.lstat(at)
            if not (stat.S_ISREG if n == len(parts) - 1 else stat.S_ISDIR)(st.st_mode):
                return False
        return at
    except FileNotFoundError:
        return None


def _compared(library: Library, rel: str, entry: dict) -> dict:
    path = _there(library, rel)
    if path is False:
        return {"path": rel, "action": "missing"}
    now = None
    if path:
        now = hash_range(path)
        if now == entry["sha256"]:
            return {"path": rel, "action": "same"}
    return {"path": rel, "action": "change" if path else "add", "size": entry["size"], "sha256": entry["sha256"], "now": now}


def compare_full(library: Library, source, found: dict, scope: str):
    """Yields each file with what would happen to it."""
    for entry in found["files"]:
        if not within(entry["path"], scope):
            continue
        out = _compared(library, entry["path"], entry)
        if out["action"] in ("add", "change"):
            try:
                out["at"] = source.locate(entry)
            except Damaged:
                out = {"path": entry["path"], "action": "damaged"}
        yield out


def _audio_of(library: Library, rel: str) -> str | None:
    try:
        return copies.audio_id(library.resolve(rel))
    except (UnsupportedFile, UnsafePath, OSError):
        library.require_readable()
        return None


def compare_light(library: Library, found: dict, scope: str, only: str | None):
    """A song is known by its audio: it may have another name or be in another folder. Yields None while it searches."""
    chosen = [s for s in found["songs"] if within(s["path"], scope)]
    matched: dict[str, str] = {}
    for s in chosen:
        if _there(library, s["path"]) and _audio_of(library, s["path"]) == s["audio"]:
            matched[s["path"]] = s["path"]
        yield None
    lost = defaultdict(list)
    for s in chosen:
        if s["path"] not in matched:
            lost[s["audio"]].append(s["path"])
    doubtful = set()
    if lost:
        # A file that is where the copy says belongs to that song, even if another one sounds the same.
        own, there = {s["path"]: s["audio"] for s in found["songs"]}, defaultdict(list)
        for rel, _, _ in copies.walk(library.root):
            if Path(rel).suffix.lower() in tags.WRITABLE and rel not in matched:
                audio = _audio_of(library, rel)
                if audio in lost and own.get(rel) != audio:
                    there[audio].append(rel)
                yield None
        for audio, wanted in lost.items():
            pairs, sure = _pair(wanted, there[audio])
            matched |= pairs
            doubtful |= set() if sure else set(wanted) - set(pairs)

    folders = defaultdict(Counter)  # where each folder of the copy is now
    for old, new in matched.items():
        old, new = old.split("/")[:-1], new.split("/")[:-1]
        while old and new:
            folders["/".join(old)]["/".join(new)] += 1
            old, new = old[:-1], new[:-1]
    field = ONLY[only]
    for s in chosen:
        if s["path"] not in matched:
            yield {"path": s["path"], "action": "doubtful" if s["path"] in doubtful else "missing"}
            continue
        rel = matched[s["path"]]
        now = [copies.sha(e) for e in copies.zones(library.resolve(rel))]
        same = now == s["zones"]
        if field and not same:
            value = tags.read_fields(library.resolve(rel))[field]
            same = (value and copies.sha(value) if field == "cover" else value or None) == (s[field] or None)
        yield {"path": rel, "action": "same" if same else "change", "size": 0, "audio": s["audio"], "parts": s["parts"],
               "zones": s["zones"], "now": now, "only": field, **({"was": s["path"]} if rel != s["path"] else {})}
    pairs = sorted(matched.items(), key=lambda m: bool(songs.lyrics_file(m[0])))  # a song goes before a video with the same name
    of_songs = {songs.sidecar(s["path"]) for s in found["songs"] if songs.lyrics_file(s["path"])}  # also of those that are missing now
    stems = {songs.sidecar(old): songs.sidecar(new) for old, new in pairs if songs.lyrics_file(old) or songs.sidecar(old) not in of_songs}
    for f in found["files"]:
        lyric = f["path"].lower().endswith(".lrc")
        if not within(f["path"], scope) or only and lyric != (only == "lyrics"):
            continue
        folder, _, name = f["path"].rpartition("/")
        if lyric:
            rel = stems.get(f["path"]) or (f["path"] if _there(library, f["path"]) else None)
        elif folders[folder]:
            rel = f"{folders[folder].most_common(1)[0][0]}/{name}"
        else:
            rel = f["path"] if _there(library, f["path"]) else None
        if not rel:
            yield {"path": f["path"], "action": "missing"}
            continue
        yield {**_compared(library, rel, f), "file": f["path"]}


def _pair(wanted: list[str], there: list[str]) -> tuple[dict[str, str], bool]:
    """Files with the same audio. If it is not clear which is which, a person has to see it."""
    if len(wanted) == len(there) == 1:
        return {wanted[0]: there[0]}, True
    pairs = {}
    for one in wanted:
        for tell in (lambda p: p.split("/")[-2:], lambda p: p.split("/")[-1:]):
            near = [p for p in there if tell(p) == tell(one) and p not in pairs.values()]
            if len(near) == 1 and sum(tell(w) == tell(one) for w in wanted) == 1:
                pairs[one] = near[0]
                break
    return pairs, not there or len(pairs) == len(wanted)


def batches(entries: list[dict]) -> list[list[dict]]:
    """Folder by folder, in parts that do not fill the disk nor make others wait."""
    out, size, last = [], 0, None
    for e in sorted(entries, key=lambda e: (e["path"].rpartition("/")[0], "file" in e, e["path"])):
        folder = e["path"].rpartition("/")[0]
        if not out or folder != last or len(out[-1]) >= BATCH_FILES or size + e["size"] > BATCH_SIZE:
            out.append([])
            size = 0
        out[-1].append(e)
        size, last = size + e["size"], folder
    return out


# --- Writing: a part of a restoration is an edit ---------------------------------------------------------------

def plan(editor: Editor, source, entries: list[dict], lib: OpenLibrary, edit: dict, record: dict) -> list[dict]:
    base, details = editor.folder(edit["id"]), []
    work = base / "work"
    for n, e in enumerate(entries):
        editor._progress(edit, n, len(entries))
        rel, suffix, before = e["path"], Path(e["path"]).suffix.lower(), len(record["ops"])
        if "audio" in e:
            _song(editor, source, e, lib, record, base)
            kind = e["only"] or "restored"
        else:
            old, new = None, work / f"new{suffix}"
            editor.room_for(base, 2 * e["size"])
            if lib.exists(rel) != bool(e["now"]):
                raise CannotEdit("changed", rel)
            if e["now"]:
                old = work / f"old{suffix}"
                lib.copy_out(rel, old)
                if hash_range(old) != e["now"]:
                    raise CannotEdit("changed", rel)
            try:
                source.fetch(f"archivos/{e['file']}" if "file" in e else e["at"], e["sha256"], new, e["size"])
            except Damaged as err:
                raise CannotEdit("copy_damaged", rel) from err
            if source.untrusted and suffix in tags.WRITABLE:
                _inspect(new, rel)
            _folders_for(lib, record, rel)
            editor._add(lib, record, base, rel, old, new)
            name = rel.rpartition("/")[2].lower()
            kind = "cover" if name in songs.COVER_NAMES else "artist_image" if name in songs.ARTIST_NAMES else \
                "lyrics" if suffix == ".lrc" else "restored"
        if len(record["ops"]) > before:
            details.append({"path": rel, "fields": {kind: [bool(e["now"]), True]}})
    if not record["ops"]:
        raise CannotEdit("nothing")
    return details


def _inspect(path: Path, rel: str) -> None:
    try:
        limited("mlm.restore", path.parent, {"what": "song", "path": str(path)}, 120)
    except Rejected as err:
        raise CannotEdit("copy_damaged", rel) from err


def _folders_for(lib: OpenLibrary, record: dict, rel: str) -> None:
    parts = rel.split("/")[:-1]
    for n in range(1, len(parts) + 1):
        folder = "/".join(parts[:n])
        if folder not in record["dirs"] and not lib.is_dir(folder):
            record["dirs"].append(folder)


def _song(editor: Editor, source, e: dict, lib: OpenLibrary, record: dict, base: Path) -> None:
    """The audio that is there now, with the tags of the copy around."""
    rel, suffix = e["path"], Path(e["path"]).suffix.lower()
    now, whole = base / "work" / f"now{suffix}", base / "work" / f"whole{suffix}"
    if not lib.exists(rel):
        raise CannotEdit("changed", rel)
    with lib.reading(rel) as path:
        editor.room_for(base, 3 * path.stat().st_size)
    lib.copy_out(rel, now)
    if [copies.sha(z) for z in copies.zones(now)] != e["now"] or copies.audio_id(now) != e["audio"]:
        raise CannotEdit("changed", rel)
    start, end = audio_range(now)
    head, tail = (source.zone(p) for p in e["parts"])
    with open(whole, "wb") as out, open(now, "rb") as f:
        out.write(head)
        f.seek(start)
        left = end - start
        while left and (data := f.read(min(CHUNK, left))):
            left -= len(data)
            out.write(data)
        out.write(tail)
    if source.untrusted:
        _inspect(whole, rel)
    try:
        # Only the tags may differ, also in where the audio begins and ends.
        if audio_range(whole) != (len(head), len(head) + end - start):
            raise CannotEdit("copy_damaged", rel)
        editor.same_sound(now, whole, rel)
        if e["only"]:
            value = tags.read_fields(whole)[e["only"]]
            if (value or None) != (tags.read_fields(now)[e["only"]] or None):
                editor._song(lib, record, base, rel, now, {e["only"]: value or None}, None)
            return
    except UnsupportedFile as err:
        raise CannotEdit("copy_damaged", rel) from err
    editor._add(lib, record, base, rel, now, whole)


if __name__ == "__main__":
    limited_child(_run)
