"""What is being saved cannot be edited, by anybody, until it ends."""

import pytest

import samples
from mlm import index
from mlm.store import Busy
from test_web import WRITE, ask, client  # noqa: F401


@pytest.fixture
def two(bench):
    for n in (1, 2):
        bench.import_as_is(samples.simple_album(n))
    return bench


async def opened(client, album):  # noqa: F811
    return await ask(client, "GET", f"/api/editable?album={album}")


async def change(client, songs, year=1999):  # noqa: F811
    return await ask(client, "POST", "/api/edits", json={"fields": {"year": year}, "songs": [{k: s[k] for k in ("path", "version")} for s in songs]})


async def test_an_album_that_is_being_saved_is_locked(client, two):  # noqa: F811
    songs = (await opened(client, 1))[1]["songs"]
    status, made = await change(client, songs[:1])
    assert status == 200
    ref = f"cambio/{made['id']}"
    # Also the other song of the album, from another session and with the page already open.
    for status, got in (await opened(client, 1), await change(client, songs[1:]), await change(client, songs)):
        assert status == 409 and got["saving"] == ref
    listed = {a["id"]: a["saving"] for a in (await ask(client, "GET", "/api/albums"))[1]["albums"]}
    assert listed == {1: ref, 2: None} and (await ask(client, "GET", "/api/albums/1"))[1]["saving"] == ref
    assert (await opened(client, 2))[0] == 200
    pending = (await ask(client, "GET", "/api/queue"))[1]
    assert [(p["ref"], p["kind"], p["state"]) for p in pending["now"]] == [(ref, "edit", "queued")]
    two.run()
    assert (await opened(client, 1))[0] == 200 and not (await ask(client, "GET", "/api/queue"))[1]["now"]
    assert (await ask(client, "GET", "/api/albums/1"))[1]["saving"] is None
    # While it is being undone too.
    assert (await ask(client, "POST", f"/api/edits/{made['id']}/undo"))[0] == 200
    assert (await opened(client, 1))[0] == 409


async def test_folders_and_editions_too(client, two):  # noqa: F811
    songs = (await opened(client, 1))[1]["songs"]
    _, looked = await ask(client, "GET", "/api/folders/look?action=delete&path=Grupo 1")
    body = {"action": "delete", "path": "Grupo 1", "version": looked["version"]}
    status, made = await ask(client, "POST", "/api/folders", json=body)
    assert status == 200
    assert (await change(client, songs))[1]["saving"] == f"cambio/{made['id']}"
    assert (await ask(client, "POST", "/api/folders", json=body))[0] == 409
    two.run()
    assert not index.songs_of(two.data_dir, album=1)


async def test_moving_a_folder_waits_for_the_edits_inside(client, two):  # noqa: F811
    await change(client, (await opened(client, 1))[1]["songs"])
    _, looked = await ask(client, "GET", "/api/folders/look?action=move&path=Grupo 1&to=Otro")
    assert (await ask(client, "POST", "/api/folders", json={"action": "move", "path": "Grupo 1", "to": "Otro", "version": looked["version"]}))[0] == 409


def test_the_check_and_the_note_go_together(two):
    """Two people at the same time: only one gets in."""
    from concurrent.futures import ThreadPoolExecutor
    path = index.songs_of(two.data_dir, album=1)[0]["path"]

    def ask_for(n):
        try:
            two.store.create_edit(two.store.new_id(), f"u{n}", "P", "x", {"songs": [{"path": path, "version": "x"}]}, wanted={path})
            return True
        except Busy:
            return False
    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(ask_for, range(8))) == 1


def test_an_undone_import_and_somebody_stopped(two):
    store = two.store
    ident = store.imports(("done",))[0]["id"]
    assert store.request_undo(ident, two.get(ident)["version"], "u1", "P")
    path = index.songs_of(two.data_dir, album=2)[0]["path"]
    with pytest.raises(Busy), store.change() as db:
        store.free({path}, db)
    other = index.songs_of(two.data_dir, album=1)[0]["path"]
    store.create_edit(store.new_id(), "u9", "P", "x", {"songs": [{"path": other, "version": "x"}]})
    store.set_meta("brakes", {"u9": {"name": "P", "at": 0, "files": 1, "gone": 0}})
    with store.change() as db:
        store.free({other}, db)  # it may wait for days: it does not lock the album
