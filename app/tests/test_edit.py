"""Rules 2, 4 and 5: an edit changes only what was asked, never the audio, and can be undone."""

import hashlib
import os
import subprocess

import pytest
from mutagen.flac import FLAC
from mutagen.id3 import ID3
from mutagen.mp4 import MP4

import samples
from conftest import names, tree_state
from mlm import guard, index, songs
from mlm.guard import Library

ALBUM = "Artista/Álbum"
CHANGES = {
    "title": "Otro título ñ 日本", "artist": "Otra; Alguien", "year": 2003, "genres": "Jazz; Pop",
    "comments": "un comentario", "album_sort": "Album, El", "lyrics": "[00:00.00]Hola\n[00:00.30]Adiós",
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def contents(root):
    return {str(p.relative_to(root)): sha(p) for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def indexed(bench, sample):
    """A library with those samples in one album."""
    def _make(*variants, folder=ALBUM):
        paths = [sample(v, f"{folder}/{n:02d} Tema", track=n, title=f"Tema {n}") for n, v in enumerate(variants, 1)]
        bench.store.set_meta("refresh", True)
        bench.run()
        return paths
    return _make


def ask(bench, paths, fields=None, each=None, picture=None, image=None, **more):
    """Leave an edit in the queue, as the web part does."""
    rels = [str(p.relative_to(bench.root)) for p in paths]
    ident = bench.store.new_id()
    request = {"songs": [{"path": r, "version": songs.read(bench.library, r)["version"]} for r in rels],
               "fields": songs.clean(fields or {}), "each": {k: songs.clean(v) for k, v in (each or {}).items()}}
    if picture:
        kind, folder, embed = picture
        found = songs.pictures(bench.library, folder, songs.COVER_NAMES if kind == "cover" else songs.ARTIST_NAMES)
        request[kind] = {"image": image is not None, "embed": embed, "folders": {folder: songs.folder_version(found)}}
        if image is not None:
            target = bench.store.edit_folder(ident)
            target.mkdir(parents=True)
            (target / "image.jpg").write_bytes(image)
            (target / "small.jpg").write_bytes(image)
    bench.store.create_edit(ident, "u1", "Persona", "Un álbum", {**request, **more})
    return ident


def edit(bench, *args, **kw):
    ident = ask(bench, *args, **kw)
    bench.run()
    return bench.store.get_edit(ident)


def undo(bench, ident):
    assert bench.store.request_edit_undo(ident, "u2", "Otra")
    bench.run()
    return bench.store.get_edit(ident)


@pytest.mark.parametrize("variant", samples.VARIANTS)
def test_edit_and_undo(variant, bench, root, indexed):
    path, other = indexed(variant, variant)
    before, pcm, near = contents(root), samples.pcm_md5(path), other.stat()
    was = songs.read(bench.library, str(path.relative_to(root)))["fields"]
    done = edit(bench, [path], CHANGES)
    assert done["state"] == "done", done
    now = songs.read(bench.library, str(path.relative_to(root)))["fields"]
    assert {k: now[k] for k in CHANGES} == CHANGES
    assert {k: v for k, v in now.items() if k not in CHANGES and k != "artist_sort"} \
        == {k: v for k, v in was.items() if k not in CHANGES and k != "artist_sort"}
    assert samples.pcm_md5(path) == pcm
    assert (other.stat().st_mtime_ns, other.stat().st_ino) == (near.st_mtime_ns, near.st_ino)
    assert path.with_suffix(".lrc").read_text() == CHANGES["lyrics"] + "\n"
    assert undo(bench, done["id"])["state"] == "undone"
    assert contents(root) == before
    assert not bench.store.edit_folder(done["id"]).joinpath("back").exists()


@pytest.mark.parametrize("variant", samples.VARIANTS)
def test_cover_and_lyrics_can_be_removed(variant, bench, root, indexed):
    [path] = indexed(variant)
    (path.parent / "cover.jpg").write_bytes(samples.image("red"))
    (path.parent / "folder.png").write_bytes(samples.image("red", "png"))
    path.with_suffix(".lrc").write_text("[00:00.00]Hola")
    before = contents(root)
    done = edit(bench, [path], {"lyrics": None}, picture=("cover", ALBUM, False))
    assert done["state"] == "done", done
    fields = songs.read(bench.library, str(path.relative_to(root)))["fields"]
    assert not fields["lyrics"] and names(root) == [str(path.relative_to(root))]
    undo(bench, done["id"])
    assert contents(root) == before


def test_unknown_tags_survive(bench, indexed):
    flac, m4a, v24, v23, v22 = indexed("flac", "alac", "mp3_v24", "mp3_v23", "mp3_v22")
    done = edit(bench, [flac, m4a, v24, v23, v22], {"genres": "Jazz", "artist": "Otra"},
                picture=("cover", ALBUM, True), image=samples.image("blue"))
    assert done["state"] == "done", done
    assert FLAC(flac)["etiqueta_rara"] == ["uno", "dos"]
    assert [p.data for p in FLAC(flac).pictures if p.type == 4] == [samples.image("green")]
    assert bytes(MP4(m4a)["----:com.ejemplo:RARA"][0]) == b"\x00\x01\x02"
    assert ID3(v24, translate=False).version[1] == 4 and ID3(v23, translate=False).version[1] == 3
    for path in (v24, v23):
        assert ID3(path, translate=False)["PRIV:ejemplo:\x00\x01"].data == b"\x00\x01"
    assert "RVAD" in ID3(v22, translate=False)


def test_refuses_when_a_tag_would_be_lost(bench, root, indexed):
    good, path = indexed("mp3_v24", "mp3_v22")
    audio = path.read_bytes()[len(samples.id3v22_tag(samples.id3v22_frames())):]
    path.write_bytes(samples.id3v22_tag(samples.id3v22_frames(unknown=True)) + audio)
    before = tree_state(root, files_only=True)
    done = edit(bench, [good, path], {"year": 2003})
    assert (done["state"], done["reason"]) == ("failed", "tags_at_risk") and "XQZ" in done["message"]
    assert tree_state(root, files_only=True) == before  # not even the good one
    assert bench.store.history()[0]["action"] == "edit_failed"


# --- A whole album ----------------------------------------------------------------------------------------

def test_album_with_something_different_in_each_song(bench, root, indexed):
    paths = indexed("flac", "aac", "mp3_v24")
    before = contents(root)
    each = {str(p.relative_to(root)): {"track": 10 - n, "title": f"Nuevo {n}"} for n, p in enumerate(paths)}
    done = edit(bench, paths, {"album": "Nuevo", "albumartist": "Alguien", "year": 2020}, each)
    assert done["state"] == "done"
    [album] = index.albums(bench.data_dir)
    assert (album["album"], album["albumartist"], album["year"], album["tracks"]) == ("Nuevo", "Alguien", 2020, 3)
    assert [s["track"] for s in index.album(bench.data_dir, album["id"])["songs"]] == [8, 9, 10]
    # What the person sees in the history.
    assert done["record"]["details"][0]["fields"]["title"] == ["Tema 1", "Nuevo 0"]
    undo(bench, done["id"])
    assert contents(root) == before
    assert index.albums(bench.data_dir)[0]["album"] == "Álbum"
    assert [h["action"] for h in bench.store.history()] == ["edit_undone", "edited"]


@pytest.mark.parametrize("undoing", [False, True])
def test_power_cut_at_any_moment(bench, root, indexed, undoing):
    """After every cut each file is complete, and the edit ends whole."""
    paths = indexed("flac", "mp3_v24")
    (root / ALBUM / "cover.jpg").write_bytes(samples.image("red"))
    before = contents(root)
    ident = ask(bench, paths, {"year": 2003, "lyrics": "Hola"}, picture=("cover", ALBUM, False), image=samples.image("blue"))
    if undoing:
        bench.run()
        after = contents(root)
        assert bench.store.request_edit_undo(ident, "u1", "P")
    else:
        # The result to expect, from a run without cuts.
        bench.run()
        after = contents(root)
        undo(bench, ident)
        ident = ask(bench, paths, {"year": 2003, "lyrics": "Hola"}, picture=("cover", ALBUM, False), image=samples.image("blue"))
    old, new = (after, before) if undoing else (before, after)
    n = 0
    while bench.crash_at(n):  # each run goes one step further, over what the last one left
        for name, digest in contents(root).items():
            if not name.startswith("_mlm-"):
                assert digest in (old.get(name), new.get(name)), (n, name)
        assert set(old) & set(new) <= set(contents(root))
        n += 1
    assert n > 3
    assert contents(root) == new
    assert not [p for p in root.iterdir() if p.name.startswith("_mlm-")]
    assert bench.store.get_edit(ident)["state"] == ("undone" if undoing else "done")


def test_cut_and_continue_from_each_step(bench, root, indexed):
    paths = indexed("mp3_v24", "mp3_v23")
    before, n = contents(root), 0
    while True:
        ident = ask(bench, paths, {"title": "Igual"})
        cut = bench.crash_at(n)
        bench.restart()
        bench.run()
        assert bench.store.get_edit(ident)["state"] == "done", n
        assert {songs.read(bench.library, r)["fields"]["title"] for r in before} == {"Igual"}
        assert undo(bench, ident)["state"] == "undone"
        assert contents(root) == before
        if not cut:
            break
        n += 1
    assert n > 10


def test_cut_while_going_back(bench, root, indexed, monkeypatch):
    """The second file changes at the last moment, and the power goes while the first one is restored."""
    first, second = indexed("flac", "flac")
    original, n = sha(first), 0

    def meddle(name):
        if name == "replaced" and not done:
            done.append(1)
            f = FLAC(second)
            f["title"] = "Cambiado fuera"
            f.save()
    while True:
        done, ident = [], ask(bench, [first, second], {"year": 2003})
        real = guard.checkpoint
        pid = os.fork()
        if pid == 0:
            left = [n]

            def step(name):
                meddle(name)
                if done:
                    left[0] -= 1
                    if left[0] < -1:
                        os._exit(9)
            guard.checkpoint = step
            bench.restart()
            bench.run()
            os._exit(0)
        cut = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 9
        assert guard.checkpoint is real
        bench.restart()
        bench.run()
        result = bench.store.get_edit(ident)
        assert (result["state"], result["reason"]) == ("failed", "changed"), n
        assert sha(first) == original
        assert FLAC(second)["title"] == ["Cambiado fuera"] and FLAC(second)["date"][0].startswith("1999")
        assert not [p for p in root.iterdir() if p.name.startswith("_mlm-")]
        if not cut:
            break
        n += 1
    assert n > 3


# --- Other people ------------------------------------------------------------------------------------------

def test_file_changed_by_someone_else_is_not_overwritten(bench, root, indexed):
    first, second = indexed("flac", "flac")
    ident = ask(bench, [first, second], {"title": "Mío"})
    f = FLAC(second)
    f["title"] = "Cambiado fuera"
    f.save()
    before = tree_state(root, files_only=True)
    bench.run()
    done = bench.store.get_edit(ident)
    assert (done["state"], done["reason"], done["message"]) == ("failed", "changed", str(second.relative_to(root)))
    assert tree_state(root, files_only=True) == before


def test_new_lyrics_or_cover_of_someone_else_are_not_overwritten(bench, root, indexed):
    [path] = indexed("flac")
    ident = ask(bench, [path], {"lyrics": "Mía"})
    path.with_suffix(".lrc").write_text("De otro")
    bench.run()
    assert bench.store.get_edit(ident)["reason"] == "changed"
    ident = ask(bench, [path], picture=("cover", ALBUM, False), image=samples.image("blue"))
    (path.parent / "folder.jpg").write_bytes(samples.image("red"))
    bench.run()
    assert bench.store.get_edit(ident)["reason"] == "changed"
    assert names(root) == sorted([str(path.relative_to(root)), f"{ALBUM}/01 Tema.lrc", f"{ALBUM}/folder.jpg"])


def test_undo_does_not_overwrite_later_changes(bench, root, indexed):
    paths = indexed("flac", "flac")
    before = contents(root)
    first = edit(bench, paths, {"title": "1"})["id"]
    second = edit(bench, paths[1:], {"title": "2"})["id"]
    now = tree_state(root, files_only=True)
    refused = undo(bench, first)
    assert (refused["state"], refused["reason"]) == ("done", "changed_since")
    assert tree_state(root, files_only=True) == now
    undo(bench, second)
    assert undo(bench, first)["state"] == "undone"
    assert contents(root) == before


def test_two_edits_in_the_queue(bench, indexed):
    [path] = indexed("flac")
    one, two = ask(bench, [path], {"title": "1"}), ask(bench, [path], {"title": "2"})
    bench.run()
    assert [bench.store.get_edit(i)["state"] for i in (one, two)] == ["done", "failed"]
    assert FLAC(path)["title"] == ["1"]


# --- Pictures and lyrics ------------------------------------------------------------------------------------

def art(bench, path):
    from mlm import tags
    return tags.read_fields(path)["cover"]


@pytest.mark.parametrize("embed", [False, True])
def test_cover_in_the_folder_and_in_the_songs(bench, root, indexed, embed):
    with_cover, without = indexed("flac", "aac")
    m = MP4(without)
    m.pop("covr", None)
    m.save()
    (root / ALBUM / "Folder.jpg").write_bytes(samples.image("red"))
    before, blue = contents(root), samples.image("blue")
    done = edit(bench, [with_cover, without], picture=("cover", ALBUM, embed), image=blue)
    assert done["state"] == "done", done
    assert (root / ALBUM / "cover.jpg").read_bytes() == blue == (root / ALBUM / "Folder.jpg").read_bytes()
    assert art(bench, with_cover) == blue
    assert (art(bench, without) == blue) is embed
    undo(bench, done["id"])
    assert contents(root) == before


def test_artist_picture(bench, root, indexed):
    [path] = indexed("flac")
    near = path.stat().st_mtime_ns
    done = edit(bench, [], picture=("artist_image", "Artista", False), image=samples.image("blue"))
    assert done["state"] == "done" and (root / "Artista/artist.jpg").read_bytes() == samples.image("blue")
    assert path.stat().st_mtime_ns == near
    undo(bench, done["id"])
    assert not (root / "Artista/artist.jpg").exists()


def test_lyrics_only_in_the_tags_if_so_chosen(bench, root, indexed):
    [path] = indexed("flac")
    bench.settings = bench.settings.replace(lyrics_files=False)
    bench.restart()
    edit(bench, [path], {"lyrics": "Hola"})
    assert names(root) == [str(path.relative_to(root))]
    path.with_suffix(".lrc").write_text("Vieja")  # but one that is there would contradict the tags
    edit(bench, [path], {"lyrics": "Nueva"})
    assert path.with_suffix(".lrc").read_text() == "Nueva\n"


# --- What goes with each field --------------------------------------------------------------------------------

def test_what_music_assistant_reads_goes_along():
    now = {"artist": "A & B", "artists": ["A", "B"], "mb_artistids": ["1", "2"], "artist_sort": "A y B", "title": "T"}
    assert songs.shown(now)["artist"] == "A; B"
    assert songs.derive(now, {"artist": "A; B"}) == {}
    assert songs.derive(now, {"artist": "C"}) == {
        "artist": "C", "artists": ["C"], "mb_artistids": None, "artist_sort": None}
    # Only another way of writing it: it is still the same artist.
    assert "mb_artistids" not in songs.derive({**now, "artist": "a", "artists": ["a"]}, {"artist": "A"})
    assert songs.derive({"artist": "A"}, {"artist": "B"}) == {"artist": "B"}
    assert songs.derive({"artist": "A"}, {"artist": "B; C"}) == {"artist": "B, C", "artists": ["B", "C"]}


def test_identifiers_of_the_album_go_only_if_the_song_leaves_it():
    now = {"album": "Uno", "mb_albumid": "x", "mb_releasegroupid": "y", "album_sort": "Uno"}
    assert songs.derive(now, {"album": "Dos"}, whole_album=True) == {"album": "Dos", "album_sort": None}
    assert songs.derive(now, {"album": "Dos"}, whole_album=False)["mb_albumid"] is None


@pytest.mark.parametrize("bad", [
    {"__class__": "x"}, {"cover": "x"}, {"mb_albumid": "x"}, {"year": "2003"}, {"year": 0}, {"track": 10000},
    {"track": True}, {"title": 3}, {"title": "x" * 6000}, {"comp": 1}, {"artists": ["x"]},
])
def test_unknown_or_wrong_values_are_rejected(bad):
    with pytest.raises(songs.Invalid):
        songs.clean(bad)


def test_text_is_cleaned():
    assert songs.clean({"title": " a\0\n b ", "lyrics": "a\r\nb\n", "album": "  "}) \
        == {"title": "a b", "lyrics": "a\nb", "album": None}


# --- The library and its limits -------------------------------------------------------------------------------

def test_nothing_is_written_without_library(bench, root, mounted, tones):
    samples.make("flac", root / f"{ALBUM}/01", tones)
    target = mounted(root)
    bench.library, bench.root = Library(target), target
    bench.restart()
    bench.run()
    before = contents(root)
    ident = ask(bench, [target / ALBUM / "01.flac"], {"title": "x"})
    subprocess.run(["umount", target], check=True)
    bench.run()
    assert list(target.iterdir()) == [] and contents(root) == before
    assert bench.store.get_edit(ident)["state"] == "queued"
    subprocess.run(["mount", "--bind", root, target], check=True)
    bench.run()
    assert bench.store.get_edit(ident)["state"] == "done"


def test_read_only_library(bench, root, mounted, tones):
    samples.make("flac", root / f"{ALBUM}/01", tones)
    target = mounted(root, read_only=True)
    bench.library, bench.root = Library(target), target
    bench.restart()
    bench.run()
    before = tree_state(root)
    ident = ask(bench, [target / ALBUM / "01.flac"], {"title": "x"})
    bench.run()
    assert tree_state(root) == before and bench.store.get_edit(ident)["state"] == "queued"


@pytest.mark.parametrize("path", ["../fuera.flac", "/etc/fuera.flac", "enlace.flac", "enlazada/01.flac"])
def test_never_leaves_the_library(bench, root, tmp_path, tones, path):
    outside = samples.make("flac", tmp_path / "fuera", tones)
    samples.make("flac", tmp_path / "otra/01", tones)
    (root / "enlace.flac").symlink_to(outside)
    (root / "enlazada").symlink_to(tmp_path / "otra")
    bench.run()
    before = contents(tmp_path / "otra") | {"x": sha(outside)}
    ident = bench.store.new_id()
    bench.store.create_edit(ident, "u", "P", "x", {"songs": [{"path": path, "version": "x"}], "fields": {"title": "x"}, "each": {}})
    bench.run()
    assert bench.store.get_edit(ident)["state"] == "failed"
    assert contents(tmp_path / "otra") | {"x": sha(outside)} == before


def test_no_space_changes_nothing(bench, root, indexed, monkeypatch):
    paths = indexed("flac", "flac")
    before = tree_state(root, files_only=True)
    real, calls = guard.OpenLibrary.copy_in, []

    def full(self, source, rel):
        calls.append(rel)
        if len(calls) == 2:
            raise OSError(28, "No space left on device")
        return real(self, source, rel)
    monkeypatch.setattr(guard.OpenLibrary, "copy_in", full)
    done = edit(bench, paths, {"title": "x"})
    assert (done["state"], done["reason"]) == ("failed", "no_space")
    assert tree_state(root, files_only=True) == before
    assert not [p for p in root.iterdir() if p.name.startswith("_mlm-")]


@pytest.mark.parametrize("failing", [1, 2])
def test_folder_without_permission(bench, root, indexed, monkeypatch, failing):
    """It ends, leaving everything as it was, and does not block what comes after."""
    paths = indexed("flac", "flac")
    before = contents(root)
    real, calls = guard.OpenLibrary.replace, []

    def denied(self, old, new):
        calls.append(new)
        if len(calls) == failing:
            raise PermissionError(13, "Permission denied")
        return real(self, old, new)
    monkeypatch.setattr(guard.OpenLibrary, "replace", denied)
    done = edit(bench, paths, {"title": "x"})
    assert (done["state"], done["reason"]) == ("failed", "not_allowed") and contents(root) == before
    assert not bench.store.pending() and edit(bench, paths, {"title": "x"})["state"] == "done"


def test_permissions_are_kept(bench, indexed):
    [path] = indexed("flac")
    os.chmod(path, 0o640)
    edit(bench, [path], {"title": "x"})
    assert path.stat().st_mode & 0o777 == 0o640


def test_nothing_to_change(bench, root, indexed):
    [path] = indexed("flac")
    before = tree_state(root, files_only=True)
    done = edit(bench, [path], {"title": "Tema 1"})
    assert (done["state"], done["reason"]) == ("failed", "nothing") and tree_state(root, files_only=True) == before


def test_old_edits_expire(bench, root, indexed):
    [path] = indexed("flac")
    done = edit(bench, [path], {"title": "x"})
    assert done["size"] > 0 and bench.store.undo_size() == done["size"]
    assert done["size"] < 20000  # the tags, not the audio
    bench.store.expire_edits(90)
    assert bench.store.get_edit(done["id"])["state"] == "done"
    bench.store.expire_edits(0)
    os.utime(bench.store.edit_folder(done["id"]), (0, 0))
    bench.store.expire_edits(90)
    assert bench.store.get_edit(done["id"])["state"] == "expired" and bench.store.undo_size() == 0
    assert not bench.store.edit_folder(done["id"]).exists()
    assert not bench.store.request_edit_undo(done["id"], "u", "P")


# --- What is missing --------------------------------------------------------------------------------------------

def test_missing_covers_years_and_lyrics(bench, root, tones):
    bench.import_as_is(samples.simple_album(1))
    def missing():
        return [k for k in index.MISSING if index.albums(bench.data_dir, missing=k)]
    assert missing() == ["caratula", "año", "letras"]
    paths = sorted(root.rglob("*.flac"))
    done = edit(bench, paths, {"year": 2000, "lyrics": "Hola"}, picture=("cover", "Grupo 1/Disco 1", False), image=samples.image())
    assert done["state"] == "done" and missing() == []
    undo(bench, done["id"])
    assert missing() == ["caratula", "año", "letras"]
    bench.store.set_meta("index", {"at": 1})  # an index of the first version
    bench.run()
    assert bench.store.meta("index")["format"] == index.FORMAT


# --- Albums that are waiting ---------------------------------------------------------------------------------------

def test_correct_before_importing(bench, root):
    ident = bench.upload_album({**samples.simple_album(1), "tracks": [{"title": "Tema", "track": 1}, {"title": "Tema", "track": 1}]})
    bench.run()
    item = bench.get(ident)
    pcm = [samples.pcm_md5(bench.store.staging(ident) / "in" / t["stored"]) for t in item["data"]["tracks"]]
    second = item["data"]["tracks"][1]["stored"]
    bench.decide(ident, action="correct", fields={"album": "Nuevo", "year": 1990}, each={second: {"track": 2, "title": "Otra"}})
    bench.store.wake(ident)
    for _ in range(3):
        bench.run()
        bench.store.wake(ident)
    item = bench.get(ident)
    assert item["state"] == "waiting" and item["title"] == "Grupo 1 - Nuevo"
    assert [(t["track"], t["title"], t["year"]) for t in item["data"]["tracks"]] == [(1, "Tema", 1990), (2, "Otra", 1990)]
    assert names(root) == []
    bench.decide(ident, action="as_is")
    bench.run()
    assert names(root) == ["Grupo 1/Nuevo/01 Tema.flac", "Grupo 1/Nuevo/02 Otra.flac"]
    assert sorted(pcm) == sorted(samples.pcm_md5(p) for p in root.rglob("*.flac"))


def test_png_covers_are_converted_when_importing(bench, root, tones):
    files = samples.album_files(samples.simple_album(1), tones) | {"cover.png": samples.image("red", "png")}
    ident = bench.upload(files)
    bench.run()
    bench.decide(ident, action="as_is")
    bench.run()
    assert (root / "Grupo 1/Disco 1/cover.jpg").read_bytes()[:3] == b"\xff\xd8\xff"


def test_cover_and_lyrics_before_importing(bench, root):
    ident = bench.upload_album(samples.simple_album(1))
    bench.run()
    first, second = [t["stored"] for t in bench.get(ident)["data"]["tracks"]]
    image = bench.data_dir / "images" / ("a" * 32)
    image.mkdir(parents=True)
    for name in ("image.jpg", "small.jpg"):
        (image / name).write_bytes(samples.image("blue"))

    def correct(**what):
        bench.decide(ident, action="correct", **{"fields": {}, "each": {}, **what})
        for _ in range(3):
            bench.run()
            bench.store.wake(ident)
        return bench.get(ident)
    item = correct(cover={"image": "a" * 32}, each={first: {"lyrics": "Hola"}, second: {"lyrics": "Adiós"}})
    assert item["state"] == "waiting" and len(item["data"]["lyrics"]) == 2 and item["data"]["cover"]
    item = correct(each={second: {"lyrics": None}})
    assert [x["track"] for x in item["data"]["lyrics"]] == [first]
    assert correct(cover={"image": "b" * 32})["reason"] == "picture_gone"
    bench.decide(ident, action="as_is")
    bench.run()
    where = root / "Grupo 1/Disco 1"
    assert names(where) == ["01 Tema 1.flac", "01 Tema 1.lrc", "02 Tema 2.flac", "cover.jpg"]
    assert (where / "cover.jpg").read_bytes() == samples.image("blue") and (where / "01 Tema 1.lrc").read_text() == "Hola\n"
    assert FLAC(where / "01 Tema 1.flac")["lyrics"] == ["Hola"]
