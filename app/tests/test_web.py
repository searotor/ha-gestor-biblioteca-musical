"""Rule 9: only through Home Assistant, and the server decides who can do what."""

import json

import pytest
from aiohttp.test_utils import TestClient, TestServer

import samples
from conftest import make_zip, names
from mlm.guard import Library
from mlm.settings import MIB, Settings
from mlm.web import INGRESS_PROXY, create_app

ADMIN = {"X-Remote-User-Id": "u-admin", "X-Remote-User-Groups": "system-admin", "X-Remote-User-Name": "Ada"}
USER = {"X-Remote-User-Id": "u-normal", "X-Remote-User-Groups": "system-users"}
WRITE = {**ADMIN, "X-MLM-Request": "1"}
FAKE = "0" * 32
WRITES = [
    "/api/uploads", f"/api/uploads/{FAKE}/files", f"/api/uploads/{FAKE}/files/0", f"/api/uploads/{FAKE}/finish",
    f"/api/uploads/{FAKE}/cancel", f"/api/imports/{FAKE}/decide", f"/api/imports/{FAKE}/undo", "/api/index/refresh",
    "/api/images", "/api/edits", f"/api/edits/{FAKE}/undo", "/api/folders", "/api/trash/empty", "/api/covers/take",
    "/api/lookups", f"/api/lookups/{FAKE}/accept", "/api/people", "/api/in-use", "/api/brakes", "/api/services", "/api/services/key", "/api/services/check", "/api/services/accept",
    "/api/genres", "/api/genres/change", f"/api/genres/changes/{FAKE}/undo", f"/api/genres/changes/{FAKE}/cancel",
    "/api/conversions", f"/api/conversions/{FAKE}/undo", f"/api/conversions/{FAKE}/cancel", f"/api/conversions/{FAKE}/retire", "/api/videos/rename", "/api/copies", "/api/restores",
    "/api/queue/seen", "/api/queue/accept", "/api/problems/trash", "/api/repairs", f"/api/repairs/{FAKE}/accept", f"/api/repairs/{FAKE}/discard", "/api/replacements", f"/api/replacements/{FAKE}",
          *(f"/api/restores/{FAKE}/{what}" for what in ("compare", "start", "undo", "discard")),
]


@pytest.fixture
async def client(bench):
    settings = Settings(library_path=bench.root, max_upload=8 * MIB, max_files=5, reserved_space=0)
    app = create_app(bench.data_dir, settings, library=bench.library, trusted_proxy="127.0.0.1")
    async with TestClient(TestServer(app)) as c:
        yield c


async def ask(client, method, path, headers=WRITE, **kw):
    r = await client.request(method, path, headers=headers, **kw)
    return r.status, json.loads(await r.read() or b"null")


async def upload(client, files, headers=WRITE):
    _, new = await ask(client, "POST", "/api/uploads", headers)
    base = f"/api/uploads/{new['id']}"
    for name, content in files.items():
        status, entry = await ask(client, "POST", f"{base}/files", headers, json={"name": name, "size": len(content)})
        assert status == 200, entry
        if "skip" in entry:
            continue
        for at in range(0, len(content), MIB):
            part = content[at:at + MIB]
            status, _ = await ask(client, "POST", f"{base}/files/{entry['file']}?offset={at}", headers, data=part)
            assert status == 200
    return new["id"], await ask(client, "POST", f"{base}/finish", headers)


def test_default_proxy_is_the_supervisor():
    assert INGRESS_PROXY == "172.30.32.2"


async def test_connection_from_elsewhere_is_rejected(bench):
    app = create_app(bench.data_dir, Settings(library_path=bench.root), library=Library(bench.root))
    async with TestClient(TestServer(app)) as c:
        for path in ("/", "/api/status", "/static/app.js", "/nada"):
            r = await c.get(path, headers={**ADMIN, "X-Forwarded-For": INGRESS_PROXY})
            assert r.status == 403
        for path in WRITES:
            assert (await c.post(path, headers=WRITE)).status == 403


async def test_no_user_no_entry(client):
    for headers in ({}, {"X-Remote-User-Groups": "system-admin"}, {"X-Remote-User-Id": " "}):
        assert (await client.get("/api/status", headers=headers)).status == 401


@pytest.mark.parametrize("groups", [
    None, "", "system-users", "system-administrators", "xsystem-admin", "SYSTEM-ADMIN", "system-admin;x",
])
async def test_only_administrators_can_change_things(client, groups):
    headers = {"X-Remote-User-Id": "u", "X-MLM-Request": "1"}
    if groups is not None:
        headers["X-Remote-User-Groups"] = groups
    assert (await ask(client, "GET", "/api/status", headers))[1]["level"] == "viewer"
    for path in WRITES:
        assert (await client.post(path, headers=headers, json={})).status == 403
    for path in ("/api/albums", "/api/imports", "/api/history", "/"):
        assert (await client.get(path, headers=headers)).status == 200


def test_every_route_that_writes_is_in_the_list(bench):
    app = create_app(bench.data_dir, Settings(library_path=bench.root))
    routes = [r for r in app.router.routes() if r.method not in ("GET", "HEAD")]
    assert len(routes) == len(WRITES)


async def test_repeated_identity_headers_are_rejected(client):
    for name in ("X-Remote-User-Groups", "X-Remote-User-Id"):
        headers = [*ADMIN.items(), (name, "system-admin")]
        assert (await client.get("/api/status", headers=headers)).status == 400


async def test_requests_from_other_pages(client):
    assert (await client.post("/api/uploads", headers=ADMIN)).status == 403
    assert (await client.post("/api/uploads", headers={**WRITE, "Sec-Fetch-Site": "cross-site"})).status == 403


async def test_security_headers(client):
    r = await client.get("/", headers=USER)
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Content-Type-Options"] == "nosniff"


async def test_upload_and_import(client, bench, tones, root):
    files = samples.album_files(samples.simple_album(1), tones)
    ident, (status, _) = await upload(client, {"disco.zip": make_zip(files), ".DS_Store": b"x"})
    assert status == 200
    bench.run()
    status, item = await ask(client, "GET", f"/api/imports/{ident}")
    assert item["state"] == "waiting" and item["user_name"] == "Ada" and len(item["tracks"]) == 2
    decision = {"action": "as_is", "version": item["version"]}
    assert (await ask(client, "POST", f"/api/imports/{ident}/decide", json=decision))[0] == 200
    assert (await ask(client, "POST", f"/api/imports/{ident}/decide", json=decision))[0] == 409
    bench.run()
    assert len(names(root)) == 2
    _, found = await ask(client, "GET", "/api/albums?q=grupo")
    assert [a["album"] for a in found["albums"]] == ["Disco 1"]
    _, one = await ask(client, "GET", f"/api/albums/{found['albums'][0]['id']}")
    assert [s["title"] for s in one["songs"]] == ["Tema 1", "Tema 2"]
    _, log = await ask(client, "GET", "/api/history")
    assert log[0]["action"] == "imported" and log[0]["user_name"] == "Ada"


async def test_upload_limits(client, bench, tmp_path):
    _, new = await ask(client, "POST", "/api/uploads")
    base = f"/api/uploads/{new['id']}"
    async def add(name, size):
        return (await ask(client, "POST", f"{base}/files", json={"name": name, "size": size}))[0]
    assert await add("a.flac", 9 * MIB) == 413
    assert await add("a.flac", 5 * MIB) == 200 and await add("b.flac", 5 * MIB) == 413
    assert [await add(f"{n}.flac", 1) for n in range(5)] == [200] * 4 + [413]
    for bad in ({"name": "", "size": 1}, {"name": "a", "size": -1}, {"name": "a", "size": "1"}, {"name": 1, "size": 1}):
        assert (await ask(client, "POST", f"{base}/files", json=bad))[0] == 400
    assert (await ask(client, "POST", f"{base}/files/1?offset=0", data=b"xx"))[0] == 413
    assert (await ask(client, "POST", f"{base}/files/1?offset=5", data=b"x"))[1]["received"] == 0
    assert (await ask(client, "POST", f"{base}/finish"))[0] == 409


async def test_names_of_files_are_only_text(client, bench, tmp_path):
    before = {p for p in tmp_path.rglob("*") if "staging" not in p.parts}
    await upload(client, {"../../../fuera.flac": b"x", "/etc/fuera.flac": b"y"})
    assert {p for p in tmp_path.rglob("*") if "staging" not in p.parts} == before


async def test_complete_an_album(client, bench, tones, root):
    album = samples.simple_album(1, 3)
    parts = [{**album, "tracks": [t]} for t in album["tracks"]]
    a, b = [(await upload(client, samples.album_files(p, tones)))[0] for p in parts[:2]]
    bench.run()

    async def show(ident):
        return (await ask(client, "GET", f"/api/imports/{ident}"))[1]

    async def decide(item, **body):
        return (await ask(client, "POST", f"/api/imports/{item['id']}/decide", json={"version": item["version"], **body}))[0]
    item = await show(b)
    assert [p["id"] for p in item["parts"]] == [a]
    assert await decide(item, action="join", into=a) == 200
    bench.run()
    assert (await show(b))["joined"] == a
    item = await show(a)
    assert item["parts"] == [] and await decide(item, action="as_is") == 200
    bench.run()
    c, _ = await upload(client, samples.album_files(parts[2], tones))
    bench.run()
    item = await show(c)
    assert await decide(item, action="complete", path="../fuera") == 409
    assert await decide(item, action="complete", path=item["duplicates"][0]["path"]) == 200
    bench.run()
    assert (await show(c))["state"] == "done" and len(names(root)) == 3


async def test_uploads_belong_to_who_starts_them(client):
    _, new = await ask(client, "POST", "/api/uploads")
    other = {**WRITE, "X-Remote-User-Id": "u-otro"}
    assert (await ask(client, "POST", f"/api/uploads/{new['id']}/cancel", other))[0] == 404


async def test_no_space(bench):
    settings = Settings(library_path=bench.root, reserved_space=2 ** 60)
    app = create_app(bench.data_dir, settings, library=bench.library, trusted_proxy="127.0.0.1")
    async with TestClient(TestServer(app)) as c:
        _, new = await ask(c, "POST", "/api/uploads")
        assert (await ask(c, "POST", f"/api/uploads/{new['id']}/files", json={"name": "a", "size": 1}))[0] == 507


@pytest.mark.parametrize("body", [
    {}, {"action": "as_is"}, {"action": "borrar", "version": 1}, {"action": "candidate", "version": 1},
    {"action": "search", "version": 1, "release": "https://otra.example/x"}, [], "x",
    {"action": "as_is", "version": 1, "keep_both": "sí"}, {"action": "complete", "version": 1},
    {"action": "complete", "version": 1, "path": ["x"]}, {"action": "join", "version": 1},
    {"action": "complete", "version": 1, "path": "x", "skip": 1},
])
async def test_bad_decisions(client, body):
    assert (await ask(client, "POST", f"/api/imports/{FAKE}/decide", json=body))[0] == 400


async def test_search_ignores_accents_and_capitals(client, bench, sample):
    sample("flac", "a/1", album="Canción Última", albumartist="Björk", artist="Björk", title="Ñandú")
    bench.run()
    for query, albums, songs in (("bjork ultima", 1, 0), ("NANDU", 0, 1), ("nada", 0, 0), ("%", 0, 0), ("' OR 1=1", 0, 0)):
        _, found = await ask(client, "GET", "/api/albums", params={"q": query})
        assert (len(found["albums"]), len(found["songs"])) == (albums, songs), query
    ident = (await ask(client, "GET", "/api/albums"))[1]["albums"][0]["id"]
    r = await client.get(f"/api/albums/{ident}/cover", headers=USER)
    assert r.status == 200 and r.content_type == "image/jpeg"


async def test_restart_forgets_half_uploads(bench, client):
    _, new = await ask(client, "POST", "/api/uploads")
    create_app(bench.data_dir, Settings(library_path=bench.root))
    assert bench.get(new["id"])["state"] == "discarded"
    bench.run()
    assert not bench.store.staging(new["id"]).exists()
