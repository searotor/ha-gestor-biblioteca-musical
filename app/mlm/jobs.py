"""Copies and restorations, step by step, so that nobody waits hours to edit a song.

A copy:         queued -> running -> done, failed
A restoration:  checking -> open -> comparing -> ready -> restoring -> done, failed    done, failed -> undoing -> undone, done
                rejected, expired: final
"""

import errno
import json
import logging
import os
import shutil
import time
from pathlib import Path

from . import copies, restore
from .copies import CopyFailed, FullCopy
from .editor import CannotEdit, Editor
from .guard import Library, LibraryUnavailable
from .intake import Rejected, limited
from .settings import Settings
from .store import STOPPED, Store

log = logging.getLogger("mlm.jobs")
RETRY, TRIES = 300, 24
KEEP_LIGHT = 3
EXPIRY = 2 * 86400
NIGHT = range(3, 6)
STOPS = {"stopped": STOPPED,
         "no_space": "No hay espacio suficiente en la biblioteca", "no_space_here": "No hay espacio suficiente en Home Assistant",
         "not_allowed": "La carpeta de la biblioteca no permite escribir ahí", "copy_gone": "La copia ya no está disponible"}


class Jobs:
    """The part of the worker for this."""

    def __init__(self, library: Library, vault: Library | None, store: Store, settings: Settings, editor: Editor):
        self.library, self.vault, self.store, self.settings = library, vault, store, settings
        self.folder = store.data_dir / "restores"
        editor.plan_restore = self.plan
        self.editor = editor
        self.running: tuple[str, object] | None = None  # what is half done, in memory
        self.next_look = 0.0

    # --- Making copies

    def copy_step(self) -> bool:
        job = self.store.next_job("copy", ("running", "queued"))
        if job is None:
            return self._schedule()
        ident, data = job["id"], job["data"]
        try:
            if data["type"] == "light":
                self.store.update_job(ident, state="running")
                self._light(job)
                return True
            if not self.running or self.running[0] != ident:
                if self.vault is None:
                    raise CopyFailed("No hay una carpeta configurada para las copias completas")
                data["name"] = data.get("name") or copies.stamp()
                self.store.update_job(ident, state="running", data=data)
                self.running = ident, FullCopy(self.library, self.vault, self.store, self.settings, data["name"], data.get("force", False))
            full = self.running[1]
            more = full.step()
            now = {**data, "progress": full.progress(), "tries": 0}
            if more:
                if time.monotonic() >= self.next_look or not full.copied:
                    self.next_look = time.monotonic() + 1
                    self.store.update_job(ident, message=None, data=now)
                return True
            self.running = None
            self._copied(job, {**now, "unchanged": full.unchanged, **self._odd(full), "files": len(full.listed), "size": sum(f[1] for f in full.listed)})
        except Exception as err:
            self.running = None
            if not isinstance(err, (CopyFailed, LibraryUnavailable, OSError)):
                log.exception("no se pudo hacer la copia")
                err = CopyFailed("Ha fallado por un error inesperado. El detalle está en el registro de la aplicación")
            text, tries = copies.failure(err), data.get("tries", 0) + 1
            log.warning("copia: %s", text)
            passing = isinstance(err, (LibraryUnavailable, OSError)) and getattr(err, "errno", None) not in (errno.ENOSPC, errno.EDQUOT)
            if passing and tries < TRIES:
                self.store.update_job(ident, message=text, not_before=time.time() + RETRY, data={**data, "tries": tries})
            else:
                self.store.update_job(ident, state="failed", message=text,
                                      data={**data, "ask": getattr(err, "ask", False)})
                self.store.log(job["user"], job["user_name"], "copy_failed", job["title"], text)
        return True

    @staticmethod
    def _odd(full) -> dict:
        """They are in the copy, but the application would not put them back."""
        odd = [f[0] for f in full.listed if not copies.good_path(f[0])]
        return {"unrestorable": len(odd), "omitted": [p.encode("utf-8", "replace").decode() for p in odd[:20]]} if odd else {}

    def _copied(self, job: dict, data: dict) -> None:
        with self.store.change() as db:
            self.store.update_job(job["id"], db, state="done", message=None, data=data)
            self.store.log(job["user"], job["user_name"], "copied", job["title"], None, db)

    def _light(self, job: dict) -> None:
        folder = self.store.data_dir / "copies"
        folder.mkdir(exist_ok=True)
        for old in folder.glob("*.part"):
            old.unlink()
        part = folder / f"{job['id']}.part"

        def say(done, total):
            self.store.update_job(job["id"], data={**job["data"], "progress": {"done": done, "total": total}})
        try:
            made = copies.light(self.library, self.store, self.settings, part, say)
            self._verify(part)
            os.replace(part, folder / f"{job['id']}.zip")
        finally:
            part.unlink(missing_ok=True)
        self._copied(job, {**job["data"], **made})
        there = [j["id"] for j in self.store.jobs("copy") if j["state"] == "done" and j["data"]["type"] == "light"][:KEEP_LIGHT]
        for old in folder.glob("*.zip"):
            if old.stem not in there:
                old.unlink()

    def _verify(self, path: Path) -> None:
        """A copy that cannot be restored has to be known today, not the day it is needed."""
        folder = self.store.data_dir / "copies" / "check"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        try:
            limited("mlm.restore", folder, {"what": "zip", "path": str(path), "untrusted": False})
        except Rejected as err:
            raise CopyFailed(f"La copia se ha hecho, pero al comprobarla no se podría restaurar: {err}") from err
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _schedule(self) -> bool:
        """At night, when nobody listens to music nor edits. If it was off that night, as soon as it can."""
        days = self.settings.backup_days
        if not days or self.vault is None or time.monotonic() < self.next_look:
            return False
        self.next_look = time.monotonic() + 60
        full = [j for j in self.store.jobs("copy") if j["data"]["type"] == "full"]
        tried = full[0]["created"] if full else 0
        done = next((j["created"] for j in full if j["state"] == "done"), 0)
        now = time.time()

        def day(at: float) -> int:
            return time.localtime(at)[0] * 366 + time.localtime(at)[7]
        if day(tried) == day(now) or done and day(now) - day(done) < days:
            return False
        if time.localtime(now).tm_hour not in NIGHT and (not done or now - done < (days + 1) * 86400):
            return False
        self.store.create_job("copy", "queued", None, "Automática", "Copia completa", {"type": "full"})
        return True

    # --- Restoring

    def where(self, job: dict) -> Path:
        return self.folder / job["id"]

    def _source(self, job: dict):
        source = job["data"]["source"]
        if "vault" in source:
            if self.vault is None:
                raise CannotEdit("copy_gone")
            return restore.VaultSource(self.vault, source["vault"])
        own = "copy" in source
        path = self.store.data_dir / "copies" / f"{source['copy']}.zip" if own else self.where(job) / "copy.zip"
        if not path.is_file():
            raise CannotEdit("copy_gone")
        return restore.ZipSource(path, not own)

    def plan(self, lib, edit: dict, record: dict) -> list[dict]:
        job, listed = self.store.get_job(edit["request"]["job"]), None
        try:
            listed = json.loads((self.where(job) / "batches.json").read_text())[edit["request"]["batch"]]
        except (OSError, ValueError, IndexError) as err:
            raise CannotEdit("copy_gone") from err
        return restore.plan(self.editor, self._source(job), listed, lib, edit, record)

    def read_step(self) -> bool:
        """Checking and comparing. Does not write."""
        job = self.store.next_job("restore", ("checking", "comparing"))
        if job is None:
            return False
        ident = job["id"]
        try:
            if job["state"] == "checking":
                self._check(job)
            else:
                self._compare(job)
        except (Rejected, CopyFailed) as err:
            self.running = None
            self.store.update_job(ident, state="rejected", message=str(err))
            shutil.rmtree(self.where(job), ignore_errors=True)
        except CannotEdit:
            self.running = None
            self.store.update_job(ident, state="rejected", message=STOPS["copy_gone"])
        except (LibraryUnavailable, OSError) as err:
            self.running = None
            log.warning("no se pudo comparar la copia: %s", err)
            self.store.update_job(ident, message="La biblioteca o la carpeta de las copias no están disponibles. Se volverá a intentar",
                                  not_before=time.time() + 30)
        except Exception:
            self.running = None
            log.exception("no se pudo leer la copia")
            self.store.update_job(ident, state="rejected", message="Error inesperado al leer la copia")
        return True

    def _check(self, job: dict) -> None:
        folder, source = self.where(job), self._source(job)
        folder.mkdir(parents=True, exist_ok=True)
        if "vault" in job["data"]["source"]:
            self.vault.require_readable()
            try:
                found = restore.tidy({**copies.read_list(self.vault.root, source.version), "kind": "completa"})
            except (KeyError, TypeError, ValueError) as err:
                raise Rejected(restore.NOT_WHOLE) from err
            (folder / "index.json").write_text(json.dumps(found))
        else:
            limited("mlm.restore", folder, {"what": "zip", "path": str(source.path), "untrusted": source.untrusted})
            found = json.loads((folder / "index.json").read_text())
        self.store.move_job(job["id"], ("checking",), "open", {  # unless somebody has discarded it meanwhile
            "kind": found["kind"], "made": found["created"], "ignored": found.get("ignored", []),
            "songs": len(found["songs"]), "files": len(found["files"])})

    def _compare(self, job: dict) -> None:
        ident, data = job["id"], job["data"]
        if not self.running or self.running[0] != (ident, job["updated_scope"]):
            self.library.require_readable()
            found = json.loads((self.where(job) / "index.json").read_text())
            steps = restore.compare_light(self.library, found, data["scope"], data["only"]) if found["kind"] == "ligera" \
                else restore.compare_full(self.library, self._source(job), found, data["scope"])
            self.running = (ident, job["updated_scope"]), (steps, [], [0])
        steps, out, count = self.running[1]
        until = time.monotonic() + 1  # small files do not deserve a step each
        while time.monotonic() < until:
            try:
                one = next(steps)
            except StopIteration:
                self.running = None
                return self._compared(job, out)
            count[0] += 1
            if one:
                out.append(one)
        self.store.update_job(ident, message=None, data={**data, "progress": {"done": count[0]}})

    def _compared(self, job: dict, out: list[dict]) -> None:
        self.library.require_readable()
        (self.where(job) / "plan.json").write_text(json.dumps(out))
        groups = {k: [e for e in out if e["action"] == k] for k in ("add", "change", "same", "missing", "doubtful", "damaged")}
        found = {k: {"files": len(v), "size": sum(e.get("size", 0) for e in v), "list": [e["path"] for e in v[:restore.SHOWN]]}
                 for k, v in groups.items()}
        found["renamed"] = [[e["was"], e["path"]] for e in out if e.get("was")][:restore.SHOWN]
        self.store.move_job(job["id"], ("comparing",), "ready", {"found": found, "progress": None})

    def write_step(self) -> bool:
        """One part each time, and never two at once."""
        job = self.store.next_job("restore", ("restoring", "undoing"))
        if job is None:
            return False
        edits = self.store.job_edits(job["id"])
        if any(e["state"] in ("queued", "undoing") for e in edits):
            return False
        try:
            (self._undo if job["state"] == "undoing" else self._restore)(job, edits)
        except Exception:
            log.exception("no se pudo seguir con la restauración")
            self._stop(job, "Ha fallado por un error inesperado. El detalle está en el registro de la aplicación")
        return True

    def _prepare(self, job: dict) -> list:
        path = self.where(job) / "batches.json"
        if not path.exists():
            wanted = ("add", "change") if job["data"]["changes"] else ("add",)
            entries = [e for e in json.loads((self.where(job) / "plan.json").read_text()) if e["action"] in wanted]
            new = path.with_suffix(".new")
            new.write_text(json.dumps(restore.batches(entries)))
            os.replace(new, path)
        return json.loads(path.read_text())

    def _restore(self, job: dict, edits: list[dict]) -> None:
        data = job["data"]
        try:
            parts = self._prepare(job)
        except (OSError, ValueError):
            return self._stop(job, STOPS["copy_gone"])
        last = next((e for e in edits if e["id"] == data.get("last")), None)
        if last and last["state"] == "failed":
            if last["reason"] in STOPS:
                return self._stop(job, STOPS[last["reason"]])
            if last["reason"] != "nothing":
                data["bad"] = [*data.get("bad", []), last["id"]]
        n = data["next"]
        if n < len(parts):
            ident = self.store.new_id()
            where = parts[n][0]["path"].rpartition("/")[0] or "Biblioteca"
            with self.store.change() as db:
                self.store.create_edit(ident, job["user"], job["user_name"], where, {"kind": "restore", "job": job["id"], "batch": n, "paths": [e["path"] for e in parts[n]]}, db)
                self.store.update_job(job["id"], db, data={**data, "next": n + 1, "last": ident, "progress": {"done": n, "total": len(parts)}})
            return
        made = [d for e in edits if e["state"] == "done" for d in e["record"].get("details", [])]
        bad, data = data.get("bad", []), {**data, "progress": None}
        text = f"{len(bad)} partes no se han podido restaurar porque algo ha cambiado o está dañado" if bad else None
        with self.store.change() as db:
            self.store.update_job(job["id"], db, state="failed" if bad else "done", message=text, data=data)
            self.store.log(job["user"], job["user_name"], "restored", job["title"],
                           f"{len(made)} archivos. {data['scope'] or 'Toda la copia'}", db, ref=f"restauracion/{job['id']}")
        if any(not before for d in made for before, _ in d["fields"].values()):
            self.store.set_meta("refresh", True)  # to group the albums again as a whole
        if not bad:
            shutil.rmtree(self.where(job), ignore_errors=True)

    def _stop(self, job: dict, text: str) -> None:
        self.store.update_job(job["id"], state="failed", message=text)
        self.store.log(job["user"], job["user_name"], "restore_failed", job["title"], text, ref=f"restauracion/{job['id']}")

    def _undo(self, job: dict, edits: list[dict]) -> None:
        """The last part first, so that the folders are empty at the end."""
        data = job["data"]
        left = [e for e in edits if e["state"] == "done"]
        todo = [e for e in left if e["id"] not in data["tried"]]
        if todo:
            chosen = todo[-1]["id"]
            data["tried"].append(chosen)
            self.store.update_job(job["id"], data=data)
            self.store.request_edit_undo(chosen, *data["undone_by"])
            return
        text = f"{len(left)} partes no se han podido deshacer porque sus archivos han cambiado después" if left else None
        with self.store.change() as db:
            self.store.update_job(job["id"], db, state="done" if left else "undone", message=text, data=data)
            self.store.log(*data["undone_by"], "restore_undone", job["title"], text, db, ref=f"restauracion/{job['id']}")

    # --- What nobody needs any more

    def clean(self) -> None:
        jobs = {j["id"]: j for j in self.store.jobs("restore", 10000)}
        for folder in self.folder.iterdir() if self.folder.is_dir() else []:
            job = jobs.get(folder.name)
            if job and job["state"] in ("restoring", "comparing", "checking") or time.time() - (job["updated"] if job else folder.stat().st_mtime) < (EXPIRY if job else 3600):
                continue
            shutil.rmtree(folder, ignore_errors=True)
            if job and job["state"] in ("open", "ready"):
                self.store.update_job(job["id"], state="expired")
