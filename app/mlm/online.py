"""Covers and lyrics, from the services that somebody has chosen.

Only asks for names and identifiers. Addresses are always built here, and a redirection is
only followed to the servers where that same service keeps its pictures.
"""

import http.client
import json
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode, urljoin, urlsplit

from . import pace
from .identify import USER_AGENT, ServiceUnavailable
from .images import MAX_BYTES
from .services import SERVICES
from .songs import MAX_LYRICS

COVERS, LYRICS, FANART = "https://coverartarchive.org", "https://lrclib.net", "https://webservice.fanart.tv"
HOSTS = {
    "coverartarchive": ("coverartarchive.org", "archive.org", ".archive.org"), "lrclib": ("lrclib.net",),
    "fanarttv": ("webservice.fanart.tv", "assets.fanart.tv"),
    "musicbrainz": ("musicbrainz.org",),
}
UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
FANART_REF = re.compile(rf"fanarttv/({UUID})/(\d{{1,20}})")
REF = re.compile(rf"release(?:-group)?/{UUID}/(?:front|\d{{1,20}})|{FANART_REF.pattern}")
TIMEOUT, REDIRECTS = 15, 4
WHOLE = 60  # seconds for all of an answer: TIMEOUT is only for each piece
MAX_JSON, MAX_PICTURES = 4 * 1024 ** 2, 12
NEAR = 3  # seconds a recording may differ and still have the same lyrics
LONG_WAIT = 120  # more than this is as if the service were down


def is_uuid(text) -> bool:
    return isinstance(text, str) and re.fullmatch(UUID, text) is not None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _allowed(url: str, service: str) -> bool:
    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and parts.port in (None, 443) and not parts.username and any(
        host.endswith(h) if h.startswith(".") else host == h for h in HOSTS[service])


def fetch(url: str, headers: dict | None = None) -> tuple[int, dict, object]:
    """One request, without following redirections. Tests replace this."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*", **(headers or {})})
    try:
        answer = _opener.open(request, timeout=TIMEOUT)
        return answer.status, dict(answer.headers), answer
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), err


class BadKey(ServiceUnavailable):
    pass


def _body_of(body, limit: int, said: str | None) -> bytes:
    """All of it, or an error: a cut picture looks like a good one, and one that trickles would keep the queue waiting."""
    until, data = time.monotonic() + WHOLE, bytearray()
    while len(data) <= limit:
        some = body.read1(min(65536, limit + 1 - len(data)))
        if not some:
            break
        data += some
        if time.monotonic() > until:
            raise ServiceUnavailable("tarda demasiado")
    if len(data) > limit:
        raise ServiceUnavailable("respuesta demasiado grande")
    if (said or "").isdigit() and len(data) < int(said):
        raise ServiceUnavailable("respuesta incompleta")
    return bytes(data)


def _get(service: str, url: str, limit: int, secret: dict | None = None) -> bytes | None:
    """The answer, or None if there is nothing there. `secret` never leaves for another address."""
    first, waited = url, False
    pace.turn(service)
    try:
        for _ in range(REDIRECTS + 1):
            if not _allowed(url, service):
                raise ServiceUnavailable("redirección no permitida")
            status, headers, body = fetch(url, secret) if secret and url == first else fetch(url)
            headers = {k.lower(): v for k, v in headers.items()}
            with body:
                if status in (301, 302, 303, 307, 308):
                    url = urljoin(url, headers.get("location", ""))
                    continue
                if status == 429 or status == 503 and headers.get("retry-after"):
                    seconds = pace.hold(service, headers.get("retry-after"))
                    if waited or seconds > pace.PATIENCE:
                        raise pace.Wait(seconds)
                    waited = True
                    pace.turn(service)
                    continue
                if status in (401, 403) and secret:
                    raise BadKey("no acepta la clave")
                if status == 404:
                    return None
                if status != 200:
                    raise ServiceUnavailable(f"respuesta {status}")
                return _body_of(body, limit, headers.get("content-length"))
    except (OSError, ValueError, http.client.HTTPException) as err:
        raise ServiceUnavailable(type(err).__name__) from err
    raise ServiceUnavailable("demasiadas redirecciones")


def get_json(service: str, url: str, secret: dict | None = None):
    data = _get(service, url, MAX_JSON, secret)
    try:
        return None if data is None else json.loads(data)
    except (ValueError, RecursionError) as err:
        raise ServiceUnavailable("respuesta no válida") from err


# --- Checking ------------------------------------------------------------------------------------

def check(service: str, key: str | None) -> None:
    """Whether it answers, and accepts the key. Asks for something that never changes, and does not look at it."""
    group = "b1392450-e666-3926-a536-22c65f834433"  # a well known album
    if service == "musicbrainz":
        get_json(service, "https://musicbrainz.org/ws/2/release-group/" + group + "?fmt=json")
    elif service == "coverartarchive":
        get_json(service, f"{COVERS}/release-group/{group}")
    elif service == "fanarttv":
        fanart(group, key)
    else:
        get_json(service, f"{LYRICS}/api/search?" + urlencode({"track_name": "Yellow", "artist_name": "Coldplay"}))


_kept: dict[str, str] = {}  # addresses of fanart.tv already known


# --- Covers -------------------------------------------------------------------------------------

def archive(release: str | None, group: str | None = None) -> list[dict]:
    """Pictures to choose from, fronts first. `ref` is what `picture` asks for."""
    found = []
    answer = get_json("coverartarchive", f"{COVERS}/release/{release}/") if release and re.fullmatch(UUID, release) else None
    for one in (answer or {}).get("images", []) if isinstance(answer, dict) else []:
        ref = f"release/{release}/{one.get('id')}" if isinstance(one, dict) else ""
        if REF.fullmatch(ref):
            found.append({"ref": ref, "front": one.get("front") is True})
    found.sort(key=lambda one: not one["front"])
    if group and re.fullmatch(UUID, group) and not any(one["front"] for one in found):
        found.insert(0, {"ref": f"release-group/{group}/front", "front": True, "other_edition": True})
    return found[:MAX_PICTURES]


def _address(url: str) -> str | None:
    try:
        return urlsplit(url).hostname
    except ValueError:
        return None


def _owner(one: dict) -> dict:
    """Whose the picture is and where it came from, if they are known. Written by whoever uploaded it."""
    said, link = one.get("copyright"), one.get("copyright_link")
    owner = " ".join("".join(c if c.isprintable() else " " for c in said[:300]).split())[:150] if isinstance(said, str) else ""
    try:
        parts = urlsplit(link) if isinstance(link, str) and len(link) <= 500 and link.isprintable() else None
        good = parts and parts.scheme in ("http", "https") and parts.hostname and not parts.username
    except ValueError:
        good = False
    return {"owner": owner if owner and owner.lower() != "unknown" else None, "link": link if good else None}


def fanart(group: str | None, key: str | None) -> dict[str, dict]:
    """The covers of an album, by the reference that `picture` asks for. Best liked first.
    With the key of a person there is no need of one of the application."""
    answer = get_json("fanarttv", f"{FANART}/v3/music/albums/{group}", {"client-key": key}) if is_uuid(group) and key else None
    albums = answer.get("albums") if isinstance(answer, dict) else None
    mine = albums.get(group) if isinstance(albums, dict) else None
    listed = mine.get("albumcover") if isinstance(mine, dict) else None
    good = [one for one in listed if isinstance(one, dict) and isinstance(one.get("url"), str)] if isinstance(listed, list) else []
    good = [one for one in good if _address(one["url"]) == "assets.fanart.tv"]
    good.sort(key=lambda one: -int(one["likes"]) if re.fullmatch(r"\d{1,9}", str(one.get("likes"))) else 0)
    found = {f"fanarttv/{group}/{one.get('id')}": {"url": one["url"], **_owner(one)} for one in good
             if _allowed(one["url"], "fanarttv")}
    return {ref: one for ref, one in list(found.items())[:MAX_PICTURES] if REF.fullmatch(ref)}


def covers(services, release: str | None, group: str | None = None) -> tuple[list[dict], list[str]]:
    """Those of all the services in use, in their order, and which ones do not answer."""
    found, down = [], []
    for service in services.order("covers"):
        try:
            some = archive(release, group) if service == "coverartarchive" else \
                [{"ref": ref, "front": True, "owner": one["owner"], "link": one["link"]} for ref, one in fanart(group, services.key(service)).items()]
            found += [{**one, "service": SERVICES[service].name} for one in some]
        except ServiceUnavailable as err:
            down.append(f"{SERVICES[service].name}: {err}")
    return found, down


def first_covers(services, release: str, group: str | None):
    """The covers to try for an upload, one by one, with the name of who has them."""
    for service in services.order("covers"):
        try:
            if service == "coverartarchive":
                for ref in (is_uuid(release) and f"release/{release}/front", is_uuid(group) and f"release-group/{group}/front"):
                    if ref and (data := picture(ref, 1200)):
                        yield SERVICES[service].name, data
            else:
                key = services.key(service)
                for ref in list(fanart(group, key))[:2]:
                    if data := picture(ref, 1200, key):
                        yield SERVICES[service].name, data
        except ServiceUnavailable as err:
            yield err


def picture(ref: str, size: int, key: str | None = None) -> bytes | None:
    if not REF.fullmatch(ref) or size not in (250, 500, 1200):
        raise ValueError(ref)
    if there := FANART_REF.fullmatch(ref):  # its address is asked again: it never comes from outside
        url = _kept.get(ref) or fanart(there[1], key).get(ref, {}).get("url")
        if not url:
            return None
        _kept[ref] = url
        if len(_kept) > 500:
            _kept.pop(next(iter(_kept)))
        # A whole one can take a thousand times what is seen of it in the list.
        small = url.replace("/fanart/", "/bigpreview/", 1) if size == 250 else url
        return small != url and _get("fanarttv", small, MAX_BYTES) or _get("fanarttv", url, MAX_BYTES)
    # A group only offers its front, and the list does not say whether there is one.
    return _get("coverartarchive", f"{COVERS}/{ref}-{size}{'' if ref.endswith('front') else '.jpg'}", MAX_BYTES)


# --- Lyrics -------------------------------------------------------------------------------------

def _writable(text: str) -> bool:
    """JSON can carry halves of characters, which cannot be saved."""
    try:
        text.encode()
        return True
    except UnicodeEncodeError:
        return False


def _words(one) -> dict | None:
    if not isinstance(one, dict):
        return None
    for name, synced in (("syncedLyrics", True), ("plainLyrics", False)):
        text = one.get(name)
        if isinstance(text, str) and text.strip() and len(text) <= MAX_LYRICS and _writable(text):
            return {"text": text.strip(), "synced": synced, "instrumental": False}
    return {"text": None, "synced": False, "instrumental": True} if one.get("instrumental") is True else None


def lrclib(title: str | None, artist: str | None, album: str | None, length: float | None) -> dict | None:
    """The words of that recording, with times if there are. Never those of another length."""
    if not title or not artist:
        return None
    exact = None
    if album and length:
        exact = _words(get_json("lrclib", f"{LYRICS}/api/get?" + urlencode({
            "track_name": title, "artist_name": artist, "album_name": album, "duration": round(length)})))
        if exact and (exact["synced"] or exact["instrumental"]):
            return exact
    found = get_json("lrclib", f"{LYRICS}/api/search?" + urlencode({"track_name": title, "artist_name": artist}))
    near = []
    for one in found if isinstance(found, list) and length else []:
        seconds, words = one.get("duration") if isinstance(one, dict) else None, _words(one)
        if words and isinstance(seconds, (int, float)) and 0 <= seconds < 1e6 and abs(seconds - length) <= NEAR \
                and _same(one, title, artist):
            near.append((not words["synced"], words["instrumental"], abs(seconds - length), words))
    best = min(near, key=lambda n: n[:3])[3] if near else None
    return best if best and (best["synced"] or not exact) else exact


def _same(one: dict, title: str, artist: str) -> bool:
    """The search is wide: it also gives songs that only share some word."""
    from .names import similar
    there = similar(str(one.get("artistName") or ""))
    return similar(str(one.get("trackName") or "")) == similar(title) \
        and (similar(artist) in there or there in similar(artist) and there != "")


def lyrics(services, title: str | None, artist: str | None, album: str | None, length: float | None) -> dict | None:
    if "lrclib" not in services.order("lyrics"):
        return None
    got = lrclib(title, artist, album, length)
    return got and {**got, "service": SERVICES["lrclib"].name}
