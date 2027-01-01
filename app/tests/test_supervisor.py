"""Who administers is said by Home Assistant, and only a recent Supervisor makes sure that it is Home Assistant who says it."""

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from mlm import supervisor
from mlm.settings import Settings
from mlm.web import INGRESS_PROXY, SUPERVISOR, create_app
from test_web import ADMIN, WRITE, ask, client  # noqa: F401


@pytest.mark.parametrize("version,good", [
    ("2026.10.4", True), ("2026.12.5", True), ("2027.01.0", True), ("2026.11.0.dev0501", True),
    ("2026.10.3", False), ("2026.9.9", False), ("2025.12.9", False), ("", False), (None, False), (7, False), ("latest", False)])
async def test_only_a_recent_one_is_believed(client, version, good):  # noqa: F811
    there = client.server.app[SUPERVISOR]
    there.learn(version)
    _, status = await ask(client, "GET", "/api/status", ADMIN)
    assert (status["level"] == "admin") is good and (status["supervisor"] is None) is good
    status, _ = await ask(client, "POST", "/api/people", WRITE, json={"person": "x", "level": "manager", "before": None})
    assert (status == 403) is not good


async def test_what_was_given_before_stays_and_nothing_more(client):  # noqa: F811
    someone = {**WRITE, "X-Remote-User-Id": "ana"}
    await ask(client, "GET", "/api/status", {**someone, "X-Remote-User-Groups": ""})
    assert (await ask(client, "POST", "/api/people", WRITE, json={"person": "ana", "level": "user", "before": None}))[0] == 200
    client.server.app[SUPERVISOR].learn("2026.10.3")
    _, status = await ask(client, "GET", "/api/status", someone)
    assert status["level"] == "user"


def test_with_the_real_door_nobody_is_believed_until_it_is_known(bench):
    app = create_app(bench.data_dir, Settings(library_path=bench.root), library=bench.library)
    assert app[SUPERVISOR].trusted is False and app[SUPERVISOR].watch in app.cleanup_ctx
    assert create_app(bench.data_dir, Settings(library_path=bench.root), library=bench.library, trusted_proxy="127.0.0.1")[SUPERVISOR].trusted
    assert INGRESS_PROXY == "172.30.32.2"


async def test_it_is_asked_and_asked_again(monkeypatch):
    answers, seen = [("2026.10.3", 200), ("2026.12.5", 200)], []

    async def info(request):
        seen.append(request.headers["Authorization"])
        version, status = answers.pop(0)
        return web.json_response({"data": {"supervisor": version}}, status=status)
    fake = web.Application()
    fake.router.add_get("/info", info)
    async with TestClient(TestServer(fake)) as c:
        monkeypatch.setattr(supervisor, "INFO", str(c.make_url("/info")))
        monkeypatch.setattr(supervisor, "AGAIN", 0.01)
        monkeypatch.setenv("SUPERVISOR_TOKEN", "abc")
        one = supervisor.Supervisor(True)
        watching = one.watch(web.Application())
        await anext(watching)
        assert not one.trusted and one.version == "2026.10.3"
        for _ in range(200):
            if one.trusted:
                break
            await __import__("asyncio").sleep(0.01)
        assert one.trusted and seen == ["Bearer abc"] * 2
        with pytest.raises(StopAsyncIteration):
            await anext(watching)


@pytest.mark.parametrize("body,status", [("{}", 200), ("[]", 200), ("no", 200), ('{"data": {"supervisor": "2026.12.5"}}', 403), ('{"data": null}', 200)])
async def test_an_odd_answer_is_not_believed(monkeypatch, body, status):
    fake = web.Application()
    fake.router.add_get("/info", lambda r: web.Response(text=body, status=status, content_type="application/json"))
    async with TestClient(TestServer(fake)) as c:
        monkeypatch.setattr(supervisor, "INFO", str(c.make_url("/info")))
        one = supervisor.Supervisor(True)
        await one.ask()
        assert not one.trusted
    await one.ask()  # and when there is nobody there
    assert not one.trusted
