import hashlib
import io
import json
import os
import signal
import subprocess
import time
import zipfile
from pathlib import Path

import pytest

import mb_replay
import samples
from mlm.services import READ
from mlm import guard, identify, online, pace
from mlm.guard import Library
from mlm.settings import Settings
from mlm.store import Store
from mlm.worker import Worker


@pytest.fixture(scope="session")
def tones(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("tones")


@pytest.fixture
def root(tmp_path) -> Path:
    path = tmp_path / "library"
    path.mkdir()
    return path


@pytest.fixture
def data_dir(tmp_path) -> Path:
    path = tmp_path / "data"
    path.mkdir()
    return path


@pytest.fixture
def sample(root, tones):
    def _make(variant, name="Artista/Álbum/01 Título", **kw):
        return samples.make(variant, root / name, tones, **kw)
    return _make


@pytest.fixture(scope="session", autouse=True)
def beets(tmp_path_factory):
    identify.setup(tmp_path_factory.mktemp("beets"))


@pytest.fixture(autouse=True)
def musicbrainz(monkeypatch):
    """No test reaches the network."""
    session = identify.http_session()
    monkeypatch.setattr(session, "request", mb_replay.replay, raising=False)
    return session


class Internet:
    """Cover Art Archive and LRCLIB. They have nothing until a test says so. Contents are invented."""

    def __init__(self):
        self.answers, self.asked, self.down, self.secrets = {}, [], False, []

    def fetch(self, url, headers=None):
        self.asked.append(url)
        self.secrets.append((url, headers))
        if self.down:
            raise OSError("sin red")
        for start, answer in self.answers.items():
            if url.startswith(start):
                status, headers, body = answer if isinstance(answer, tuple) else (200, {}, answer)
                return status, headers, io.BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())
        return 404, {}, io.BytesIO(b"")


@pytest.fixture(autouse=True)
def internet(monkeypatch):
    fake = Internet()
    monkeypatch.setattr(online, "fetch", fake.fetch)
    monkeypatch.setattr(pace, "_folder", None)
    ahead = [0.0]  # nobody waits, but the time passes

    def sleep(seconds):
        ahead[0] += seconds
    monkeypatch.setattr(pace, "sleep", sleep)
    monkeypatch.setattr(pace, "clock", lambda: time.time() + ahead[0])
    return fake


@pytest.fixture
def offline(monkeypatch, musicbrainz):
    def down(*a, **kw):
        raise ConnectionError
    monkeypatch.setattr(musicbrainz, "request", down, raising=False)


class Bench:
    """The application without the web part."""

    def __init__(self, root: Path, data_dir: Path, tones: Path):
        self.root, self.data_dir, self.tones = root, data_dir, tones
        self.library = Library(root, require_mount=False)
        self.settings = Settings(library_path=root)
        self.store = Store(data_dir)
        self.worker = Worker(self.library, data_dir, self.settings)

    def choose(self, find=None, order=None, keys=None, accept=True, **on) -> None:
        """Which services are used. The rest, as they come."""
        services = self.worker.services
        for ident, key in (keys or {}).items():
            services.set_key(ident, key)
        if accept:
            self.store.set_meta("terms", {i: READ[i] for i in READ if on.get(i)})
        now, was = services.shown(), {}
        for kind, listed in now["services"].items():
            was |= {s["id"]: s["on"] for s in listed}
        services.choose({"on": was | on, "find": now["find"] | (find or {}),
                         "order": {k: [s["id"] for s in v] for k, v in now["services"].items()} | (order or {})})

    def upload(self, files: dict[str, bytes], user="u1") -> str:
        ident = self.store.create_import(user, "Persona")
        folder = self.store.staging(ident) / "up"
        folder.mkdir(parents=True)
        listed = []
        for n, (name, content) in enumerate(files.items()):
            (folder / f"{n:04d}").write_bytes(content)
            listed.append({"stored": f"{n:04d}", "name": name, "size": len(content)})
        self.store.submit(ident, listed)
        return ident

    def upload_album(self, album: dict, kind="flac", **kw) -> str:
        return self.upload(samples.album_files(album, self.tones, kind), **kw)

    def run(self) -> None:
        for _ in range(300):
            if not self.worker.step():
                return
        raise AssertionError("no termina")

    def get(self, ident: str) -> dict:
        return self.store.get(ident)

    def decide(self, ident: str, **decision) -> None:
        assert self.store.decide(ident, self.get(ident)["version"], decision, "u1", "Persona")

    def import_as_is(self, album: dict, **kw) -> str:
        ident = self.upload_album(album, **kw)
        self.run()
        self.decide(ident, action="as_is")
        self.run()
        return ident

    def crash_at(self, n: int) -> bool:
        """Run in another process that dies at its n-th step. False if it finished before."""
        pid = os.fork()
        if pid == 0:
            left = [n]

            def step(name):
                left[0] -= 1
                if left[0] < 0:
                    os.kill(os.getpid(), signal.SIGKILL)
            guard.checkpoint = step
            try:
                Bench(self.root, self.data_dir, self.tones).run()
            except BaseException:
                import traceback
                traceback.print_exc()
                os._exit(3)
            os._exit(0)
        status = os.waitpid(pid, 0)[1]
        assert os.WIFSIGNALED(status) or os.WEXITSTATUS(status) == 0
        return os.WIFSIGNALED(status)

    def restart(self) -> None:
        self.worker = Worker(self.library, self.data_dir, self.settings)


@pytest.fixture
def bench(root, data_dir, tones):
    return Bench(root, data_dir, tones)


def tree_state(root: Path, files_only=False) -> dict:
    """Everything that would reveal a write: names, content, times and inodes."""
    out = {}
    for p in sorted([root, *root.rglob("*")]):
        if files_only and not p.is_file():
            continue
        st = p.lstat()
        digest = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
        out[str(p.relative_to(root))] = (digest, st.st_mtime_ns, st.st_ctime_ns, st.st_ino, st.st_mode)
    return out


def names(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def make_zip(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content)
    return out.getvalue()


@pytest.fixture
def mounted(tmp_path):
    """Bind-mount a folder. Needs root; skipped otherwise."""
    done = []

    def _mount(source: Path, read_only=False) -> Path:
        target = tmp_path / f"mount{len(done)}"
        target.mkdir()
        if subprocess.run(["mount", "--bind", source, target], capture_output=True).returncode:
            pytest.skip("mounting needs root")
        done.append(target)
        if read_only:
            subprocess.run(["mount", "-o", "remount,bind,ro", target], check=True)
        return target

    yield _mount
    for target in done:
        subprocess.run(["umount", "-l", target], capture_output=True)
