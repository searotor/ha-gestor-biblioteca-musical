"""Which files are videos. They are shown and played as they are, and never changed except for their tags."""

import re
from pathlib import Path

NAME = "Vídeo"  # what the index says instead of the format of its sound
KINDS = {
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".mkv": "video/x-matroska", ".webm": "video/webm",
    ".avi": "video/x-msvideo", ".mpg": "video/mpeg", ".mpeg": "video/mpeg", ".vob": "video/mpeg", ".wmv": "video/x-ms-wmv",
    ".flv": "video/x-flv", ".ogv": "video/ogg", ".ts": "video/mp2t", ".mts": "video/mp2t", ".m2ts": "video/mp2t", ".3gp": "video/3gpp",
}
APART = re.compile(r"(v[ií]deos?|clips?|v[ií]deo ?clips?|extras?|bonus|dvd)", re.I)  # a folder inside that of its album
MAX_BOXES = 2000
STILL = {b"jpeg", b"png ", b"mjpa", b"mjpb"}  # the pictures of the chapters


def is_video(path: Path, name: str | None = None) -> bool:
    """By its name, except MP4: many are only songs."""
    suffix = Path(name or path).suffix.lower()
    if suffix != ".mp4":
        return suffix in KINDS
    try:
        with open(path, "rb") as f:
            left = [MAX_BOXES]
            for start, end in _boxes(f, 0, path.stat().st_size, [b"moov", b"trak"], left):
                heard = next(_boxes(f, start, end, [b"mdia", b"hdlr"], left), None)
                drawn = next(_boxes(f, start, end, [b"mdia", b"minf", b"stbl", b"stsd"], left), None)
                if heard and drawn and _at(f, heard[0] + 8) == b"vide" and _at(f, drawn[0] + 12) not in STILL:
                    return True
    except OSError:
        pass
    return False


def _at(f, place: int) -> bytes:
    f.seek(place)
    return f.read(4)


def _boxes(f, at: int, end: int, names: list[bytes], left: list[int]):
    """Where the content of those boxes is, one inside another. Never reads what they hold, however much it is."""
    while at + 8 <= end and left[0] > 0:
        left[0] -= 1
        f.seek(at)
        head = f.read(16)
        size, start = int.from_bytes(head[:4], "big"), at + 8
        if size == 1:
            size, start = int.from_bytes(head[8:16], "big"), at + 16
        elif size == 0:
            size = end - at
        if size < start - at or at + size > end:
            return
        if head[4:8] == names[0]:
            if names[1:]:
                yield from _boxes(f, start, at + size, names[1:], left)
            else:
                yield start, at + size
        at += size


# --- What they sound like, to say beforehand what taking it out would do. Only an estimate: ffmpeg has the last word.

DEMUXERS = {".mp4": "mov", ".m4v": "mov", ".mov": "mov", ".3gp": "mov", ".mkv": "matroska", ".webm": "matroska", ".avi": "avi", ".mpg": "mpeg", ".mpeg": "mpeg",
            ".vob": "mpeg", ".wmv": "asf", ".flv": "flv", ".ogv": "ogg", ".ts": "mpegts", ".mts": "mpegts", ".m2ts": "mpegts"}
KNOWN_BY_PLAYERS = {".mp4", ".mpg", ".mpeg", ".ts", ".m2ts"}  # Music Assistant 2.11 adds these as songs, and ignores the others
RENAMED = {".m4v", ".mov"}  # the same inside as an MP4
KEPT = {"aac": "m4a", "alac": "m4a", "mp3": "mp3", "flac": "flac"}  # those whose sound can go in a file of its own as it is
IN_BOXES = {b"mp4a", b"alac", b"fLaC", b".mp3"}
IN_MATROSKA = re.compile(rb"A_(?:AAC|ALAC|MPEG/L3|FLAC)")
ANY_IN_MATROSKA = re.compile(rb"\x86([\x83-\xa0])(A_[A-Z0-9_/]{1,30})")  # how long the name is, and the name
HEAD = 2 * 1024 ** 2


def sound(path: Path, name: str) -> str:
    """copy, convert, none, several or unknown."""
    suffix = Path(name).suffix.lower()
    try:
        with open(path, "rb") as f:
            if DEMUXERS.get(suffix) == "mov":
                left, found = [MAX_BOXES], []
                for start, end in _boxes(f, 0, path.stat().st_size, [b"moov", b"trak"], left):
                    kind = next(_boxes(f, start, end, [b"mdia", b"hdlr"], left), None)
                    heard = next(_boxes(f, start, end, [b"mdia", b"minf", b"stbl", b"stsd"], left), None)
                    if kind and heard and _at(f, kind[0] + 8) == b"soun":
                        found.append(_at(f, heard[0] + 12))
                return "unknown" if left[0] <= 0 else "none" if not found else "several" if len(found) > 1 else "copy" if found[0] in IN_BOXES else "convert"
            if suffix == ".mkv":
                found = [name[:size[0] - 0x80] for size, name in ANY_IN_MATROSKA.findall(f.read(HEAD))]
                return "unknown" if not found else "several" if len(found) > 1 else "copy" if IN_MATROSKA.match(found[0]) else "convert"
    except OSError:
        pass
    return "convert" if suffix in (".webm", ".wmv", ".mpg", ".mpeg", ".vob", ".ogv") else "unknown"
