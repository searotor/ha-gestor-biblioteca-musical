"""Since when each album is in the library. Reading everything again, editing or moving do not change it."""

import os
import time

import pytest

import samples
from conftest import tree_state
from mlm import arrived, index
from test_folders import act, better, undo, undo_import

DAY = 86400


def dates(bench):
    return {a["album"]: a["added"] for a in index.albums(bench.data_dir)}


def order(bench, how="nuevos"):
    return [a["album"] for a in index.albums(bench.data_dir, order=how)]


def last(bench):
    found = index.latest(bench.data_dir)
    return found and found["album"]


def older(bench, days):
    """As if all that is known had been noted some days ago."""
    with bench.store.change() as db:
        db.execute("UPDATE arrived SET at=at-?", [days * DAY])


def copied(bench, n, days=0, tracks=2):
    """An album that has been left in the folder by other means."""
    album = samples.simple_album(n, tracks)
    folder = bench.root / album["albumartist"] / album["album"]
    folder.mkdir(parents=True)
    for k, (name, content) in enumerate(samples.album_files(album, bench.tones).items()):
        (folder / name).write_bytes(content)
        os.utime(folder / name, (time.time() - (days - k * 0.1) * DAY,) * 2)
    return folder


def again(bench):
    bench.store.set_meta("refresh", True)
    bench.run()


def test_those_that_were_there_go_by_their_files(bench):
    for n, days in ((1, 30), (2, 400), (3, 5)):
        copied(bench, n, days)
    before = tree_state(bench.root)
    bench.run()
    assert order(bench) == ["Disco 3", "Disco 1", "Disco 2"] and order(bench, "primeros") == ["Disco 2", "Disco 1", "Disco 3"]
    assert dates(bench)["Disco 2"] == pytest.approx(time.time() - 400 * DAY, abs=60)  # the oldest of its files
    assert last(bench) is None and tree_state(bench.root) == before


def test_a_file_without_a_sensible_date(bench):
    folder = copied(bench, 1)
    for f, at in zip(sorted(folder.iterdir()), (0, time.time() + 9 * DAY)):
        os.utime(f, (at, at))
    bench.run()
    assert dates(bench)["Disco 1"] == pytest.approx(time.time(), abs=60)


def test_what_is_left_there_later_is_of_the_day_it_is_found(bench):
    copied(bench, 1, 30)
    bench.run()
    copied(bench, 2, 900)
    again(bench)
    assert order(bench) == ["Disco 2", "Disco 1"] and dates(bench)["Disco 2"] == pytest.approx(time.time(), abs=60)


def test_importing_reading_again_and_undoing(bench):
    copied(bench, 1, 30)
    bench.run()
    bench.import_as_is(samples.simple_album(2))
    older(bench, 3)
    third = bench.import_as_is(samples.simple_album(3))
    before = dates(bench)
    assert order(bench) == ["Disco 3", "Disco 2", "Disco 1"] and last(bench) == "Disco 3"
    again(bench)
    assert dates(bench) == before and last(bench) == "Disco 3"
    undo_import(bench, third)
    bench.run()
    assert last(bench) == "Disco 2" and order(bench) == ["Disco 2", "Disco 1"]


def test_moving_trash_and_back(bench):
    copied(bench, 1, 30)
    bench.run()
    bench.import_as_is(samples.simple_album(2))
    older(bench, 3)
    again(bench)
    before = dates(bench)
    moved = act(bench, "move", "Grupo 2/Disco 2", "Grupo 2/Otro")
    again(bench)
    assert dates(bench) == before and last(bench) == "Disco 2"
    undo(bench, moved["id"])
    gone = act(bench, "delete", "Grupo 2/Disco 2")
    assert last(bench) is None
    again(bench)
    undo(bench, gone["id"])
    assert dates(bench) == before and last(bench) == "Disco 2"


def test_songs_that_come_later_do_not_make_it_new(bench):
    whole = samples.simple_album(1, 4)
    bench.import_as_is({**whole, "tracks": whole["tracks"][:2]})
    older(bench, 9)
    again(bench)
    before = dates(bench)
    ident = bench.upload_album({**whole, "tracks": whole["tracks"][2:]})
    bench.run()
    bench.decide(ident, action="complete", path="Grupo 1/Disco 1")
    bench.run()
    assert bench.get(ident)["state"] == "done" and dates(bench) == before
    again(bench)
    assert dates(bench) == before


def test_a_replacement_is_new_and_the_old_one_comes_back_with_its_date(bench):
    bench.import_as_is(samples.simple_album(1))
    older(bench, 9)
    again(bench)
    before = dates(bench)
    ident = better(bench)
    bench.decide(ident, action="as_is", replace="Grupo 1/Disco 1")
    bench.run()
    assert bench.get(ident)["state"] == "done" and dates(bench)["Disco 1"] == pytest.approx(time.time(), abs=60)
    undo_import(bench, ident)
    bench.run()
    assert dates(bench) == before


def test_updating_from_a_version_that_did_not_note_it(bench):
    """What was imported keeps the day of its import, wherever it is now, and nothing is read again."""
    copied(bench, 1, 30)
    bench.run()
    for n in (2, 3):
        bench.import_as_is(samples.simple_album(n))
    act(bench, "move", "Grupo 2/Disco 2", "Grupo 2/Otro")
    with bench.store.change() as db:
        db.execute("UPDATE imports SET updated=updated-? WHERE title LIKE '%Disco 2%'", [2 * DAY])
        db.execute("UPDATE imports SET updated=updated-? WHERE title LIKE '%Disco 3%'", [7 * DAY])
        db.execute("DROP TABLE arrived")
        db.execute("DROP TABLE arrived_before")
        db.execute("DELETE FROM meta WHERE key='dated'")
    read = bench.store.meta("index")["at"]
    bench.restart()
    bench.run()
    assert order(bench) == ["Disco 2", "Disco 3", "Disco 1"] and last(bench) == "Disco 2"
    assert dates(bench)["Disco 2"] == pytest.approx(time.time() - 2 * DAY, abs=60) and bench.store.meta("index")["at"] == read


def forget(bench):
    """As it is left by a version that did not note it."""
    with bench.store.change() as db:
        db.execute("DROP TABLE arrived")
        db.execute("DROP TABLE arrived_before")
        db.execute("DELETE FROM meta WHERE key='dated'")
    bench.restart()
    bench.run()


def replaced(bench):
    ident = better(bench)
    bench.decide(ident, action="as_is", replace="Grupo 1/Disco 1")
    bench.run()
    assert bench.get(ident)["state"] == "done"
    return ident


@pytest.mark.parametrize("how", ["moved", "twice"])
def test_the_old_date_comes_back_whatever_happens_in_between(bench, how):
    bench.import_as_is(samples.simple_album(1, 3))
    older(bench, 9)
    again(bench)
    before, imports = dates(bench), [replaced(bench)]
    if how == "moved":
        undo(bench, act(bench, "move", "Grupo 1/Disco 1", "Grupo 1/Otro")["id"])
    else:
        imports.append(replaced(bench))
    for ident in imports[::-1]:
        undo_import(bench, ident)
        bench.run()
    assert dates(bench) == before


def test_updating_with_a_replaced_album(bench):
    first = bench.import_as_is(samples.simple_album(1, 3))
    bench.import_as_is(samples.simple_album(2))
    with bench.store.change() as db:
        db.execute("UPDATE imports SET updated=updated-?", [50 * DAY])
        db.execute("UPDATE imports SET updated=updated-? WHERE id=?", [50 * DAY, first])
    second = replaced(bench)
    forget(bench)
    assert last(bench) == "Disco 1" and dates(bench)["Disco 1"] == pytest.approx(time.time(), abs=60)
    undo_import(bench, second)
    bench.run()
    assert dates(bench)["Disco 1"] == pytest.approx(time.time() - 100 * DAY, abs=60) and last(bench) == "Disco 2"


def test_updating_with_something_in_the_trash(bench):
    copied(bench, 1, 30)
    copied(bench, 2, 5)
    bench.run()
    gone = act(bench, "delete", "Grupo 1")
    forget(bench)
    undo(bench, gone["id"])
    assert order(bench) == ["Disco 2", "Disco 1"] and dates(bench)["Disco 1"] == pytest.approx(time.time() - 30 * DAY, abs=60)


def test_what_is_converted_is_still_the_last_import(bench):
    """The new songs take the place of the ones that were imported."""
    bench.import_as_is(samples.simple_album(1))
    bench.import_as_is(samples.simple_album(2))
    before, folder = dates(bench), "Grupo 2/Disco 2"
    old = [f"{folder}/{p.name}" for p in sorted((bench.root / folder).glob("*.flac"))]
    new = [f.replace(".flac", " b.flac") for f in old]
    for a, b in zip(old, new):
        (bench.root / b).write_bytes((bench.root / a).read_bytes())
    index.changed(bench.library, bench.data_dir, [{"path": f, "before": False, "after": True} for f in new])
    for f in old:
        (bench.root / f).unlink()
    index.remove(bench.library, bench.data_dir, old)
    again(bench)
    assert dates(bench) == before and last(bench) == "Disco 2"


def test_nobody_waits_while_the_files_are_looked_at(bench, monkeypatch):
    real = arrived._written

    def written(path, now):
        bench.store.set_meta("alive", now)  # another one can write
        return real(path, now)
    monkeypatch.setattr(arrived, "_written", written)
    copied(bench, 1, 30)
    bench.run()
    assert dates(bench)["Disco 1"] == pytest.approx(time.time() - 30 * DAY, abs=60)


def test_without_the_dates_there_is_still_a_library(bench, monkeypatch):
    def broken(*args):
        raise OSError("x")
    monkeypatch.setattr(arrived, "stamp", broken)
    copied(bench, 1)
    bench.run()
    assert order(bench) == ["Disco 1"] and last(bench) is None
