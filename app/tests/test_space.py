"""What the application takes on the disk of Home Assistant, and the albums that nobody remembers."""

import os
import shutil
import time
from collections import namedtuple

import samples
from mlm import space, web
from test_web import USER, ask, client  # noqa: F401

Disk = namedtuple("Disk", "total used free")


def old(bench, ident, days):
    with bench.store.change() as db:
        db.execute("UPDATE imports SET updated=? WHERE id=?", [time.time() - days * 86400, ident])


def test_each_file_counts_once(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x").write_bytes(b"1" * 100)
    os.link(tmp_path / "a" / "x", tmp_path / "y")
    (tmp_path / "z").symlink_to(tmp_path / "a")
    assert 100 <= space.taken(tmp_path) < 200 and space.taken(tmp_path / "nada") == 0


async def test_what_it_takes_and_whose_it_is(client, bench):  # noqa: F811
    ident = bench.upload_album(samples.simple_album(1))
    bench.run()
    (bench.data_dir / "edits").mkdir(exist_ok=True)
    (bench.data_dir / "edits" / "x").write_bytes(b"1" * 5000)
    code, got = await ask(client, "GET", "/api/space")
    assert code == 200 and got["parts"]["undo"] == 5000 and got["parts"]["index"] > 0
    assert got["parts"]["waiting"] == got["people"][0]["size"] == space.taken(bench.store.staging(ident)) > 0 and got["people"][0]["count"] == 1
    assert sum(got["parts"].values()) == got["total"] and got["free"] <= got["disk"]
    bench.decide(ident, action="discard")
    bench.run()
    assert (await ask(client, "GET", "/api/space"))[1]["people"] == []


async def test_only_who_manages(client, bench):  # noqa: F811
    bench.store.person("u-normal", "x")
    before = None
    for level, code in (("viewer", 403), ("user", 403), ("manager", 200)):
        bench.store.set_level("u-normal", level, before, "a", "A")
        before = level
        assert (await ask(client, "GET", "/api/space", USER))[0] == code


async def test_people_are_told_when_little_is_left(client, bench, monkeypatch):  # noqa: F811
    left = {"free": 10 * space.GIB}
    monkeypatch.setattr(shutil, "disk_usage", lambda p: Disk(100 * space.GIB, 0, left["free"]))
    status = (await ask(client, "GET", "/api/status"))[1]
    assert not status["low"] and status["fits"] == status["limits"]["upload"]
    left["free"] = client.app[web.SETTINGS].reserved_space + 3000
    status = (await ask(client, "GET", "/api/status"))[1]
    assert status["low"] and status["fits"] == 1000
    left["free"] = 0
    assert (await ask(client, "GET", "/api/status"))[1]["fits"] == 0
    assert not (await ask(client, "GET", "/api/status", USER))[1]["low"]


async def test_the_albums_that_nobody_remembers(client, bench):  # noqa: F811
    one, two = bench.upload_album(samples.simple_album(1)), bench.upload_album(samples.simple_album(2))
    bench.run()
    assert (await ask(client, "GET", "/api/status"))[1]["forgotten"] == {"count": 0, "size": 0}
    old(bench, one, 6.9), old(bench, two, 7.1)
    got = (await ask(client, "GET", "/api/status"))[1]["forgotten"]
    assert got["count"] == 1 and got["size"] == bench.get(two)["data"]["size"]
    assert (await ask(client, "GET", "/api/status", USER))[1]["forgotten"]["count"] == 0  # they are of another person
    assert bench.store.forgotten(bench.get(two)["user"])["count"] == 1
    for _ in range(3):
        bench.worker.next_expiry = bench.worker.next_drop = 0
        bench.run()
    assert bench.get(two)["state"] == "waiting" and list(bench.store.staging(two).rglob("*.flac"))  # nothing is deleted alone


def test_people_are_told_at_once_that_the_library_is_gone(bench, root, monkeypatch):
    from mlm import worker
    bench.run()
    monkeypatch.setattr(worker.time, "sleep", lambda s, n=[0]: n.append(1) or len(n) > 2 and (_ for _ in ()).throw(SystemExit))
    os.rename(root, f"{root}-lejos")
    try:
        bench.worker._watch()  # what goes on while the other thread waits for a service
    except SystemExit:
        pass
    finally:
        os.rename(f"{root}-lejos", root)
    assert bench.store.meta("library")["ok"] is False


async def test_the_albums_of_a_zip_do_not_count_twice(client, bench):  # noqa: F811
    files = {f"{n}/{k}": v for n in (1, 2, 3) for k, v in samples.album_files(samples.simple_album(n), bench.tones).items()}
    bench.upload(files)
    bench.run()
    got = (await ask(client, "GET", "/api/space"))[1]
    assert got["people"][0]["count"] == 3 and got["parts"]["waiting"] == space.taken(bench.data_dir / "staging") or got["parts"]["waiting"] < got["total"]
    assert sum(got["parts"].values()) == got["total"]
