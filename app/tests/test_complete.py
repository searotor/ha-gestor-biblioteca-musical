"""Adding songs to an album that is already there, or waiting."""

import ctypes
import errno

import pytest

import mb_replay
import samples
from conftest import Bench, names, tree_state
from mlm import guard, index, tags

FOLDER = "Grupo 1/Disco 1"


def part(album: dict, *numbers) -> dict:
    return {**album, "tracks": [t for t in album["tracks"] if t["track"] in numbers]}


ALBUM = samples.simple_album(1, 4)


def second_part(bench, *numbers, first=(1, 2), **kw) -> str:
    """Import some songs and upload others, up to the moment a person decides."""
    bench.import_as_is(part(ALBUM, *first))
    ident = bench.upload_album(part(ALBUM, *numbers), **kw)
    bench.run()
    return ident


def complete(bench, ident, path=FOLDER, **more):
    bench.decide(ident, action="complete", path=path, **more)
    bench.run()
    return bench.get(ident)


def undo(bench, ident):
    assert bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "P")
    bench.run()


def unchanged(before, root):
    after = tree_state(root, files_only=True)
    return {k: after.get(k) for k in before} == before


def test_adds_the_songs_and_touches_nothing_else(bench, root):
    ident = second_part(bench, 3, 4)
    before = tree_state(root, files_only=True)
    item = bench.get(ident)
    assert (item["state"], item["reason"]) == ("waiting", "duplicate")  # never on its own
    assert [d["path"] for d in item["data"]["duplicates"]] == [FOLDER]
    assert complete(bench, ident)["state"] == "done"
    assert names(root) == [f"{FOLDER}/0{n} Tema {n}.flac" for n in (1, 2, 3, 4)]
    assert unchanged(before, root)
    found = index.albums(bench.data_dir)
    assert [(a["tracks"], a["path"]) for a in found] == [(4, FOLDER)]  # one album, not two
    assert bench.store.history()[0]["action"] == "completed"


def test_the_index_agrees_after_reading_everything_again(bench, root):
    complete(bench, second_part(bench, 3, 4))
    index.build_index(bench.library, bench.data_dir)
    assert [a["tracks"] for a in index.albums(bench.data_dir)] == [4]


def test_undo_only_takes_out_what_was_added(bench, root):
    ident = second_part(bench, 3, 4)
    before = tree_state(root, files_only=True)
    complete(bench, ident)
    undo(bench, ident)
    assert tree_state(root, files_only=True) == before
    assert bench.get(ident)["state"] == "waiting"
    assert [a["tracks"] for a in index.albums(bench.data_dir)] == [2]
    assert complete(bench, ident)["state"] == "done" and len(names(root)) == 4


def test_undoing_the_first_import_keeps_the_added_songs(bench, root):
    first = bench.import_as_is(part(ALBUM, 1, 2))
    ident = bench.upload_album(part(ALBUM, 3, 4))
    bench.run()
    complete(bench, ident)
    undo(bench, first)
    assert names(root) == [f"{FOLDER}/03 Tema 3.flac", f"{FOLDER}/04 Tema 4.flac"]


def test_works_without_musicbrainz(bench, root, offline):
    first = bench.upload_album(part(ALBUM, 1, 2))
    for _ in range(6):
        bench.run(), bench.store.wake(first)
    bench.decide(first, action="as_is")
    ident = bench.upload_album(part(ALBUM, 3))
    for _ in range(6):
        bench.run(), bench.store.wake(ident)
    assert bench.get(ident)["reason"] == "service_down"
    assert complete(bench, ident)["state"] == "done" and len(names(root)) == 3


# --- Songs that are already there

def test_a_repeated_song_waits_and_says_which(bench, root):
    ident = second_part(bench, 2, 3)
    before = tree_state(root)
    item = complete(bench, ident)
    assert (item["state"], item["reason"]) == ("waiting", "already_there")
    assert [c["with"] for c in item["data"]["clashes"]["songs"]] == ["02 Tema 2.flac"]
    assert tree_state(root) == before
    # The person can leave out the ones on the screen, and only those.
    item = complete(bench, ident, skip=True)
    assert item["state"] == "done" and len(names(root)) == 3
    assert [t["track"] for t in item["data"]["tracks"]] == [3]
    assert unchanged({k: v for k, v in before.items() if v[0]}, root)


@pytest.mark.parametrize("song", [{"title": "Otra", "track": 2}, {"title": "TEMA 2!", "track": 9}])
def test_same_number_or_same_title(bench, root, song):
    bench.import_as_is(part(ALBUM, 1, 2))
    ident = bench.upload_album({**ALBUM, "tracks": [song]})
    bench.run()
    assert complete(bench, ident)["reason"] == "already_there" and len(names(root)) == 2


def test_nothing_new(bench, root):
    ident = second_part(bench, 1, 2)
    complete(bench, ident)
    before = tree_state(root)
    assert complete(bench, ident, skip=True)["reason"] == "nothing_new"
    assert tree_state(root) == before


def test_a_file_with_the_same_name_is_never_replaced(bench, root):
    ident = second_part(bench, 3)
    other = root / FOLDER / "03 tema 3.FLAC"
    other.write_bytes(b"de otra persona")
    before = tree_state(root, files_only=True)
    item = complete(bench, ident)
    assert unchanged(before, root)
    assert item["state"] == "waiting"  # it cannot be read, so nobody knows what it is


def test_a_file_that_appears_at_the_last_moment(bench, root, monkeypatch):
    ident = second_part(bench, 3, 4)
    target = root / FOLDER / "04 Tema 4.flac"
    seen = []

    def step(name):
        if name == "rename" and not target.exists():
            target.write_bytes(b"de otra persona")
            seen.append(1)
    monkeypatch.setattr(guard, "checkpoint", step)
    assert complete(bench, ident)["state"] == "waiting" and seen
    assert target.read_bytes() == b"de otra persona"
    assert names(root) == [f"{FOLDER}/01 Tema 1.flac", f"{FOLDER}/02 Tema 2.flac", f"{FOLDER}/04 Tema 4.flac"]


# --- Which album, and with which tags

def test_takes_the_album_data_of_the_ones_there(bench, root):
    bench.import_as_is(part(ALBUM, 1, 2))
    other = {**part(ALBUM, 3), "album": "DISCO  1", "tagged": True, "mb_albumid": "0" * 8 + "-0000-4000-8000-" + "0" * 12}
    ident = bench.upload_album(other, kind="mp3")
    for _ in range(6):  # nobody recorded that identifier
        bench.run(), bench.store.wake(ident)
    assert complete(bench, ident)["state"] == "done"
    old, new = (tags.read_fields(root / FOLDER / n) for n in ("01 Tema 1.flac", "03 Tema 3.mp3"))
    for name in ("album", "albumartist", "mb_albumid", "mb_releasegroupid", "year"):
        assert (new[name] or None) == (old[name] or None), name
    assert new["title"] == "Tema 3"


def test_uses_the_edition_that_is_already_there(bench, root):
    """A few songs may not be enough to find the album, but the library knows which it is."""
    album = {**mb_replay.album("clear"), "tagged": True}
    some, rest = ({**album, "tracks": t} for t in (album["tracks"][:3], album["tracks"][3:5]))
    first = bench.upload_album(some)
    bench.run()
    assert bench.get(first)["reason"] in ("tracks_differ", "low_similarity")
    bench.decide(first, action="candidate", release=album["mb_albumid"])
    bench.run()
    folder = bench.get(first)["data"]["imported"]["folder"]
    ident = bench.upload_album({**rest, "tagged": False}, kind="mp3")
    bench.run()
    item = bench.get(ident)
    assert item["reason"] == "duplicate"
    assert album["mb_albumid"] in [c["release"] for c in item["data"]["candidates"]]
    assert complete(bench, ident, path=folder)["state"] == "done"
    read = [tags.read_fields(root / n) for n in names(root) if n.endswith((".flac", ".mp3"))]
    assert len(read) == 5 and {f["mb_albumid"] for f in read} == {album["mb_albumid"]}
    assert all(f["mb_trackid"] for f in read) and len({f["track"] for f in read}) == 5


def test_only_albums_on_the_screen(bench, root):
    (root / "Otro").mkdir()
    ident = second_part(bench, 3)
    version = bench.get(ident)["version"]
    for path in ("Otro", "..", "/etc", "Grupo 1"):
        assert not bench.store.decide(ident, version, {"action": "complete", "path": path}, "u", "U")


def test_the_folder_is_gone(bench, root):
    ident = second_part(bench, 3)
    (root / FOLDER).rename(root / "Movido")
    assert complete(bench, ident)["reason"] == "folder_gone"
    assert not (root / FOLDER).exists()


def test_an_album_in_several_folders_is_left_alone(bench, sample, root):
    for disc in (1, 2):
        sample("flac", f"Grupo 1/Disco 1/CD{disc}/0{disc}", album="Disco 1", albumartist="Grupo 1",
               title=f"Tema {disc}", track=disc)
    ident = bench.upload_album(part(ALBUM, 3))
    bench.run()
    found = bench.get(ident)["data"]["duplicates"]
    if found[0]["folders"] == 1:  # beets took them as two albums
        pytest.skip("beets no los une")
    before = tree_state(root)
    assert complete(bench, ident, path=found[0]["path"])["reason"] == "several_folders"
    assert tree_state(root) == before


def test_cover_and_lyrics(bench, root):
    bench.import_as_is(part(ALBUM, 1))
    files = samples.album_files(part(ALBUM, 2), bench.tones)
    ident = bench.upload({**files, "01.lrc": b"[00:01.00]Hola", "cover.jpg": samples.image("red")})
    bench.run()
    complete(bench, ident)
    assert {"02 Tema 2.lrc", "cover.jpg"} <= {p.name for p in (root / FOLDER).iterdir()}
    before = (root / FOLDER / "cover.jpg").read_bytes()
    ident = bench.upload({**samples.album_files(part(ALBUM, 3), bench.tones), "cover.jpg": samples.image("teal")})
    bench.run()
    assert complete(bench, ident)["state"] == "done"
    assert (root / FOLDER / "cover.jpg").read_bytes() == before


@pytest.mark.parametrize("links", [True, False])
def test_a_share_that_cannot_rename_without_replacing(bench, root, monkeypatch, links):
    """Then a link does the same; without links either, nothing is added."""
    ident = second_part(bench, 3, 4)
    before = tree_state(root, files_only=True)

    class Old:
        @staticmethod
        def renameat2(*a):
            ctypes.set_errno(errno.EINVAL)
            return -1

    def no_links(*a, **kw):
        raise OSError(errno.EPERM, "no")
    monkeypatch.setattr(guard, "_libc", Old)
    if not links:
        monkeypatch.setattr(bench.worker.importer, "_prepare", _then(bench.worker.importer._prepare, lambda: monkeypatch.setattr(guard.os, "link", no_links)))
    item = complete(bench, ident)
    assert unchanged(before, root)
    if links:
        assert item["state"] == "done" and len(names(root)) == 4
    else:
        assert item["reason"] == "not_supported" and len(names(root)) == 2


def _then(function, after):
    def call(*a):
        result = function(*a)
        after()
        return result
    return call


# --- Cuts

@pytest.mark.parametrize("part_", range(4))
def test_kill_at_every_step(tmp_path, tones, part_):
    cuts, n = 0, part_
    old = [f"{FOLDER}/0{i} Tema {i}.flac" for i in (1, 2)]
    new = [f"{FOLDER}/0{i} Tema {i}.flac" for i in (3, 4)]
    while True:
        folder = tmp_path / str(n)
        (folder / "library").mkdir(parents=True), (folder / "data").mkdir()
        bench = Bench(folder / "library", folder / "data", tones)
        ident = second_part(bench, 3, 4)
        before = tree_state(bench.root, files_only=True)
        whole = {}

        def check():
            """What was there is the same, and what is new is whole."""
            assert unchanged(before, bench.root)
            seen = [f for f in names(bench.root) if not f.startswith("_mlm-")]
            assert set(old) <= set(seen) <= set(old + new)
            for f in set(seen) - set(old):
                tags.read_fields(bench.root / f)
                digest = tree_state(bench.root)[f][0]
                assert whole.setdefault(f, digest) == digest

        bench.decide(ident, action="complete", path=FOLDER)
        cut = bench.crash_at(n)
        check()
        bench.restart(), bench.run()
        assert bench.get(ident)["state"] == "done" and names(bench.root) == old + new
        assert not list(bench.root.glob("_mlm-*"))
        check()
        assert [a["tracks"] for a in index.albums(bench.data_dir)] == [4]

        bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "P")
        cut_undo = bench.crash_at(n)
        check()
        bench.restart(), bench.run()
        assert bench.get(ident)["state"] == "waiting"
        assert tree_state(bench.root, files_only=True) == before
        assert [a["tracks"] for a in index.albums(bench.data_dir)] == [2]
        if not cut and not cut_undo:
            break
        cuts += cut + cut_undo
        n += 4
    assert cuts >= 5


def test_full_disk(bench, root, monkeypatch):
    ident = second_part(bench, 3, 4)
    before = tree_state(root, files_only=True)

    def step(name):
        if name == "copying":
            raise OSError(errno.ENOSPC, "lleno")
    monkeypatch.setattr(guard, "checkpoint", step)
    assert complete(bench, ident)["reason"] == "no_space"
    assert tree_state(root, files_only=True) == before


# --- The first part is still waiting

def test_join_two_waiting_uploads(bench, root):
    a, b = bench.upload_album(part(ALBUM, 1, 2)), bench.upload_album(part(ALBUM, 3, 4), kind="mp3")
    bench.run()
    bench.decide(b, action="join", into=a)
    bench.run()
    assert bench.get(b)["state"] == "discarded" and bench.get(b)["data"]["joined"] == a
    item = bench.get(a)
    assert item["state"] == "waiting" and [t["track"] for t in item["data"]["tracks"]] == [1, 2, 3, 4]
    assert names(root) == []
    bench.decide(a, action="as_is")
    bench.run()
    assert len(names(root)) == 4


def test_join_with_repeated_songs(bench):
    a, b = bench.upload_album(part(ALBUM, 1, 2)), bench.upload_album(part(ALBUM, 2, 3))
    bench.run()
    bench.decide(b, action="join", into=a)
    bench.run()
    assert bench.get(b)["reason"] == "already_there" and len(bench.get(a)["data"]["tracks"]) == 2
    bench.decide(b, action="join", into=a, skip=True)
    bench.run()
    assert [t["track"] for t in bench.get(a)["data"]["tracks"]] == [1, 2, 3]


def test_join_with_one_that_is_no_longer_waiting(bench, root):
    a, b = bench.upload_album(part(ALBUM, 1, 2)), bench.upload_album(part(ALBUM, 3))
    bench.run()
    bench.decide(b, action="join", into=a)
    bench.decide(a, action="discard")
    bench.run()
    assert (bench.get(b)["state"], bench.get(b)["reason"]) == ("waiting", "other_gone")
    assert (bench.store.staging(b) / "in").is_dir()


def test_joining_the_missing_songs_identifies_the_album(bench, root):
    album = {**mb_replay.album("clear"), "tagged": True}
    a, b = (bench.upload_album({**album, "tracks": t}) for t in (album["tracks"][:3], album["tracks"][3:]))
    bench.run()
    assert bench.get(a)["reason"] in ("tracks_differ", "low_similarity")
    bench.decide(b, action="join", into=a)
    bench.run()
    assert bench.get(a)["state"] == "done" and len(names(root)) == len(album["tracks"])


def test_a_cut_while_joining(bench, monkeypatch):
    a, b = bench.upload_album(part(ALBUM, 1, 2)), bench.upload_album(part(ALBUM, 3, 4))
    bench.run()
    bench.decide(b, action="join", into=a)

    def cut(*args):
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(bench.store.__class__, "joined", cut)
        with pytest.raises(KeyboardInterrupt):
            bench.run()
    assert len(bench.get(a)["data"]["tracks"]) == 2 and bench.get(b)["state"] == "joining"
    bench.restart(), bench.run()
    assert [t["track"] for t in bench.get(a)["data"]["tracks"]] == [1, 2, 3, 4]
    assert len(list((bench.store.staging(a) / "in").iterdir())) == 4 and not bench.store.staging(b).exists()
