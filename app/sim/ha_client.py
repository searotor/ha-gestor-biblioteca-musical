"""Minimal client for a disposable Home Assistant, using only its public API."""

import aiohttp

URL = "http://127.0.0.1:8080"
CLIENT = f"{URL}/"
PASSWORD = "solo-para-pruebas"  # of a virtual machine that is thrown away


class Ha:
    """One person signed in to Home Assistant, as in their own browser."""

    def __init__(self, username: str):
        self.username = username
        self.http = aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar())
        self.ws = None
        self.number = 0
        self.session = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self.http.close()

    async def _json(self, method, path, **kw):
        async with self.http.request(method, URL + path, **kw) as r:
            if r.status >= 400:
                raise RuntimeError(f"{path}: {r.status} {await r.text()}")
            return await r.json()

    async def onboard(self):
        """Create the owner in a brand new installation."""
        done = await self._json("POST", "/api/onboarding/users", json={
            "client_id": CLIENT, "name": self.username, "username": self.username,
            "password": PASSWORD, "language": "es"})
        await self._token(done["auth_code"])
        for step in ("core_config", "analytics", "integration"):
            body = {"client_id": CLIENT, "redirect_uri": CLIENT} if step == "integration" else {}
            await self._json("POST", f"/api/onboarding/{step}", json=body,
                             headers={"Authorization": f"Bearer {self.token}"})

    async def login(self):
        flow = await self._json("POST", "/auth/login_flow", json={
            "client_id": CLIENT, "handler": ["homeassistant", None], "redirect_uri": CLIENT})
        done = await self._json("POST", f"/auth/login_flow/{flow['flow_id']}", json={
            "client_id": CLIENT, "username": self.username, "password": PASSWORD})
        await self._token(done["result"])
        return self

    async def _token(self, code):
        self.token = (await self._json("POST", "/auth/token", data={
            "grant_type": "authorization_code", "code": code, "client_id": CLIENT}))["access_token"]
        self.ws = await self.http.ws_connect(f"{URL}/api/websocket", max_msg_size=0)
        await self.ws.receive_json()
        await self.ws.send_json({"type": "auth", "access_token": self.token})
        assert (await self.ws.receive_json())["type"] == "auth_ok"

    async def command(self, kind, **data):
        self.number += 1
        number = self.number
        try:
            await self.ws.send_json({"id": number, "type": kind, **data})
        except aiohttp.ClientConnectionResetError:  # Home Assistant closes the quiet ones
            await self.login()
            await self.ws.send_json({"id": number, "type": kind, **data})
        while True:
            message = await self.ws.receive_json()
            if message.get("id") == number and message["type"] == "result":
                if not message["success"]:
                    raise RuntimeError(f"{kind} {data.get('endpoint', '')}: {message['error']}")
                return message["result"]

    async def supervisor(self, endpoint, method="get", **data):
        extra = {"data": data} if data else {}
        return await self.command("supervisor/api", endpoint=endpoint, method=method,
                                  timeout=300, **extra)

    async def create_user(self, username, group):
        user = (await self.command("config/auth/create", name=username, group_ids=[group]))["user"]
        await self.command("config/auth_provider/homeassistant/create", user_id=user["id"],
                           username=username, password=PASSWORD)
        return user["id"]

    async def set_group(self, user_id, group):
        await self.command("config/auth/update", user_id=user_id, group_ids=[group])

    # The app, through the real ingress

    async def open_panel(self, slug):
        """What the frontend does when the panel is opened, also for normal users."""
        self.entry = (await self.command("supervisor/ingress/info", slug=slug))["ingress_url"]
        self.session = (await self.command("supervisor/ingress/session", slug=slug))["session"]

    def app(self, method, path, **kw):
        headers = {"Cookie": f"ingress_session={self.session}", "X-MLM-Request": "1",
                   **kw.pop("headers", {})}
        return self.http.request(method, f"{URL}{self.entry.rstrip('/')}/{path}", headers=headers,
                                 timeout=aiohttp.ClientTimeout(total=900), **kw)

    async def app_json(self, method, path, **kw):
        async with self.app(method, path, **kw) as r:
            return r.status, await r.json(content_type=None)

    async def app_bytes(self, path):
        async with self.app("GET", path) as r:
            return r.status, await r.read()
