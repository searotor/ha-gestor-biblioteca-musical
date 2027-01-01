"""What a song says now, and what has to be written for what a person asks. Only reads."""

import hashlib
import os
from pathlib import Path

from . import tags
from .audio import audio_range, hash_range
from .guard import Library
from .names import similar

# What a person can change. The rest follows from it.
EDITABLE = ("title", "artist", "albumartist", "album", "composer", "genres", "year", "track", "disc", "comp",
            "comments", "title_sort", "artist_sort", "album_sort", "albumartist_sort", "composer_sort", "lyrics")
SEPARATOR = ";"
MAX_TEXT, MAX_LYRICS = 5000, 200_000
PEOPLE = (("artist", "artists", "mb_artistids", "artist_sort"),
          ("albumartist", "albumartists", "mb_albumartistids", "albumartist_sort"))
COVER_NAMES = {f"{stem}.{ext}" for stem in ("cover", "folder", "front", "album") for ext in ("jpg", "jpeg", "png")}
ARTIST_NAMES = {f"artist.{ext}" for ext in ("jpg", "jpeg", "png")}


# In an album that has not been imported yet.
CORRECTABLE = ("title", "artist", "albumartist", "album", "genres", "year", "track", "disc", "comp",
               "lyrics")


class Invalid(ValueError):
    """The message is shown to the person."""


def sidecar(rel: str) -> str:
    return rel[:rel.rindex(".")] + ".lrc"


def lyrics_file(rel: str) -> str | None:
    """Only of songs: a video with the same name would share it."""
    return sidecar(rel) if Path(rel).suffix.lower() in tags.TYPES else None


def version(path: Path, suffix: str, lyrics: os.stat_result | None) -> str:
    """Changes if the file or its .lrc change. Reads the tags, not the audio."""
    start, end = audio_range(path, suffix)
    st = path.stat()
    meta = hash_range(path, 0, start) + hash_range(path, end)
    text = f"{lyrics.st_size}-{lyrics.st_mtime_ns}" if lyrics else ""
    return hashlib.sha256(f"{st.st_size} {st.st_mtime_ns} {meta} {text}".encode()).hexdigest()[:32]


def folder_version(names: list[tuple[str, int, int]]) -> str:
    return hashlib.sha256(repr(sorted(names)).encode()).hexdigest()[:32]


def pictures(library: Library, folder: str, names: set[str]) -> list[tuple[str, int, int]]:
    """(name, size, time) of the pictures with those names in a folder."""
    where = library.resolve(folder)
    found = []
    for name in os.listdir(where):
        if name.lower() in names and (where / name).is_file():
            st = (where / name).lstat()
            found.append((name, st.st_size, st.st_mtime_ns))
    return sorted(found)


def shown(fields: dict) -> dict:
    """The fields as a person sees them: several artists or genres in one text."""
    out = {k: fields.get(k) for k in EDITABLE}
    for one, many, _, _ in PEOPLE:
        if len(fields.get(many) or []) > 1:
            out[one] = f"{SEPARATOR} ".join(fields[many])
    out["genres"] = f"{SEPARATOR} ".join(fields.get("genres") or [])
    out["comp"] = bool(fields.get("comp"))
    return {k: v if v or k == "comp" else None for k, v in out.items()}


def _start(library: Library, rel: str) -> str:
    with library.reading(rel) as path, open(path, "rb") as f:
        return f.read(MAX_LYRICS).decode("utf-8-sig", "replace")


def read(library: Library, rel: str) -> dict:
    beside = lyrics_file(rel)
    extra = beside and library.resolve(beside)
    stat = extra.lstat() if extra and extra.is_file() else None
    with library.reading(rel) as path:
        ident = version(path, Path(rel).suffix, stat)
        fields = tags.read_fields(path, rel)
    text = _start(library, beside) if stat else None
    out = shown(fields)
    out["lyrics"] = out["lyrics"] or text
    return {"path": rel, "version": ident, "fields": out, "has_cover": bool(fields["cover"]),
            "lyrics_differ": bool(fields["lyrics"] and text
                                  and fields["lyrics"].split() != text.split())}


def described(library: Library, rel: str) -> dict:
    """As `inspect_upload` describes a file, for a song of the library."""
    with library.reading(rel) as path:
        return {**tags.read_fields(path, rel), "length": tags.open_media(path, rel).length}


# What goes with each field of a release that a person accepts, and what identifies the edition.
ACCEPTABLE = {"title": (), "artist": ("artists", "artist_sort", "mb_artistids"), "album": (), "year": (), "comp": (),
              "albumartist": ("albumartists", "albumartist_sort", "mb_albumartistids"),
              "track": ("tracktotal",), "disc": ("disctotal",)}
EDITION = ("mb_albumid", "mb_releasegroupid", "mb_trackid", "mb_releasetrackid")


def accepted(track: dict, names: list[str], link: bool) -> dict:
    """The tags of a release that a person has accepted for a song."""
    wanted = [n for name in names for n in (name, *ACCEPTABLE[name])] + (list(EDITION) if link else [])
    return {n: track.get(n) for n in wanted if track.get(n) or n == "comp"}


def clean(wanted: dict) -> dict:
    """Check what arrived. Empty means removing."""
    out = {}
    for name, value in wanted.items():
        if name not in EDITABLE:
            raise Invalid("Petición no válida")
        if name == "comp":
            if type(value) is not bool:
                raise Invalid("Petición no válida")
        elif name in tags.INT_FIELDS:
            if value in (None, ""):
                value = None
            elif type(value) is not int or not 1 <= value <= 9999:
                raise Invalid("El año, el disco y el número tienen que ser números del 1 al 9999")
        elif value is not None:
            if not isinstance(value, str) or len(value) > (MAX_LYRICS if name == "lyrics" else MAX_TEXT):
                raise Invalid("Hay un texto demasiado largo")
            value = "".join(c for c in value.replace("\r\n", "\n") if c in "\n\t" or ord(c) >= 32 and not 0xD800 <= ord(c) < 0xE000)
            if name not in ("lyrics", "comments"):
                value = " ".join(value.split())
            value = value.strip() or None
        out[name] = value
    return out


def _several(text: str | None) -> list[str]:
    return [n.strip() for n in (text or "").split(SEPARATOR) if n.strip()]


def genres_after(now: list[str] | None, names: list[str], to: str | None) -> list[str]:
    """The genres of a song when some become another one, or none. The rest and their order stay."""
    had = [g for one in now or [] for g in _several(one)]
    return list(dict.fromkeys(g for g in (to if g in names else g for g in had) if g))


def derive(now: dict, wanted: dict, whole_album: bool = True, always: bool = False) -> dict:
    """The tags to write. `always` also writes what goes with an artist even if it is not there yet.

    Music Assistant prefers the list of artists to the text, and the names of the MusicBrainz
    identifiers to both. Leaving the old ones would hide the change.
    """
    seen, changes = shown(now), {}
    for name, value in wanted.items():
        if (value or None) == (seen[name] or None):
            continue
        changes[name] = value
    if "genres" in changes:
        changes["genres"] = _several(changes["genres"])
    for one, many, ids, sort in PEOPLE:
        if one not in changes:
            continue
        names = _several(changes[one])
        old = now.get(many) or ([now[one]] if now.get(one) else [])
        changes[one] = ", ".join(names) or None
        if always or len(names) > 1 or now.get(many):
            changes[many] = names or None
        if [similar(n) for n in names] != [similar(n) for n in old]:
            changes |= {k: None for k in (ids, sort) if k not in wanted and (always or now.get(k))}
    if "album" in changes and similar(changes["album"] or "") != similar(now.get("album") or ""):
        extra = ["album_sort"] + ([] if whole_album else ["mb_albumid", "mb_releasegroupid", "mb_releasetrackid"])
        changes |= {k: None for k in extra if k not in wanted and now.get(k)}
    return {k: v for k, v in changes.items() if (v or None) != (now.get(k) or None)}
