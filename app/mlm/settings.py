"""Options chosen in Home Assistant."""

import dataclasses
import json
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from pathlib import Path, PurePosixPath

MIB = 1024 ** 2
GIB = 1024 ** 3


@dataclass(frozen=True)
class Settings:
    library_path: Path
    threshold: float = 0.9
    max_upload: int = 2 * GIB
    max_unpacked: int = 4 * GIB
    max_files: int = 500
    undo_days: int = 90
    lyrics_files: bool = True
    backup_path: Path | None = None
    backup_days: int = 0  # 0: only by hand
    backup_keep: int = 3
    ma_url: str = ""
    ma_token: str = field(default="", repr=False)  # never in a log
    reserved_space: int = GIB  # never fill the disk Home Assistant lives on

    def replace(self, **kw) -> "Settings":
        return dataclasses.replace(self, **kw)


def _in_media(name: str, text: str) -> PurePosixPath:
    folder = PurePosixPath(text.strip())
    if folder.parts[:2] != ("/", "media") or len(folder.parts) < 3 or ".." in folder.parts:
        raise ValueError(f"{name} debe ser una carpeta dentro de /media")
    return folder


def load(path: Path) -> Settings:
    raw = json.loads(path.read_text())
    folder = _in_media("library_path", raw["library_path"])
    copies = _in_media("backup_path", raw["backup_path"]) if (raw.get("backup_path") or "").strip() else None
    if copies and (copies.is_relative_to(folder) or folder.is_relative_to(copies)):
        raise ValueError("backup_path no puede estar dentro de la biblioteca, ni al revés")
    url = (raw.get("music_assistant_url") or "").strip()
    if url and (urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname or urlsplit(url).username):
        raise ValueError("music_assistant_url debe ser una dirección como http://nombre:8095")
    return Settings(
        library_path=Path(folder), threshold=raw["auto_import_threshold"] / 100,
        max_upload=raw["max_upload_mb"] * MIB, max_unpacked=2 * raw["max_upload_mb"] * MIB,
        max_files=raw["max_files"], undo_days=raw["undo_days"], lyrics_files=raw["lyrics_files"],
        ma_url=url,
        backup_path=copies and Path(copies), backup_days=raw["backup_days"], backup_keep=raw["backup_keep"],
        ma_token=(raw.get("music_assistant_token") or "").strip(),
    )
