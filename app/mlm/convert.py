"""Turn songs in formats that cannot be edited here into others that can.

Only when a person asks, always in a new file, and without touching the original. The new
file is checked before it goes in the library, and never takes the name of another.
"""

import contextlib
import contextvars
import json
import os
import re
import shutil
import stat
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from . import guard, index, tags, tools, videos
from .audio import hash_range
from .editor import CannotEdit
from .guard import Library, OpenLibrary, UnsafePath
from .intake import Rejected, limited, limited_child
from .names import same_name
from .tags import UnsupportedFile


@dataclass(frozen=True)
class Format:
    name: str
    demuxer: str  # the content never chooses it: some open other files
    kind: str = "lossy"  # what is suggested depends on it: lossless, lossy, dsd
    mime: str = "application/octet-stream"
    indexed: bool = True  # whether beets understands it


FORMATS = {
    ".wav": Format("WAV", "wav", "lossless", "audio/wav"), ".aif": Format("AIFF", "aiff", "lossless", "audio/aiff"),
    ".aiff": Format("AIFF", "aiff", "lossless", "audio/aiff"), ".ape": Format("APE", "ape", "lossless"),
    ".wv": Format("WavPack", "wv", "lossless"), ".tta": Format("TTA", "tta", "lossless", indexed=False),
    ".ogg": Format("OGG", "ogg", mime="audio/ogg"), ".oga": Format("OGG", "ogg", mime="audio/ogg"),
    ".opus": Format("Opus", "ogg", mime="audio/ogg"), ".wma": Format("WMA", "asf", mime="audio/x-ms-wma"),
    ".mpc": Format("Musepack", "mpc8"), ".aac": Format("AAC", "aac", mime="audio/aac", indexed=False),
    ".mp4": Format("MP4", "mov", mime="audio/mp4"), ".m4b": Format("Audiolibro M4B", "mov", mime="audio/mp4"),
    ".m4p": Format("M4P protegido", "mov"), ".mka": Format("Matroska", "matroska", mime="audio/x-matroska", indexed=False),
    ".ac3": Format("AC-3", "ac3", indexed=False), ".dts": Format("DTS", "dts", indexed=False),
    ".caf": Format("CAF", "caf", "lossless", "audio/x-caf", indexed=False),
    ".dsf": Format("DSF", "dsf", "dsd"), ".dff": Format("DFF", "iff", "dsd", indexed=False),
}
PROTECTED = {".m4p"}
SUGGESTED = {"lossless": "flac", "lossy": "m4a", "dsd": "flac"}
TARGETS = {
    "flac": ["-c:a", "flac", "-f", "flac"],
    "m4a": ["-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", "-f", "ipod"],
    "mp3": ["-c:a", "libmp3lame", "-b:a", "320k", "-id3v2_version", "0", "-f", "mp3"],
}
PLAYABLE = {**{k: f.mime for k, f in FORMATS.items()}, ".flac": "audio/flac", ".m4a": "audio/mp4", ".mp3": "audio/mpeg", **videos.KINDS}
LARGEST = 4 * 1024 ** 3
SOUND = 1024 ** 3  # what the sound of a video may take at most, to know if there is room
SLACK = 0.5  # seconds: some formats add silence at the ends
TIMEOUT = 3600


_until = contextvars.ContextVar("until", default=None)


@contextlib.contextmanager
def until(moment: float):
    """Nothing that is done inside goes on after that moment (`time.monotonic`)."""
    before = _until.set(moment)
    try:
        yield
    finally:
        _until.reset(before)


def patience(path: Path, length: float = 0) -> float:
    """How long each pass may take: a file that hangs does not keep the others waiting for hours."""
    most = min(TIMEOUT, 600 + max(path.stat().st_size / 100_000, length / 10))
    return max(1, min(most, _until.get() - time.monotonic())) if _until.get() else most


def suffix_of(rel: str) -> str:
    return os.path.splitext(rel)[1].lower()


def seen(st: os.stat_result) -> str:
    return f"{st.st_size}-{st.st_mtime_ns}"


def suggested(rel: str) -> str:
    return SUGGESTED[FORMATS[suffix_of(rel)].kind]


def listing(library: Library, data_dir: Path) -> list[dict]:
    """The files of the library in those formats. What beets understands also says how long it lasts."""
    from .folders import visible
    library.require_readable()
    lengths, found = index.lengths(data_dir), []
    for where, folders, names in os.walk(library.root):
        folders[:] = sorted(f for f in folders if visible(f))
        at = os.path.relpath(where, library.root)
        there = {same_name(n) for n in names}
        for name in sorted(names):
            suffix = suffix_of(name)
            if suffix not in FORMATS or not visible(name):
                continue
            try:
                st = os.lstat(os.path.join(where, name))
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode) or videos.is_video(Path(where, name)):
                continue
            rel, stem = name if at == "." else f"{at}/{name}", name[:-len(suffix)]
            found.append({"path": rel, "format": FORMATS[suffix].name, "kind": FORMATS[suffix].kind, "size": st.st_size,
                          "length": lengths.get(rel), "version": seen(st), "suggested": suggested(name), "protected": suffix in PROTECTED,
                          "taken": [t for t in TARGETS if same_name(f"{stem}.{t}") in there]})
    return found


def films(library: Library, paths: list[str]) -> list[dict]:
    """Those videos, with what taking their sound out would do."""
    from .folders import visible
    library.require_readable()
    found = []
    for rel in paths:
        if suffix_of(rel) not in videos.KINDS or not all(visible(p) for p in rel.split("/")):
            continue
        try:
            with library.reading(rel) as path:
                if not videos.is_video(path, rel):
                    continue
                st, sound = path.stat(), videos.sound(path, rel)
            there = {same_name(n) for n in os.listdir(library.resolve(rel).parent)}
        except (OSError, UnsafePath):
            continue
        suffix, stem = suffix_of(rel), rel[:-len(suffix_of(rel))]
        found.append({"path": rel, "size": st.st_size, "version": seen(st), "sound": sound, "known": suffix in videos.KNOWN_BY_PLAYERS, "renamable": suffix in videos.RENAMED,
                      "taken": [t for t in TARGETS if same_name(f"{stem.rpartition('/')[2]}.{t}") in there], "occupied": same_name(f"{stem.rpartition('/')[2]}.mp4") in there})
    return found


# --- In the worker

def _demuxer(path: Path, form: Format) -> str:
    if form.demuxer == "mpc8":  # there are two, with the same extension
        with open(path, "rb") as f:
            return "mpc8" if f.read(4) == b"MPCK" else "mpc"
    return form.demuxer


def probe(path: Path, demuxer: str, film: bool = False) -> dict:
    try:
        done = tools.run("ffprobe", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "file,pipe", "-f", demuxer,
                     "-of", "json", "-show_chapters", "-show_entries",
                     "stream=codec_type,codec_name,codec_tag_string,sample_fmt,bits_per_raw_sample:stream_disposition=attached_pic:stream_tags:format_tags:format=duration:chapter=id",
                     f"file:{path}", timeout=60)
    except subprocess.TimeoutExpired:
        raise CannotEdit("too_long") from None
    seen = lambda s: s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")  # noqa: E731
    try:
        found = json.loads(done.stdout)
        sounds = [s for s in found["streams"] if s.get("codec_type") == "audio"]
        if film:
            if not any(map(seen, found["streams"])):
                raise LookupError
            if len(sounds) != 1:
                return {"sounds": len(sounds), "tags": found.get("format", {}).get("tags", {}), "duration": found.get("format", {}).get("duration")}
        # What a video says of its sound, such as "Stereo", is not its title.
        said = {**({} if film else sounds[0].get("tags", {})), **found.get("format", {}).get("tags", {})}
    except (ValueError, LookupError, TypeError):
        raise CannotEdit("protected" if b"DRM" in done.stderr else "damaged") from None
    # Only one sound is converted: with a film or several of them, most of the file would be lost.
    if len(sounds) > 1 or not film and any(map(seen, found["streams"])):
        raise CannotEdit("several_parts")
    return {**sounds[0], "sounds": 1, "duration": found.get("format", {}).get("duration"), "tags": said, "marks": bool(found.get("chapters")) or any(k.lower() == "cuesheet" for k in said)}


def _packets(path: Path, demuxer: str, codec: str) -> str:
    """The sound as it is kept, without decoding it: the same in the video and in the song that is made of it."""
    # In some videos each piece of AAC says how to read it, and in a M4A that is said only once.
    clean = ["-bsf:a", "aac_adtstoasc"] if codec == "aac" else []
    try:
        done = tools.run("ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-protocol_whitelist", "file,pipe", "-f", demuxer,
                         "-i", f"file:{path}", "-map", "0:a:0", "-c", "copy", *clean, "-f", "md5", "-", timeout=patience(path))
    except subprocess.TimeoutExpired:
        raise CannotEdit("too_long") from None
    if done.returncode or not done.stdout:
        raise CannotEdit("damaged")
    return done.stdout.decode().strip()


def heard(path: Path, demuxer: str) -> tuple[str, float, list[str]]:
    """Decode it whole: what it sounds like, how long, and what went wrong."""
    try:
        done = tools.run("ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-nostats", "-progress", "pipe:2",
                         "-protocol_whitelist", "file,pipe", "-f", demuxer, "-i", f"file:{path}", "-map", "0:a:0",
                         # In small pieces, because the time that is told is that of the beginning of the last one.
                         # Counting what is heard: in a video the sound may begin after the picture.
                         "-af", "asetnsamples=n=1024:p=0,asetpts=N/SR/TB", "-c:a", "pcm_s32le", "-f", "md5", "-", timeout=patience(path))
    except subprocess.TimeoutExpired:
        raise CannotEdit("too_long") from None
    lines = done.stderr.decode(errors="replace").splitlines()
    wrong = [line for line in lines if line.strip() and not re.match(r"\w+=", line)]
    times = [int(m[1]) for line in lines if (m := re.fullmatch(r"out_time_us=\s*(\d+)", line))]
    if done.returncode or not times or not times[-1]:
        raise CannotEdit(_wrong(wrong))
    return done.stdout.decode().strip(), times[-1] / 1e6, wrong


def _wrong(said: list[str]) -> str:
    return "protected" if any("DRM" in w or "encrypt" in w for w in said) else "damaged"


def _listen(path: Path, demuxer: str, strict: bool = True) -> tuple[str, float]:
    """A song that breaks half way is not converted."""
    sound, length, wrong = heard(path, demuxer)
    if wrong and strict:
        raise CannotEdit(_wrong(wrong))
    return sound, length


def said_by(found: dict) -> dict:
    """The tags as ffmpeg tells them, for what nobody else here can read."""
    said = {k.lower(): v for k, v in found.items() if isinstance(v, str)}
    number = lambda text: int(m[0]) if (m := re.match(r"\d{1,4}", text or "")) and int(m[0]) else None  # noqa: E731
    return {"title": said.get("title"), "artist": said.get("artist"), "album": said.get("album"),
            "albumartist": said.get("album_artist"), "composer": said.get("composer"), "genres": [said["genre"]] if said.get("genre") else None,
            "track": number(said.get("track")), "disc": number(said.get("disc")), "year": number(said.get("date"))}


def _tags_of(work: Path, name: str, probed: dict, rel: str) -> dict:
    """What can be read from the original. If it does not say its title, the name of the file does."""
    (work / "cover").unlink(missing_ok=True)
    try:
        fields = limited("mlm.convert", work, {"name": name}, 120)
    except Rejected:
        fields = {}
    if not fields:
        fields = said_by(probed["tags"])
    if not fields.get("title"):
        stem = rel.rpartition("/")[2][:-len(suffix_of(rel))]
        found = re.fullmatch(r"(?:(\d)-)?(\d{1,3})(?:\s*[-._]\s*|\s+)(\S.*)", stem)
        fields["title"] = found[3] if found else stem
        if found and not fields.get("track") and int(found[2]):
            fields["track"] = int(found[2])
            fields["disc"] = fields.get("disc") or (int(found[1]) if found[1] and int(found[1]) else None)
    if (work / "cover").exists():
        fields["cover"] = (work / "cover").read_bytes()
    out = {}
    for k, v in fields.items():
        try:
            tags.check_changes({k: v})
            out[k] = v
        except (ValueError, UnsupportedFile):
            pass  # an odd value does not keep the song from being converted
    return {k: v for k, v in out.items() if v not in (None, "", [], False, 0)}


def _read(work: Path, job: dict) -> dict:
    """In another process: these readers open what nobody has checked."""
    from mediafile import MediaFile, UnreadableFileError
    try:
        media = MediaFile(str(work / job["name"]))
        fields = {name: getattr(media, name) for name in tags.FIELDS - {"cover"}}
        art = media.art
    except (UnreadableFileError, ValueError, TypeError, LookupError):
        raise Rejected("sin etiquetas") from None
    if isinstance(art, bytes) and len(art) <= 20 * 1024 ** 2:
        (work / "cover").write_bytes(art)
    return {k: v for k, v in fields.items() if v is not None}


def _free_name(lib: OpenLibrary, rel: str, target: str, rename: bool) -> str:
    folder, _, name = rel.rpartition("/")
    there, stem = {same_name(n) for n in lib.list(folder)}, name[:-len(suffix_of(rel))]
    new, n = f"{stem}.{target}", 2
    while same_name(new) in there:
        if not rename or n > 99:
            raise CannotEdit("occupied", new)
        new, n = f"{stem} ({n}).{target}", n + 1
    return f"{folder}/{new}" if folder else new


def make(source: Path, demuxer: str, rel: str, work: Path, room: int, *, to: str | None = None, film: bool = False, near: dict | None = None, sure: dict | None = None) -> dict:
    """The new file, in `work`, already checked. `rel`: how the original is called. `near`: what its album says, for what it does not say; `sure`: what counts more than it."""
    probed = probe(source, demuxer, film)
    if film and probed["sounds"] != 1:
        raise CannotEdit("several_sounds" if probed["sounds"] else "no_sound", rel)
    if probed.get("codec_tag_string") == "drms":
        raise CannotEdit("protected", rel)
    codec = probed.get("codec_name", "")
    dsd, lossless = codec.startswith("dsd"), codec.startswith("pcm_") or codec in ("flac", "alac", "ape", "wavpack", "tta", "wmalossless", "truehd", "mlp")
    kept = videos.KEPT.get(codec) if film else None  # the sound goes to its own file as it is
    target = kept or (to if to in TARGETS else "flac" if dsd or lossless else "m4a")
    out = work / f"out.{target}"
    if kept:
        sound, length = _packets(source, demuxer, codec), 0
        how = ["-c:a", "copy", *(["-bsf:a", "aac_adtstoasc"] if codec == "aac" else []), *TARGETS[target][-2:], *(["-id3v2_version", "0"] if kept == "mp3" else [])]
    else:
        sound, length = _listen(source, demuxer, strict=not film)
        how = [*TARGETS[target]]
        if target == "flac":
            how += ["-sample_fmt", "s16" if probed.get("sample_fmt") in ("s16", "s16p", "u8") else "s32"]
        if dsd:
            how += ["-ar", "88200"]
    try:
        done = tools.run("ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-protocol_whitelist", "file,pipe",
                         "-f", demuxer, "-i", f"file:{source}", "-map", "0:a:0", "-map_metadata", "-1", "-map_chapters", "-1",
                         "-bitexact", *how, "-y", f"file:{out}", timeout=patience(source, length), output=max(0, room))
    except subprocess.TimeoutExpired:
        raise CannotEdit("too_long", rel) from None
    if done.returncode or not out.exists():
        raise CannotEdit("no_space_here" if out.exists() and out.stat().st_size >= room else "not_converted", rel)
    fields = _tags_of(source.parent, source.name, probed, rel)
    tags.apply_changes(out, {**{k: v for k, v in (near or {}).items() if v}, **{k: v for k, v in fields.items() if v or k not in (near or {})}, **(sure or {})})
    tags.open_media(out)
    demuxed = {"m4a": "mov"}.get(target, target)
    if kept:
        same = _packets(out, demuxed, codec) == sound
        length = tags.open_media(out).length
        if not same or not length:
            raise CannotEdit("not_converted", rel)
    else:
        new_sound, new_length = _listen(out, demuxed)
        same = sound == new_sound
        # What fits in a FLAC has to sound exactly the same.
        fits = lossless and target == "flac" and (probed.get("sample_fmt") in ("s16", "s16p", "u8", "u8p") or probed.get("bits_per_raw_sample") == "24")
        if abs(new_length - length) > SLACK or fits and not same:
            raise CannotEdit("not_converted", rel)
    return {"out": out, "to": target, "length": length, "identical": same, "lossless": lossless, "marks": probed.get("marks", False)}


def plan(editor, lib: OpenLibrary, edit: dict, record: dict) -> list[dict]:
    """One song: it is copied here, converted and checked. Then the editor puts it in the library in one step."""
    request, work = edit["request"], editor.data_dir / "convert"
    rel, film = request["path"], bool(request.get("video"))
    suffix = suffix_of(rel)
    if not lib.exists(rel) or seen(lib.stat(rel)) != request["version"]:
        raise CannotEdit("changed", rel)
    if suffix in PROTECTED:
        raise CannotEdit("protected", rel)
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    try:
        size = lib.stat(rel).st_size
        editor.room_for(work, size + min(size, SOUND) if film else 3 * size)
        source = work / f"in{suffix}"
        lib.copy_out(rel, source)
        if film and not videos.is_video(source):
            raise CannotEdit("changed", rel)
        made = make(source, videos.DEMUXERS[suffix] if film else _demuxer(source, FORMATS[suffix]), rel, work,
                    min(LARGEST, shutil.disk_usage(work).free - editor.reserved), to=request["to"], film=film,
                    near=index.near(editor.data_dir, rel) if film else None)
        out, name = made.pop("out"), _free_name(lib, rel, made["to"], request.get("rename", False))
        if shutil.disk_usage(editor.library.root).free < out.stat().st_size:
            raise CannotEdit("no_space")
        editor._add(lib, record, editor.folder(edit["id"]), name, None, out)
        return [{**made, "path": name, "from": rel, "fields": {}, "original": hash_range(source), "old_size": source.stat().st_size,
                 "new_size": out.stat().st_size, "made": hash_range(out), "video": film}]
    except CannotEdit as err:
        raise CannotEdit(err.reason, err.message or rel) from err.__cause__
    finally:
        shutil.rmtree(work, ignore_errors=True)


def before_undo(lib: OpenLibrary, edit: dict) -> None:
    """The new one may be the only one left: then it stays."""
    was = edit["record"]["details"][0]
    try:
        same = lib.exists(was["from"]) and lib.digest(was["from"]) == was["original"]
    except (UnsafePath, OSError):
        same = False
    if not same:
        raise CannotEdit("original_gone", was["from"])


def _still_good(lib: OpenLibrary, f: dict, work: Path, reserved: int) -> bool:
    """It was heard whole when it was made. If it has changed since then, it is heard again."""
    if lib.digest(f["new"]) == f["made"]:
        return True
    if shutil.disk_usage(work.parent).free - lib.stat(f["new"]).st_size < reserved:
        raise CannotEdit("no_space_here", f["new"])
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    try:
        suffix = suffix_of(f["new"])
        lib.copy_out(f["new"], work / f"in{suffix}")
        return abs(_listen(work / f"in{suffix}", {".m4a": "mov"}.get(suffix, suffix[1:]))[1] - f["length"]) <= SLACK
    finally:
        shutil.rmtree(work, ignore_errors=True)


def retire(lib: OpenLibrary, files: list[dict], work: Path, reserved: int) -> tuple[str, list[dict]]:
    """The steps that take the originals to the trash. Only those already converted, and unchanged since then."""
    from .folders import trash_steps
    entry, steps, made = "", [], set()
    for f in files:
        if not lib.exists(f["path"]) or lib.digest(f["path"]) != f["original"]:
            raise CannotEdit("changed", f["path"])
        try:
            good = _still_good(lib, f, work, reserved)
        except (UnsafePath, CannotEdit, FileNotFoundError) as err:
            if getattr(err, "reason", "") == "no_space_here":
                raise
            good = False
        if not good:
            raise CannotEdit("new_gone", f["new"])
        name, some = trash_steps(lib, f["path"])
        entry = entry or name
        for step in some:
            step = {k: v.replace(f"{guard.TRASH}/{name}", f"{guard.TRASH}/{entry}", 1) if k in ("path", "to") else v for k, v in step.items()}
            if step["do"] == "mkdir" and step["path"] in made:
                continue
            made.add(step["path"])
            steps.append(step)
    return entry, steps


if __name__ == "__main__":
    limited_child(_read)
