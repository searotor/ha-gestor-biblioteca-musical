"""Videos: known as such, played as they are, and with tags only where that is safe."""

import subprocess
import sys
from functools import cache
from pathlib import Path

import pytest

import samples
from conftest import names, tree_state
from mlm import index, tags, videos
from test_web import USER, WRITE, ask, client  # noqa: F401

CODECS = {".mp4": [], ".ts": [], ".mpg": ["-c:v", "mpeg2video", "-r", "25", "-c:a", "mp2"], ".wmv": ["-c:v", "wmv2", "-c:a", "wmav2"], ".m4v": [], ".mov": [], ".mkv": [], ".avi": ["-c:v", "mpeg4", "-c:a", "mp3"], ".webm": ["-c:v", "libvpx", "-c:a", "libvorbis"]}


@cache
def film(suffix: str, tmp, *more) -> bytes:
    out = tmp / f"film{len(more)}{suffix}"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=1:size=64x48:rate=5", "-f", "lavfi", "-i", "sine=duration=1",
                    *(CODECS[suffix] or ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"]), *more, "-y", str(out)], check=True)
    return out.read_bytes()


def packets(path) -> str:
    """What there is to see and hear, without the code under test."""
    return subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-map", "0:V?", "-map", "0:a?", "-c", "copy", "-f", "framemd5", "-"], check=True, capture_output=True, text=True).stdout


@pytest.fixture
def put(root, tones):
    def _put(rel, *more, **said):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(film(path.suffix, tones, *more))
        if said:
            tags.apply_changes(path, said)
        return path
    return _put


@pytest.fixture
def mixed(bench, sample, put):
    sample("flac", "Grupo/Disco/01 Tema", album="Disco", albumartist="Grupo", title="Tema")
    put("Grupo/Disco/02 Clip.mp4", album="Disco", albumartist="Grupo", title="Clip", track=2)
    put("Grupo/Disco/Vídeos/Concierto.mkv")
    put("Grupo/En directo/Gira.avi")
    bench.run()
    return bench


def test_which_ones_are(tmp_path, tones, sample):
    from test_convert import make
    make(tmp_path / "m.mp4")
    for name, content, is_one in (("a.mp4", film(".mp4", tones), True), ("b.mp4", film(".mp4", tones, "-an"), True), ("c.mp4", b"\0\0\0\x08ftyp" * 9000, False),
                                  ("d.mp4", b"\0\0\0\x01moov" + b"\xff" * 99, False), ("e.mp4", b"", False), ("f.MKV", b"x", True), ("g.mp3", b"x", False)):
        (tmp_path / name).write_bytes(content)
        assert videos.is_video(tmp_path / name) == is_one, name
    assert not videos.is_video(tmp_path / "m.mp4")
    tags.apply_changes(tmp_path / "m.mp4", {"cover": samples.image("red")})  # a cover is not a video
    assert not videos.is_video(tmp_path / "m.mp4")


def test_they_are_in_their_album(mixed, data_dir):
    found = {a["album"]: a for a in index.albums(data_dir)}
    assert set(found) == {"Disco", "En directo"}
    assert [(found[a]["tracks"], found[a]["videos"]) for a in ("Disco", "En directo")] == [(3, 2), (1, 1)]
    assert found["Disco"]["formats"] == ["FLAC", "Vídeo"] and found["En directo"]["albumartist"] == "Grupo"
    songs = {s["path"].rpartition("/")[2]: (s["video"], s["editable"]) for s in index.album(data_dir, found["Disco"]["id"])["songs"]}
    assert songs == {"01 Tema.flac": (False, True), "02 Clip.mp4": (True, True), "Concierto.mkv": (True, False)}
    assert mixed.store.meta("others") == 0 and mixed.store.meta("index")["files"] == 4
    assert [a["album"] for a in index.albums(data_dir, missing="letras")] == []  # nobody misses the words of a video


async def edit(client, bench, wanted, **body):  # noqa: F811
    status, got = await ask(client, "GET", f"/api/editable?{wanted}")
    assert status == 200, got
    status, made = await ask(client, "POST", "/api/edits", json={"songs": [{k: s[k] for k in ("path", "version")} for s in got["songs"]], **body})
    assert status == 200, made
    bench.run()
    return got, bench.store.get_edit(made["id"])


@pytest.mark.parametrize("suffix,more", [(".mp4", ()), (".mp4", ("-movflags", "+faststart")), (".mp4", ("-an",)), (".m4v", ()), (".mov", ())])
async def test_edit_and_go_back(client, bench, root, put, data_dir, suffix, more):  # noqa: F811
    path = put(f"G/D/uno{suffix}", *more)
    bench.run()
    before, seen = path.read_bytes(), packets(path)
    [one] = index.albums(data_dir)
    _, done = await edit(client, bench, f"album={one['id']}", fields={"title": "Ñu", "artist": "A; B", "album": "En vivo", "year": 1999, "genres": "Rock; Pop"})
    assert done["state"] == "done", (done["reason"], done["message"])
    now = tags.read_fields(path)
    assert [now[k] for k in ("title", "artists", "album", "year", "genres")] == ["Ñu", ["A", "B"], "En vivo", 1999, ["Rock", "Pop"]] and packets(path) == seen
    assert done["size"] < len(before)  # only the tags are kept, not another video
    [again] = index.albums(data_dir)
    assert (again["album"], again["formats"], again["genres"]) == ("En vivo", ["Vídeo"], ["Rock", "Pop"])
    assert (await ask(client, "POST", f"/api/edits/{done['id']}/undo"))[0] == 200
    bench.run()
    assert path.read_bytes() == before and index.albums(data_dir)[0]["formats"] == ["Vídeo"]


async def test_an_album_with_videos_can_be_edited(client, mixed, root, data_dir):  # noqa: F811
    ident = next(a["id"] for a in index.albums(data_dir) if a["album"] == "Disco")
    film_before = (root / "Grupo/Disco/Vídeos/Concierto.mkv").read_bytes()
    got, done = await edit(client, mixed, f"album={ident}", fields={"album": "Disco nuevo"})
    assert got["left"] == ["Grupo/Disco/Vídeos/Concierto.mkv"] and [s["video"] for s in got["songs"]] == [False, True]
    assert done["state"] == "done" and (root / "Grupo/Disco/Vídeos/Concierto.mkv").read_bytes() == film_before
    assert next(a for a in index.albums(data_dir) if a["id"] == ident)["album"] == "Disco nuevo"


async def test_cover_with_videos(client, mixed, data_dir, root):  # noqa: F811
    ident = next(a["id"] for a in index.albums(data_dir) if a["album"] == "Disco")
    r = await client.post("/api/images", data=samples.image("green"), headers=WRITE)
    image = (await r.json())["id"]
    _, got = await ask(client, "GET", f"/api/editable?album={ident}")
    seen = packets(root / "Grupo/Disco/02 Clip.mp4")
    _, done = await edit(client, mixed, f"album={ident}", picture={"scope": {"album": ident}, "folders": got["picture"]["folders"], "image": image, "embed": True})
    assert done["state"] == "done", (done["reason"], done["message"])
    assert tags.read_fields(root / "Grupo/Disco/02 Clip.mp4")["cover"] and packets(root / "Grupo/Disco/02 Clip.mp4") == seen


async def test_what_cannot_be_written_is_said(client, mixed, data_dir, root):  # noqa: F811
    before = tree_state(root)
    ident = next(a["id"] for a in index.albums(data_dir) if a["album"] == "En directo")
    status, got = await ask(client, "GET", f"/api/editable?album={ident}")
    assert status == 409 and "Ninguno" in got["error"]
    for body in ({"songs": [{"path": "Grupo/En directo/Gira.avi", "version": "x"}], "fields": {"title": "x"}},):
        assert (await ask(client, "POST", "/api/edits", json=body))[0] == 409
    assert tree_state(root) == before


async def test_they_are_played_but_not_converted(client, mixed, root):  # noqa: F811
    assert (await ask(client, "GET", "/api/formats"))[1]["files"] == []
    r = await client.get("/api/listen", params={"path": "Grupo/Disco/Vídeos/Concierto.mkv"}, headers={**USER, "Range": "bytes=0-9"})
    assert r.status == 206 and r.content_type == "video/x-matroska" and await r.read() == (root / "Grupo/Disco/Vídeos/Concierto.mkv").read_bytes()[:10]
    r = await client.get("/api/listen", params={"path": "Grupo/Disco/02 Clip.mp4"}, headers=USER)
    assert r.status == 200 and r.content_type == "video/mp4"


async def test_names_that_lead_out(client, root, tmp_path, tones, bench):  # noqa: F811
    (tmp_path / "fuera.mp4").write_bytes(film(".mp4", tones))
    (root / "G").mkdir()
    (root / "G" / "enlace.mp4").symlink_to(tmp_path / "fuera.mp4")
    bench.run()
    assert index.albums(bench.data_dir) == []
    for path in ("G/enlace.mp4", "../fuera.mp4", "_papelera/a.mp4", "G/.oculto.mp4"):
        assert (await client.get("/api/listen", params={"path": path}, headers=USER)).status == 404, path


def test_folders_say_which_ones_are_and_take_them(mixed, root, data_dir):
    from mlm import folders
    from test_folders import act
    assert folders.listing(mixed.library, "Grupo/Disco")["videos"] == ["02 Clip.mp4"]
    act(mixed, "move", "Grupo/En directo", "Grupo/Gira 99")
    assert [a["path"] for a in index.albums(data_dir) if a["videos"] == 1] == ["Grupo/Gira 99"]
    act(mixed, "delete", "Grupo/Gira 99")
    assert "Grupo/Gira 99" not in [a["path"] for a in index.albums(data_dir)] and any("_papelera" in n for n in names(root))


def test_after_every_cut(bench, root, put):
    """Rule 2: an edit of a video is made whole or not at all."""
    path = put("G/D/uno.mp4", title="Antes")
    bench.run()
    before = packets(path)
    for n in range(40):
        from mlm import songs
        ident = bench.store.new_id()
        version = songs.read(bench.library, "G/D/uno.mp4")["version"]
        bench.store.create_edit(ident, "u1", "Persona", "uno", {"songs": [{"path": "G/D/uno.mp4", "version": version}], "fields": {"title": f"T{n}"}, "each": {}})
        cut = bench.crash_at(n)
        bench.restart()
        bench.run()
        assert bench.store.get_edit(ident)["state"] == "done" and tags.read_fields(path)["title"] == f"T{n}" and packets(path) == before
        assert names(root) == ["G/D/uno.mp4"]
        if not cut:
            return
    raise AssertionError("no termina")


def test_a_light_copy_keeps_the_tags_of_a_video(mixed, tmp_path):
    import json
    import zipfile
    from mlm import copies
    clip = mixed.root / "Grupo/Disco/02 Clip.mp4"
    clip.write_bytes(clip.read_bytes() + (40 * 1024 ** 2).to_bytes(4, "big") + b"free" + bytes(40 * 1024 ** 2 - 8))  # videos are big
    copies.light(mixed.library, mixed.store, mixed.settings, tmp_path / "c.zip", lambda *a: None)
    with zipfile.ZipFile(tmp_path / "c.zip") as z:
        assert [s["path"] for s in json.loads(z.read(copies.INDEX))["songs"]] == ["Grupo/Disco/01 Tema.flac", "Grupo/Disco/02 Clip.mp4"]


# --- What the audit found -----------------------------------------------------------------------------------

def box(name: bytes, content: bytes) -> bytes:
    return (len(content) + 8).to_bytes(4, "big") + name + content


@pytest.mark.parametrize("hole", [True, False])
def test_a_video_cannot_ask_for_all_the_memory(root, tones, bench, data_dir, hole):
    """A cover of 300 MB that takes nothing on disk, or millions of empty parts."""
    whole, path = film(".mp4", tones), root / "G" / "D" / "x.mp4"
    path.parent.mkdir(parents=True)
    at = whole.index(b"moov") - 4
    size = int.from_bytes(whole[at:at + 4], "big")
    moov, big = whole[at + 8:at + size].replace(b"udta", b"free"), 300 * 1024 ** 2
    with open(path, "wb") as f:
        f.write(whole[:at])
        if hole:
            around = 8 * 4 + 4  # covr, ilst, meta with its version, udta
            f.write((size + around + big).to_bytes(4, "big") + b"moov" + moov + (around + big).to_bytes(4, "big") + b"udta" + (around - 8 + big).to_bytes(4, "big")
                    + b"meta" + bytes(4) + (16 + big).to_bytes(4, "big") + b"ilst" + (8 + big).to_bytes(4, "big") + b"covr")
            f.truncate(f.tell() + big)
        else:
            f.write(box(b"moov", moov + box(b"free", b"") * 200_000))
    assert videos.is_video(path)
    code = ("import resource, sys; from pathlib import Path; from mlm import tags\nbase = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
            "try: tags.open_media(Path(sys.argv[1]))\nexcept tags.UnsupportedFile: print((resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - base) // 1024)")
    done = subprocess.run([sys.executable, "-c", code, str(path)], capture_output=True, text=True, check=True, cwd=Path(__file__).parents[1])
    assert int(done.stdout) < 100, done.stdout
    bench.run()
    assert [(a["album"], a["videos"]) for a in index.albums(data_dir)] == [("D", 1)]  # by its name


def test_many_folders_with_videos(bench, data_dir, monkeypatch):
    """The songs of the library are gone through once, not once for each folder."""
    from beets.library import Item, Library
    with index._beets(bench.library, data_dir) as lib:
        with lib.transaction():
            for n in range(60):
                lib.add_album([Item(path=str(bench.root / f"G/{n}/01.flac").encode(), album=str(n), albumartist="G", format="FLAC")])
        real, times = Library.items, []
        monkeypatch.setattr(Library, "items", lambda self, *a, **kw: times.append(1) or real(self, *a, **kw))
    index._add_videos(bench.library, data_dir, [f"G/{n}/Vídeos/x.mkv" for n in range(60)])
    assert len(times) == 1 and {(a["tracks"], a["videos"]) for a in index.albums(data_dir)} == {(2, 1)}


async def test_the_words_of_a_song_with_the_same_name_as_a_video(client, bench, root, put, sample, data_dir):  # noqa: F811
    tags.apply_changes(sample("flac", "G/D/01 Tema", album="D", albumartist="G"), {"lyrics": None})
    put("G/D/01 Tema.mp4", album="D", albumartist="G")
    (root / "G/D/01 Tema.lrc").write_text("de la canción")
    bench.run()
    ident = index.albums(data_dir)[0]["id"]
    _, got = await ask(client, "GET", f"/api/editable?album={ident}")
    song, clip = sorted(got["songs"], key=lambda s: s["video"])
    assert song["fields"]["lyrics"] == "de la canción" and clip["fields"]["lyrics"] is None
    await edit(client, bench, f"album={ident}", fields={"year": 1980}, each={song["path"]: {"lyrics": "otra"}})
    assert (root / "G/D/01 Tema.lrc").read_text() == "otra\n" and tags.read_fields(root / "G/D/01 Tema.mp4")["year"] == 1980
    _, got = await ask(client, "GET", f"/api/editable?album={ident}")
    await edit(client, bench, f"songs={next(s['id'] for s in got['songs'] if s['video'])}", fields={"lyrics": "del vídeo"})
    assert (root / "G/D/01 Tema.lrc").read_text() == "otra\n" and tags.read_fields(root / "G/D/01 Tema.mp4")["lyrics"] == "del vídeo"


async def test_one_with_an_unusual_structure_does_not_stop_the_rest(client, bench, root, put, sample, data_dir):  # noqa: F811
    song = sample("flac", "G/D/01 Tema", album="D", albumartist="G")
    tags.apply_changes(song, {"genres": ["Rock"]})
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(put("G/D/02 Clip.mp4")), "-c", "copy", "-metadata", "genre=Rock", "-metadata", "album=D", "-metadata", "album_artist=G",
                    "-movflags", "empty_moov", "-frag_duration", "300000", str(root / "G/D/03 Clip.mp4")], check=True)
    (root / "G/D/02 Clip.mp4").unlink()
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=duration=1", "-metadata", "album=D", "-metadata", "album_artist=G", str(root / "G/D/04 Solo sonido.mov")], check=True)
    bench.run()
    odd = (root / "G/D/03 Clip.mp4").read_bytes()
    total = sum(len(a["paths"]) for a in index.with_genres(data_dir, {"Rock"}))
    _, made = await ask(client, "POST", "/api/genres/change", WRITE, json={"names": ["Rock"], "to": "Metal", "confirmed": total})
    bench.run()
    _, got = await ask(client, "GET", f"/api/genres/changes/{made['id']}")
    assert [a["state"] for a in got["albums"]] == ["done"] and "03 Clip.mp4" in got["albums"][0]["message"]
    assert tags.read_fields(song)["genres"] == ["Metal"] and (root / "G/D/03 Clip.mp4").read_bytes() == odd
    _, got = await ask(client, "GET", f"/api/editable?album={index.albums(data_dir)[0]['id']}")
    assert got["left"] == ["G/D/03 Clip.mp4"]
    await edit(client, bench, f"album={index.albums(data_dir)[0]['id']}", fields={"year": 1980})
    assert tags.read_fields(root / "G/D/04 Solo sonido.mov")["year"] == 1980


def test_the_album_is_that_of_its_songs(bench, root, put, sample, data_dir):
    song = sample("flac", "G/D/02 Tema", album="Disco bueno", albumartist="Grupo bueno")
    tags.apply_changes(song, {"year": 1999})
    put("G/D/01 Clip.mkv")
    put("G/D/Clips/x.mkv")
    put("G/D/Vídeos/y.mp4", album="Disco bueno", albumartist="Grupo bueno")
    bench.run()

    def seen():
        return [(a["album"], a["albumartist"], a["year"], a["path"], a["videos"]) for a in index.albums(data_dir)]
    right = [("Disco bueno", "Grupo bueno", 1999, "G/D", 3)]
    assert seen() == right
    ident = index.albums(data_dir)[0]["id"]
    assert index.folders_of(data_dir, "G/D") == 1 and index.cover_folders(data_dir, ident) == ["G/D"]
    # Changing the title of all its songs is changing the whole album.
    assert index.partial_albums(data_dir, ["G/D/02 Tema.flac"]) == set()
    files = [s["path"] for s in index.album(data_dir, ident)["songs"]]
    index.add_album(bench.library, data_dir, sorted(files))  # as when it comes back from the trash
    assert seen() == right


async def test_pieces_of_two_versions_are_not_mixed(client, mixed, root):  # noqa: F811
    url, whole = "/api/listen?path=Grupo/Disco/02 Clip.mp4", (root / "Grupo/Disco/02 Clip.mp4").read_bytes()
    r = await client.get(url, headers={**USER, "Range": "bytes=0-9"})
    assert r.status == 206
    r = await client.get(url, headers={**USER, "Range": "bytes=5-9", "If-Range": r.headers["ETag"]})
    assert r.status == 206 and await r.read() == whole[5:10]
    r = await client.get(url, headers={**USER, "Range": "bytes=5-9", "If-Range": '"otra"'})
    assert r.status == 200 and await r.read() == whole


def test_the_others_are_not_even_opened(bench, root, tones, data_dir, monkeypatch):
    from beets.library import Item
    (root / "G" / "D").mkdir(parents=True)
    for name in ("a.wmv", "b.ogv", "c.mkv"):
        (root / "G/D" / name).write_bytes(film(".mkv", tones))
    bench.run()
    monkeypatch.setattr(Item, "from_path", lambda path: pytest.fail("abierto"))
    monkeypatch.setattr(Item, "read", lambda self, *a: pytest.fail("abierto"))
    files = [f"G/D/{n}" for n in ("a.wmv", "b.ogv", "c.mkv")]
    index.add_album(bench.library, data_dir, files)
    index.reread(bench.library, data_dir, files)
    assert [(a["album"], a["videos"]) for a in index.albums(data_dir)] == [("D", 3)]


def test_part_of_an_album_of_videos(bench, put, data_dir):
    for n in "ab":
        put(f"G/D/{n}.mp4", album="D", albumartist="G")
    bench.run()
    assert index.partial_albums(data_dir, ["G/D/a.mp4"]) == {"G/D/a.mp4"} and index.partial_albums(data_dir, ["G/D/a.mp4", "G/D/b.mp4"]) == set()


@pytest.mark.parametrize("asked", [{}, {"Range": "bytes=0-"}])
async def test_leaving_in_the_middle_is_not_an_error(client, root, bench, caplog, asked):  # noqa: F811
    """A browser goes away every time that somebody changes the song or moves along it."""
    import asyncio
    from mlm.web_convert import LISTENERS
    (root / "G").mkdir()
    with open(root / "G/largo.mkv", "wb") as f:
        f.truncate(200 * 1024 ** 2)
    for _ in range(3):
        r = await client.get("/api/listen?path=G/largo.mkv", headers={**USER, **asked})
        assert await r.content.read(1000)
        r.close()
    for _ in range(100):
        if not client.app[LISTENERS]["now"]:
            break
        await asyncio.sleep(0.05)
    assert not client.app[LISTENERS]["now"] and not [r for r in caplog.records if r.levelname == "ERROR"]
