"""Turn an uploaded picture into plain JPEGs: one for the folder and a small one for the songs.

Always written again, so that nothing hidden in it (such as where a photo was taken) stays.
"""

import subprocess
from pathlib import Path

from . import tools
from .tags import UnsupportedFile

MAX_BYTES = 20 * 1024 ** 2
MAX_SIDE, SMALL_SIDE = 1600, 800
KINDS = ((b"\xff\xd8\xff", "jpeg_pipe"), (b"\x89PNG\r\n\x1a\n", "png_pipe"))
TIMEOUT = 30


def _kind(head: bytes) -> str:
    for magic, kind in KINDS:
        if head.startswith(magic):
            return kind
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp_pipe"
    raise UnsupportedFile("La imagen tiene que ser JPEG, PNG o WebP")


def to_jpeg(source: Path, target: Path, side: int = MAX_SIDE) -> None:
    with open(source, "rb") as f:
        kind = _kind(f.read(12))
    fit = (f"scale='min({side},iw)':'min({side},ih)':force_original_aspect_ratio=decrease:"
           "force_divisible_by=2,format=yuvj420p")
    try:
        done = tools.run(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-threads", "1", "-max_pixels", "60000000",
            "-protocol_whitelist", "file,pipe", "-f", kind, "-i", f"file:{source}", "-frames:v", "1",
            "-map_metadata", "-1", "-vf", fit, "-c:v", "mjpeg", "-q:v", "3", "-f", "image2", "-update", "1",
            "-y", f"file:{target}", timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise UnsupportedFile("La imagen tarda demasiado en abrirse") from None
    if done.returncode or not target.exists() or target.read_bytes()[:3] != b"\xff\xd8\xff":
        target.unlink(missing_ok=True)
        raise UnsupportedFile("La imagen está dañada o no se puede abrir")


def convert(source: Path, target: Path, small: Path) -> None:
    to_jpeg(source, target)
    to_jpeg(source, small, SMALL_SIDE)
