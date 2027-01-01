"""Rules 1, 3, 4 and 5 while importing."""

import errno
import subprocess
import sys

import pytest

import mb_replay
import samples
from conftest import Bench, names, tree_state
from mlm import guard, identify, index, importer
from mlm.guard import Library, LibraryUnavailable, WriterBusy


def existing(sample):
    for n, variant in enumerate(samples.VARIANTS):
        sample(variant, f"Artista {n}/Álbum {n}/01 Título", artist=f"Artista {n}",
               albumartist=f"Artista {n}", album=f"Álbum {n}")


# --- Rule 1: what was there does not change -------------------------------------------------

def test_importing_twenty_albums_leaves_the_rest_untouched(bench, sample):
    existing(sample)
    (bench.root / "Artista 0" / "notas.txt").write_text("no es música")
    before = tree_state(bench.root, files_only=True)
    done = [bench.import_as_is(samples.simple_album(n), kind=("flac", "mp3", "m4a")[n % 3])
            for n in range(19)]
    clear = {**mb_replay.album("clear"), "tagged": True}
    done.append(bench.upload_album(clear))
    bench.run()
    assert [bench.get(i)["state"] for i in done] == ["done"] * 20
    after = tree_state(bench.root, files_only=True)
    assert {k: after.get(k) for k in before} == before
    assert len(after) == len(before) + 19 * 2 + len(clear["tracks"])


def test_existing_destination_is_never_replaced(bench, root):
    """Not even when the folder appears at the last moment and the index knows nothing."""
    ident = bench.upload_album(samples.simple_album(1))
    bench.run()
    bench.decide(ident, action="as_is")
    target = root / "GRUPO 1" / "disco 1"
    target.mkdir(parents=True)
    (target / "01 Tema 1.flac").write_bytes(b"de otra persona")
    before = tree_state(root)
    bench.run()
    assert bench.get(ident)["state"] == "waiting" and bench.get(ident)["reason"] == "duplicate"
    assert tree_state(root) == before


def test_rename_fails_if_the_destination_exists(root):
    (root / "a").mkdir(), (root / "b").mkdir()
    with Library(root, require_mount=False).opened() as lib:
        with pytest.raises(FileExistsError):
            lib.rename_new("a", "b")


def test_equivalent_names_share_the_artist_folder(bench, root):
    (root / "BEYONCE\u0301").mkdir()  # as a Mac writes it
    album = {**samples.simple_album(1), "albumartist": "Beyonc\u00e9"}
    ident = bench.import_as_is(album)
    assert bench.get(ident)["state"] == "done"
    assert [p.name for p in root.iterdir()] == ["BEYONCE\u0301"]


# --- Rule 3: doubts wait --------------------------------------------------------------------

@pytest.mark.parametrize("name, reason", [
    ("ambiguous", "several_editions"), ("missing", "not_found"),
])
def test_doubtful_matches_wait(bench, root, name, reason):
    ident = bench.upload_album(mb_replay.album(name))
    bench.run()
    item = bench.get(ident)
    assert (item["state"], item["reason"]) == ("waiting", reason)
    assert names(root) == []


def test_low_similarity_waits():
    base = dict(release="x", album="a", artist="b", year=1, country=None, label=None, media=None,
                catalognum=None, disambiguation=None, discs=1, track_count=1, missing=[], extra=[],
                differences=[], compilation=False)
    def why(*pairs):
        return identify.ambiguity([identify.Candidate(similarity=s, **{**base, **kw}) for s, kw in pairs], 0.9)
    assert why((0.95, {})) is None
    assert why((0.9, {}), (0.5, {})) is None
    assert why((0.89, {})) == "low_similarity"
    assert why((0.99, {"missing": ["t"]})) == "tracks_differ"
    assert why((0.99, {"extra": [0]})) == "tracks_differ"
    assert why((0.99, {}), (0.98, {})) == "several_editions"
    assert why() == "not_found"


def test_duplicate_waits_even_with_a_perfect_match(bench, root):
    album = {**mb_replay.album("clear"), "tagged": True}
    first = bench.upload_album(album)
    bench.run()
    assert bench.get(first)["state"] == "done"
    before = tree_state(root)
    second = bench.upload_album(album, kind="mp3")
    bench.run()
    item = bench.get(second)
    assert (item["state"], item["reason"]) == ("waiting", "duplicate")
    found = item["data"]["duplicates"][0]
    assert found["tracks"] == len(album["tracks"]) and found["formats"] == ["FLAC"]
    assert tree_state(root) == before


def test_duplicate_by_name_of_an_album_from_elsewhere(bench, sample, root):
    sample("flac", "raro/x", artist="THE Grúpo 1", albumartist="Grúpo-1", album="DISCO: 1")
    ident = bench.upload_album(samples.simple_album(1))
    bench.run()
    bench.decide(ident, action="as_is")
    bench.run()
    assert bench.get(ident)["reason"] == "duplicate"
    assert names(root) == ["raro/x.flac"]


def test_keep_both_goes_to_another_folder(bench, root):
    bench.import_as_is(samples.simple_album(1))
    before = tree_state(root, files_only=True)
    ident = bench.import_as_is(samples.simple_album(1))
    assert bench.get(ident)["reason"] == "duplicate"
    bench.decide(ident, action="as_is", keep_both=True)
    bench.run()
    assert bench.get(ident)["state"] == "done"
    assert {p.name for p in (root / "Grupo 1").iterdir()} == {"Disco 1", "Disco 1 [2]"}
    after = tree_state(root, files_only=True)
    assert {k: after[k] for k in before} == before


def test_two_uploads_of_the_same_album(bench, root):
    a, b = (bench.upload_album(samples.simple_album(1), user=u) for u in ("u1", "u2"))
    bench.run()
    bench.decide(a, action="as_is"), bench.decide(b, action="as_is")
    bench.run()
    assert (bench.get(a)["state"], bench.get(b)["reason"]) == ("done", "duplicate")
    assert names(root) == ["Grupo 1/Disco 1/01 Tema 1.flac", "Grupo 1/Disco 1/02 Tema 2.flac"]
    # Accepting a duplicate only covers the ones that were on the screen.
    c = bench.upload_album(samples.simple_album(1), user="u3")
    bench.run()
    bench.decide(c, action="as_is"), bench.run()
    bench.decide(b, action="as_is", keep_both=True), bench.decide(c, action="as_is", keep_both=True)
    bench.run()
    assert (bench.get(b)["state"], bench.get(c)["reason"]) == ("done", "duplicate")


def test_a_decided_import_does_not_wait_for_musicbrainz(bench, offline):
    first = bench.upload(samples.album_files(samples.simple_album(1), bench.tones))
    for _ in range(6):
        bench.run(), bench.store.wake(first)
    assert bench.get(first)["reason"] == "service_down"
    second = bench.upload_album(samples.simple_album(2))
    bench.decide(first, action="as_is")
    for _ in range(4):  # one question for each of its two songs, note that it is over, and import
        assert bench.get(first)["state"] == "ready"
        bench.worker.step()
    assert bench.get(first)["state"] == "done" and bench.get(second)["state"] == "queued"


def test_a_decision_on_an_old_screen_is_refused(bench):
    ident = bench.upload_album(samples.simple_album(1))
    bench.run()
    seen = bench.get(ident)["version"]
    assert bench.store.decide(ident, seen, {"action": "as_is"}, "u1", "A")
    assert not bench.store.decide(ident, seen, {"action": "discard"}, "u2", "B")


def test_nothing_is_imported_before_knowing_the_library(bench, monkeypatch, root):
    def broken(*a, **kw):
        raise RuntimeError("beets")
    monkeypatch.setattr(index, "build_index", broken)
    ident = bench.upload_album({**mb_replay.album("clear"), "tagged": True})
    bench.run()
    assert bench.get(ident)["state"] != "done" and names(root) == []


# --- Cuts: an album is there whole or not at all --------------------------------------------

@pytest.mark.parametrize("part", range(4))
def test_kill_at_every_step(tmp_path, tones, part):
    """Importing, then undoing, dying at each step in turn."""
    album = {"album": "Disco", "albumartist": "Grupo", "tracks": [
        {"title": "Uno", "track": 1}, {"title": "Dos", "track": 2}]}
    whole = ["Grupo/Disco/01 Uno.flac", "Grupo/Disco/02 Dos.flac"]
    cuts, n = 0, part
    while True:
        folder = tmp_path / str(n)
        (folder / "library" / "Otro").mkdir(parents=True), (folder / "data").mkdir()
        (folder / "library" / "Otro" / "x.txt").write_text("x")
        bench = Bench(folder / "library", folder / "data", tones)
        ident = bench.upload_album(album)
        bench.run()
        bench.decide(ident, action="as_is")
        cut = bench.crash_at(n)
        visible = [f for f in names(bench.root) if not f.startswith("_mlm-")]
        assert visible in (["Otro/x.txt"], sorted(whole + ["Otro/x.txt"]))
        bench.restart(), bench.run()
        assert bench.get(ident)["state"] == "done"
        assert names(bench.root) == sorted(whole + ["Otro/x.txt"])
        assert not list(bench.root.glob("_mlm-*"))
        assert len(index.albums(bench.data_dir)) == 1

        bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "P")
        cut_undo = bench.crash_at(n)
        bench.restart(), bench.run()
        assert bench.get(ident)["state"] == "waiting"
        assert names(bench.root) == ["Otro/x.txt"] and not (bench.root / "Grupo").exists()
        assert len(list((bench.store.staging(ident) / "in").iterdir())) == 2
        assert index.albums(bench.data_dir) == []
        if not cut and not cut_undo:
            break
        cuts += cut + cut_undo
        n += 4
    assert cuts >= 5


# --- Undo -----------------------------------------------------------------------------------

def test_undo_only_removes_what_it_created(bench, root):
    ident = bench.import_as_is(samples.simple_album(1))
    folder = root / "Grupo 1" / "Disco 1"
    (folder / "nota.txt").write_text("añadida después")
    bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "P")
    bench.run()
    assert names(root) == ["Grupo 1/Disco 1/nota.txt"]


def test_undo_stops_if_a_file_was_changed(bench, root):
    ident = bench.import_as_is(samples.simple_album(1))
    changed = root / "Grupo 1" / "Disco 1" / "02 Tema 2.flac"
    changed.write_bytes(changed.read_bytes() + b"x")
    before = tree_state(root)
    bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "P")
    bench.run()
    assert bench.get(ident)["state"] == "done" and bench.get(ident)["reason"] == "changed_since"
    assert tree_state(root) == before


# --- Rule 4: no library, no writing ---------------------------------------------------------

def mounted_bench(target, data_dir, tones):
    b = Bench(target, data_dir, tones)
    b.library.require_mount = True
    return b


def test_unmounted_library_is_not_written(tmp_path, data_dir, tones, mounted):
    source = tmp_path / "nas"
    source.mkdir()
    target = mounted(source)
    b = mounted_bench(target, data_dir, tones)
    ident = b.upload_album(samples.simple_album(1))
    b.run()
    b.decide(ident, action="as_is")
    subprocess.run(["umount", target], check=True)
    b.run()
    assert b.get(ident)["state"] == "ready"  # it keeps its turn
    assert list(target.iterdir()) == [] and list(source.iterdir()) == []
    assert b.store.meta("library")["ok"] is False
    target.rmdir()
    b.run()
    assert not target.exists()  # never created
    target.mkdir()
    subprocess.run(["mount", "--bind", source, target], check=True)
    b.run()
    assert b.get(ident)["state"] == "done" and len(names(source)) == 2


def test_unmounted_half_way(tmp_path, data_dir, tones, mounted, monkeypatch):
    source = tmp_path / "nas"
    source.mkdir()
    target = mounted(source)
    b = mounted_bench(target, data_dir, tones)
    ident = b.upload_album(samples.simple_album(1))
    b.run()
    b.decide(ident, action="as_is")
    count = [0]

    def step(name):
        if name == "copy":
            count[0] += 1
            if count[0] == 2:
                subprocess.run(["umount", "-l", target], check=True)
    monkeypatch.setattr(guard, "checkpoint", step)
    b.run()
    assert count[0] >= 2 and list(target.iterdir()) == []  # the local disk stays clean
    monkeypatch.undo()
    subprocess.run(["mount", "--bind", source, target], check=True)
    b.restart(), b.run()
    assert b.get(ident)["state"] == "done" and len(names(source)) == 2


def test_read_only_library(tmp_path, data_dir, tones, mounted, sample, root):
    existing(sample)
    target = mounted(root, read_only=True)
    before = tree_state(root)
    b = mounted_bench(target, data_dir, tones)
    ident = b.upload_album(samples.simple_album(1))
    b.run()
    assert len(index.albums(data_dir)) == len(samples.VARIANTS)  # it can be consulted
    b.decide(ident, action="as_is")
    b.run()
    assert b.get(ident)["state"] == "ready" and tree_state(root) == before


def test_full_disk_leaves_nothing_behind(bench, root, monkeypatch):
    ident = bench.upload_album(samples.simple_album(1))
    bench.run()
    bench.decide(ident, action="as_is")

    def step(name):
        if name == "copying":
            raise OSError(errno.ENOSPC, "lleno")
    monkeypatch.setattr(guard, "checkpoint", step)
    bench.run()
    assert bench.get(ident)["reason"] == "no_space" and list(root.iterdir()) == []


# --- Rule 5: a single writer ----------------------------------------------------------------

def test_second_worker_does_not_start(bench):
    with bench.worker.exclusive():
        with pytest.raises(WriterBusy):
            with Bench(bench.root, bench.data_dir, bench.tones).worker.exclusive():
                pass


def test_only_the_worker_can_write():
    """The web part does not even import the code that writes in the library."""
    code = "import sys, mlm.web; print([m for m in sys.modules if m in ('mlm.importer', 'mlm.worker')])"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"
    assert importer


def test_asking_to_read_again_while_reading_is_not_forgotten(bench, root, sample, monkeypatch):
    from mlm import index
    real, times = index.build_index, []

    def meanwhile(*a):
        result = real(*a)
        times.append(1)
        if len(times) == 1:  # somebody adds an album when its folder has already been read, and asks
            sample("flac", "Tarde/Disco/01 Tema", album="Llega tarde")
            bench.store.set_meta("refresh", True)
        return result
    monkeypatch.setattr(index, "build_index", meanwhile)
    bench.run()
    assert len(times) == 2 and [a["album"] for a in index.albums(bench.data_dir)] == ["Llega tarde"]


def test_a_reading_that_was_cut_is_done_again(bench):
    bench.run()
    bench.store.set_meta("indexing", True)
    with bench.worker.exclusive():
        assert bench.store.meta("refresh")
        bench.run()
    assert not bench.store.meta("refresh") and not bench.store.meta("indexing")


def test_it_tells_how_much_it_has_read(bench, sample):
    from mlm import index
    for n in range(3):
        sample("flac", f"Grupo/Disco {n}/01 Tema", album=f"Disco {n}")
    told = []
    made = index.build_index(bench.library, bench.data_dir, lambda *a: told.append(a))
    assert told[0] == (0, 3) and all(done <= total for done, total in told)
    assert (made["albums"], made["songs"], made["files"]) == (3, 3, 3)


def test_a_reading_that_lasts_too_long_is_stopped(bench, sample, monkeypatch):
    from mlm import index
    sample("flac", "Grupo/Disco/01 Tema")
    monkeypatch.setattr(index.sys, "executable", "/bin/sleep")
    monkeypatch.setattr(index, "_config", lambda *a: {})
    real = index.subprocess.Popen
    monkeypatch.setattr(index.subprocess, "Popen", lambda command, **kw: real(["sleep", "60"], **kw))
    with pytest.raises(subprocess.TimeoutExpired):
        index.build_index(bench.library, bench.data_dir, timeout=1)


def test_a_wrong_folder_is_said_clearly(tmp_path):
    with pytest.raises(LibraryUnavailable, match="no se encuentra la carpeta de la biblioteca"):
        Library(tmp_path / "nada").require_readable()


def test_a_busy_service_is_asked_again_for_a_while(bench, offline, monkeypatch, musicbrainz):
    """Some ten minutes, and meanwhile a person may decide."""
    from mlm import worker
    ident = bench.upload_album({**mb_replay.album("clear"), "tagged": True})
    waits = []
    for _ in range(10):
        bench.run()
        item = bench.get(ident)
        assert (item["state"], item["reason"]) == ("waiting", "service_down")
        if not item["not_before"]:
            break
        waits.append(round(item["not_before"] - item["updated"]))
        bench.run()
        assert bench.get(ident)["version"] == item["version"]  # not before its time
        bench.store.wake(ident)
        assert bench.get(ident)["not_before"] == 0
        bench.store.update(ident, not_before=1)
    assert waits == list(worker.PAUSES) and 540 <= sum(waits) <= 660
    bench.run()
    assert bench.get(ident)["state"] == "waiting"  # it does not go on for ever
    bench.decide(ident, action="search")
    bench.run()
    assert bench.get(ident)["not_before"] > 0
    monkeypatch.setattr(musicbrainz, "request", mb_replay.replay, raising=False)
    bench.store.update(ident, not_before=1)
    bench.run()
    item = bench.get(ident)
    assert item["state"] == "done", (item["reason"], item["message"], item["not_before"])


def test_deciding_while_a_service_does_not_answer(bench, offline, root):
    ident = bench.upload_album(samples.simple_album(1))
    bench.run()
    assert bench.get(ident)["not_before"] > 0
    bench.decide(ident, action="as_is")
    bench.run()
    assert bench.get(ident)["state"] == "done" and len(names(root)) == 2
