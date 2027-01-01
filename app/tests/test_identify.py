"""Identification with recorded answers of MusicBrainz."""

import pytest

import mb_replay
import samples
from conftest import names
from mlm import PROJECT, VERSION, identify, tags
from mlm.identify import parse_release


def test_agent_has_no_personal_data(musicbrainz):
    assert musicbrainz.headers["User-Agent"] == identify.USER_AGENT
    # Only what MusicBrainz and LRCLIB ask for: the name, the version and the page of the project.
    page = f" ( {PROJECT} )" if PROJECT else ""
    assert identify.USER_AGENT == f"ha-music-library-manager/{VERSION}{page}" and "@" not in identify.USER_AGENT


def test_one_request_per_second(musicbrainz):
    assert identify.http_session().limiter.bucket_factory.__class__
    from beets.metadata_plugins import get_metadata_source
    assert get_metadata_source("musicbrainz").mb_api.rate_limit == 1.0


@pytest.mark.parametrize("name", ["clear", "ambiguous", "multidisc", "compilation"])
def test_the_right_release_is_among_the_first(name):
    album = mb_replay.album(name)
    found = identify.identify(mb_replay.fake_items(album))
    best = found[0]
    assert best.similarity > 0.9 and best.track_count == len(album["tracks"])
    assert album["mb_albumid"] in [c.release for c in found if best.similarity - c.similarity < 0.03]


def test_chosen_edition_is_written_in_the_tags(bench, root):
    album = mb_replay.album("ambiguous")
    ident = bench.upload_album(album, kind="mp3")
    bench.run()
    item = bench.get(ident)
    assert item["reason"] == "several_editions"
    assert {"year", "country", "label", "track_count"} <= item["data"]["candidates"][0].keys()
    bench.decide(ident, action="candidate", release=album["mb_albumid"])
    bench.run()
    assert bench.get(ident)["state"] == "done", bench.get(ident)
    found = names(root)
    assert len(found) == 5 and found[0].startswith("Miles Davis/Kind of Blue/01 So What")
    fields = tags.read_fields(root / found[0])
    assert fields["mb_albumid"] == album["mb_albumid"]
    assert fields["artist"] == "Miles Davis" and fields["artists"] == ["Miles Davis"]


@pytest.mark.parametrize("name", ["multidisc", "compilation"])
def test_multidisc_and_compilation(bench, root, name):
    album = mb_replay.album(name)
    ident = bench.upload_album(album)
    bench.run()
    if bench.get(ident)["state"] == "waiting":
        bench.decide(ident, action="candidate", release=album["mb_albumid"])
        bench.run()
    assert bench.get(ident)["state"] == "done", bench.get(ident)
    found = names(root)
    assert len(found) == len(album["tracks"])
    if name == "multidisc":
        assert any(f.startswith("Nine Inch Nails/") and "/2-01 " in f for f in found)
    else:
        assert all(f.startswith("Various Artists/") for f in found)
        fields = tags.read_fields(root / found[0])
        assert fields["comp"] is True and fields["artist"] != "Various Artists"


def test_pasted_link(bench):
    album = mb_replay.album("ambiguous")
    ident = bench.upload_album({**album})
    bench.run()
    link = f"https://musicbrainz.org/release/{album['mb_albumid']}?tab=x"
    bench.decide(ident, action="search", release=parse_release(link))
    bench.run()
    item = bench.get(ident)
    assert item["state"] == "waiting" and item["reason"] == "chosen_release"
    assert [c["release"] for c in item["data"]["candidates"]] == [album["mb_albumid"]]


@pytest.mark.parametrize("text", [
    "", "hola", "https://musicbrainz.org/artist/561d854a-6a28-4aa7-8c99-323e6ce46c2a",
    "https://otra.example/release/561d854a-6a28-4aa7-8c99-323e6ce46c2a", "561d854a",
])
def test_other_links_are_refused(text):
    with pytest.raises(identify.NotARelease):
        parse_release(text)


def test_no_answer_is_not_the_same_as_unknown(bench, offline):
    ident = bench.upload_album(mb_replay.album("clear"))
    for _ in range(10):
        bench.run()
        bench.store.wake(ident)
    assert bench.get(ident)["reason"] == "service_down"


def test_import_with_the_original_tags_does_not_touch_the_files(bench, root, tones):
    files = samples.album_files(samples.simple_album(1), tones)
    ident = bench.upload(files)
    bench.run()
    bench.decide(ident, action="as_is")
    bench.run()
    assert [(root / n).read_bytes() for n in names(root)] == list(files.values())


@pytest.mark.parametrize("variant", samples.VARIANTS)
def test_audio_and_other_tags_survive_identification(tmp_path, tones, variant):
    path = samples.make(variant, tmp_path / "x", tones)
    before, audio = tags.snapshot(path), samples.pcm_md5(path)
    changes = {"title": "Otro", "artist": "A & B", "artists": ["A", "B"], "mb_trackid": "t",
               "mb_albumid": "r", "mb_artistids": ["1", "2"], "year": 2001, "comp": False}
    touched = tags.touched_keys(tags.open_media(path), changes)
    tags.apply_changes(path, changes)
    after = tags.snapshot(path)
    assert {k for k, _ in (before - after) + (after - before)} <= touched
    fields = tags.read_fields(path)
    assert {k: fields[k] for k in changes if k != "comp"} == {k: v for k, v in changes.items() if k != "comp"}
    assert samples.pcm_md5(path) == audio


@pytest.mark.parametrize("whole", [5, 0.5])
def test_an_answer_that_trickles_is_left(monkeypatch, whole):
    """With a real server of this computer: a few bytes each time, always before the limit of each piece."""
    import http.server
    import threading
    import time
    from types import SimpleNamespace

    import requests

    class Slow(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "10")
            self.end_headers()
            try:
                for _ in range(10):
                    self.wfile.write(b"x")
                    time.sleep(0.15)
            except OSError:
                pass

        def log_message(self, *a):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(identify, "WHOLE", whole)
    real = requests.get(f"http://127.0.0.1:{server.server_port}/", stream=True, timeout=5, proxies={"http": ""})
    answer = SimpleNamespace(url="https://musicbrainz.org/x", headers={}, is_redirect=False, raw=real.raw, close=real.close)
    try:
        if whole == 5:
            identify._checked(answer)
            assert answer._content == b"x" * 10
        else:
            with pytest.raises(ConnectionError):
                identify._checked(answer)
    finally:
        server.shutdown()
