"""Videos that somebody uploads: alone, with songs, or for an album that is already there."""

import shutil
import subprocess

import pytest

import mb_replay
import samples
from conftest import make_zip, names, tree_state
from mlm import index, tags
from test_videos import film, packets
from test_web import USER, WRITE, ask, client, upload  # noqa: F401


@pytest.fixture
def clip(tones, tmp_path):
    def _clip(suffix=".mp4", *more, **said) -> bytes:
        path = tmp_path / f"clip{suffix}"
        path.write_bytes(film(suffix, tones, *more))
        if said:
            tags.apply_changes(path, said)
        return path.read_bytes()
    return _clip


def send(bench, files, extract=False):
    ident = bench.upload(files)
    if extract:
        item = bench.get(ident)
        bench.store.update(ident, data={**item["data"], "extract": True})
    bench.run()
    return ident


def simple(bench, n=1):
    return samples.album_files(samples.simple_album(n), bench.tones, "flac")


# --- Rules 1, 2, 3 and 9

def test_videos_alone_always_wait(bench, clip, root):
    ident = send(bench, {"uno.mp4": clip(title="Uno", artist="Grupo", album="Vídeos", albumartist="Grupo"), "dos.mkv": clip(".mkv")})
    waiting = bench.store.imports(("waiting",))
    assert bench.get(ident)["reason"] == "only_videos" and len(waiting) == 2 and names(root) == []


def test_what_was_there_does_not_change(bench, clip, root, sample):
    sample("flac", "GRUPO 1/disco 1/01 Tema 1", album="Disco 1", albumartist="Grupo 1", title="Tema 1")
    (root / "GRUPO 1/disco 1/clip.mp4").write_bytes(b"de otra persona")
    bench.run()
    before = tree_state(root, files_only=True)
    ident = send(bench, {"clip.mp4": clip(title="Clip", artist="Grupo 1", album="Disco 1", albumartist="Grupo 1")})
    assert bench.get(ident)["reason"] == "duplicate" and tree_state(root, files_only=True) == before
    bench.decide(ident, action="complete", path="GRUPO 1/disco 1")
    bench.run()
    assert bench.get(ident)["reason"] == "already_there" and tree_state(root, files_only=True) == before
    bench.decide(ident, action="as_is", keep_both=True)
    bench.run()
    now = tree_state(root, files_only=True)
    assert bench.get(ident)["state"] == "done" and {k: now[k] for k in before} == before


@pytest.mark.parametrize("name,content", [
    ("a.mkv", b"#EXTM3U\nfile:///etc/passwd\n"), ("a.avi", b"RIFF"), ("a.mp4", b"\0\0\0\x08moov"), ("a.webm", b""), ("a.wmv", b"\x30\x26\xb2\x75" + b"x" * 400),
    ("a.ts", b"export const a = 1\n"), ("a.mpg", b"ffconcat version 1.0\nfile /etc/passwd\n"), ("a.mov", b"<smil><video src='http://x/'/></smil>")])
def test_what_is_not_a_video_does_not_go_in(bench, root, name, content):
    ident = send(bench, {name: content})
    assert bench.get(ident)["state"] == "rejected" and name in bench.get(ident)["message"]
    # With an album, the songs are not lost for that. It waits, and it is said.
    item = bench.get(ident := send(bench, {**simple(bench), name: content}))
    assert item["state"] == "waiting" and name in item["data"]["damaged"][0] and name in item["data"]["ignored"] and names(root) == []
    bench.decide(ident, action="as_is")
    bench.run()
    assert bench.get(ident)["state"] == "done" and len(names(root)) == 2


def test_a_damaged_video_stops_what_would_go_in_alone(bench, root, musicbrainz):
    import mb_replay
    files = samples.album_files({**mb_replay.album("clear"), "tagged": True}, bench.tones)
    item = bench.get(send(bench, {**files, "extra.mkv": b"nada"}))
    assert (item["state"], item["reason"]) == ("waiting", "damaged_video") and names(root) == []


@pytest.mark.parametrize("name,there", [("n" * 190 + ".mp4", None), ("\U0001f3b5.mp4", "Sin nombre.mp4"), ("con.mp4", "con_.mp4"), ("映" * 70 + ".mkv", None), (".oculto.mp4", "oculto.mp4")])
def test_a_video_never_loses_what_it_ends_in(bench, clip, root, name, there):
    ident = send(bench, {**simple(bench), name: clip(name[-4:])})
    bench.decide(ident, action="as_is")
    bench.run()
    [got] = [n for n in names(root) if not n.endswith(".flac")]
    assert got.endswith(name[-4:]) and (there is None or got.endswith("/" + there)) and index.albums(bench.data_dir)[0]["videos"] == 1


def test_the_name_of_its_sound_is_not_its_title(bench, clip, root, tmp_path):
    (tmp_path / "a.mkv").write_bytes(clip(".mkv"))
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", tmp_path / "a.mkv", "-c", "copy", "-metadata:s:a:0", "title=Stereo", tmp_path / "b.mkv"], check=True)
    ident = send(bench, {**simple(bench), "Madrid.mkv": (tmp_path / "b.mkv").read_bytes()}, extract=True)
    assert bench.get(ident)["data"]["films"][0]["title"] is None
    bench.decide(ident, action="as_is")
    bench.run()
    assert tags.read_fields(root / "Grupo 1/Disco 1/Madrid.m4a")["title"] == "Madrid"


def test_undo_and_import_again_also_takes_the_sound(bench, clip, root):
    ident = send(bench, {**simple(bench), "a.mp4": clip()}, extract=True)
    for gone in (False, True):
        bench.decide(ident, action="as_is")
        bench.run()
        assert "Grupo 1/Disco 1/a.m4a" in names(root)
        if gone:
            (root / "Grupo 1/Disco 1/a.m4a").unlink()  # it can be undone without it
        bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "P")
        bench.run()
        assert bench.get(ident)["state"] == "waiting" and names(root) == []


@pytest.mark.parametrize("problem,reason", [("room", "no_space_here"), ("slow", "too_long"), ("time", "no_time")])
def test_a_problem_with_the_sound_does_not_stop_the_album(bench, clip, root, monkeypatch, problem, reason):
    from mlm import convert, importer
    ident = send(bench, {**simple(bench), "a.mp4": clip(), "b.mp4": clip()}, extract=True)
    if problem == "room":
        real = importer.Importer._room
        monkeypatch.setattr(importer.Importer, "_room", lambda self, n: (_ for _ in ()).throw(importer.NoRoomHere()) if self.__dict__.get("busy") else real(self, n))
        sounds = importer.Importer._sounds
        monkeypatch.setattr(importer.Importer, "_sounds", lambda self, *a: (self.__dict__.update(busy=True), sounds(self, *a), self.__dict__.pop("busy"))[1])
    elif problem == "slow":
        def slow(*a, **k):
            raise subprocess.TimeoutExpired("x", 1)
        bench.choose(find={"lyrics": False})
        retag = importer.retag
        monkeypatch.setattr(convert.tools, "run", slow)
        monkeypatch.setattr(importer, "retag", lambda a, b, c: shutil.copyfile(a, b) if a.suffix != ".mp4" else retag(a, b, c))
    else:
        monkeypatch.setattr(importer, "SOUNDS_TIME", -1)
    bench.decide(ident, action="as_is")
    bench.run()
    item = bench.get(ident)
    assert item["state"] == "done" and [x["reason"] for x in item["data"]["not_extracted"]] == [reason] * 2 and len(names(root)) == 4


def test_the_words_of_a_video_are_not_lost_in_silence(bench, clip):
    item = bench.get(send(bench, {**simple(bench), "a.mp4": clip(), "a.lrc": b"la la"}))
    assert item["data"]["ignored"] == ["a.lrc"]


def test_a_search_does_not_get_in_the_way_of_a_join(bench, offline):
    one, two = (bench.upload_album(samples.simple_album(1) | {"tracks": [t]}) for t in samples.simple_album(1)["tracks"])
    bench.run()
    bench.decide(one, action="join", into=two)
    bench.store.update(two, not_before=1)
    bench.run()
    assert bench.get(one)["data"].get("joined") == two or bench.get(one)["state"] == "discarded"
    assert len(bench.get(two)["data"]["tracks"]) == 2


def test_a_song_with_the_name_of_a_video(bench, tmp_path):
    from test_convert import make
    make(tmp_path / "m.mp4")
    assert bench.get(send(bench, {"m.mp4": (tmp_path / "m.mp4").read_bytes()}))["state"] == "rejected"
    make(tmp_path / "g.mka")
    assert bench.get(send(bench, {"g.mkv": (tmp_path / "g.mka").read_bytes()}))["state"] == "rejected"


def test_names_that_try_to_leave(bench, clip, root, tmp_path):
    ident = send(bench, {**simple(bench), "../../fuera.mkv": clip(".mkv"), "a/..\x01/con:dos*.mkv": clip(".mkv")})
    bench.decide(ident, action="as_is")
    bench.run()
    assert bench.get(ident)["state"] == "done", bench.get(ident)["message"]
    assert all(n.startswith("Grupo 1/Disco 1/") for n in names(root)) and not list(tmp_path.glob("fuera*"))


# --- With songs

@pytest.mark.parametrize("kind", ["flac", "mp3"])
def test_with_the_songs_of_an_album(bench, clip, root, data_dir, kind):
    album = {**mb_replay.album("clear"), "tagged": True}
    mine, other = clip(), clip(".mkv")
    ident = send(bench, {**samples.album_files(album, bench.tones, kind), "El clip.mp4": mine, "Vídeos/otro.mkv": other})
    done = bench.get(ident)
    assert done["state"] == "done", done  # the songs say which album it is
    folder = root / done["data"]["imported"]["folder"]
    assert (folder / "otro.mkv").read_bytes() == other
    (root.parent / "mio.mp4").write_bytes(mine)
    said = tags.read_fields(folder / "El clip.mp4")
    song = tags.read_fields(next(folder.glob(f"*.{kind}")))
    assert [said[k] for k in ("album", "albumartist", "year", "mb_albumid")] == [song[k] for k in ("album", "albumartist", "year", "mb_albumid")] and said["title"] == "El clip"
    assert packets(folder / "El clip.mp4") == packets(root.parent / "mio.mp4")
    [one] = index.albums(data_dir)
    assert (one["videos"], one["tracks"]) == (2, len(album["tracks"]) + 2)


def test_two_albums_and_a_video_of_neither(bench, clip):
    files = {f"{n}/{k}": v for n in (1, 2) for k, v in simple(bench, n).items()}
    first = send(bench, {**files, "suelto.mkv": clip(".mkv"), "2/clip.mkv": clip(".mkv"), "3.mp4": clip(album="Disco 1")})
    found = {i["title"]: i["data"] for i in bench.store.imports(("waiting",))}
    assert len(found) == 3 and bench.get(first)
    films = {t: [f["name"] for f in d.get("films", [])] for t, d in found.items()}
    assert films["Grupo 1 - Disco 1"] == ["3.mp4"] and films["Grupo 2 - Disco 2"] == ["2/clip.mkv"]
    assert [d["tracks"][0]["name"] for d in found.values() if d["tracks"][0].get("video")] == ["suelto.mkv"]


def test_undo_and_again(bench, clip, root, data_dir):
    ident = send(bench, {**simple(bench), "a.mp4": clip(), "b.mkv": clip(".mkv")})
    bench.decide(ident, action="as_is")
    bench.run()
    first = names(root)
    assert len(first) == 4 and bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "P")
    bench.run()
    item = bench.get(ident)
    assert names(root) == [] and item["reason"] == "undone" and len(item["data"]["films"]) == 2 and index.albums(data_dir) == []
    bench.decide(ident, action="as_is")
    bench.run()
    assert names(root) == first


def test_discarding_what_came_out_goes_to_the_trash(bench, clip, root):
    ident = send(bench, {**simple(bench), "b.mkv": clip(".mkv")})
    bench.decide(ident, action="as_is")
    bench.run()
    bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "P")
    bench.run()
    bench.decide(ident, action="discard")
    bench.run()
    assert sorted(n.rpartition("/")[2] for n in names(root) if n.startswith("_papelera/")) == ["01 Tema 1.flac", "02 Tema 2.flac", "b.mkv"]


# --- Videos alone

async def test_correct_and_import(client, bench, clip, root, data_dir):  # noqa: F811
    ident = send(bench, {"v/uno.mp4": clip(), "v/dos.mkv": clip(".mkv")})
    item = bench.get(ident)
    assert item["reason"] == "only_videos" and len(item["data"]["tracks"]) == 2
    bench.decide(ident, action="as_is")
    bench.run()
    assert bench.get(ident)["reason"] == "missing_data"
    by = {t["name"]: t["stored"] for t in bench.get(ident)["data"]["tracks"]}
    body = {"action": "correct", "version": bench.get(ident)["version"], "fields": {"artist": "Grupo", "albumartist": "Grupo", "album": "En vivo", "year": 1999},
            "each": {by["v/uno.mp4"]: {"title": "Primero", "track": 1}, by["v/dos.mkv"]: {"title": "Segundo", "track": 2}}}
    status, got = await ask(client, "POST", f"/api/imports/{ident}/decide", json=body)
    assert status == 200, got
    bench.run()
    assert bench.get(ident)["reason"] == "only_videos", bench.get(ident)
    bench.decide(ident, action="as_is")
    bench.run()
    assert names(root) == ["Grupo/En vivo/01 Primero.mp4", "Grupo/En vivo/02 Segundo.mkv"]
    assert (root / "Grupo/En vivo/02 Segundo.mkv").read_bytes() == clip(".mkv")
    said = tags.read_fields(root / "Grupo/En vivo/01 Primero.mp4")
    assert [said[k] for k in ("title", "artist", "album", "year", "track")] == ["Primero", "Grupo", "En vivo", 1999, 1]
    [one] = index.albums(data_dir)
    assert (one["album"], one["albumartist"], one["videos"], one["tracks"]) == ("En vivo", "Grupo", 2, 2)


def test_add_a_video_to_an_album_that_is_there(bench, clip, root, data_dir):
    bench.import_as_is(samples.simple_album(1))
    before = tree_state(root, files_only=True)
    ident = send(bench, {"El clip.mp4": clip(title="Clip", album="Disco 1", albumartist="Grupo 1"), "Otro.mkv": clip(".mkv")}, extract=True)
    both = {i["data"]["tracks"][0]["name"]: i["id"] for i in bench.store.imports(("waiting",))}
    assert set(both) == {"El clip.mp4", "Otro.mkv"}
    bench.decide(both["El clip.mp4"], action="complete", path="Grupo 1/Disco 1")
    bench.run()
    assert bench.get(both["El clip.mp4"])["state"] == "done", bench.get(ident)
    now = tree_state(root, files_only=True)
    assert {k: now[k] for k in before} == before and set(now) - set(before) == {"Grupo 1/Disco 1/El clip.mp4", "Grupo 1/Disco 1/El clip.m4a"}
    [one] = index.albums(data_dir)
    assert (one["videos"], one["tracks"]) == (1, 4)


def test_join(bench, clip, root):
    songs = send(bench, simple(bench))
    video = send(bench, {"a.mp4": clip(album="Disco 1", albumartist="Grupo 1")})
    bench.decide(video, action="join", into=songs)
    bench.run()
    data = bench.get(songs)["data"]
    assert len(data["tracks"]) == 2 and [f["name"] for f in data["films"]] == ["a.mp4"]
    other = send(bench, {"b.mkv": clip(".mkv")})
    bench.decide(songs, action="join", into=other)
    bench.run()
    data = bench.get(other)["data"]
    assert len(data["tracks"]) == 2 and sorted(f["name"] for f in data["films"]) == ["a.mp4", "b.mkv"]
    bench.decide(other, action="as_is")
    bench.run()
    assert len(names(root)) == 4


# --- Taking the sound out while importing

def test_with_their_sound(bench, clip, root, data_dir):
    ident = send(bench, {**simple(bench), "El clip.mp4": clip(title="Clip"), "otro.webm": clip(".webm"), "mudo.mp4": clip(".mp4", "-an")}, extract=True)
    bench.decide(ident, action="as_is")
    bench.run()
    item = bench.get(ident)
    assert item["state"] == "done", item
    assert {"El clip.m4a", "otro.m4a"} < {n.rpartition("/")[2] for n in names(root)} and not (root / "Grupo 1/Disco 1/mudo.m4a").exists()
    assert [x["name"] for x in item["data"]["not_extracted"]] == ["mudo.mp4"]
    said = tags.read_fields(root / "Grupo 1/Disco 1/El clip.m4a")
    assert (said["title"], said["album"], said["albumartist"]) == ("Clip", "Disco 1", "Grupo 1")
    assert tags.read_fields(root / "Grupo 1/Disco 1/otro.m4a")["album"] == "Disco 1"
    [one] = index.albums(data_dir)
    assert (one["tracks"], one["videos"]) == (7, 3)
    bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "P")
    bench.run()
    data = bench.get(ident)["data"]
    assert names(root) == [] and len(data["tracks"]) == 2 and len(data["films"]) == 3  # what was made of them is not kept


def test_the_sound_does_not_take_a_name(bench, clip, root):
    ident = send(bench, {**simple(bench), "01 Tema 1.mp4": clip(), "clip.mp4": clip(), "clip.mov": clip(".mov")}, extract=True)
    bench.decide(ident, action="as_is")
    bench.run()
    assert bench.get(ident)["state"] == "done" and names(root) == [f"Grupo 1/Disco 1/{n}" for n in (
        "01 Tema 1.flac", "01 Tema 1.m4a", "01 Tema 1.mp4", "02 Tema 2.flac", "clip (2).m4a", "clip.m4a", "clip.mov", "clip.mp4")]


def test_a_cut_at_any_moment(bench, clip, root, data_dir):
    bench.choose(find={"lyrics": False})
    files, wanted = {**simple(bench), "a.mp4": clip(), "b.mkv": clip(".mkv")}, None
    for n in range(0, 40, 2):
        ident = send(bench, files, extract=True)
        bench.decide(ident, action="as_is")
        died = bench.crash_at(n)
        bench.restart()
        bench.run()
        wanted = wanted or names(root)
        assert bench.get(ident)["state"] == "done" and names(root) == wanted and len(wanted) == 6, n
        bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "P")
        bench.crash_at(n)
        bench.restart()
        bench.run()
        assert names(root) == [] and len(bench.get(ident)["data"]["films"]) == 2, n
        if not died:
            return
    raise AssertionError("no termina")


async def test_through_the_web(client, bench, clip):  # noqa: F811
    from mlm.settings import MIB
    base, made = {"X": clip(".mkv")}, await ask(client, "POST", "/api/uploads")
    ident = made[1]["id"]
    _, entry = await ask(client, "POST", f"/api/uploads/{ident}/files", json={"name": "c.zip", "size": len(z := make_zip({"v/a.mkv": base["X"]}))})
    assert len(z) < MIB
    await ask(client, "POST", f"/api/uploads/{ident}/files/{entry['file']}?offset=0", data=z)
    assert (await ask(client, "POST", f"/api/uploads/{ident}/finish", json={"extract": "sí"}))[0] == 400
    assert (await ask(client, "POST", f"/api/uploads/{ident}/finish", json={"extract": True}))[0] == 200
    bench.run()
    _, got = await ask(client, "GET", f"/api/imports/{ident}")
    assert got["reason"] == "only_videos" and got["extract"] is True and got["tracks"][0]["video"]
    assert (await ask(client, "GET", f"/api/imports/{ident}/cover"))[0] == 404


def test_a_service_that_is_down_does_not_keep_the_rest_waiting(bench, offline, root, monkeypatch):
    """Each search may take half a minute, and there may be many albums."""
    from mlm import convert
    from test_convert import make
    make(root / "G" / "a.wav")
    bench.run()
    for n in (1, 2, 3, 4):
        bench.upload_album(samples.simple_album(n))
    for _ in range(20):  # until all of them are only to be asked again
        bench.worker.step()
    for i in bench.store.imports():
        bench.store.update(i["id"], not_before=1)
    path = root / "G" / "a.wav"
    bench.store.create_edit("e" * 32, "u1", "P", "a.wav", {"kind": "convert", "group": "g" * 32, "path": "G/a.wav", "to": None, "version": convert.seen(path.stat())})
    new = bench.upload_album(samples.simple_album(9))
    while bench.store.get_edit("e" * 32)["state"] != "done" or bench.get(new)["state"] != "waiting":
        bench.worker.step()
    assert bench.store.get_edit("e" * 32)["state"] == "done" and bench.get(new)["reason"] == "service_down"
    old = [i for i in bench.store.imports() if i["id"] != new]
    assert {i["state"] for i in old} == {"waiting"}  # a person may decide about them meanwhile
    bench.run()
    assert {i["state"] for i in bench.store.imports()} == {"waiting"}


@pytest.mark.parametrize("error, reason, times", [(PermissionError(13, "no"), "not_allowed", 1), (OSError(5, "no"), "failed", 5)])
def test_a_library_that_does_not_let_write_is_not_tried_for_ever(bench, root, monkeypatch, error, reason, times):
    """Each time, the sound of the videos would be extracted again."""
    from mlm.guard import OpenLibrary
    ident, tried = bench.upload_album(samples.simple_album(1)), []
    bench.run()

    def refuse(*a, **k):
        tried.append(1)
        raise error
    monkeypatch.setattr(OpenLibrary, "copy_in", refuse)
    bench.decide(ident, action="as_is")
    for _ in range(25):  # after each one, another to clean what was left
        bench.worker.step()
        if bench.get(ident)["not_before"]:
            bench.store.update(ident, not_before=0)
    assert (bench.get(ident)["state"], bench.get(ident)["reason"], len(tried)) == ("waiting", reason, times)
    assert not list(root.rglob("*.flac")) and not bench.store.pending()
    monkeypatch.undo()
    bench.decide(ident, action="as_is")
    bench.run()
    assert bench.get(ident)["state"] == "done"
