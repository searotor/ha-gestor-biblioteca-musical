"""Generate small tagged audio samples. Nothing here comes from a real library."""

import struct
import subprocess
from functools import cache
from pathlib import Path

from mutagen.apev2 import APEv2
from mutagen.flac import FLAC, Picture
from mutagen.id3 import (
    APIC, COMM, ID3, PRIV, TALB, TCON, TIT2, TPE1, TPE2, TRCK, TXXX, TYER, USLT,
)
from mutagen.mp4 import MP4, AtomDataType, MP4Cover, MP4FreeForm

VARIANTS = [
    "flac", "aac", "aac_moov_first", "alac", "mp3_v24", "mp3_v23", "mp3_v22", "mp3_v1_ape",
]
EXTENSION = {"flac": ".flac", "aac": ".m4a", "aac_moov_first": ".m4a", "alac": ".m4a"}
LYRICS = "Primera línea\nSegunda línea"


def _ffmpeg(*args: str) -> bytes:
    return subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", *args],
        check=True, capture_output=True,
    ).stdout


@cache
def _tone(codec: str, seconds: float, freq: int, faststart: bool, tmp: str) -> bytes:
    suffix = {"flac": ".flac", "libmp3lame": ".mp3"}.get(codec, ".m4a")
    out = Path(tmp) / f"tone-{codec}-{seconds}-{freq}-{faststart}{suffix}"
    extra = ["-movflags", "+faststart"] if faststart else []
    _ffmpeg(
        "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}:sample_rate=44100",
        "-ac", "2", "-c:a", codec, "-map_metadata", "-1", *extra, "-y", str(out),
    )
    return out.read_bytes()


@cache
def image(color: str = "red", codec: str = "mjpeg") -> bytes:
    return _ffmpeg(
        "-f", "lavfi", "-i", f"color={color}:size=64x64", "-frames:v", "1",
        "-f", "image2pipe", "-c:v", codec, "-",
    )


def pcm_md5(path: Path) -> str:
    """Hash of the decoded audio, independent from the code under test."""
    return _ffmpeg("-i", str(path), "-map", "0:a", "-f", "md5", "-").decode().strip()


def _syncsafe(n: int) -> bytes:
    return bytes((n >> s) & 0x7F for s in (21, 14, 7, 0))


def id3v22_tag(frames: list[tuple[str, bytes]]) -> bytes:
    """Mutagen cannot write ID3v2.2, which old iTunes versions produced."""
    body = b"".join(
        name.encode() + struct.pack(">I", len(data))[1:] + data for name, data in frames
    )
    body += b"\0" * 64
    return b"ID3\x02\x00\x00" + _syncsafe(len(body)) + body


def _text(value: str) -> bytes:
    return b"\x00" + value.encode("latin-1")


def id3v22_frames(unknown: bool = False) -> list[tuple[str, bytes]]:
    frames = [
        ("TT2", _text("Título")), ("TP1", _text("Artista")), ("TP2", _text("Artista álbum")),
        ("TAL", _text("Álbum")), ("TYE", _text("1999")), ("TRK", _text("1/2")),
        ("TCO", _text("(17)")), ("TCP", _text("1")), ("TEN", _text("iTunes 6")),
        ("COM", b"\x00engiTunNORM\x00 0000 1111"), ("ULT", b"\x00spa\x00" + LYRICS.encode("latin-1")),
        ("RVA", b"\x03\x10\x00\x10\x00\x10\x00\x00\x00\x00"),
        ("PIC", b"\x00JPG\x03\x00" + image("red")),
    ]
    if unknown:
        frames.append(("XQZ", b"datos desconocidos de otro programa"))
    return frames


def make(variant: str, path: Path, tmp: Path, *, seconds=0.5, freq=440, title="Título",
         artist="Artista", albumartist="Artista álbum", album="Álbum", track=1) -> Path:
    """Create a sample with normal tags, a cover, lyrics and tags nobody knows."""
    path = path.with_suffix(EXTENSION.get(variant, ".mp3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    codec = {"flac": "flac", "aac": "aac", "aac_moov_first": "aac", "alac": "alac"}.get(
        variant, "libmp3lame")
    audio = _tone(codec, seconds, freq, variant == "aac_moov_first", str(tmp))

    if variant == "mp3_v22":
        path.write_bytes(id3v22_tag(id3v22_frames()) + _strip_id3(audio))
        return path
    path.write_bytes(_strip_id3(audio) if codec == "libmp3lame" else audio)

    if variant == "flac":
        f = FLAC(path)
        f.update({
            "title": title, "artist": artist, "albumartist": albumartist, "album": album,
            "date": "1999-05-04", "tracknumber": str(track), "genre": ["Rock", "Pop"],
            "lyrics": LYRICS, "ETIQUETA_RARA": ["uno", "dos"],
        })
        for kind, color in ((3, "red"), (4, "green")):
            pic = Picture()
            pic.type, pic.mime, pic.data, pic.desc = kind, "image/jpeg", image(color), f"img{kind}"
            f.add_picture(pic)
        f.save()
    elif path.suffix == ".m4a":
        f = MP4(path)
        f["\xa9nam"], f["\xa9ART"], f["aART"], f["\xa9alb"] = [title], [artist], [albumartist], [album]
        f["\xa9day"], f["trkn"], f["\xa9gen"], f["\xa9lyr"] = ["1999-05-04"], [(track, 2)], ["Rock"], [LYRICS]
        f["covr"] = [MP4Cover(image("red"), MP4Cover.FORMAT_JPEG),
                     MP4Cover(image("green"), MP4Cover.FORMAT_JPEG)]
        f["apID"] = ["cuenta-ficticia"]
        f["----:com.ejemplo:RARA"] = [MP4FreeForm(b"\x00\x01\x02", AtomDataType.IMPLICIT)]
        f.save()
    else:
        tags = ID3()
        for frame in (
            TIT2(encoding=3, text=title), TPE1(encoding=3, text=artist),
            TPE2(encoding=3, text=albumartist), TALB(encoding=3, text=album),
            TRCK(encoding=0, text=f"{track}/2"), TCON(encoding=3, text="Rock"),
            USLT(encoding=3, lang="spa", desc="", text=LYRICS),
            COMM(encoding=0, lang="eng", desc="iTunNORM", text=" 0000 1111"),
            TXXX(encoding=3, desc="ETIQUETA_RARA", text="uno"),
            PRIV(owner="ejemplo", data=b"\x00\x01"),
            APIC(encoding=0, mime="image/jpeg", type=3, desc="front", data=image("red")),
            APIC(encoding=0, mime="image/jpeg", type=4, desc="back", data=image("green")),
        ):
            tags.add(frame)
        tags.add(TYER(encoding=0, text="1999"))
        if variant == "mp3_v23":
            tags.unknown_frames = [b"XQZW" + struct.pack(">IH", 12, 0) + b"desconocido!"]
            tags._unknown_v2_version = 3
            tags.update_to_v23()
            tags.save(path, v2_version=3)
        else:
            tags.update_to_v24()
            tags.save(path, v1=2 if variant == "mp3_v1_ape" else 0)
    if variant == "mp3_v1_ape":
        # Mutagen appends APEv2 after ID3v1; the usual order is the opposite.
        data = path.read_bytes()
        assert data[-128:-125] == b"TAG"
        path.write_bytes(data[:-128])
        ape = APEv2()
        ape["MP3GAIN_MINMAX"] = "100,200"
        ape.save(path)
        path.write_bytes(path.read_bytes() + data[-128:])
    return path


def _strip_id3(data: bytes) -> bytes:
    if data[:3] == b"ID3":
        size = 0
        for b in data[6:10]:
            size = size << 7 | b
        data = data[10 + size:]
    return data[:-128] if data[-128:-125] == b"TAG" else data


# --- Whole albums --------------------------------------------------------------------------

@cache
def _silence(seconds: int, codec: str, tmp: str) -> bytes:
    """Long enough to match real durations, and almost nothing on disk."""
    suffix = {"flac": ".flac", "libmp3lame": ".mp3"}.get(codec, ".m4a")
    out = Path(tmp) / f"silence-{seconds}-{codec}{suffix}"
    _ffmpeg("-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono", "-t", str(seconds), "-c:a", codec,
            "-map_metadata", "-1", "-y", str(out))
    return out.read_bytes()


def album_files(album: dict, tmp: Path, kind: str = "flac") -> dict[str, bytes]:
    """The files somebody would upload: {name: content}."""
    codec, suffix = {"flac": ("flac", ".flac"), "mp3": ("libmp3lame", ".mp3"),
                     "m4a": ("aac", ".m4a")}[kind]
    from mediafile import MediaFile
    files = {}
    for n, t in enumerate(album["tracks"], 1):
        path = Path(tmp) / f"work{suffix}"
        path.write_bytes(_silence(max(1, round(t.get("length") or 1)), codec, str(tmp)))
        media = MediaFile(str(path))
        media.title, media.artist = t["title"], t.get("artist") or album["albumartist"]
        media.album, media.albumartist = album["album"], album["albumartist"]
        media.track, media.disc = t.get("track") or n, t.get("disc") or 1
        media.disctotal = max(x.get("disc") or 1 for x in album["tracks"])
        media.comp = album["albumartist"] == "Various Artists"
        if album.get("tagged"):
            media.mb_albumid = album["mb_albumid"]
        media.save()
        files[f"{n:02d}{suffix}"] = path.read_bytes()
    return files


def simple_album(n: int, tracks: int = 2) -> dict:
    return {"album": f"Disco {n}", "albumartist": f"Grupo {n % 7}",
            "tracks": [{"title": f"Tema {i}", "track": i} for i in range(1, tracks + 1)]}
