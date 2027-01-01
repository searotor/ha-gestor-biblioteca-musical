"""The sound of a video, in a file of its own; and M4V and MOV as MP4. The video never changes."""

import subprocess

import pytest

import samples
from conftest import names, tree_state
from mlm import index, tags
from test_videos import film, packets, put  # noqa: F401
from test_web import USER, WRITE, ask, client  # noqa: F401

OPUS = ["-c:v", "libvpx", "-c:a", "libopus"]


def heard(path) -> str:
    return subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-map", "0:a:0", "-f", "md5", "-"], check=True, capture_output=True, text=True).stdout


async def found(client, bench):  # noqa: F811
    out = []
    for a in index.albums(bench.data_dir):
        out += (await ask(client, "GET", f"/api/videos?album={a['id']}"))[1]["videos"]
    return out


async def take_out(client, bench, *paths, **more):  # noqa: F811
    listed = [f for f in await found(client, bench) if not paths or f["path"] in paths]
    status, made = await ask(client, "POST", "/api/conversions", json={"files": [{k: f[k] for k in ("path", "version")} for f in listed], "to": "suggested", "videos": True, **more})
    if status != 200:
        return status, made
    bench.run()
    return status, (await ask(client, "GET", f"/api/conversions/{made['id']}"))[1]


@pytest.mark.parametrize("name,more,to,same", [
    ("a.mp4", (), "m4a", True), ("a.m4v", (), "m4a", True), ("a.mov", (), "m4a", True), ("a.mkv", (), "m4a", True), ("a.avi", (), "mp3", True),
    ("b.mp4", ("-c:a", "alac"), "m4a", True), ("b.mkv", ("-c:a", "flac"), "flac", True), ("b.mkv", ("-c:a", "libmp3lame"), "mp3", True), ("c.ts", (), "m4a", True),
    ("a.webm", (), "m4a", False), ("b.mov", ("-c:a", "pcm_s16le"), "flac", True), ("b.mkv", ("-c:a", "ac3"), "m4a", False), ("d.mpg", (), "m4a", False), ("d.wmv", (), "m4a", False)])
async def test_the_sound_as_it_is_if_it_can_be(client, bench, root, put, name, more, to, same):  # noqa: F811
    path = put(f"Grupo/Disco/{name}", *more)
    bench.run()
    before = tree_state(root, files_only=True)
    [seen] = await found(client, bench)
    assert seen["sound"] in ({"copy", "unknown"} if same and "pcm" not in str(more) else {"convert"}), seen
    _, got = await take_out(client, bench)
    [one] = got["songs"]
    assert one["state"] == "done", (one["reason"], one["message"])
    assert (one["to"], one["identical"]) == (to, same) and got["video"] and got["retirable"] == 0
    new = root / one["new"]
    assert new.name == f"{path.stem}.{to}" and tags.open_media(new).length == pytest.approx(1, abs=0.2)
    if same and path.suffix != ".ts" and to != "mp3":  # an MP3 of its own says where to begin
        assert heard(new) == heard(path)
    assert {k: v for k, v in tree_state(root, files_only=True).items() if k in before} == before
    fields = tags.read_fields(new)
    assert (fields["title"], fields["artist"], fields["album"], fields["albumartist"]) == (path.stem, "Grupo", "Disco", "Grupo")
    [album] = index.albums(bench.data_dir)
    assert (album["tracks"], album["videos"]) == (2, 1)
    assert (await ask(client, "POST", f"/api/conversions/{got['id'] if 'id' in got else ''}/undo", json={}))[0] in (200, 404)


async def test_its_data_and_going_back(client, bench, root, put, sample):  # noqa: F811
    sample("flac", "G/D/01 Tema", album="Disco", albumartist="Grupo", title="Tema")
    tags.apply_changes(root / "G/D/01 Tema.flac", {"year": 1999})
    put("G/D/02 Clip.mp4", title="Clip", artist="Otra", album="Disco", albumartist="Grupo", track=2, genres=["Pop"], cover=samples.image("red"))
    bench.run()
    before = tree_state(root, files_only=True)
    bench.store.set_meta("others", 5)
    _, made = await take_out(client, bench)
    fields = tags.read_fields(root / "G/D/02 Clip.m4a")
    assert [fields[k] for k in ("title", "artist", "album", "year", "track", "genres")] == ["Clip", "Otra", "Disco", 1999, 2, ["Pop"]] and fields["cover"]
    ident = bench.store.history()[0]["ref"].rpartition("/")[2]
    assert bench.store.meta("others") == 5  # a video is not one of the songs to convert
    assert (await ask(client, "POST", f"/api/conversions/{ident}/retire", json={"files": 1}))[0] == 409  # the video never goes to the trash with this
    assert (await ask(client, "POST", f"/api/conversions/{ident}/undo", json={}))[0] == 200
    bench.run()
    assert tree_state(root, files_only=True) == before and index.albums(bench.data_dir)[0]["tracks"] == 2


async def test_if_the_video_is_gone_its_sound_stays(client, bench, root, put):  # noqa: F811
    path = put("G/D/a.mp4")
    bench.run()
    await take_out(client, bench)
    ident = bench.store.history()[0]["ref"].rpartition("/")[2]
    path.unlink()
    await ask(client, "POST", f"/api/conversions/{ident}/undo", json={})
    bench.run()
    assert (root / "G/D/a.m4a").exists() and (await ask(client, "GET", f"/api/conversions/{ident}"))[1]["songs"][0]["reason"] == "original_gone"


async def test_names_taken_and_what_cannot_be(client, bench, root, put, sample):  # noqa: F811
    sample("aac", "G/D/a", album="D")
    put("G/D/a.mp4")
    put("G/D/mudo.mp4", "-an")
    put("G/D/dos.mkv", "-map", "0:v", "-map", "1:a", "-map", "1:a")
    bench.run()
    before = tree_state(root, files_only=True)
    status, got = await take_out(client, bench, "G/D/a.mp4")
    assert status == 409 and got["taken"] == ["G/D/a.m4a"]
    for name in ("mudo.mp4", "dos.mkv"):
        assert (await take_out(client, bench, f"G/D/{name}"))[0] == 400
    assert tree_state(root, files_only=True) == before
    _, got = await take_out(client, bench, "G/D/a.mp4", rename=True)
    assert got["songs"][0]["new"] == "G/D/a (2).m4a"
    now = tree_state(root, files_only=True)
    assert {k: now[k] for k in before} == before


async def test_a_song_is_not_a_video_nor_the_other_way(client, bench, root, put):  # noqa: F811
    from test_convert import make
    make(root / "G/D/uno.wav")
    put("G/D/dos.mp4")
    (root / "secreto.txt").write_text("x")
    bench.run()
    version = "1-1"
    for path in ("G/D/uno.wav", "../data/app.db", "/etc/passwd", "secreto.txt", "_papelera/x.mp4"):
        assert (await ask(client, "POST", "/api/conversions", json={"files": [{"path": path, "version": version}], "to": "suggested", "videos": True}))[0] in (400, 409)
        assert (await ask(client, "POST", "/api/videos/rename", json={"files": [{"path": path, "version": version}]}))[0] in (400, 409)
    assert (await ask(client, "POST", "/api/conversions", json={"files": [{"path": "G/D/dos.mp4", "version": version}], "to": "suggested"}))[0] == 409
    assert (await ask(client, "GET", "/api/videos?album=1", USER))[0] == 403


async def test_a_sound_that_begins_later(client, bench, root, tones):  # noqa: F811
    path = root / "G/D/a.mkv"
    path.parent.mkdir(parents=True)
    for codec in (["-c:a", "aac"], ["-c:a", "libvorbis"]):
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=4:size=64x48:rate=5", "-itsoffset", "2", "-f", "lavfi", "-i", "sine=duration=2", "-c:v", "libx264", *codec, "-y", str(path)], check=True)
        bench.store.set_meta("refresh", True)
        bench.run()
        _, got = await take_out(client, bench)
        [one] = got["songs"]
        assert one["state"] == "done" and one["length"] == pytest.approx(2, abs=0.2), one
        (root / one["new"]).unlink()


# --- M4V and MOV as MP4

async def as_mp4(client, bench, *paths, headers=WRITE):  # noqa: F811
    listed = [{k: f[k] for k in ("path", "version")} for f in await found(client, bench) if f["path"] in paths]
    status, made = await ask(client, "POST", "/api/videos/rename", headers, json={"files": listed})
    bench.run()
    return status, made


@pytest.mark.parametrize("suffix", [".m4v", ".mov", ".MOV"])
async def test_another_name_and_back(client, bench, root, put, tones, suffix):  # noqa: F811
    path = root / f"G/D/uno{suffix}"
    path.parent.mkdir(parents=True)
    path.write_bytes(film(suffix.lower(), tones))
    bench.run()
    content, album = path.read_bytes(), index.albums(bench.data_dir)[0]
    status, made = await as_mp4(client, bench, f"G/D/uno{suffix}")
    assert status == 200 and names(root) == ["G/D/uno.mp4"] and (root / "G/D/uno.mp4").read_bytes() == content
    [now] = index.albums(bench.data_dir)
    assert (now["id"], now["videos"]) == (album["id"], 1) and index.album(bench.data_dir, now["id"])["songs"][0]["path"] == "G/D/uno.mp4"
    assert bench.store.history()[0]["action"] == "video_renamed"
    assert (await ask(client, "POST", f"/api/edits/{made['id']}/undo", json={}))[0] == 200
    bench.run()
    assert names(root) == [f"G/D/uno{suffix}"] and index.album(bench.data_dir, now["id"])["songs"][0]["path"] == f"G/D/uno{suffix}"


async def test_a_new_name_never_replaces(client, bench, root, put):  # noqa: F811
    put("G/D/uno.m4v")
    (root / "G/D/UNO.MP4").write_bytes(b"mio")
    put("G/D/dos.mkv")
    put("G/D/tres.mov")
    bench.run()
    assert (await as_mp4(client, bench, "G/D/uno.m4v"))[0] == 409 and (await as_mp4(client, bench, "G/D/dos.mkv"))[0] == 400
    listed = [{k: f[k] for k in ("path", "version")} for f in await found(client, bench) if f["path"] == "G/D/tres.mov"]
    _, made = await ask(client, "POST", "/api/videos/rename", json={"files": listed})
    (root / "G/D/tres.mp4").write_bytes(b"mio")  # at the last moment
    bench.run()
    assert bench.store.get_edit(made["id"])["reason"] == "occupied" and (root / "G/D/tres.mp4").read_bytes() == b"mio" and (root / "G/D/tres.mov").exists()
    assert (root / "G/D/UNO.MP4").read_bytes() == b"mio"


async def test_the_name_after_a_cut(bench, root, put, client):  # noqa: F811
    for n in range(12):
        path = put("G/D/uno.m4v")
        put("G/D/dos.mov")
        bench.store.set_meta("refresh", True)
        bench.run()
        listed = [{k: f[k] for k in ("path", "version")} for f in await found(client, bench)]
        assert (await ask(client, "POST", "/api/videos/rename", json={"files": listed}))[0] == 200
        died = bench.crash_at(n)
        bench.restart()
        bench.run()
        assert names(root) == ["G/D/dos.mp4", "G/D/uno.mp4"], n
        for f in ("dos.mp4", "uno.mp4"):
            (root / "G/D" / f).unlink()
        assert not path.exists()
        if not died:
            return
    raise AssertionError("no termina")


async def test_the_song_goes_in_the_disc_of_the_others(client, bench, put, root, sample):  # noqa: F811
    for n in (1, 2):
        sample("flac", f"G/D/0{n} Tema", album="D", albumartist="G", title=f"T{n}")
        tags.apply_changes(root / f"G/D/0{n} Tema.flac", {"disc": 1, "track": n})
    put("G/D/03 Clip.mp4")
    bench.run()
    await take_out(client, bench)
    ident = index.albums(bench.data_dir)[0]["id"]
    assert [s["path"] for s in index.songs_of(bench.data_dir, album=ident)] == ["G/D/01 Tema.flac", "G/D/02 Tema.flac", "G/D/03 Clip.m4a", "G/D/03 Clip.mp4"]
    assert tags.read_fields(root / "G/D/03 Clip.m4a")["disc"] == 1
