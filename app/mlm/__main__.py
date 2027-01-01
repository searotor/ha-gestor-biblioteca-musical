"""Start the web part, and the worker in another process."""

import asyncio
import contextlib
import logging
import sys
from pathlib import Path

from aiohttp import web

from . import VERSION, identify, settings
from .guard import Library

DATA = Path("/data")
log = logging.getLogger("mlm")


async def say(app: web.Application):
    """When it starts and when it is asked to stop. If the second is missing, it ended suddenly."""
    log.info("empieza la versión %s", VERSION)
    yield
    log.info("se para porque se ha pedido desde fuera")


async def keep_worker(app: web.Application):
    """Start the worker again if it dies. What it was doing is recovered from the journal."""
    async def watch():
        child = None
        try:
            while True:
                child = await asyncio.create_subprocess_exec(sys.executable, "-m", "mlm", "worker")
                code = await child.wait()
                log.error("el proceso de escritura ha terminado (%s); se reinicia", code)
                await asyncio.sleep(5)
        finally:
            if child and child.returncode is None:
                child.terminate()
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(child.wait(), 8)
    task = asyncio.create_task(watch())
    yield
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    chosen = settings.load(DATA / "options.json")
    if sys.argv[1:] == ["worker"]:
        from .worker import Worker
        identify.setup(DATA)
        Worker(Library(chosen.library_path), DATA, chosen).run()
        return
    from .music_assistant import keep_telling
    from .web import PORT, create_app
    app = create_app(DATA, chosen)
    app.cleanup_ctx.append(say)
    app.cleanup_ctx.append(keep_worker)
    app.cleanup_ctx.append(keep_telling)
    # Only failures are logged: the rest would record who does what.
    web.run_app(app, port=PORT, access_log=None)


if __name__ == "__main__":
    main()
