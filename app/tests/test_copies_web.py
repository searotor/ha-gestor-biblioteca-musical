"""The copies, asked through the web part."""

import io
import shutil
import zipfile

import pytest
from aiohttp.test_utils import TestClient, TestServer

from conftest import names
from mlm.settings import Settings
from mlm.web import create_app
from test_copies import VaultBench, contents, edit, full, library, vault  # noqa: F401
from test_web import ADMIN, ask


@pytest.fixture
def bench(root, data_dir, tones, vault):  # noqa: F811
    return VaultBench(root, data_dir, tones, vault)


@pytest.fixture
async def client(bench):
    settings = Settings(library_path=bench.root, max_upload=1024 ** 2, reserved_space=0, backup_path=bench.vault)
    app = create_app(bench.data_dir, settings, library=bench.library, trusted_proxy="127.0.0.1")
    async with TestClient(TestServer(app)) as c:
        yield c


async def chosen(client, bench, ident, scope="", **kw):
    """From an opened copy to what was found."""
    bench.run()
    assert (await ask(client, "POST", f"/api/restores/{ident}/compare", json={"scope": scope, **kw}))[0] == 200
    bench.run()
    return (await ask(client, "GET", f"/api/restores/{ident}", ADMIN))[1]


async def test_full_copy_and_back(client, bench, root, full):  # noqa: F811
    size = (await ask(client, "GET", "/api/copies/size", ADMIN))[1]
    assert size["files"] == len(full) and size["pending"] == size["size"] > 0
    assert (await ask(client, "POST", "/api/copies", json={"type": "full"}))[0] == 200
    assert (await ask(client, "POST", "/api/copies", json={"type": "full"}))[0] == 409
    bench.run()
    seen = (await ask(client, "GET", "/api/copies", ADMIN))[1]
    [version] = seen["vault"]["versions"]
    assert seen["copies"][0]["state"] == "done" and seen["vault"]["free"] > 0
    assert (await ask(client, "GET", "/api/copies/size", ADMIN))[1]["pending"] == 0
    shutil.rmtree(root / "Grupo")
    _, made = await ask(client, "POST", "/api/restores", json={"vault": version})
    bench.run()
    tree = (await ask(client, "GET", f"/api/restores/{made['id']}/contents", ADMIN))[1]
    assert {"path": "Grupo/Uno", "files": 5} in tree
    got = await chosen(client, bench, made["id"], "Grupo/Uno")
    assert got["found"]["add"]["files"] == 5
    start = f"/api/restores/{made['id']}/start"
    assert (await ask(client, "POST", start, json={"changes": False, "total": 4}))[0] == 409  # not what was on the screen
    assert (await ask(client, "POST", start, json={"changes": False, "total": 5}))[0] == 200
    bench.run()
    assert len([n for n in library(root) if n.startswith("Grupo/")]) == 5
    [last, *_] = (await ask(client, "GET", "/api/history", ADMIN))[1]
    assert (last["action"], last["user_name"], last["ref"]) == ("restored", "Ada", f"restauracion/{made['id']}")
    [part] = (await ask(client, "GET", f"/api/restores/{made['id']}", ADMIN))[1]["parts"]
    assert (await ask(client, "POST", f"/api/edits/{part['id']}/undo", json={}))[0] == 409
    assert (await ask(client, "POST", f"/api/restores/{made['id']}/undo", json={}))[0] == 200
    bench.run()
    assert not (root / "Grupo").exists()


async def test_damaged_files_need_saying_yes(client, bench, root, vault, full):  # noqa: F811
    bench.copy()
    (vault / "musica/Grupo/Uno/notas.txt").unlink()
    shutil.rmtree(root / "Grupo/Uno")
    [version] = (await ask(client, "GET", "/api/copies", ADMIN))[1]["vault"]["versions"]
    _, made = await ask(client, "POST", "/api/restores", json={"vault": version})
    await chosen(client, bench, made["id"])
    start = f"/api/restores/{made['id']}/start"
    assert (await ask(client, "POST", start, json={"changes": False, "total": 4}))[0] == 409
    assert not (root / "Grupo/Uno").exists()
    assert (await ask(client, "POST", start, json={"changes": False, "total": 4, "damaged": True}))[0] == 200
    bench.run()
    assert len(names(root / "Grupo/Uno")) == 4


async def download(client, path=""):
    size = (await ask(client, "GET", f"/api/copies/size?path={path}", ADMIN))[1]
    out = []
    for n in range(len(size["parts"])):
        r = await client.get(f"/api/copies/download?path={path}&part={n + 1}&version={size['version']}", headers=ADMIN)
        assert r.status == 200
        out.append(await r.read())
    return size, out


async def test_download_an_album_and_upload_it_again(client, bench, root, full):  # noqa: F811
    _, [data] = await download(client, "Grupo/Uno")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None and len(z.namelist()) == 7
    shutil.rmtree(root / "Grupo/Uno")
    _, up = await ask(client, "POST", "/api/uploads")
    _, entry = await ask(client, "POST", f"/api/uploads/{up['id']}/files", json={"name": "copia.zip", "size": len(data)})
    assert (await ask(client, "POST", "/api/restores", json={"upload": up["id"]}))[0] == 409  # not yet
    await ask(client, "POST", f"/api/uploads/{up['id']}/files/{entry['file']}?offset=0", data=data)
    status, made = await ask(client, "POST", "/api/restores", json={"upload": up["id"]})
    assert status == 200
    got = await chosen(client, bench, made["id"])
    await ask(client, "POST", f"/api/restores/{made['id']}/start", json={"changes": False, "total": got["found"]["add"]["files"]})
    bench.run()
    assert library(root) == full


async def test_the_whole_library_in_parts(client, bench, root, full):  # noqa: F811
    for n in range(3):
        (root / f"Otra/Tres/CD1/{n}.txt").write_bytes(bytes([n]) * 700_000)
    size, parts = await download(client)
    assert len(parts) >= 3 and all(p["size"] <= 1024 ** 2 * .9 for p in size["parts"])
    found = [n for p in parts for n in zipfile.ZipFile(io.BytesIO(p)).namelist() if n.startswith("musica/")]
    assert sorted(found) == sorted(f"musica/{n}" for n in library(root))
    (root / "Otra/Tres/CD1/0.txt").write_text("x")
    r = await client.get(f"/api/copies/download?part=1&version={size['version']}", headers=ADMIN)
    assert r.status == 409


async def test_a_download_that_fails_does_not_look_finished(client, bench, root, full, monkeypatch):  # noqa: F811
    from mlm import copies
    size = (await ask(client, "GET", "/api/copies/size", ADMIN))[1]
    monkeypatch.setattr(copies, "changed_since", lambda *a: "x")
    with pytest.raises(Exception):  # noqa: B017  the connection is cut
        r = await client.get(f"/api/copies/download?part=1&version={size['version']}", headers=ADMIN)
        await r.read()


@pytest.mark.parametrize("path", ["..", "../x", "/etc", "_papelera", "_papelera/x", ".x", "Grupo/../..", "nada"])
async def test_nothing_outside_is_downloaded(client, bench, full, path):  # noqa: F811
    assert (await ask(client, "GET", f"/api/copies/size?path={path}", ADMIN))[0] == 404


async def test_light_file_can_be_resumed(client, bench, root, full):  # noqa: F811
    _, made = await ask(client, "POST", "/api/copies", json={"type": "light"})
    bench.run()
    url = f"/api/copies/{made['id']}/file"
    whole = await (await client.get(url, headers=ADMIN)).read()
    rest = await client.get(url, headers={**ADMIN, "Range": "bytes=100-"})
    assert rest.status == 206 and await rest.read() == whole[100:]
    edit(bench, "Grupo/Uno/01 Primera.flac", title="Mal")
    _, back = await ask(client, "POST", "/api/restores", json={"copy": made["id"]})
    got = await chosen(client, bench, back["id"], only=None)
    assert got["found"]["change"]["files"] == 1 and got["found"]["add"]["files"] == 0
    assert (await ask(client, "POST", f"/api/restores/{back['id']}/discard", json={}))[0] == 200
    assert (await ask(client, "POST", f"/api/restores/{back['id']}/start", json={"changes": True, "total": 1}))[0] == 409


async def test_wrong_requests(client, bench, full):  # noqa: F811
    for path, body in [("copies", {}), ("copies", {"type": "x"}), ("restores", {}), ("restores", {"vault": 1}), ("restores", {"vault": "a", "copy": "b"})]:
        assert (await ask(client, "POST", f"/api/{path}", json=body))[0] == 400, body
    for body in ({"vault": "../../x"}, {"copy": "../app.db"}, {"upload": "x"}):
        assert (await ask(client, "POST", "/api/restores", json=body))[0] == 404


async def test_a_failed_scheduled_copy_is_said(client, bench, root, vault, full):  # noqa: F811
    shutil.rmtree(vault)
    bench.copy()
    assert "copias" in (await ask(client, "GET", "/api/status", ADMIN))[1]["copy_failed"]
    assert "no se encuentra la carpeta" in (await ask(client, "GET", "/api/copies", ADMIN))[1]["vault"]["error"]
