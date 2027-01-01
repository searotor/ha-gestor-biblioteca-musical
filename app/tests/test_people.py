"""Rule 9: what each person can do is decided by the server, in every request, and nobody can give it to themselves."""

import json

import pytest

import samples
from test_web import ADMIN, FAKE, WRITE, WRITES, ask, client, upload  # noqa: F401
from conftest import tree_state


def who(name, groups="system-users"):
    return {"X-Remote-User-Id": f"u-{name}", "X-Remote-User-Name": name, "X-Remote-User-Groups": groups, "X-MLM-Request": "1"}


async def give(client, name, level, before=None, headers=WRITE):
    return (await ask(client, "POST", "/api/people", headers, json={"person": f"u-{name}", "level": level, "before": before}))[0]


@pytest.fixture
async def levels(client):  # noqa: F811
    for name in ("mira", "usa", "lleva"):
        await ask(client, "GET", "/api/status", who(name))
    assert await give(client, "usa", "user") == await give(client, "lleva", "manager") == 200
    return client


ONLY_ADMIN = ("/api/people", "/api/brakes", "/api/services", "/api/services/key", "/api/services/check", "/api/services/accept")
USER = [w for w in WRITES if "/genres/change" not in w and w not in ("/api/folders", "/api/trash/empty", *ONLY_ADMIN) and "/copies" not in w and "/restores" not in w and not any(x in w for x in ("/problems", "/repairs", "/replacements")) and not w.endswith("/retire")]
MANAGER_READS = ["/api/space", "/api/copies", "/api/copies/size", "/api/copies/download", f"/api/copies/{FAKE}/file", f"/api/restores/{FAKE}", f"/api/restores/{FAKE}/contents",
                 "/api/folders", "/api/folders/look?action=delete&path=x", "/api/trash", f"/api/repairs/{FAKE}", f"/api/repairs/{FAKE}/listen"]
USER_READS = ["/api/editable?songs=1", "/api/videos?album=1", "/api/covers?album=1", "/api/covers/picture?ref=x", "/api/lyrics?song=1", f"/api/lookups/{FAKE}",
              "/api/formats", "/api/problems", f"/api/genres/changes/{FAKE}", f"/api/conversions/{FAKE}"]
OPEN_READS = ["/api/status", "/api/facets", "/api/albums", "/api/artists", "/api/imports", "/api/history", "/api/queue", "/api/genres", "/api/listen?path=x", "/api/albums/1/share", "/api/songs/1/share"]


@pytest.mark.parametrize("name,writes,reads", [
    ("mira", [], OPEN_READS),
    ("usa", USER, OPEN_READS + USER_READS),
    ("lleva", [w for w in WRITES if w not in ONLY_ADMIN], OPEN_READS + USER_READS + MANAGER_READS),
])
async def test_each_level_can_do_what_the_table_says(levels, name, writes, reads):
    for path in WRITES:
        code = (await ask(levels, "POST", path, who(name), json={}))[0]
        assert (code == 403) == (path not in writes), path
    for path in OPEN_READS + USER_READS + MANAGER_READS + ["/api/people", "/api/services"]:
        code = (await ask(levels, "GET", path, who(name)))[0]
        assert (code == 403) == (path not in reads), path


async def test_whoever_comes_for_the_first_time_can_only_look(client):  # noqa: F811
    assert (await ask(client, "GET", "/api/status", who("nueva")))[1]["level"] == "viewer"
    assert (await ask(client, "POST", "/api/uploads", who("nueva")))[0] == 403
    _, status = await ask(client, "GET", "/api/status", ADMIN)
    assert (status["level"], status["newcomers"]) == ("admin", 1)
    assert [(p["name"], p["level"]) for p in (await ask(client, "GET", "/api/people", ADMIN))[1] if p["id"] == "u-nueva"] == [("nueva", None)]


@pytest.mark.parametrize("name", ["mira", "usa", "lleva"])
async def test_nobody_else_changes_permissions(levels, bench, name):
    before = bench.store.people()
    assert await give(levels, name, "manager", None, who(name)) == 403
    assert await give(levels, name, "manager", None, {**who(name), "X-Remote-User-Groups": "manager,admin"}) == 403
    assert [(p["id"], p["level"]) for p in bench.store.people()] == [(p["id"], p["level"]) for p in before]


async def test_what_home_assistant_says_is_not_kept(client, bench):  # noqa: F811
    boss = who("jefa", "system-admin")
    assert (await ask(client, "GET", "/api/people", boss))[0] == 200
    assert "admin" not in json.dumps([p["level"] for p in bench.store.people()])
    assert (await ask(client, "GET", "/api/people", who("jefa")))[0] == 403  # taken away there
    assert (await ask(client, "GET", "/api/status", who("jefa")))[1]["level"] == "viewer"


async def test_the_level_goes_with_the_identifier(levels):
    renamed = {**who("usa"), "X-Remote-User-Name": "Otro nombre"}
    assert (await ask(levels, "GET", "/api/status", renamed))[1]["level"] == "user"
    impostor = {**who("mala"), "X-Remote-User-Name": "lleva"}
    assert (await ask(levels, "GET", "/api/status", impostor))[1]["level"] == "viewer"


async def test_a_change_is_written_down_and_only_once(levels, bench):
    assert await give(levels, "usa", "viewer", "manager") == 409  # it was not that
    assert await give(levels, "usa", "admin", "user") == await give(levels, "usa", None, "user") == 400
    assert await give(levels, "nadie", "user") == 409
    assert await give(levels, "usa", "viewer", "user") == 200
    [last, *_] = bench.store.history()
    assert (last["action"], last["title"], last["user_name"], json.loads(last["detail"])) == ("level", "usa", "Ada", ["user", "viewer"])
    assert (await ask(levels, "POST", "/api/uploads", who("usa")))[0] == 403  # at once


async def test_a_user_cannot_replace_an_album(levels, bench, root):
    folder = samples.simple_album(1)
    bench.import_as_is(folder)
    bench.run()
    before = tree_state(root)
    ident, _ = await upload(levels, samples.album_files(folder, bench.tones), who("usa"))
    bench.run()
    body = {"action": "as_is", "version": bench.get(ident)["version"], "replace": bench.get(ident)["data"]["duplicates"][0]["path"]}
    assert (await ask(levels, "POST", f"/api/imports/{ident}/decide", who("usa"), json=body))[0] == 403
    bench.run()
    assert tree_state(root) == before
    assert (await ask(levels, "POST", f"/api/imports/{ident}/decide", who("lleva"), json=body))[0] == 200
    bench.run()
    item = bench.get(ident)
    assert item["state"] == "done"
    assert (await ask(levels, "POST", f"/api/imports/{ident}/undo", who("usa"), json={"version": item["version"]}))[0] == 403
    [trashed] = bench.store.trashed()
    assert (await ask(levels, "POST", f"/api/edits/{trashed['id']}/undo", who("usa"), json={}))[0] == 403


async def test_the_second_person_sees_that_it_is_in_use(levels):
    async def tell(name, **kw):
        return (await ask(levels, "POST", "/api/in-use", who(name), json={"what": "A/B", **kw}))[1]["others"]
    assert await tell("usa") == [] and await tell("lleva") == ["usa"] and await tell("usa") == ["lleva"]
    assert await tell("usa", what="A/C") == []
    await tell("usa", leave=True)
    assert await tell("lleva") == []


async def test_what_music_assistant_does_with_the_genres_is_for_who_can_act(levels):  # noqa: F811
    from mlm.web import STORE
    levels.app[STORE].set_meta("ma_genres", said := {"off": ["Casa"], "twins": []})
    for name, sees in (("mira", None), ("usa", None), ("lleva", said)):
        assert (await ask(levels, "GET", "/api/status", who(name)))[1]["ma_genres"] == sees
