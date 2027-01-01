"""Backup copies. A copy never changes the library, and restoring only adds unless somebody asks for more."""

import errno
import hashlib
import io
import json
import os
import shutil
import subprocess
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path

import pytest

import samples
from conftest import Bench, make_zip, names, tree_state
from mlm import copies, index, songs, tags


def contents(root: Path) -> dict:
    return {n: hashlib.sha256((root / n).read_bytes()).hexdigest() for n in names(root) if not n.startswith("_mlm-")}


@pytest.fixture
def vault(tmp_path):
    path = tmp_path / "vault"
    path.mkdir()
    return path


@pytest.fixture
def bench(root, data_dir, tones, vault):
    return VaultBench(root, data_dir, tones, vault)


class VaultBench(Bench):
    def __init__(self, root, data_dir, tones, vault, **kw):
        super().__init__(root, data_dir, tones)
        self.vault = vault
        self.settings = self.settings.replace(backup_path=vault, backup_keep=3, **kw)
        self.restart()

    def crash_at(self, n):
        import conftest
        old, conftest.Bench = conftest.Bench, lambda *a: VaultBench(*a, self.vault)
        try:
            return super().crash_at(n)
        finally:
            conftest.Bench = old

    def run(self):
        for _ in range(3000):
            if not self.worker.step():
                return
        raise AssertionError("no termina")

    def copy(self, kind="full", **kw):
        ident = self.store.create_job("copy", "queued", "u1", "Persona", "Copia", {"type": kind, **kw})
        self.run()
        return self.store.get_job(ident)

    def ask_restore(self, source, scope="", only=None):
        if isinstance(source, bytes):
            ident = self.store.create_job("restore", "receiving", "u1", "Persona", "Copia", {"source": {"zip": True}})
            folder = self.data_dir / "restores" / ident
            folder.mkdir(parents=True)
            (folder / "copy.zip").write_bytes(source)
            self.store.move_job(ident, ("receiving",), "checking", {})
        else:
            ident = self.store.create_job("restore", "checking", "u1", "Persona", "Copia", {"source": source})
        self.run()
        if self.store.get_job(ident)["state"] == "open":
            self.store.move_job(ident, ("open",), "comparing", {"scope": scope, "only": only})
            self.run()
        return self.store.get_job(ident)

    def start(self, job, changes=False):
        assert self.store.move_job(job["id"], ("ready", "failed"), "restoring", {"changes": changes, "next": 0, "last": None, "bad": []})

    def restore(self, source, scope="", only=None, changes=False):
        job = self.ask_restore(source, scope, only)
        assert job["state"] == "ready", job["message"]
        self.start(job, changes)
        self.run()
        return self.store.get_job(job["id"])

    def undo(self, job):
        assert self.store.move_job(job["id"], ("done", "failed"), "undoing", {"undone_by": ["u1", "Persona"], "tried": []})
        self.run()
        return self.store.get_job(job["id"])


@pytest.fixture
def full(bench, root, sample):
    """A small library with the three formats, a loose document and something in the trash."""
    sample("flac", "Grupo/Uno/01 Primera", freq=300)
    sample("aac", "Grupo/Uno/02 Segunda", freq=400)
    sample("mp3_v24", "Grupo/Dos/01 Tercera", freq=500)
    sample("alac", "Otra/Tres/CD1/01 Cuarta", freq=600)
    (root / "Grupo/Uno/cover.jpg").write_bytes(samples.image("red"))
    (root / "Grupo/Uno/01 Primera.lrc").write_text("[00:01.00]Letra inventada\n")
    (root / "Grupo/artist.jpg").write_bytes(samples.image("green"))
    (root / "Grupo/Uno/notas.txt").write_text("notas")
    (root / "_papelera/x").mkdir(parents=True)
    (root / "_papelera/x/viejo.txt").write_text("fuera")
    bench.run()
    return {n: h for n, h in contents(root).items() if not n.startswith("_papelera")}


def empty(root):
    for one in root.iterdir():
        if one.name != "_papelera":
            shutil.rmtree(one)


def library(root):
    return {n: h for n, h in contents(root).items() if not n.startswith("_papelera")}


def found(job):
    return {k: v["files"] for k, v in job["data"]["found"].items() if k != "renamed" and v["files"]}


def edit(bench, rel, **fields):
    ident = bench.store.new_id()
    bench.store.create_edit(ident, "u1", "P", "x", {"fields": fields, "songs": [{"path": rel, "version": songs.read(bench.library, rel)["version"]}]})
    bench.run()
    assert bench.store.get_edit(ident)["state"] == "done"


# --- Full, in the network folder

def test_an_emptied_library_comes_back_the_same(bench, root, vault, full):
    before = tree_state(root)
    job = bench.copy()
    assert job["state"] == "done", job["message"]
    assert tree_state(root) == before  # copying only reads
    assert contents(vault / "musica") == full  # and it can be listened to without this application
    assert samples.pcm_md5(vault / "musica/Grupo/Uno/01 Primera.flac") == samples.pcm_md5(root / "Grupo/Uno/01 Primera.flac")
    [version] = copies.versions(vault)
    empty(root)
    bench.store.set_meta("refresh", True)
    bench.run()
    assert index.albums(bench.data_dir) == []
    done = bench.restore({"vault": version})
    assert (done["state"], found(done)) == ("done", {"add": len(full)})
    assert library(root) == full
    assert {(a["album"], a["tracks"]) for a in index.albums(bench.data_dir)} and len(index.albums(bench.data_dir)) == 3
    assert bench.undo(done)["state"] == "undone"
    assert library(root) == {} and [p.name for p in root.iterdir()] == ["_papelera"]


def test_repeating_a_copy_only_adds_what_has_changed_and_keeps_versions(bench, root, vault, full, monkeypatch):
    stamps = iter(f"2026-01-0{n}_030000" for n in range(1, 9))
    monkeypatch.setattr(copies, "stamp", lambda at=None: next(stamps))
    bench.copy()
    assert bench.copy()["data"]["progress"]["done"] == 0
    edit(bench, "Grupo/Uno/01 Primera.flac", title="Otro")
    shutil.rmtree(root / "Grupo/Dos")
    second = library(root)
    job = bench.copy()
    assert job["data"]["progress"]["done"] == (root / "Grupo/Uno/01 Primera.flac").stat().st_size
    assert contents(vault / "musica") == second
    assert set(contents(vault / "anteriores")) == {"2026-01-03_030000/Grupo/Uno/01 Primera.flac", "2026-01-03_030000/Grupo/Dos/01 Tercera.mp3"}
    # The old version is still whole.
    done = bench.restore({"vault": "2026-01-01_030000"}, changes=True)
    assert found(done) == {"add": 1, "change": 1, "same": len(full) - 2} and library(root) == full
    assert bench.undo(done)["state"] == "undone" and library(root) == second
    assert copies.versions(vault) == ["2026-01-03_030000", "2026-01-01_030000"]  # the second had nothing new
    for title in ("A", "B", "C"):
        edit(bench, "Grupo/Uno/01 Primera.flac", title=title)
        bench.copy()
    assert copies.versions(vault) == ["2026-01-06_030000", "2026-01-05_030000", "2026-01-04_030000"]
    assert set(contents(vault / "anteriores")) == {f"2026-01-0{n}_030000/Grupo/Uno/01 Primera.flac" for n in (5, 6)}
    assert contents(vault / "musica") == library(root)


@pytest.fixture
def no_capitals(monkeypatch):
    """Folders where capitals make no difference, as in most NAS."""
    from mlm import guard
    folder = guard.OpenLibrary._folder

    def real(fd, name):
        return next((n for n in os.listdir(fd) if n.casefold() == name.casefold()), name)

    @contextmanager
    def _folder(self, parts):
        done = []
        for part in parts:
            with folder(self, done) as fd:
                done.append(real(fd, part))
        with folder(self, done) as fd:
            yield fd

    @contextmanager
    def _parent(self, rel):
        *parts, name = guard.split(rel)
        with _folder(self, parts) as fd:
            yield fd, real(fd, name)
    monkeypatch.setattr(guard.OpenLibrary, "_folder", _folder)
    monkeypatch.setattr(guard.OpenLibrary, "_parent", _parent)


def test_a_change_of_capitals_does_not_lose_the_file_in_the_copy(bench, root, vault, full, no_capitals, monkeypatch):
    stamps = iter(f"2026-01-0{n}_030000" for n in range(1, 9))
    monkeypatch.setattr(copies, "stamp", lambda at=None: next(stamps))
    bench.copy()
    (root / "Grupo/Uno").rename(root / "Grupo/UNO")
    (root / "Otra/Tres/CD1/01 Cuarta.m4a").rename(root / "Otra/Tres/CD1/01 cuarta.m4a")
    now = library(root)
    job = bench.copy()
    assert job["state"] == "done", job["message"]
    assert contents(vault / "musica") == now
    empty(root)
    assert bench.restore({"vault": "2026-01-02_030000"})["state"] == "done" and library(root) == now
    empty(root)
    assert bench.restore({"vault": "2026-01-01_030000"})["state"] == "done" and library(root) == full


def test_two_names_that_the_nas_takes_for_the_same_are_said(bench, root, vault, full, no_capitals):
    (root / "Grupo/Uno/NOTAS.txt").write_text("otras")
    job = bench.copy()
    assert job["state"] == "failed" and "mayúsculas" in job["message"] and copies.versions(vault) == []


def test_what_a_failed_copy_left_is_known_by_the_next(bench, root, vault, full, monkeypatch):
    stamps = iter(f"2026-01-0{n}_030000" for n in range(1, 9))
    monkeypatch.setattr(copies, "stamp", lambda at=None: next(stamps))
    bench.copy()
    song = root / "Grupo/Uno/01 Primera.flac"
    old, st = song.read_bytes(), song.stat()
    shutil.move(root / "Grupo/Dos", root.parent / "aparte")
    song.write_bytes(old + b"x")
    with monkeypatch.context() as m:
        m.setattr(copies.FullCopy, "_finish", lambda *a: (_ for _ in ()).throw(OSError(errno.ENOSPC, "lleno")))
        assert bench.copy()["state"] == "failed"
    song.write_bytes(old)  # everything is again as in the first copy
    os.utime(song, ns=(st.st_atime_ns, st.st_mtime_ns))
    shutil.move(root.parent / "aparte", root / "Grupo/Dos")
    assert library(root) == full
    assert bench.copy()["state"] == "done"
    assert contents(vault / "musica") == full
    for version in copies.versions(vault):
        empty(root)
        assert bench.restore({"vault": version})["state"] == "done" and library(root) == full


def test_by_default_only_what_is_missing_comes_back(bench, root, vault, full):
    bench.copy()
    edit(bench, "Grupo/Uno/01 Primera.flac", title="Más nuevo")
    (root / "Grupo/Uno/02 Segunda.m4a").unlink()
    (root / "Grupo/Dos/01 Tercera.mp3").unlink()
    (root / "Grupo/Uno/nuevo.txt").write_text("no está en la copia")
    edited = (root / "Grupo/Uno/01 Primera.flac").read_bytes()
    done = bench.restore({"vault": copies.versions(vault)[0]}, scope="Grupo/Uno")
    assert found(done) == {"add": 1, "change": 1, "same": 3}
    assert (root / "Grupo/Uno/01 Primera.flac").read_bytes() == edited
    assert (root / "Grupo/Uno/02 Segunda.m4a").exists() and (root / "Grupo/Uno/nuevo.txt").exists()
    assert not (root / "Grupo/Dos/01 Tercera.mp3").exists()  # out of what was asked


def test_a_song_with_other_audio_can_be_replaced_and_undone(bench, root, vault, full, tones):
    bench.copy()
    samples.make("flac", root / "Grupo/Uno/01 Primera", tones, freq=999)
    other = library(root)
    assert other != full
    done = bench.restore({"vault": copies.versions(vault)[0]}, changes=True)
    assert library(root) == full
    assert bench.undo(done)["state"] == "undone" and library(root) == other


def test_a_damaged_network_copy_is_said_and_changes_nothing(bench, root, vault, full):
    bench.copy()
    empty(root)
    song = vault / "musica/Grupo/Uno/01 Primera.flac"
    data = bytearray(song.read_bytes())
    data[-10] ^= 1
    song.write_bytes(data)
    job = bench.ask_restore({"vault": copies.versions(vault)[0]})
    assert found(job) == {"add": len(full) - 1, "damaged": 1}
    assert library(root) == {}
    (vault / "indices" / f"{copies.versions(vault)[0]}.json").write_text("{")
    assert bench.ask_restore({"vault": copies.versions(vault)[0]})["state"] == "rejected"


@pytest.mark.parametrize("where", ["musica", ".", "Grupo/copias"])
def test_the_same_share_mounted_twice_is_not_written(root, data_dir, tones, tmp_path, sample, where):
    """The folder of the copies is the parent of the library, the library itself or a folder inside."""
    sample("flac", "Grupo/Uno/01 Primera", freq=300)
    share = tmp_path / "share"
    if where == "musica":
        share.mkdir()
        root.rename(share / "musica")
        library_at, vault = share / "musica", share
    else:
        (root / where).mkdir(exist_ok=True)
        library_at, vault = root, root / where
    bench = VaultBench(library_at, data_dir, tones, vault)
    bench.run()

    def files():
        return {n: s for at in (vault, library_at) for n, s in tree_state(at).items() if (at / n).is_file()}, sorted(vault.rglob("*"))
    before = files()
    job = bench.copy()
    assert job["state"] == "failed" and "Elige" in job["message"]
    assert files() == before


@pytest.mark.parametrize("capitals", [True, False])
def test_cuts_while_copying(bench, root, vault, full, capitals, request):
    if not capitals:
        request.getfixturevalue("no_capitals")
    bench.copy()
    (root / "Otra/Tres").rename(root / "Otra/TRES")
    edit(bench, "Grupo/Uno/01 Primera.flac", title="Otro")
    (root / "Grupo/Dos/01 Tercera.mp3").unlink()
    (root / "Grupo/Uno/mas.txt").write_text("más")
    now, [old] = library(root), copies.versions(vault)
    time.sleep(1.1)
    ident, n = bench.store.create_job("copy", "queued", "u1", "P", "Copia", {"type": "full"}), 0
    while bench.crash_at(n):
        listed = copies.read_list(vault, old)["files"]
        for f in listed:  # the finished copy is whole at any moment
            assert any((vault / p).is_file() and hashlib.sha256((vault / p).read_bytes()).hexdigest() == f["sha256"]
                       for p in copies.places(vault, old, f["path"])), (n, f["path"])
        n += 1
    assert n > 5 and bench.store.get_job(ident)["state"] == "done"
    assert contents(vault / "musica") == now and library(root) == now
    assert not [p for p in vault.iterdir() if p.name.startswith("_mlm-")]


def test_cuts_while_restoring_and_undoing(bench, root, vault, full):
    bench.copy()
    edit(bench, "Grupo/Uno/01 Primera.flac", title="Otro")
    shutil.rmtree(root / "Grupo/Dos")
    before = library(root)
    job = bench.ask_restore({"vault": copies.versions(vault)[0]})
    bench.start(job, changes=True)
    n = 0
    while bench.crash_at(n):
        for name, digest in library(root).items():
            assert digest in (before.get(name), full[name]), (n, name)
        n += 1
    assert n > 5 and library(root) == full and bench.store.get_job(job["id"])["state"] == "done"
    bench.store.move_job(job["id"], ("done",), "undoing", {"undone_by": ["u1", "P"], "tried": []})
    n = 0
    while bench.crash_at(n):
        n += 1
    assert library(root) == before and not (root / "Grupo/Dos").exists()
    assert not [p for p in root.iterdir() if p.name.startswith("_mlm-")]


def test_a_restoration_that_stops_is_completed_by_repeating_it(bench, root, vault, full, monkeypatch):
    bench.copy()
    empty(root)
    job = bench.ask_restore({"vault": copies.versions(vault)[0]})
    real, left = bench.worker.editor.run, [1]

    def run(one):
        left[0] -= 1
        if left[0] < 0:
            raise OSError(errno.ENOSPC, "lleno")
        real(one)
    monkeypatch.setattr(bench.worker.editor, "run", run)
    bench.start(job)
    bench.run()
    stopped = bench.store.get_job(job["id"])
    assert stopped["state"] == "failed" and "espacio" in stopped["message"] and 0 < len(library(root)) < len(full)
    monkeypatch.undo()
    done = bench.restore({"vault": copies.versions(vault)[0]})
    assert done["state"] == "done" and library(root) == full and found(done)["same"] > 0


def test_a_sudden_loss_is_not_copied_without_asking(bench, root, vault, full):
    for n in range(20):
        (root / f"Grupo/Uno/{n}.txt").write_text(str(n))
    bench.copy()
    empty(root)
    before = contents(vault)
    job = bench.copy()
    assert (job["state"], job["data"]["ask"]) == ("failed", True) and contents(vault) == before
    assert bench.copy(force=True)["state"] == "done"


@pytest.mark.parametrize("which", ["library", "vault"])
def test_an_unmounted_folder_is_not_written_nor_taken_for_empty(bench, root, vault, full, which):
    bench.copy()
    gone = root if which == "library" else vault
    before = contents(vault)
    gone.rename(gone.with_name("away"))
    job = bench.copy()
    assert job["state"] == "running" and job["not_before"] > time.time() and "no se encuentra la carpeta" in job["message"]
    assert not gone.exists()
    gone.with_name("away").rename(gone)
    assert contents(vault) == before
    bench.store.update_job(job["id"], not_before=0)
    bench.run()
    assert bench.store.get_job(job["id"])["state"] == "done"


def test_scheduled(bench, root, vault, full, monkeypatch):
    jobs = bench.worker.jobs
    jobs.settings = bench.settings.replace(backup_days=7)
    at = [time.mktime((2026, 3, 10, 12, 0, 0, 0, 0, -1))]
    monkeypatch.setattr("mlm.jobs.time.time", lambda: at[0])

    def due():
        jobs.next_look = 0
        return jobs._schedule()
    assert not due()  # at noon it waits for the night
    at[0] += 16 * 3600
    assert due()
    bench.store.update_job(bench.store.jobs("copy")[0]["id"], state="done", created=at[0])
    assert not due()
    at[0] += 6 * 86400
    assert not due()
    at[0] += 86400
    assert due()
    jobs.settings = bench.settings
    assert not due()


# --- Light

def light(bench) -> tuple[dict, bytes]:
    job = bench.copy("light")
    assert job["state"] == "done", job["message"]
    return job, (bench.data_dir / "copies" / f"{job['id']}.zip").read_bytes()


def test_the_light_copy_brings_back_tags_pictures_and_lyrics_of_renamed_files(bench, root, full):
    before = tree_state(root)
    job, data = light(bench)
    assert tree_state(root) == before
    edit(bench, "Grupo/Uno/01 Primera.flac", title="Mal", lyrics="Mal", album="Mal")
    edit(bench, "Grupo/Uno/02 Segunda.m4a", title="Mal", artist="Mal")
    edit(bench, "Grupo/Dos/01 Tercera.mp3", title="Mal")
    (root / "Grupo/Uno/cover.jpg").write_bytes(samples.image("blue"))
    (root / "Grupo/artist.jpg").unlink()
    (root / "Grupo/Uno/01 Primera.lrc").unlink()
    (root / "Grupo/Uno").rename(root / "Grupo/Renombrado")
    (root / "Grupo/Renombrado/01 Primera.flac").rename(root / "Grupo/Renombrado/A.flac")
    (root / "Grupo").rename(root / "Conjunto")
    bench.store.set_meta("refresh", True)
    bench.run()
    broken = library(root)
    for source in ({"copy": job["id"]}, data):
        done = bench.restore(source, changes=True)
        assert done["state"] == "done", done["message"]
        assert found(done) == {"add": 2, "change": 4, "same": 1}
        assert {("Conjunto/Renombrado/A.flac", "Grupo/Uno/01 Primera.flac"), ("Conjunto/Dos/01 Tercera.mp3", "Grupo/Dos/01 Tercera.mp3")} \
            <= {(new, old) for old, new in done["data"]["found"]["renamed"]}
        now = library(root)
        assert sorted(now.values()) == sorted(full.values())  # byte by byte
        assert now["Conjunto/Renombrado/A.lrc"] == full["Grupo/Uno/01 Primera.lrc"]
        assert now["Conjunto/artist.jpg"] == full["Grupo/artist.jpg"]
        assert bench.undo(done)["state"] == "undone" and library(root) == broken


@pytest.mark.parametrize("only,field", [("covers", "cover"), ("lyrics", "lyrics")])
def test_only_the_covers_or_only_the_lyrics(bench, root, full, only, field):
    job, _ = light(bench)
    song = "Grupo/Uno/01 Primera.flac"
    was = tags.read_fields(root / song)
    edit(bench, song, title="Nuevo", lyrics="Otra")
    tags.apply_changes(root / song, {"cover": samples.image("blue")})
    (root / "Grupo/Uno/cover.jpg").write_bytes(samples.image("blue"))
    changed = tags.read_fields(root / song)
    done = bench.restore({"copy": job["id"]}, scope="Grupo/Uno", only=only, changes=True)
    now = tags.read_fields(root / song)
    assert done["state"] == "done" and now[field] == was[field] != changed[field]
    assert {k: v for k, v in now.items() if k != field} == {k: v for k, v in changed.items() if k != field}
    assert ((root / "Grupo/Uno/cover.jpg").read_bytes() == samples.image("red")) == (only == "covers")


def test_the_same_audio_twice_is_not_guessed(bench, root, sample, full):
    for name in ("Varios/Lista/05 Igual", "Varios/Otra/05 Igual"):
        sample("flac", name, freq=300)
    job, _ = light(bench)
    (root / "Varios/Lista/05 Igual.flac").rename(root / "Varios/x.flac")
    (root / "Varios/Otra/05 Igual.flac").rename(root / "Varios/y.flac")
    job = bench.ask_restore({"copy": job["id"]})
    assert found(job)["doubtful"] == 2


def test_no_keys_nor_permissions_in_a_copy(bench, vault, full):
    bench.store.person("u9", "Alguien")
    bench.store.set_level("u9", "manager", None, "u1", "Jefa")
    bench.settings = bench.settings.replace(ma_token="clave-secreta")
    bench.restart()
    _, data = light(bench)
    bench.copy()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        everything = b"".join(z.read(n) for n in z.namelist())
        assert {"LEEME.txt", "indice.json", "historial.json", "ajustes.json"} <= set(z.namelist())
    everything += b"".join(p.read_bytes() for p in vault.rglob("*") if p.is_file())
    assert b"clave-secreta" not in everything and b"manager" not in everything and b"Alguien" not in everything


# --- A ZIP that somebody uploads

def download(bench, path=""):
    out = io.BytesIO()
    listed = [f for f in copies.walk(bench.root) if not path or f[0].startswith(f"{path}/")]
    copies.stream_zip(bench.library, listed, out)
    return out.getvalue()


def test_a_downloaded_album_comes_back(bench, root, full):
    data = download(bench, "Grupo/Uno")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None and "musica/Grupo/Uno/01 Primera.flac" in z.namelist()
    shutil.rmtree(root / "Grupo/Uno")
    done = bench.restore(data)
    assert done["state"] == "done" and library(root) == full


def rewritten(data, change=lambda files: None, listed=lambda made: None) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files = {n: z.read(n) for n in z.namelist()}
    made = json.loads(files["indice.json"])
    listed(made)
    files["indice.json"] = json.dumps(made).encode()
    change(files)
    return make_zip(files)


def named(path):
    return lambda made: made["files"][0].update(path=path)


@pytest.mark.parametrize("spoil", [
    lambda d: d[:len(d) // 2],
    lambda d: d[:5000] + b"\0\0\0\0" + d[5004:],
    lambda d: rewritten(d, lambda f: f.update({"musica/Grupo/Uno/01 Primera.flac": b"otra cosa"})),
    lambda d: rewritten(d, lambda f: f.pop("musica/Grupo/Uno/01 Primera.flac")),
    lambda d: rewritten(d, lambda f: f.pop("indice.json")),
    lambda d: rewritten(d, lambda f: f.update({"indice.json": b"[]"})),
    lambda d: rewritten(d, listed=named("../fuera.txt")),
    lambda d: rewritten(d, listed=named("/fuera.txt")),
    lambda d: rewritten(d, listed=named("_papelera/x.txt")),
    lambda d: rewritten(d, listed=named(".oculto/x.txt")),
    lambda d: rewritten(d, listed=named(7)),
    lambda d: rewritten(d, listed=lambda m: m.update(format=99)),
    lambda d: rewritten(d, listed=lambda m: m["files"].append(m["files"][0])),
    lambda d: make_zip({"../x": b"1"}),
    lambda d: b"no es un zip",
])
def test_a_damaged_or_malicious_copy_is_rejected_and_nothing_changes(bench, root, full, spoil):
    data = download(bench)
    shutil.rmtree(root / "Grupo/Uno")
    before = tree_state(root)
    job = bench.ask_restore(spoil(data))
    assert job["state"] == "rejected" and job["message"]
    assert tree_state(root) == before
    assert not (bench.data_dir / "restores" / job["id"]).exists()


def test_a_file_dressed_as_music_does_not_get_in(bench, root, full):
    bad = b"MZ" + bytes(500)

    def listed(made):
        for f in made["files"]:
            if f["path"].endswith(".flac"):
                f.update(size=len(bad), sha256=hashlib.sha256(bad).hexdigest())
        made["files"].append({"path": "Grupo/Uno/virus.exe", "size": len(bad), "sha256": hashlib.sha256(bad).hexdigest()})
    data = rewritten(download(bench, "Grupo/Uno"), lambda f: f.update({"musica/Grupo/Uno/01 Primera.flac": bad, "musica/Grupo/Uno/virus.exe": bad}), listed)
    shutil.rmtree(root / "Grupo/Uno")
    before = library(root)
    done = bench.restore(data)
    assert done["state"] == "failed" and done["data"]["ignored"] == ["Grupo/Uno/virus.exe"]
    assert library(root) == before


def test_tags_that_would_break_the_song_do_not_get_in(bench, root, full):
    _, data = light(bench)
    edit(bench, "Grupo/Uno/01 Primera.flac", title="Otro")
    bad = b"fLaC" + b"\x84\x00\x00\x02xx"
    sha = hashlib.sha256(bad).hexdigest()

    def listed(made):
        [s] = [s for s in made["songs"] if s["path"].endswith("Primera.flac")]
        s["zones"][0], s["parts"][0] = sha, [sha]
    before = library(root)
    done = bench.restore(rewritten(data, lambda f: f.update({f"zonas/{sha}": bad}), listed), scope="Grupo/Uno", changes=True)
    assert done["state"] == "failed" and library(root) == before


def test_a_download_fails_if_a_file_changes_meanwhile(bench, root, full):
    listed = copies.walk(root)
    (root / "Grupo/Uno/notas.txt").write_text("distinto")
    with pytest.raises(copies.CopyFailed):
        copies.stream_zip(bench.library, listed, io.BytesIO())


def test_parts(root):
    listed = [("a/1", 40, 0), ("a/2", 40, 0), ("b/1", 50, 0), ("c/1", 300, 0), ("d/1", 10, 0)]
    parts = copies.split_parts(listed, 100)
    assert [[f[0] for f in p] for p in parts] == [["a/1", "a/2"], ["b/1"], ["c/1"], ["d/1"]]


def test_videos_come_back_whole_whatever_they_are(bench, root, sample, tones):
    """One that cannot be edited is not a damaged one, and does not stop the rest of its folder."""
    from test_videos import film
    sample("flac", "G/D/01 Tema", album="D", albumartist="G")
    for name in ("02 Clip.mp4", "03 Clip.mkv", "04 Clip.wmv"):
        (root / "G/D" / name).write_bytes(film(".mkv", tones) if name.endswith("mkv") else film(".mp4", tones))
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(root / "G/D/02 Clip.mp4"), "-c", "copy", "-movflags", "empty_moov", "-frag_duration", "300000",
                    str(root / "G/D/05 Partes.mp4")], check=True)
    (root / "G/D/02 Clip.lrc").write_text("la letra del vídeo")
    bench.run()
    before, data = library(root), download(bench, "G/D")
    _, small = light(bench)
    shutil.rmtree(root / "G")
    done = bench.restore(data)
    assert done["state"] == "done" and library(root) == before
    (root / "G/D/02 Clip.lrc").unlink()
    assert bench.restore(small)["state"] == "done" and library(root) == before


def test_the_words_of_a_missing_song_do_not_go_to_its_video(bench, root, sample, tones):
    from test_videos import film
    sample("flac", "G/D/01 Tema", album="D", albumartist="G")
    sample("mp3", "G/D/02 Otra", album="D", albumartist="G")
    (root / "G/D/01 Tema.mp4").write_bytes(film(".mp4", tones))
    (root / "G/D/01 Tema.lrc").write_text("la letra de la canción")
    bench.run()
    _, small = light(bench)
    (root / "G/D/01 Tema.flac").unlink(), (root / "G/D/01 Tema.lrc").unlink()
    (root / "G/D/01 Tema.mp4").rename(root / "G/D/09 Clip.mp4")
    bench.store.set_meta("refresh", True)
    bench.run()
    bench.restore(small)
    assert not (root / "G/D/09 Clip.lrc").exists()
