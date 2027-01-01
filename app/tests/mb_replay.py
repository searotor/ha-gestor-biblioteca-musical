"""Answer MusicBrainz requests from the recorded file, and fail on anything else."""

import gzip
import json
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

FILE = Path(__file__).parent / "data" / "musicbrainz.json.gz"


def key(url: str, params: dict | None) -> str:
    kept = {k: str(v) for k, v in (params or {}).items() if k != "fmt"}
    return f"{urlsplit(url).path}?{json.dumps(kept, sort_keys=True, ensure_ascii=False)}"


class Answer:
    status_code = 200

    def __init__(self, data):
        self.data = data

    def json(self):
        return json.loads(json.dumps(self.data))


@cache
def recorded() -> dict:
    return json.loads(gzip.decompress(FILE.read_bytes()))


def album(name: str) -> dict:
    return json.loads(json.dumps(recorded()["albums"][name]))


def replay(method, url, **kw):
    found = recorded()["answers"].get(key(url, kw.get("params")))
    if found is None and "query" in kw["params"]:
        return Answer({"releases": []})  # the invented albums of the tests
    assert found is not None, f"petición no grabada: {key(url, kw.get('params'))}"
    return Answer(found)


def search_releases(album: str, artist: str) -> list:
    from beets import metadata_plugins
    return list(metadata_plugins.candidates([], artist, album, artist == "Various Artists"))


def fake_items(album: dict) -> list:
    from beets.library import Item
    return [Item(album=album.get("album") or "", albumartist=album.get("albumartist") or "",
                 mb_albumid="", format="FLAC",
                 **{k: t.get(k) or 0 for k in ("track", "disc", "length")},
                 **{k: t.get(k) or "" for k in ("title", "artist")})
            for t in album["tracks"]]
