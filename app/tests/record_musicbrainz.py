"""Record real MusicBrainz answers for the tests. Run by hand; the tests never use the network.

    python tests/record_musicbrainz.py

Only core data is kept (CC0). Tags and genres have another licence and are
removed, and so are aliases, which are long and not needed.
"""

import gzip
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parents[1]), str(Path(__file__).parent)]

import mb_replay  # noqa: E402
from mlm import identify  # noqa: E402

# name -> search, and which of the results to imitate (track count)
ALBUMS = {
    "clear": ("Artificial Heart", "Jonathan Coulton", None),
    "ambiguous": ("Kind of Blue", "Miles Davis", 5),
    "multidisc": ("Ghosts I-IV", "Nine Inch Nails", 36),
    "compilation": ("Dark Was the Night", "Various Artists", 31),
    "missing": ("Disco Inexistente Zzyzx", "Banda Inventada Qwxz", 0),
}
EMPTY = {"tags", "genres", "aliases"}  # beets expects them


def strip(data):
    if isinstance(data, dict):
        return {k: [] if k in EMPTY else strip(v) for k, v in data.items()}
    return [strip(v) for v in data] if isinstance(data, list) else data


def main():
    identify.setup(Path(tempfile.mkdtemp()))
    session = identify.http_session()
    real = session.request
    answers, albums = {}, {}

    def recording(method, url, **kw):
        key = mb_replay.key(url, kw.get("params"))
        if key not in answers:
            for attempt in range(20):
                try:
                    answers[key] = strip(real(method, url, **kw).json())
                    break
                except Exception as err:
                    print("  retry", type(err).__name__, flush=True)
                    time.sleep(2)
            else:
                raise SystemExit(f"no answer: {key}")
        return mb_replay.Answer(answers[key])

    session.request = recording
    for name, (title, artist, count) in ALBUMS.items():
        print(name, flush=True)
        if count == 0:
            tracks = [{"title": "Nada", "artist": artist, "length": 200, "disc": 1, "track": 1}]
            album = {"album": title, "albumartist": artist, "tracks": tracks}
        else:
            found = mb_replay.search_releases(title, artist)
            info = next(i for i in found if count in (None, len(i.tracks)))
            album = {
                "album": info.album, "albumartist": info.artist, "mb_albumid": info.album_id,
                "tracks": [{"title": t.title, "artist": t.artist or info.artist, "disc": t.medium,
                            "length": t.length or 180, "track": t.medium_index} for t in info.tracks],
            }
        albums[name] = album
        # The same questions the application will ask later.
        proposal = identify.identify(mb_replay.fake_items(album))
        print("  ", [(round(c.similarity, 3), c.year, c.country, len(c.tracks)) for c in proposal], flush=True)
        if album.get("mb_albumid"):
            identify.identify(mb_replay.fake_items(album), release=album["mb_albumid"])
    with gzip.GzipFile(mb_replay.FILE, "wb", mtime=0) as f:
        f.write(json.dumps({"albums": albums, "answers": answers}, ensure_ascii=False).encode())
    print("done", mb_replay.FILE.stat().st_size, len(answers))


if __name__ == "__main__":
    main()
