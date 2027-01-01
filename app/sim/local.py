"""The whole application with an invented library and recorded MusicBrainz answers.

    python sim/local.py <empty folder>

Then open http://127.0.0.1:8123 with a browser that sends the headers of Home Assistant:
X-Remote-User-Id, X-Remote-User-Display-Name and X-Remote-User-Groups.
"""

import io
import json
import subprocess
import sys
import threading
from pathlib import Path

APP = Path(__file__).parents[1]
sys.path[:0] = [str(APP), str(APP / "tests")]

import mb_replay  # noqa: E402
import samples  # noqa: E402
from aiohttp import web  # noqa: E402
from mediafile import MediaFile  # noqa: E402

from mlm import identify, online  # noqa: E402
from mlm.guard import Library  # noqa: E402
from mlm.settings import Settings  # noqa: E402
from mlm.web import create_app  # noqa: E402
from mlm.worker import Worker  # noqa: E402


asked = {"lyrics": 0}


def internet(url: str, headers=None):
    """Invented covers and lyrics, with the shape of the real answers."""
    data = None
    if "lrclib" in url:
        asked["lyrics"] += 1
        if asked["lyrics"] == 3:  # once, the service asks to go slower
            return 429, {"Retry-After": "12"}, io.BytesIO(b"")
        if "Tema+2" in url and asked["lyrics"] < 6:
            return 500, {}, io.BytesIO(b"")
    if "assets.fanart.tv" in url:
        return 200, {}, io.BytesIO(samples.image("gold" if "/bigpreview/" in url else "darkgoldenrod"))
    elif "webservice.fanart.tv" in url:
        group = url.rsplit("/", 1)[1]
        data = {"albums": {group: {"albumcover": [
            {"id": "9", "url": "https://assets.fanart.tv/fanart/9.jpg", "likes": "2", "copyright": "Sello inventado", "copyright_link": "https://sello.example/disco"},
            {"id": "8", "url": "https://assets.fanart.tv/fanart/8.jpg", "likes": "1", "copyright": "Unknown"}]}}}
    elif "musicbrainz" in url:
        return 200, {}, io.BytesIO(b"{}")
    if "/api/get?" in url:
        data = {"duration": 1, "instrumental": False, "plainLyrics": "la la la", "syncedLyrics": "[00:00.10] la la\\n[00:00.60] la".replace("\\n", chr(10))}
        data = None if "Tema+3" in url else data
    elif "/release/" in url and url.endswith("/"):
        data = {"images": [{"id": n, "front": n == 1} for n in (1, 2, 3)]}
    elif "/release/" in url:
        name = url.rsplit("/", 1)[1][0]
        return 200, {}, io.BytesIO(samples.image({"2": "orange", "3": "purple"}.get(name, "steelblue")))
    return (200, {}, io.BytesIO(json.dumps(data).encode())) if data else (404, {}, io.BytesIO(b""))


def main():
    base = Path(sys.argv[1])
    for name in ("library", "data", "tones", "uploads", "copies"):
        (base / name).mkdir(parents=True)
    for n in range(200 if "muchos" in sys.argv else 24):
        album = samples.simple_album(n, 3)
        folder = base / "library" / album["albumartist"] / album["album"]
        folder.mkdir(parents=True)
        for name, content in samples.album_files(album, base / "tones", ("flac", "mp3", "m4a")[n % 3]).items():
            (folder / name).write_bytes(content)
            if n % 6:
                media = MediaFile(folder / name)
                media.year, media.genres = 1968 + 5 * (n % 9), [("Rock", "Jazz", "Clásica", "Folk")[n % 4], *(["Pop"] if n % 5 == 0 else [])]
                media.save()
        if n % 4:
            color = ("teal", "orange", "purple")[n % 3]
            (folder / "cover.jpg").write_bytes(samples.image(color))
    album = mb_replay.album("ambiguous")
    album |= {"album": "Kind of Blu", "tagged": True, "tracks": [
        {**t, "title": "So Wat"} if n == 0 else t for n, t in enumerate(album["tracks"])]}
    folder = base / "library" / "Miles Davis" / "Kind of Blu"
    folder.mkdir(parents=True)
    for name, content in samples.album_files(album, base / "tones").items():
        (folder / name).write_bytes(content)
    for name in ("clear", "ambiguous", "multidisc"):
        (base / "uploads" / name).mkdir()
        album = {**mb_replay.album(name), "tagged": name == "clear"}
        for file, content in samples.album_files(album, base / "tones", "mp3").items():
            (base / "uploads" / name / file).write_bytes(content)

    for name, codec, seconds in (("01 Obertura.wav", "pcm_s16le", 4), ("02 Interludio.ogg", "libvorbis", 3), ("03 Final.opus", "libopus", 3), ("04 Viejo.wma", "wmav2", 3)):
        folder = base / "library" / "Orquesta de prueba" / "Directo"
        folder.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency=330:duration={seconds}", "-c:a", codec, str(folder / name)], check=True)
    film = ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=6:size=320x180:rate=10", "-f", "lavfi", "-i", "sine=duration=6"]
    for name, codecs in (("Grupo 1/Disco 1/04 Videoclip.webm", ["-c:v", "libvpx", "-c:a", "libvorbis"]), ("Grupo 1/Disco 1/05 Entrevista.mp4", ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"]),
                         ("Grupo 2/En directo/Gira.avi", ["-c:v", "mpeg4", "-c:a", "mp3"]),
                         ("Grupo 1/Disco 1/06 Ensayo.m4v", ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-f", "mp4"]),
                         ("../uploads/solo/Concierto.mp4", ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"]),
                         ("../uploads/solo/Backstage.mkv", ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"])):
        target = base / "library" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([*film, *codecs, str(target)], check=True)
    (base / "library" / "Orquesta de prueba" / "Comprada.m4p").write_bytes(b"protegida")

    # Songs that cannot be read, each one in its own way.
    folder = base / "library" / "Grupo 5" / "Disco 5"
    tone = lambda name, *how, seconds=8: subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency=520:duration={seconds}", "-metadata", f"title={name}", "-metadata", "album=Disco 5",  # noqa: E731
                                                         "-metadata", "artist=Grupo 5", "-metadata", "album_artist=Grupo 5", *how, "-y", str(folder / "tono")], check=True)
    tone("En trozos", "-c:a", "aac", "-movflags", "+frag_keyframe+empty_moov", "-frag_duration", "1000000", "-f", "mp4")
    (folder / "tono").rename(folder / "04 En trozos.m4a")
    tone("Es un MP3", "-c:a", "libmp3lame", "-f", "mp3")
    (folder / "tono").rename(folder / "05 Es un MP3.m4a")
    tone("Cortada", "-c:a", "aac", "-movflags", "+faststart", "-f", "ipod")
    (folder / "06 Cortada.m4a").write_bytes((folder / "tono").read_bytes()[:45000])
    (folder / "tono").unlink()
    (folder / "07 Vacía.m4a").touch()

    settings = Settings(library_path=base / "library", backup_path=base / "copies")
    library = Library(settings.library_path, require_mount=False)
    identify.setup(base / "data")
    identify.http_session().request = mb_replay.replay
    online.fetch = internet
    worker = Worker(library, base / "data", settings)

    def work():
        import time
        threading.Thread(target=worker._heartbeat, daemon=True).start()
        threading.Thread(target=worker._watch, daemon=True).start()
        while True:
            if "despacio" in sys.argv and worker.store.saving():  # to see what is on the screen meanwhile
                time.sleep(4)
            if not worker.step():
                time.sleep(0.5)
    threading.Thread(target=work, daemon=True).start()
    web.run_app(create_app(base / "data", settings, library=library, trusted_proxy="127.0.0.1"),
                host="127.0.0.1", port=8123)


if __name__ == "__main__":
    main()
