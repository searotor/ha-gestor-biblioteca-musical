"""Looking for things in the library: genres, years and the trash. And the licence."""

import io
import zipfile

import pytest
from mediafile import MediaFile

from mlm import folders, index
from test_folders import act, two, undo  # noqa: F401
from test_web import ADMIN, USER, ask, client  # noqa: F401


@pytest.fixture
def shelf(bench, sample):
    for name, year, genres in (("Uno", 1994, ["Rock", "Pop"]), ("Dos", 1999, ["Jazz"]), ("Tres", 2005, ["rock"]),
                               ("Cuatro", None, []), ("Cinco", 1994, ["Hip-Hop"])):
        f = MediaFile(sample("flac", f"Grupo/{name}/01 Tema", album=name, albumartist="Grupo", title=name))
        f.year, f.genres = year, genres or None
        f.date = None if year is None else f.date
        f.save()
    bench.run()
    return bench.data_dir


def titles(found):
    return [a["album"] for a in found]


def test_order(shelf):
    assert titles(index.albums(shelf, order="titulo")) == ["Cinco", "Cuatro", "Dos", "Tres", "Uno"]
    assert titles(index.albums(shelf, order="recientes")) == ["Tres", "Dos", "Cinco", "Uno", "Cuatro"]
    assert titles(index.albums(shelf, order="antiguos")) == ["Cinco", "Uno", "Dos", "Tres", "Cuatro"]
    assert titles(index.albums(shelf, order="genero")) == ["Cinco", "Dos", "Uno", "Tres", "Cuatro"]


def test_by_genre_and_year(shelf):
    assert titles(index.albums(shelf, genre="ROCK")) == ["Uno", "Tres"]
    assert titles(index.albums(shelf, genre="Pop")) == ["Uno"]
    assert titles(index.albums(shelf, genre="Roc")) == []
    assert titles(index.albums(shelf, years=(1990, 1999))) == ["Cinco", "Uno", "Dos"]
    assert titles(index.albums(shelf, years=(1990, 1999), genre="Rock", query="un")) == ["Uno"]
    assert index.albums(shelf, query="jazz")[0]["genres"] == ["Jazz"]
    assert titles(index.albums(shelf, query="grupo 1994")) == ["Cinco", "Uno"]
    assert titles(index.albums(shelf, query="hip-hop")) == ["Cinco"]


def test_what_there_is_to_choose(shelf):
    got = index.facets(shelf)
    assert [(g["name"].lower(), g["albums"]) for g in got["genres"]] == [("hip-hop", 1), ("jazz", 1), ("pop", 1), ("rock", 2)]
    assert got["years"] == [{"year": 2005, "albums": 1}, {"year": 1999, "albums": 1}, {"year": 1994, "albums": 2}]


async def test_in_the_web(client, shelf):  # noqa: F811
    status, got = await ask(client, "GET", "/api/albums?order=recientes&genre=rock&years=1990-2010", USER)
    assert status == 200 and titles(got["albums"]) == ["Tres", "Uno"]
    assert (await ask(client, "GET", "/api/facets", USER))[1]["years"][0]["year"] == 2005
    for wrong in ("order=x", "years=1990", "years=a-b", "order=artista;drop"):
        assert (await ask(client, "GET", f"/api/albums?{wrong}", USER))[0] == 400


def test_the_trash_says_what_is_inside_and_gives_it_back(two, root):  # noqa: F811
    gone = act(two, "delete", "Grupo 1")
    [there] = folders.trash(two.library, two.store)
    assert there["edit"] == gone["id"] and len(there["list"]) == there["files"] == 3
    assert all(n.startswith("Grupo 1/Disco 1/") for n in there["list"])
    assert undo(two, there["edit"])["state"] == "undone" and (root / "Grupo 1/Disco 1").is_dir()


async def test_the_licence_and_the_code_are_at_hand(client):  # noqa: F811
    r = await client.get("/license", headers=USER)
    assert r.status == 200 and r.content_type == "text/plain" and "GNU AFFERO GENERAL PUBLIC LICENSE" in await r.text()
    r = await client.get("/source", headers=USER)
    names = zipfile.ZipFile(io.BytesIO(await r.read())).namelist()
    assert r.status == 200 and {f"music_library_manager/{n}" for n in ("LICENSE", "LICENCIAS.md", "Dockerfile", "config.yaml", "mlm/web.py", "mlm/static/app.js")} <= set(names)
    assert not [n for n in names if "__pycache__" in n or "options" in n or ".db" in n]


async def test_an_album_and_its_cover_still_open(client, shelf):  # noqa: F811
    for a in index.albums(shelf):
        assert (await ask(client, "GET", f"/api/albums/{a['id']}", USER))[1]["genres"] == a["genres"]
        r = await client.get(f"/api/albums/{a['id']}/cover", headers=USER)
        assert r.status in (200, 404)
