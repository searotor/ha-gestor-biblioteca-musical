"""Rule 9: uploaded files are not to be trusted."""

import io
import json
import struct
import zipfile
import zlib

import pytest

import samples
from conftest import make_zip, names, tree_state
from mlm import intake
from mlm.intake import Limits


def outcome(bench, files):
    ident = bench.upload(files)
    bench.run()
    item = bench.get(ident)
    return item["state"], item["message"] or ""


@pytest.fixture
def good(tones):
    return samples.album_files(samples.simple_album(1), tones)


def test_zip_with_mac_and_windows_leftovers(bench, good, root):
    files = {f"Disco/{k}": v for k, v in good.items()} | {
        "__MACOSX/Disco/._01.flac": b"x", "Disco/._02.flac": b"x", "Disco/.DS_Store": b"x",
        "Disco/Thumbs.db": b"x", "Disco/desktop.ini": b"x", "Disco/rip.log": b"registro"}
    ident = bench.upload({"disco.zip": make_zip(files)})
    bench.run()
    item = bench.get(ident)
    assert item["state"] == "waiting" and len(item["data"]["tracks"]) == 2
    assert item["data"]["ignored"] == ["Disco/rip.log"]


@pytest.mark.parametrize("name", [
    "../fuera.flac", "a/../../fuera.flac", "/etc/fuera.flac", "C:/fuera.flac", "..\\fuera.flac",
    "a/..\\..\\fuera.flac", "\\\\nas\\fuera.flac",
])
def test_zip_with_malicious_paths(bench, good, tmp_path, root, name):
    before = {p for p in tmp_path.rglob("*") if "staging" not in p.parts and "data" not in p.parts}
    state, message = outcome(bench, {"x.zip": make_zip({name: good["01.flac"]})})
    assert state == "rejected" and "ruta" in message
    after = {p for p in tmp_path.rglob("*") if "staging" not in p.parts and "data" not in p.parts}
    assert before == after


def test_zip_with_a_link(bench):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        info = zipfile.ZipInfo("01.flac")
        info.external_attr = 0o120777 << 16
        z.writestr(info, "/data/options.json")
    assert outcome(bench, {"x.zip": out.getvalue()})[0] == "rejected"


def test_zip_bomb(bench, monkeypatch):
    bench.settings = bench.worker.settings = bench.settings.replace(max_unpacked=20 * 1024 ** 2)
    big = make_zip({f"{n}.flac": bytes(8 * 1024 ** 2) for n in range(4)})
    assert len(big) < 200_000
    state, message = outcome(bench, {"x.zip": big})
    assert state == "rejected" and "grande" in message


def test_zip_that_lies_about_its_size(tmp_path):
    """The declared size is small; what comes out is not."""
    raw = zlib.compressobj(9, zlib.DEFLATED, -15)
    body = raw.compress(bytes(5_000_000)) + raw.flush()
    name, crc, lie = b"a.flac", zlib.crc32(bytes(5_000_000)), 100
    local = struct.pack("<4sHHHHHIIIHH", b"PK\3\4", 20, 0, 8, 0, 0, crc, len(body), lie, len(name), 0) + name
    central = struct.pack("<4sHHHHHHIIIHHHHHII", b"PK\1\2", 20, 20, 0, 8, 0, 0, crc, len(body), lie,
                          len(name), 0, 0, 0, 0, 0, 0) + name
    end = struct.pack("<4sHHHHIIH", b"PK\5\6", 0, 0, 1, 1, len(central), len(local) + len(body), 0)
    (tmp_path / "x.zip").write_bytes(local + body + central + end)
    with pytest.raises(intake.Rejected):
        intake.unpack(tmp_path / "x.zip", tmp_path / "out", Limits(unpacked=1_000_000), 0)
    assert sum(p.stat().st_size for p in (tmp_path / "out").iterdir()) <= 1_100_000


def test_too_many_files_in_a_zip(bench):
    bench.settings = bench.worker.settings = bench.settings.replace(max_files=10)
    assert outcome(bench, {"x.zip": make_zip({f"{n}.txt": b"" for n in range(11)})})[0] == "rejected"


@pytest.mark.parametrize("content", [
    b"MZ" + bytes(5000), b"<html><script>alert(1)</script></html>", b"", b"fLaC" + bytes(3000),
    b"#EXTM3U\n#EXTINF:10,\nfile:///data/options.json\n",
])
@pytest.mark.parametrize("name", ["01.flac", "01.mp3", "01.m4a"])
def test_file_disguised_as_audio(bench, root, name, content):
    state, message = outcome(bench, {name: content})
    assert state == "rejected" and name in message and names(root) == []


def test_one_bad_file_rejects_the_album(bench, good, root):
    state, message = outcome(bench, {**good, "03.flac": b"nada"})
    assert state == "rejected" and "03.flac" in message


def test_renamed_format(bench, good):
    assert outcome(bench, {"01.mp3": good["01.flac"]})[0] == "rejected"


@pytest.mark.parametrize("name", ["01.wav", "01.wma", "01.ogg", "01.OPUS", "01.aiff"])
def test_unsupported_format(bench, good, name):
    state, message = outcome(bench, {**good, name: b"x"})
    assert state == "rejected" and "FLAC, M4A y MP3" in message


def test_nothing_useful(bench):
    assert outcome(bench, {"leeme.txt": b"hola"})[0] == "rejected"


def test_video_is_not_audio(bench, tones):
    out = tones / "v.mp4"
    samples._ffmpeg("-f", "lavfi", "-i", "color=red:size=64x64:d=1", "-c:v", "mpeg4", "-y", str(out))
    assert outcome(bench, {"01.m4a": out.read_bytes()})[0] == "rejected"


def test_analysis_that_never_ends(bench, good, monkeypatch):
    monkeypatch.setattr(intake, "TIMEOUT", 0.05)
    state, message = outcome(bench, good)
    assert state == "rejected" and "tiempo" in message


def test_two_albums_in_one_upload(bench, tones):
    files = {f"{n}/{k}": v for n in (1, 2)
             for k, v in samples.album_files(samples.simple_album(n), tones).items()}
    bench.upload({"todo.zip": make_zip(files)})
    bench.run()
    items = bench.store.imports()
    assert sorted(i["title"] for i in items) == ["Grupo 1 - Disco 1", "Grupo 2 - Disco 2"]
    assert all(i["state"] == "waiting" for i in items)


def test_cover_and_lyrics_travel_with_the_album(bench, good, root):
    bench.import_as_is  # noqa: B018
    ident = bench.upload({**good, "Folder.JPG": samples.image(), "02.lrc": b"[00:01.00]Hola",
                          "falsa.jpg": b"nada"})
    bench.run()
    bench.decide(ident, action="as_is")
    bench.run()
    assert names(root) == ["Grupo 1/Disco 1/01 Tema 1.flac", "Grupo 1/Disco 1/02 Tema 2.flac",
                           "Grupo 1/Disco 1/02 Tema 2.lrc", "Grupo 1/Disco 1/cover.jpg"]


def test_hostile_tags_cannot_choose_the_path(bench, root, tones, tmp_path):
    album = {"album": "../../../fuera", "albumartist": "..", "tracks": [
        {"title": "/etc/passwd", "track": 1}, {"title": "CON", "track": 2}, {"title": "a" * 400, "track": 3}]}
    ident = bench.import_as_is(album)
    assert bench.get(ident)["state"] == "done"
    found = names(root)
    assert len(found) == 3 and all(len(f.split("/")) == 3 for f in found)
    assert all(len(part.encode()) <= 200 for f in found for part in f.split("/"))
    assert not list(tmp_path.glob("fuera*"))


def test_uploads_do_not_touch_the_library(bench, good, root, sample):
    sample("flac")
    before = tree_state(root)
    for files in (good, {"a.flac": b"x"}, {"x.zip": b"PK\3\4roto"}):
        bench.upload(files)
    bench.run()
    assert tree_state(root) == before


def test_result_is_plain_data(bench, good):
    ident = bench.upload(good)
    bench.run()
    json.dumps(bench.get(ident))
