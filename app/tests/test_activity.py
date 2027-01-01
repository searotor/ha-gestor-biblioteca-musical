"""The queue that everybody sees: what is being done, in the order in which it will really be done."""

import time

import pytest

import samples
from test_people import give, who
from test_web import ADMIN, WRITE, ask, client  # noqa: F401


@pytest.fixture
def three(bench):
    for n in (1, 2, 3):
        bench.import_as_is(samples.simple_album(n))
    return bench


async def queue(client, headers=ADMIN):  # noqa: F811
    status, got = await ask(client, "GET", "/api/queue", headers)
    assert status == 200
    return got


async def songs(client, album):  # noqa: F811
    return (await ask(client, "GET", f"/api/editable?album={album}", ADMIN))[1]["songs"]


async def edit(client, album, headers=WRITE, **fields):  # noqa: F811
    status, made = await ask(client, "POST", "/api/edits", headers, json={"fields": fields, "songs": [{k: s[k] for k in ("path", "version")} for s in await songs(client, album)]})
    assert status == 200, made
    return f"cambio/{made['id']}"


async def genre(client, bench):  # noqa: F811
    """Two albums of a genre, renamed: one change of several parts."""
    for n in (1, 2):
        await edit(client, n, genres="Classical")
    bench.run()
    status, made = await ask(client, "POST", "/api/genres/change", WRITE, json={"names": ["Classical"], "to": "Clásica", "confirmed": len(await songs(client, 1)) + len(await songs(client, 2))})
    assert status == 200, made
    return f"generos/{made['id']}"


async def test_a_long_change_counts_once_and_the_short_one_goes_first(client, three):  # noqa: F811
    assert (await queue(client))["now"] == []
    long = await genre(client, three)
    now = (await queue(client))["now"]
    assert [(c["ref"], c["done"], c["total"], c["unit"], c["begun"]) for c in now] == [(long, 0, 2, "album", False)] and now[0]["current"]
    assert three.worker.step()
    now = (await queue(client))["now"]
    assert [(c["ref"], c["done"], c["total"], c["begun"]) for c in now] == [(long, 1, 2, True)]
    # Asked later, but it does not wait for the rest of the long one: that is what the worker does.
    short = await edit(client, 3, year=1999)
    assert [(c["ref"], c["begun"]) for c in (await queue(client))["now"]] == [(short, False), (long, True)]
    assert three.worker.step()
    got = await queue(client)
    assert [c["ref"] for c in got["now"]] == [long] and got["now"][0]["done"] == 1
    assert (got["recent"][0]["ref"], got["recent"][0]["action"], got["recent"][0]["mine"]) == (short, "edited", True)
    three.run()
    got = await queue(client)
    assert got["now"] == [] and [r["ref"] for r in got["recent"][:2]] == [long, short] and got["last"] == got["recent"][0]["id"]


async def test_what_has_ended_long_ago_is_only_in_the_history(client, three):  # noqa: F811
    await edit(client, 3, year=1999)
    three.run()
    assert (await queue(client))["recent"]
    with three.store.change() as db:
        db.execute("UPDATE history SET at=at-3600")
    got = await queue(client)
    assert got["recent"] == [] and got["last"] > 0


async def test_what_has_nothing_to_do_with_the_queue_is_not_in_it(client, three):  # noqa: F811
    await give(client, "usa", "user")
    assert not [r for r in (await queue(client))["recent"] if r["action"] == "level"]
    three.upload_album(samples.simple_album(5))  # it is in «Añadir», waiting to be identified or for a person
    assert (await queue(client))["now"] == []


async def test_an_error_says_why_and_stays(client, three):  # noqa: F811
    ref = await edit(client, 3, year=1999)
    three.store.update_edit(ref.split("/")[1], reason="library_down", not_before=time.time() + 60)
    now = (await queue(client))["now"]
    assert [(c["ref"], c["blocked"], c["reason"]) for c in now] == [(ref, True, "library_down")]


async def test_what_could_not_be_done_is_told_to_who_asked_it(client, three):  # noqa: F811
    await ask(client, "GET", "/api/status", who("usa"))
    ref = await edit(client, 3, year=1999)
    three.worker._edit_failed(three.store.get_edit(ref.split("/")[1]), "changed")
    got = await queue(client)
    assert got["now"] == [] and [(f["ref"], f["action"]) for f in got["failed"]] == [(ref, "edit_failed")]
    assert (await queue(client, who("usa")))["failed"] == []


async def test_copies_and_readings(client, three):  # noqa: F811
    store = three.store
    copy = store.create_job("copy", "running", None, "Automática", "Copia completa", {"type": "full", "progress": {"done": 30, "size": 120, "left": 4}})
    light = store.create_job("copy", "queued", "u", "Persona", "Copia ligera", {"type": "light"})
    store.set_meta("refresh", True)
    now = (await queue(client))["now"]
    assert [(c["kind"], c["begun"], c["done"], c["total"], c["unit"]) for c in now] == [("read", False, None, None, "file"), ("copy", True, 30, 120, "byte"), ("copy", False, None, None, "file")]
    store.set_meta("refresh", False)
    store.set_meta("indexing", {"done": 5, "total": 50})
    short = await edit(client, 3, year=1999)
    now = (await queue(client))["now"]
    assert [(c["kind"], c["done"], c["total"]) for c in now[:1]] == [("read", 5, 50)] and now[1]["ref"] == short
    store.update_job(copy, message="No hay sitio", not_before=time.time() + 60)
    assert [c["blocked"] for c in (await queue(client))["now"] if c["kind"] == "copy"] == [True, False]
    store.update_job(copy, state="failed")
    store.update_job(light, state="done")
    assert not [c for c in (await queue(client))["now"] if c["kind"] == "copy"]


async def test_a_restoration_is_one_change_also_between_its_parts(client, three):  # noqa: F811
    job = three.store.create_job("restore", "restoring", "u", "Persona", "Copia completa", {"progress": {"done": 1, "total": 3}})
    for part in (False, True):
        if part:
            with three.store.change() as db:
                three.store.create_edit(three.store.new_id(), "u", "Persona", "Grupo", {"kind": "restore", "job": job, "batch": 1, "paths": ["a.flac"]}, db)
        now = (await queue(client))["now"]
        assert [(c["ref"], c["kind"], c["title"], c["done"], c["total"], c["begun"]) for c in now] == [(f"restauracion/{job}", "restore", "Copia completa", 1, 3, True)]


async def test_who_looks_sees_the_queue_without_ways_in(client, three):  # noqa: F811
    await ask(client, "GET", "/api/status", who("mira"))
    long = await genre(client, three)
    three.store.create_job("copy", "queued", None, "Automática", "Copia completa", {"type": "full"})
    short = await edit(client, 3, year=1999)
    assert [c["ref"] for c in (await queue(client))["now"]] == [short, long, "copias"]
    assert [c["ref"] for c in (await queue(client, who("mira")))["now"]] == [short, None, None]
    three.run()
    recent = (await queue(client, who("mira")))["recent"]
    assert recent and not any(r["mine"] for r in recent) and long not in [r["ref"] for r in recent]
    assert not any("user" in r for r in recent)


async def test_what_the_brake_has_stopped_is_told_to_who_it_concerns(client, three):  # noqa: F811
    for name in ("usa", "otra"):
        await ask(client, "GET", "/api/status", who(name))
        assert await give(client, name, "user") == 200
    ref = await edit(client, 3, headers=who("usa"), year=1999)
    user = three.store.get_edit(ref.split("/")[1])["user"]
    three.store.set_meta("brakes", {user: {"name": "usa", "at": time.time()}})
    for headers in (ADMIN, who("usa")):
        assert [(c["ref"], c["held"], c["blocked"]) for c in (await queue(client, headers))["now"]] == [(ref, True, True)]
    assert (await queue(client, who("otra")))["now"] == []


async def test_what_could_not_be_undone_is_told(client, three):  # noqa: F811
    """The history says nothing of it, so the queue looks as if all had gone well."""
    ref = await edit(client, 3, year=1999)
    three.run()
    path = three.root / (await songs(client, 3))[0]["path"]
    assert (await ask(client, "POST", f"/api/edits/{ref.split('/')[1]}/undo", WRITE))[0] == 200
    path.write_bytes(path.read_bytes() + b"x")
    before = (await queue(client))["last"]
    three.run()
    got = await queue(client)
    assert got["now"] == [] and got["last"] == before
    assert [(f["ref"], f["action"], f["outcome"], f["reason"]) for f in got["failed"]] == [(ref, "undo_failed", "failed", "changed_since")]
    await ask(client, "GET", "/api/status", who("mira"))
    assert (await queue(client, who("mira")))["failed"] == []


async def test_half_done_is_not_done_and_cancelled_is_not_a_failure(client, three):  # noqa: F811
    ident = (await genre(client, three)).split("/")[1]
    parts = three.store.group(ident)
    three.store.update_edit(parts[0]["id"], state="failed", reason="changed")
    three.run()
    got = await queue(client)
    assert [(r["action"], r["outcome"], r["detail"]) for r in got["failed"]] == [("genre_changed", "partial", "1 de 2 álbumes")] == [
        (r["action"], r["outcome"], r["detail"]) for r in got["recent"][:1]]
    # Undoing it has one part, not two: the other one was never done.
    assert (await ask(client, "POST", f"/api/genres/changes/{ident}/undo", WRITE))[0] == 200
    assert [(c["done"], c["total"], c["state"]) for c in (await queue(client))["now"]] == [(0, 1, "undoing")]
    three.run()
    assert (await queue(client))["recent"][0]["outcome"] == "done"


async def test_cancelling_is_what_the_person_wanted(client, three):  # noqa: F811
    ident = (await genre(client, three)).split("/")[1]
    assert (await ask(client, "POST", f"/api/genres/changes/{ident}/cancel", WRITE))[0] == 200
    got = await queue(client)
    assert got["now"] == got["failed"] == [] and got["recent"][0]["outcome"] == "cancelled"


async def test_between_two_parts_of_a_restoration_the_rest_goes_first(client, three):  # noqa: F811
    done = []
    job = three.store.create_job("restore", "restoring", "u", "Persona", "Copia", {"progress": {"done": 0, "total": 3}, "next": 0})
    three.worker.jobs._restore = lambda *a: done.append(f"restauracion/{job}")
    short = await edit(client, 3, year=1999)
    said = [c["ref"] for c in (await queue(client))["now"]]
    run = three.worker.editor.run
    three.worker.editor.run = lambda e: (done.append(f"cambio/{e['id']}"), run(e))
    three.worker.step()
    three.worker.step()
    assert said == done == [short, f"restauracion/{job}"]


async def test_a_restoration_stops_with_its_part(client, three):  # noqa: F811
    job, part = three.store.create_job("restore", "restoring", "u", "Persona", "Copia", {"progress": {"done": 1, "total": 3}}), three.store.new_id()
    three.store.create_edit(part, "u", "Persona", "Grupo", {"kind": "restore", "job": job, "batch": 1, "paths": ["a.flac"]})
    three.store.update_edit(part, reason="library_down", not_before=time.time() + 60)
    assert [(c["blocked"], c["reason"]) for c in (await queue(client))["now"]] == [(True, "library_down")]
    three.store.update_edit(part, state="done", reason=None)
    three.store.update_job(job, state="undoing", data={"undone_by": ["v", "Otra"], "tried": []})
    assert [(c["user_name"], c["done"], c["total"]) for c in (await queue(client))["now"]] == [("Otra", 0, 1)]


async def test_what_a_copy_says_is_only_for_who_manages(client, three):  # noqa: F811
    await ask(client, "GET", "/api/status", who("mira"))
    three.store.create_job("copy", "queued", None, "Automática", "Copia completa", {"type": "full"})
    three.store.update_job(three.store.jobs("copy")[0]["id"], message="Falta la carpeta tal")
    three.store.log(None, "Automática", "copy_failed", "Copia completa", "Falta la carpeta tal")
    assert "carpeta tal" in str(await queue(client)) and "carpeta tal" not in str(await queue(client, who("mira")))


def test_a_slow_reader_does_not_make_the_library_be_read_again(three):
    """With many screens open, the index may be busy for longer than beets waits by itself."""
    import sqlite3
    import threading

    from mlm import index
    path = index.albums(three.data_dir)[0]
    files = [s["path"] for s in index.songs_of(three.data_dir, album=path["id"])]
    reader = sqlite3.connect(index.path_of(three.data_dir), check_same_thread=False)
    reader.execute("BEGIN")
    reader.execute("SELECT count(*) FROM items").fetchone()
    threading.Timer(6, reader.close).start()
    index.keep_up(three.store, index.reread, three.library, three.data_dir, files)
    assert not three.store.meta("refresh")


# --- An error that does not matter any more

async def failed(client, headers=ADMIN):  # noqa: F811
    return [f["ref"] for f in (await queue(client, headers))["failed"]]


def fail_next(three, ref, reason="changed"):
    three.worker._edit_failed(three.store.get_edit(ref.split("/")[1]), reason)


@pytest.mark.parametrize("tracks", [2, 20])  # with many songs the request of what has failed is cut short
async def test_an_edit_that_goes_well_later_takes_the_warning_away(client, bench, tracks):  # noqa: F811
    for n in (1, 2):
        bench.import_as_is(samples.simple_album(n, tracks))
    ref = await edit(client, 1, year=1999)
    fail_next(bench, ref)
    assert await failed(client) == [ref]
    await edit(client, 2, year=1999)
    bench.run()
    assert await failed(client) == [ref]  # it was another album
    await edit(client, 1, year=1999)
    assert await failed(client) == [ref]  # not yet
    bench.run()
    got = await queue(client)
    assert got["failed"] == [] and ref not in [r["ref"] for r in got["recent"]]
    assert ref in [h["ref"] for h in bench.store.history()]


async def test_half_of_the_songs_is_not_enough(client, three):  # noqa: F811
    ref = await edit(client, 1, year=1999)
    fail_next(three, ref)
    for some in ((0, 1), (1, None)):
        there = await songs(client, 1)
        assert await failed(client) == [ref]
        status, _ = await ask(client, "POST", "/api/edits", WRITE, json={"fields": {"year": 1999}, "songs": [{k: s[k] for k in ("path", "version")} for s in there[slice(*some)]]})
        assert status == 200
        three.run()
    assert await failed(client) == []


async def test_a_conversion_that_goes_well_later(client, bench, root):  # noqa: F811
    from test_convert import ask_for, make
    for name in ("a.wav", "d.ogg"):
        make(root / "Otros" / name)
    bench.run()
    _, made = await ask_for(client)
    for e in bench.store.group(made["id"]):
        bench.worker._edit_failed(e, "failed")
    ref = f"conversion/{made['id']}"
    assert await failed(client) == [ref]
    assert (await ask_for(client, "Otros/a.wav"))[0] == 200
    bench.run()
    assert await failed(client) == [ref]  # the other one is still to be done
    assert (await ask_for(client, "Otros/d.ogg"))[0] == 200
    bench.run()
    assert await failed(client) == []


async def test_what_is_not_there_any_more_does_not_matter(client, three, root):  # noqa: F811
    from test_folders import act
    ref = await edit(client, 1, year=1999)
    fail_next(three, ref)
    aside = root.with_name("aside")
    root.rename(aside)  # a library that is not there says nothing of its files
    assert await failed(client) == [ref]
    aside.rename(root)
    assert await failed(client) == [ref]
    act(three, "delete", "Grupo 1/Disco 1")
    assert await failed(client) == []


async def test_accepted_by_who_asked_it(client, three):  # noqa: F811
    await ask(client, "GET", "/api/status", who("usa"))
    await give(client, "usa", "user")
    refs = []
    for n in (1, 2, 3):
        refs.append(await edit(client, n, year=1999))
        fail_next(three, refs[-1])
    got = await queue(client)
    assert [f["ref"] for f in got["failed"]] == refs[::-1] and got["seen"] == 0
    assert (await ask(client, "POST", "/api/queue/seen", WRITE, json={"at": got["failed"][0]["at"]}))[0] == 200
    got = await queue(client)
    assert got["seen"] == got["failed"][0]["at"] and (await queue(client, who("usa")))["seen"] == 0
    keys = [f["key"] for f in got["failed"]]
    # Nobody accepts for another one, nor what does not exist.
    assert (await ask(client, "POST", "/api/queue/accept", who("usa"), json={"keys": keys}))[0] == 200
    assert (await ask(client, "POST", "/api/queue/accept", WRITE, json={"keys": ["h999999", "seen"]}))[0] == 200
    assert len(await failed(client)) == 3
    before = three.store.history()
    assert (await ask(client, "POST", "/api/queue/accept", WRITE, json={"keys": keys[:1]}))[0] == 200
    assert await failed(client) == refs[1::-1]
    assert (await ask(client, "POST", "/api/queue/accept", WRITE, json={"keys": keys}))[0] == 200
    got = await queue(client)
    assert got["failed"] == [] and not [r for r in got["recent"] if r["ref"] in refs] and three.store.history() == before
    # A new one is told.
    ref = await edit(client, 1, year=2001)
    fail_next(three, ref)
    assert await failed(client) == [ref] and (await queue(client))["failed"][0]["at"] > got["seen"]


@pytest.mark.parametrize("path,body", [("seen", {}), ("seen", {"at": True}), ("seen", {"at": -1}), ("seen", {"at": 1e300}), ("accept", {}), ("accept", {"keys": None}), ("accept", {"keys": "h1"}), ("accept", {"keys": [1]})])
async def test_what_is_not_a_request(client, path, body):  # noqa: F811
    assert (await ask(client, "POST", f"/api/queue/{path}", WRITE, json=body))[0] == 400


async def test_everybody_sees_the_last_album(client, three):  # noqa: F811
    await ask(client, "GET", "/api/status", who("mira"))
    got = (await ask(client, "GET", "/api/status", who("mira")))[1]["latest"]
    assert (got["album"], got["albumartist"]) == ("Disco 3", "Grupo 3")
    assert [a["album"] for a in (await ask(client, "GET", "/api/albums?order=nuevos", who("mira")))[1]["albums"]] == ["Disco 3", "Disco 2", "Disco 1"]


async def test_another_change_of_the_same_songs_is_not_this_one(client, three):  # noqa: F811
    ref = await edit(client, 1, year=1999, genres="Rock")
    fail_next(three, ref)
    await edit(client, 1, genres="Rock")
    three.run()
    assert await failed(client) == [ref]
    await edit(client, 1, year=2000, genres="Rock", composer="X")
    three.run()
    assert await failed(client) == []


async def test_moved_is_not_solved(client, three):  # noqa: F811
    """It is looked for with the name that it has now."""
    from test_folders import act, undo
    ref = await edit(client, 1, year=1999)
    fail_next(three, ref)
    moved = act(three, "move", "Grupo 1", "Los uno")
    assert await failed(client) == [ref]
    undo(three, moved["id"])
    assert await failed(client) == [ref]
    act(three, "move", "Grupo 1/Disco 1", "Grupo 2/Otro")
    await edit(client, 1, year=1999)
    three.run()
    assert await failed(client) == []


async def test_what_was_not_there_when_it_failed_is_told(client, three, root):  # noqa: F811
    ref = await edit(client, 1, year=1999)
    (root / "Grupo 1/Disco 1").rename(root / "Grupo 1/Por fuera")
    three.run()
    assert await failed(client) == [ref]
