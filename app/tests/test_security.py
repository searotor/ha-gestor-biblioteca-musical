"""What the security audit of 0.1.0.dev3 found. Each test fails with the code it had."""

import http.client
import io
import json
import shutil
import zipfile

import pytest
from mediafile import MediaFile

import samples
from conftest import Bench
from mlm import copies, folders, index, intake, online, restore
from mlm.store import Refused
from test_folders import kept
from test_web import ADMIN, MIB, USER, WRITE, ask, client  # noqa: F401

NORMAL = {**USER, "X-MLM-Request": "1"}


def undone(bench, n=1, user="u1"):
    ident = bench.import_as_is(samples.simple_album(n), user=user)
    assert bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "Persona")
    bench.run()
    assert bench.get(ident)["state"] == "waiting" and not any(p.is_file() for p in bench.root.rglob("*"))
    return ident


# --- S1: nothing that was in the library is lost by discarding it

def test_discarding_what_was_in_the_library_goes_to_the_trash_and_comes_back(bench, root):
    ident = bench.import_as_is(samples.simple_album(1))
    before = kept(root)
    assert bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "Persona")
    bench.run()
    bench.decide(ident, action="discard")
    bench.run()
    assert bench.get(ident)["state"] == "discarded" and kept(root) == before
    [there] = folders.trash(bench.library, bench.store)
    assert there["files"] == 2 and there["title"] == "Grupo 1/Disco 1" and index.albums(bench.data_dir) == []
    assert bench.store.request_edit_undo(there["edit"], "u2", "Otra")
    bench.run()
    assert kept(root) == before and len(index.albums(bench.data_dir)) == 1 and (root / "Grupo 1/Disco 1").is_dir()


def test_cut_while_going_to_the_trash(tmp_path, tones):
    n = 0
    while True:
        base = tmp_path / str(n)
        (base / "library").mkdir(parents=True)
        (base / "data").mkdir()
        bench = Bench(base / "library", base / "data", tones)
        ident = undone(bench)
        bench.decide(ident, action="discard")
        cut = bench.crash_at(n)
        bench.restart()
        bench.run()
        assert bench.get(ident)["state"] == "discarded" and not bench.store.pending()
        assert [t["files"] for t in folders.trash(bench.library, bench.store)] == [2]
        assert len(kept(bench.root)) == 2 and not list(bench.root.glob("_mlm-*"))
        if not cut:
            break
        n += 1
    assert n > 8


async def test_who_can_discard_what_was_in_the_library(client, bench):  # noqa: F811
    bench.store.person("u-normal", "Normal")
    assert bench.store.set_level("u-normal", "user", None, "a", "Ada")
    ident = undone(bench, user="otra")
    body = {"action": "discard", "version": bench.get(ident)["version"]}
    assert (await ask(client, "POST", f"/api/imports/{ident}/decide", NORMAL, json=body))[0] == 403
    assert (await ask(client, "POST", f"/api/imports/{ident}/decide", WRITE, json=body))[0] == 200
    bench.run()
    assert len(folders.trash(bench.library, bench.store)) == 1


def test_songs_that_were_in_the_library_are_not_skipped(bench):
    from mlm.store import Refused
    a, b = undone(bench), bench.upload_album(samples.simple_album(1))
    bench.run()
    with pytest.raises(Refused):
        bench.decide(a, action="join", into=b, skip=True)


def test_joining_does_not_forget_that_it_was_in_the_library(bench):
    one, other = samples.simple_album(1), samples.simple_album(1)
    other["tracks"] = [{"title": "Tema 9", "track": 9}]
    a = undone(bench)
    b = bench.upload_album(other)
    bench.run()
    bench.decide(a, action="join", into=b)
    bench.run()
    assert one and bench.get(b)["data"]["undone"]
    bench.decide(b, action="discard")
    bench.run()
    assert [t["files"] for t in folders.trash(bench.library, bench.store)] == [3]


# --- S4: failing to analyse it again does not remove it

def test_an_album_taken_out_survives_a_failed_analysis(bench, root, monkeypatch):
    ident = bench.import_as_is(samples.simple_album(1))
    before = kept(root)
    real = intake.inspect
    monkeypatch.setattr(intake, "inspect", lambda *a: (_ for _ in ()).throw(intake.Rejected("tarda demasiado")))
    assert bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "Persona")
    bench.run()
    assert (bench.get(ident)["state"], bench.get(ident)["reason"]) == ("waiting", "not_analysed")
    assert kept(bench.store.staging(ident) / "up") == before
    monkeypatch.setattr(intake, "inspect", real)
    bench.decide(ident, action="search")
    bench.run()
    assert bench.get(ident)["reason"] == "undone" and len(bench.get(ident)["data"]["tracks"]) == 2


def test_an_album_that_cannot_be_analysed_also_goes_to_the_trash(bench, root, monkeypatch):
    ident = bench.import_as_is(samples.simple_album(1))
    before = kept(root)
    monkeypatch.setattr(intake, "inspect", lambda *a: (_ for _ in ()).throw(MemoryError))
    assert bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "Persona")
    bench.run()
    bench.decide(ident, action="discard")
    bench.run()
    assert kept(root) == before and folders.trash(bench.library, bench.store)[0]["files"] == 2


# --- S2: no tag and no answer from outside can stop the worker

@pytest.mark.parametrize("wrong", ["NO-ES-UN-UUID", "../../x", "A" * 36])
def test_a_wrong_identifier_does_not_stop_the_worker(bench, wrong):
    files = samples.album_files(samples.simple_album(1), bench.tones)
    for name, content in files.items():
        path = bench.tones / f"wrong-{name}"
        path.write_bytes(content)
        media = MediaFile(path)
        media.mb_albumid = media.mb_releasegroupid = wrong
        media.save()
        files[name] = path.read_bytes()
    ident = bench.upload(files)
    bench.run()
    bench.decide(ident, action="as_is")
    bench.run()
    assert bench.get(ident)["state"] == "done"


@pytest.mark.parametrize("answer", [
    {"syncedLyrics": "\ud800", "plainLyrics": "\ud800"}, {"plainLyrics": "a", "duration": 10 ** 400}, [{"duration": 10 ** 400, "plainLyrics": "a"}]])
def test_odd_lyrics_do_not_stop_the_worker(bench, internet, answer):
    internet.answers["https://lrclib.net/"] = answer
    assert bench.get(bench.import_as_is(samples.simple_album(1)))["state"] == "done"


def test_a_broken_answer_is_a_service_that_does_not_answer(bench, monkeypatch):
    def broken(url):
        raise http.client.BadStatusLine("x")
    monkeypatch.setattr(online, "fetch", broken)
    assert bench.get(bench.import_as_is(samples.simple_album(1)))["state"] == "done"


def test_anything_unexpected_while_searching_does_not_stop_the_worker(bench, monkeypatch):
    def broken(*a):
        raise RuntimeError
    monkeypatch.setattr(online, "lyrics", broken)
    assert bench.get(bench.import_as_is(samples.simple_album(1)))["state"] == "done"


# --- S3: a damaged file does not stop the worker

@pytest.mark.parametrize("content", [b"", b"no es audio"])
def test_a_damaged_song_can_be_restored_from_the_trash_and_moved(bench, root, content):
    from test_folders import act, undo
    bench.import_as_is(samples.simple_album(1))
    (root / "Grupo 1/Disco 1/99 rota.flac").write_bytes(content)
    before = kept(root)
    gone = act(bench, "delete", "Grupo 1/Disco 1")
    assert undo(bench, gone["id"])["state"] == "undone" and kept(root) == before and not bench.store.pending()
    index.add_songs(bench.library, bench.data_dir, "Grupo 1/Disco 1", ["Grupo 1/Disco 1/99 rota.flac"])
    index.add_album(bench.library, bench.data_dir, ["Grupo 1/Disco 1/99 rota.flac"])
    index.reread(bench.library, bench.data_dir, ["Grupo 1/Disco 1/01 Tema 1.flac"])


def test_an_index_that_fails_is_read_again(bench, root, monkeypatch):
    real = index.add_album

    def broken(*a):
        raise RuntimeError
    monkeypatch.setattr(index, "add_album", broken)
    ident = bench.import_as_is(samples.simple_album(1))
    assert bench.get(ident)["state"] == "done" and not bench.store.pending()
    monkeypatch.setattr(index, "add_album", real)
    bench.run()
    assert len(index.albums(bench.data_dir)) == 1


def test_what_cannot_be_finished_does_not_stop_the_rest(bench, monkeypatch):
    bench.run()
    bench.store.journal("0" * 32, {"kind": "import"})
    ident = bench.upload_album(samples.simple_album(1))
    bench.run()
    assert bench.get(ident)["state"] == "waiting" and bench.store.meta("stuck")
    bench.decide(ident, action="as_is")
    bench.run()
    assert bench.get(ident)["state"] == "ready"  # nothing is written meanwhile


# --- S5, S6, S8: a copy that is made can be restored, and one from elsewhere cannot fill the memory

def light(bench, target):
    return copies.light(bench.library, bench.store, bench.settings, target, lambda *a: None)


def test_odd_names_do_not_spoil_a_copy(bench, sample, tmp_path):
    sample("flac", "Grupo\u00a0Uno/Disco\u200b/01\u00a0Tema")
    sample("flac", "Grupo/Disco/01 ma\nlo")
    sample("flac", "Grupo/Disco/02 bueno")
    bench.settings = bench.settings.replace(reserved_space=0)
    made = light(bench, tmp_path / "c.zip")
    assert made["songs"] == 2 and made["omitted_count"] == 1
    found = restore.check_zip(tmp_path / "c.zip", untrusted=True)
    assert {s["path"] for s in found["songs"]} == {"Grupo\u00a0Uno/Disco\u200b/01\u00a0Tema.flac", "Grupo/Disco/02 bueno.flac"}


def test_a_bad_path_in_a_copy_only_leaves_that_file_out():
    raw = {"format": copies.FORMAT, "kind": "completa", "created": 1, "files": [
        {"path": p, "size": 1, "sha256": "0" * 64} for p in ("a/b.flac", "a/c\n.flac", f"a/{'x' * 300}.flac")]}
    found = restore.tidy(raw)
    assert [f["path"] for f in found["files"]] == ["a/b.flac"] and len(found["ignored"]) == 2
    for path in ("../b.flac", "_papelera/b.flac", ".oculto/b.flac"):
        raw["files"][0]["path"] = path
        with pytest.raises(intake.Rejected):
            restore.tidy(raw)


def test_a_song_with_huge_tags_does_not_spoil_the_light_copy(bench, sample, tmp_path, monkeypatch):
    sample("flac", "Grupo/Disco/01 grande")
    sample("mp3-v24", "Grupo/Disco/02 normal")
    monkeypatch.setattr(copies, "MAX_ZONE", 5000)
    monkeypatch.setattr(restore, "MAX_ZONE", 5000)
    bench.settings = bench.settings.replace(reserved_space=0)
    big = MediaFile(bench.root / "Grupo/Disco/01 grande.flac")
    big.lyrics = "a" * 9000
    big.save()
    made = light(bench, tmp_path / "c.zip")
    assert made["omitted"] == ["Grupo/Disco/01 grande.flac"] and restore.check_zip(tmp_path / "c.zip", False)["songs"]


def test_a_light_copy_from_elsewhere_with_a_huge_file_is_rejected(tmp_path, monkeypatch):
    import hashlib
    import json
    import zipfile
    content = b"a" * (copies.MAX_WORDS + 1)
    with zipfile.ZipFile(tmp_path / "c.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("archivos/G/D/01.lrc", content)
        z.writestr(copies.INDEX, json.dumps({"format": copies.FORMAT, "kind": "ligera", "created": 1, "songs": [], "files": [
            {"path": "G/D/01.lrc", "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}]}))
    with pytest.raises(intake.Rejected, match="desmedido"):
        restore.check_zip(tmp_path / "c.zip", True)


# --- S7: tags that grow without measure

def _bomb(size):
    import zlib
    body = b"\x00eng\x00" + b"a" * size
    packed = zlib.compress(body, 9)
    data = len(body).to_bytes(4, "big") + packed
    frame = b"USLT" + len(data).to_bytes(4, "big") + b"\x00\x80" + data  # v2.3, compressed
    n = len(frame)
    return b"ID3\x03\x00\x00" + bytes([n >> 21 & 127, n >> 14 & 127, n >> 7 & 127, n & 127]) + frame


def test_a_tag_that_grows_too_much_is_not_opened(bench, monkeypatch):
    from mlm import tags
    monkeypatch.setattr(tags, "MAX_INFLATED", 1000_000)
    name, content = next(iter(samples.album_files(samples.simple_album(1), bench.tones, "mp3").items()))
    path = bench.tones / name
    path.write_bytes(_bomb(2_000_000) + content)
    with pytest.raises(tags.UnsupportedFile):
        tags.open_media(path)
    from mlm.audio import audio_range
    path.write_bytes(content)
    path.write_bytes(_bomb(1000) + content[audio_range(path)[0]:])
    assert tags.read_fields(path)["lyrics"] == "a" * 1000


def test_an_upload_with_too_much_text_is_rejected(bench):
    files = {}
    for name, content in samples.album_files(samples.simple_album(1), bench.tones).items():
        path = bench.tones / f"text-{name}"
        path.write_bytes(content)
        media = MediaFile(path)
        media.genres = ["a" * 100] * 600
        media.save()
        files[name] = path.read_bytes()
    ident = bench.upload(files)
    bench.run()
    assert bench.get(ident)["state"] == "rejected" and "desmedidas" in bench.get(ident)["message"]


# --- S9: the disk of Home Assistant

def test_neither_importing_nor_undoing_fills_the_disk(bench, root, monkeypatch):
    done = bench.import_as_is(samples.simple_album(1))
    ident, before = bench.upload_album(samples.simple_album(2)), kept(root)
    bench.run()
    bench.worker.importer.reserved = 10 ** 18
    bench.decide(ident, action="as_is")
    assert bench.store.request_undo(done, bench.get(done)["version"], "u1", "Persona")
    bench.run()
    assert [(bench.get(i)["state"], bench.get(i)["reason"]) for i in (ident, done)] == [("waiting", "no_space_here"), ("done", "no_space_here")]
    assert kept(root) == before and not bench.store.pending()


def test_a_failed_edit_does_not_keep_its_request(bench, sample):
    sample("flac", "Grupo/Disco/01 Tema")
    bench.run()
    ident = bench.store.new_id()
    bench.store.create_edit(ident, "u1", "P", "x", {"songs": [{"path": "Grupo/Disco/01 Tema.flac", "version": "vieja"}], "fields": {"lyrics": "a" * 100_000}})
    bench.run()
    edit = bench.store.get_edit(ident)
    assert edit["state"] == "failed"
    # Only what it takes to know whether it has been done later.
    assert edit["request"] == {"asked": ["Grupo/Disco/01 Tema.flac"], "what": ["lyrics"], "missing": False}


# --- S10: copies cannot push out the good ones

@pytest.fixture
def vault(bench, tmp_path, monkeypatch):
    from mlm.worker import Worker
    where = tmp_path / "vault"
    where.mkdir()
    bench.settings = bench.settings.replace(backup_path=where, backup_keep=1, reserved_space=0)
    bench.worker = Worker(bench.library, bench.data_dir, bench.settings)
    return where


def full(bench, at, monkeypatch, force=False):
    monkeypatch.setattr(copies, "stamp", lambda *a: at)
    ident = bench.store.create_job("copy", "queued", "u", "P", "Copia", {"type": "full", "force": force})
    bench.run()
    return bench.store.get_job(ident)


def test_a_copy_without_changes_is_not_another_version(bench, vault, sample, monkeypatch):
    sample("flac", "Grupo/Disco/01 Tema")
    full(bench, "2026-01-01_030000", monkeypatch)
    assert full(bench, "2026-01-02_030000", monkeypatch)["data"]["unchanged"]
    assert copies.versions(vault) == ["2026-01-01_030000"]


def test_recent_versions_are_never_removed(bench, vault, sample, monkeypatch):
    import time
    days = [time.strftime("%Y-%m-%d_%H%M%S", time.localtime(time.time() - 3600 * h)) for h in (24 * 40, 24 * 20, 5, 4, 3)]
    for n, day in enumerate(days):
        sample("flac", f"Grupo/Disco/0{n} Tema")
        full(bench, day, monkeypatch)
    assert copies.versions(vault) == days[:0:-1]  # and the one that was there a week ago


def test_the_version_before_a_forced_one_stays(bench, vault, sample, monkeypatch):
    import time
    days = [time.strftime("%Y-%m-%d_%H%M%S", time.localtime(time.time() - 86400 * d)) for d in (28, 25, 20)]
    for n, day in enumerate(days):
        sample("flac", f"Grupo/Disco/0{n} Tema")
        full(bench, day, monkeypatch, force=n == 1)
    assert copies.versions(vault) == days[::-1]


# --- S11: the brake

def _change(bench, user, n):
    ident = bench.store.new_id()
    bench.store.create_edit(ident, user, user, "x", {"songs": []})
    return ident


def test_too_many_changes_stop_until_somebody_looks(bench):
    store = bench.store
    first = _change(bench, "u1", 1)
    assert store.spend("u1", "Uno", 900) and store.spend("u2", "Dos", 900)
    assert not store.spend("u1", "Uno", 101) and store.braked("u1") and not store.braked("u2")
    assert not store.spend("u1", "Uno", 1)
    assert store.next_edit() is None  # what was waiting also stops
    store.release("u1", False, "a", "Ada")
    assert store.next_edit()["id"] == first and store.spend("u1", "Uno", 900) and store.spend("u1", "Uno", 101)  # the pass
    assert not store.spend("u1", "Uno", 101)
    store.release("u1", True, "a", "Ada")
    assert store.get_edit(first)["state"] == "failed"


def test_taking_things_away_has_a_lower_limit(bench):
    assert bench.store.spend("u1", "Uno", 400, 400) and not bench.store.spend("u1", "Uno", 101, 101)


async def test_only_home_assistant_administrators_release_the_brake(client, bench):  # noqa: F811
    bench.store.spend("u-normal", "Normal", 10 ** 6)
    body = {"person": "u-normal", "drop": False}
    assert (await ask(client, "GET", "/api/status", NORMAL))[1]["braked"]
    assert (await ask(client, "POST", "/api/brakes", NORMAL, json=body))[0] == 403
    assert (await ask(client, "GET", "/api/status", ADMIN))[1]["brakes"][0]["person"] == "u-normal"
    assert (await ask(client, "POST", "/api/brakes", WRITE, json=body))[0] == 200 and not bench.store.braked("u-normal")


async def test_what_has_just_been_deleted_is_not_deleted_for_good_by_a_manager(client, bench, root):  # noqa: F811
    from test_folders import act
    bench.store.person("u-normal", "Normal")
    bench.store.set_level("u-normal", "manager", None, "a", "Ada")
    bench.import_as_is(samples.simple_album(1))
    act(bench, "delete", "Grupo 1")
    _, [there] = await ask(client, "GET", "/api/trash", NORMAL)
    body = {"entries": [there["entry"]], "files": there["files"]}
    assert there["recent"] and (await ask(client, "POST", "/api/trash/empty", NORMAL, json=body))[0] == 403
    assert (await ask(client, "POST", "/api/trash/empty", WRITE, json=body))[0] == 200


# --- S13 to S25

async def test_every_answer_has_its_headers(client):  # noqa: F811
    for path, headers in (("/", {}), ("/api/no-existe", ADMIN), ("/static/app.js", ADMIN), ("/api/trash", USER)):
        r = await client.get(path, headers=headers)
        assert "default-src 'self'" in r.headers["Content-Security-Policy"] and r.headers["X-Content-Type-Options"] == "nosniff"


async def test_downloads_at_once_are_limited(client, bench, monkeypatch):  # noqa: F811
    from mlm.web import DOWNLOADS
    client.app[DOWNLOADS]["now"] += ["u-admin"]
    bench.import_as_is(samples.simple_album(1))
    _, seen = await ask(client, "GET", "/api/copies/size", WRITE)
    assert (await client.get("/api/copies/download", params={"part": "1", "version": seen["version"]}, headers=ADMIN)).status == 429


async def test_uploads_at_once_are_limited(client):  # noqa: F811
    import asyncio
    got = await asyncio.gather(*(ask(client, "POST", "/api/uploads") for _ in range(12)))
    assert sorted(s for s, _ in got) == [200] * 3 + [429] * 9


async def test_levels_are_only_shown_to_who_can_change_them(client, bench):  # noqa: F811
    bench.store.person("x", "X")
    bench.store.set_level("x", "user", None, "a", "Ada")
    assert (await ask(client, "GET", "/api/history", USER))[1] == []
    assert (await ask(client, "GET", "/api/history", ADMIN))[1][0]["action"] == "level"


async def test_reading_again_is_not_repeated_without_pause(client, bench):  # noqa: F811
    bench.store.person("u-normal", "Normal")
    bench.store.set_level("u-normal", "user", None, "a", "Ada")
    bench.run()
    assert (await ask(client, "POST", "/api/index/refresh", NORMAL))[0] == 429
    assert (await ask(client, "POST", "/api/index/refresh", WRITE))[0] == 200


def test_links_to_other_folders_are_not_read(bench, sample, root, tmp_path):
    sample("flac", "Grupo/Disco/01 Tema")
    outside = tmp_path / "fuera"
    shutil.copytree(root / "Grupo", outside / "Otro")
    (root / "Enlace").symlink_to(outside)
    (root / "Grupo/Disco/bucle").symlink_to(root)
    (root / "Grupo/Disco/02 enlace.flac").symlink_to(outside / "Otro/Disco/01 Tema.flac")
    bench.run()
    assert [s["path"] for a in index.albums(bench.data_dir) for s in index.album(bench.data_dir, a["id"])["songs"]] == ["Grupo/Disco/01 Tema.flac"]


def test_a_link_or_a_pipe_is_not_read(bench, sample, root):
    import os
    from mlm.guard import UnsafePath
    sample("flac", "Grupo/01 Tema")
    os.mkfifo(root / "Grupo/tubo.lrc")
    (root / "Grupo/enlace.lrc").symlink_to("/etc/hostname")
    (root / "Otro").symlink_to(root / "Grupo")
    for path in ("Grupo/tubo.lrc", "Grupo/enlace.lrc", "Otro/01 Tema.flac"):
        with pytest.raises(UnsafePath), bench.library.reading(path):
            pass
    assert [f[0] for f in copies.walk(root)] == ["Grupo/01 Tema.flac"]


def test_an_uploaded_cover_is_always_written_again(bench):
    files = samples.album_files(samples.simple_album(1), bench.tones)
    picture = samples.image("teal")
    hidden = picture[:2] + b"\xff\xe1\x00\x0eExif\x00\x00SECRET" + picture[2:]
    ident = bench.upload({**files, "cover.jpg": hidden, "extra/cover.jpg": b"\xff\xd8\xffno es una imagen"})
    bench.run()
    assert not any(b"SECRET" in p.read_bytes() for p in (bench.store.staging(ident) / "in").iterdir())
    assert bench.get(ident)["data"]["cover"]["name"] == "cover.jpg"


def test_numbers_out_of_measure_are_left_out(bench):
    from mlm.intake import _short
    assert _short(int("9" * 300)) is None and _short(-1) is None and _short(True) is True and _short(12) == 12
    assert _short(["a" * 2000, "\ud800b"]) == ["a" * 1000, "b"]


@pytest.mark.parametrize("url, location, good", [
    ("https://musicbrainz.org/ws/2/x", None, True), ("https://musicbrainz.org/ws/2/x", "/ws/2/y", True),
    ("https://musicbrainz.org/ws/2/x", "https://otro.example/", False), ("https://musicbrainz.org/ws/2/x", "http://musicbrainz.org/", False)])
def test_musicbrainz_does_not_lead_elsewhere(url, location, good):
    import io
    import requests
    from urllib3 import HTTPResponse
    from mlm.identify import _checked
    answer = requests.Response()
    answer.url, answer.status_code, answer.raw = url, 302 if location else 200, HTTPResponse(io.BytesIO(b"x"), preload_content=False)
    if location:
        answer.headers["location"] = location
    if good:
        _checked(answer)
        assert answer.content == b"x"
        return
    with pytest.raises(ConnectionError):
        _checked(answer)


def test_other_programs_do_not_receive_the_keys_of_home_assistant(monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "secreto")
    assert "SUPERVISOR_TOKEN" not in intake.plain_env()


# --- Second round

def _many(bench, n, version=3):
    from mlm.audio import audio_range
    name, content = next(iter(samples.album_files(samples.simple_album(1), bench.tones, "mp3").items()))
    path = bench.tones / f"many-{name}"
    path.write_bytes(content)
    frames = b"".join(b"TXXX" + (4 + len(str(i))).to_bytes(4, "big") + b"\0\0" + b"\0%d\0ab" % i for i in range(n))
    size = len(frames)
    head = b"ID3" + bytes([version, 0, 0]) + bytes([size >> 21 & 127, size >> 14 & 127, size >> 7 & 127, size & 127])
    path.write_bytes(head + frames + content[audio_range(path)[0]:])
    return path


@pytest.mark.parametrize("version", [3, 4])
def test_thousands_of_tiny_tags_are_not_read(bench, version):
    import time
    from beets.library import Item, ReadError
    from mlm import tags
    assert tags.open_media(_many(bench, 1500, version)).length
    path, start = _many(bench, 100_000, version), time.monotonic()
    with pytest.raises(tags.UnsupportedFile):
        tags.open_media(path)
    with pytest.raises(tags.UnsupportedFile):
        tags.snapshot(path)
    with pytest.raises(ReadError):
        Item.from_path(str(path).encode())
    assert time.monotonic() - start < 3


def test_what_one_file_takes_is_not_taken_from_the_next(bench, monkeypatch):
    from beets.library import Item
    from mlm import tags
    from mlm.audio import audio_range
    monkeypatch.setattr(tags, "MAX_INFLATED", 1_000_000)
    name, content = next(iter(samples.album_files(samples.simple_album(1), bench.tones, "mp3").items()))
    path = bench.tones / name
    path.write_bytes(content)
    path.write_bytes(_bomb(700_000) + content[audio_range(path)[0]:])
    for _ in range(4):
        assert len(Item.from_path(str(path).encode())["lyrics"]) == 700_000


def test_reading_again_and_again_does_not_stop_the_writing(bench):
    bench.import_as_is(samples.simple_album(1))
    ident = bench.upload_album(samples.simple_album(2))
    bench.run()
    bench.decide(ident, action="as_is")
    for _ in range(6):  # somebody asks every time
        bench.store.set_meta("refresh", True)
        bench.worker.step()
    assert bench.get(ident)["state"] == "done"


def test_a_stopped_restoration_neither_goes_on_nor_keeps_others_waiting(bench):
    store = bench.store
    mine = store.create_job("restore", "restoring", "u1", "Uno", "Mía", {})
    other = store.create_job("restore", "restoring", "u2", "Dos", "Otra", {})
    store.spend("u1", "Uno", 5000)
    assert store.next_job("restore", ("restoring",))["id"] == other
    store.release("u1", True, "a", "Ada")
    assert store.get_job(mine)["state"] == "failed" and store.get_job(other)["state"] == "restoring"


async def test_restoring_counts_for_the_brake(client, bench, vault, sample, root, monkeypatch):  # noqa: F811
    from mlm import store
    sample("flac", "Grupo/Disco/01 Tema")
    full(bench, "2026-01-01_030000", monkeypatch)
    shutil.rmtree(root / "Grupo")
    bench.store.person("u-normal", "Normal")
    bench.store.set_level("u-normal", "manager", None, "a", "Ada")
    from mlm.web import VAULT
    ident = bench.store.create_job("restore", "checking", "u-normal", "Normal", "Copia", {"source": {"vault": "2026-01-01_030000"}})
    bench.run()
    bench.store.move_job(ident, ("open",), "comparing", {"scope": "", "only": None})
    bench.run()
    assert bench.store.get_job(ident)["state"] == "ready" and VAULT
    monkeypatch.setattr(store, "PER_HOUR", 0)
    body = {"changes": False, "total": 1}
    assert (await ask(client, "POST", f"/api/restores/{ident}/start", NORMAL, json=body))[0] == 429
    bench.store.release("u-normal", False, "a", "Ada")
    bench.store.update_job(ident, user="otra", user_name="Otra")
    assert (await ask(client, "POST", f"/api/restores/{ident}/start", NORMAL, json=body))[0] == 200
    assert bench.store.get_job(ident)["user"] == "u-normal"


def test_something_too_big_can_be_done_once_it_has_been_seen(bench):
    store = bench.store
    assert not store.spend("u1", "Uno", 600, 600)
    store.release("u1", False, "a", "Ada")
    assert not store.spend("u1", "Uno", 601, 601)
    store.release("u1", False, "a", "Ada")
    assert store.spend("u1", "Uno", 601, 601) and not store.spend("u1", "Uno", 601, 601)


def test_the_copy_of_a_week_ago_is_not_pushed_out(bench, vault, sample, monkeypatch):
    import time
    old = time.strftime("%Y-%m-%d_%H%M%S", time.localtime(time.time() - 86400 * 10))
    sample("flac", "Grupo/Disco/01 Tema")
    full(bench, old, monkeypatch)
    for h in (3, 2, 1):
        sample("flac", f"Grupo/Disco/0{9 - h} Tema")
        full(bench, time.strftime("%Y-%m-%d_%H%M%S", time.localtime(time.time() - 3600 * h)), monkeypatch)
    assert copies.versions(vault)[-1] == old


def test_searches_are_counted_by_person(bench):
    bench.store.create_lookup({}, "u1")
    assert bench.store.queued_lookups("u1") == 1 and bench.store.queued_lookups("u2") == 0


def test_what_cannot_be_read_when_undoing_is_not_lost(bench, root, monkeypatch):
    files = {**samples.album_files(samples.simple_album(1), bench.tones), "cover.jpg": samples.image("teal")}
    ident = bench.upload(files)
    bench.run()
    bench.decide(ident, action="as_is")
    bench.run()
    def there():
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    before = there()
    monkeypatch.setattr(intake, "inspect", _without_covers(intake.inspect))
    for _ in range(2):
        assert bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "Persona")
        bench.run()
        assert not list(root.glob("Grupo*")) and bench.get(ident)["state"] == "waiting"
        bench.decide(ident, action="as_is")
        bench.run()
        assert there() == before
    assert bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "Persona")
    bench.run()
    bench.decide(ident, action="discard")
    bench.run()
    assert [p.read_bytes() for p in root.rglob("cover.jpg")] == [next(v for k, v in before.items() if str(k).endswith("cover.jpg"))]


def _without_covers(real):
    def inspect(folder, files, limits):
        found = real(folder, files, limits)
        for album in found["albums"]:
            if album["cover"]:
                found["ignored"].append(album["cover"]["name"])
                album["cover"] = None
        return found
    return inspect


def test_joining_does_not_make_an_album_of_others_ones_own(bench):
    ident = bench.import_as_is(samples.simple_album(1))
    bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "Persona")
    bench.run()
    undone = bench.get(ident)
    assert undone["data"]["undone"] == [undone["user"]]
    item = bench.store.get(bench.upload_album(samples.simple_album(1)))
    with pytest.raises(Refused):
        bench.store.decide(ident, undone["version"], {"action": "discard"}, "otra", "Otra")
    assert item


def test_names_that_cannot_be_restored_are_told(bench, vault, sample, monkeypatch):
    sample("flac", "Grupo/Disco/01\tTema")
    data = full(bench, "2026-01-01_030000", monkeypatch)["data"]
    assert data["unrestorable"] == 1 and data["omitted"] == ["Grupo/Disco/01\tTema.flac"]


def test_a_recovery_that_always_fails_is_told(bench, monkeypatch):
    def broken():
        raise OSError("no")
    bench.store.journal("x" * 32, {"kind": "import"})
    monkeypatch.setattr(bench.worker.importer, "recover", broken)
    for _ in range(5):
        bench.worker.step()
    assert bench.store.meta("stuck") == "OSError"


# --- Third round

def test_some_tiny_tags_before_a_large_one_are_not_read_either(bench):
    import time
    from mlm import tags
    from mlm.audio import audio_range

    def song(large, tiny):
        path = _many(bench, tiny)
        content = path.read_bytes()
        start = audio_range(path)[0]
        frames = content[10:start] + b"PRIV" + (large + 2).to_bytes(4, "big") + b"\0\0" + b"a\0" + bytes(large)
        size = len(frames)
        path.write_bytes(b"ID3\3\0\0" + bytes([size >> 21 & 127, size >> 14 & 127, size >> 7 & 127, size & 127]) + frames + content[start:])
        return path
    assert tags.open_media(song(20 * 1024 ** 2, 60)).length  # a large picture with the usual tags
    path, start = song(38 * 1024 ** 2, 1900), time.monotonic()
    with pytest.raises(tags.UnsupportedFile):
        tags.open_media(path)
    assert time.monotonic() - start < 3


def test_albums_undone_with_dev2_know_whose_they_are(bench):
    from mlm.store import Store
    ident = undone(bench)
    item = bench.get(ident)
    bench.store.update(ident, data={**item["data"], "undone": True})
    store = Store(bench.data_dir)
    assert store.get(ident)["data"]["undone"] == [item["user"]]
    assert store.decide(ident, store.get(ident)["version"], {"action": "discard"}, item["user"], "Persona")
    bench.run()
    assert bench.get(ident)["state"] == "discarded" and list(bench.root.rglob("*.flac"))


def test_what_waits_is_measured_once_opened(bench):
    from conftest import make_zip
    files = {f"{n}/{k}": v for n in range(1, 4) for k, v in samples.album_files(samples.simple_album(n), bench.tones).items()}
    bench.upload({"todo.zip": make_zip(files)}, user="u1")
    bench.run()
    items = bench.store.imports(("waiting",))
    size = sum(map(len, files.values()))
    assert len(items) == 3 and size * 0.9 < bench.store.waiting_size("u1") <= size


def test_the_pass_is_only_spent_when_it_is_needed(bench):
    store = bench.store
    assert not store.spend("u1", "Uno", 600, 600)
    store.release("u1", False, "a", "Ada")
    assert store.spend("u1", "Uno", 1) and store.spend("u1", "Uno", 600, 600)
    assert not store.spend("u1", "Uno", 600, 600)


def test_tags_inside_tags_do_not_take_the_memory(bench):
    import tracemalloc
    from mlm import tags
    from mlm.audio import audio_range

    def nested(depth, size):
        path = _many(bench, 1)
        content = path.read_bytes()
        inside = b"PRIV" + (size + 2).to_bytes(4, "big") + b"\0\0a\0" + bytes(size)
        for n in range(depth):
            body = b"c%d\0" % n + bytes(16) + inside
            inside = b"CHAP" + len(body).to_bytes(4, "big") + b"\0\0" + body
        size = len(inside)
        path.write_bytes(b"ID3\3\0\0" + bytes([size >> 21 & 127, size >> 14 & 127, size >> 7 & 127, size & 127]) + inside + content[audio_range(path)[0]:])
        return path
    assert tags.open_media(nested(1, 1000)).length
    path = nested(100, 5 * 1024 ** 2)
    tracemalloc.start()
    with pytest.raises(tags.UnsupportedFile):
        tags.open_media(path)
    used = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert used < 60 * 1024 ** 2
    assert tags.open_media(nested(1, 1000)).length  # and the next one is read as always


# --- Before publishing

async def test_what_is_still_to_come_counts(client, bench, sample, monkeypatch):  # noqa: F811
    """Uploads and replacements look at the same free space, and none can take what was promised to another."""
    from types import SimpleNamespace
    from mlm import problems, web_repair
    song = sample("flac", "Grupo/Disco/01 Tema")
    song.write_bytes(bytes(5000))
    bench.run()
    file = {"path": "Grupo/Disco/01 Tema.flac", "version": problems.seen(bench.library, "Grupo/Disco/01 Tema.flac")}
    free = [40 * MIB]
    monkeypatch.setattr(web_repair.shutil, "disk_usage", lambda path: SimpleNamespace(free=free[0], total=free[0], used=0))
    got = [await ask(client, "POST", "/api/replacements", json={"file": file, "name": "a.flac", "size": 8 * MIB}) for _ in range(5)]
    assert [s for s, _ in got] == [200, 200, 200, 507, 507]
    _, new = await ask(client, "POST", "/api/uploads")
    sizes = [(await ask(client, "POST", f"/api/uploads/{new['id']}/files", json={"name": f"{n}.flac", "size": 4 * MIB}))[0] for n in range(2)]
    assert sizes == [200, 200]  # 24 of the first ones and 8 of these
    _, new = await ask(client, "POST", "/api/uploads")
    await ask(client, "POST", f"/api/uploads/{new['id']}/files", json={"name": "a.flac", "size": 7 * MIB})
    _, last = await ask(client, "POST", "/api/uploads")
    assert (await ask(client, "POST", f"/api/uploads/{last['id']}/files", json={"name": "a.flac", "size": 2 * MIB}))[0] == 507
    free[0] = MIB
    assert (await ask(client, "POST", f"/api/replacements/{got[0][1]['part']}?offset=0", data=b"x" * 1000))[0] == 507


def test_one_zip_does_not_bring_more_than_what_can_wait(bench, tones, monkeypatch):
    from mlm import worker
    monkeypatch.setattr(worker, "WAITING_PER_PERSON", 3)
    def packed(n, start=1):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for k in range(start, start + n):
                for name, content in samples.album_files(samples.simple_album(k, 1), tones).items():
                    z.writestr(f"{k}/{name}", content)
        return out.getvalue()
    big = bench.upload({"todo.zip": packed(4)})
    bench.run()
    item = bench.get(big)
    assert item["state"] == "rejected" and "4 álbumes" in item["message"] and bench.store.count(("waiting",)) == 0
    bench.upload({"todo.zip": packed(3)})
    bench.run()
    assert bench.store.count(("waiting",)) == 3


def test_a_light_copy_does_not_say_what_only_administrators_see(bench):
    from mlm.copies import _about
    for action in ("level", "braked", "released", "settings", "edited"):
        bench.store.log("u1", "P", action, "x")
    assert [h["action"] for h in json.loads(_about(bench.store, bench.settings)["historial.json"])] == ["edited"]
