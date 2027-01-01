"""Editing through the web part: what it accepts, and who can ask."""

import pytest

import samples
from conftest import names
from mlm import images, index, web
from mlm.tags import UnsupportedFile
from test_web import USER, WRITE, ask, client  # noqa: F401

EXIF = b"\xff\xe1\x00\x14Exif\x00\x00LUGARSECRETO"


async def opened(client, bench, n=1, tracks=2):
    bench.import_as_is(samples.simple_album(n, tracks))
    ident = index.albums(bench.data_dir)[0]["id"]
    status, got = await ask(client, "GET", f"/api/editable?album={ident}")
    assert status == 200
    return ident, got


def listed(got):
    return [{"path": s["path"], "version": s["version"]} for s in got["songs"]]


async def test_edit_an_album_and_undo_it(client, bench):
    ident, got = await opened(client, bench)
    assert got["songs"][0]["fields"]["title"] == "Tema 1" and got["picture"]["kind"] == "cover"
    body = {"songs": listed(got), "fields": {"year": 1999}, "each": {got["songs"][0]["path"]: {"title": "Nuevo"}}}
    status, new = await ask(client, "POST", "/api/edits", json=body)
    assert status == 200
    assert (await ask(client, "GET", f"/api/edits/{new['id']}"))[1]["state"] == "queued"
    bench.run()
    _, done = await ask(client, "GET", f"/api/edits/{new['id']}", USER)
    assert done["state"] == "done" and done["user_name"] == "Ada" and done["title"] == "Grupo 1 - Disco 1"
    assert done["details"][0]["fields"] == {"year": [None, 1999], "title": ["Tema 1", "Nuevo"]} and done["until"]
    _, status_now = await ask(client, "GET", "/api/status")
    assert status_now["undo"]["size"] > 0 and status_now["edited"] > 0
    _, history = await ask(client, "GET", "/api/history")
    assert history[0]["ref"] == f"cambio/{new['id']}"
    assert (await ask(client, "POST", f"/api/edits/{new['id']}/undo"))[0] == 200
    assert (await ask(client, "POST", f"/api/edits/{new['id']}/undo"))[0] == 409
    bench.run()
    assert index.album(bench.data_dir, ident)["songs"][0]["title"] == "Tema 1"


async def test_only_who_can_write_opens_the_editor(client, bench):
    ident, _ = await opened(client, bench)
    assert (await ask(client, "GET", f"/api/editable?album={ident}", USER))[0] == 403


@pytest.mark.parametrize("change", [
    {"songs": "x"}, {"songs": [{"path": 1, "version": "x"}]}, {"songs": []}, {"fields": []}, {"fields": {"cover": "x"}},
    {"fields": {"mb_albumid": "x"}}, {"fields": {"year": "x"}}, {"each": {"otra.flac": {"title": "x"}}}, {"each": {"x": 1}},
    {"picture": "x"}, {"picture": {"scope": {"album": "1"}, "folders": {}}}, {"picture": {"scope": {}, "folders": {}}},
    {"picture": {"scope": {"album": 1}, "folders": {}, "image": "../../x"}},
])
async def test_wrong_requests(client, bench, change):
    _, got = await opened(client, bench)
    assert (await ask(client, "POST", "/api/edits", json={"songs": listed(got), "fields": {"title": "x"}, **change}))[0] == 400
    assert bench.store.pending_edits() == 0


@pytest.mark.parametrize("path", ["../x.flac", "/etc/passwd", "Grupo 1/Disco 1/no está.flac"])
async def test_only_songs_of_the_library(client, bench, path):
    await opened(client, bench)
    body = {"songs": [{"path": path, "version": "x"}], "fields": {"title": "x"}}
    assert (await ask(client, "POST", "/api/edits", json=body))[0] == 409


async def test_many_files_need_confirmation(client, bench, monkeypatch):
    _, got = await opened(client, bench, tracks=3)
    body = {"songs": listed(got), "fields": {"year": 1999}}
    monkeypatch.setattr(web, "CONFIRM_FILES", 2)
    status, answer = await ask(client, "POST", "/api/edits", json=body)
    assert (status, answer["confirm"]) == (409, 3)
    assert (await ask(client, "POST", "/api/edits", json={**body, "confirmed": 2}))[0] == 409
    assert (await ask(client, "POST", "/api/edits", json={**body, "confirmed": 3}))[0] == 200
    many = [{"path": f"{n}.flac", "version": "x"} for n in range(web.MAX_EDIT + 21)]
    assert (await ask(client, "POST", "/api/edits", json={**body, "songs": many, "confirmed": len(many)}))[0] == 400
    monkeypatch.setattr(web, "MAX_EDIT", 2)
    assert (await ask(client, "GET", "/api/editable?artist=Grupo%201"))[0] == 400


async def test_without_library_nothing_is_accepted(client, bench):
    _, got = await opened(client, bench)
    bench.store.set_meta("library", {"ok": False, "readable": True, "error": "x"})
    assert (await ask(client, "POST", "/api/edits", json={"songs": listed(got), "fields": {"year": 1999}}))[0] == 503


@pytest.mark.parametrize("codec", ["mjpeg", "png", "libwebp"])
async def test_cover_from_a_picture(client, bench, root, codec):
    ident, got = await opened(client, bench)
    if codec == "libwebp":
        data = samples._ffmpeg("-f", "lavfi", "-i", "color=blue:size=64x64", "-frames:v", "1", "-f", "webp", "-c:v", codec, "-")
    else:
        data = samples.image("blue", codec)
    status, image = await ask(client, "POST", "/api/images", data=data)
    assert status == 200, image
    picture = {"scope": {"album": ident}, "folders": got["picture"]["folders"], "image": image["id"]}
    assert (await ask(client, "POST", "/api/edits", json={"songs": listed(got)[:1], "picture": picture}))[0] == 409
    assert (await ask(client, "POST", "/api/edits", json={"songs": listed(got), "picture": picture}))[0] == 200
    bench.run()
    assert (root / "Grupo 1/Disco 1/cover.jpg").read_bytes()[:3] == b"\xff\xd8\xff"
    r = await client.get(f"/api/albums/{ident}/cover", headers=USER)
    assert r.status == 200 and r.content_type == "image/jpeg"


async def test_artist_picture(client, bench, root):
    await opened(client, bench)
    assert (await client.get("/api/artist-image?artist=Grupo%201", headers=USER)).status == 404
    _, got = await ask(client, "GET", "/api/editable?artist=Grupo%201")
    _, image = await ask(client, "POST", "/api/images", data=samples.image())
    picture = {"scope": {"artist": "Grupo 1"}, "folders": got["picture"]["folders"], "image": image["id"]}
    assert (await ask(client, "POST", "/api/edits", json={"picture": picture}))[0] == 200
    bench.run()
    assert "Grupo 1/artist.jpg" in names(root)
    assert (await client.get("/api/artist-image?artist=Grupo%201", headers=USER)).status == 200


@pytest.mark.parametrize("data", [
    b"", b"<svg onload=alert(1)>", b"GIF89a" + b"0" * 50, b"\xff\xd8\xff" + b"basura" * 100, b"\x89PNG\r\n\x1a\n" + b"x" * 99,
])
async def test_what_is_not_a_picture_is_rejected(client, bench, data):
    assert (await ask(client, "POST", "/api/images", data=data))[0] == 400
    assert list((bench.data_dir / "images").iterdir()) == []


async def test_too_big_a_picture(client, bench, monkeypatch):
    monkeypatch.setattr(images, "MAX_BYTES", 1000)
    assert (await ask(client, "POST", "/api/images", data=b"\xff\xd8\xff" + b"0" * 2000))[0] == 413
    assert list((bench.data_dir / "images").iterdir()) == []


def test_pictures_lose_what_they_hide_and_are_made_smaller(tmp_path):
    big = samples._ffmpeg("-f", "lavfi", "-i", "color=red:size=3000x1500", "-frames:v", "1", "-f", "image2pipe", "-c:v", "mjpeg", "-")
    (tmp_path / "a").write_bytes(big[:2] + EXIF + big[2:])
    images.convert(tmp_path / "a", tmp_path / "b", tmp_path / "c")
    assert b"SECRETO" in (tmp_path / "a").read_bytes()
    assert b"SECRETO" not in (tmp_path / "b").read_bytes()
    probe = samples.subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                                    tmp_path / "b"], capture_output=True, text=True).stdout
    assert probe.strip() == "1600,800"
    (tmp_path / "x").write_bytes(b"#EXTM3U\nfile:///etc/passwd")
    with pytest.raises(UnsupportedFile):
        images.convert(tmp_path / "x", tmp_path / "y", tmp_path / "z")


async def test_folder_shared_by_two_albums_keeps_its_picture(client, bench, root, tones):
    """The cover goes inside the songs, because in the folder it would be of both."""
    bench.import_as_is(samples.simple_album(1))
    [album] = index.albums(bench.data_dir)
    index.remove(bench.library, bench.data_dir, ["Grupo 1/Disco 1/02 Tema 2.flac"])
    index.add_album(bench.library, bench.data_dir, ["Grupo 1/Disco 1/02 Tema 2.flac"])
    _, got = await ask(client, "GET", f"/api/editable?album={album['id']}")
    assert got["picture"]["folders"] == {}
    _, image = await ask(client, "POST", "/api/images", data=samples.image())
    picture = {"scope": {"album": album["id"]}, "folders": {}, "image": image["id"]}
    assert (await ask(client, "POST", "/api/edits", json={"songs": listed(got), "picture": picture}))[0] == 200
    bench.run()
    assert not [n for n in names(root) if n.endswith(".jpg")]
    from mlm import tags
    assert tags.read_fields(root / got["songs"][0]["path"])["cover"]


async def test_correct_a_waiting_album(client, bench):
    ident = bench.upload_album(samples.simple_album(1))
    bench.run()
    item = bench.get(ident)
    body = {"action": "correct", "version": item["version"], "fields": {"year": 1999}}
    for wrong in ({"fields": {"comments": "x"}}, {"cover": {"image": "../x"}}, {"cover": "x"}, {"each": {"0000.flac": {"year": "x"}}}):
        assert (await ask(client, "POST", f"/api/imports/{ident}/decide", json={**body, **wrong}))[0] == 400
    assert set((await ask(client, "GET", f"/api/imports/{ident}/lyrics", USER))[1].values()) == {None}
    assert (await client.get(f"/api/imports/{ident}/cover", headers=USER)).status == 404
    assert (await ask(client, "POST", f"/api/imports/{ident}/decide", json=body))[0] == 200


async def test_missing_filter(client, bench):
    await opened(client, bench)
    assert len((await ask(client, "GET", "/api/albums?missing=caratula", USER))[1]["albums"]) == 1
    assert (await ask(client, "GET", "/api/albums?missing=x", USER))[0] == 400
    bench.store.set_meta("index", {"at": 1})
    assert (await ask(client, "GET", "/api/albums?missing=caratula", USER))[0] == 503
