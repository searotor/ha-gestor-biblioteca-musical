"""The list of genres, and changing one everywhere."""

import pytest
from mediafile import MediaFile

from conftest import names, tree_state
from mlm import index, songs, tags
from samples import pcm_md5
from test_web import USER, WRITE, ask, client  # noqa: F401

NORMAL = {**USER, "X-MLM-Request": "1"}
MANAGER = {"X-Remote-User-Id": "u-manager", "X-MLM-Request": "1"}


@pytest.fixture
def shelf(bench, sample):
    for name, kind, genres in (("Uno", "flac", ["Rock", "Pop"]), ("Dos", "mp3_v24", ["rock"]), ("Tres", "mp3_v23", ["Jazz", "Rock"]), ("Cuatro", "aac", ["Jazz"]), ("Cinco", "flac", [])):
        f = MediaFile(sample(kind, f"Grupo/{name}/01 Tema", album=name, albumartist="Grupo", title=name))
        f.genres = genres or None
        f.save()
    bench.store.person("u-manager", "Mánager")
    bench.store.set_level("u-manager", "manager", None, "a", "Ada")
    bench.store.person("u-normal", "Normal")
    bench.store.set_level("u-normal", "user", None, "a", "Ada")
    bench.run()
    return bench


async def listed(client):  # noqa: F811
    return {g["name"]: (g["songs"], g["albums"]) for g in (await ask(client, "GET", "/api/genres", USER))[1]}


async def change(client, bench, names_, to, headers=MANAGER, run=True):  # noqa: F811
    there = await listed(client)
    total = sum(len(a["paths"]) for a in index.with_genres(bench.data_dir, set(names_) - {to}))
    status, got = await ask(client, "POST", "/api/genres/change", headers, json={"names": names_, "to": to, "confirmed": total})
    assert status == 200, (got, there)
    if run:
        bench.run()
    return got["id"]


def of(root, name):
    return tags.read_fields(next((root / "Grupo" / name).glob("01*")))["genres"]


async def test_the_list_begins_with_those_there_are(client, shelf):  # noqa: F811
    assert await listed(client) == {"Jazz": (2, 2), "Pop": (1, 1), "Rock": (2, 2), "rock": (1, 1)}


async def test_create(client, shelf, root):  # noqa: F811
    before = tree_state(root)
    assert (await ask(client, "POST", "/api/genres", NORMAL, json={"name": "  Canción   de autor "}))[1] == {"name": "Canción de autor"}
    assert (await listed(client))["Canción de autor"] == (0, 0)
    status, got = await ask(client, "POST", "/api/genres", NORMAL, json={"name": "cancion de autor"})
    assert status == 409 and got["same"] == "Canción de autor"
    for wrong in ("", "  ", "a;b", "a\\b", "x" * 101, 7, None):
        assert (await ask(client, "POST", "/api/genres", NORMAL, json={"name": wrong}))[0] == 400, wrong
    assert tree_state(root) == before
    # One with no songs changes and goes away at once.
    assert await change(client, shelf, ["Canción de autor"], "Cantautores") is None
    assert "Cantautores" in await listed(client) and "Canción de autor" not in await listed(client)
    assert await change(client, shelf, ["Cantautores"], None) is None
    assert "Cantautores" not in await listed(client) and tree_state(root) == before


async def test_join_and_go_back(client, shelf, root):  # noqa: F811
    files = [p for p in root.rglob("*") if p.is_file()]
    before, sound = {p: p.read_bytes() for p in files}, {p: pcm_md5(p) for p in files}
    ident = await change(client, shelf, ["Rock", "rock"], "Rock")
    assert [of(root, n) for n in ("Uno", "Dos", "Tres", "Cuatro", "Cinco")] == [["Rock", "Pop"], ["Rock"], ["Jazz", "Rock"], ["Jazz"], None]
    assert await listed(client) == {"Jazz": (2, 2), "Pop": (1, 1), "Rock": (3, 3)} and {p: pcm_md5(p) for p in files} == sound
    _, got = await ask(client, "GET", f"/api/genres/changes/{ident}", MANAGER)
    assert [(a["state"], a["songs"]) for a in got["albums"]] == [("done", 1)] and not got["working"]
    assert [p for p in files if p.read_bytes() != before[p]] == [next((root / "Grupo/Dos").glob("01*"))]  # the others were not even written
    assert (await ask(client, "POST", f"/api/genres/changes/{ident}/undo", MANAGER))[0] == 200
    shelf.run()
    assert {p: p.read_bytes() for p in files} == before and (await listed(client))["rock"] == (1, 1)
    log = [(h["action"], h["title"]) for h in shelf.store.history() if h["action"].startswith("genre")]
    assert log == [("genre_undone", "rock → Rock"), ("genre_changed", "rock → Rock")]


async def test_join_when_there_is_another_almost_equal(client, bench, sample):  # noqa: F811
    for n, genre in enumerate(("Rock", "rock", "ROCK")):
        f = MediaFile(sample("flac", f"G/{n}/01", album=str(n), albumartist="G"))
        f.genres = [genre]
        f.save()
    bench.run()
    await change(client, bench, ["rock", "Rock"], "Rock", WRITE)
    assert await listed(client) == {"Rock": (2, 2), "ROCK": (1, 1)}


async def test_rename_and_delete(client, shelf, root):  # noqa: F811
    await change(client, shelf, ["Jazz"], "Jazz y blues")
    assert of(root, "Tres") == ["Jazz y blues", "Rock"] and of(root, "Cuatro") == ["Jazz y blues"]
    await change(client, shelf, ["Jazz y blues"], None)
    assert of(root, "Tres") == ["Rock"] and not of(root, "Cuatro") and "Jazz y blues" not in await listed(client)
    status, got = await ask(client, "POST", "/api/genres/change", MANAGER, json={"names": ["Pop"], "to": "ROCK", "confirmed": 1})
    assert status == 409 and "Ya existe" in got["error"]


async def test_who_and_how_many(client, shelf, root):  # noqa: F811
    before, body = tree_state(root), {"names": ["Jazz"], "to": None, "confirmed": 2}
    for path, sent in (("/api/genres/change", body), (f"/api/genres/changes/{'0' * 32}/undo", {}), (f"/api/genres/changes/{'0' * 32}/cancel", {})):
        assert (await ask(client, "POST", path, NORMAL, json=sent))[0] == 403
    assert (await ask(client, "POST", "/api/genres", {**USER, "X-Remote-User-Id": "nadie", "X-MLM-Request": "1"}, json={"name": "x"}))[0] == 403
    status, got = await ask(client, "POST", "/api/genres/change", MANAGER, json={**body, "confirmed": 1})
    assert status == 409 and got["confirm"] == 2
    for wrong in ({"names": []}, {"names": ["Jazz"], "to": "a;b"}, {"names": ["Jazz"], "to": "Jazz"}, {"names": "Jazz"}, {"names": [["Jazz"]]}):
        assert (await ask(client, "POST", "/api/genres/change", MANAGER, json={"confirmed": 2, "to": None, **wrong}))[0] == 400, wrong
    assert (await ask(client, "POST", "/api/genres/change", MANAGER, json={**body, "names": ["No está"]}))[0] == 409
    shelf.run()
    assert tree_state(root) == before


async def test_it_can_be_stopped(client, shelf, root):  # noqa: F811
    before = tree_state(root, files_only=True)
    ident = await change(client, shelf, ["Jazz"], "Swing", run=False)
    # Not by who cannot begin it, neither through the door of the conversions.
    assert (await ask(client, "POST", f"/api/conversions/{ident}/cancel", NORMAL, json={}))[0] == 404
    # Meanwhile nobody can edit those albums.
    path = next((root / "Grupo/Cuatro").glob("01*"))
    ident_song = index.songs_of(shelf.data_dir, artist="Grupo")
    chosen = next(s["id"] for s in ident_song if s["path"].endswith(path.name) and "Cuatro" in s["path"])
    assert (await ask(client, "GET", f"/api/editable?songs={chosen}"))[0] == 409
    assert (await ask(client, "POST", f"/api/genres/changes/{ident}/cancel", MANAGER, json={}))[0] == 200
    shelf.run()
    assert tree_state(root, files_only=True) == before


async def test_too_many_are_stopped(client, shelf, monkeypatch, root):  # noqa: F811
    from mlm import store
    monkeypatch.setattr(store, "PER_HOUR", 1)
    before = tree_state(root)
    status, got = await ask(client, "POST", "/api/genres/change", MANAGER, json={"names": ["Jazz"], "to": "Swing", "confirmed": 2})
    assert status == 429 and shelf.store.braked("u-manager")
    shelf.run()
    assert tree_state(root) == before and "Jazz" in await listed(client)


async def test_what_cannot_be_written_stays(client, bench, root, tones):  # noqa: F811
    from test_convert import make
    make(root / "G/D/a.ogg", genre="Jazz")
    bench.run()
    [one] = (await ask(client, "GET", "/api/genres"))[1]
    assert (one["name"], one["songs"], one["fixed"]) == ("Jazz", 0, 1)
    before = tree_state(root)
    status, _ = await ask(client, "POST", "/api/genres/change", WRITE, json={"names": ["Jazz"], "to": "Swing", "confirmed": 0})
    assert status == 409 and tree_state(root) == before and set(await listed(client)) == {"Jazz"}


async def test_a_song_that_has_changed_meanwhile(client, shelf, root):  # noqa: F811
    """What is asked is about the genre: the rest of what somebody has changed stays."""
    await change(client, shelf, ["Jazz"], "Swing", run=False)
    path = next((root / "Grupo/Cuatro").glob("01*"))
    tags.apply_changes(path, {"genres": ["Bossa"], "title": "Otro"})
    shelf.run()
    assert tags.read_fields(path)["title"] == "Otro" and of(root, "Cuatro") == ["Bossa"] and of(root, "Tres") == ["Swing", "Rock"]
    assert set(await listed(client)) >= {"Bossa", "Swing"} and "Jazz" not in await listed(client)


def test_after_every_cut(bench, sample, root):
    for n in (1, 2, 3):
        f = MediaFile(sample("flac", f"G/D/{n}", album="D", albumartist="G"))
        f.genres = ["A0", "Pop"]
        f.save()
    bench.run()
    for n in range(60):
        paths, ident = [f"G/D/{i}.flac" for i in (1, 2, 3)], bench.store.new_id()
        bench.store.create_edit(ident, "u1", "Persona", "D", {"kind": "genre", "group": ident, "group_title": "x", "names": [f"A{n}"], "to": f"A{n + 1}", "paths": paths})
        cut = bench.crash_at(n)
        bench.restart()
        bench.run()
        assert bench.store.get_edit(ident)["state"] == "done"
        assert all(tags.read_fields(root / p)["genres"] == [f"A{n + 1}", "Pop"] for p in paths) and names(root) == paths
        assert [h["action"] for h in bench.store.history()].count("genre_changed") == n + 1
        if not cut:
            return
    raise AssertionError("no termina")


def test_which_genres_stay():
    assert songs.genres_after(["Rock; Pop", "Jazz"], ["Pop"], "Swing") == ["Rock", "Swing", "Jazz"]
    assert songs.genres_after(["Rock", "rock"], ["rock"], "Rock") == ["Rock"]
    assert songs.genres_after(["Rock"], ["Rock"], None) == [] and songs.genres_after(None, ["x"], "y") == []


async def test_too_many_is_said_before_stopping_anybody(client, shelf, monkeypatch):  # noqa: F811
    monkeypatch.setattr("mlm.web_genres.PER_HOUR", 1)
    status, got = await ask(client, "POST", "/api/genres/change", MANAGER, json={"names": ["Rock"], "to": "Metal", "confirmed": -1})
    assert status == 409 and "administrador" in got["error"] and "confirm" not in got and not shelf.store.braked("u-manager")
    monkeypatch.setattr("mlm.web_genres.PER_HOUR", 3)  # what was asked before also counts
    await change(client, shelf, ["Rock"], "Metal")
    status, got = await ask(client, "POST", "/api/genres/change", MANAGER, json={"names": ["Metal"], "to": "Disco", "confirmed": 2})
    assert status == 409 and "ya has cambiado 2" in got["error"] and not shelf.store.braked("u-manager")
    ident = await change(client, shelf, ["Metal"], "Disco", WRITE)
    assert (await ask(client, "POST", f"/api/genres/changes/{ident}/undo", MANAGER))[0] == 409 and not shelf.store.braked("u-manager")


async def test_one_that_cannot_be_changed_or_has_a_long_name(client, shelf, root):  # noqa: F811
    from test_convert import make
    make(root / "Grupo" / "Seis" / "a.ogg", genre="Folk")
    long = "Muy largo " * 12 + "fin"
    f = MediaFile(next((root / "Grupo/Cuatro").glob("01*")))
    f.genres = [long]
    f.save()
    shelf.store.set_meta("refresh", True)
    shelf.run()
    assert "Folk" in await listed(client)
    status, _ = await ask(client, "POST", "/api/genres/change", MANAGER, json={"names": ["Folk"], "to": "Otro", "confirmed": -1})
    assert status == 409 and "Otro" not in await listed(client)
    await change(client, shelf, ["rock"], long)
    assert of(root, "Dos") == [long]


async def test_every_genre_of_the_list_finds_its_albums(client, shelf, data_dir, sample):  # noqa: F811
    for n, genre in enumerate(("Rock", "Rock", "Copla"), 1):
        f = MediaFile(sample("flac", f"Grupo/Mezcla/{n:02d} Tema", album="Mezcla", albumartist="Grupo", title=str(n)))
        f.genres = [genre]
        f.save()
    shelf.store.set_meta("refresh", True)
    shelf.run()
    offered = [g["name"] for g in index.facets(data_dir)["genres"]]
    assert "Copla" in offered and [a["album"] for a in index.albums(data_dir, genre="Copla")] == ["Mezcla"]
    assert all(index.albums(data_dir, genre=name) for name in await listed(client))
