"""Songs that cannot be read: what is wrong with each one, said so that a person understands it. Only reads."""

import logging
import os
import stat
from pathlib import Path

from . import audio, tags
from .guard import Library, UnsafePath
from .tags import UnsupportedFile

log = logging.getLogger("mlm.problems")
HEAD = 64 * 1024
# What a file is inside: its extension, how ffmpeg opens it, and how it is played.
KINDS = {"mp3": (".mp3", "mp3", "audio/mpeg"), "flac": (".flac", "flac", "audio/flac"), "mp4": (".m4a", "mov", "audio/mp4"), "aac": (".m4a", "aac", "audio/aac"),
         "ogg": (".ogg", "ogg", "audio/ogg"), "opus": (".opus", "ogg", "audio/ogg"), "wav": (".wav", "wav", "audio/wav"), "aiff": (".aiff", "aiff", "audio/aiff"),
         "ape": (".ape", "ape", None), "wv": (".wv", "wv", None), "wma": (".wma", "asf", "audio/x-ms-wma"), "mka": (".mka", "matroska", "audio/x-matroska")}
EXPECTED = {".mp3": "mp3", ".flac": "flac", ".m4a": "mp4"}
BOXES = {b"ftyp", b"moov", b"moof", b"mdat", b"free", b"wide", b"skip", b"styp", b"sidx"}


def _start(path: Path) -> tuple[bytes, int]:
    """The beginning of what is not a tag."""
    with open(path, "rb") as f:
        head = f.read(HEAD)
        if head[:3] != b"ID3" or len(head) < 10:
            return head, 0
        at = 10 + tags._syncsafe(head[6:10]) + (10 if head[3] == 4 and head[5] & 0x10 else 0)
        f.seek(at)
        return f.read(HEAD), at


def sniff(path: Path) -> str | None:
    """Which kind of file it is, whatever its name says."""
    head, _ = _start(path)
    head = head.lstrip(b"\0") if head[:1] == b"\0" and head[4:8] not in BOXES else head  # some leave room after the tag
    if head[4:8] in BOXES:
        return "mp4"
    if head[:4] == b"OggS":
        return "opus" if b"OpusHead" in head[:200] else "ogg"
    if head[:4] in (b"RIFF", b"RF64") and head[8:12] == b"WAVE":
        return "wav"
    if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
        return "aiff"
    for magic, kind in ((b"fLaC", "flac"), (b"MAC ", "ape"), (b"wvpk", "wv"), (b"\x30\x26\xb2\x75", "wma"), (b"\x1a\x45\xdf\xa3", "mka")):
        if head.startswith(magic):
            return kind
    if len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0:
        if head[1] & 0xF6 == 0xF0:
            return "aac"
        if head[1] & 0x06 and head[1] & 0x18 != 0x08:
            return "mp3"
    return None


def _blank(path: Path) -> bool:
    """Nothing but zeros, as a copy that was cut may leave. Some places are enough."""
    size = path.stat().st_size
    with open(path, "rb") as f:
        for n in range(33):
            f.seek(size * n // 33)
            if f.read(4096).strip(b"\0"):
                return False
    return True


def _boxes(path: Path) -> str:
    """What is wrong with an M4A: it was cut, it has lost the part that says how to read it, or it is put together in another way."""
    size, at, there = path.stat().st_size, 0, []
    with open(path, "rb") as f:
        while at + 8 <= size and len(there) < 100_000:
            f.seek(at)
            raw = f.read(16)
            length, name, least = int.from_bytes(raw[:4], "big"), raw[4:8], 8
            if length == 1:
                length, least = int.from_bytes(raw[8:16], "big"), 16
            elif length == 0:
                length = size - at
            if length < least or at + length > size:
                if name in (b"mdat", b"moov", b"moof"):
                    return "cut" if b"moov" in there else "headless"
                break  # something else after the song
            there.append(name)
            at += length
    if b"moov" not in there:
        return "headless"
    return "structure" if there.count(b"mdat") != 1 or at < size - 8 else "damaged"


def why(path: Path, suffix: str) -> dict:
    """Of a file that cannot be read."""
    if not path.stat().st_size:
        return {"cause": "empty", "kind": None}
    if _blank(path):
        return {"cause": "blank", "kind": None}
    kind = sniff(path)
    if kind and kind != EXPECTED.get(suffix):
        return {"cause": "other_kind", "kind": kind}
    return {"cause": _boxes(path) if kind == "mp4" else "damaged", "kind": kind}


def read(path: Path, suffix: str) -> dict | None:
    """None if this application can edit it."""
    try:
        tags.read_fields(path, f"song{suffix}")
        audio.audio_range(path, suffix)
        return None
    except UnsupportedFile:
        return why(path, suffix)


def look(library: Library, rel: str) -> dict | None:
    try:
        with library.reading(rel) as path:
            return read(path, Path(rel).suffix.lower())
    except FileNotFoundError:
        cause = "gone"
    except PermissionError:
        cause = "not_allowed"
    except (OSError, UnsafePath):
        cause = "unreadable"
    except Exception:  # what is inside may be anything, and one file does not stop the others
        log.warning("no se ha podido analizar un archivo", exc_info=True)
        return {"cause": "damaged", "kind": None}
    return {"cause": cause, "kind": None}


def seen(library: Library, rel: str) -> str | None:
    """Changes when the file does."""
    try:
        st = library.resolve(rel).lstat()
        return f"{st.st_size}-{st.st_mtime_ns}"
    except (OSError, UnsafePath):
        return None


def every(library: Library):
    """The songs that there are, whether the index knows them or not: (path, seen)."""
    from .folders import visible
    for where, folders, names in os.walk(library.root):
        folders[:] = sorted(f for f in folders if visible(f))
        at = os.path.relpath(where, library.root)
        for name in sorted(names):
            if Path(name).suffix.lower() not in tags.TYPES or not visible(name):
                continue
            try:
                st = os.lstat(os.path.join(where, name))
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                yield (name if at == "." else f"{at}/{name}"), f"{st.st_size}-{st.st_mtime_ns}"
