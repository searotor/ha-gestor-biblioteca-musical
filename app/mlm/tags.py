"""Read and change tags touching only the requested fields.

MediaFile (the tag library of beets) knows how each field is stored in each format.
What it does not guarantee is that everything else survives, so `snapshot` lists every
tag of a file and the editor compares it before and after.
"""

import hashlib
import io
import threading
import zlib
from collections import Counter
from pathlib import Path

from mediafile import (
    MediaField, MediaFile, MP3StorageStyle, MP4StorageStyle, StorageStyle, UnreadableFileError,
)
from mutagen import MutagenError
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, ID3NoHeaderError
from mutagen.id3 import _frames, _tags
from mutagen.id3._frames import Frame, Frames_2_2
from mutagen.mp4 import MP4, MP4Cover
from mutagen.mp4 import _atom

# Spec fields that MediaFile lacks.
for _name, _id3, _mp4, _vorbis in (
    ("title_sort", "TSOT", "sonm", "TITLESORT"), ("album_sort", "TSOA", "soal", "ALBUMSORT"),
):
    if _name not in MediaFile.fields():
        MediaFile.add_field(_name, MediaField(
            MP3StorageStyle(_id3), MP4StorageStyle(_mp4), StorageStyle(_vorbis)))
TEXT_FIELDS = {
    "title", "artist", "albumartist", "album", "composer", "genre", "comments", "lyrics",
    "title_sort", "album_sort", "artist_sort", "albumartist_sort", "composer_sort",
}
ID_FIELDS = {"mb_trackid", "mb_releasetrackid", "mb_albumid", "mb_releasegroupid"}
LIST_FIELDS = {"genres", "artists", "albumartists", "mb_artistids", "mb_albumartistids"}
INT_FIELDS = {"year", "track", "tracktotal", "disc", "disctotal"}
FIELDS = TEXT_FIELDS | ID_FIELDS | LIST_FIELDS | INT_FIELDS | {"comp", "cover"}
TYPES = {".flac": {"flac"}, ".m4a": {"aac", "alac"}, ".mp3": {"mp3"}}
BOXED = {".m4a", ".mp4", ".m4v", ".mov"}  # songs and videos with the same tags
WRITABLE = {**TYPES, **{s: TYPES[".m4a"] for s in BOXED}}  # videos do not count as songs
FRONT = 3
COVER_KEY = "front cover"
# ID3v2.3 splits in several frames what v2.4 keeps in one.
DATE_FRAMES = {"TDRC", "TYER", "TDAT", "TIME"}


MAX_INFLATED, MAX_FRAMES, MAX_COPIED = 32 * 1024 ** 2, 2000, 2 * 1024 ** 3  # of one file
MAX_BOXES, MAX_BOXED = 100_000, 64 * 1024 ** 2  # of the data of an M4A or a video
MAX_DEPTH = 2  # a chapter has a title inside, and nothing else


class UnsupportedFile(Exception):
    pass


class _TooBig(Exception):
    pass


class _Zlib:
    """Takes the place of zlib in Mutagen: a tag of some KB could ask for all the memory."""
    error = zlib.error
    left = threading.local()

    @classmethod
    def decompress(cls, data: bytes) -> bytes:
        room, stream = getattr(cls.left, "bytes", MAX_INFLATED), zlib.decompressobj()
        out = stream.decompress(data, room + 1)
        if len(out) > room:
            raise _TooBig
        if not stream.eof:
            raise zlib.error("incompleto")
        cls.left.bytes = room - len(out)
        return out


_frames.zlib = _Zlib


def _count(id3, data: bytes, known) -> tuple[int, int]:
    """How many frames Mutagen is going to read, and how many bytes it will copy: with each one, all that is left."""
    if id3.version < (2, 4, 0) and id3.f_unsynch:
        try:
            data = _tags.unsynch.decode(data)
        except ValueError:
            pass
    old = id3.version < (2, 3, 0)
    name, head = (3, 6) if old else (4, 10)
    size = _tags.determine_bpi(data, known) if id3.version >= (2, 4, 0) else int
    at = found = copied = 0
    while at + head <= len(data) and data[at:at + name].strip(b"\0") and found <= MAX_FRAMES:
        at += head + size(int.from_bytes(data[at + name:at + 2 * name], "big"))
        found += 1
        copied += max(0, len(data) - at)
    return found, copied


def _read_frames(id3, data, known, _real=_tags.read_frames):
    """The door of every ID3 tag, also for beets. Some frames have others inside: they share the limits."""
    now = _Zlib.left
    depth = getattr(now, "depth", 0)
    if not depth:
        now.bytes, now.frames, now.copied = MAX_INFLATED, MAX_FRAMES, MAX_COPIED
    now.depth = depth + 1
    try:
        if depth > MAX_DEPTH:  # each level keeps its own copy of all that is inside
            raise _TooBig
        found, copied = _count(id3, data, known)
        now.frames, now.copied = now.frames - found, now.copied - copied
        if min(now.frames, now.copied) < 0:
            raise _TooBig
        return _real(id3, data, known)
    finally:
        now.depth = depth


_tags.read_frames = _read_frames


def _limit_boxes() -> None:
    """The same for M4A and videos: Mutagen keeps a note of every box, and reads whole those with data."""
    now, box, boxes = threading.local(), _atom.Atom, _atom.Atoms
    start_box, start_all, read = box.__init__, boxes.__init__, box.read

    def every(self, fileobj):
        now.boxes, now.bytes = MAX_BOXES, MAX_BOXED
        start_all(self, fileobj)

    def one(self, fileobj, level=0):
        now.boxes = getattr(now, "boxes", MAX_BOXES) - 1
        if now.boxes < 0 or level > 50:
            raise _atom.AtomError("demasiadas partes")
        start_box(self, fileobj, level)
        if self.name in (b"stco", b"co64", b"tfhd") and self.length > MAX_BOXED:  # read when saving
            raise _atom.AtomError("demasiado grande")

    def content(self, fileobj):
        now.bytes = getattr(now, "bytes", MAX_BOXED) - self.datalength
        if now.bytes < 0:
            raise _atom.AtomError("demasiado grande")
        return read(self, fileobj)
    boxes.__init__, box.__init__, box.read = every, one, content


_limit_boxes()


class _Named(io.BufferedReader):
    """A file already opened, with the name that tells its type."""
    name = ""


def image_mime(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    raise UnsupportedFile("la imagen no es JPEG ni PNG")


def open_media(path: Path, name: str | None = None) -> MediaFile:
    """`name`, if the path is that of a file already opened."""
    kinds = WRITABLE.get(Path(name or path).suffix.lower())
    if kinds is None:
        raise UnsupportedFile("solo se admiten FLAC, M4A y MP3")
    try:
        if name:
            with _Named(io.FileIO(path)) as file:
                file.name = name
                media = MediaFile(file)
        else:
            media = MediaFile(str(path))
    except UnreadableFileError as err:
        raise UnsupportedFile("el archivo está dañado o no es de audio") from err
    if media.type not in kinds:
        raise UnsupportedFile("el contenido no corresponde a la extensión")
    return media


def read_fields(path: Path, name: str | None = None) -> dict:
    media = open_media(path, name)
    fields = {name: getattr(media, name) for name in FIELDS - {"cover"}}
    fields["cover"] = media.art
    return fields


def check_changes(changes: dict) -> None:
    for name, value in changes.items():
        if name not in FIELDS:
            raise ValueError(f"campo desconocido: {name}")
        if value is None:
            continue
        if name == "cover":
            image_mime(value)
        elif name == "comp":
            if not isinstance(value, bool):
                raise ValueError(name)
        elif name in INT_FIELDS:
            if type(value) is not int or not 0 <= value <= 9999:
                raise ValueError(name)
        elif name in LIST_FIELDS:
            if not isinstance(value, list) or not all(isinstance(v, str) and "\0" not in v for v in value):
                raise ValueError(name)
        elif not isinstance(value, str) or "\0" in value:
            raise ValueError(name)


# --- What each file contains -------------------------------------------------------------

def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _front_index(types: list[int]) -> int | None:
    """The picture shown as cover: the first one marked as front, or just the first."""
    return types.index(FRONT) if FRONT in types else 0 if types else None


def _load_id3(path: Path) -> ID3:
    try:
        return ID3(path, translate=False)
    except ID3NoHeaderError:
        return ID3()
    except _TooBig as err:
        raise UnsupportedFile("tiene etiquetas desmedidas") from err


def _id3_frame_ids(path: Path) -> list[str]:
    """List the frame names as they are on disk; Mutagen drops or merges some."""
    with open(path, "rb") as f:
        head = f.read(10)
        if head[:3] != b"ID3":
            return []
        major, flags = head[3], head[5]
        size = head[6] << 21 | head[7] << 14 | head[8] << 7 | head[9]
        data = f.read(size)
    if major < 4 and flags & 0x80:
        data = data.replace(b"\xff\x00", b"\xff")
    if major > 2 and flags & 0x40:  # extended header
        n = int.from_bytes(data[:4], "big")
        data = data[n + 4:] if major == 3 else data[_syncsafe(data[:4]):]
    name_len, head_len = (3, 6) if major == 2 else (4, 10)
    ids, pos = [], 0
    while pos + head_len <= len(data) and data[pos] != 0:
        name = data[pos:pos + name_len].decode("latin-1")
        raw = data[pos + name_len:pos + 2 * name_len]
        # iTunes wrote plain sizes in v2.4 tags; both readings agree below 128.
        length = _syncsafe(raw) if major == 4 and not any(b & 0x80 for b in raw) \
            else int.from_bytes(raw, "big")
        ids.append(name)
        pos += head_len + length
    return ids


def _syncsafe(raw: bytes) -> int:
    value = 0
    for b in raw:
        value = value << 7 | b & 0x7F
    return value


def _modern_id(frame_id: str) -> str:
    """Name in v2.3 of a v2.2 frame; unchanged if it has no equivalent."""
    if len(frame_id) == 3 and frame_id in Frames_2_2:
        base = Frames_2_2[frame_id].__base__
        if base is not Frame:
            return base.__name__
    return frame_id


def _frame_value(frame) -> str:
    values = {s.name: getattr(frame, s.name, None) for s in frame._framespec if s.name != "encoding"}
    values |= {s.name: getattr(frame, s.name) for s in frame._optionalspec if hasattr(frame, s.name)}
    if "text" in values and isinstance(values["text"], list):
        values["text"] = [str(t) for t in values["text"]]
    return repr(sorted(values.items()))


def snapshot(path: Path, has_cover: bool = True) -> Counter:
    """Every tag of the file as (key, value). Keys match those of `touched_keys`.

    Without `has_cover` (it was just removed) all pictures count as ordinary ones.
    """
    entries: list[tuple[str, str]] = []
    suffix = path.suffix.lower()
    if suffix == ".flac":
        flac = FLAC(path)
        entries += [(k.upper(), v) for k, v in flac.tags or []]
        front = _front_index([p.type for p in flac.pictures]) if has_cover else None
        for i, p in enumerate(flac.pictures):
            key = COVER_KEY if i == front else "picture"
            entries.append((key, repr((p.type, p.mime, p.desc, _digest(p.data)))))
        for block in flac.metadata_blocks:
            if block.code not in (1, 4, 6):  # padding, comments and pictures
                entries.append((f"block {block.code}", _digest(block.write())))
    elif suffix in BOXED:
        tags = MP4(path).tags or {}
        for key, value in tags.items():
            if key == "covr":
                for i, c in enumerate(value):
                    entries.append((COVER_KEY if has_cover and i == 0 else "picture",
                                    repr((c.imageformat, _digest(bytes(c))))))
            elif isinstance(value, list):
                entries += [(key, repr((bytes(v), v.dataformat) if isinstance(v, bytes) else v))
                            for v in value]
            else:
                entries.append((key, repr(value)))
        for key, blobs in getattr(tags, "_failed_atoms", {}).items():
            entries += [(key, _digest(b)) for b in blobs]
    else:
        tags = _upgraded(_load_id3(path))
        pictures = tags.getall("APIC")
        front = _front_index([int(p.type) for p in pictures]) if has_cover else None
        for frame in tags.values():
            if frame.FrameID == "APIC":
                key = COVER_KEY if front is not None and frame is pictures[front] else "picture"
                entries.append((key, repr((int(frame.type), frame.desc, _digest(frame.data)))))
            else:
                entries.append((_id3_key(frame), _frame_value(frame)))
        entries += [(f"frame {f[:4].decode('latin-1')}", _digest(f)) for f in tags.unknown_frames]
        entries += [(f"count {_modern_id(i)}", "") for i in _id3_frame_ids(path)]
    return Counter(entries)


def _id3_key(frame) -> str:
    if frame.FrameID == "UFID":
        return frame.HashKey
    desc = getattr(frame, "desc", None)
    return frame.FrameID if desc is None else f"{frame.FrameID}:{desc.lower()}"


def touched_keys(media: MediaFile, fields) -> set[str]:
    """Storage keys that changing these fields is allowed to alter."""
    keys: set[str] = set()
    for name in fields:
        if name == "cover":
            keys |= {COVER_KEY, "count APIC"}
            continue
        field = MediaFile.__dict__[name]
        field = getattr(field, "date_field", field)
        styles = list(field.styles(media.mgfile))
        if hasattr(field, "_year_field"):
            styles += field._year_field.styles(media.mgfile)
        for style in styles:
            if media.type == "mp3":
                desc = getattr(style, "description", None)
                if style.key.startswith("UFID:"):
                    keys |= {style.key, "count UFID"}
                    continue
                names = DATE_FRAMES if style.key in DATE_FRAMES else {style.key}
                keys |= {n if desc is None else f"{n}:{desc.lower()}" for n in names}
                keys |= {f"count {n}" for n in names}
            elif media.type == "flac":
                keys.add(style.key.upper())
            else:
                keys.add(style.key)
    return keys


# --- Changing ----------------------------------------------------------------------------

def apply_changes(path: Path, changes: dict) -> None:
    """Write `changes` in `path`, which must be a private copy of the original."""
    media = open_media(path)
    keys = touched_keys(media, changes)
    for name, value in changes.items():
        if name == "cover":
            continue
        # Empty and missing are the same to a person; do not leave empty tags behind.
        if value in (None, "", []) or value is False or (name in INT_FIELDS and value == 0):
            delattr(media, name)
        else:
            setattr(media, name, value)
    try:
        if media.type == "mp3":
            _save_mp3(path, media, keys, changes)
        else:
            if "cover" in changes:
                _set_cover(media, changes["cover"])
            media.mgfile.save()
    except MutagenError as err:
        raise UnsupportedFile("no se pudieron escribir las etiquetas") from err


def _set_cover(media: MediaFile, data: bytes | None) -> None:
    file = media.mgfile
    if media.type == "flac":
        pictures = file.pictures
        front = _front_index([p.type for p in pictures])
        if data:
            new = Picture()
            new.type, new.mime, new.data = FRONT, image_mime(data), data
            if front is None:
                pictures.append(new)
            else:
                new.desc = pictures[front].desc
                pictures[front] = new
        elif front is not None:
            del pictures[front]
        file.clear_pictures()
        for picture in pictures:
            file.add_picture(picture)
        return
    covers = list(file.tags.get("covr", []))[1:]
    if data:
        kind = MP4Cover.FORMAT_PNG if image_mime(data) == "image/png" else MP4Cover.FORMAT_JPEG
        covers.insert(0, MP4Cover(data, kind))
    if covers:
        file.tags["covr"] = covers
    else:
        file.tags.pop("covr", None)


def _upgraded(tags: ID3) -> ID3:
    """Give old picture types a real MIME name, which v2.3 needs."""
    for frame in tags.getall("APIC"):
        frame.mime = {"JPG": "image/jpeg", "PNG": "image/png"}.get(frame.mime.upper(), frame.mime)
    return tags


def _save_mp3(path: Path, media: MediaFile, keys: set[str], changes: dict) -> None:
    """Keep the original frames and take from MediaFile only the touched ones.

    Saving what MediaFile loaded would drop RVAD, and the sort fields in v2.3 tags.
    """
    tags = _upgraded(_load_id3(path))
    version = 3 if tags.version[1] in (2, 3) else 4
    edited = media.mgfile.tags
    if version == 3:
        kept = {k: f for k, f in edited.items() if f.FrameID.startswith("TSO")}
        edited.update_to_v23()
        for frame in kept.values():
            edited.add(frame)
    for key in [k for k, f in tags.items() if _id3_key(f) in keys]:
        del tags[key]
    for frame in edited.values():
        if _id3_key(frame) in keys and frame.FrameID != "APIC":
            tags.add(frame)
    if "cover" in changes:
        pictures = tags.getall("APIC")
        front = _front_index([int(p.type) for p in pictures])
        desc = ""
        if front is not None:
            desc = pictures[front].desc
            del tags[pictures[front].HashKey]
        if data := changes["cover"]:
            tags.add(APIC(encoding=3 if version == 4 else 1, mime=image_mime(data),
                          type=FRONT, desc=desc, data=data))
    tags.save(path, v2_version=version, v23_sep=None, v1=1)

