"""The screens, in a real browser. Without node and Playwright they are skipped, and it is said."""

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest
import samples
from aiohttp.test_utils import TestServer

from mlm import index, tags
from mlm.web import create_app

READY = shutil.which("node") and subprocess.run(["node", "-e", "require('playwright')"], cwd=Path(__file__).parent, capture_output=True).returncode == 0


@pytest.mark.skipif(not READY, reason="faltan node y Playwright")
async def test_in_a_browser(bench, root, tones):
    for n in range(75):
        album = samples.simple_album(n, 1)
        (folder := root / album["albumartist"] / album["album"]).mkdir(parents=True)
        for name, content in samples.album_files(album, tones).items():
            (folder / name).write_bytes(content)
            tags.apply_changes(folder / name, {"genres": [("Rock", "Jazz")[n % 2]]})
    bench.run()
    assert len(index.albums(bench.data_dir)) == 75
    app = create_app(bench.data_dir, bench.settings, library=bench.library, trusted_proxy="127.0.0.1")
    async with TestServer(app) as server:
        node = await asyncio.create_subprocess_exec("node", str(Path(__file__).with_name("screen.js")), str(server.make_url("/")), stdout=-1, stderr=-1)
        out, err = await asyncio.wait_for(node.communicate(), 150)
    assert out.decode().split() == ["position", "beside", "editing", "genres", "elsewhere", "doubt", "looking", "fits", "leaving", "share", "queue", "accepting", "arrived", "mending", "broken", "atOnce"], err.decode()[-1500:]
