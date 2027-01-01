"""Songs that cannot be read: they do not stop their album, and they can be mended, replaced or taken away, always with a way back."""

import os
import subprocess
from pathlib import Path

import pytest

import samples
from conftest import names, tree_state
from mlm import folders, guard, index, problems, tags
from test_people import who
from test_web import USER, WRITE, ask, client  # noqa: F401

ALBUM = "Grupo/Disco"


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-loglevel", "error", *map(str, args)], check=True)


def pieces(path, tones, track=3, title="Rota"):
    """A song that is well and sounds well, but is put together in many pieces, as those that are made to be heard from the Internet."""
    whole = samples.make("aac", path.with_name("entera"), tones, seconds=3, title=title, track=track, album="Disco", artist="Grupo", albumartist="Grupo")
    ffmpeg("-i", whole, "-map", "0:a", "-c", "copy", "-movflags", "+frag_keyframe+empty_moov", "-frag_duration", "500000", "-y", path)
    whole.unlink()
    return path


def with_name(path, tones, variant, **kw):
    """The content of one kind with the name of another."""
    path.parent.mkdir(parents=True, exist_ok=True)
    samples.make(variant, path.with_name("otra"), tones, seconds=2, album="Disco", artist="Grupo", albumartist="Grupo", **kw).rename(path)
    return path


@pytest.fixture
def disc(root, tones, bench):
    """Two songs that are well, and one that sounds but cannot be edited."""
    for n in (1, 2):
        samples.make("aac", root / ALBUM / f"0{n}", tones, title=f"Tema {n}", track=n, album="Disco", artist="Grupo", albumartist="Grupo", freq=300 + 100 * n)
    pieces(root / ALBUM / "03 Rota.m4a", tones)
    bench.run()
    return root / ALBUM


def album(bench):
    return index.albums(bench.data_dir)[0]["id"]


async def listed(client, headers=WRITE):  # noqa: F811
    return (await ask(client, "GET", "/api/problems", headers))[1]["files"]


async def repair(client, bench, *paths):  # noqa: F811
    files = [{k: f[k] for k in ("path", "version")} for f in await listed(client) if not paths or f["path"] in paths]
    status, made = await ask(client, "POST", "/api/repairs", json={"files": files})
    assert status == 200, made
    bench.run()
    return made["id"], (await ask(client, "GET", f"/api/repairs/{made['id']}"))[1]["files"]


async def accept(client, bench, batch, *files, sure=False):  # noqa: F811
    ids = [f["id"] for f in files]
    status, made = await ask(client, "POST", f"/api/repairs/{batch}/accept", json={"files": ids, "sure": ids if sure else []})
    if status != 200:
        return status, made
    bench.run()
    return status, [bench.store.get_edit(i) for i in made["edits"]]


async def undo(client, bench, edit):  # noqa: F811
    assert (await ask(client, "POST", f"/api/edits/{edit['id']}/undo"))[0] == 200
    bench.run()
    return bench.store.get_edit(edit["id"])


# --- It does not stop its album

async def test_the_others_can_be_edited(client, bench, disc):  # noqa: F811
    status, got = await ask(client, "GET", f"/api/editable?album={album(bench)}")
    assert status == 200 and len(got["songs"]) == 2
    assert [(b["path"], b["cause"]) for b in got["broken"]] == [(f"{ALBUM}/03 Rota.m4a", "structure")]
    before = (disc / "03 Rota.m4a").read_bytes()
    body = {"fields": {"genres": "Jazz"}, "songs": [{k: s[k] for k in ("path", "version")} for s in got["songs"]]}
    status, made = await ask(client, "POST", "/api/edits", json=body)
    bench.run()
    assert status == 200 and bench.store.get_edit(made["id"])["state"] == "done"
    assert tags.read_fields(disc / "01.m4a")["genres"] == ["Jazz"] and (disc / "03 Rota.m4a").read_bytes() == before


async def test_the_cover_of_its_album_can_be_changed(client, bench, disc):  # noqa: F811
    _, got = await ask(client, "GET", f"/api/editable?album={album(bench)}")
    image = (await ask(client, "POST", "/api/images", data=samples.image("blue")))[1]["id"]
    picture = {"scope": {"album": album(bench)}, "image": image, "folders": got["picture"]["folders"], "embed": True}
    songs = [{k: s[k] for k in ("path", "version")} for s in got["songs"]]
    # One that can be read cannot be left out: the screen was old.
    assert (await ask(client, "POST", "/api/edits", json={"picture": picture, "songs": songs[:1]}))[0] == 409
    status, made = await ask(client, "POST", "/api/edits", json={"picture": picture, "songs": songs})
    bench.run()
    assert status == 200 and bench.store.get_edit(made["id"])["state"] == "done" and (disc / "cover.jpg").exists()


async def test_only_it_was_asked(client, bench, disc):  # noqa: F811
    ident = next(s["id"] for s in index.album(bench.data_dir, album(bench))["songs"] if "Rota" in s["path"])
    status, got = await ask(client, "GET", f"/api/editable?songs={ident}")
    assert status == 200 and got["songs"] == [] and got["broken"][0]["cause"] == "structure"


async def test_a_genre_changes_in_the_others(client, bench, disc):  # noqa: F811
    before = (disc / "03 Rota.m4a").read_bytes()
    _, found = await ask(client, "GET", "/api/genres")
    rock = next(g for g in found if g["name"] == "Rock")
    status, made = await ask(client, "POST", "/api/genres/change", json={"names": ["Rock"], "to": "Jazz", "confirmed": rock["songs"]})
    assert status == 200, made
    bench.run()
    [part] = (await ask(client, "GET", f"/api/genres/changes/{made['id']}"))[1]["albums"]
    assert part["state"] == "done" and tags.read_fields(disc / "02.m4a")["genres"] == ["Jazz"] and (disc / "03 Rota.m4a").read_bytes() == before


async def test_its_album_can_be_looked_for(client, bench, disc):  # noqa: F811
    status, made = await ask(client, "POST", "/api/lookups", json={"album": album(bench)})
    bench.run()
    _, got = await ask(client, "GET", f"/api/lookups/{made['id']}")
    assert status == 200 and got["state"] == "done" and len(got["songs"]) == 2 and got["unread"] == [f"{ALBUM}/03 Rota.m4a"]


# --- What is wrong with it

async def test_each_one_says_what_is_wrong(client, bench, root, tones, disc):  # noqa: F811
    good = (disc / "01.m4a").read_bytes()
    first = samples.make("aac_moov_first", root / "X" / "principio", tones, seconds=3).read_bytes()
    (root / "X" / "principio.m4a").unlink()
    content = {"vacio.m4a": b"", "ceros.mp3": b"\0" * 90000, "sin principio.m4a": good[:len(good) // 2], "cortado.m4a": first[:len(first) * 2 // 3],
               "de mas.m4a": good + b"cosas que no son de la cancion ni de nadie", "nada.flac": b"esto no es audio " * 900}
    for name, data in content.items():
        (root / "X" / name).write_bytes(data)
    with_name(root / "X" / "es mp3.m4a", tones, "mp3_v24")
    with_name(root / "X" / "es flac.mp3", tones, "flac")
    bench.store.set_meta("refresh", True)
    bench.run()
    found = {f["path"].rpartition("/")[2]: (f["cause"], f["kind"]) for f in await listed(client)}
    assert found == {"03 Rota.m4a": ("structure", "mp4"), "vacio.m4a": ("empty", None), "ceros.mp3": ("blank", None), "sin principio.m4a": ("headless", "mp4"),
                     "cortado.m4a": ("cut", "mp4"), "de mas.m4a": ("structure", "mp4"), "nada.flac": ("damaged", None), "es mp3.m4a": ("other_kind", "mp3"), "es flac.mp3": ("other_kind", "flac")}
    assert (await ask(client, "GET", "/api/status"))[1]["problems"] == len(found)
    (root / "X" / "vacio.m4a").write_bytes(good)  # somebody has brought it by other means
    assert "X/vacio.m4a" not in [f["path"] for f in await listed(client)]


async def test_those_that_have_not_changed_are_not_opened_again(bench, disc, monkeypatch):
    opened = []
    real = problems.look
    monkeypatch.setattr(problems, "look", lambda library, path: opened.append(path) or real(library, path))
    bench.store.set_meta("refresh", True)
    bench.run()
    assert opened == [] and bench.store.count_problems() == 1
    (disc / "02.m4a").unlink()
    samples.make("flac", disc / "04", bench.tones)
    bench.store.set_meta("refresh", True)
    bench.run()
    assert opened == [f"{ALBUM}/04.flac"] and f"{ALBUM}/02.m4a" not in bench.store.checked()


async def test_no_permission_and_links(bench, root, disc, tmp_path):
    (tmp_path / "fuera.m4a").write_bytes((disc / "01.m4a").read_bytes())
    (root / "enlace.m4a").symlink_to(tmp_path / "fuera.m4a")
    assert problems.look(bench.library, "enlace.m4a")["cause"] == "unreadable" and problems.look(bench.library, "no.m4a")["cause"] == "gone"
    assert "enlace.m4a" not in dict(problems.every(bench.library))


# --- Mending

async def test_analysing_changes_nothing(client, bench, root, disc):  # noqa: F811
    before = tree_state(root)
    batch, [f] = await repair(client, bench)
    assert tree_state(root) == before
    assert f["state"] == "ready" and f["same"] and not f["missing"] and not f["rough"] and f["length"] == pytest.approx(3, abs=0.1)
    r = await client.get(f"/api/repairs/{f['id']}/listen", headers=WRITE)
    assert r.status == 200 and r.headers["Content-Type"] == "audio/mp4" and len(await r.read()) == f["size"]
    assert (await ask(client, "POST", f"/api/repairs/{batch}/discard"))[0] == 200
    assert not list((bench.data_dir / "repairs").iterdir()) and tree_state(root) == before
    assert (await ask(client, "GET", f"/api/repairs/{batch}"))[0] == 404


async def test_accept_and_undo(client, bench, root, disc):  # noqa: F811
    path, before = disc / "03 Rota.m4a", tree_state(root, files_only=True)
    original, sound = path.read_bytes(), samples.pcm_md5(path)
    batch, [f] = await repair(client, bench)
    _, [edit] = await accept(client, bench, batch, f)
    assert edit["state"] == "done" and problems.look(bench.library, f"{ALBUM}/03 Rota.m4a") is None
    assert samples.pcm_md5(path) == sound and tags.read_fields(path)["title"] == "Rota"
    [kept] = [n for n in names(root) if n.startswith("_papelera")]
    assert (root / kept).read_bytes() == original and not [n for n in names(root) if ".mlm" in n]
    assert index.albums(bench.data_dir)[0]["tracks"] == 3 and await listed(client) == []
    assert {k: v for k, v in tree_state(root, files_only=True).items() if k in before and "Rota" not in k} == {k: v for k, v in before.items() if "Rota" not in k}
    assert not list((bench.data_dir / "repairs").iterdir()) and not list((bench.data_dir / "edits").iterdir())
    assert (await undo(client, bench, edit))["state"] == "undone"
    assert path.read_bytes() == original and index.albums(bench.data_dir)[0]["tracks"] == 3
    assert [f["path"] for f in await listed(client)] == [f"{ALBUM}/03 Rota.m4a"]
    assert [h["action"] for h in bench.store.history()][:2] == ["edit_undone", "song_repaired"]


async def test_a_wrong_name_is_mended_without_touching_a_byte(client, bench, root, tones, disc):  # noqa: F811
    path = with_name(disc / "04 Otra.m4a", tones, "mp3_v24", title="Otra", track=4)
    content = path.read_bytes()
    (disc / "04 Otra.lrc").write_text("[00:00.00]letra\n")
    bench.store.set_meta("refresh", True)
    bench.run()
    batch, [f] = await repair(client, bench, f"{ALBUM}/04 Otra.m4a")
    assert f["identical"] and f["same"] and f["name"] == "04 Otra.mp3" and f["filled"] == []
    _, [edit] = await accept(client, bench, batch, f)
    assert edit["state"] == "done" and (disc / "04 Otra.mp3").read_bytes() == content and not path.exists()
    assert index.albums(bench.data_dir)[0]["tracks"] == 4
    await undo(client, bench, edit)
    assert path.read_bytes() == content and not (disc / "04 Otra.mp3").exists()


async def test_lost_tags_come_from_the_last_reading(client, bench, root, tones, disc):  # noqa: F811
    path = samples.make("aac", disc / "04", tones, seconds=2, title="Con datos", track=4, album="Disco", artist="Grupo", albumartist="Grupo")
    bench.store.set_meta("refresh", True)
    bench.run()
    data = path.read_bytes()
    at = data.index(b"\xa9nam")
    path.write_bytes(data[:at - 4] + b"\xff\xff\xff\xf0" + data[at:])  # the list of tags is broken
    assert problems.look(bench.library, f"{ALBUM}/04.m4a")
    await ask(client, "GET", f"/api/editable?album={album(bench)}")  # whoever finds it writes it down
    batch, [f] = await repair(client, bench, f"{ALBUM}/04.m4a")
    assert f["same"] and {"title", "artist", "album", "track", "genres"} <= set(f["filled"])
    await accept(client, bench, batch, f, sure=True)
    now = tags.read_fields(path)
    assert (now["title"], now["track"], now["album"], now["genres"]) == ("Con datos", 4, "Disco", ["Rock"])


async def test_all_the_tags_that_can_be_read_are_kept(client, bench, root, tones, disc):  # noqa: F811
    path = samples.make("aac", disc / "04", tones, seconds=2, title="Todo", track=4, album="Disco", artist="Grupo", albumartist="Grupo")
    old = tags.snapshot(path)
    path.write_bytes(path.read_bytes() + b"algo que se ha quedado pegado al final de este archivo")
    bench.store.set_meta("refresh", True)
    bench.run()
    batch, [f] = await repair(client, bench, f"{ALBUM}/04.m4a")
    assert f["filled"] == [] and not f["no_cover"]
    await accept(client, bench, batch, f)
    assert not old - tags.snapshot(path)


async def test_what_is_missing_is_said_and_has_to_be_confirmed(client, bench, root, tones, disc):  # noqa: F811
    path = samples.make("aac_moov_first", disc / "04", tones, seconds=6, title="Cortada", track=4, album="Disco", artist="Grupo", albumartist="Grupo")
    path.write_bytes(path.read_bytes()[:path.stat().st_size // 2])
    bench.store.set_meta("refresh", True)
    bench.run()
    before = tree_state(root)
    batch, [f] = await repair(client, bench, f"{ALBUM}/04.m4a")
    assert f["state"] == "ready" and 1 < f["missing"] < 6 and f["length"] < 5
    assert (await accept(client, bench, batch, f))[0] == 409 and tree_state(root) == before
    _, [edit] = await accept(client, bench, batch, f, sure=True)
    assert edit["state"] == "done"


async def test_those_that_cannot_be_mended(client, bench, root, disc):  # noqa: F811
    (disc / "a.m4a").write_bytes(b"")
    (disc / "b.mp3").write_bytes(b"\0" * 5000)
    (disc / "c.m4a").write_bytes((disc / "01.m4a").read_bytes()[:-3000])
    (disc / "d.flac").write_bytes(b"esto no es audio " * 900)
    bench.store.set_meta("refresh", True)
    bench.run()
    before = tree_state(root)
    batch, found = await repair(client, bench)
    by = {f["path"][-5:-4] if "Rota" not in f["path"] else "rota": f for f in found}
    assert {k: (f["state"], f["reason"]) for k, f in {f["path"].rpartition("/")[2]: f for f in found}.items()} == {
        "03 Rota.m4a": ("ready", None), "a.m4a": ("hopeless", "empty"), "b.mp3": ("hopeless", "blank"), "c.m4a": ("hopeless", "headless"), "d.flac": ("hopeless", "no_sound")}, by
    assert tree_state(root) == before
    assert (await accept(client, bench, batch, *found))[0] == 409 and tree_state(root) == before


async def test_another_file_with_that_name_stays(client, bench, root, tones, disc):  # noqa: F811
    with_name(disc / "04.m4a", tones, "mp3_v24")
    good = samples.make("mp3_v24", disc / "04", tones, album="Disco", artist="Grupo", albumartist="Grupo")
    bench.store.set_meta("refresh", True)
    bench.run()
    before = good.read_bytes()
    batch, [f] = await repair(client, bench, f"{ALBUM}/04.m4a")
    assert f["taken"] and (await accept(client, bench, batch, f))[0] == 409
    _, [edit] = await accept(client, bench, batch, f, sure=True)
    assert edit["state"] == "done" and good.read_bytes() == before and (disc / "04 (2).mp3").exists()


async def test_the_original_has_changed_meanwhile(client, bench, root, tones, disc):  # noqa: F811
    batch, [f] = await repair(client, bench)
    pieces(disc / "03 Rota.m4a", tones, title="Distinta")
    before = tree_state(root)
    _, [edit] = await accept(client, bench, batch, f)
    assert (edit["state"], edit["reason"]) == ("failed", "changed") and {k: v[0] for k, v in tree_state(root).items()} == {k: v[0] for k, v in before.items()}


async def test_what_somebody_edits_later_is_not_lost(client, bench, root, disc):  # noqa: F811
    path = disc / "03 Rota.m4a"
    original = path.read_bytes()
    batch, [f] = await repair(client, bench)
    _, [edit] = await accept(client, bench, batch, f)
    tags.apply_changes(disc / "03 Rota.m4a", {"title": "Editada"})
    before = {k: v[0] for k, v in tree_state(root).items()}
    undone = await undo(client, bench, edit)
    assert (undone["state"], undone["reason"]) == ("done", "edited_since") and {k: v[0] for k, v in tree_state(root).items()} == before
    # If a person insists the original comes back, and the other one is kept as it is now.
    now = path.read_bytes()
    assert (await ask(client, "POST", f"/api/edits/{edit['id']}/undo?anyway=1"))[0] == 200
    bench.run()
    assert bench.store.get_edit(edit["id"])["state"] == "undone" and path.read_bytes() == original
    assert now in {p.read_bytes() for p in (root / "_papelera").rglob("*") if p.is_file()}


@pytest.mark.parametrize("back", [False, True])
async def test_after_a_cut_at_any_moment(client, bench, root, disc, back):  # noqa: F811
    """There is always one of the two in its place, and at the end the change is whole."""
    path = disc / "03 Rota.m4a"
    original = path.read_bytes()
    for n in range(80):
        batch, [f] = await repair(client, bench)
        ident = (await ask(client, "POST", f"/api/repairs/{batch}/accept", json={"files": [f["id"]]}))[1]["edits"][0]
        if back:
            bench.run()
            assert (await ask(client, "POST", f"/api/edits/{ident}/undo"))[0] == 200
        cut = bench.crash_at(n)
        everything = {p.read_bytes() for p in root.rglob("*") if p.is_file()}
        assert original in everything
        bench.restart()
        bench.run()
        edit = bench.store.get_edit(ident)
        assert edit["state"] == ("undone" if back else "done"), (n, edit)
        assert not [p for p in root.iterdir() if p.name.startswith(index.TEMP_PREFIX)] and not bench.store.pending()
        if not back:
            assert path.read_bytes() != original and problems.look(bench.library, f"{ALBUM}/03 Rota.m4a") is None
            edit = await undo(client, bench, edit)
        assert path.read_bytes() == original
        if not cut:
            break
    assert n > 8 and not cut


# --- Another one in its place

async def send(client, path, version, data, name="buena.mp3"):  # noqa: F811
    status, made = await ask(client, "POST", "/api/replacements", json={"file": {"path": path, "version": version}, "name": name, "size": len(data)})
    if status != 200:
        return status, made
    half = len(data) // 2
    assert (await ask(client, "POST", f"/api/replacements/{made['part']}?offset=0", data=data[:half]))[1] == {"received": half}
    assert (await ask(client, "POST", f"/api/replacements/{made['part']}?offset=5", data=data[half:]))[0] == 409
    assert (await ask(client, "POST", f"/api/replacements/{made['part']}?offset={half}", data=data[half:] + b"x"))[0] == 413
    assert (await ask(client, "POST", f"/api/replacements/{made['part']}?offset={half}", data=data[half:]))[1] == {"received": len(data)}
    return status, made["id"]


async def test_replace_it_with_a_good_one(client, bench, root, tones, disc, tmp_path):  # noqa: F811
    before, [f] = tree_state(root), await listed(client)
    good = samples.make("mp3_v24", tmp_path / "buena", tones, seconds=3, title="Otro nombre", album="Otro disco", track=9)
    _, batch = await send(client, f["path"], f["version"], good.read_bytes())
    bench.run()
    assert tree_state(root) == before
    _, got = await ask(client, "GET", f"/api/repairs/{batch}")
    assert got["swap"] and got["files"][0]["state"] == "ready" and not got["files"][0]["differs"] and "title" in got["files"][0]["filled"]
    original, sound = (disc / "03 Rota.m4a").read_bytes(), samples.pcm_md5(good)
    _, [edit] = await accept(client, bench, batch, *got["files"])
    now = tags.read_fields(disc / "03 Rota.mp3")
    assert edit["state"] == "done" and (now["title"], now["album"], now["track"]) == ("Rota", "Disco", 3)
    assert samples.pcm_md5(disc / "03 Rota.mp3") == sound and not (disc / "03 Rota.m4a").exists() and index.albums(bench.data_dir)[0]["tracks"] == 3
    await undo(client, bench, edit)
    assert (disc / "03 Rota.m4a").read_bytes() == original and not (disc / "03 Rota.mp3").exists()
    assert any(n.startswith("_papelera") and n.endswith("03 Rota.mp3") for n in names(root))  # what a person brought is not deleted
    [left] = folders.trash(bench.library, bench.store)
    assert left["returned"] and left["title"] == "03 Rota.m4a" and left["edit"] is None


async def test_what_is_uploaded_is_not_trusted(client, bench, root, tones, disc, tmp_path):  # noqa: F811
    before, [f] = tree_state(root), await listed(client)
    for name in ("x.sh", "x.lrc", "../../x", "x.mp3/../y.txt"):
        assert (await send(client, f["path"], f["version"], b"#!/bin/sh", name=name))[0] == 400
    for data in (b"#!/bin/sh\necho hola\n" * 50, b"\0" * 9000, samples.make("flac", tmp_path / "x", tones).read_bytes()):
        _, batch = await send(client, f["path"], f["version"], data, name="../../../fuera.mp3")
        bench.run()
        _, got = await ask(client, "GET", f"/api/repairs/{batch}")
        assert (got["files"][0]["state"], got["files"][0]["reason"]) == ("hopeless", "bad_upload")
    longer = samples.make("mp3_v24", tmp_path / "larga", tones, seconds=9)
    _, batch = await send(client, f["path"], f["version"], longer.read_bytes())
    bench.run()
    [r] = (await ask(client, "GET", f"/api/repairs/{batch}"))[1]["files"]
    assert r["differs"] and (await accept(client, bench, batch, r))[0] == 409
    assert (await ask(client, "POST", "/api/replacements", json={"file": {"path": f["path"], "version": f["version"]}, "name": "a.mp3", "size": 9 * 1024 ** 2}))[0] == 413
    assert tree_state(root) == before and names(bench.data_dir.parent / "library") == names(root)


# --- To the trash

async def test_to_the_trash_with_its_words_and_back(client, bench, root, disc):  # noqa: F811
    (disc / "03 Rota.lrc").write_text("[00:00.00]letra\n")
    before, [f] = tree_state(root, files_only=True), await listed(client)
    body = {"files": [{k: f[k] for k in ("path", "version")}]}
    assert (await ask(client, "POST", "/api/problems/trash", json=body))[0] == 400
    status, made = await ask(client, "POST", "/api/problems/trash", json={**body, "confirmed": 1})
    bench.run()
    edit = bench.store.get_edit(made["edits"][0])
    assert status == 200 and edit["state"] == "done" and not (disc / "03 Rota.m4a").exists() and not (disc / "03 Rota.lrc").exists()
    assert index.albums(bench.data_dir)[0]["tracks"] == 2 and await listed(client) == []
    await undo(client, bench, edit)
    assert {k: v[:2] for k, v in tree_state(root, files_only=True).items()} == {k: v[:2] for k, v in before.items()} and index.albums(bench.data_dir)[0]["tracks"] == 3


# --- Who, and where

async def test_only_who_manages_the_music(client, bench, disc):  # noqa: F811
    bench.store.person("u-usa", "usa")
    await ask(client, "POST", "/api/people", json={"person": "u-usa", "level": "user", "before": None})
    [f] = await listed(client, who("usa"))  # can see it
    files = {"files": [{k: f[k] for k in ("path", "version")}], "confirmed": 1}
    for path in ("/api/repairs", "/api/problems/trash", "/api/replacements"):
        assert (await ask(client, "POST", path, who("usa"), json=files))[0] == 403
    assert (await ask(client, "GET", "/api/problems", USER))[0] == 403


async def test_nothing_out_of_the_library_nor_of_what_is_wrong(client, bench, root, disc, tmp_path):  # noqa: F811
    (tmp_path / "fuera.m4a").write_bytes(b"")
    (root / "enlace.m4a").symlink_to(tmp_path / "fuera.m4a")
    (root / ".oculta.m4a").write_bytes(b"")
    (root / "foto.jpg").write_bytes(b"")
    good = {"path": f"{ALBUM}/01.m4a", "version": problems.seen(bench.library, f"{ALBUM}/01.m4a")}
    before = tree_state(root)
    for path in ("/api/repairs", "/api/problems/trash"):
        assert (await ask(client, "POST", path, json={"files": [good], "confirmed": 1}))[0] == 409
        for rel in ("../fuera.m4a", "enlace.m4a", ".oculta.m4a", "foto.jpg", f"{ALBUM}/no.m4a", f"{ALBUM}/../01.m4a"):
            assert (await ask(client, "POST", path, json={"files": [{"path": rel, "version": "0-0"}], "confirmed": 1}))[0] == 400, rel
    bench.run()
    assert tree_state(root) == before


async def test_without_the_library_nothing_is_done(client, bench, root, disc):  # noqa: F811
    batch, [f] = await repair(client, bench)
    root.rename(root.with_name("otra"))
    bench.worker.step()
    assert (await ask(client, "GET", "/api/problems"))[0] == 503
    assert (await ask(client, "POST", f"/api/repairs/{batch}/accept", json={"files": [f["id"]]}))[0] == 503
    bench.store.set_meta("check", True)
    bench.worker.step()
    assert bench.store.count_problems() == 1 and not root.exists()


async def test_a_song_sounds_whatever_its_name_says(client, bench, root, tones, disc):  # noqa: F811
    with_name(disc / "04.m4a", tones, "mp3_v24")
    r = await client.get("/api/listen", params={"path": f"{ALBUM}/04.m4a"}, headers=USER)
    assert r.status == 200 and r.headers["Content-Type"] == "audio/mpeg"


async def test_playlists_know_that_its_name_has_changed(client, bench, root, tones, disc):  # noqa: F811
    from mlm.music_assistant import MusicAssistant
    with_name(disc / "04.m4a", tones, "mp3_v24")
    bench.store.set_meta("refresh", True)
    bench.run()
    seen = bench.store.last_history()
    for path in (f"{ALBUM}/04.m4a", f"{ALBUM}/03 Rota.m4a"):  # the other one keeps its name
        batch, [f] = await repair(client, bench, path)
        _, [edit] = await accept(client, bench, batch, f)
        if "04" in path:
            changed = edit
    there = MusicAssistant(bench.store, "http://x", "x")
    assert there.moves(seen)[1] == [(f"{ALBUM}/04.m4a", f"{ALBUM}/04.mp3")]
    await undo(client, bench, changed)
    assert there.moves(seen)[1][-1] == (f"{ALBUM}/04.mp3", f"{ALBUM}/04.m4a")


# --- What an independent review found

@pytest.mark.parametrize("times", [1, 2, 3])
async def test_a_folder_that_cannot_be_taken_away_loses_nothing(client, bench, root, disc, monkeypatch, times):  # noqa: F811
    path = disc / "03 Rota.m4a"
    original, real, left = path.read_bytes(), guard.OpenLibrary.rmdir_if_empty, [times]

    def refuse(self, rel):
        if rel.startswith(index.TEMP_PREFIX) and left[0]:
            left[0] -= 1
            raise PermissionError(13, "denegado", rel)
        return real(self, rel)
    monkeypatch.setattr(guard.OpenLibrary, "rmdir_if_empty", refuse)
    batch, [f] = await repair(client, bench)
    _, [edit] = await accept(client, bench, batch, f)
    assert edit["state"] == "done" and problems.look(bench.library, f"{ALBUM}/03 Rota.m4a") is None
    assert original in {p.read_bytes() for p in (root / "_papelera").rglob("*") if p.is_file()}
    await undo(client, bench, edit)
    assert path.read_bytes() == original


async def test_going_back_after_cuts_never_takes_the_original_for_the_new_one(client, bench, root, disc, monkeypatch):  # noqa: F811
    """The new one cannot be put in its place, and besides the application is cut at any moment of going back."""
    path = disc / "03 Rota.m4a"
    original, real = path.read_bytes(), guard.OpenLibrary.rename_new

    def refuse(self, old, new):
        if old.startswith(index.TEMP_PREFIX):
            raise PermissionError(13, "denegado", old)
        return real(self, old, new)
    monkeypatch.setattr(guard.OpenLibrary, "rename_new", refuse)
    for n in range(80):
        batch, [f] = await repair(client, bench)
        await ask(client, "POST", f"/api/repairs/{batch}/accept", json={"files": [f["id"]]})
        cut = bench.crash_at(n)
        assert original in {p.read_bytes() for p in root.rglob("*") if p.is_file()}
        bench.run()
        assert path.read_bytes() == original and not bench.store.pending()
        if not cut:
            break
    assert n > 5 and not cut


def spoil(path):
    """Its tags cannot be read any more, and its sound can."""
    data = path.read_bytes()
    at = data.index(b"\xa9nam")
    path.write_bytes(data[:at - 4] + b"\xff\xff\xff\xf0" + data[at:])


async def test_what_was_known_of_a_song_is_not_forgotten(client, bench, root, tones, disc):  # noqa: F811
    """Neither by reading the library again nor by undoing."""
    path = samples.make("aac", disc / "04", tones, seconds=2, title="Con datos", track=4, album="Disco", artist="Grupo", albumartist="Grupo")
    bench.store.set_meta("refresh", True)
    bench.run()
    spoil(path)
    for _ in range(2):
        bench.store.set_meta("refresh", True)
        bench.run()
    for _ in range(2):
        batch, [f] = await repair(client, bench, f"{ALBUM}/04.m4a")
        assert f["partial"] and {"title", "artist", "album"} <= set(f["filled"]), f
        assert (await ask(client, "POST", f"/api/repairs/{batch}/accept", json={"files": [f["id"]]}))[0] == 409  # not without saying yes
        _, [edit] = await accept(client, bench, batch, f, sure=True)
        now = tags.read_fields(path)
        assert (now["title"], now["artist"], now["album"], now["track"]) == ("Con datos", "Grupo", "Disco", 4)
        await undo(client, bench, edit)


async def test_its_chapters_are_not_lost_in_silence(client, bench, root, disc, tmp_path):  # noqa: F811
    marks = tmp_path / "marks"
    marks.write_text(";FFMETADATA1\ntitle=Con partes\n[CHAPTER]\nTIMEBASE=1/1\nSTART=0\nEND=1\ntitle=Una\n[CHAPTER]\nTIMEBASE=1/1\nSTART=1\nEND=2\ntitle=Dos\n")
    ffmpeg("-f", "lavfi", "-i", "sine=duration=2", "-i", marks, "-map_metadata", "1", "-c:a", "aac", "-f", "mp4", disc / "05.m4a")
    with open(disc / "05.m4a", "ab") as f:
        f.write(b"sobra" * 20)
    bench.store.set_meta("refresh", True)
    bench.run()
    _, [f] = await repair(client, bench, f"{ALBUM}/05.m4a")
    assert f["state"] == "ready" and f["lost_marks"], f


async def test_an_uploaded_one_does_not_keep_who_it_was(client, bench, root, tones, disc, tmp_path):  # noqa: F811
    good = samples.make("aac", tmp_path / "buena", tones, seconds=3, title="Otra", album="Otro", artist="Otro")
    ident = "11111111-1111-1111-1111-111111111111"
    tags.apply_changes(good, {"artists": ["Otro", "Mas"], "mb_albumid": ident, "mb_artistids": [ident], "artist_sort": "Otro, El"})
    [f] = await listed(client)
    _, batch = await send(client, f["path"], f["version"], good.read_bytes(), "buena.m4a")
    bench.run()
    [f] = (await ask(client, "GET", f"/api/repairs/{batch}"))[1]["files"]
    await accept(client, bench, batch, f, sure=True)
    now = tags.read_fields(disc / "03 Rota.m4a")
    assert now["artist"] == "Grupo" and not any(now[k] for k in ("artists", "mb_albumid", "mb_artistids", "artist_sort")), now


async def test_odd_files_do_not_stop_the_check(client, bench, root, disc):  # noqa: F811
    for n in range(3, 10):
        (disc / f"9{n}.mp3").write_bytes(b"ID3\4\0\0\0\0\0"[:n])
    (disc / "zz.m4a").touch()
    with open(os.fsencode(str(disc)) + b"/\xff.mp3", "wb"):
        pass
    bench.store.set_meta("refresh", True)
    bench.run()
    there = {f["path"].rpartition("/")[2] for f in await listed(client)}
    assert {"zz.m4a", *(f"9{n}.mp3" for n in range(3, 10))} <= there and not bench.store.meta("check") and not bench.store.meta("checking")


async def test_they_are_looked_for_after_updating(client, bench, root, disc):  # noqa: F811
    """Without waiting for somebody to read the library again."""
    with bench.store.change() as db:
        db.execute("DELETE FROM checked")
        db.execute("DELETE FROM meta WHERE key IN ('check', 'checking')")
    assert (await ask(client, "GET", "/api/problems"))[1] == {"files": [], "checking": True}
    bench.run()
    assert [f["path"] for f in await listed(client)] == [f"{ALBUM}/03 Rota.m4a"]


async def test_what_is_moved_during_the_check_is_found(bench, root, disc, monkeypatch):
    (root / "Z").mkdir()
    (root / "Z/mala.m4a").touch()
    bench.store.set_meta("check", True)
    real = problems.look

    def look(library, rel):
        if rel == f"{ALBUM}/01.m4a" and (root / "Z").exists():
            (root / "Z").rename(root / "Y")
            bench.store.set_meta("check", True)
        return real(library, rel)
    bench.store.forget_checked([f"{ALBUM}/01.m4a"])
    monkeypatch.setattr(problems, "look", look)
    bench.run()
    assert "Y/mala.m4a" in bench.store.problems() and "Z/mala.m4a" not in bench.store.problems()


async def test_what_cannot_be_edited_by_its_kind_is_not_a_problem(client, bench, root, disc):  # noqa: F811
    ffmpeg("-f", "lavfi", "-i", "sine=duration=2", "-c:a", "libvorbis", "-f", "ogg", disc / "05.mp3")
    bench.store.set_meta("refresh", True)
    bench.run()
    batch, [f] = await repair(client, bench, f"{ALBUM}/05.mp3")
    await accept(client, bench, batch, f)
    assert (disc / "05.ogg").exists() and not [p for p in bench.store.problems() if "05" in p]


async def test_a_repair_that_stops_the_application_is_left(client, bench, root, disc, monkeypatch):  # noqa: F811
    from mlm import repair as mending

    def die(*args):
        raise KeyboardInterrupt
    monkeypatch.setattr(mending, "prepare", die)
    [f] = await listed(client)
    _, made = await ask(client, "POST", "/api/repairs", json={"files": [{k: f[k] for k in ("path", "version")}]})
    for _ in range(3):
        with pytest.raises(KeyboardInterrupt):
            bench.run()
    bench.run()
    [f] = (await ask(client, "GET", f"/api/repairs/{made['id']}"))[1]["files"]
    assert (f["state"], f["reason"]) == ("failed", "failed")


async def test_the_others_keep_their_release(client, bench, root, disc):  # noqa: F811
    ident = "11111111-1111-1111-1111-111111111111"
    for n in (1, 2):
        tags.apply_changes(disc / f"0{n}.m4a", {"mb_albumid": ident})
    bench.store.set_meta("refresh", True)
    bench.run()
    got = (await ask(client, "GET", f"/api/editable?album={album(bench)}"))[1]
    status, _ = await ask(client, "POST", "/api/edits", json={"fields": {"album": "Con otro nombre"}, "songs": [{k: x[k] for k in ("path", "version")} for x in got["songs"]]})
    bench.run()
    now = tags.read_fields(disc / "01.m4a")
    assert status == 200 and (now["album"], now["mb_albumid"]) == ("Con otro nombre", ident)


def test_ffmpeg_can_reach_where_it_works():
    """Its AppArmor profile only lets it see some folders."""
    profile = (Path(__file__).parents[1] / "apparmor.txt").read_text().partition("profile media")[2]
    assert all(f"/data/{name}/** rw," in profile for name in ("staging", "images", "convert", "repairs"))
