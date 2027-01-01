"""Find and compare the audio of a file, apart from its tags."""

import hashlib
from pathlib import Path

from . import tags, tools
from .tags import UnsupportedFile
from .videos import is_video

CHUNK = 1024 * 1024
DECODE_TIMEOUT = 300
DEMUXER = {".flac": "flac", ".mp3": "mp3", **dict.fromkeys(tags.BOXED, "mov")}


def audio_range(path: Path, suffix: str | None = None) -> tuple[int, int]:
    """Start and end of the audio data; everything else is tags."""
    suffix = (suffix or path.suffix).lower()
    size = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(12)
        if suffix == ".flac":
            start = 0
            if head[:3] == b"ID3":
                start = 10 + tags._syncsafe(head[6:10])
            f.seek(start)
            if f.read(4) != b"fLaC":
                raise UnsupportedFile("FLAC no válido")
            last = False
            while not last:
                block = f.read(4)
                if len(block) < 4:
                    raise UnsupportedFile("FLAC no válido")
                last = bool(block[0] & 0x80)
                f.seek(int.from_bytes(block[1:], "big"), 1)
            return f.tell(), size
        if suffix in tags.BOXED:
            found, pos = [], 0
            while pos + 8 <= size:
                f.seek(pos)
                raw = f.read(16)
                length, name, header = int.from_bytes(raw[:4], "big"), raw[4:8], 8
                if length == 1:
                    length, header = int.from_bytes(raw[8:16], "big"), 16
                elif length == 0:
                    length = size - pos
                if length < header or pos + length > size:
                    raise UnsupportedFile("M4A no válido")
                if name == b"mdat":
                    found.append((pos + header, pos + length))
                pos += length
            if len(found) != 1:
                raise UnsupportedFile("M4A con una estructura no admitida")
            return found[0]
        start = 10 + tags._syncsafe(head[6:10]) if head[:3] == b"ID3" else 0
        if head[:3] == b"ID3" and head[3] == 4 and head[5] & 0x10:
            start += 10
        end = size
        f.seek(max(0, size - 128))
        if f.read(3) == b"TAG":
            end -= 128
        return start, max(start, end)


def hash_range(path: Path, start: int = 0, end: int | None = None) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        f.seek(start)
        left = (path.stat().st_size if end is None else end) - start
        while left > 0 and (data := f.read(min(CHUNK, left))):
            digest.update(data)
            left -= len(data)
    return digest.hexdigest()


def decoded_md5(path: Path) -> str:
    """What is heard. Of a video, what there is to see and hear as it is kept: decoding it would take too long.
    V and not v, which has also the cover."""
    what = ["-map", "0:V?", "-map", "0:a?", "-c", "copy"] if is_video(path) else ["-map", "0:a:0"]
    done = tools.run(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-protocol_whitelist", "file,pipe",
        # Never let the content choose the format: some formats open other files.
        "-f", DEMUXER[path.suffix.lower()], "-i", f"file:{path}", *what, "-f", "md5", "-", timeout=DECODE_TIMEOUT)
    if done.returncode:
        raise UnsupportedFile("no se puede descodificar el audio")
    return done.stdout.decode().strip()
