"""Which songs of an upload are missing in an album that is already there."""

import json
from collections import Counter
from pathlib import Path

from .intake import OTHER_AUDIO
from .names import safe_file, same_name, similar
from .tags import TYPES, UnsupportedFile, open_media

# What makes a player see one album. The new songs take it from the ones there.
ALBUM_FIELDS = ("album", "album_sort", "albumartist", "albumartists", "albumartist_sort", "year",
                "mb_albumid", "mb_releasegroupid", "mb_albumartistids", "comp")
SONG_FIELDS = ("title", "artist", "artists", "artist_sort", "track", "disc", "mb_trackid",
               "mb_releasetrackid", "mb_artistids")
TOTALS = ("tracktotal", "disctotal")
AUDIO = {*TYPES, *OTHER_AUDIO}
COVER_STEMS = {"cover", "folder", "front", "album"}


def read_song(path: Path, name: str | None = None) -> dict:
    name = name or path.name
    if Path(name).suffix.lower() in TYPES:
        try:
            media = open_media(path, name)
        except UnsupportedFile as err:
            raise UnsupportedFile(name) from err
    else:
        return {"name": name, "title": Path(name).stem, **dict.fromkeys((*ALBUM_FIELDS, *TOTALS, "track", "disc"))}
    fields = {k: getattr(media, k) or None for k in (*ALBUM_FIELDS, *SONG_FIELDS, *TOTALS)}
    return {**fields, "name": name}


def usual(songs: list[dict], name: str):
    """The most common value, in case they do not agree."""
    return json.loads(Counter(json.dumps(s[name]) for s in songs).most_common(1)[0][0])


def described(data: dict, release: str | None) -> list[dict]:
    """The uploaded songs, with what MusicBrainz says of them in that same edition, if known."""
    chosen = next((c for c in data.get("candidates", []) if release and c["release"] == release), None)
    found = chosen["tracks"] if chosen else [None] * len(data["tracks"])
    return [{**old, **{k: new[k] for k in SONG_FIELDS if new.get(k)}, "release": release} if new
            else {**old, "release": None} for old, new in zip(data["tracks"], found, strict=True)]


def parted(data: dict) -> tuple[list[dict], list[dict]]:
    """The songs and the videos of an upload. If there are only videos, they are where the songs would be."""
    tracks = data["tracks"]
    return [t for t in tracks if not t.get("video")], [*(t for t in tracks if t.get("video")), *data.get("films", [])]


def taken(present: list[str], films: list[dict]) -> list[dict]:
    """Uploaded videos with the name of a file that is already there."""
    there = {same_name(n): n for n in present}
    return [{"stored": f["stored"], "with": old, "name": name} for f in films
            if (old := there.get(same_name(name := safe_file(f["name"]))))]


def _same(new: dict, old: dict) -> bool:
    known = new.get("track") and old.get("track")
    place = known and (new["track"], new.get("disc") or 1) == (old["track"], old.get("disc") or 1)
    if place or not (new.get("title") and old.get("title")):
        return bool(place)
    # In the same edition two songs can have the same title, and the number tells them apart.
    if known and new.get("release") and new["release"] == old.get("mb_albumid"):
        return False
    return similar(new["title"]) == similar(old["title"])


def clashes(there: list[dict], new: list[dict]) -> list[dict]:
    """Uploaded songs that may be already there: same place in the album, or same title."""
    found = []
    for song in new:
        old = next((o for o in there if _same(song, o)), None)
        if old:
            found.append({"stored": song["stored"], "with": old["name"],
                          "name": " ".join(filter(None, [str(song.get("track") or ""), song.get("title") or song["name"]]))})
    return found
