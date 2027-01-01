"""Rule 9: a link to listen in the application of Music Assistant. It gives access to nothing and says nothing about the house."""

import asyncio
import json
import logging
import re
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestClient, TestServer

import samples
from conftest import tree_state
from mlm import index, music_assistant, share
from mlm.music_assistant import MusicAssistant
from mlm.settings import Settings
from mlm.web import MA, create_app
from test_people import who
from test_web import ADMIN, WRITE, ask

BENCH = []
TOKEN = "clave-reconocible-de-ma"
READS = {"music/albums/library_items", "music/albums/album_tracks"}
PREFIX = "carpeta-reconocible/"


def safe(text):
    return re.sub(r"[^\w]", "", text).casefold()


class Fake:
    """Music Assistant 2.11.3 as it answered."""

    def __init__(self):
        self.albums, self.asked = [], []
        self.status = 200
        self.slow = 0
        self.raw = None

    def add(self, number, name, artist, tracks, version="", uri=None):
        """`tracks`: (number, title, paths). A path may say its source: (source, path)."""
        listed = []
        for ident, title, paths in tracks:
            maps = [p if isinstance(p, tuple) else ("filesystem_smb", PREFIX + p) for p in paths]
            listed.append({"uri": ident if isinstance(ident, str) else f"library://track/{ident}", "name": title,
                           "provider_mappings": [{"provider_domain": d, "provider_instance": f"{d}--1", "item_id": p} for d, p in maps]})
        self.albums.append({"item_id": str(number), "uri": uri or f"library://album/{number}", "name": name, "version": version,
                            "artists": [{"name": artist}], "tracks": listed})

    async def answer(self, request):
        body = await request.json()
        command, args = body["command"], body["args"]
        self.asked.append((command, args))
        if self.slow:
            await asyncio.sleep(self.slow)
        if self.status != 200 or request.headers["Authorization"] != f"Bearer {TOKEN}":
            return web.json_response({"error": TOKEN}, status=self.status if self.status != 200 else 401)
        if self.raw is not None:
            return web.json_response(self.raw)
        if command == "music/albums/library_items":
            artist, dash, title = args["search"].rpartition(" - ")
            return web.json_response([{k: v for k, v in a.items() if k != "tracks"} for a in self.albums if safe(title) in safe(a["name"])
                                      and (not dash or safe(artist) in safe(a["artists"][0]["name"]))])
        assert args["provider_instance_id_or_domain"] == "library" and args["in_library_only"] is True
        return web.json_response(next(a["tracks"] for a in self.albums if a["item_id"] == args["item_id"]))


def put(root, tones, folder, artist, title, names, kind="flac"):
    (root / folder).mkdir(parents=True, exist_ok=True)
    album = {"album": title, "albumartist": artist, "tracks": [{"title": t, "track": n} for n, t in enumerate(names, 1)]}
    for name, content in samples.album_files(album, tones, kind).items():
        (root / folder / name).write_bytes(content)
    return [f"{folder}/{p.name}" for p in sorted((root / folder).iterdir())]


@pytest.fixture
async def fake():
    return Fake()


@pytest.fixture
async def library(bench, root, tones, fake):
    """One album with two songs of the same name, and the same title by somebody else."""
    a = put(root, tones, "Grupo A/Uno", "Grupo A", "Uno", ["Intro", "Tema", "Tema"])
    b = put(root, tones, "Grupo B/Uno", "Grupo B", "Uno", ["Intro"])
    bench.run()
    BENCH[:] = [bench]
    fake.add(6, "Uno", "Grupo A", [(8, "Intro", [a[0]]), (10, "Tema", [a[1]]), (11, "Tema", [a[2]])])
    fake.add(7, "Uno", "Grupo B", [(12, "Intro", [b[0]])])
    return bench


@pytest.fixture
async def client(library, fake):
    server = web.Application()
    server.add_routes([web.post("/api", fake.answer)])
    async with TestServer(server) as other, ClientSession() as session:
        url = str(other.make_url("/")).rstrip("/")
        settings = Settings(library_path=library.root, reserved_space=0, ma_url=url, ma_token=TOKEN)
        app = create_app(library.data_dir, settings, library=library.library, trusted_proxy="127.0.0.1")
        app[MA]["one"] = one = MusicAssistant(library.store, url, TOKEN)
        one.session = session
        async with TestClient(TestServer(app)) as c:
            c.url = url
            yield c


def album_id(bench, artist="Grupo A", title=None):
    return next(a["id"] for a in index.albums(bench.data_dir) if a["albumartist"] == artist and title in (None, a["album"]))


def song_ids(bench, artist="Grupo A", title=None):
    return [s["id"] for s in index.album(bench.data_dir, album_id(bench, artist, title))["songs"]]


def mark_of(what, ident):
    """What the page had when it was opened."""
    for a in index.albums(BENCH[0].data_dir):
        found = index.album(BENCH[0].data_dir, a["id"])
        for one in [found] if what == "albums" else found["songs"]:
            if one["id"] == ident:
                return one["mark"]
    return "0" * 16


async def get(client, what, ident, headers=ADMIN, mark=None):
    return await ask(client, "GET", f"/api/{what}/{ident}/share?mark={mark or mark_of(what, ident)}", headers)


# --- What the link says

async def test_the_link_is_the_one_of_the_application_and_nothing_else(client, library):
    status, got = await get(client, "albums", album_id(library))
    assert (status, got) == (200, {"url": "https://www.music-assistant.io/app/play?uri=library%3A%2F%2Falbum%2F6&player=local", "missing": 0})
    assert parse_qs(urlsplit(got["url"]).query, strict_parsing=True) == {"uri": ["library://album/6"], "player": ["local"]}
    for ident, number in zip(song_ids(library), (8, 10, 11)):  # two of them have the same title
        assert await get(client, "songs", ident) == (200, {"url": f"https://www.music-assistant.io/app/play?uri=library%3A%2F%2Ftrack%2F{number}&player=local", "missing": 0})
    assert (await get(client, "albums", album_id(library, "Grupo B")))[1]["url"].count("album%2F7&") == 1


@pytest.mark.parametrize("uri", ["spotify://album/6", "library://track/6", "library://album/6&x=1", "library://album/6?x", "library://album/6\n", "library://album/seis",
                                 "library://album/", "library://album/0", "library://album/-6", "library://album/٦", "library://album/1234567890", " library://album/6", None, 6, ["library://album/6"]])
async def test_an_address_that_is_not_what_was_asked_gives_no_link(client, library, fake, uri):
    fake.albums[0]["uri"] = uri
    status, got = await get(client, "albums", album_id(library))
    assert status != 200 and "url" not in got
    assert share.number_of(uri, "album") is None


async def test_neither_does_a_song_with_a_strange_address(client, library, fake):
    fake.albums[0]["tracks"][0]["uri"] = "library://track/8&player=otro"
    status, got = await get(client, "songs", song_ids(library)[0])
    assert status != 200 and "url" not in got


@pytest.mark.parametrize("raw", [{}, "x", [1], [{"uri": "library://album/6"}], [None], [{"uri": "library://album/6", "name": "Uno", "artists": [], "x": 1}], {"error_code": 5, "details": TOKEN}, [{"uri": "library://album/6", "name": 3, "artists": 4}]])
async def test_answers_without_the_right_shape(client, library, fake, raw):
    fake.raw = raw
    status, got = await get(client, "albums", album_id(library))
    assert status in (404, 502) and "url" not in got and TOKEN not in json.dumps(got)


async def test_nothing_of_the_house_is_told(client, library, fake, caplog):
    caplog.set_level(logging.DEBUG)
    said = []
    for change in ({}, {"status": 401}, {"status": 500}, {"status": 200, "raw": "x"}, {"raw": None}):
        for k, v in change.items():
            setattr(fake, k, v)
        said += [await get(client, "albums", album_id(library)), await get(client, "songs", song_ids(library)[0])]
    said += [await ask(client, "GET", "/api/status"), await ask(client, "GET", "/api/history")]
    assert {200, 502} <= {s for s, _ in said}
    text = json.dumps(said, ensure_ascii=False) + "\n".join(r.getMessage() + str(r.exc_info) for r in caplog.records if r.name.startswith("mlm"))
    for secret in (TOKEN, PREFIX.strip("/"), client.url.split("//")[1]):
        assert secret not in text
    assert TOKEN not in repr(client.server.app)


async def test_only_two_reading_orders(client, library, fake, root):
    before = tree_state(root)
    await get(client, "albums", album_id(library))
    for ident in song_ids(library):
        await get(client, "songs", ident)
    assert {c for c, _ in fake.asked} == READS and tree_state(root) == before


# --- Which one it is

@pytest.fixture
def other_album(library, root, tones):
    def make(*args, **kw):
        paths = put(root, tones, *args, **kw)
        library.store.set_meta("refresh", True)
        library.run()
        return paths
    return make


async def test_two_editions_that_it_keeps_apart(client, library, fake, other_album):
    p = other_album("Grupo A/Uno (2)", "Grupo A", "Uno", ["Intro", "Otra"])
    fake.add(9, "Uno", "Grupo A", [(20, "Intro", [p[0]]), (21, "Otra", [p[1]])])
    both = [a["id"] for a in index.albums(library.data_dir) if a["albumartist"] == "Grupo A"]
    got = {index.album(library.data_dir, i)["path"]: (await get(client, "albums", i))[1].get("url", "") for i in both}
    assert "album%2F6&" in got["Grupo A/Uno"] and "album%2F9&" in got["Grupo A/Uno (2)"]


async def test_two_editions_that_it_has_put_together(client, library, fake, other_album):
    """It does so with the same title, artist and year. Its link would play a mixture."""
    p = other_album("Grupo A/Uno (2)", "Grupo A", "Uno", ["Intro", "Otra"])
    fake.albums[0]["tracks"][0]["provider_mappings"].append({"provider_domain": "filesystem_smb", "provider_instance": "filesystem_smb--1", "item_id": PREFIX + p[0]})
    status, got = await get(client, "albums", album_id(library))
    assert status == 409 and "otra edición" in got["error"]
    ours = {s["path"]: s["id"] for a in index.albums(library.data_dir) for s in index.album(library.data_dir, a["id"])["songs"]}
    assert (await get(client, "songs", ours["Grupo A/Uno/01.flac"]))[0] == 409
    assert (await get(client, "songs", ours["Grupo A/Uno/02.flac"]))[0] == 200  # that one is only ours


async def test_the_album_is_twice(client, library, fake):
    fake.add(9, "Uno", "Grupo A", [(20, "Intro", ["Grupo A/Uno/01.flac"])])
    status, got = await get(client, "albums", album_id(library))
    assert (status, got["error"]) == (409, "No se puede saber cuál es en Music Assistant")
    assert (await get(client, "songs", song_ids(library)[0]))[0] == 409


@pytest.mark.parametrize("paths,ok", [(["Grupo A/Uno/01.flac", ("spotify", "x")], True), (["Grupo A/Uno/01.flac", ("filesystem_smb", "copias/Grupo A/Uno/01.flac")], False),
                                      (["Grupo A/Uno/01.flac", "Nadie/Sabe/01.flac"], False), ([("spotify", PREFIX + "Grupo A/Uno/01.flac")], False)])
async def test_only_the_files_of_the_library_count(client, library, fake, paths, ok):
    fake.albums.clear()
    fake.add(6, "Uno", "Grupo A", [(8, "Intro", paths)])
    assert ((await get(client, "albums", album_id(library)))[0] == 200) == ok


async def test_a_folder_inside_another_with_the_same_names(client, library, fake, other_album):
    [p] = other_album("Varios/Grupo B/Uno", "Grupo B", "Uno", ["Intro"])
    fake.albums[1]["tracks"][0]["provider_mappings"][0]["item_id"] = PREFIX + p  # it only has this one
    ours = {index.album(library.data_dir, a["id"])["path"]: a["id"] for a in index.albums(library.data_dir)}
    if len({ours.get("Grupo B/Uno"), ours.get("Varios/Grupo B/Uno")}) == 2:
        assert (await get(client, "albums", ours["Grupo B/Uno"]))[0] == 404
        assert (await get(client, "albums", ours["Varios/Grupo B/Uno"]))[0] == 200


async def test_the_same_song_in_two_formats(client, library, fake, other_album):
    """After a conversion both files are there, and it shows them as one song."""
    paths = other_album("Grupo A/Uno", "Grupo A", "Uno", ["Intro", "Tema", "Tema"], kind="m4a")
    for track in fake.albums[0]["tracks"]:
        maps = track["provider_mappings"]
        maps.append({**maps[0], "item_id": maps[0]["item_id"].replace(".flac", ".m4a")})
    assert len(paths) == 6
    assert (await get(client, "albums", album_id(library)))[0] == 200
    assert {(await get(client, "songs", i))[1]["url"].split("track%2F")[1] for i in song_ids(library)} == {f"{n}&player=local" for n in (8, 10, 11)}
    fake.albums[0]["tracks"][0]["provider_mappings"].append({**fake.albums[0]["tracks"][1]["provider_mappings"][0]})  # two that are not the same
    assert (await get(client, "songs", song_ids(library)[0]))[0] == 409


@pytest.mark.parametrize("title,name,version", [("Vida - Segunda parte", "Vida - Segunda parte", ""), ("Mar (Deluxe Edition)", "Mar", "Deluxe Edition"),
                                                ("(Antes) Mar [Remastered]", "(Antes) Mar", "Remastered"), ("¡Ñandú & Çía!: 100%", "¡Ñandú & Çía!: 100%", ""), ("(1999)", "(1999)", ""),
                                                ("Mar - En directo (1999)", "Mar", "En directo 1999")])
async def test_titles_that_it_writes_in_another_way(client, library, fake, other_album, title, name, version):
    [p] = other_album("Grupo C/X", "Grupo C", title, ["Intro"])
    fake.add(30, name, "Grupo C", [(31, "Intro", [p])], version)
    assert "album%2F30&" in (await get(client, "albums", album_id(library, "Grupo C")))[1].get("url", "")


async def test_a_common_title_does_not_hide_ours(client, library, fake):
    ours = fake.albums.pop(0)
    for n in range(100, 160):
        fake.add(n, "Uno más", f"Otro {n}", [(n, "Intro", [f"Otro/{n}.flac"])])
    fake.albums.append(ours)
    assert (await get(client, "albums", album_id(library)))[0] == 200
    assert sum(c == "music/albums/album_tracks" for c, _ in fake.asked) <= share.MAX_LOOKED


async def test_what_it_does_not_have_yet(client, library, fake):
    fake.albums[0]["tracks"].pop(1)
    status, got = await get(client, "songs", song_ids(library)[1])
    assert (status, got["error"]) == (404, "Music Assistant todavía no tiene esta canción. Prueba dentro de unos minutos")
    fake.albums.clear()
    status, got = await get(client, "albums", album_id(library))
    assert (status, got["error"]) == (404, "Music Assistant todavía no tiene este álbum. Prueba dentro de unos minutos")
    assert (await get(client, "albums", 999999))[0] == (await get(client, "songs", 999999))[0] == 404


async def test_the_covers_are_refreshed_with_those_titles_too(library, fake, client):
    """What is told after a change looks for the album in the same way."""
    one, seen = client.server.app[MA]["one"], []
    fake.add(40, "Mar", "Grupo C", [], "Deluxe Edition")
    fake.add(41, "Vida - Segunda parte", "Grupo C", [])
    real = one.ask

    async def answer(command, **args):
        if command in READS:
            return await real(command, **args)
        if command == "metadata/update_metadata":
            seen.append(args["item"])
        return {"config/providers": [{"domain": "filesystem_smb", "instance_id": "f"}], "tasks/get": {"status": "success"}}.get(command, [])
    one.ask = answer
    await one.tell([("Grupo C", "Mar (Deluxe Edition)"), ("Grupo C", "Vida - Segunda parte"), ("Otro", "Mar (Deluxe Edition)")], [])
    assert seen == ["library://album/40", "library://album/41"]


# --- Who, and how much

async def test_whoever_can_look_can_copy(client, library, fake):
    ident = album_id(library)
    assert (await get(client, "albums", ident, who("mira")))[0] == 200
    assert (await ask(client, "GET", f"/api/albums/{ident}/share", {}))[0] == 401
    assert (await client.post(f"/api/albums/{ident}/notify", headers=WRITE, json={"person": "persona_1"})).status in (404, 405)  # what 0.1.0.dev9 had


async def test_without_a_key_of_music_assistant(library, fake):
    app = create_app(library.data_dir, Settings(library_path=library.root), library=library.library, trusted_proxy="127.0.0.1")
    async with TestClient(TestServer(app)) as c:
        assert (await get(c, "albums", album_id(library)))[0] == 404


async def test_music_assistant_slow_or_off(client, library, fake, monkeypatch):
    monkeypatch.setattr(share, "TIME", 0.3)
    fake.slow = 5
    start = time.monotonic()
    status, got = await get(client, "albums", album_id(library))
    assert (status, got["error"]) == (502, "Music Assistant no responde") and time.monotonic() - start < 3
    assert (await ask(client, "GET", "/api/albums"))[0] == 200
    fake.slow, fake.status = 0, 401
    assert "no acepta la clave" in (await get(client, "albums", album_id(library)))[1]["error"]
    client.server.app[MA].clear()
    assert (await get(client, "albums", album_id(library)))[0] == 502


async def test_one_at_a_time_for_each_person(client, library, fake):
    fake.slow = 0.4
    ident = album_id(library)
    got = await asyncio.gather(get(client, "albums", ident, who("mira")), get(client, "albums", ident, who("mira")), get(client, "albums", ident, who("otra")))
    assert sorted(s for s, _ in got) == [200, 200, 429] and got[2][0] == 200
    assert (await get(client, "albums", ident, who("mira")))[0] == 200


async def test_the_real_start_leaves_it_ready(library, fake):
    """The same connection that tells what changes is the one used here."""
    server = web.Application()
    server.add_routes([web.post("/api", fake.answer)])
    async with TestServer(server) as other:
        settings = Settings(library_path=library.root, ma_url=str(other.make_url("/")), ma_token=TOKEN)
        app = create_app(library.data_dir, settings, library=library.library, trusted_proxy="127.0.0.1")
        app.cleanup_ctx.append(music_assistant.keep_telling)
        async with TestClient(TestServer(app)) as c:
            assert (await get(c, "albums", album_id(library)))[0] == 200


# --- What the review found

async def test_a_page_that_was_left_open_does_not_share_something_else(client, library, fake, other_album):
    """Reading the library again gives the numbers to other albums."""
    album, song = album_id(library, "Grupo B"), song_ids(library, "Grupo B")[0]
    marks = mark_of("albums", album), mark_of("songs", song)
    other_album("Antes/Nada", "Antes", "Nada", ["A", "B", "C", "D"])
    if index.album(library.data_dir, album)["albumartist"] == "Grupo B":
        pytest.skip("no han cambiado los números")
    for what, ident, mark in (("albums", album, marks[0]), ("songs", song, marks[1])):
        status, got = await get(client, what, ident, mark=mark)
        assert status in (404, 409) and "url" not in got
    assert (await ask(client, "GET", f"/api/albums/{album_id(library)}/share"))[0] == 409  # without saying what was shown


async def test_songs_of_another_service_in_the_album(client, library, fake):
    fake.albums[0]["tracks"].append({"uri": "library://track/50", "name": "Extra", "provider_mappings": [{"provider_domain": "spotify", "provider_instance": "s", "item_id": "x"}]})
    assert (await get(client, "albums", album_id(library)))[0] == 409
    assert (await get(client, "songs", song_ids(library)[0]))[0] == 200


async def test_an_album_that_is_not_whole_there_says_so(client, library, fake):
    fake.albums[0]["tracks"] = fake.albums[0]["tracks"][:1]
    assert (await get(client, "albums", album_id(library)))[1]["missing"] == 2


async def test_a_folder_not_read_yet_with_the_same_names_inside(client, library, fake, root, tones):
    put(root, tones, "Varios/Grupo A/Uno", "Grupo A", "Uno", ["Intro"])
    fake.albums.pop(0)
    fake.add(6, "Uno", "Grupo A", [(8, "Intro", ["Varios/Grupo A/Uno/01.flac"])])
    assert (await get(client, "albums", album_id(library)))[0] == (await get(client, "songs", song_ids(library)[0]))[0] == 409


async def test_strange_answers_do_not_break_or_stop_it(client, library, fake):
    one = client.server.app[MA]["one"]
    fake.albums[0]["tracks"][0]["provider_mappings"][0]["item_id"] = "/" * 400_000
    start = time.monotonic()
    assert (await get(client, "albums", album_id(library)))[0] == 409 and time.monotonic() - start < 2
    real = share.Finder._albums

    async def deep(self):
        raise RecursionError
    share.Finder._albums = deep
    try:
        assert (await get(client, "albums", album_id(library)))[0] == 502
    finally:
        share.Finder._albums = real
    await one.session.close()
    assert (await get(client, "albums", album_id(library)))[0] == 502


async def test_an_answer_with_too_many_levels(client, library, fake, monkeypatch):
    async def deep(request):
        return web.Response(text="[" * 200_000, content_type="application/json")
    server = web.Application()
    server.add_routes([web.post("/api", deep)])
    async with TestServer(server) as other:
        client.server.app[MA]["one"].url = str(other.make_url("/")).rstrip("/")
        assert (await get(client, "albums", album_id(library)))[0] == 502
