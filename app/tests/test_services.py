"""Which services are asked, in which order, how fast, and what is done with their keys. The answers have the
shape of the real ones, with invented contents."""

import json
import os

import pytest

import mb_replay
import samples
from mlm import identify, index, online, pace
from mlm.services import READ, SERVICES, Invalid, Services
from test_online import CAA, GROUP, LRC, MBID, words
from test_web import USER, WRITE, ask, client  # noqa: F401

FANART = "https://webservice.fanart.tv/v3/music/albums"
KEY = "clave-de-mentira-1234"


# --- What comes, and what can be chosen ------------------------------------------------------------------------

def test_the_ones_of_always_come_on_and_the_rest_off(bench):
    s = bench.worker.services
    assert [s.order(k) for k in ("metadata", "covers", "lyrics")] == [["musicbrainz"], ["coverartarchive"], ["lrclib"]]
    assert s.finds("covers") and s.finds("lyrics")


def test_priority_and_unknown_ones(bench):
    bench.choose(keys={"fanarttv": KEY}, fanarttv=True, order={"covers": ["fanarttv", "coverartarchive"]})
    s = bench.worker.services
    assert s.order("covers") == ["fanarttv", "coverartarchive"]
    bench.store.set_meta("services", {"on": {"otro": True}, "order": {"lyrics": ["otro", "lrclib"]}, "find": {}})
    assert s.order("lyrics") == ["lrclib"]


@pytest.mark.parametrize("wrong", [
    {}, {"on": {}, "order": {}, "find": {}}, {"on": {i: True for i in SERVICES}}, {"order": {"metadata": [], "covers": [], "lyrics": []}},
    {"order": {"metadata": ["musicbrainz", "musicbrainz"], "covers": ["coverartarchive", "fanarttv"], "lyrics": ["lrclib"]}},
    {"find": {"covers": 1, "lyrics": True}}, {"order": {"metadata": [["x"]], "covers": [], "lyrics": []}}, {"on": {i: "x" for i in SERVICES}},
])
def test_wrong_choices(bench, wrong):
    good = {"on": {i: s.default for i, s in SERVICES.items()}, "find": {"covers": True, "lyrics": True},
            "order": {k: [i for i, s in SERVICES.items() if s.kind == k] for k in ("metadata", "covers", "lyrics")}}
    assert bench.worker.services.choose(good) == []
    with pytest.raises(Invalid):
        bench.worker.services.choose({**good, **wrong} if wrong else {})


# --- Keys ------------------------------------------------------------------------------------------------------------

def test_keys_are_apart_and_private(bench):
    s = bench.worker.services
    with pytest.raises(Invalid):
        bench.choose(fanarttv=True)
    s.set_key("fanarttv", KEY)
    s.accept("fanarttv", READ["fanarttv"])
    bench.choose(fanarttv=True)
    assert s.order("covers") == ["coverartarchive", "fanarttv"] and s.key("fanarttv") == KEY
    assert os.stat(bench.data_dir / "keys.json").st_mode & 0o777 == 0o600
    assert KEY not in json.dumps(s.shown())
    assert not [f for f in bench.data_dir.rglob("app.db*") if KEY.encode() in f.read_bytes()]
    s.set_key("fanarttv", None)
    assert s.order("covers") == ["coverartarchive"] and s.key("fanarttv") is None and KEY not in (bench.data_dir / "keys.json").read_text()


@pytest.mark.parametrize("key", ["", "corta", "con espacio 1234", "salto\r\nX-Otra: 1", "ñandú-12345678", "a" * 201])
def test_odd_keys(bench, key):
    with pytest.raises(Invalid):
        bench.worker.services.set_key("fanarttv", key)


def test_the_key_never_leaves_for_another_address(internet):
    group = f"{FANART}/{GROUP}"
    internet.answers = {group: (302, {"Location": f"https://assets.fanart.tv/{GROUP}"}, b""), "https://assets.fanart.tv/": {}}
    online.fanart(GROUP, KEY)
    assert [(u, bool(h)) for u, h in internet.secrets] == [(group, True), (f"https://assets.fanart.tv/{GROUP}", False)]
    assert internet.secrets[0][1] == {"client-key": KEY}  # as personal, and only as that
    assert not [u for u in internet.asked if KEY in u]


@pytest.mark.parametrize("place", ["http://webservice.fanart.tv/x", "https://otro.example/x", "https://127.0.0.1/", "https://coverartarchive.org/x"])
def test_redirections_stay_in_the_same_service(internet, place):
    internet.answers = {FANART: (302, {"Location": place}, b"")}
    with pytest.raises(identify.ServiceUnavailable):
        online.fanart(GROUP, KEY)
    assert len(internet.asked) == 1


async def test_only_administrators_and_the_key_is_not_shown(client, bench):  # noqa: F811
    bench.store.person("u-normal", "x")
    bench.store.set_level("u-normal", "manager", None, "a", "A")
    normal = {**USER, "X-MLM-Request": "1"}
    assert (await ask(client, "GET", "/api/services", normal))[0] == 403
    for path in ("/api/services", "/api/services/key", "/api/services/check"):
        assert (await ask(client, "POST", path, normal, json={}))[0] == 403
        assert (await ask(client, "POST", path, json={"service": "nada", "key": "x"}))[0] == 400
    assert (await ask(client, "POST", "/api/services/key", json={"service": "lrclib", "key": KEY}))[0] == 400
    assert (await ask(client, "POST", "/api/services/key", json={"service": "fanarttv", "key": f" {KEY}\n"}))[0] == 200
    texts = [await (await client.get(p, headers=WRITE)).text() for p in ("/api/services", "/api/status", "/api/history")]
    assert not [t for t in texts if KEY in t] and '"has_key": true' in texts[0] and "clave guardada" in texts[2]
    assert "clave guardada" not in await (await client.get("/api/history", headers=USER)).text()


async def test_check_a_service(client, bench, internet):  # noqa: F811
    async def check(service):
        return await ask(client, "POST", "/api/services/check", json={"service": service})
    assert (await check("fanarttv"))[0] == 409  # no key
    bench.worker.services.set_key("fanarttv", KEY)
    assert (await check("fanarttv"))[0] == 409 and not internet.asked  # its conditions first
    bench.worker.services.accept("fanarttv", READ["fanarttv"])
    internet.answers = {FANART: (401, {}, b"")}
    assert (await check("fanarttv"))[1] == {"ok": False, "why": "No acepta la clave"}
    internet.answers = {FANART: {}, LRC: (500, {}, b""), "https://musicbrainz.org/ws/2/": {}}
    assert (await check("fanarttv"))[1] == {"ok": True}
    assert (await check("lrclib"))[1]["why"] == "No responde"
    assert (await check("musicbrainz"))[1]["ok"] and (await check("coverartarchive"))[1]["ok"]


# --- How fast ----------------------------------------------------------------------------------------------------------

def test_no_more_than_forty_a_minute(bench, internet, monkeypatch):
    start = pace.clock()
    for n in range(20):
        online.get_json("lrclib", f"{online.LYRICS}/api/get?{n}")
    assert (pace.clock() - start) / 19 >= 1.49


def test_two_processes_share_the_turn(bench):
    pace.turn("lrclib")
    first = pace.clock()
    pid = os.fork()
    if pid == 0:
        waited = []
        pace.sleep = waited.append
        pace.turn("lrclib")
        os._exit(0 if waited and waited[0] > 1 else 1)
    assert os.waitpid(pid, 0)[1] == 0
    pace.turn("lrclib")
    assert pace.clock() - first > 2.9


def test_too_many_waiting_is_said_and_takes_no_turn(bench, monkeypatch):
    monkeypatch.setattr(pace, "sleep", lambda s: None)
    monkeypatch.setattr(pace, "clock", lambda: 1000.0)
    for _ in range(7):
        pace.turn("lrclib")
    for _ in range(5):
        with pytest.raises(pace.Wait) as err:
            pace.turn("lrclib")
        assert err.value.seconds in (10, 11)


@pytest.mark.parametrize("asked, seconds", [("40", 40), (None, 30), ("x", 30), ("-5", 1), ("nan", 30), ("inf", 3600), ("99999999", 3600)])
def test_waits_what_the_service_says(bench, internet, asked, seconds):
    internet.answers = {LRC: (429, {"Retry-After": asked} if asked else {}, b"")}
    if seconds > pace.PATIENCE:
        with pytest.raises(pace.Wait) as err:
            online.lrclib("Tema 1", "Grupo 1", None, 1)
        assert err.value.seconds == seconds and len(internet.asked) == 1
        with pytest.raises(pace.Wait):
            online.lrclib("Tema 2", "Grupo 1", None, 1)
        assert len(internet.asked) == 1  # nobody asks until then
    else:
        with pytest.raises(pace.Wait):
            online.lrclib("Tema 1", "Grupo 1", None, 1)
        assert len(internet.asked) == 2


async def test_the_screen_is_told_how_long(client, bench, internet):  # noqa: F811
    bench.import_as_is(samples.simple_album(1))
    song = index.album(bench.data_dir, 1)["songs"][0]["id"]
    internet.answers = {LRC: (429, {"Retry-After": "40"}, b"")}
    status, got = await ask(client, "GET", f"/api/lyrics?song={song}")
    assert status == 429 and got["wait"] == 40


def test_importing_waits_and_goes_on_with_the_same_song(bench, root, internet):
    internet.answers = {f"{LRC}/get": (429, {"Retry-After": "40"}, b"")}
    ident = bench.upload_album(samples.simple_album(1))
    bench.run()
    bench.decide(ident, action="as_is")
    bench.run()
    item = bench.get(ident)
    assert (item["state"], item["reason"]) == ("ready", "service_busy") and not item["data"].get("asked")
    internet.answers = {f"{LRC}/get": words()}
    pace.sleep(60)
    bench.store.wake(ident)
    bench.run()
    item = bench.get(ident)
    assert item["state"] == "done" and item["reason"] is None and len(list(root.rglob("*.lrc"))) == 2


def test_a_song_that_fails_does_not_stop_the_rest(bench, root, internet):
    internet.answers = {f"{LRC}/get?track_name=Tema+1": (500, {}, b""), f"{LRC}/get": words()}
    ident = bench.upload_album(samples.simple_album(1, 3))
    bench.run()
    bench.decide(ident, action="as_is")
    bench.run()
    assert bench.get(ident)["state"] == "done" and len(list(root.rglob("*.lrc"))) == 2


# --- Which one answers ----------------------------------------------------------------------------------------------

def test_lyrics_only_from_the_one_in_use(bench, internet):
    s = bench.worker.services
    internet.answers = {f"{LRC}/search": [words(synced=None)]}
    assert online.lyrics(s, "Tema 1", "Grupo 1", None, 1)["service"] == "LRCLIB"
    internet.answers = {LRC: (500, {}, b"")}
    with pytest.raises(identify.ServiceUnavailable):
        online.lyrics(s, "Tema 1", "Grupo 1", None, 1)
    bench.choose(lrclib=False)
    assert online.lyrics(s, "Tema 1", "Grupo 1", None, 1) is None


@pytest.mark.parametrize("on", [True, False])
def test_a_service_that_is_no_longer_offered_leaves_and_the_rest_stays(bench, on):
    before = {"on": {"antiguo": on, "coverartarchive": False}, "order": {"metadata": ["antiguo", "musicbrainz"], "covers": ["fanarttv", "coverartarchive"], "lyrics": ["antiguo", "lrclib"]},
              "find": {"covers": False, "lyrics": True}}
    bench.store.set_meta("services", before)
    bench.store.set_meta("terms", {"antiguo": "2026-12-30", "fanarttv": READ["fanarttv"]})
    keys = bench.data_dir / "keys.json"
    for name in ("antiguo", "lrclib"):
        (bench.data_dir / "pace" / name).write_text("0")
    keys.write_text(json.dumps({"antiguo": "secreto-de-antes", "fanarttv": KEY}))
    s = [Services(bench.data_dir, bench.store) for _ in (1, 2)][1]  # both processes
    assert bench.store.meta("services") == {**before, "on": {"coverartarchive": False}, "order": {**before["order"], "metadata": ["musicbrainz"], "lyrics": ["lrclib"]}}
    assert bench.store.meta("terms") == {"fanarttv": READ["fanarttv"]} and s.key("fanarttv") == KEY
    assert not (bench.data_dir / "pace" / "antiguo").exists() and (bench.data_dir / "pace" / "lrclib").exists()
    assert json.loads(keys.read_text()) == {"fanarttv": KEY} and os.stat(keys).st_mode & 0o777 == 0o600


@pytest.mark.parametrize("content", ["", "[]", "{", '{"fanarttv": 5}'])
def test_an_odd_file_of_keys_does_not_stop_it(bench, content):
    (bench.data_dir / "keys.json").write_text(content)
    assert Services(bench.data_dir, bench.store).key("fanarttv") is None


def fanart(*ids, host="https://assets.fanart.tv", **more):
    return {"albums": {GROUP: {"albumcover": [{"id": i, "url": f"{host}/{i}.jpg", "likes": i, **more} for i in ids]}}}


def test_covers_of_all_when_searching_and_the_first_when_importing(bench, internet):
    bench.choose(keys={"fanarttv": KEY}, fanarttv=True)
    s = bench.worker.services
    internet.answers = {f"{CAA}/release/{MBID}/front": samples.image("red"), FANART: fanart("3", "9"),
                        f"{CAA}/release/{MBID}/": {"images": [{"id": 7, "front": True}]}, "https://assets.fanart.tv/9.jpg": samples.image("blue")}
    found, down = online.covers(s, MBID, GROUP)
    assert [(c["service"], c["ref"]) for c in found] == [("Cover Art Archive", f"release/{MBID}/7"), ("fanart.tv", f"fanarttv/{GROUP}/9"), ("fanart.tv", f"fanarttv/{GROUP}/3")]
    assert not down and next(online.first_covers(s, MBID, GROUP)) == ("Cover Art Archive", samples.image("red"))
    bench.choose(fanarttv=True, order={"covers": ["fanarttv", "coverartarchive"]})
    assert next(online.first_covers(s, MBID, GROUP)) == ("fanart.tv", samples.image("blue"))
    internet.answers[FANART] = (500, {}, b"")
    first = [x for x in online.first_covers(s, MBID, GROUP)]
    assert isinstance(first[0], identify.ServiceUnavailable) and first[1] == ("Cover Art Archive", samples.image("red"))
    assert online.covers(s, MBID, GROUP)[1] == ["fanart.tv: respuesta 500"]


@pytest.mark.parametrize("answer", [
    None, [], {"albums": []}, {"albums": {GROUP: {"albumcover": {}}}}, {"albums": {GROUP: {"albumcover": [1, {"id": "1"}, {"id": "../x", "url": "https://assets.fanart.tv/x"}]}}},
    fanart("1", host="http://assets.fanart.tv"), fanart("1", host="https://192.168.1.1"), fanart("1", host="https://assets.fanart.tv@otro.example"),
])
def test_odd_answers_of_fanart(internet, answer):
    internet.answers = {FANART: answer if answer is not None else b"null"}
    assert online.fanart(GROUP, KEY) == {}


async def test_a_service_that_is_off_is_not_asked(client, internet):  # noqa: F811
    for path in (f"fanarttv/{GROUP}/1",):
        assert (await ask(client, "POST", "/api/covers/take", json={"ref": path}))[0] == 409
    assert not internet.asked


@pytest.mark.parametrize("said, shown", [
    ({}, (None, None)), ({"copyright": "Unknown"}, (None, None)), ({"copyright": " unknown "}, (None, None)), ({"copyright": 5, "copyright_link": ["x"]}, (None, None)),
    ({"copyright": "Sello\n\u202e 1\x00", "copyright_link": "https://sello.example/disco"}, ("Sello 1", "https://sello.example/disco")),
    ({"copyright": "Sello", "copyright_link": "javascript:alert(1)"}, ("Sello", None)), ({"copyright": "Sello", "copyright_link": "https://"}, ("Sello", None)),
    ({"copyright": "Sello", "copyright_link": "http://[mal"}, ("Sello", None)), ({"copyright": "Sello", "copyright_link": "https://a@b.example/"}, ("Sello", None)),
])
def test_whose_each_picture_is(bench, internet, said, shown):
    bench.choose(keys={"fanarttv": KEY}, fanarttv=True, coverartarchive=False)
    internet.answers = {FANART: fanart("9", **said)}
    one = online.covers(bench.worker.services, MBID, GROUP)[0][0]
    assert (one["owner"], one["link"]) == shown


def test_small_ones_to_choose_and_the_whole_one_to_keep(internet, monkeypatch):
    monkeypatch.setattr(online, "_kept", {})
    whole, small = (f"https://assets.fanart.tv/{size}/music/x/albumcover/fanart/9.jpg" for size in ("fanart", "bigpreview"))
    answer = {"albums": {GROUP: {"albumcover": [{"id": "9", "url": whole, "likes": "1"}]}}}
    internet.answers = {FANART: answer, small: b"pequena", whole: b"grande"}
    ref = f"fanarttv/{GROUP}/9"
    assert online.picture(ref, 250, KEY) == b"pequena" and whole not in internet.asked
    assert online.picture(ref, 1200, KEY) == b"grande"
    internet.answers = {FANART: answer, whole: b"grande"}  # it has no small one
    assert online.picture(ref, 250, KEY) == b"grande"


def test_without_services_it_waits(bench, internet):
    bench.choose(musicbrainz=False)
    ident = bench.upload_album(samples.simple_album(1))
    bench.run()
    assert bench.get(ident)["reason"] == "no_services"


def test_a_service_down_is_not_the_same_as_not_finding(bench, offline):
    ident = bench.upload_album(samples.simple_album(2))
    bench.run()
    item = bench.get(ident)
    assert item["reason"] == "service_down" and "MusicBrainz" in item["message"]


@pytest.mark.parametrize("text", ["https://otro.example/release/123", "otro:1", "123", f"https://musicbrainz.org.example/release/{MBID}", f"https://musicbrainz.org/release-group/{MBID}"])
def test_links_that_are_not(text):
    with pytest.raises(identify.NotARelease):
        identify.parse_release(text)


# --- What their conditions ask for -----------------------------------------------------------------------------------

async def test_conditions_are_accepted_before(client, bench):  # noqa: F811
    s = bench.worker.services
    s.set_key("fanarttv", KEY)
    with pytest.raises(Invalid, match="aceptar"):
        bench.choose(accept=False, fanarttv=True)
    normal = {**USER, "X-MLM-Request": "1"}
    assert (await ask(client, "POST", "/api/services/accept", normal, json={"service": "fanarttv", "read": READ["fanarttv"]}))[0] == 403
    for wrong, code in (({"service": "fanarttv", "read": "2020-01-01"}, 409), ({"service": "lrclib", "read": "x"}, 409), ({"service": 1, "read": "x"}, 400), ({}, 400)):
        assert (await ask(client, "POST", "/api/services/accept", json=wrong))[0] == code
    assert not s.accepted("fanarttv")
    assert (await ask(client, "POST", "/api/services/accept", json={"service": "fanarttv", "read": READ["fanarttv"]}))[0] == 200
    bench.choose(accept=False, fanarttv=True)
    assert s.order("covers") == ["coverartarchive", "fanarttv"] and s.pending() == []
    assert "condiciones aceptadas" in json.dumps(bench.store.history(), ensure_ascii=False)


async def test_who_already_used_them_goes_on_and_is_told(client, bench, monkeypatch):  # noqa: F811
    s = bench.worker.services
    s.set_key("fanarttv", KEY)
    bench.store.set_meta("services", {"on": {"fanarttv": True}, "order": {}, "find": {}})
    assert s.order("covers") == ["coverartarchive", "fanarttv"] and s.pending() == ["fanart.tv"]
    bench.choose(accept=False, fanarttv=True, find={"lyrics": False})  # the rest can be changed
    assert (await ask(client, "GET", "/api/status"))[1]["terms"] == ["fanart.tv"]
    assert (await ask(client, "GET", "/api/status", USER))[1]["terms"] == []


def test_the_history_says_whose_the_cover_is(bench, internet, root, musicbrainz):
    bench.choose(keys={"fanarttv": KEY}, coverartarchive=False, fanarttv=True, find={"lyrics": False})
    internet.answers = {FANART: (404, {}, b""), "https://assets.fanart.tv/9.jpg": samples.image("blue")}
    album = {**mb_replay.album("clear"), "tagged": True}
    real = online.fanart
    online.fanart, there = (lambda group, key: {f"fanarttv/{GROUP}/9": {"url": "https://assets.fanart.tv/9.jpg"}}), dict(online._kept)
    online._kept[f"fanarttv/{GROUP}/9"] = "https://assets.fanart.tv/9.jpg"
    try:
        ident = bench.upload_album(album)
        bench.run()
    finally:
        online.fanart = real
        online._kept.clear()
        online._kept.update(there)
    assert bench.get(ident)["state"] == "done" and len(list(root.rglob("cover.jpg"))) == 1
    assert bench.store.history()[0]["detail"].endswith("\nCarátula de fanart.tv") and bench.get(ident)["data"]["imported"]["cover_from"] == "fanart.tv"


# --- What was left by a service that is no longer offered ------------------------------------------------------------

def theirs(ident="antiguo:123"):
    return {"release": ident, "service": "antiguo", "similarity": 1.0, "album": "Disco 1", "artist": "Grupo 1", "missing": [], "extra": [],
            "tracks": [{"title": "De otro", "artist": "Grupo 1", "album": "Disco 1", "albumartist": "Grupo 1", "otro_campo": "123"}] * 2}


def left(bench, album=1, state="waiting", release="antiguo:123", ours=()):
    ident = bench.upload_album(samples.simple_album(album))
    bench.run()
    bench.store.update(ident, state=state, reason="other_service" if state == "waiting" else None, updated=1000.0, decision={"action": "candidate", "release": release},
                       data={**bench.get(ident)["data"], "candidates": [theirs(), *ours], "expired": True, "found_at": 5})
    return ident


def test_what_it_had_found_is_dropped_and_the_album_goes_on_waiting(bench, root):
    ident = left(bench)
    files = sorted(p.name for p in bench.store.staging(ident).rglob("*"))
    bench.store.drop_retired()
    item = bench.get(ident)
    assert (item["state"], item["reason"], item["data"]["candidates"], item["decision"], item["updated"]) == ("waiting", "not_found", [], {}, 1000.0)
    assert "antiguo" not in json.dumps(item) and sorted(p.name for p in bench.store.staging(ident).rglob("*")) == files
    bench.run()
    assert not list(root.rglob("*.flac"))
    before = bench.get(ident)
    bench.store.drop_retired()
    assert bench.get(ident) == before
    bench.decide(ident, action="as_is")
    bench.run()
    assert bench.get(ident)["state"] == "done"


@pytest.mark.parametrize("state", ["ready", "queued"])
def test_what_was_going_to_be_written_with_its_data_asks_again(bench, root, state):
    ident = left(bench, state=state)
    bench.store.update(ident, reason="service_busy")  # it was looking for its lyrics
    bench.store.drop_retired()
    bench.run()
    item = bench.get(ident)
    assert item["state"] == "waiting" and item["reason"] == "not_found" and not list(root.rglob("*.flac"))


def test_what_is_being_written_is_finished(bench, root):
    ident = left(bench, state="ready")
    bench.store.journal(ident, {"kind": "import"})
    before = bench.get(ident)
    bench.store.drop_retired()
    assert bench.get(ident) == before


def test_those_of_musicbrainz_and_what_was_chosen_stay(bench):
    ours = {**theirs(MBID), "service": "musicbrainz"}
    ident = left(bench, release=MBID, ours=[ours])
    bench.store.drop_retired()
    item = bench.get(ident)
    assert item["data"]["candidates"] == [ours] and item["decision"]["release"] == MBID and item["reason"] == "low_similarity"
    whole = left(bench, 2, "ready", MBID, [ours])
    bench.store.drop_retired()
    assert bench.get(whole)["state"] == "ready"


def test_what_is_already_in_the_library_stays(bench, root):
    ident = left(bench)
    bench.store.update(ident, state="done")
    bench.store.drop_retired()
    item = bench.get(ident)
    assert item["state"] == "done" and item["data"]["candidates"] == [] and item["data"]["tracks"]


def test_its_searches_are_dropped(bench):
    kept, asked, found = bench.store.create_lookup({"songs": [], "release": MBID}), bench.store.create_lookup({"songs": [], "release": "antiguo:1"}), bench.store.create_lookup({"songs": []})
    bench.store.answer_lookup(found, "done", [theirs()])
    bench.store.drop_retired()
    assert bench.store.get_lookup(kept) and not bench.store.get_lookup(asked) and not bench.store.get_lookup(found)


def test_an_edit_left_from_before_only_writes_what_is_known(bench, root, sample):
    from mlm import songs, tags
    song = sample("flac", root / "G" / "D")
    index.build_index(bench.library, bench.data_dir)
    rel = str(song.relative_to(root))
    seen = songs.read(bench.library, rel)["version"]
    ident = bench.store.new_id()
    bench.store.create_edit(ident, "u1", "Persona", "G - D", {"kind": "edit", "songs": [{"path": rel, "version": seen}], "release": {rel: {"title": "Otro", "otro_campo": "123"}}})
    bench.run()
    assert bench.store.get_edit(ident)["state"] == "done" and tags.read_fields(song)["title"] == "Otro"


def test_one_already_emptied_says_why_it_waits(bench):
    ident = left(bench)
    bench.store.update(ident, decision={}, data={**bench.get(ident)["data"], "candidates": []})
    bench.store.drop_retired()
    item = bench.get(ident)
    assert item["reason"] == "not_found" and "expired" not in item["data"]


def test_a_search_that_nobody_decided_never_imports(bench, root, musicbrainz):
    ident = bench.upload_album({**mb_replay.album("clear"), "tagged": True})
    bench.store.update(ident, data={**bench.get(ident)["data"], "undone": ["u1"]})
    bench.run()
    data = {k: v for k, v in bench.get(ident)["data"].items() if k != "undone"}
    bench.store.update(ident, state="queued", decision={"action": "refresh", "before": {}}, data={**data, "candidates": []})
    bench.store.drop_retired()
    bench.run()
    assert bench.get(ident)["state"] == "waiting" and not list(root.rglob("*.flac"))


def clear(bench, **values):
    """One that MusicBrainz knows without doubt, waiting for a person."""
    ident = bench.upload_album({**mb_replay.album("clear"), "tagged": True})
    bench.store.update(ident, data={**bench.get(ident)["data"], "undone": ["u1"]})
    bench.run()
    data = {k: v for k, v in bench.get(ident)["data"].items() if k != "undone"}
    bench.store.update(ident, **{"state": "waiting", **values, "data": {**data, "candidates": [], **values.get("data", {})}})
    return ident


def test_a_pasted_link_of_a_service_that_was_down_does_not_end_in_an_import(bench, root, musicbrainz):
    ident = clear(bench, reason="service_down", message="No responde: Antiguo", not_before=1.0, decision={"action": "search", "release": "antiguo:1"})
    bench.store.drop_retired()
    for _ in range(3):
        bench.store.search_again()
        bench.run()
    item = bench.get(ident)
    assert (item["state"], item["reason"], item["message"], item["not_before"]) == ("waiting", "not_found", None, 0) and not list(root.rglob("*.flac"))


@pytest.mark.parametrize("message, after", [("No responde: MusicBrainz, Antiguo", ("service_down", "No responde: MusicBrainz", 9e9)), ("No responde: Antiguo", ("not_found", None, 0)),
                                            ("No responde: MusicBrainz", ("service_down", "No responde: MusicBrainz", 9e9))])
def test_who_does_not_answer_is_said_without_it(bench, message, after):
    ident = left(bench)
    bench.store.update(ident, reason="service_down", message=message, not_before=9e9, decision={}, data={**bench.get(ident)["data"], "candidates": []})
    bench.store.drop_retired()
    item = bench.get(ident)
    assert (item["reason"], item["message"], item["not_before"]) == after


@pytest.mark.parametrize("before, after", [("chosen_release", "not_found"), ("low_similarity", "not_found"), ("duplicate", "duplicate"), ("undone", "undone")])
def test_the_reason_is_true_without_what_it_found(bench, before, after):
    ident = left(bench)
    bench.store.update(ident, reason=before)
    bench.store.drop_retired()
    assert bench.get(ident)["reason"] == after


def test_a_search_made_by_itself_goes_back_to_what_there_was(bench):
    ident = left(bench)
    was = {"reason": "undone", "message": None, "updated": 1000.0, "decision": {}}
    bench.store.update(ident, state="queued", reason=None, updated=5000.0, decision={"action": "refresh", "before": was})
    bench.store.drop_retired()
    item = bench.get(ident)
    assert (item["state"], item["reason"], item["updated"], item["decision"]) == ("waiting", "undone", 1000.0, {})


def test_joining_and_undoing_go_on(bench):
    for n, (state, decision) in enumerate((("joining", {"action": "join", "into": "x"}), ("undoing", {"user": "u1"}), ("discarding", {"action": "discard"})), 1):
        ident = left(bench, n)
        bench.store.update(ident, state=state, reason=None, decision=decision)
        bench.store.drop_retired()
        item = bench.get(ident)
        assert (item["state"], item["decision"], item["data"]["candidates"]) == (state, decision, [])
