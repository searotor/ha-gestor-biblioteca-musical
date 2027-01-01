"""Songs in other formats: always in a new file, checked, and with a way back."""

import subprocess

import pytest

import samples
from conftest import names, tree_state
from mlm import convert, folders, index, tags
from test_web import USER, WRITE, ask, client  # noqa: F401

CODECS = {
    "a.wav": ["-c:a", "pcm_s16le"], "b.aiff": ["-c:a", "pcm_s24be"], "c.wv": ["-c:a", "wavpack"], "d.ogg": ["-c:a", "libvorbis"], "e.opus": ["-c:a", "libopus"],
    "f.wma": ["-c:a", "wmav2"], "g.mka": ["-c:a", "aac"], "h.aac": ["-c:a", "aac"], "i.tta": ["-c:a", "tta"], "j.ac3": ["-c:a", "ac3"], "k.caf": ["-c:a", "pcm_s16le"],
    "l.m4b": ["-c:a", "aac", "-f", "ipod"], "m.mp4": ["-c:a", "alac", "-f", "mp4"],
}


def make(path, codec=None, seconds=1, **said):
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = [x for k, v in said.items() for x in ("-metadata", f"{k}={v}")]
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}:sample_rate=44100", "-ac", "2", *meta,
                    *(codec or CODECS.get(path.name) or CODECS[next(k for k in CODECS if k.endswith(path.suffix))]), "-y", str(path)], check=True)


def dsf(path, seconds=1):
    """The smallest DSD file: one bit each time, at 2.8 MHz."""
    import struct
    path.parent.mkdir(parents=True, exist_ok=True)
    blocks = 2822400 * seconds // 8 // 4096
    data = (b"\x69" * 4096 + b"\x96" * 4096) * blocks
    fmt = b"fmt " + struct.pack("<QIIIIIIQII", 52, 1, 0, 2, 2, 2822400, 1, blocks * 4096 * 8, 4096, 0)
    path.write_bytes(b"DSD " + struct.pack("<QQQ", 28, 28 + 52 + 12 + len(data), 0) + fmt + b"data" + struct.pack("<Q", 12 + len(data)) + data)


async def ask_for(client, *paths, to="suggested", **more):  # noqa: F811
    _, listed = await ask(client, "GET", "/api/formats")
    chosen = [{k: f[k] for k in ("path", "version")} for f in listed["files"] if not paths or f["path"] in paths]
    return await ask(client, "POST", "/api/conversions", json={"files": chosen, "to": to, **more})


async def shown(client, ident):  # noqa: F811
    return (await ask(client, "GET", f"/api/conversions/{ident}"))[1]


async def test_every_format(client, bench, root):  # noqa: F811
    for name in CODECS:
        make(root / "Otros" / name)
    dsf(root / "Otros" / "n.dsf")
    before = tree_state(root, files_only=True)
    bench.run()
    status, made = await ask_for(client)
    assert status == 200, made
    bench.run()
    got = await shown(client, made["id"])
    assert not [s for s in got["songs"] if s["state"] != "done"], [(s["path"], s["reason"], s["message"]) for s in got["songs"]]
    by = {s["path"].rpartition("/")[2]: s for s in got["songs"]}
    assert {n: s["to"] for n, s in by.items()} == {
        "a.wav": "flac", "b.aiff": "flac", "c.wv": "flac", "d.ogg": "m4a", "e.opus": "m4a", "f.wma": "m4a", "g.mka": "m4a", "h.aac": "m4a", "i.tta": "flac",
        "j.ac3": "m4a", "k.caf": "flac", "l.m4b": "m4a", "m.mp4": "flac", "n.dsf": "flac"}
    assert all(by[n]["identical"] for n in ("a.wav", "b.aiff", "c.wv", "i.tta", "k.caf", "m.mp4"))
    for s in got["songs"]:
        assert tags.open_media(root / s["new"]).length == pytest.approx(s["length"], abs=0.5)
    now = tree_state(root, files_only=True)
    assert {k: now[k] for k in before} == before  # not even the time of the originals has changed
    log = [h for h in bench.store.history() if h["action"] == "converted"]
    assert len(log) == 1 and log[0]["detail"] == "14 de 14 canciones" and bench.store.meta("others") == 0


async def test_tags_cover_and_name(client, bench, root):  # noqa: F811
    from mediafile import Image, MediaFile
    make(root / "G" / "01.ogg")
    song = MediaFile(str(root / "G" / "01.ogg"))
    song.title, song.artist, song.album, song.track, song.lyrics = "Título ñ", "Grupo", "Álbum", 7, "la\nla"
    song.images = [Image(samples.image("red"))]
    song.save()
    make(root / "G" / "2-03 - Una canción.wav")
    make(root / "G" / "Sin número.wav")
    make(root / "G" / "x.mka", title="De Matroska", artist="Alguien", track="4/9")
    bench.run()
    await ask_for(client)
    bench.run()
    one = tags.read_fields(root / "G" / "01.m4a")
    assert [one[k] for k in ("title", "artist", "album", "track", "lyrics")] == ["Título ñ", "Grupo", "Álbum", 7, "la\nla"] and one["cover"] == samples.image("red")
    two = tags.read_fields(root / "G" / "2-03 - Una canción.flac")
    assert (two["title"], two["track"], two["disc"], two["artist"]) == ("Una canción", 3, 2, None)
    assert tags.read_fields(root / "G" / "Sin número.flac")["title"] == "Sin número"
    last = tags.read_fields(root / "G" / "x.m4a")
    assert (last["title"], last["artist"], last["track"]) == ("De Matroska", "Alguien", 4)


async def test_nothing_is_overwritten(client, bench, root):  # noqa: F811
    make(root / "G" / "a.wav")
    (root / "G" / "A.FLAC").write_bytes(b"otra cosa")
    bench.run()
    status, got = await ask_for(client)
    assert status == 409 and got["taken"] == ["G/a.flac"]
    _, made = await ask_for(client, rename=True)
    bench.run()
    assert (await shown(client, made["id"]))["songs"][0]["new"] == "G/a (2).flac" and (root / "G" / "A.FLAC").read_bytes() == b"otra cosa"


async def test_a_name_taken_at_the_last_moment(client, bench, root):  # noqa: F811
    make(root / "G" / "a.wav")
    make(root / "G" / "a.aiff")
    bench.run()
    assert (await ask_for(client))[0] == 409  # both would have the same name
    _, made = await ask_for(client, "G/a.wav")
    (root / "G" / "a.flac").write_bytes(b"mia")
    bench.run()
    song = (await shown(client, made["id"]))["songs"][0]
    assert (song["state"], song["reason"]) == ("failed", "occupied") and (root / "G" / "a.flac").read_bytes() == b"mia"
    assert not [n for n in names(root) if ".mlm" in n]


@pytest.mark.parametrize("spoil", ["cut", "noise", "changed", "gone"])
async def test_a_damaged_song_is_not_converted(client, bench, root, spoil):  # noqa: F811
    path = root / "G" / "a.wv"
    make(path, seconds=3)
    bench.run()
    whole = path.read_bytes()
    if spoil == "cut":
        path.write_bytes(whole[:len(whole) // 2])
    if spoil == "noise":
        path.write_bytes(whole[:4000] + bytes(3000) + whole[7000:])
    _, made = await ask_for(client)
    if spoil == "changed":
        path.write_bytes(whole + b"x")
    if spoil == "gone":
        path.unlink()
    bench.run()
    song = (await shown(client, made["id"]))["songs"][0]
    assert (song["state"], song["reason"]) == ("failed", "changed" if spoil in ("changed", "gone") else "damaged") and not (root / "G" / "a.flac").exists()
    assert not (bench.data_dir / "convert").exists() and bench.store.history()[0]["action"] == "convert_failed"


async def test_protected(client, bench, root):  # noqa: F811
    make(root / "G" / "l.m4b")
    (root / "G" / "l.m4b").rename(root / "G" / "l.m4p")
    bench.run()
    status, got = await ask_for(client)
    assert status == 400 and "protegido" in got["error"]


async def test_originals_to_the_trash_and_back(client, bench, root):  # noqa: F811
    make(root / "G" / "D" / "a.wav")
    make(root / "G" / "D" / "d.ogg")
    bench.run()
    before = tree_state(root, files_only=True)
    _, made = await ask_for(client)
    assert (await ask(client, "POST", f"/api/conversions/{made['id']}/retire", json={"files": 2}))[0] == 409  # not yet
    bench.run()
    assert (await ask(client, "POST", f"/api/conversions/{made['id']}/retire", json={"files": 1}))[0] == 409
    bench.store.person("u-normal", "N"), bench.store.set_level("u-normal", "user", None, "a", "A")
    assert (await ask(client, "POST", f"/api/conversions/{made['id']}/retire", {**USER, "X-MLM-Request": "1"}, json={"files": 2}))[0] == 403  # only who manages the music
    assert (await ask(client, "POST", f"/api/conversions/{made['id']}/retire", json={"files": 2}))[0] == 200
    bench.run()
    assert sorted(p.name for p in (root / "G" / "D").iterdir()) == ["a.flac", "d.m4a"]
    assert {s["path"] for s in index.songs_of(bench.data_dir, idents=list(range(20)))} == {"G/D/a.flac", "G/D/d.m4a"}
    assert [t["files"] for t in folders.trash(bench.library, bench.store)] == [2]
    assert (await ask(client, "POST", f"/api/conversions/{made['id']}/retire", json={"files": 2}))[0] == 409  # only once
    for e in bench.store.group(made["id"])[:2]:
        assert (await ask(client, "POST", f"/api/edits/{e['id']}/undo"))[0] == 409  # only all together
    assert (await ask(client, "POST", f"/api/conversions/{made['id']}/undo"))[0] == 200
    bench.run()
    assert {k: v[0] for k, v in tree_state(root, files_only=True).items()} == {k: v[0] for k, v in before.items()}
    assert {s["path"] for s in index.songs_of(bench.data_dir, idents=list(range(20)))} == {"G/D/a.wav", "G/D/d.ogg"}
    assert bench.store.history()[0]["action"] == "conversion_undone" and bench.store.meta("others") == 2


async def test_the_only_copy_left_is_not_taken_away(client, bench, root):  # noqa: F811
    make(root / "G" / "a.wav")
    bench.run()
    _, made = await ask_for(client)
    bench.run()
    (root / "G" / "a.wav").unlink()  # somebody deletes it by other means
    await ask(client, "POST", f"/api/conversions/{made['id']}/undo")
    bench.run()
    song = (await shown(client, made["id"]))["songs"][0]
    assert (song["state"], song["reason"]) == ("done", "original_gone") and (root / "G" / "a.flac").exists()


@pytest.mark.parametrize("what", ["original", "new"])
async def test_an_original_stays_if_something_has_changed(client, bench, root, what):  # noqa: F811
    make(root / "G" / "a.wav")
    bench.run()
    _, made = await ask_for(client)
    bench.run()
    (root / "G" / ("a.wav" if what == "original" else "a.flac")).write_bytes(b"x")
    await ask(client, "POST", f"/api/conversions/{made['id']}/retire", json={"files": 1})
    bench.run()
    got = await shown(client, made["id"])
    assert got["originals"]["state"] == "failed" and (root / "G" / "a.wav").exists() and not (root / "_papelera").exists()


@pytest.mark.parametrize("undoing", [False, True])
def test_power_cut_at_any_moment(bench, root, undoing):
    """Both files, or only the original: never anything in between."""
    make(root / "G" / "a.wav")
    bench.run()
    original, store = (root / "G" / "a.wav").read_bytes(), bench.store
    group = store.new_id()

    def leave():
        store.create_edit(store.new_id(), "u1", "P", "a.wav", {"kind": "convert", "group": group, "path": "G/a.wav",
                                                              "version": convert.seen((root / "G" / "a.wav").stat()), "to": None})
    for n in range(60):
        group = store.new_id()
        leave()
        if undoing:
            bench.run()
            store.undo_group(group, "u1", "P")
        cut = bench.crash_at(n)
        assert (root / "G" / "a.wav").read_bytes() == original
        bench.restart()
        bench.run()
        there = (root / "G" / "a.flac").exists()
        assert there is not undoing and {e["state"] for e in store.group(group)} == {"undone" if undoing else "done"}
        assert not [p for p in root.iterdir() if p.name != "G"]
        if not undoing:
            tags.open_media(root / "G" / "a.flac")
            store.undo_group(group, "u1", "P")
            bench.run()
        if not cut:
            return
    raise AssertionError("no termina")


async def test_everything_else_goes_first(client, bench, root):  # noqa: F811
    make(root / "G" / "a.wav")
    bench.import_as_is(samples.simple_album(1))
    await ask_for(client)
    _, opened = await ask(client, "GET", f"/api/editable?album={next(a['id'] for a in index.albums(bench.data_dir) if a['album'] == 'Disco 1')}")
    _, edit = await ask(client, "POST", "/api/edits", json={"fields": {"year": 1990}, "songs": [{k: s[k] for k in ("path", "version")} for s in opened["songs"]]})
    bench.worker.step()
    assert bench.store.get_edit(edit["id"])["state"] == "done" and not (root / "G" / "a.flac").exists()


async def test_no_room(client, bench, root, monkeypatch):  # noqa: F811
    make(root / "G" / "a.wav")
    bench.run()
    import shutil
    real = shutil.disk_usage
    monkeypatch.setattr(shutil, "disk_usage", lambda p: real(p)._replace(free=1000))
    assert (await ask_for(client))[0] == 507 and not bench.store.saving()


async def test_who_can_and_where(client, bench, root, tmp_path):  # noqa: F811
    make(root / "G" / "a.wav")
    make(root / "_papelera" / "x" / "b.wav")
    (root / "G" / "c.wav").symlink_to(root / "G" / "a.wav")
    make(tmp_path / "fuera.wav")
    (root / "G" / "d.wav").symlink_to(tmp_path / "fuera.wav")
    bench.run()
    assert [f["path"] for f in (await ask(client, "GET", "/api/formats"))[1]["files"]] == ["G/a.wav"]
    assert (await ask(client, "GET", "/api/formats", USER))[0] == 403
    assert (await client.get("/api/listen?path=G/a.wav", headers=USER)).status == 200  # who only looks can also listen
    whole = (root / "G" / "a.wav").read_bytes()
    r = await client.get("/api/listen?path=G/a.wav", headers=WRITE)
    assert r.status == 200 and await r.read() == whole and r.content_type == "audio/wav" and "default-src 'self'" in r.headers["Content-Security-Policy"]
    for asked, first, last in (("bytes=0-9", 0, 9), ("bytes=100-", 100, len(whole) - 1), ("bytes=-5", len(whole) - 5, len(whole) - 1)):
        r = await client.get("/api/listen?path=G/a.wav", headers={**WRITE, "Range": asked})
        assert r.status == 206 and await r.read() == whole[first:last + 1] and r.headers["Content-Range"] == f"bytes {first}-{last}/{len(whole)}"
    assert (await client.get("/api/listen?path=G/a.wav", headers={**WRITE, "Range": f"bytes={len(whole)}-"})).status == 416
    (root / "G" / "nota.txt").write_text("x")
    for path in ("G/c.wav", "G/d.wav", "../fuera.wav", str(tmp_path / "fuera.wav"), "_papelera/x/b.wav", "G/nota.txt", "G/../G/a.wav", "", "G"):
        assert (await client.get("/api/listen", params={"path": path}, headers=WRITE)).status == 404, path
        assert (await ask(client, "POST", "/api/conversions", json={"files": [{"path": path, "version": "x"}], "to": "flac"}))[0] == 409


def test_the_content_does_not_choose_the_reader(bench, root):
    """A list of other files, or of addresses, with the name of a song."""
    for n, text in enumerate((b"#EXTM3U\n#EXTINF:1,\nhttp://127.0.0.1:9/x\n", b"ffconcat version 1.0\nfile '/etc/hostname'\n")):
        (root / f"{n}.ogg").write_bytes(text)
        store, group = bench.store, bench.store.new_id()
        bench.run()
        store.create_edit(store.new_id(), "u1", "P", "x", {"kind": "convert", "group": group, "path": f"{n}.ogg", "version": convert.seen((root / f"{n}.ogg").stat()), "to": "flac"})
        bench.run()
        assert store.group(group)[0]["reason"] == "damaged"


# --- Found in the audit of 0.1.0.dev4

def ff(*args):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *map(str, args)], check=True)


async def test_what_would_lose_something_is_not_converted(client, bench, root):  # noqa: F811
    (root / "G").mkdir()
    sine = ("-f", "lavfi", "-i", "sine=duration=1")
    ff("-f", "lavfi", "-i", "testsrc=duration=1:size=64x64", *sine, "-map", 0, "-map", 1, "-c:v", "mpeg4", root / "G" / "video.mka")
    ff(*sine, *sine, "-map", 0, "-map", 1, root / "G" / "dos.mka")
    bench.run()
    _, made = await ask_for(client)
    bench.run()
    got = await shown(client, made["id"])
    assert [(s["state"], s["reason"]) for s in got["songs"]] == [("failed", "several_parts")] * 2 and got["retirable"] == 0


async def test_an_original_with_chapters_stays(client, bench, root):  # noqa: F811
    make(root / "G" / "a.wav")
    (root / "chapters").write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=500\ntitle=Uno\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=500\nEND=1000\ntitle=Dos\n")
    ff("-f", "lavfi", "-i", "sine=duration=1", "-i", root / "chapters", "-map", 0, "-map_metadata", 1, "-f", "ipod", root / "G" / "libro.m4b")
    (root / "chapters").unlink()
    bench.run()
    _, made = await ask_for(client)
    bench.run()
    got = await shown(client, made["id"])
    assert (got["done"], got["retirable"]) == (2, 1)
    assert (await ask(client, "POST", f"/api/conversions/{made['id']}/retire", json={"files": 2}))[0] == 409
    assert (await ask(client, "POST", f"/api/conversions/{made['id']}/retire", json={"files": 1}))[0] == 200
    bench.run()
    assert (root / "G" / "libro.m4b").exists() and not (root / "G" / "a.wav").exists()


@pytest.mark.parametrize("to", ["flac", "m4a", "mp3"])
async def test_the_new_one_is_heard_again_if_it_has_changed(client, bench, root, to):  # noqa: F811
    for name in ("cortada.wav", "editada.wav"):
        make(root / "G" / name, seconds=4)
    bench.run()
    ids = []
    for name in ("cortada", "editada"):  # the album is free when the first one ends
        ids.append((await ask_for(client, f"G/{name}.wav", to=to))[1]["id"])
        bench.run()
    new = root / "G" / f"cortada.{to}"
    new.write_bytes(new.read_bytes()[:new.stat().st_size // 3])
    tags.apply_changes(root / "G" / f"editada.{to}", {"title": "Otro título"})
    for ident in ids:
        assert (await ask(client, "POST", f"/api/conversions/{ident}/retire", json={"files": 1}))[0] == 200
        bench.run()
    assert [(await shown(client, i))["originals"]["reason"] for i in ids] == ["new_gone", None]
    assert (root / "G" / "cortada.wav").exists() and not (root / "G" / "editada.wav").exists()


@pytest.mark.parametrize("way", ["trash", "expired"])
async def test_the_originals_can_always_come_back(client, bench, root, way):  # noqa: F811
    make(root / "G" / "a.wav")
    bench.run()
    _, made = await ask_for(client)
    bench.run()
    await ask(client, "POST", f"/api/conversions/{made['id']}/retire", json={"files": 1})
    bench.run()
    if way == "trash":
        entry = folders.trash(bench.library, bench.store)[0]
        assert (await ask(client, "POST", f"/api/edits/{entry['edit']}/undo"))[0] == 200
    else:
        with bench.store.change() as db:
            db.execute("UPDATE edits SET updated=updated-91*86400")
        bench.store.expire_edits(90)
        got = await shown(client, made["id"])
        assert (got["undoable"], got["recoverable"]) == (False, True)
        assert (await ask(client, "POST", f"/api/conversions/{made['id']}/undo"))[0] == 200
    bench.run()
    assert (root / "G" / "a.wav").exists() and (root / "G" / "a.flac").exists()


def test_a_program_that_says_too_much_is_stopped(monkeypatch):
    from mlm import tools
    monkeypatch.setattr(tools, "SAID", 1000)
    done = tools.run("ffmpeg", "-loglevel", "debug", "-f", "lavfi", "-i", "sine=duration=5", "-f", "null", "-", timeout=30)
    assert done.returncode and len(done.stderr) == 1000


async def test_what_cannot_be_read_does_not_wait_for_ever(client, bench, root, monkeypatch):  # noqa: F811
    from mlm import convert as module
    make(root / "G" / "a.wav")
    make(root / "G" / "b.wav")
    bench.run()
    _, made = await ask_for(client)

    def broken(*a):
        raise OSError(5, "EIO")
    monkeypatch.setattr(module, "probe", broken)
    for _ in range(8):
        with bench.store.change() as db:
            db.execute("UPDATE edits SET not_before=0")
        bench.worker.step()
        bench.worker.step()
    bench.run()
    assert "unreadable" in {s["reason"] for s in (await shown(client, made["id"]))["songs"]}


def test_a_song_that_always_kills_the_worker_is_left(bench, root):
    from mlm import worker
    make(root / "G" / "a.wav")
    store = bench.store
    store.create_edit("e" * 32, "u1", "P", "a.wav", {"kind": "convert", "group": "g" * 32, "path": "G/a.wav", "to": None,
                                                    "version": convert.seen((root / "G" / "a.wav").stat())})
    for _ in range(worker.EDIT_TRIES):
        assert store.start_song(store.get_edit("e" * 32))  # and then it dies
    bench.run()
    assert (store.get_edit("e" * 32)["state"], store.get_edit("e" * 32)["reason"]) == ("failed", "unreadable")


async def test_cancel_what_has_not_begun(client, bench, root):  # noqa: F811
    for n in "abc":
        make(root / "G" / f"{n}.wav")
    bench.run()
    _, made = await ask_for(client)
    assert bench.store.start_song(bench.store.next_edit(True))
    assert (await shown(client, made["id"]))["waiting"] == 2
    assert (await ask(client, "POST", f"/api/conversions/{made['id']}/cancel"))[0] == 200
    bench.run()
    assert [s["state"] for s in (await shown(client, made["id"]))["songs"]] == ["done", "failed", "failed"]
    assert (await ask(client, "POST", f"/api/conversions/{made['id']}/cancel"))[0] == 409


async def test_cut_half_way_is_not_cancelled(client, bench, root):  # noqa: F811
    make(root / "G" / "a.wav")
    bench.run()
    _, made = await ask_for(client)
    ident = bench.store.next_edit(True)["id"]
    bench.store.journal(ident, {"kind": "edit", "moving": False})
    assert (await shown(client, made["id"]))["waiting"] == 0
    assert (await ask(client, "POST", f"/api/conversions/{made['id']}/cancel"))[0] == 409


async def test_undoing_has_its_own_attempts(client, bench, root):  # noqa: F811
    make(root / "G" / "a.wav")
    bench.run()
    _, made = await ask_for(client)
    for _ in range(4):
        bench.store.start_song(bench.store.next_edit(True))
    bench.run()
    assert (await ask(client, "POST", f"/api/conversions/{made['id']}/undo"))[0] == 200
    bench.run()
    assert (await shown(client, made["id"]))["songs"][0]["state"] == "undone" and not (root / "G" / "a.flac").exists()


async def test_no_room_to_hear_it_again(client, bench, root):  # noqa: F811
    make(root / "G" / "a.wav")
    bench.run()
    _, made = await ask_for(client)
    bench.run()
    tags.apply_changes(root / "G" / "a.flac", {"title": "Otro"})
    bench.worker.folders.reserved = 1 << 60
    await ask(client, "POST", f"/api/conversions/{made['id']}/retire", json={"files": 1})
    bench.run()
    assert (await shown(client, made["id"]))["originals"]["reason"] == "no_space_here" and (root / "G" / "a.wav").exists()
