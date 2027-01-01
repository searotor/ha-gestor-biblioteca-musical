"""Music Assistant is told what changes. If it fails, nothing is lost: it is tried again."""

import asyncio

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

import samples
from mlm import index, songs
from mlm.music_assistant import Failed, MusicAssistant


class Fake:
    """Answers as Music Assistant 2.11.3 did."""

    def __init__(self):
        self.asked, self.admin, self.status = [], True, 200

    async def answer(self, request):
        body = await request.json()
        command, args = body["command"], body["args"]
        self.asked.append((command, args))
        if self.status != 200 or request.headers["Authorization"] != "Bearer clave":
            return web.json_response({"error": "x"}, status=self.status if self.status != 200 else 401)
        if command == "music/sync" and not self.admin:
            return web.json_response({"message_id": "1", "error_code": 22, "details": "You do not have permission"})
        return web.json_response({
            "config/providers": [{"domain": "spotify", "instance_id": "s"}, {"domain": "filesystem_smb", "instance_id": "f1"}],
            "music/sync": [{"id": "t1"}], "tasks/get": {"id": "t1", "status": "success"},
            "music/albums/library_items": [{"name": "Disco 1", "uri": "library://album/7", "artists": [{"name": "GRUPO 1"}]},
                                           {"name": "Disco 1", "uri": "library://album/8", "artists": [{"name": "Otro"}]}],
            "music/artists/library_items": [{"name": "Grupo 1", "uri": "library://artist/3"}],
        }.get(command))

    def commands(self):
        return [c for c, _ in self.asked]


@pytest.fixture
async def fake():
    return Fake()


@pytest.fixture
async def ma(bench, fake):
    app = web.Application()
    app.add_routes([web.post("/api", fake.answer)])
    async with TestServer(app) as server, ClientSession() as session:
        one = MusicAssistant(bench.store, str(server.make_url("/")), "clave")
        one.session = session
        await one.step()  # the first time it only takes note of where it is
        yield one


async def test_an_import_asks_for_a_sync_of_the_folders_only(ma, bench, fake):
    assert not await ma.step() and fake.asked == []
    bench.import_as_is(samples.simple_album(1))
    assert await ma.step()
    assert ("music/sync", {"providers": ["f1"]}) in fake.asked and "metadata/update_metadata" not in fake.commands()
    fake.asked.clear()
    assert not await ma.step() and fake.asked == []


def edit(bench, **request):
    [album] = index.albums(bench.data_dir)
    paths = [s["path"] for s in index.album(bench.data_dir, album["id"])["songs"]]
    ident = bench.store.new_id()
    if "cover" in request:
        folder = bench.store.edit_folder(ident)
        folder.mkdir(parents=True)
        for name in ("image.jpg", "small.jpg"):
            (folder / name).write_bytes(samples.image("red"))
        request["cover"] = {"image": True, "embed": False, "folders": {album["path"]: songs.folder_version(
            songs.pictures(bench.library, album["path"], songs.COVER_NAMES))}}
    bench.store.create_edit(ident, "u1", "P", "x", {
        "songs": [{"path": p, "version": songs.read(bench.library, p)["version"]} for p in paths], **request})
    bench.run()
    assert bench.store.get_edit(ident)["state"] == "done"
    return ident


async def test_a_new_cover_also_refreshes_the_album(ma, bench, fake):
    bench.import_as_is(samples.simple_album(1))
    await ma.step()
    fake.asked.clear()
    ident = edit(bench, cover=True)
    await ma.step()
    assert fake.asked[-1] == ("metadata/update_metadata", {"item": "library://album/7", "force_refresh": True})
    assert "library://album/8" not in str(fake.asked)  # the same title by somebody else
    fake.asked.clear()
    bench.store.request_edit_undo(ident, "u1", "P")
    bench.run()
    await ma.step()
    assert "metadata/update_metadata" in fake.commands()


@pytest.mark.parametrize("problem,text", [("down", "ha dado una respuesta inesperada"), ("rights", "administrador"), ("key", "no acepta la clave")])
async def test_what_could_not_be_told_is_told_later(ma, bench, fake, problem, text):
    bench.import_as_is(samples.simple_album(1))
    if problem == "down":
        fake.status = 500
    elif problem == "rights":
        fake.admin = False
    else:
        ma.token = "otra"
    for _ in range(2):
        with pytest.raises(Failed, match=text):
            await ma.step()
    fake.status, fake.admin, ma.token = 200, True, "clave"
    fake.asked.clear()
    assert await ma.step() and "music/sync" in fake.commands()


async def test_nobody_there(bench):
    async with ClientSession() as session:
        one = MusicAssistant(bench.store, "http://127.0.0.1:9", "clave")
        one.session = session
        with pytest.raises(Failed, match="no responde"):
            await one.ask("music/sync")


def test_the_key_is_not_printed(bench):
    assert "secreta" not in repr(bench.settings.replace(ma_token="secreta"))


# --- Playlists

class WithLists(Fake):
    """The playlists as Music Assistant 2.11.3 keeps them: each entry has the path of the song, and what is not there cannot be added."""

    def __init__(self, root, lists):
        super().__init__()
        self.root, self.lists, self.prefix = root, lists, ""

    async def answer(self, request):
        body = await request.json()
        command, args = body["command"], body["args"]
        what = command.removeprefix("music/playlists/")
        if what == command:
            return await super().answer(request)
        self.asked.append((command, args))
        if what == "library_items":
            return web.json_response([{"item_id": k, "is_editable": k != "fija", "provider_mappings": [{"provider_domain": "builtin"}]} for k in self.lists])
        entries = self.lists[args.get("item_id") or args["db_playlist_id"]]
        if what == "playlist_tracks":
            return web.json_response([{"item_id": p, "provider": s, "position": n} for n, (s, p) in enumerate(entries, 1)])
        if what == "add_playlist_tracks":
            for uri in args["uris"]:
                source, path = uri.split("://track/")
                if (self.root / path.removeprefix(self.prefix)).is_file() and (source, path) not in entries:
                    entries.append((source, path))
            return web.json_response({"id": "t1", "status": "running"})
        if what == "move_playlist_track":
            entries.insert(args["to_position"] - 1, entries.pop(args["from_position"] - 1))
            return web.json_response(None)
        for n in sorted(args["positions_to_remove"], reverse=True):
            del entries[n - 1]
        return web.json_response({"id": "t1", "status": "running"})


def folder_move(bench, path, to):
    from mlm import folders
    ident = bench.store.new_id()
    bench.store.create_edit(ident, "u1", "P", path, {"kind": "folder", "action": "move", "path": path, "to": to, "version": folders.look(bench.library, bench.data_dir, "move", path, to)["version"]})
    bench.run()
    assert bench.store.get_edit(ident)["state"] == "done"
    return ident


@pytest.mark.parametrize("prefix", ["", "nas/musica/"])
async def test_playlists_follow_what_is_moved(bench, root, prefix):
    bench.import_as_is(samples.simple_album(1)), bench.import_as_is(samples.simple_album(2))
    a, b = (("f1", f"{prefix}Grupo 1/Disco 1/0{n} Tema {n}.flac") for n in (1, 2))
    c, other = ("f1", f"{prefix}Grupo 2/Disco 2/01 Tema 1.flac"), ("s", "Grupo 1/Disco 1/01 Tema 1.flac")
    fake = WithLists(root, {"mia": [c, b, other, a], "fija": [a], "sin": [c]})
    fake.prefix = prefix
    before = {k: list(v) for k, v in fake.lists.items()}
    app = web.Application()
    app.add_routes([web.post("/api", fake.answer)])
    async with TestServer(app) as server, ClientSession() as session:
        one = MusicAssistant(bench.store, str(server.make_url("/")), "clave")
        one.session = session
        await one.step()
        ident = folder_move(bench, "Grupo 1/Disco 1", "Grupo 1/Otro nombre")
        folder_move(bench, "Grupo 1", "Grupo Uno")
        assert await one.step()
        there = lambda e: (e[0], e[1].replace("Grupo 1/Disco 1", "Grupo Uno/Otro nombre"))  # noqa: E731
        assert fake.lists == {"mia": [c, there(b), other, there(a)], "fija": [a], "sin": [c]}
        assert bench.store.meta("ma_lists")["plans"] == {}
        for last in (bench.store.history()[0]["ref"].rpartition("/")[2], ident):
            assert bench.store.request_edit_undo(last, "u1", "P")
            bench.run()
        assert await one.step() and fake.lists == before


async def test_a_playlist_never_loses_a_song(bench, root):
    """If the new one is not there, the old entry stays. If it was cut half way, it goes on."""
    bench.import_as_is(samples.simple_album(1))
    old = [("f1", f"Grupo 1/Disco 1/0{n} Tema {n}.flac") for n in (1, 2)]
    new = [(s, p.replace("Disco 1", "Otro")) for s, p in old]
    fake = WithLists(root, {"mia": [*old, new[1]]})  # it was added, and then everything stopped
    app = web.Application()
    app.add_routes([web.post("/api", fake.answer)])
    async with TestServer(app) as server, ClientSession() as session:
        one = MusicAssistant(bench.store, str(server.make_url("/")), "clave")
        one.session = session
        await one.step()
        folder_move(bench, "Grupo 1/Disco 1", "Grupo 1/Otro")
        (root / "Grupo 1/Otro/01 Tema 1.flac").unlink()
        assert await one.step()
        assert fake.lists["mia"] == [old[0], new[1]]
        (root / "Grupo 1/Otro/01 Tema 1.flac").write_bytes(b"x")  # it appears later: it is tried again, without a new change
        soon(bench)
        assert await one.step() and fake.lists["mia"] == new and not await one.step()


def soon(bench):
    state = bench.store.meta("ma_lists")
    for p in state["plans"].values():
        p["next"] = 0
    bench.store.set_meta("ma_lists", state)


@pytest.fixture
async def lists(bench, root):
    """Two albums with songs of the same name, and a playlist that a test can fill."""
    for n in (1, 2):
        bench.import_as_is(samples.simple_album(n))
    fake = WithLists(root, {})
    app = web.Application()
    app.add_routes([web.post("/api", fake.answer)])
    async with TestServer(app) as server, ClientSession() as session:
        one = MusicAssistant(bench.store, str(server.make_url("/")), "clave")
        one.session = session
        await one.step()
        yield one, fake


A, B, C, Z = "Grupo 1/Disco 1/01 Tema 1.flac", "Grupo 2/Disco 2/01 Tema 1.flac", "Grupo 1/Viejo/01 Tema 1.flac", "Grupo 2/Disco 2/02 Tema 2.flac"


@pytest.mark.parametrize("first,then", [([A, B], [C, A]), ([B, A], [A, C]), ([B, "z", A], [A, "z", C]), ([A, "z", A], [C, "z"])])
async def test_a_folder_that_takes_the_name_of_another(lists, bench, first, then):
    one, fake = lists
    fake.lists["mia"] = [("f1", p) for p in first]
    folder_move(bench, "Grupo 1/Disco 1", "Grupo 1/Viejo")
    folder_move(bench, "Grupo 2/Disco 2", "Grupo 1/Disco 1")
    await one.step()
    assert [p for _, p in fake.lists["mia"]] == then


async def test_two_folders_that_exchange_their_names(lists, bench):
    one, fake = lists
    fake.lists["mia"] = [("f1", A), ("f1", "z"), ("f1", B)]
    for a, b in (("Grupo 1/Disco 1", "Grupo 1/T"), ("Grupo 2/Disco 2", "Grupo 1/Disco 1"), ("Grupo 1/T", "Grupo 2/Disco 2")):
        folder_move(bench, a, b)
    await one.step()
    assert [p for _, p in fake.lists["mia"]] == [B, "z", A]


async def test_one_playlist_that_fails_does_not_stop_the_rest_nor_repeats_them(lists, bench, monkeypatch):
    one, fake = lists
    fake.lists |= {"mala": [("f1", A)], "mia": [("f1", B), ("f1", A)]}
    ask = one.ask

    async def broken(command, timeout=120, **args):
        if command.endswith("add_playlist_tracks") and args["db_playlist_id"] == "mala":
            raise Failed("no")
        return await ask(command, timeout, **args)
    monkeypatch.setattr(one, "ask", broken)
    folder_move(bench, "Grupo 1/Disco 1", "Grupo 1/Viejo")
    folder_move(bench, "Grupo 2/Disco 2", "Grupo 1/Disco 1")
    assert await one.step()
    good = [("f1", A), ("f1", C)]
    assert fake.lists == {"mala": [("f1", A)], "mia": good} and not await one.step()
    for _ in range(10):
        soon(bench)
        await one.step()
    assert fake.lists == {"mala": [("f1", A)], "mia": good} and bench.store.meta("ma_lists")["plans"] == {}
    assert [h["title"] for h in bench.store.history() if h["action"] == "playlists_left"] == ["1 canción"]


async def test_moved_again_while_music_assistant_reads(lists, bench, monkeypatch):
    one, fake = lists
    fake.lists["mia"] = [("f1", B), ("f1", A)]
    folder_move(bench, "Grupo 1/Disco 1", "Grupo 1/Viejo")
    wait = one._wait

    async def meanwhile(tasks):
        await wait(tasks)
        monkeypatch.setattr(one, "_wait", wait)
        folder_move(bench, "Grupo 1/Viejo", "Grupo 1/Nuevo")
    monkeypatch.setattr(one, "_wait", meanwhile)
    await one.step()
    await one.step()
    assert [p for _, p in fake.lists["mia"]] == [B, "Grupo 1/Nuevo/01 Tema 1.flac"]


async def test_a_person_changes_the_playlist_at_that_moment(lists, bench, monkeypatch):
    one, fake = lists
    fake.lists["mia"] = [("f1", Z), ("f1", B), ("f1", A)]
    ask = one.ask

    async def pushed(command, timeout=120, **args):
        if command.endswith("remove_playlist_tracks"):
            monkeypatch.setattr(one, "ask", ask)
            fake.lists["mia"].insert(0, ("s", "nueva"))
        return await ask(command, timeout, **args)
    monkeypatch.setattr(one, "ask", pushed)
    folder_move(bench, "Grupo 1/Disco 1", "Grupo 1/Viejo")
    await one.step()
    assert sorted(p for _, p in fake.lists["mia"]) == sorted([Z, B, C, "nueva"])


async def test_only_the_folder_that_was_moved(lists, bench, root):
    """Another one with the same name deeper is another one, and so is the same path in other music."""
    from mlm.playlists import prefix_of
    one, fake = lists
    assert prefix_of(["nas/Grupo 1/D/a", "nas/x"], {"Grupo 1/D/a"}, []) == "nas/" and prefix_of(["x/y"], {"a"}, []) is None
    fake.lists["mia"] = [("f1", B), ("f1", "Otro/Grupo 1/Disco 1/01 Tema 1.flac"), ("s", A)]
    before = list(fake.lists["mia"])
    folder_move(bench, "Grupo 1", "Grupo Uno")
    await one.step()
    assert fake.lists["mia"] == before


async def test_conversions_and_genres_are_told_too(ma, bench, fake):
    for action in ("converted", "conversion_undone", "genre_changed", "genre_undone", "video_renamed"):
        fake.asked.clear()
        bench.store.log("u1", "P", action, "x", ref="conversion/" + "0" * 32)
        assert await ma.step() and "music/sync" in fake.commands(), action


async def test_a_playlist_that_cannot_be_read_does_not_stop_the_rest(lists, bench, monkeypatch):
    one, fake = lists
    fake.lists |= {"mala": [("f1", A)], "mia": [("f1", A)]}
    ask, bad = one.ask, [True]

    async def broken(command, timeout=120, **args):
        if command.endswith("playlist_tracks") and args.get("item_id") == "mala" and bad:
            raise Failed("no")
        return await ask(command, timeout, **args)
    monkeypatch.setattr(one, "ask", broken)
    folder_move(bench, "Grupo 1/Disco 1", "Grupo 1/Viejo")
    assert await one.step() and fake.lists["mia"] == [("f1", C)] and bench.store.meta("ma_seen") == bench.store.last_history()
    new = "Grupo 1/Nuevo/01 Tema 1.flac"
    folder_move(bench, "Grupo 1/Viejo", "Grupo 1/Nuevo")  # and again before it can be read
    await one.step()
    bad.clear()
    soon(bench)
    assert await one.step() and fake.lists == {"mala": [("f1", new)], "mia": [("f1", new)]} and bench.store.meta("ma_lists")["plans"] == {}


async def test_one_that_can_never_be_read_is_told(lists, bench, monkeypatch):
    one, fake = lists
    fake.lists["mala"] = [("f1", A)]
    ask = one.ask

    async def broken(command, timeout=120, **args):
        if command.endswith("playlist_tracks"):
            raise Failed("no")
        return await ask(command, timeout, **args)
    monkeypatch.setattr(one, "ask", broken)
    folder_move(bench, "Grupo 1/Disco 1", "Grupo 1/Viejo")
    for _ in range(10):
        await one.step()
        soon(bench)
    assert bench.store.meta("ma_lists")["plans"] == {} and bench.store.history()[0]["title"] == "1 lista que no se puede leer"


async def test_while_music_assistant_is_down_nothing_is_given_up(lists, bench, monkeypatch):
    one, fake = lists
    fake.lists["mia"] = [("f1", A)]
    ask, down = one.ask, []

    async def broken(command, timeout=120, **args):
        if command.endswith("add_playlist_tracks"):
            down.append(1)
        if down:
            raise Failed("Music Assistant no responde")
        return await ask(command, timeout, **args)
    monkeypatch.setattr(one, "ask", broken)
    folder_move(bench, "Grupo 1/Disco 1", "Grupo 1/Viejo")
    for _ in range(12):
        with pytest.raises(Failed):
            await one.step()
        soon(bench)
    monkeypatch.setattr(one, "ask", ask)
    assert await one.step() and fake.lists["mia"] == [("f1", C)]


async def test_moved_again_while_the_playlists_are_read(lists, bench, monkeypatch):
    one, fake = lists
    fake.lists["mia"] = [("f1", A)]
    ask, moved = one.ask, []

    async def slow(command, timeout=120, **args):
        got = await ask(command, timeout, **args)
        if command.endswith("playlist_tracks") and not moved:
            moved.append(folder_move(bench, "Grupo 1/Viejo", "Grupo 1/Nuevo"))
        return got
    monkeypatch.setattr(one, "ask", slow)
    folder_move(bench, "Grupo 1/Disco 1", "Grupo 1/Viejo")
    await one.step()
    await one.step()
    assert fake.lists["mia"] == [("f1", "Grupo 1/Nuevo/01 Tema 1.flac")]


NEW = "Grupo 1/Nuevo/01 Tema 1.flac"


async def test_moved_again_while_the_one_that_was_left_is_read(lists, bench, monkeypatch):
    from mlm import index
    one, fake = lists
    fake.lists |= {"mala": [("f1", A)], "mia": [("f1", A)]}
    ask, bad, once, known = one.ask, [True], [], index.known_paths

    async def broken(command, timeout=120, **args):
        if command.endswith("playlist_tracks") and args.get("item_id") == "mala" and bad:
            raise Failed("no")
        return await ask(command, timeout, **args)

    def slow(folder):
        if not once:
            once.append(folder_move(bench, "Grupo 1/Viejo", "Grupo 1/Nuevo"))
        return known(folder)
    monkeypatch.setattr(one, "ask", broken)
    folder_move(bench, "Grupo 1/Disco 1", "Grupo 1/Viejo")
    await one.step()
    bad.clear()
    monkeypatch.setattr(index, "known_paths", slow)
    for _ in range(4):
        soon(bench)
        await one.step()
    assert fake.lists == {"mala": [("f1", NEW)], "mia": [("f1", NEW)]}


@pytest.mark.parametrize("alone", [True, False])
async def test_what_was_planned_and_not_done_moves_again(lists, bench, monkeypatch, alone):
    one, fake = lists
    fake.lists |= {"mala": [("f1", A)]} | ({} if alone else {"mia": [("f1", A)]})
    ask, fails = one.ask, ["add_playlist_tracks"]

    async def broken(command, timeout=120, **args):
        if fails and "mala" in args.values() and command.endswith(fails[0]):
            raise Failed("no")
        return await ask(command, timeout, **args)
    monkeypatch.setattr(one, "ask", broken)
    folder_move(bench, "Grupo 1/Disco 1", "Grupo 1/Viejo")
    await one.step()
    fails[0] = "/playlist_tracks"
    folder_move(bench, "Grupo 1/Viejo", "Grupo 1/Nuevo")
    await one.step()
    fails.clear()
    for _ in range(3):
        soon(bench)
        await one.step()
    assert set(map(tuple, fake.lists.values())) == {(("f1", NEW),)}


@pytest.mark.parametrize("times", [2, 9])
async def test_while_music_assistant_starts_it_gives_numbers(lists, bench, monkeypatch, times):
    from mlm import playlists
    monkeypatch.setattr(playlists, "STARTING", (0, 3))
    one, fake = lists
    fake.lists["mia"] = [("f1", A)]
    ask, left = one.ask, [times]

    async def starting(command, timeout=120, **args):
        got = await ask(command, timeout, **args)
        if command.endswith("playlist_tracks") and "item_id" in args and left[0]:
            left[0] -= 1
            return [{"item_id": "7", "provider": "library"} for _ in got]
        return got
    monkeypatch.setattr(one, "ask", starting)
    folder_move(bench, "Grupo 1/Disco 1", "Grupo 1/Viejo")
    for _ in range(4):
        await one.step()
        soon(bench)
    assert fake.lists["mia"] == [("f1", C)] and bench.store.meta("ma_lists")["plans"] == {}


# --- How it shares out the genres

class WithGenres(Fake):
    """With the folder of 2.11.3, its own genres in the language that is asked, and those that songs have brought."""

    def __init__(self):
        super().__init__()
        self.passes, self.kind, self.old = False, "music", False
        self.names = {"12": "Clásica", "19": "Música electrónica", "47": "Rock", "35": "Musical", "100": "Clásica", "101": "Electrónica", "102": "L"}
        self.used = ["47", "100", "101", "102", "35"]

    async def answer(self, request):
        body = await request.json()
        command, args = body["command"], body["args"]
        if command == "config/providers":
            self.asked.append((command, args))
            return web.json_response([{"domain": "spotify", "instance_id": "s"}, {"domain": "filesystem_local", "instance_id": "f1", "name": None, "default_name": "Música de casa", "enabled": True},
                                      {"domain": "filesystem_local", "instance_id": "f2", "enabled": False}])
        if command == "config/providers/get_value":
            assert args["instance_id"] == "f1"
            if self.old:
                return web.json_response({"error_code": 999, "details": "Internal server error"})
            return web.json_response({"propagate_track_genres": self.passes, "content_type": self.kind}[args["key"]])
        if command == "music/genres/library_items":
            assert request.headers["Accept-Language"] == "es" and args["content_type"] == "music"
            return web.json_response([{"item_id": i, "name": n} for i, n in self.names.items() if not args["hide_empty"] or i in self.used])
        self.asked.append((command, args))
        return web.json_response(None)


@pytest.fixture
async def shares(bench):
    fake, app = WithGenres(), web.Application()
    app.add_routes([web.post("/api", fake.answer)])
    async with TestServer(app) as server, ClientSession() as session:
        one = MusicAssistant(bench.store, str(server.make_url("/")), "clave")
        one.session, one.fake = session, fake
        yield one


async def test_genres_that_stay_in_the_songs_or_are_twice(shares, bench):
    await shares.look_at_genres()
    assert bench.store.meta("ma_genres") == {"off": ["Música de casa"], "twins": [["Clásica", "Clásica"], ["Electrónica", "Música electrónica"]]}
    assert {c for c, _ in shares.fake.asked} == {"config/providers"}  # it only looks
    # Once a person has put it right there, there is nothing to say.
    shares.fake.passes = True
    del shares.fake.names["100"], shares.fake.names["101"]
    await shares.look_at_genres()
    assert bench.store.meta("ma_genres") == {"off": [], "twins": []}


async def test_genres_that_nobody_has_do_not_matter(shares):
    shares.fake.used = ["47"]
    assert (await shares.genres())["twins"] == []


async def test_what_is_not_known_about_the_genres_is_not_said(shares, bench):
    shares.fake.kind = "audiobooks"
    assert (await shares.genres())["off"] == []
    shares.fake.old = True
    assert (await shares.genres())["off"] == []
    shares.fake.names = {"1": None}
    await shares.look_at_genres()
    assert bench.store.meta("ma_genres") == {"off": [], "twins": []}


async def test_if_it_does_not_answer_the_genres_stay_as_they_were(bench):
    bench.store.set_meta("ma_genres", before := {"off": ["x"], "twins": []})
    async with ClientSession() as session:
        one = MusicAssistant(bench.store, "http://127.0.0.1:9", "clave")
        one.session = session
        await one.look_at_genres()
    assert bench.store.meta("ma_genres") == before


async def test_it_looks_by_itself_while_it_runs(shares, bench):
    task = asyncio.create_task(shares.run())
    try:
        for _ in range(100):
            if bench.store.meta("ma_genres"):
                break
            await asyncio.sleep(0.05)
        assert bench.store.meta("ma_genres")["off"] == ["Música de casa"]
    finally:
        task.cancel()
