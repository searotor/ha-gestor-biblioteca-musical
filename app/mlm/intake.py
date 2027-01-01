"""Open what somebody uploaded. Nothing here is to be trusted.

`inspect` starts another process with limits of memory, time and disk, so that a file
made to break the readers only breaks that process.
"""

import json
import os
import re
import resource
import shutil
import signal
import stat
import subprocess
import sys
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path

from . import tools, videos

AUDIO = (".flac", ".m4a", ".mp3")
OTHER_AUDIO = {".wav", ".wma", ".ogg", ".oga", ".opus", ".aif", ".aiff", ".ape", ".wv", ".dsf", ".dff",
               ".mka", ".aac", ".mp4", ".m4b", ".m4p", ".alac", ".tta", ".mpc", ".ac3", ".dts", ".caf"}
COVERS = ("cover.jpg", "cover.jpeg", "folder.jpg", "folder.jpeg", "front.jpg", "front.jpeg",
          "cover.png", "folder.png", "front.png")
JUNK = {".ds_store", "thumbs.db", "desktop.ini", "ehthumbs.db"}
TIMEOUT = 1800
MEMORY = 1536 * 1024 ** 2
MAX_IMAGE = 20 * 1024 ** 2
MAX_LYRICS = 512 * 1024
MAX_TAGS, MAX_TEXT, MAX_VALUES = 40 * 1024 ** 2, 1024 ** 2, 500  # of one song
CHUNK = 1024 * 1024


class Rejected(Exception):
    """The message is shown to the person."""


@dataclass(frozen=True)
class Limits:
    unpacked: int = 4 * 1024 ** 3
    files: int = 500
    free: int = 0


def is_junk(name: str) -> bool:
    parts = name.lower().split("/")
    return "__macosx" in parts or parts[-1].startswith("._") or parts[-1] in JUNK


def _check_name(name: str) -> None:
    if name.startswith("/") or "\\" in name or "\0" in name or re.match(r"^[A-Za-z]:", name) \
            or ".." in name.split("/"):
        raise Rejected("El ZIP contiene una ruta no permitida")


def unpack(path: Path, out: Path, limits: Limits, used: int, first: int = 0) -> list[dict]:
    """Extract with names of our own. The original ones are only kept as a text."""
    out.mkdir(exist_ok=True)
    found = []
    try:
        with zipfile.ZipFile(path) as z:
            entries = [e for e in z.infolist() if not e.is_dir()]
            # `filename` is already altered by Python; the original is what was sent.
            for e in z.infolist():
                _check_name(e.orig_filename)
            wanted = [e for e in entries if not is_junk(e.filename)]
            if len(wanted) + first > limits.files:
                raise Rejected(f"El ZIP tiene demasiados archivos (máximo {limits.files})")
            if used + sum(e.file_size for e in wanted) > limits.unpacked:
                raise Rejected("El ZIP es demasiado grande al descomprimirlo")
            for e in wanted:
                if e.flag_bits & 1:
                    raise Rejected("El ZIP tiene contraseña")
                if stat.S_IFMT(e.external_attr >> 16) not in (0, stat.S_IFREG):
                    raise Rejected("El ZIP contiene enlaces o archivos especiales")
                stored = out / f"{first + len(found):04d}"
                with z.open(e) as source, open(stored, "xb") as target:
                    while data := source.read(CHUNK):
                        used += len(data)
                        if used > limits.unpacked:  # it said it was smaller
                            raise Rejected("El ZIP es demasiado grande al descomprimirlo")
                        if shutil.disk_usage(out).free < limits.free:
                            raise Rejected("No hay espacio para descomprimir el ZIP")
                        target.write(data)
                found.append({"stored": stored.name, "name": e.filename})
    except Rejected:
        raise
    except Exception as err:
        raise Rejected("El ZIP está dañado o no se puede abrir") from err
    return found


# --- Runs in the limited process ----------------------------------------------------------------

def _tags_in(path: Path) -> tuple[dict, bool, bool]:
    """What it says, if it is within reason, and whether it has a cover and lyrics."""
    from . import tags
    from .audio import audio_range
    start, end = audio_range(path)
    if start + path.stat().st_size - end > MAX_TAGS:
        raise tags.UnsupportedFile("tiene etiquetas o relleno desmedidos")
    if len(tags.open_media(path).mgfile.tags or ()) > MAX_VALUES * 4:
        raise tags.UnsupportedFile("tiene etiquetas desmedidas")
    fields = tags.read_fields(path)
    cover = fields.pop("cover")
    lyrics = fields.pop("lyrics")
    words = [lyrics or "", *(x for v in fields.values() for x in (v if isinstance(v, list) else [v]) if isinstance(x, str))]
    if len(lyrics or "") > MAX_LYRICS or sum(map(len, words)) > MAX_TEXT or len(words) > MAX_VALUES or len(cover or b"") > MAX_IMAGE:
        raise tags.UnsupportedFile("tiene etiquetas desmedidas")
    return {k: _short(v) for k, v in fields.items() if k != "comments"}, bool(cover), bool(lyrics)


def describe_film(path: Path, name: str) -> dict:
    """A video. Its tags are read as those of a song where that is safe; if not, only what ffmpeg says."""
    from . import tags
    from .convert import probe, said_by
    from .editor import CannotEdit
    try:
        probed = probe(path, videos.DEMUXERS[path.suffix], film=True)
        length = float(probed["duration"] or 0)
    except (CannotEdit, ValueError) as err:
        if getattr(err, "reason", None) == "too_long":
            raise tags.UnsupportedFile("tarda demasiado en leerse") from err
        raise tags.UnsupportedFile("está dañado o no es un vídeo") from err
    fields, cover, editable = {}, False, path.suffix in tags.BOXED
    if editable:
        try:
            fields, cover, _ = _tags_in(path)
        except tags.UnsupportedFile as err:
            if "desmedid" in str(err):
                raise
            editable = False  # an unusual structure: it is kept as it is
    if not editable:
        fields = {k: _short(v) for k, v in said_by(probed["tags"]).items()}
    return {**dict.fromkeys(tags.FIELDS - {"cover", "lyrics", "comments"}), **fields, "stored": path.name, "name": name, "format": videos.NAME, "video": True, "editable": editable,
            "sounds": probed["sounds"], "bitrate": None, "bitdepth": None, "samplerate": None, "length": round(length, 1), "size": path.stat().st_size,
            "has_cover": cover, "has_lyrics": False}


def describe(path: Path, name: str) -> dict:
    from . import tags
    from .audio import decoded_md5
    media = tags.open_media(path)
    if not media.length or not media.samplerate:
        raise tags.UnsupportedFile("no contiene audio")
    if path.suffix == ".m4a" and _has_video(path):
        raise tags.UnsupportedFile("es un vídeo")
    fields, cover, lyrics = _tags_in(path)
    decoded_md5(path)
    return {
        **fields, "stored": path.name, "name": name, "format": media.format,
        "bitrate": media.bitrate, "bitdepth": media.bitdepth, "samplerate": media.samplerate,
        "length": round(media.length, 1), "size": path.stat().st_size,
        "has_cover": cover, "has_lyrics": lyrics,
    }


def _short(value):
    if isinstance(value, list):
        return [_short(v) for v in value]
    if isinstance(value, str):
        return "".join(c for c in value if c != "\0" and not 0xD800 <= ord(c) < 0xE000).strip()[:1000]
    return value if not isinstance(value, int) or 0 <= value <= 9999 else None


def _has_video(path: Path) -> bool:
    out = tools.run(
        "ffprobe", "-v", "error", "-f", "mov", "-protocol_whitelist", "file", "-show_entries",
        "stream=codec_type:stream_disposition=attached_pic", "-of", "json", f"file:{path}", timeout=60)
    streams = json.loads(out.stdout or b"{}").get("streams", [])
    return any(s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
               for s in streams)


def examine(folder: Path, files: list[dict], limits: Limits) -> dict:
    """Unpack `folder/up` in `folder/in` and describe it."""
    from .tags import UnsupportedFile
    out = folder / "in"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    listed, used = [], sum(f["size"] for f in files if not f["name"].lower().endswith(".zip"))
    for f in files:
        source = folder / "up" / f["stored"]
        if f["name"].lower().endswith(".zip"):
            new = unpack(source, out, limits, used, len(listed))
            used += sum((out / n["stored"]).stat().st_size for n in new)
            listed += new
        elif not is_junk(f["name"]):
            stored = f"{len(listed):04d}"
            os.link(source, out / stored)
            listed.append({"stored": stored, "name": f["name"]})

    tracks, films, bad, damaged, ignored, images, lyrics = [], [], [], [], [], [], []
    for f in listed:
        path, name = out / f["stored"], f["name"]
        suffix, base = Path(name).suffix.lower(), name.rsplit("/", 1)[-1].lower()
        if videos.is_video(path, name):
            try:
                path = path.rename(path.with_suffix(suffix))
                films.append(describe_film(path, name))
            except (UnsupportedFile, subprocess.TimeoutExpired) as err:
                damaged.append((name, f"{name}: {err if isinstance(err, UnsupportedFile) else 'tarda demasiado en leerse'}"))
        elif suffix in videos.KINDS:
            damaged.append((name, f"{name}: está dañado o no tiene vídeo" + (". Si es una canción, su nombre tiene que terminar en .m4a" if suffix == ".mp4" else "")))
        elif suffix in OTHER_AUDIO:
            bad.append(f"{name}: formato no admitido. La música, solo en FLAC, M4A y MP3")
        elif suffix in AUDIO:
            try:
                path = path.rename(path.with_suffix(suffix))
                tracks.append(describe(path, name))
            except (UnsupportedFile, subprocess.TimeoutExpired) as err:
                bad.append(f"{name}: {err if isinstance(err, UnsupportedFile) else 'tarda demasiado en leerse'}")
        elif base in COVERS and path.stat().st_size <= MAX_IMAGE and _as_jpeg(path):
            images.append({"stored": f["stored"], "name": name})
        elif suffix == ".lrc" and path.stat().st_size <= MAX_LYRICS:
            lyrics.append({"stored": f["stored"], "name": name})
        else:
            ignored.append(name)
    if bad or damaged and not tracks and not films:
        raise Rejected("\n".join([*bad, *(text for _, text in damaged)][:20]))
    ignored += [name for name, _ in damaged]  # the rest of the album is not lost for that, but a person is told
    if not tracks and not films:
        raise Rejected("No hay ningún archivo FLAC, M4A o MP3, ni ningún vídeo")

    groups: dict[str, list] = {}
    for t in tracks:
        groups.setdefault(_album_of(t), []).append(t)
    near: dict[str, list] = {k: [] for k in groups}
    alone: dict[str, list] = {}
    for f in films:
        where = _with_songs(f, groups)
        near[where].append(f) if where is not None else alone.setdefault(_album_of(f), []).append(f)
    result, used = [], set()
    for key, group in [*groups.items(), *alone.items()]:
        group.sort(key=lambda t: (t["disc"] or 0, t["track"] or 0, t["name"]))
        folders = {_folder_of(t) for t in group}
        parents = folders | {f.rpartition("/")[0] for f in folders}
        pictures = sorted((i for i in images if i["name"].rpartition("/")[0] in parents),
                          key=lambda i: COVERS.index(i["name"].rsplit("/", 1)[-1].lower()))
        stems = {Path(t["name"]).with_suffix("").as_posix(): t for t in group}
        texts = [{**x, "track": stems[s]["stored"]} for x in lyrics
                 if (s := Path(x["name"]).with_suffix("").as_posix()) in stems and not stems[s].get("video")]
        used |= {x["stored"] for x in texts}
        result.append({"tracks": group, "films": near.get(key, []) if group is groups.get(key) else [], "cover": pictures[0] if pictures else None, "lyrics": texts})
    ignored += [x["name"] for x in lyrics if x["stored"] not in used]  # those of a video go inside it
    return {"albums": result, "ignored": ignored[:100], "damaged": [text for _, text in damaged][:20]}


def _folder_of(one: dict) -> str:
    return one["name"].rpartition("/")[0]


def _album_of(one: dict) -> str:
    from .names import similar
    return similar(one["album"]) if one["album"] else f"/{_folder_of(one)}"


def _with_songs(film: dict, groups: dict[str, list]) -> str | None:
    """Which of the uploaded albums a video belongs to, only if it is clear."""
    if film["album"]:
        return key if (key := _album_of(film)) in groups else None
    here = _folder_of(film)
    for where in (here, here.rpartition("/")[0]) if here else (here,):
        some = [k for k, songs in groups.items() if where in map(_folder_of, songs)]
        if some:
            return some[0] if len(some) == 1 else None
    return next(iter(groups)) if len(groups) == 1 else None


def _as_jpeg(path: Path) -> bool:
    """Write it again as a JPEG: it proves that it is a picture, and leaves out where it was taken."""
    from .images import to_jpeg
    from .tags import UnsupportedFile
    new = path.with_name(f"{path.name}.jpg")
    try:
        to_jpeg(path, new)
        os.replace(new, path)
        return True
    except UnsupportedFile:
        return False


def limited_child(work) -> None:
    """The other side of `limited`."""
    folder = Path(sys.argv[1])
    job = json.loads(sys.stdin.read())
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    resource.setrlimit(resource.RLIMIT_FSIZE, (job["file_limit"], job["file_limit"]))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        result = work(folder, job)
    except Rejected as err:
        result = {"rejected": str(err)}
    (folder / "result.json").write_text(json.dumps(result))


def plain_env(**more) -> dict:
    """What another program needs to run, without the keys that Home Assistant leaves there."""
    return {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "LC_ALL", "TZ", "TMPDIR", "PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "BEETSDIR")} | more


# --- Runs in the worker -------------------------------------------------------------------------

def limited(module: str, folder: Path, job: dict, timeout: float = TIMEOUT, file_limit: int = 1024 ** 3) -> dict:
    """Run a module of ours in another process, so that a file made to break the readers only breaks that process."""
    out = folder / "result.json"
    out.unlink(missing_ok=True)
    child = subprocess.Popen(
        [sys.executable, "-m", module, str(folder)], stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True, text=True,
        cwd=Path(__file__).parents[1], env=plain_env())
    try:
        _, errors = child.communicate(json.dumps({**job, "file_limit": file_limit}), timeout)
    except subprocess.TimeoutExpired:
        os.killpg(child.pid, signal.SIGKILL)
        child.communicate()
        raise Rejected("Se ha superado el tiempo máximo de análisis") from None
    if child.returncode or not out.exists():
        print(errors[-2000:], file=sys.stderr)
        raise Rejected("No se han podido analizar los archivos")
    result = json.loads(out.read_text())
    out.unlink()
    if "rejected" in result:
        raise Rejected(result["rejected"])
    return result


def inspect(folder: Path, files: list[dict], limits: Limits) -> dict:
    return limited("mlm.intake", folder, {"files": files, "limits": asdict(limits)},
                   min(TIMEOUT, 300 + sum(f["size"] for f in files) / 1024 ** 2), limits.unpacked)


if __name__ == "__main__":
    limited_child(lambda folder, job: examine(folder, job["files"], Limits(**job["limits"])))
