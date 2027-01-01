"""Backup copies, in formats that can be opened without this application.

- Light: a ZIP with the tags, pictures and lyrics of every song, but not the audio.
- Full, by download: ZIP files with the music as it is and a list with the checksum of each file.
- Full, in another network folder: `musica` is the library as it was in the last copy, and
  `anteriores` keeps what each copy replaced, for as long as the versions that need it.
"""

import errno
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import time
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path

from . import VERSION, index, songs, tags
from .audio import CHUNK, audio_range
from .folders import visible
from .guard import Library, LibraryUnavailable, OpenLibrary, UnsafePath, split
from .settings import Settings
from .store import PRIVATE, Store
from .tags import UnsupportedFile

log = logging.getLogger("mlm.copies")
FORMAT = 1
MAX_INDEX, MAX_ZONE = 400 * 1024 ** 2, 64 * 1024 ** 2
MAX_WORDS, MAX_PICTURE = 1024 ** 2, 32 * 1024 ** 2
KEEP_DAYS, FORCED_DAYS = 7, 30  # a copy is not removed before, however many are made
INDEX, README = "indice.json", "LEEME.txt"
MUSIC, OLD, LISTS = "musica", "anteriores", "indices"
STAMP = re.compile(r"\d{4}-\d{2}-\d{2}_\d{6}")
TEMP = f"{index.TEMP_PREFIX}copia"
SAMPLE = 256 * 1024
BIG_PICTURE = 4096
MARGIN = 100 * 1024 ** 2
EXTRAS = songs.COVER_NAMES | songs.ARTIST_NAMES
TEXTS = {
    "ligera": """Copia ligera de la biblioteca musical. No contiene el audio.

indice.json   Qué dice cada canción (título, artista, letra...) y qué partes forman sus etiquetas.
archivos/     Carátulas, fotos de artista y letras .lrc, con su carpeta original.
imagenes/     Carátulas que estaban dentro de las canciones.
zonas/        El resto de las etiquetas, tal como estaban en los archivos.
historial.json y ajustes.json son solo informativos.
""",
    "completa": """Copia completa de la biblioteca musical.

musica/       Los archivos, en sus carpetas originales. Se pueden escuchar con cualquier programa.
indice.json   Lista de archivos con su suma de comprobación SHA-256.
""",
    "destino": """Copia completa de la biblioteca musical. No cambies nada de esta carpeta a mano.

musica/       La biblioteca tal como estaba en la última copia. Se puede escuchar con cualquier programa.
anteriores/   Lo que cada copia sustituyó o quitó, por fecha.
indices/      Qué archivos tenía la biblioteca en cada copia, con su suma de comprobación SHA-256.
""",
}


class CopyFailed(Exception):
    """The message is shown to the person. `ask`: it can be done if a person says so."""

    def __init__(self, message: str, ask: bool = False):
        super().__init__(message)
        self.ask = ask


def stamp(at: float | None = None) -> str:
    return time.strftime("%Y-%m-%d_%H%M%S", time.localtime(at))


def walk(root: Path) -> list[tuple[str, int, int]]:
    """(path, size, time) of what a person has in the library. Neither the trash nor what is half done."""
    found = []

    def broken(err):
        raise err
    for where, folders, names in os.walk(root, onerror=broken):
        folders[:] = sorted(f for f in folders if visible(f))
        for name in sorted(names):
            path = os.path.join(where, name)
            if visible(name) and stat.S_ISREG((st := os.lstat(path)).st_mode):
                found.append((os.path.relpath(path, root), st.st_size, st.st_mtime_ns))
    return found


def good_path(path) -> bool:
    """Whether it can be restored later. The same rule when copying and when restoring."""
    try:
        return isinstance(path, str) and len(path) < 4000 and not any(unicodedata.category(c) == "Cc" for c in path) \
            and all(visible(p) and len(p.encode()) <= 255 for p in split(path))
    except (UnsafePath, UnicodeEncodeError):
        return False


def good_size(path: str, size: int) -> bool:
    """In a light copy, where only the tags of the music and the videos go."""
    end = path.lower().rpartition(".")[2]
    return f".{end}" in tags.WRITABLE or size <= (MAX_WORDS if end == "lrc" else MAX_PICTURE)


def audio_id(path: Path, suffix: str | None = None) -> str:
    """Tells a song by its audio, whatever its name and tags. Reads some parts, to be quick through the network."""
    start, end = audio_range(path, suffix)
    digest = hashlib.sha256(str(end - start).encode())
    with open(path, "rb") as f:
        for at in (start, start + (end - start) // 2, max(start, end - SAMPLE)):
            f.seek(at)
            digest.update(f.read(min(SAMPLE, end - at)))
    return digest.hexdigest()


def zones(path: Path, suffix: str | None = None) -> tuple[bytes, bytes]:
    """Everything that is not audio: what goes before and after it."""
    start, end = audio_range(path, suffix)
    with open(path, "rb") as f:
        head = f.read(start)
        f.seek(end)
        return head, f.read()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _pieces(zone: bytes, pictures: list[bytes]) -> list[bytes]:
    """Cut a zone around its pictures: the same one is in every song of an album and is kept once."""
    out = [zone]
    for picture in pictures:
        new = []
        for piece in out:
            at = piece.find(picture) if len(piece) > len(picture) else -1
            new += [piece] if at < 0 else [p for p in (piece[:at], picture, piece[at + len(picture):]) if p]
        out = new
    return [p for p in out if p]


def _about(store: Store, settings: Settings) -> dict[str, str]:
    """History and settings, without keys nor permissions: whoever restores a copy must not get any."""
    kept = ("library_path", "threshold", "undo_days", "lyrics_files", "max_files")
    history = [h for h in store.history(100000) if h["action"] not in PRIVATE]
    return {"historial.json": json.dumps(history, ensure_ascii=False, indent=1),
            "ajustes.json": json.dumps({k: getattr(settings, k) if k != "library_path" else str(settings.library_path)
                                        for k in kept}, ensure_ascii=False, indent=1)}


def _header(kind: str) -> dict:
    return {"format": FORMAT, "kind": kind, "created": time.time(), "app": VERSION}


# --- Light -------------------------------------------------------------------------------------------------

def light(library: Library, store: Store, settings: Settings, target: Path, progress) -> dict:
    """Runs in the worker, so nothing is edited nor imported meanwhile."""
    library.require_readable()
    listed, written = walk(library.root), set()
    out = {**_header("ligera"), "songs": [], "files": [], "omitted": []}

    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        def keep(data: bytes, picture: bool) -> str:
            digest = sha(data)
            if digest not in written:
                written.add(digest)
                z.writestr(f"{'imagenes' if picture else 'zonas'}/{digest}", data, zipfile.ZIP_STORED if picture else zipfile.ZIP_DEFLATED)
            return digest
        for n, (rel, size, _) in enumerate(listed):
            if n % 20 == 0:
                progress(n, len(listed))
                if shutil.disk_usage(target.parent).free < settings.reserved_space:
                    raise CopyFailed("No hay espacio suficiente en Home Assistant para preparar la copia")
            suffix, name = Path(rel).suffix.lower(), rel.rpartition("/")[2].lower()
            if suffix not in tags.WRITABLE and suffix != ".lrc" and name not in EXTRAS:
                continue
            try:
                if not good_path(rel) or not good_size(rel, size):
                    raise UnsafePath(rel)
                with library.reading(rel) as path:
                    if suffix not in tags.WRITABLE:
                        data = path.read_bytes()
                        z.writestr(f"archivos/{rel}", data)
                        out["files"].append({"path": rel, "size": len(data), "sha256": sha(data)})
                        continue
                    start, end = audio_range(path, suffix)
                    if start > MAX_ZONE or size - end > MAX_ZONE:
                        raise UnsupportedFile("etiquetas desmedidas")
                    media = tags.open_media(path, rel)
                    pictures = [i.data for i in media.images or [] if len(i.data) > BIG_PICTURE]
                    ends = zones(path, suffix)
                    fields = {k: v for k, v in tags.read_fields(path, rel).items() if v}
                    art = fields.pop("cover", None)
                    out["songs"].append({
                        "path": rel, "audio": audio_id(path, suffix), "zones": [sha(e) for e in ends], "fields": fields,
                        "cover": art and sha(art), "parts": [[keep(p, p in pictures) for p in _pieces(e, pictures)] for e in ends]})
            except (UnsupportedFile, UnsafePath, UnicodeEncodeError):
                out["omitted"].append(rel.encode("utf-8", "replace").decode())
        for name, text in _about(store, settings).items():
            z.writestr(name, text)
        z.writestr(README, TEXTS["ligera"])
        listing = json.dumps(out, ensure_ascii=False, default=str).encode("utf-8", "replace")
        if len(listing) > MAX_INDEX:
            raise CopyFailed("La lista de la copia ligera es demasiado grande para poder restaurarla")
        z.writestr(INDEX, listing)
    library.require_readable()
    return {"songs": len(out["songs"]), "files": len(out["files"]), "omitted": out["omitted"][:20], "omitted_count": len(out["omitted"]), "size": target.stat().st_size}


# --- Full, by download ---------------------------------------------------------------------------------------

def split_parts(listed: list[tuple[str, int, int]], limit: int) -> list[list]:
    """Parts that can be downloaded, repeated and restored one by one. A folder is only divided if it does not fit."""
    folders: dict[str, list] = {}
    for one in listed:
        folders.setdefault(one[0].rpartition("/")[0], []).append(one)
    parts, used = [[]], 0
    for group in folders.values():
        if parts[-1] and used + sum(f[1] for f in group) > limit:
            parts.append([])
            used = 0
        for one in group:
            if parts[-1] and used + one[1] > limit:
                parts.append([])
                used = 0
            parts[-1].append(one)
            used += one[1]
    return [p for p in parts if p]


def changed_since(library: Library, listed: list) -> str | None:
    for rel, size, mtime in listed:
        try:
            st = library.resolve(rel).lstat()
        except (OSError, UnsafePath):
            return rel
        if (st.st_size, st.st_mtime_ns) != (size, mtime):
            return rel
    return None


def stream_zip(library: Library, listed: list, out) -> None:
    """Write in `out`, which cannot go back. Fails if a file changes meanwhile, so the download is not taken for good."""
    made = {**_header("completa"), "files": []}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        z.writestr(README, TEXTS["completa"])
        for rel, size, mtime in listed:
            digest, read = hashlib.sha256(), 0
            info = zipfile.ZipInfo(f"{MUSIC}/{rel}", time.localtime(max(mtime / 1e9, 315619200))[:6])
            info.file_size = size
            # Without compressing, but in the form that every program can open while it arrives.
            info.compress_type, info._compresslevel = zipfile.ZIP_DEFLATED, 0
            with library.reading(rel) as path, open(path, "rb") as source, z.open(info, "w", force_zip64=size > 2 ** 31 - 1) as target:
                while data := source.read(CHUNK):
                    digest.update(data)
                    read += len(data)
                    target.write(data)
            if read != size or changed_since(library, [(rel, size, mtime)]):
                raise CopyFailed(f"{rel} ha cambiado durante la descarga")
            made["files"].append({"path": rel, "size": size, "mtime": mtime, "sha256": digest.hexdigest()})
        z.writestr(INDEX, json.dumps(made, ensure_ascii=False), zipfile.ZIP_DEFLATED)


# --- Full, in another network folder ------------------------------------------------------------------------

def versions(root: Path) -> list[str]:
    """The finished copies, the newest first."""
    try:
        return sorted((n[:-5] for n in os.listdir(root / LISTS) if n.endswith(".json") and STAMP.fullmatch(n[:-5])), reverse=True)
    except FileNotFoundError:
        return []


def read_list(root: Path, version: str) -> dict:
    if not STAMP.fullmatch(version):
        raise CopyFailed("Esa copia no existe")
    try:
        found = json.loads((root / LISTS / f"{version}.json").read_text(encoding="utf-8"))
        assert found["format"] == FORMAT and isinstance(found["files"], list)
        return found
    except (OSError, ValueError, KeyError, TypeError, AssertionError) as err:
        raise CopyFailed("No se puede leer el índice de esa copia") from err


def places(root: Path, version: str, rel: str) -> list[str]:
    """Where a file of that version may be now: in its place, or among what a later copy replaced."""
    try:
        later = sorted(n for n in os.listdir(root / OLD) if STAMP.fullmatch(n) and n > version)
    except FileNotFoundError:
        later = []
    return [*(f"{OLD}/{n}/{rel}" for n in later), f"{MUSIC}/{rel}"]


def _make_folders(lib: OpenLibrary, path: str) -> None:
    at = ""
    for part in path.split("/"):
        at = f"{at}/{part}" if at else part
        if not lib.is_dir(at):
            lib.mkdir(at)


class FullCopy:
    """One file each time, so that nobody waits to edit. It can be cut and goes on where it was."""

    def __init__(self, library: Library, vault: Library, store: Store, settings: Settings, name: str, force: bool = False):
        self.library, self.vault, self.store, self.settings = library, vault, store, settings
        self.name, self.force = name, force
        self.notes = store.data_dir / "copy.jsonl"
        self.done: dict[str, list] = {}
        self.unchanged = False
        self.todo: list | None = None
        self.listed: list = []
        self.copied = self.size = 0

    def _known(self, lib: OpenLibrary) -> None:
        """What the last copy and this one, if it was cut, left there."""
        old = versions(self.vault.root)
        self.before = {f["path"]: [f["size"], f["mtime"], f["sha256"]] for f in read_list(self.vault.root, old[0])["files"]} if old else {}
        if self.notes.exists():
            for line in self.notes.read_text().splitlines():
                try:
                    _, rel, *rest = json.loads(line)
                except ValueError:
                    continue  # cut while writing it
                self.done[rel] = rest  # also those of a copy that failed: they say what is there now
            # It may have been cut before writing the last one, or the folder of the copies may be another one.
            self.done = {rel: known if known and lib.exists(f"{MUSIC}/{rel}") else []
                         for rel, known in {**self.before, **self.done}.items()}
        else:
            self.done = {**self.before}
        self.notes.touch()

    def _pending(self) -> list:
        self.library.require_readable()
        self.listed = []
        for one in walk(self.library.root):
            try:
                one[0].encode()
                self.listed.append(one)
            except UnicodeEncodeError:
                log.warning("no se copia un archivo con un nombre no válido")
        return [f for f in self.listed if self.done.get(f[0], [])[:2] != [f[1], f[2]]]

    def _claim(self, lib: OpenLibrary) -> bool:
        """Only a folder of ours is written. The same share can be mounted twice, and then the paths do not tell."""
        if lib.exists(README):
            return False
        if any(lib.exists(name) for name in (MUSIC, OLD, LISTS)):
            raise CopyFailed("En la carpeta de las copias ya hay otras cosas con los mismos nombres. Elige una carpeta vacía")
        self._write(lib, README, TEXTS["destino"])
        return True

    def _start(self, lib: OpenLibrary) -> None:
        new = self._claim(lib)
        self._known(lib)
        self.todo = self._pending()
        ours = TEXTS["destino"].encode()
        for rel, size, _ in self.listed:
            if size == len(ours) and rel.rpartition("/")[2] == README and self._same(rel, ours):
                if new:
                    lib.unlink(README)
                raise CopyFailed("La carpeta de las copias está dentro de la biblioteca. Elige otra que esté fuera")
        there, changed = {f[0] for f in self.listed}, {f[0] for f in self.todo}
        lost = len([p for p in self.before if p not in there or p in changed])
        if len(self.before) >= 20 and lost > len(self.before) / 2 and not self.force:
            raise CopyFailed(f"De los {len(self.before)} archivos de la última copia, {lost} han cambiado o ya no están. "
                             "Comprueba que la biblioteca está bien. Si es así, pide la copia de todas formas", ask=True)
        self.size = sum(f[1] for f in self.todo)
        space = os.fstatvfs(lib.fd)
        if self.size + MARGIN > space.f_bavail * space.f_frsize:
            raise CopyFailed("No hay espacio suficiente en la carpeta de las copias")
        if lib.exists(TEMP):
            lib.unlink(TEMP)
        for name in (MUSIC, OLD, LISTS):
            _make_folders(lib, name)
        if lib.exists(MUSIC.upper()):  # there, as in most NAS, capitals make no difference
            twice = [n for n, count in Counter(f[0].casefold() for f in self.listed).items() if count > 1]
            if twice:
                raise CopyFailed(f"Hay dos archivos que solo se distinguen por las mayúsculas, y en la carpeta de las copias no caben los dos: {twice[0]}")
        self._gone(lib)

    def _same(self, rel: str, content: bytes) -> bool:
        with self.library.reading(rel) as path:
            return path.read_bytes() == content

    def step(self) -> bool:
        """Whether there is more to do."""
        with self.vault.opened() as lib:
            if self.todo is None:
                self._start(lib)
            elif self.todo:
                self._one(lib, *self.todo.pop(0))
            else:
                self.todo = self._pending()  # somebody may have edited meanwhile
                self._gone(lib)
                if not self.todo:
                    self._finish(lib)
                    return False
            return True

    def progress(self) -> dict:
        return {"done": self.copied, "size": self.size, "left": len(self.todo or [])}

    def _aside(self, lib: OpenLibrary, rel: str) -> None:
        """What was there is kept for the older versions."""
        target = f"{OLD}/{self.name}/{rel}"
        if lib.exists(target):
            lib.unlink(f"{MUSIC}/{rel}")  # changed twice during this copy: the first one is what the older versions need
            return
        _make_folders(lib, target.rpartition("/")[0])
        lib.rename_new(f"{MUSIC}/{rel}", target)

    def _note(self, rel: str, *what) -> None:
        self.done[rel] = list(what)
        with open(self.notes, "a") as f:
            f.write(json.dumps([self.name, rel, *what]) + "\n")

    def _gone(self, lib: OpenLibrary) -> None:
        """Take away what is no longer in the library. Before copying: if only the capitals of a name have
        changed, many NAS take the old and the new one for the same file."""
        there = {f[0] for f in self.listed}
        for rel in [p for p, known in self.done.items() if known and p not in there]:
            if lib.exists(f"{MUSIC}/{rel}"):
                self._aside(lib, rel)
                folder = f"{MUSIC}/{rel}".rpartition("/")[0]
                while folder != MUSIC and lib.rmdir_if_empty(folder):
                    folder = folder.rpartition("/")[0]
            self._note(rel)

    def _one(self, lib: OpenLibrary, rel: str, size: int, mtime: int) -> None:
        try:
            with self.library.reading(rel) as path:
                source = open(path, "rb")
        except (FileNotFoundError, UnsafePath):
            return  # it has moved: the next look will find it
        digest = hashlib.sha256()
        with source:
            lib.unlink(TEMP)
            with lib.creating(TEMP) as out:
                while data := source.read(CHUNK):
                    digest.update(data)
                    out.write(data)
            st = os.fstat(source.fileno())
        if (st.st_size, st.st_mtime_ns) != (size, mtime):
            lib.unlink(TEMP)
            return
        if lib.digest(TEMP) != digest.hexdigest():
            raise CopyFailed(f"Lo copiado no coincide con el original: {rel}")
        target = f"{MUSIC}/{rel}"
        if (self.done.get(rel) or [None] * 3)[2] == digest.hexdigest() and lib.exists(target):
            lib.unlink(TEMP)  # only its date had changed
        else:
            if lib.exists(target):
                self._note(rel)  # if it is cut here, it has to be copied again
                self._aside(lib, rel)
            _make_folders(lib, target.rpartition("/")[0])
            lib.rename_new(TEMP, target)
        self._note(rel, size, mtime, digest.hexdigest())
        self.copied += size

    def _finish(self, lib: OpenLibrary) -> None:
        there = {f[0] for f in self.listed}
        last = (versions(self.vault.root) or [None])[0]
        self.unchanged = bool(last) and {p: self.done[p][2] for p in there} == {p: known[2] for p, known in self.before.items()}
        made = {**_header("completa"), "forced": self.force, "files": [
            {"path": p, "size": self.done[p][0], "mtime": self.done[p][1], "sha256": self.done[p][2]} for p in sorted(there)]}
        if self.unchanged:  # another version would only push out an older one. The dates may be new
            self.name, old = last, read_list(self.vault.root, last)
            made |= {k: old[k] for k in ("created", "forced") if k in old}
        texts = {README: TEXTS["destino"], **_about(self.store, self.settings), f"{LISTS}/{self.name}.json": json.dumps(made, ensure_ascii=False)}
        for name, text in texts.items():  # the list goes last: with it the copy is finished
            self._write(lib, name, text)
        self.notes.unlink(missing_ok=True)
        self._prune(lib)

    def _write(self, lib: OpenLibrary, name: str, text: str) -> None:
        lib.unlink(TEMP)
        with lib.creating(TEMP) as out:
            out.write(text.encode())
        if lib.exists(name):
            lib.replace(TEMP, name)
        else:
            lib.rename_new(TEMP, name)

    def _forced(self, version: str) -> bool:
        try:
            return bool(read_list(self.vault.root, version).get("forced"))
        except CopyFailed:
            return False

    def _prune(self, lib: OpenLibrary) -> None:
        """Forget the oldest versions, and what only they needed."""
        there, now = versions(self.vault.root), time.time()
        keep, not_yet = self.settings.backup_keep, False
        for n, version in enumerate(there):
            age = (now - time.mktime(time.strptime(version, "%Y-%m-%d_%H%M%S"))) / 86400
            if age < KEEP_DAYS:
                keep = max(keep, n + 1)
            elif not n or not_yet:  # the one that was there a week ago: many copies made today must not push it out
                keep = max(keep, n + 1)
            not_yet = age < KEEP_DAYS
            # Somebody said yes to a copy that looked wrong: the one before it may be the good one.
            if n + 1 < len(there) and age < FORCED_DAYS and self._forced(version):
                keep = max(keep, n + 2)
        kept = there[:keep]
        for old in there[keep:]:
            lib.unlink(f"{LISTS}/{old}.json")
        for name in lib.list(OLD):
            if STAMP.fullmatch(name) and name <= kept[-1]:
                lib.remove_tree(OLD, name)


def failure(err: Exception) -> str:
    """How to say why a copy has not been made."""
    if isinstance(err, CopyFailed):
        return str(err)
    if isinstance(err, LibraryUnavailable):
        return f"No se ha podido hacer la copia: {err}"
    if getattr(err, "errno", None) in (errno.ENOSPC, errno.EDQUOT):
        return "No hay espacio suficiente en la carpeta de las copias"
    return "No se ha podido escribir en la carpeta de las copias"
