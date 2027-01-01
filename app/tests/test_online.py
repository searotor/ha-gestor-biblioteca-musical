"""Covers, lyrics and releases found on the Internet. The answers have the real shape, with invented contents."""

from urllib.parse import parse_qs, urlsplit

import subprocess

import pytest

import mb_replay
import samples
from conftest import names
from mlm import identify, index, online, tags
from test_edit import contents, undo
from test_web import USER, WRITE, ask, client  # noqa: F401

MBID, GROUP = "11111111-2222-3333-4444-555555555555", "66666666-7777-8888-9999-000000000000"
CAA, LRC = "https://coverartarchive.org", "https://lrclib.net/api"


def words(title="Tema 1", artist="Grupo 1", seconds=1, synced="[00:00.10] la la", plain="la la", **more):
    return {"id": 1, "name": title, "trackName": title, "artistName": artist, "albumName": "x", "duration": seconds,
            "instrumental": False, "plainLyrics": plain, "syncedLyrics": synced, **more}


# --- What is sent, and where ------------------------------------------------------------------------------

def test_only_names_are_sent(internet):
    online.lrclib("Título & más", "Grupo", "Álbum", 61.6)
    first, second = internet.asked
    assert parse_qs(urlsplit(first).query) == {"track_name": ["Título & más"], "artist_name": ["Grupo"], "album_name": ["Álbum"], "duration": ["62"]}
    assert parse_qs(urlsplit(second).query) == {"track_name": ["Título & más"], "artist_name": ["Grupo"]}


@pytest.mark.parametrize("url", [
    "http://archive.org/x", "https://192.0.2.1/x", "https://localhost/x", "https://archive.org.malo.example/x", "https://malarchive.org/x",
    "https://archive.org:8443/x", "https://a@archive.org/x", "file:///x", "//homeassistant.local/x", "",
])
def test_does_not_follow_a_redirection_to_another_place(internet, url):
    internet.answers[f"{CAA}/release/{MBID}/front"] = (307, {"Location": url}, b"")
    if url:
        with pytest.raises(identify.ServiceUnavailable):
            online.picture(f"release/{MBID}/front", 250)
        assert len(internet.asked) == 1
    else:  # to itself: gives up
        with pytest.raises(identify.ServiceUnavailable):
            online.picture(f"release/{MBID}/front", 250)
        assert len(internet.asked) == online.REDIRECTS + 1


def test_follows_to_where_the_pictures_are(internet):
    internet.answers[f"{CAA}/release/{MBID}/front-1200"] = (307, {"Location": "https://archive.org/download/a/b.jpg"}, b"")
    internet.answers["https://archive.org/download/a/b.jpg"] = (302, {"location": "https://ia800.us.archive.org/b.jpg"}, b"")
    internet.answers["https://ia800.us.archive.org/b.jpg"] = b"imagen"
    assert online.picture(f"release/{MBID}/front", 1200) == b"imagen"


@pytest.mark.parametrize("ref", ["", "x", f"release/{MBID}/../../x", f"release/{MBID}/front?x", f"artist/{MBID}/front", "release/x/front", f"release/{MBID}/1/2"])
def test_wrong_references(ref, internet):
    with pytest.raises(ValueError):
        online.picture(ref, 250)
    assert not internet.asked


def test_too_big_or_odd_answers(internet, monkeypatch):
    monkeypatch.setattr(online, "MAX_BYTES", 10)
    internet.answers = {f"{CAA}/release/{MBID}/front": b"x" * 11, f"{CAA}/release/{MBID}/": b"<html>", LRC: (500, {}, b"")}
    for call in (lambda: online.picture(f"release/{MBID}/front", 250), lambda: online.archive(MBID), lambda: online.lrclib("a", "b", "c", 1)):
        with pytest.raises(identify.ServiceUnavailable):
            call()


# --- Choosing ---------------------------------------------------------------------------------------------

def test_covers_with_the_front_first(internet):
    internet.answers[f"{CAA}/release/{MBID}/"] = {"images": [{"id": 5, "front": False}, {"id": "7", "front": True}, {"id": "../x"}, "x"]}
    assert online.archive(MBID, GROUP) == [{"ref": f"release/{MBID}/7", "front": True}, {"ref": f"release/{MBID}/5", "front": False}]
    internet.answers.clear()
    assert online.archive(MBID, GROUP) == [{"ref": f"release-group/{GROUP}/front", "front": True, "other_edition": True}]
    assert online.archive(MBID) == [] and online.archive(None) == []


@pytest.mark.parametrize("exact, others, wanted", [
    (words(), [], "[00:00.10] la la"), (words(synced=None), [], "la la"), (words(synced=None), [words(synced="[00:01.00] otra")], "[00:01.00] otra"),
    (None, [words(seconds=20), words(seconds=3, synced="[00:02.00] bien")], "[00:02.00] bien"), (None, [words(seconds=20)], None),
    (None, [words(title="Tema 11")], None), (None, [words(artist="Otros")], None), (None, [words(synced=" ", plain=None)], None), (None, [None, 3, {}], None),
])
def test_prefers_synced_and_the_same_recording(exact, others, wanted, internet):
    internet.answers = {f"{LRC}/search": others, **({f"{LRC}/get": exact} if exact else {})}
    found = online.lrclib("Tema 1", "Grupo 1", "Disco 1", 1.0)
    assert (found and found["text"]) == wanted


def test_instrumental_is_not_the_same_as_unknown(internet):
    internet.answers[f"{LRC}/get"] = words(synced=None, plain=None, instrumental=True)
    assert online.lrclib("Tema 1", "Grupo 1", "Disco 1", 1) == {"text": None, "synced": False, "instrumental": True}


# --- While importing --------------------------------------------------------------------------------------


def test_import_finds_cover_and_lyrics(bench, root, internet):
    album = {**mb_replay.album("clear"), "tagged": True}
    first = album["tracks"][0]["title"]
    internet.answers = {f"{CAA}/release/{album['mb_albumid']}/front-1200": samples.image("blue"),
                        f"{LRC}/get?track_name={first.split()[0]}": words()}
    ident = bench.upload_album(album)
    bench.run()
    assert bench.get(ident)["state"] == "done", bench.get(ident)
    found = names(root)
    assert sum(n.endswith("/cover.jpg") for n in found) == 1 and [n for n in found if n.endswith(".lrc")]
    song = next(n for n in found if n.endswith(".lrc")).replace(".lrc", ".flac")
    assert tags.read_fields(root / song)["lyrics"] == "[00:00.10] la la"
    assert all(u.startswith((CAA, LRC)) for u in internet.asked)


@pytest.mark.parametrize("down", [False, True])
def test_not_finding_them_does_not_stop_the_import(down, bench, root, internet):
    internet.down = down
    album = {**mb_replay.album("clear"), "tagged": True}
    ident = bench.upload_album(album)
    bench.run()
    assert bench.get(ident)["state"] == "done" and all(n.endswith(".flac") for n in names(root))
    if down:
        assert len(internet.asked) <= 4  # one for the cover, and three songs before giving up


def test_it_can_be_turned_off(bench, internet):
    bench.choose(find={"covers": False, "lyrics": False})
    ident = bench.upload_album({**mb_replay.album("clear"), "tagged": True})
    bench.run()
    assert bench.get(ident)["state"] == "done" and not internet.asked


def test_what_was_uploaded_is_not_replaced(bench, root, internet, tones):
    internet.answers = {f"{LRC}/get": words(synced="[00:00.10] otra"), CAA: samples.image("blue")}
    files = samples.album_files(samples.simple_album(1), tones)
    ident = bench.upload({**files, "01.lrc": b"mia", "cover.jpg": samples.image("red")})
    bench.run()
    bench.decide(ident, action="as_is")
    bench.run()
    lyrics = {n: (root / n).read_text() for n in names(root) if n.endswith(".lrc")}
    assert sorted(lyrics.values()) == ["[00:00.10] otra\n", "mia"]
    # It is written again, but it is still the same picture.
    pixel = subprocess.run(["ffmpeg", "-v", "error", "-i", root / "Grupo 1/Disco 1/cover.jpg", "-vf", "scale=1:1",
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    assert pixel[0] > 200 and pixel[2] < 60


def test_what_a_person_removes_is_not_searched_again(bench, root, internet):
    internet.answers = {f"{LRC}/get": words()}
    ident = bench.upload_album(samples.simple_album(1))
    bench.run()
    stored = [t["stored"] for t in bench.get(ident)["data"]["tracks"]]
    bench.decide(ident, action="correct", fields={}, each={stored[0]: {"lyrics": None}})
    bench.run()
    bench.decide(ident, action="as_is")
    bench.run()
    assert [n for n in names(root) if n.endswith(".lrc")] == ["Grupo 1/Disco 1/02 Tema 2.lrc"]


def test_songs_added_to_an_album_bring_their_lyrics(bench, root, internet, tones):
    files = samples.album_files(samples.simple_album(1, 3), tones)
    first = bench.upload({"01.flac": files["01.flac"]})
    bench.run()
    bench.decide(first, action="as_is")
    bench.run()
    internet.answers = {f"{LRC}/get": words()}
    before = (root / "Grupo 1/Disco 1/01 Tema 1.flac").read_bytes()
    rest = bench.upload({n: files[n] for n in ("02.flac", "03.flac")})
    bench.run()
    bench.decide(rest, action="complete", path="Grupo 1/Disco 1")
    bench.run()
    assert bench.get(rest)["state"] == "done", bench.get(rest)
    assert [n for n in names(root) if n.endswith(".lrc")] == ["Grupo 1/Disco 1/02 Tema 2.lrc", "Grupo 1/Disco 1/03 Tema 3.lrc"]
    assert (root / "Grupo 1/Disco 1/01 Tema 1.flac").read_bytes() == before


# --- From the web part ------------------------------------------------------------------------------------

@pytest.fixture
def known(bench, root, tones):
    """An album that was already in the library, with its identifier, but with mistakes."""
    album = mb_replay.album("ambiguous")
    wrong = {**album, "album": "Kind of Blu", "tagged": True,
             "tracks": [{**t, "title": "Mal" if n == 0 else t["title"]} for n, t in enumerate(album["tracks"])]}
    folder = root / "Miles Davis/Kind of Blu"
    folder.mkdir(parents=True)
    for name, data in samples.album_files(wrong, tones).items():
        (folder / name).write_bytes(data)
    bench.run()
    return album, index.albums(bench.data_dir)[0]["id"]


async def test_choose_a_cover(client, bench, root, internet, known):  # noqa: F811
    album, ident = known
    ref = f"release/{album['mb_albumid']}/7"
    internet.answers = {f"{CAA}/release/{album['mb_albumid']}/7-": samples.image("blue"),
                        f"{CAA}/release/{album['mb_albumid']}/": {"images": [{"id": 7, "front": True}]}}
    _, got = await ask(client, "GET", f"/api/covers?album={ident}")
    assert got == {"known": True, "down": [], "covers": [{"ref": ref, "front": True, "service": "Cover Art Archive"}]}
    r = await client.get(f"/api/covers/picture?ref={ref}", headers=WRITE)
    assert r.status == 200 and r.content_type == "image/jpeg"
    status, new = await ask(client, "POST", "/api/covers/take", json={"ref": ref})
    assert status == 200
    _, open_ = await ask(client, "GET", f"/api/editable?album={ident}")
    body = {"songs": [{k: s[k] for k in ("path", "version")} for s in open_["songs"]],
            "picture": {"scope": {"album": ident}, "folders": open_["picture"]["folders"], "image": new["id"]}}
    assert (await ask(client, "POST", "/api/edits", json=body))[0] == 200
    bench.run()
    assert [n for n in names(root) if n.endswith("cover.jpg")]
    internet.answers = {f"{CAA}/release/{album['mb_albumid']}/7-": b"<svg/>"}
    assert (await ask(client, "POST", "/api/covers/take", json={"ref": ref}))[0] == 400
    assert (await client.get(f"/api/covers/picture?ref={ref}", headers=WRITE)).status == 404
    internet.down = True
    assert (await ask(client, "GET", f"/api/covers?album={ident}"))[0] == 502


async def test_search_lyrics(client, bench, internet):  # noqa: F811
    bench.import_as_is(samples.simple_album(1))
    song = index.album(bench.data_dir, index.albums(bench.data_dir)[0]["id"])["songs"][0]
    assert (await ask(client, "GET", f"/api/lyrics?song={song['id']}"))[1] == {"text": None, "synced": False, "instrumental": False}
    internet.answers = {f"{LRC}/get": words()}
    assert (await ask(client, "GET", f"/api/lyrics?song={song['id']}"))[1]["synced"] is True
    waiting = bench.upload_album(samples.simple_album(2))
    bench.run()
    stored = bench.get(waiting)["data"]["tracks"][0]["stored"]
    assert (await ask(client, "GET", f"/api/lyrics?import={waiting}&file={stored}"))[1]["text"] == "[00:00.10] la la"
    assert (await ask(client, "GET", f"/api/lyrics?import={waiting}&file=../x"))[0] == 404
    assert (await ask(client, "GET", "/api/lyrics?song=99999"))[0] == 404


@pytest.mark.parametrize("path", ["/api/covers?album=1", f"/api/covers/picture?ref=release/{MBID}/front", "/api/lyrics?song=1", "/api/folders",
                                  "/api/folders/look?action=delete&path=x", "/api/trash", f"/api/lookups/{'0' * 32}"])
async def test_only_who_can_write_searches(path, client, internet):  # noqa: F811
    assert (await ask(client, "GET", path, USER))[0] == 403 and not internet.asked


# --- Identify again ---------------------------------------------------------------------------------------

async def look_up(client, bench, ident, **more):  # noqa: F811
    status, new = await ask(client, "POST", "/api/lookups", json={"album": ident, **more})
    assert status == 200, new
    assert (await ask(client, "GET", f"/api/lookups/{new['id']}"))[1]["state"] == "queued"
    bench.run()
    return new["id"], (await ask(client, "GET", f"/api/lookups/{new['id']}"))[1]


async def test_accept_field_by_field(client, bench, root, known):  # noqa: F811
    album, ident = known
    before = contents(root)
    look, got = await look_up(client, bench, ident, release=album["mb_albumid"])
    assert got["state"] == "done" and [c["release"] for c in got["candidates"]] == [album["mb_albumid"]]
    assert contents(root) == before  # looking does not change anything
    first, second = got["songs"][0]["path"], got["songs"][1]["path"]
    body = {"release": album["mb_albumid"], "link": False, "accept": {first: ["title"]}}
    status, new = await ask(client, "POST", f"/api/lookups/{look}/accept", json=body)
    assert status == 200, new
    bench.run()
    assert bench.store.get_edit(new["id"])["state"] == "done"
    fields = tags.read_fields(root / first)
    assert fields["title"] == album["tracks"][0]["title"] and fields["album"] == "Kind of Blu" and not fields["mb_trackid"]
    assert {k for k, v in contents(root).items() if before[k] != v} == {first}
    # What was seen is no longer what is there.
    _, again = await ask(client, "POST", f"/api/lookups/{look}/accept", json=body)
    bench.run()
    assert bench.store.get_edit(again["id"])["reason"] == "changed"
    assert undo(bench, new["id"])["state"] == "undone" and contents(root) == before

    accept = {s["path"]: ["title", "artist", "albumartist", "album", "year", "track", "disc", "comp"] for s in got["songs"]}
    look, _ = await look_up(client, bench, ident, release=album["mb_albumid"])
    _, new = await ask(client, "POST", f"/api/lookups/{look}/accept", json={"release": album["mb_albumid"], "link": True, "accept": accept})
    bench.run()
    assert bench.store.get_edit(new["id"])["state"] == "done", bench.store.get_edit(new["id"])
    fields = tags.read_fields(root / second)
    assert fields["album"] == "Kind of Blue" and fields["artists"] == ["Miles Davis"] and fields["mb_trackid"] and fields["mb_artistids"]
    assert index.albums(bench.data_dir)[0]["album"] == "Kind of Blue"
    assert undo(bench, new["id"])["state"] == "undone" and contents(root) == before


async def test_wrong_acceptances(client, bench, known):  # noqa: F811
    album, ident = known
    look, got = await look_up(client, bench, ident, release=album["mb_albumid"])
    path, good = got["songs"][0]["path"], {"release": album["mb_albumid"], "link": True, "accept": {}}
    for change, status in (({"release": MBID}, 404), ({"accept": {"otra": ["title"]}}, 400), ({"accept": {path: ["cover"]}}, 400),
                           ({"accept": {path: [1]}}, 400), ({"accept": {path: "title"}}, 400), ({"link": "x"}, 400), ({"link": False}, 400)):
        assert (await ask(client, "POST", f"/api/lookups/{look}/accept", json={**good, **change}))[0] == status, change
    assert (await ask(client, "POST", "/api/lookups", json={"album": 9999}))[0] == 404
    assert (await ask(client, "POST", "/api/lookups", json={"album": ident, "release": "x"}))[0] == 400
    assert bench.store.pending_edits() == 0


async def test_lookup_without_musicbrainz(client, bench, known, offline):  # noqa: F811
    _, got = await look_up(client, bench, known[1])
    assert got["state"] == "service_down" and got["candidates"] == []


# --- Folders from the web part ----------------------------------------------------------------------------

async def test_folders_and_trash(client, bench, root, monkeypatch):  # noqa: F811
    bench.import_as_is(samples.simple_album(1))
    _, got = await ask(client, "GET", "/api/folders?path=Grupo 1")
    assert got == {"path": "Grupo 1", "folders": ["Disco 1"], "files": [], "videos": []}
    _, seen = await ask(client, "GET", "/api/folders/look?action=move&path=Grupo 1/Disco 1&to=Grupo 1/Otro")
    assert (seen["files"], seen["albums"], seen["from"], seen["to"]) == (2, 1, "Grupo 1/Disco 1", "Grupo 1/Otro")
    move = {"action": "move", "path": "Grupo 1/Disco 1", "to": "Grupo 1/Otro", "version": seen["version"]}
    assert (await ask(client, "POST", "/api/folders", json={**move, "version": "x"}))[0] == 409
    assert (await ask(client, "POST", "/api/folders", json={**move, "to": "../x"}))[0] == 400
    monkeypatch.setattr("mlm.web.CONFIRM_FILES", 1)
    status, more = await ask(client, "POST", "/api/folders", json=move)
    assert status == 409 and more["confirm"] == 2
    status, new = await ask(client, "POST", "/api/folders", json={**move, "confirmed": 2})
    assert status == 200
    bench.run()
    _, done = await ask(client, "GET", f"/api/edits/{new['id']}")
    assert done["state"] == "done" and done["kind"] == "folder" and done["details"][0]["to"] == "Grupo 1/Otro" and done["until"]
    monkeypatch.setattr("mlm.web.MAX_EDIT", 1)
    assert (await ask(client, "GET", "/api/folders/look?action=delete&path=Grupo 1"))[0] == 400
    monkeypatch.undo()

    _, seen = await ask(client, "GET", "/api/folders/look?action=delete&path=Grupo 1/Otro")
    _, new = await ask(client, "POST", "/api/folders", json={"action": "delete", "path": "Grupo 1/Otro", "version": seen["version"]})
    bench.run()
    _, there = await ask(client, "GET", "/api/trash")
    assert there[0]["files"] == 2 and there[0]["user_name"] == "Ada"
    _, done = await ask(client, "GET", f"/api/edits/{new['id']}")
    assert done["trash"] and done["until"] is None
    for wrong, status in (({"entries": ["x"], "files": 2}, 409), ({"entries": [there[0]["entry"]], "files": 1}, 409), ({"entries": [], "files": 0}, 400), ({}, 400)):
        assert (await ask(client, "POST", "/api/trash/empty", json=wrong))[0] == status
    assert (await ask(client, "POST", "/api/trash/empty", json={"entries": [there[0]["entry"]], "files": 2}))[0] == 200
    bench.run()
    assert (await ask(client, "GET", "/api/trash"))[1] == [] and names(root) == []


async def test_replace_from_the_web(client, bench, root):  # noqa: F811
    bench.import_as_is(samples.simple_album(1))
    ident = bench.upload_album(samples.simple_album(1, 3))
    bench.run()
    body = {"action": "as_is", "version": bench.get(ident)["version"], "replace": "Grupo 1/Disco 1"}
    for wrong in ({"replace": 3}, {"keep_both": True}):
        assert (await ask(client, "POST", f"/api/imports/{ident}/decide", json={**body, **wrong}))[0] == 400
    assert (await ask(client, "POST", f"/api/imports/{ident}/decide", json={**body, "replace": "Otro"}))[0] == 409
    assert (await ask(client, "POST", f"/api/imports/{ident}/decide", json=body))[0] == 200
    bench.run()
    assert bench.get(ident)["state"] == "done" and len([n for n in names(root) if n.startswith("Grupo 1/Disco 1/")]) == 3


# --- Found in the audit of 0.1.0.dev4

def test_half_an_answer_is_not_good():
    import io
    with pytest.raises(online.ServiceUnavailable):
        online._body_of(io.BytesIO(b"x" * 50), 100, "80")
    assert online._body_of(io.BytesIO(b"x" * 80), 100, "80") == b"x" * 80


def test_an_answer_that_trickles_is_left(monkeypatch):
    monkeypatch.setattr(online, "WHOLE", -1)
    import io
    with pytest.raises(online.ServiceUnavailable):
        online._body_of(io.BytesIO(b"x"), 100, None)


def test_an_odd_address_of_a_picture_is_ignored():
    assert online._address("https://[x") is None
