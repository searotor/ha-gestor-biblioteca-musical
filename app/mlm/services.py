"""Which services are asked, in what order and with which key. Chosen in the application by an administrator.

The keys are kept apart from the rest, in a file of their own: they are never shown again, and
they do not go in the copies nor in the history.
"""

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .store import Store

KINDS = ("metadata", "covers", "lyrics")
# When the conditions of those that have them were read, by a person. With another date they have to be accepted again.
READ = {"fanarttv": "2026-12-30"}


@dataclass(frozen=True)
class Service:
    name: str
    kind: str
    default: bool = False
    needs_key: bool = False


SERVICES = {
    "musicbrainz": Service("MusicBrainz", "metadata", default=True),
    "coverartarchive": Service("Cover Art Archive", "covers", default=True),
    "fanarttv": Service("fanart.tv", "covers", needs_key=True),
    "lrclib": Service("LRCLIB", "lyrics", default=True),
}
KEY = re.compile(r"[A-Za-z0-9._~+/=-]{8,200}")


class Invalid(ValueError):
    """The message is shown to the person."""


class Services:
    def __init__(self, data_dir: Path, store: Store):
        self.file, self.store = Path(data_dir) / "keys.json", store
        if store.meta("services") is None:
            store.set_meta("services", {"on": {}, "order": {}, "find": {"covers": True, "lyrics": True}})

        self._retire()

    def _retire(self) -> None:
        """What is kept of services that are no longer offered, keys included."""
        for one in (self.file.parent / "pace").glob("*"):
            if one.name not in SERVICES:
                one.unlink(missing_ok=True)

        def known(found) -> dict:
            return {k: v for k, v in found.items() if k in SERVICES} if isinstance(found, dict) else {}
        kept, terms, keys = self.store.meta("services"), self.store.meta("terms") or {}, self._kept_keys()
        listed = [i for order in kept.get("order", {}).values() for i in order]
        if all(i in SERVICES for i in (*kept.get("on", {}), *listed, *terms, *keys)):
            return
        with self.store.change() as db:  # both processes start at the same time
            for name in ("services", "terms"):
                if not (row := db.execute("SELECT value FROM meta WHERE key=?", [name]).fetchone()):
                    continue
                now = json.loads(row[0])
                now = known(now) if name == "terms" else {**now, "on": known(now.get("on", {})), "order": {
                    k: [i for i in v if i in SERVICES] for k, v in now.get("order", {}).items()}}
                db.execute("UPDATE meta SET value=? WHERE key=?", [json.dumps(now), name])
            self._save_keys(known(self._kept_keys()))

    def accepted(self, ident: str) -> bool:
        return ident not in READ or (self.store.meta("terms") or {}).get(ident) == READ[ident]

    def pending(self) -> list[str]:
        """Those in use from before their conditions were asked for, or whose conditions have been read again."""
        return [SERVICES[i].name for kind in KINDS for i in self.order(kind) if not self.accepted(i)]

    def accept(self, ident: str, read: str) -> None:
        if ident not in READ or read != READ[ident]:
            raise Invalid("Las condiciones han cambiado. Vuelve a abrir la configuración")
        self.store.set_meta("terms", {**(self.store.meta("terms") or {}), ident: read})

    def _chosen(self) -> tuple[dict, dict, dict]:
        kept = self.store.meta("services") or {}
        on = {i: bool(kept.get("on", {}).get(i, s.default)) for i, s in SERVICES.items()}
        order = {}
        for kind in KINDS:
            mine = [i for i, s in SERVICES.items() if s.kind == kind]
            before = [i for i in kept.get("order", {}).get(kind, []) if i in mine]
            order[kind] = [*before, *(i for i in mine if i not in before)]
        find = {k: bool(kept.get("find", {}).get(k, True)) for k in ("covers", "lyrics")}
        return on, order, find

    # --- For whoever asks

    def order(self, kind: str) -> list[str]:
        """Those that can be used now, first the preferred one."""
        on, order, _ = self._chosen()
        keys = self._keys()
        return [i for i in order[kind] if on[i] and (i in keys or not SERVICES[i].needs_key)]

    def finds(self, kind: str) -> bool:
        """Whether what an upload lacks is looked for without asking."""
        return self._chosen()[2][kind]

    # --- For whoever chooses

    def shown(self) -> dict:
        on, order, find = self._chosen()
        keys = self._keys()
        return {"find": find, "services": {kind: [
            {"id": i, "name": SERVICES[i].name, "on": on[i], "needs_key": SERVICES[i].needs_key, "has_key": i in keys,
             "terms": READ.get(i), "accepted": self.accepted(i)} for i in order[kind]] for kind in KINDS}}

    def choose(self, wanted: dict) -> list[str]:
        """Save it. Returns what has changed, to write it down."""
        on, order, find = wanted.get("on"), wanted.get("order"), wanted.get("find")
        if not all(isinstance(x, dict) for x in (on, order, find)) or set(on) != set(SERVICES) or set(find) != {"covers", "lyrics"} \
                or any(type(v) is not bool for v in (*on.values(), *find.values())) or set(order) != set(KINDS) \
                or any(not isinstance(v, list) or any(not isinstance(i, str) for i in v)
                       or sorted(v) != sorted(i for i, s in SERVICES.items() if s.kind == k) for k, v in order.items()):
            raise Invalid("Petición no válida")
        keys = self._keys()
        if lacking := next((s.name for i, s in SERVICES.items() if on[i] and s.needs_key and i not in keys), None):
            raise Invalid(f"Para activar {lacking} hace falta su clave")
        was_on, was_order, was_find = self._chosen()
        if not_yet := next((s.name for i, s in SERVICES.items() if on[i] and not was_on[i] and not self.accepted(i)), None):
            raise Invalid(f"Antes de activar {not_yet} hay que aceptar sus condiciones")
        self.store.set_meta("services", {"on": on, "order": order, "find": find})
        names = {"covers": "carátulas", "lyrics": "letras"}
        return [*(f"{s.name}: {'activado' if on[i] else 'desactivado'}" for i, s in SERVICES.items() if on[i] != was_on[i]),
                *(f"Prioridad: {', '.join(SERVICES[i].name for i in order[k])}" for k in KINDS if order[k] != was_order[k]),
                *(f"Buscar {names[k]} al importar: {'sí' if find[k] else 'no'}" for k in find if find[k] != was_find[k])]

    # --- Keys

    def _kept_keys(self) -> dict:
        try:
            found = json.loads(self.file.read_text())
        except (OSError, ValueError):
            return {}
        return found if isinstance(found, dict) else {}

    def _keys(self) -> dict[str, str]:
        return {k: v for k, v in self._kept_keys().items() if k in SERVICES and isinstance(v, str) and KEY.fullmatch(v)}

    def _save_keys(self, keys: dict) -> None:
        temp = self.file.with_suffix(".new")
        temp.unlink(missing_ok=True)
        with open(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            json.dump({k: v for k, v in keys.items() if v}, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, self.file)

    def key(self, ident: str) -> str | None:
        return self._keys().get(ident)

    def set_key(self, ident: str, key: str | None) -> None:
        if ident not in SERVICES or not SERVICES[ident].needs_key:
            raise Invalid("Ese servicio no usa clave")
        if key is not None and not KEY.fullmatch(key):
            raise Invalid("Esa clave no tiene la forma esperada. Cópiala otra vez, sin espacios")
        self._save_keys({**self._keys(), ident: key})
        if key is None:
            kept = self.store.meta("services")
            self.store.set_meta("services", {**kept, "on": {**kept.get("on", {}), ident: False}})
