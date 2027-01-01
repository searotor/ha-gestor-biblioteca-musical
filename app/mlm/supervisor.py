"""Which Supervisor is in front. Until 2026.10.4 it let through the groups that the browser said, and with them
anybody could say that they administer Home Assistant. With an older one, or an unknown one, nobody does."""

import asyncio
import contextlib
import logging
import os
import re

import aiohttp
from aiohttp import web

MINIMUM = (2026, 10, 4)
INFO = "http://supervisor/info"  # every application can read it: it needs no permission
AGAIN = 30  # seconds

log = logging.getLogger("mlm.supervisor")


class Supervisor:
    def __init__(self, needed: bool):
        # Without the real proxy in front, as in the tests, there is no Supervisor to ask about.
        self.version, self.trusted = None, not needed

    def learn(self, version) -> None:
        numbers = re.match(r"(\d+)\.(\d+)\.(\d+)", version) if isinstance(version, str) else None
        self.version = version[:40] if numbers else None
        self.trusted = bool(numbers) and tuple(map(int, numbers.groups())) >= MINIMUM

    async def ask(self) -> None:
        version = None
        with contextlib.suppress(aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, AttributeError):
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session, session.get(
                    INFO, headers={"Authorization": f"Bearer {os.environ.get('SUPERVISOR_TOKEN', '')}"}, allow_redirects=False) as answer:
                if answer.status == 200:
                    version = ((await answer.json()).get("data") or {}).get("supervisor")
        self.learn(version)

    async def watch(self, app: web.Application):
        """Before the first request, and until it is good enough: it may be updated meanwhile."""
        await self.ask()
        if not self.trusted:
            log.warning("El Supervisor es %s y hace falta %s o posterior: nadie puede administrar", self.version or "desconocido", ".".join(map(str, MINIMUM)))

        async def again():
            while not self.trusted:
                await asyncio.sleep(AGAIN)
                await self.ask()
        task = asyncio.create_task(again())
        yield
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
