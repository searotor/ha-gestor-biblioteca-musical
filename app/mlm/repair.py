"""Mend songs that cannot be read, or prepare the ones that take their place.

Everything is done in a copy, out of the library. The new file is checked and compared with the
original, and a person decides: only then does `Folders` put it in its place, and the original goes to the trash.
"""

import contextlib
import shutil
import subprocess
import time
from pathlib import Path

from . import convert, index, problems, tags, tools
from .audio import hash_range
from .editor import CannotEdit
from .guard import Library
from .intake import Rejected, limited, limited_child
from .names import same_name
from .tags import UnsupportedFile

LOST = 1.0  # seconds that may be missing before saying it
PATIENCE = 900
TARGETS = {"mp3": (".mp3", ["-id3v2_version", "0", "-f", "mp3"]), "flac": (".flac", ["-f", "flac"]),
           **dict.fromkeys(("aac", "alac"), (".m4a", ["-movflags", "+faststart", "-f", "ipod"]))}
SHOWN = ("title", "artist", "albumartist", "album", "genres", "year", "track", "disc", "composer", "comments", "lyrics", "cover")


class Hopeless(Exception):
    """It cannot be mended: it has to be replaced."""


def folder(data_dir: Path, ident: str) -> Path:
    return Path(data_dir) / "repairs" / ident


# --- In another process, because these files are not as they should be

def _carry(work: Path, job: dict) -> dict:
    """The tags of a file to another of the same kind, all of them if they can be read, and what they say."""
    from mediafile import MediaFile
    from mutagen import MutagenError
    from mutagen.flac import FLAC
    from mutagen.mp3 import MP3
    from mutagen.mp4 import MP4
    source, out, whole, fields = work / job["source"], job.get("out") and work / job["out"], False, {}
    broken = (MutagenError, OSError, ValueError, TypeError, LookupError, AttributeError, EOFError, UnsupportedFile)
    if out:
        try:
            kind = {".mp3": MP3, ".flac": FLAC, ".m4a": MP4}[out.suffix]
            old, new = kind(source), kind(out)
            if old.tags:
                if new.tags is None:
                    new.add_tags()
                new.tags.clear()
                if kind is MP3:
                    for frame in old.tags.values():
                        new.tags.add(frame)
                else:
                    new.tags.extend(old.tags) if kind is FLAC else new.tags.update(old.tags)
                for picture in getattr(old, "pictures", []):
                    new.add_picture(picture)
                if kind is FLAC:
                    new.metadata_blocks += [b for b in old.metadata_blocks if b.code in (2, 5)]  # of other applications, and the cue sheet
                new.save()
                whole = True
        except broken:
            whole = False
    try:
        # With the name of what it is inside, whatever it was called.
        media = MediaFile(str(source))
        fields = {name: getattr(media, name) for name in tags.FIELDS - {"cover"}}
        if isinstance(media.art, bytes) and len(media.art) <= 20 * 1024 ** 2:
            (work / "cover").write_bytes(media.art)
    except Exception:  # whatever it is, they are not there
        fields = {}
    return {"whole": whole, "fields": {k: v for k, v in fields.items() if v not in (None, "", [])}}


def _check(work: Path, job: dict) -> dict:
    """Of a file that somebody has uploaded."""
    path = work / job["source"]
    return {"problem": problems.read(path, path.suffix)}


# --- In the worker

def _tags_in(work: Path, source: str, out: str | None = None) -> dict:
    (work / "cover").unlink(missing_ok=True)
    try:
        return limited("mlm.repair", work, {"do": "carry", "source": source, "out": out}, 120)
    except Rejected:
        return {"whole": False, "fields": {}}


def _good(fields: dict) -> dict:
    """An odd value does not keep the song from being mended."""
    out = {}
    for name, value in fields.items():
        with contextlib.suppress(ValueError, UnsupportedFile, TypeError):
            tags.check_changes({name: value})
            if value not in (None, "", [], False, 0):
                out[name] = value
    return out


def _cover_of(work: Path, source: Path, demuxer: str) -> bytes | None:
    if (work / "cover").exists():
        return (work / "cover").read_bytes()
    with contextlib.suppress(subprocess.TimeoutExpired):
        done = tools.run("ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-protocol_whitelist", "file,pipe", "-f", demuxer,
                         "-i", f"file:{source}", "-map", "0:v:0", "-frames:v", "1", "-c", "copy", "-f", "image2pipe", "-", timeout=60)
        return done.stdout or None
    return None


def _promised(path: Path, kind: str, probed: dict) -> float | None:
    """How long the file says that it lasts, if it really says so and is not a guess."""
    if kind == "aac":
        return None
    if kind == "mp3" and not any(m in problems._start(path)[0][:4096] for m in (b"Xing", b"Info", b"VBRI")):
        return None
    with contextlib.suppress(TypeError, ValueError):
        return float(probed.get("duration"))
    return None


def _renamed(source: Path, work: Path, suffix: str) -> Path | None:
    """The same file, byte by byte, if all that is wrong is its name."""
    out = work / f"out{suffix}"
    shutil.copyfile(source, out)
    if suffix in tags.TYPES and problems.read(out, suffix):
        out.unlink()
        return None
    return out


def _rewritten(source: Path, demuxer: str, codec: str, work: Path, room: int) -> Path:
    """The same sound, without converting it, in a new file."""
    suffix, how = TARGETS[codec]
    out = work / f"out{suffix}"
    done = tools.run("ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-protocol_whitelist", "file,pipe", "-f", demuxer, "-i", f"file:{source}",
                     "-map", "0:a:0", "-c", "copy", *(["-bsf:a", "aac_adtstoasc"] if codec == "aac" else []), "-map_metadata", "-1", "-map_chapters", "-1",
                     "-bitexact", *how, "-y", f"file:{out}", timeout=convert.patience(source), output=max(0, room))
    if out.exists() and out.stat().st_size >= room:
        raise CannotEdit("no_space_here")
    if done.returncode or not out.exists() or problems.read(out, suffix):
        raise Hopeless("no_sound")
    return out


def mend(source: Path, wrong: dict, rel: str, work: Path, room: int, remembered: dict) -> dict:
    """Leaves the mended file in `work`, and says how it is."""
    if wrong["cause"] in ("empty", "blank", "headless"):
        raise Hopeless(wrong["cause"])
    kind = wrong["kind"] or problems.EXPECTED[convert.suffix_of(rel)]
    suffix, demuxer, _ = problems.KINDS[kind]
    try:
        probed = convert.probe(source, demuxer)
        old_sound, old_length, _ = convert.heard(source, demuxer)
    except CannotEdit as err:
        raise Hopeless({"damaged": "no_sound"}.get(err.reason, err.reason)) from err
    if probed.get("codec_tag_string") == "drms":
        raise Hopeless("protected")
    codec = {"mp4": probed.get("codec_name"), "aac": "aac"}.get(kind, kind)
    out = _renamed(source, work, suffix) if wrong["cause"] == "other_kind" else None
    identical, filled, whole = bool(out), [], True
    if not out:
        if codec not in TARGETS:
            raise Hopeless("other_codec")
        try:
            out = _rewritten(source, demuxer, codec, work, room)
        except subprocess.TimeoutExpired:
            raise Hopeless("too_long") from None
        filled, whole = _fill(work, source, out, demuxer, probed, remembered, rel)
    new_demuxer = demuxer if identical else {".m4a": "mov"}.get(out.suffix, out.suffix[1:])
    try:
        sound, length, wrong_now = convert.heard(out, new_demuxer)
    except CannotEdit:
        raise Hopeless("no_sound") from None
    promised = max((n for n in (_promised(source, kind, probed), remembered.get("length") if kind != "mp3" else None) if n), default=None)
    return {"partial": not whole and kind != "aac", "lost_marks": bool(probed.get("marks")) and not identical, "out": out.name, "identical": identical, "same": sound == old_sound, "length": length, "old_length": old_length,
            "missing": round(promised - length, 1) if promised and promised - length > LOST else None, "rough": bool(wrong_now), "filled": filled,
            "no_cover": out.suffix in tags.TYPES and not tags.open_media(out).art, "to_convert": out.suffix not in tags.TYPES}


def _fill(work: Path, source: Path, out: Path, demuxer: str, probed: dict, remembered: dict, rel: str) -> tuple[list[str], bool]:
    """What the original says and, where it says nothing any more, what this application remembers.

    Returns what was remembered, and whether all that the original had is there."""
    named = work / f"named{out.suffix}"
    source.rename(named)
    try:
        found = _tags_in(work, named.name, out.name)
        if found["whole"]:
            return [], True
        said = _good(found["fields"])
        if cover := _cover_of(work, named, demuxer):
            said |= _good({"cover": cover})
    finally:
        named.rename(source)
    more = {k: v for k, v in _good(remembered.get("fields", {})).items() if k not in said}
    # What ffmpeg makes out in broken tags may be only a part of them, so it goes after what is known.
    said = {**{k: v for k, v in _good(convert.said_by(probed["tags"])).items() if k not in more}, **said}
    if not said.get("title") and not more.get("title"):
        more["title"] = Path(rel).stem
    if changes := {**more, **said}:
        tags.apply_changes(out, changes)
    return [k for k in SHOWN if k in more], False


def replace(source: Path, uploaded: str, rel: str, work: Path, remembered: dict) -> dict:
    """A good copy that somebody has uploaded, with the data of the song whose place it takes."""
    path = work / uploaded
    try:
        problem = limited("mlm.repair", work, {"do": "check", "source": uploaded}, 120)["problem"]
    except Rejected:
        problem = {"cause": "damaged", "kind": None}
    if problem:
        raise Hopeless("bad_upload")
    demuxer = {".m4a": "mov"}.get(path.suffix, path.suffix[1:])
    try:
        length = convert.heard(path, demuxer)[1]
    except CannotEdit:
        raise Hopeless("bad_upload") from None
    try:
        old_length = convert.heard(source, problems.KINDS[problems.sniff(source) or problems.EXPECTED[convert.suffix_of(rel)]][1])[1]
    except CannotEdit:
        old_length = remembered.get("length") or None
    old = _tags_in(work, source.name)
    said = _good(old["fields"])
    if (work / "cover").exists():
        said |= _good({"cover": (work / "cover").read_bytes()})
    kept = {**{k: v for k, v in _good(remembered.get("fields", {})).items() if k not in said}, **said}
    out = work / f"out{path.suffix}"
    path.rename(out)
    if kept:
        # Music Assistant believes these before the names, and they would be those of another song.
        other = {k: None for k in tags.FIELDS if k not in kept and (k in tags.ID_FIELDS or k in tags.LIST_FIELDS - {"genres"} or k.endswith("_sort"))}
        tags.apply_changes(out, {**other, **kept})
    if problems.read(out, out.suffix):
        raise Hopeless("bad_upload")
    longest = max((n for n in (old_length, remembered.get("length")) if n), default=None)
    return {"out": out.name, "identical": False, "same": None, "length": length, "old_length": longest, "missing": None, "rough": False,
            "differs": bool(longest) and abs(longest - length) > 2, "filled": [k for k in SHOWN if k in kept], "no_cover": not tags.open_media(out).art, "to_convert": False}


def prepare(library: Library, data_dir: Path, reserved: int, asked: dict, before: dict | None = None) -> dict:
    """Look at one song and leave what would take its place ready. The library is only read. Raises Hopeless or CannotEdit."""
    work, rel = folder(data_dir, asked["id"]), asked["path"]
    work.mkdir(parents=True, exist_ok=True)
    now = problems.seen(library, rel)
    if now is None or now != asked["version"]:
        raise CannotEdit("changed")
    wrong = problems.look(library, rel)
    if wrong is None and asked["kind"] == "repair":
        raise Hopeless("fine")
    if wrong and wrong["cause"] in ("not_allowed", "unreadable", "gone"):
        raise CannotEdit("not_allowed" if wrong["cause"] == "not_allowed" else "changed")
    size = library.resolve(rel).stat().st_size
    if shutil.disk_usage(work).free - 3 * size < reserved:
        raise CannotEdit("no_space_here")
    kind = (wrong or {}).get("kind")
    source = work / f"in{problems.KINDS[kind][0] if kind else convert.suffix_of(rel)}"
    with library.reading(rel) as path:
        shutil.copyfile(path, source)
    try:
        now, before = index.remembered(data_dir, rel), before or {}
        remembered = {**before, **now, "fields": {**before.get("fields", {}), **now.get("fields", {})}, "length": now.get("length") or before.get("length")}
        with convert.until(time.monotonic() + PATIENCE):
            made = replace(source, asked["data"]["stored"], rel, work, remembered) if asked["kind"] == "swap" \
                else mend(source, wrong, rel, work, shutil.disk_usage(work).free - reserved, remembered)
        out = work / made["out"]
        stem, old = Path(rel).stem, Path(rel).suffix
        name = Path(rel).name if old.lower() == out.suffix else f"{stem}{out.suffix}"
        there = {same_name(p.name) for p in library.resolve(rel).parent.iterdir()} - {same_name(Path(rel).name)}
        return {**made, **(wrong or {}), "original": hash_range(source), "made": hash_range(out), "size": out.stat().st_size, "old_size": size,
                "name": name, "taken": same_name(name) in there}
    finally:
        source.unlink(missing_ok=True)
        (work / "cover").unlink(missing_ok=True)


def new_place(lib, rel: str, suffix: str) -> str:
    """Its own name, once the original has gone. If another file has it, one with a number."""
    parent, _, name = rel.rpartition("/")
    there, stem = {same_name(n) for n in lib.list(parent)} - {same_name(name)}, name[:-len(convert.suffix_of(name))]
    new = name if convert.suffix_of(name) == suffix else f"{stem}{suffix}"
    for n in range(2, 100):
        if same_name(new) not in there:
            return f"{parent}/{new}" if parent else new
        new = f"{stem} ({n}){suffix}"
    raise CannotEdit("occupied", new)


if __name__ == "__main__":
    limited_child(lambda work, job: {"carry": _carry, "check": _check}[job["do"]](work, job))
