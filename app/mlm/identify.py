"""Ask MusicBrainz, through beets, which release an album is. Nothing is written here."""

import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from . import PROJECT, VERSION

USER_AGENT = f"ha-music-library-manager/{VERSION}" + (f" ( {PROJECT} )" if PROJECT else "")
MAX_ANSWER = 20 * 1024 ** 2
# Releases closer than this are the same as far as the files can tell.
TIE_MARGIN = 0.03
# Below this they have nothing to do with the album.
MIN_SIMILARITY = 0.4


class ServiceUnavailable(Exception):
    """MusicBrainz did not answer: not the same as answering that it does not know."""


class NotARelease(Exception):
    pass


@dataclass(frozen=True)
class Candidate:
    release: str
    similarity: float
    album: str
    artist: str
    year: int | None
    country: str | None
    label: str | None
    media: str | None
    catalognum: str | None
    disambiguation: str | None
    discs: int
    track_count: int
    missing: list[str]
    extra: list[int]
    differences: list[str]
    compilation: bool
    # One per file, in the order the files were given; None if it matches no track.
    tracks: list[dict | None] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def setup(data_dir: Path) -> None:
    """Configure beets for this process only, ignoring any configuration of the user."""
    folder = Path(data_dir) / "beets"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.yaml").write_text(json.dumps({
        "library": ":memory:", "plugins": ["musicbrainz"],
        # Otherwise a failure looks like an album that does not exist.
        "raise_on_error": True,
        "per_disc_numbering": True,
        "musicbrainz": {"search_limit": 10},
    }))
    os.environ["BEETSDIR"] = str(folder)
    from beets import config, plugins
    config.clear()
    config.read(user=True)
    plugins.load_plugins()
    session = http_session()
    session.headers["User-Agent"] = USER_AGENT
    session.max_redirects = 3
    session.hooks["response"] = [_checked]


def _some(answer) -> bytes:
    """What has arrived, without waiting for more."""
    from urllib3.exceptions import HTTPError
    try:
        return answer.raw.read1(65536, decode_content=True)
    except HTTPError as err:
        raise ConnectionError(type(err).__name__) from err


WHOLE = 60  # seconds for all of an answer


def _checked(answer, **kw) -> None:
    """Only MusicBrainz, and not more than fits."""
    where = urlsplit(urljoin(answer.url, answer.headers.get("location", "") if answer.is_redirect else ""))
    if where.scheme != "https" or where.hostname != "musicbrainz.org" or where.port not in (None, 443):
        raise ConnectionError("redirección no permitida")
    body, until = bytearray(), time.monotonic() + WHOLE
    while part := _some(answer):
        body += part
        if time.monotonic() > until:
            answer.close()
            raise ConnectionError("tarda demasiado")
        if len(body) > MAX_ANSWER:
            answer.close()
            raise ConnectionError("respuesta demasiado grande")
    answer._content = bytes(body)


def http_session():
    from beets.metadata_plugins import get_metadata_source
    return get_metadata_source("musicbrainz").mb_api.session


def items_from(tracks: list[dict]) -> list:
    """`tracks` as described by `inspect_upload`."""
    from beets.library import Item
    names = {"title", "artist", "album", "albumartist", "track", "tracktotal", "disc", "disctotal",
             "year", "comp", "mb_albumid", "mb_trackid", "length"}
    return [Item(path=f"/{i}".encode(), **{k: v for k, v in t.items() if k in names and v is not None})
            for i, t in enumerate(tracks)]


def parse_release(text: str) -> str:
    """Accept the link or identifier of a release."""
    import re
    uuid = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
    text = text.strip().lower()
    found = re.fullmatch(rf"(?:https?://(?:[a-z]+\.)?musicbrainz\.org/release/)?({uuid})(?:[/?#].*)?", text)
    if not found:
        raise NotARelease("Pega el enlace o identificador de una edición (release) de MusicBrainz")
    return found[1]


def search(services, items: list, release: str | None = None) -> tuple[list[Candidate], list[str]]:
    """The candidates, best first, and the names of the services that do not answer."""
    if not release and not services.order("metadata"):
        return [], []
    try:
        return identify(items, release), []
    except ServiceUnavailable:
        return [], ["MusicBrainz"]


def identify(items: list, release: str | None = None) -> list[Candidate]:
    """Candidates, best first. With `release`, only that one."""
    from beets.autotag.match import tag_album
    from beets.autotag.source import Source
    source = Source.from_items(items)
    if not release and not (source.name and source.artist):
        return []
    try:
        matches = tag_album(source, search_ids=[release] if release else []).candidates
    except Exception as err:
        raise ServiceUnavailable(type(err).__name__) from err
    found = [_candidate(match, items) for match in matches]
    return found if release else [c for c in found if c.similarity >= MIN_SIMILARITY]


def _candidate(match, items: list) -> Candidate:
    info = match.info
    data = {id(item): track for item, track in match.merged_pairs}
    tracks = [_track(data[id(i)], info) if id(i) in data else None for i in items]
    distance = match.distance
    return Candidate(
        release=info.album_id, similarity=round(1 - float(distance.distance), 4),
        album=info.album, artist=info.artist, year=info.year, country=info.country,
        label=info.label, media=info.media, catalognum=info.catalognum,
        disambiguation=info.albumdisambig, discs=info.mediums or 1, track_count=len(info.tracks),
        missing=[t.title or "?" for t in match.extra_tracks],
        extra=[n for n, t in enumerate(tracks) if t is None],
        differences=sorted(k for k, v in distance.items() if v), compilation=bool(info.va),
        tracks=tracks,
    )


def _track(data: dict, info) -> dict:
    names = ("title", "artist", "artists", "artist_sort", "albumartist", "albumartists",
             "albumartist_sort", "album", "year", "track", "tracktotal", "disc", "disctotal",
             "mb_trackid", "mb_releasetrackid", "mb_albumid", "mb_releasegroupid",
             "mb_artistids", "mb_albumartistids")
    out = {name: data.get(name) for name in names if data.get(name)}
    out["comp"] = bool(info.va)
    return out


def ambiguity(candidates: list[Candidate], threshold: float) -> str | None:
    """Why a person must decide, or None if the first candidate is a safe choice."""
    if not candidates:
        return "not_found"
    best = candidates[0]
    if best.similarity < threshold:
        return "low_similarity"
    if best.missing or best.extra:
        return "tracks_differ"
    if len(candidates) > 1 and best.similarity - candidates[1].similarity < TIE_MARGIN:
        return "several_editions"
    return None


