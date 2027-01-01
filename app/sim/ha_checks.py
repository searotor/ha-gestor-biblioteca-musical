"""Checks in a disposable Home Assistant. Never use it with a real one.

    python sim/ha_checks.py <step>...

Steps: install, update, access, upload, publish, complete, cut, edit, folders, replace, copies, settings, busy, convert, videos, genres, share, unmounted, readonly.
It needs what `docs/PRUEBAS_EN_HA.md` describes.
"""

import asyncio
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parents[0] / "tests"), str(HERE.parents[0])]

import samples  # noqa: E402
from conftest import make_zip  # noqa: E402
from ha_client import URL, Ha  # noqa: E402

SLUG = "local_music_library_manager"
NAS = Path(os.environ.get("MLM_TEST_NAS", "/srv/nas/pruebas"))
VM = os.environ.get("MLM_TEST_VM", "")  # script that runs a command in the virtual machine
MOUNT = dict(name="mlm_pruebas", usage="media", type="cifs", server="10.0.2.2", share="pruebas",
             username="nasuser", password="prueba-nas")
TONES = Path(tempfile.mkdtemp())
failed = []


def check(what, ok, detail=""):
    print(f"{'OK   ' if ok else 'FALLO'} {what} {detail}", flush=True)
    if not ok:
        failed.append(what)


def vm(command: str, sent: str | None = None) -> str:
    return subprocess.run([VM, command], input=sent, capture_output=True, text=True).stdout.strip()


def tree() -> dict:
    return {str(p.relative_to(NAS)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in NAS.rglob("*") if p.is_file()}


async def send(ha: Ha, files: dict[str, bytes], extract=False) -> str:
    _, new = await ha.app_json("POST", "api/uploads")
    for name, content in files.items():
        _, entry = await ha.app_json("POST", f"api/uploads/{new['id']}/files",
                                     json={"name": name, "size": len(content)})
        for at in range(0, len(content), 8 << 20):
            await ha.app_json("POST", f"api/uploads/{new['id']}/files/{entry['file']}?offset={at}",
                              data=content[at:at + (8 << 20)])
    await ha.app_json("POST", f"api/uploads/{new['id']}/finish", json={"extract": extract})
    return new["id"]


async def wait(ha: Ha, ident: str, *states, limit=300) -> dict:
    """The virtual machine has no Internet: MusicBrainz fails several times before waiting."""
    until = time.monotonic() + limit
    while time.monotonic() < until:
        item = (await ha.app_json("GET", f"api/imports/{ident}"))[1]
        if item["state"] in states:
            return item
        await asyncio.sleep(1)
    raise SystemExit(f"FALLO sigue en {item['state']} {item['reason']}")


async def decide(ha: Ha, item: dict, **decision) -> int:
    return (await ha.app_json("POST", f"api/imports/{item['id']}/decide",
                              json={"version": item["version"], **decision}))[0]


async def install(ha: Ha) -> None:
    await ha.supervisor("/store/reload", "post")
    if (await ha.supervisor(f"/store/addons/{SLUG}"))["installed"]:
        await ha.supervisor(f"/addons/{SLUG}/uninstall", "post", remove_config=True)
    await ha.supervisor(f"/store/addons/{SLUG}/install", "post")
    await ha.supervisor(f"/addons/{SLUG}/options", "post",
                        options={"library_path": "/media/mlm_pruebas", "auto_import_threshold": 90,
                                 "max_upload_mb": 2048, "max_files": 500, "undo_days": 90, "lyrics_files": True,
                                 "backup_path": "/media/mlm_copias", "backup_days": 0, "backup_keep": 3}, ingress_panel=True)
    await ha.supervisor(f"/addons/{SLUG}/start", "post")
    await asyncio.sleep(15)
    info = await ha.supervisor(f"/addons/{SLUG}/info")
    check("instalada y en marcha", info["state"] == "started", info["version"])
    check("perfil AppArmor propio", info["apparmor"] == "profile")
    check("sin puertos ni privilegios", not info["network"] and not info["host_network"] and not info["privileged"])
    print("DATO  valoración de seguridad de HA:", info["rating"])


async def space(ha: Ha) -> None:
    """What it takes on the disk, and the conditions that have to be accepted."""
    await ha.open_panel(SLUG)
    before = (await ha.app_json("GET", "api/space"))[1]
    ident = await send(ha, samples.album_files(samples.simple_album(int(time.time())), TONES))
    item = await wait(ha, ident, "waiting", limit=900)
    now = (await ha.app_json("GET", "api/space"))[1]
    check("lo que espera ocupa, y se sabe de quién es", now["parts"]["waiting"] > before["parts"]["waiting"] and sum(p["count"] for p in now["people"]) > sum(p["count"] for p in before["people"]), now["parts"])
    real = int(vm(f"docker exec app_{SLUG} du -sb /data | cut -f1"))
    check("el total es el de verdad", abs(real - now["total"]) < 2 ** 20, f"{real} {now['total']}")
    await decide(ha, item, action="discard")
    await wait(ha, ident, "discarded")
    check("al descartarlo se libera", (await ha.app_json("GET", "api/space"))[1]["parts"]["waiting"] == before["parts"]["waiting"])
    services = (await ha.app_json("GET", "api/services"))[1]
    fanart = next(s for s in services["services"]["covers"] if s["id"] == "fanarttv")
    await ha.app_json("POST", "api/services/key", json={"service": "fanarttv", "key": "clave-inventada-0123456789"})
    choice = {"on": {s["id"]: s["on"] or s["id"] == "fanarttv" for v in services["services"].values() for s in v}, "find": services["find"],
              "order": {k: [s["id"] for s in v] for k, v in services["services"].items()}}
    if not fanart["accepted"]:
        check("fanart.tv no se activa sin aceptar", (await ha.app_json("POST", "api/services", json=choice))[0] == 400)
    check("se aceptan sus condiciones", (await ha.app_json("POST", "api/services/accept", json={"service": "fanarttv", "read": fanart["terms"]}))[0] == 200)
    check("y entonces sí", (await ha.app_json("POST", "api/services", json=choice))[0] == 200)
    await ha.app_json("POST", "api/services/key", json={"service": "fanarttv", "key": None})
    choice["on"]["fanarttv"] = False
    await ha.app_json("POST", "api/services", json=choice)


async def update(ha: Ha) -> None:
    """From the version installed before to this one, keeping its options and data."""
    await ha.supervisor("/store/reload", "post")
    old = await ha.supervisor(f"/addons/{SLUG}/info")
    if old["state"] != "started":
        await ha.supervisor(f"/addons/{SLUG}/start", "post")
        await asyncio.sleep(10)
    await ha.supervisor(f"/store/addons/{SLUG}/update", "post")
    await asyncio.sleep(15)
    info = await ha.supervisor(f"/addons/{SLUG}/info")
    check("actualizada y en marcha", info["state"] == "started" and info["version"] != old["version"],
          f"{old['version']} -> {info['version']}")
    check("conserva las opciones y añade las nuevas", info["options"]["library_path"] == "/media/mlm_pruebas"
          and info["options"]["undo_days"] == 90, info["options"])
    await ha.open_panel(SLUG)
    check("conserva el historial", bool((await ha.app_json("GET", "api/history"))[1]))
    for _ in range(60):
        said = (await ha.app_json("GET", "api/status"))[1]
        if said["latest"] and said["worker"]:
            break
        await asyncio.sleep(1)
    found = (await ha.app_json("GET", "api/albums?order=nuevos"))[1]["albums"]
    check("sabe cuál es el último álbum importado", said["latest"] is not None and any(a["id"] == said["latest"]["id"] and a["added"] == said["latest"]["at"] for a in found), said["latest"])
    check("y desde cuándo está cada uno", len({round(a["added"]) for a in found}) > 1 and [a["added"] for a in found] == sorted((a["added"] for a in found), reverse=True))


async def access(ha: Ha) -> None:
    await ha.open_panel(SLUG)
    print("DATO ", (await ha.app_json("GET", "api/status"))[1])
    async with Ha("normal") as normal:
        await normal.login()
        await normal.open_panel(SLUG)
        await normal.app_json("GET", "api/status")  # the first visit makes the person known
        me = next(p for p in (await ha.app_json("GET", "api/people"))[1] if not p["admin"])
        if me["level"] != "viewer":
            await ha.app_json("POST", "api/people", json={"person": me["id"], "level": "viewer", "before": me["level"]})
        check("un usuario normal consulta", (await normal.app_json("GET", "api/albums"))[0] == 200)
        for headers in ({}, {"X-Remote-User-Groups": "system-admin"}):
            code = (await normal.app_json("POST", "api/uploads", headers=headers))[0]
            check("y no puede subir" + (", ni falsificando el grupo" if headers else ""), code == 403, code)
        async def level(new: str, old: str) -> None:
            check(f"pasa a {new}", (await ha.app_json("POST", "api/people", json={"person": me["id"], "level": new, "before": old}))[0] == 200)
        await level("user", "viewer")
        code, made = await normal.app_json("POST", "api/uploads")
        check("ya puede subir, sin volver a entrar", code == 200, code)
        await normal.app_json("POST", f"api/uploads/{made['id']}/cancel")
        check("pero no mover carpetas ni ver copias", [(await normal.app_json("GET", p))[0] for p in ("api/folders", "api/copies")] == [403, 403])
        await level("manager", "user")
        check("un administrador de la música sí", [(await normal.app_json("GET", p))[0] for p in ("api/folders", "api/copies")] == [200, 200])
        for headers in ({}, {"X-Remote-User-Groups": "system-admin"}):
            code = (await normal.app_json("POST", "api/people", headers=headers, json={"person": me["id"], "level": "manager", "before": "manager"}))[0]
            check("y no cambia permisos" + (", ni falsificando el grupo" if headers else ""), code == 403, code)
        history = (await ha.app_json("GET", "api/history"))[1]
        check("el historial dice quién cambió el permiso", history[0]["action"] == "level" and bool(history[0]["user_name"]), history[0]["detail"])
    address = vm(f"docker inspect --format '{{{{range .NetworkSettings.Networks}}}}{{{{.IPAddress}}}}{{{{end}}}}' app_{SLUG}")
    code = vm(f"docker exec homeassistant curl -s -m 5 -o /dev/null -w '%{{http_code}}' -H 'X-Remote-User-Id: a' "
              f"-H 'X-Remote-User-Groups: system-admin' http://{address}:8099/api/status")
    check("otra aplicación no puede conectarse", code == "403", code)


async def upload(ha: Ha) -> None:
    await ha.open_panel(SLUG)
    before = tree()
    good = samples.album_files(samples.simple_album(1), TONES)
    for what, (files, message) in {
        "ZIP con rutas maliciosas": ({"x.zip": make_zip({"../../fuera.flac": good["01.flac"]})}, "ruta"),
        "ZIP desmedido": ({"x.zip": make_zip(dict.fromkeys(map("{}.flac".format, range(5)), bytes(1 << 30)))}, "grande"),
        "programa disfrazado de audio": ({**good, "03.mp3": b"MZ" + bytes(9999)}, "03.mp3"),
    }.items():
        item = await wait(ha, await send(ha, files), "rejected", "waiting")
        check(f"se rechaza: {what}", item["state"] == "rejected" and message in item["message"], item["message"])
    check("la biblioteca no ha cambiado", tree() == before)


async def publish(ha: Ha) -> None:
    await ha.open_panel(SLUG)
    before = tree()
    n = int(time.time())
    files = samples.album_files(samples.simple_album(n), TONES)
    # Two people at once
    ids = await asyncio.gather(send(ha, files), send(ha, files))
    items = [await wait(ha, i, "waiting", limit=900) for i in ids]
    print("DATO  sin MusicBrainz:", items[0]["reason"])
    for item in items:
        await decide(ha, item, action="as_is")
    items = [await wait(ha, i, "done", "waiting") for i in ids]
    states = sorted((i["state"], i["reason"] or "") for i in items)
    check("dos subidas del mismo álbum: una entra y otra espera", states == [("done", ""), ("waiting", "duplicate")], states)
    after = tree()
    check("lo anterior está igual", {k: after.get(k) for k in before} == before, f"{len(before)} archivos")
    check("el álbum está completo", len(after) == len(before) + len(files))
    held = next(i for i in items if i["state"] == "waiting")
    await decide(ha, held, action="as_is", keep_both=True)
    done = await wait(ha, held["id"], "done", "waiting")
    check("conservar ambos usa otra carpeta", done["state"] == "done", done["folder"])
    for item in (done, await wait(ha, next(i for i in ids if i != held["id"]), "done")):
        await ha.app_json("POST", f"api/imports/{item['id']}/undo", json={"version": item["version"]})
        for _ in range(60):
            if not (NAS / item["folder"]).exists():
                break
            await asyncio.sleep(1)
    check("deshacer deja la biblioteca como estaba", tree() == before and not list(NAS.glob("_mlm-*")))


async def ready(ha: Ha) -> tuple[dict, int]:
    """An album waiting for a person, with files big enough to be caught half way."""
    n, files = int(time.time()), {}
    for track in range(1, 9):
        path = samples.make("flac", TONES / f"big{track}", TONES, seconds=600, title=f"Larga {track}",
                            album=f"Disco {n}", artist="Grupo", albumartist="Grupo", track=track)
        files[f"{track}.flac"] = path.read_bytes()
    item = await wait(ha, await send(ha, files), "waiting", limit=900)
    await ha.login()  # Home Assistant closes connections that are quiet for long
    return item, len(files)


async def complete(ha: Ha) -> None:
    """Add songs to an album of the library, killing the application while it copies them."""
    await ha.open_panel(SLUG)
    n = int(time.time())
    album = samples.simple_album(n, 3)
    small = samples.album_files({**album, "tracks": album["tracks"][:2]}, TONES)
    big = {f"{t}.flac": samples.make("flac", TONES / f"more{t}", TONES, seconds=300, title=f"Larga {t}", track=t,
                                     album=f"Disco {n}", artist="Otro", albumartist=f"Grupo {n % 7}").read_bytes()
           for t in range(2, 7)}  # number 2 is repeated
    first, second = await asyncio.gather(send(ha, small), send(ha, big))
    items = [await wait(ha, i, "waiting", limit=900) for i in (first, second)]
    await ha.login()
    check("ve la otra parte en espera", [p["id"] for p in items[1]["parts"]] == [first])
    await decide(ha, items[0], action="as_is")
    folder = (await wait(ha, first, "done", "waiting"))["folder"]
    before = tree()
    await decide(ha, items[1], action="search")
    item = await wait(ha, second, "waiting", limit=900)
    check("ofrece completar el álbum", [d["path"] for d in item["duplicates"]] == [folder])
    await decide(ha, item, action="complete", path=folder)
    item = await wait(ha, second, "waiting", "done")
    check("avisa de la repetida", item["reason"] == "already_there", [c["with"] for c in (item["clashes"] or {}).get("songs", [])])
    check("sin tocar nada", tree() == before)
    killer = await kill_while_copying()
    await decide(ha, item, action="complete", path=folder, skip=True)
    await asyncio.to_thread(killer.wait, 200)
    await asyncio.sleep(2)
    now = tree()
    check("cortada mientras añadía", bool(list(NAS.glob("_mlm-*"))), f"{len(now) - len(before)} de 4 archivos")
    check("el álbum sigue como estaba", {k: v for k, v in now.items() if not k.startswith("_mlm-")} == before)
    await asyncio.sleep(3)
    await ha.supervisor(f"/addons/{SLUG}/start", "post")
    await asyncio.sleep(10)
    await ha.open_panel(SLUG)
    done = await wait(ha, second, "done", "waiting")
    now = tree()
    check("al volver lo completa", done["state"] == "done" and len(now) == len(before) + 4 and not list(NAS.glob("_mlm-*")),
          sorted(p.name for p in (NAS / folder).iterdir()))
    check("lo anterior está igual", {k: now.get(k) for k in before} == before, f"{len(before)} archivos")
    found = (await ha.app_json("GET", f"api/albums?q=disco%20{n}"))[1]
    print("DATO  en la biblioteca:", json.dumps(found, ensure_ascii=False)[:300])
    await ha.app_json("POST", f"api/imports/{second}/undo", json={"version": done["version"]})
    for _ in range(90):
        if tree() == before:
            break
        await asyncio.sleep(1)
    check("deshacer quita solo lo añadido", tree() == before)


async def kill_while_copying() -> subprocess.Popen:
    """The virtual machine does it, to be in time."""
    killer = subprocess.Popen([VM, f"""
        P=$(docker inspect --format '{{{{.State.Pid}}}}' app_{SLUG})
        until ls -d /mnt/data/supervisor/media/{MOUNT['name']}/_mlm-* >/dev/null 2>&1; do sleep 0.02; done
        sleep 0.3; kill -9 $P"""])
    await asyncio.sleep(4)
    return killer


async def cut(ha: Ha) -> None:
    """Kill the application while it copies."""
    await ha.open_panel(SLUG)
    before, (item, count) = tree(), await ready(ha)
    killer = await kill_while_copying()
    await decide(ha, item, action="as_is")
    await asyncio.to_thread(killer.wait, 200)
    await asyncio.sleep(2)
    now = tree()
    visible = {k: v for k, v in now.items() if not k.startswith("_mlm-")}
    check("cortada durante la copia", bool(list(NAS.glob("_mlm-*"))), f"{len(now) - len(before)} de {count} archivos")
    check("no se ve ningún álbum incompleto", visible == before)
    await asyncio.sleep(3)
    await ha.supervisor(f"/addons/{SLUG}/start", "post")
    await asyncio.sleep(10)
    await ha.open_panel(SLUG)
    done = await wait(ha, item["id"], "done", "waiting")
    check("al volver termina la importación", done["state"] == "done" and not list(NAS.glob("_mlm-*")), done["folder"])
    check("con todos los archivos", len(tree()) == len(before) + count)


async def edited(ha: Ha, ident: str, *states) -> dict:
    for _ in range(300):
        found = (await ha.app_json("GET", f"api/edits/{ident}"))[1]
        if found["state"] in states:
            return found
        await asyncio.sleep(1)
    raise SystemExit(f"FALLO la edición sigue en {found['state']} {found['reason']}")


def hashes(state: dict) -> dict:
    return {k: v[0] for k, v in state.items()}


async def edit(ha: Ha) -> None:
    """Edit a whole album over the share, killing the application while it replaces the files."""
    await ha.open_panel(SLUG)
    n = int(time.time())
    folder = NAS / "Editar" / f"Disco {n}"
    folder.mkdir(parents=True)
    kinds = ["flac", "alac", "aac", "mp3_v24", "mp3_v23", "mp3_v22", "flac", "flac"]
    for t, kind in enumerate(kinds, 1):
        samples.make(kind, folder / f"{t:02d} Tema", TONES, seconds=20, track=t, title=f"Tema {t}",
                     album=f"Disco {n}", artist="Alguien", albumartist="Editar")
    subprocess.run(["chown", "-R", "nasuser", NAS / "Editar"], check=True)
    await ha.app_json("POST", "api/index/refresh")
    for _ in range(120):
        found = (await ha.app_json("GET", f"api/albums?q=disco%20{n}"))[1]["albums"]
        if found:
            break
        await asyncio.sleep(1)
    album, before = found[0]["id"], tree()
    sound = {p.name: samples.pcm_md5(p) for p in folder.iterdir()}

    async def ask(**change) -> dict:
        got = (await ha.app_json("GET", f"api/editable?album={album}"))[1]
        image = (await ha.app_json("POST", "api/images", data=samples.image("blue", "png")))[1]["id"]
        body = {"songs": [{k: s[k] for k in ("path", "version")} for s in got["songs"]], **change,
                "picture": {"scope": {"album": album}, "folders": got["picture"]["folders"], "image": image}}
        code, made = await ha.app_json("POST", "api/edits", json=body)
        check("acepta la edición", code == 200, made)
        return made["id"]
    change = {"fields": {"year": 1987, "genres": "Jazz; Pop", "lyrics": "[00:01.00]Hola"}}

    started = time.monotonic()
    first = await edited(ha, await ask(**change), "done", "failed")
    after = tree()
    check("edita el álbum entero", first["state"] == "done", f"{first['reason']} {first['files']} archivos en {time.monotonic() - started:.0f} s")
    check("con la carátula y las letras", (folder / "cover.jpg").exists() and len(list(folder.glob("*.lrc"))) == 8)
    check("el audio suena igual", all(samples.pcm_md5(folder / f) == m for f, m in sound.items()))
    check("lo demás no se ha tocado", all(after[k] == v for k, v in before.items() if f"Disco {n}/" not in k))
    await ha.app_json("POST", f"api/edits/{first['id']}/undo")
    back = await edited(ha, first["id"], "undone", "done")
    check("deshacer lo deja byte a byte como estaba", back["state"] == "undone" and hashes(tree()) == hashes(before), back["reason"] or "")

    killer = subprocess.Popen([VM, f"""
        cd /mnt/data/supervisor/media/{MOUNT['name']}
        P=$(docker inspect --format '{{{{.State.Pid}}}}' app_{SLUG})
        until ls _mlm-*/0009 >/dev/null 2>&1; do sleep 0.02; done
        while ls _mlm-*/0002 >/dev/null 2>&1; do sleep 0.01; done
        kill -9 $P"""])
    await asyncio.sleep(4)
    ident = await ask(**change)
    await asyncio.to_thread(killer.wait, 300)
    await asyncio.sleep(2)
    now = {k: v for k, v in hashes(tree()).items() if not k.startswith("_mlm-")}
    new = {k for k, v in now.items() if v == hashes(after).get(k) and v != before.get(k, [None])[0]}
    check("cortada a mitad de sustituir", 0 < len(new) < first["files"], f"{len(new)} de {first['files']} cambiados")
    check("ningún archivo dañado", all(v in (before.get(k, [None])[0], hashes(after).get(k)) for k, v in now.items()))
    await asyncio.sleep(3)
    await ha.supervisor(f"/addons/{SLUG}/start", "post")
    await asyncio.sleep(10)
    await ha.open_panel(SLUG)
    done = await edited(ha, ident, "done", "failed")
    check("al volver la termina", done["state"] == "done" and hashes(tree()) == hashes(after) and not list(NAS.glob("_mlm-*")), done["reason"] or "")
    await ha.app_json("POST", f"api/edits/{ident}/undo")
    await edited(ha, ident, "undone")
    check("y también se deshace", hashes(tree()) == hashes(before))


async def placed(ha: Ha, name: str, artist="Carpetas") -> tuple[Path, dict]:
    """An album put in the share by other means, once the application knows it."""
    folder = NAS / artist / name
    folder.mkdir(parents=True)
    for t, kind in enumerate(("flac", "aac", "mp3_v24"), 1):
        samples.make(kind, folder / f"{t:02d} Tema", TONES, seconds=5, track=t, title=f"Tema {t}", album=name,
                     artist=artist, albumartist=artist)
    (folder / "notas.txt").write_text("mías")
    subprocess.run(["chown", "-R", "nasuser", NAS / artist], check=True)
    await ha.app_json("POST", "api/index/refresh")
    return folder, await known(ha, name)


async def known(ha: Ha, name: str, there=True) -> dict | None:
    for _ in range(120):
        found = (await ha.app_json("GET", "api/albums?" + urlencode({"q": name})))[1]["albums"]
        if bool(found) == there:
            return found[0] if found else None
        await asyncio.sleep(1)
    raise SystemExit(f"FALLO {name} no {'aparece' if there else 'desaparece'}")


def rel(path: Path) -> str:
    return str(path.relative_to(NAS))


async def change(ha: Ha, action: str, path: str, to: str | None = None) -> dict:
    asked = {"action": action, "path": path, **({"to": to} if to else {})}
    code, seen = await ha.app_json("GET", "api/folders/look?" + urlencode(asked))
    if code != 200:
        return {"state": "refused", "reason": seen["error"]}
    code, made = await ha.app_json("POST", "api/folders", json={**asked, "version": seen["version"]})
    return await edited(ha, made["id"], "done", "failed") if code == 200 else {"state": "refused", "reason": made["error"]}


async def back(ha: Ha, ident: str) -> str:
    await ha.app_json("POST", f"api/edits/{ident}/undo")
    return (await edited(ha, ident, "undone", "done"))["state"]


async def folders(ha: Ha) -> None:
    await ha.open_panel(SLUG)
    n = int(time.time())
    folder, _ = await placed(ha, f"Disco {n}")
    before, here = hashes(tree()), rel(folder)
    parent = here.rpartition("/")[0]
    for what, to in (("la renombra", f"{parent}/Ñandú & Cía {n}"), ("cambia solo mayúsculas", f"{parent}/DISCO {n}"), ("la mueve a otra", f"Carpeta {n}")):
        done = await change(ha, "move", here, to)
        now = hashes(tree())
        check(what, done["state"] == "done" and now == {k.replace(f"{here}/", f"{to}/"): v for k, v in before.items()}, done["reason"] or "")
        names = os.listdir((NAS / to).parent)
        check("  con el nombre exacto", to.rpartition("/")[2] in names)
        check("  el índice la sigue", (await known(ha, f"disco {n}"))["path"] == to)
        check("  y se deshace", await back(ha, done["id"]) == "undone" and hashes(tree()) == before and folder.name in os.listdir(folder.parent))
    (folder.parent / f"Otra {n}").mkdir()
    subprocess.run(["chown", "nasuser", folder.parent / f"Otra {n}"], check=True)
    done = await change(ha, "move", here, f"{parent}/OTRA {n}")
    check("no la mezcla con otra que ya existe", done["state"] == "refused" and hashes(tree()) == before, done["reason"])
    made = await change(ha, "create", f"Nueva {n}")
    check("crea una carpeta", made["state"] == "done" and (NAS / f"Nueva {n}").is_dir())
    check("y se deshace", await back(ha, made["id"]) == "undone" and not (NAS / f"Nueva {n}").exists())

    done = await change(ha, "delete", here)
    check("la lleva a la papelera", done["state"] == "done" and not folder.exists() and sorted(hashes(tree()).values()) == sorted(before.values()), done["reason"] or "")
    await known(ha, f"disco {n}", there=False)
    await ha.app_json("POST", "api/index/refresh")
    await asyncio.sleep(20)
    await known(ha, f"disco {n}", there=False)
    check("al releer, lo de la papelera no cuenta", True)
    check("la recupera", await back(ha, done["id"]) == "undone" and hashes(tree()) == before and bool(await known(ha, f"disco {n}")))
    await change(ha, "delete", here)
    there = [t for t in (await ha.app_json("GET", "api/trash"))[1] if t["title"] == here]
    code, made = await ha.app_json("POST", "api/trash/empty", json={"entries": [there[0]["entry"]], "files": there[0]["files"]})
    done = await edited(ha, made["id"], "purged", "failed")
    check("vacía solo lo elegido", done["state"] == "purged" and hashes(tree()) == {k: v for k, v in before.items() if not k.startswith(f"{here}/")}, done["reason"] or "")


async def replace(ha: Ha) -> None:
    """Replace an album, killing the application while it copies the new one."""
    await ha.open_panel(SLUG)
    n = int(time.time())
    folder, _ = await placed(ha, f"Disco {n}", "Sustituir")
    before = hashes(tree())
    ident = await send(ha, {f"{t}.flac": samples.make("flac", TONES / f"new{t}", TONES, seconds=600, title=f"Tema {t}", track=t, album=f"Disco {n}",
                                                      artist="Sustituir", albumartist="Sustituir").read_bytes() for t in range(1, 5)})
    item = await wait(ha, ident, "waiting")
    check("avisa del duplicado", [d["path"] for d in item["duplicates"]] == [rel(folder)], item["reason"])
    killer = subprocess.Popen([VM, f"""
        cd /mnt/data/supervisor/media/{MOUNT['name']}
        P=$(docker inspect --format '{{{{.State.Pid}}}}' app_{SLUG})
        until ls _mlm-*/02* >/dev/null 2>&1; do sleep 0.02; done
        kill -9 $P"""])
    await asyncio.sleep(4)
    await decide(ha, item, action="as_is", replace=rel(folder))
    await asyncio.to_thread(killer.wait, 300)
    await asyncio.sleep(2)
    now = hashes(tree())
    check("cortada a mitad, el antiguo está entero", all(now.get(k) == v for k, v in before.items()) and bool(list(NAS.glob("_mlm-*"))))
    await asyncio.sleep(3)
    await ha.supervisor(f"/addons/{SLUG}/start", "post")
    await asyncio.sleep(10)
    await ha.open_panel(SLUG)
    done = await wait(ha, ident, "done", "waiting")
    now = hashes(tree())
    check("al volver, lo sustituye", done["state"] == "done" and len(list(folder.glob("*.flac"))) == 4 and not list(NAS.glob("_mlm-*")), done["reason"] or "")
    check("y el antiguo está entero en la papelera", not [v for v in before.values() if v not in now.values()])
    await ha.app_json("POST", f"api/imports/{ident}/undo", json={"version": done["version"]})
    await wait(ha, ident, "waiting")
    check("deshacer devuelve el antiguo a su sitio", hashes(tree()) == before)


async def settings(ha: Ha) -> None:
    """Which services are used, and that a key never comes back."""
    await ha.open_panel(SLUG)
    now = (await ha.app_json("GET", "api/services"))[1]
    on = [s["name"] for group in now["services"].values() for s in group if s["on"]]
    check("los servicios de siempre, activados", on == ["MusicBrainz", "Cover Art Archive", "LRCLIB"], on)
    key = "clave-inventada-0123456789"
    check("guarda una clave", (await ha.app_json("POST", "api/services/key", json={"service": "fanarttv", "key": key}))[0] == 200)
    seen = "".join([json.dumps((await ha.app_json("GET", p))[1]) for p in ("api/services", "api/status", "api/history")])
    log = vm(f"docker logs app_{SLUG} 2>&1")
    check("la clave no se vuelve a mostrar ni va al registro", key not in seen and key not in log and bool(log))
    code, answer = await ha.app_json("POST", "api/services/check", json={"service": "lrclib"})
    check("comprobar un servicio contesta", code == 200, answer)
    check("borra la clave", (await ha.app_json("POST", "api/services/key", json={"service": "fanarttv", "key": None}))[0] == 200)
    async with Ha("normal") as normal:
        await normal.login()
        await normal.open_panel(SLUG)
        codes = [(await normal.app_json(m, p, **({"json": {}} if m == "POST" else {})))[0] for m, p in (
            ("GET", "api/services"), ("POST", "api/services"), ("POST", "api/services/key"), ("POST", "api/services/check"))]
        check("quien no administra Home Assistant no entra", codes == [403] * 4, codes)


async def busy(ha: Ha) -> None:
    """An album cannot be changed again until what was asked before is saved."""
    await ha.open_panel(SLUG)
    n = int(time.time())
    _, album = await placed(ha, f"Ocupado {n}", "Ocupados")
    got = (await ha.app_json("GET", f"api/editable?album={album['id']}"))[1]
    body = {"songs": [{k: s[k] for k in ("path", "version")} for s in got["songs"]], "fields": {"year": 1987}}
    first, second = await asyncio.gather(*[ha.app_json("POST", "api/edits", json=body) for _ in range(2)])
    codes = sorted((first[0], second[0]))
    refused = first[1] if first[0] == 409 else second[1]
    check("de dos cambios a la vez entra uno", codes == [200, 409] and refused.get("saving", "").startswith("cambio/"), refused)
    pending = (await ha.app_json("GET", "api/pending"))[1]
    print("DATO  en marcha:", pending)
    done = await edited(ha, (first if first[0] == 200 else second)[1]["id"], "done", "failed")
    album = await known(ha, f"Ocupado {n}")
    check("al terminar se libera", done["state"] == "done" and not album["saving"], done["reason"] or "")


async def convert(ha: Ha) -> None:
    """The real ffmpeg of the image, under its AppArmor profile, over the share."""
    await ha.open_panel(SLUG)
    folder = NAS / "Convertir" / f"Disco {int(time.time())}"
    folder.mkdir(parents=True)
    kinds = {"01 Uno.wav": "pcm_s16le", "02 Dos.aiff": "pcm_s24be", "03 Tres.ogg": "libvorbis", "04 Cuatro.opus": "libopus", "05 Cinco.wma": "wmav2", "06 Seis.tta": "tta"}
    for name, codec in kinds.items():
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=20", "-metadata", "artist=Quien suena",
                        "-c:a", codec, folder / name], check=True)
    subprocess.run(["chown", "-R", "nasuser", NAS / "Convertir"], check=True)
    before = hashes(tree())
    await ha.app_json("POST", "api/index/refresh")
    for _ in range(120):
        found = [f for f in (await ha.app_json("GET", "api/formats"))[1]["files"] if f"/{folder.name}/" in f["path"]]
        if len(found) == len(kinds):
            break
        await asyncio.sleep(1)
    check("encuentra los otros formatos", len(found) == len(kinds), [f["suggested"] for f in found])
    async with ha.app("GET", "api/listen?" + urlencode({"path": found[0]["path"]}), headers={"Range": "bytes=0-99"}) as r:
        check("se puede escuchar a trozos", r.status == 206 and len(await r.read()) == 100, r.status)
    code, made = await ha.app_json("POST", "api/conversions", json={"to": "suggested", "files": [{k: f[k] for k in ("path", "version")} for f in found]})
    check("acepta la conversión", code == 200, made)

    async def ended() -> dict:
        for _ in range(300):
            got = (await ha.app_json("GET", f"api/conversions/{made['id']}"))[1]
            if not got["working"]:
                return got
            await asyncio.sleep(1)
        raise SystemExit("FALLO la conversión no termina")
    got = await ended()
    check("convierte todos", got["done"] == len(kinds), [(s["path"][-8:], s["state"], s["reason"], s["message"]) for s in got["songs"] if s["state"] != "done"])
    after = hashes(tree())
    check("los originales y todo lo demás siguen igual", all(after.get(k) == v for k, v in before.items()), f"{len(after) - len(before)} archivos nuevos")
    check("lo que no tenía pérdida suena idéntico", all(s["identical"] for s in got["songs"] if s["lossless"]), [s["identical"] for s in got["songs"]])
    code, _ = await ha.app_json("POST", f"api/conversions/{made['id']}/retire", json={"files": len(kinds)})
    got = await ended()
    check("los originales van a la papelera", code == 200 and got["originals"]["state"] == "done" and not (folder / "01 Uno.wav").exists(), got["originals"])
    await ha.app_json("POST", f"api/conversions/{made['id']}/undo")
    await ended()
    now = {k: v for k, v in hashes(tree()).items() if not k.startswith("_papelera")}
    check("deshacer lo deja byte a byte como estaba", now == {k: v for k, v in before.items() if not k.startswith("_papelera")})


async def videos(ha: Ha) -> None:
    """An album that also has videos: seen by who only looks, edited and undone over the share."""
    await ha.open_panel(SLUG)
    name = f"Vídeos {int(time.time())}"
    folder, _ = await placed(ha, name, "Filmados")
    for file, codecs in {"Gira.mp4": ["libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"], "Extra.mkv": ["libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"]}.items():
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=20:size=640x360:rate=25", "-f", "lavfi", "-i", "sine=duration=20",
                        "-c:v", *codecs, folder / file], check=True)
    subprocess.run(["chown", "-R", "nasuser", folder], check=True)
    before = hashes(tree())
    await ha.app_json("POST", "api/index/refresh")
    for _ in range(120):
        album = await known(ha, name)
        if album and album["videos"] == 2:
            break
        await asyncio.sleep(1)
    check("los vídeos salen en su álbum", album["videos"] == 2, album["videos"])
    shown = (await ha.app_json("GET", f"api/albums/{album['id']}"))[1]
    check("y se sabe cuáles se pueden editar", {s["path"].split("/")[-1]: s["editable"] for s in shown["songs"] if s["video"]} == {"Gira.mp4": True, "Extra.mkv": False})
    check("no salen para convertir", not [f for f in (await ha.app_json("GET", "api/formats"))[1]["files"] if f"/{name}/" in f["path"]])
    async with Ha("normal") as normal:
        await normal.login()
        await normal.open_panel(SLUG)
        me = next(p for p in (await ha.app_json("GET", "api/people"))[1] if not p["admin"])
        if me["level"] != "viewer":
            await ha.app_json("POST", "api/people", json={"person": me["id"], "level": "viewer", "before": me["level"]})
        whole = (folder / "Gira.mp4").read_bytes()
        async with normal.app("GET", "api/listen?" + urlencode({"path": f"{rel(folder)}/Gira.mp4"}), headers={"Range": "bytes=1000-1999"}) as r:
            check("quien consulta puede verlos, a trozos", r.status == 206 and await r.read() == whole[1000:2000], r.status)
        check("pero no crear géneros", (await normal.app_json("POST", "api/genres", json={"name": "No"}))[0] == 403)
    got = (await ha.app_json("GET", f"api/editable?album={album['id']}"))[1]
    check("lo que no se puede editar se dice", [p.split("/")[-1] for p in got["left"]] == ["Extra.mkv"], got["left"])
    code, new = await ha.app_json("POST", "api/edits", json={"songs": [{k: s[k] for k in ("path", "version")} for s in got["songs"]], "fields": {"year": 1991, "genres": "Directo"}})
    done = await edited(ha, new["id"], "done", "failed")
    after = hashes(tree())
    check("se editan canciones y vídeo a la vez", done["state"] == "done" and after[f"{rel(folder)}/Gira.mp4"] != before[f"{rel(folder)}/Gira.mp4"], done["reason"] or "")
    check("el otro vídeo no se toca", after[f"{rel(folder)}/Extra.mkv"] == before[f"{rel(folder)}/Extra.mkv"])
    await ha.app_json("POST", f"api/edits/{new['id']}/undo")
    await edited(ha, new["id"], "undone")
    check("deshacer lo deja byte a byte como estaba", hashes(tree()) == before)


def filmed(target: Path, *codecs: str, seconds=20) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc=duration={seconds}:size=640x360:rate=25", "-f", "lavfi", "-i", f"sine=duration={seconds}",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", *codecs, target], check=True)


async def films(ha: Ha) -> None:
    """The sound of the videos of the library, their extension, and uploading videos."""
    await ha.open_panel(SLUG)
    name = f"Clips {int(time.time())}"
    folder, _ = await placed(ha, name, "Filmados")
    filmed(folder / "03 Copiado.m4v", "-c:a", "aac", "-f", "mp4")
    filmed(folder / "04 Convertido.mkv", "-c:a", "libopus")
    subprocess.run(["chown", "-R", "nasuser", folder], check=True)
    before = hashes(tree())
    await ha.app_json("POST", "api/index/refresh")
    for _ in range(120):
        album = await known(ha, name)
        if album and album["videos"] == 2:
            break
        await asyncio.sleep(1)
    seen = {f["path"].split("/")[-1]: f for f in (await ha.app_json("GET", f"api/videos?album={album['id']}"))[1]["videos"]}
    check("se sabe qué se puede hacer con cada uno", {k: (f["sound"], f["renamable"], f["known"]) for k, f in seen.items()} == {"03 Copiado.m4v": ("copy", True, False), "04 Convertido.mkv": ("convert", False, False)}, list(seen.values()))
    ask = [{k: f[k] for k in ("path", "version")} for f in seen.values()]

    async def ended(ident: str) -> dict:
        for _ in range(200):
            got = (await ha.app_json("GET", f"api/conversions/{ident}"))[1]
            if not got["working"]:
                return got
            await asyncio.sleep(1)
        raise SystemExit("FALLO la extracción no termina")
    _, made = await ha.app_json("POST", "api/conversions", json={"to": "suggested", "videos": True, "files": ask})
    got = await ended(made["id"])
    now = hashes(tree())
    check("se extrae el audio de los dos", [(s["state"], s["identical"]) for s in got["songs"]] == [("done", True), ("done", False)], got["songs"])
    check("los vídeos no cambian", all(now.get(k) == v for k, v in before.items()) and len(now) == len(before) + 2)
    await ha.app_json("POST", f"api/conversions/{made['id']}/undo")
    await ended(made["id"])
    check("deshacer quita solo las canciones creadas", hashes(tree()) == before)
    code, new = await ha.app_json("POST", "api/videos/rename", json={"files": [a for a in ask if a["path"].endswith("m4v")]})
    await edited(ha, new["id"], "done", "failed")
    check("el M4V pasa a MP4", (folder / "03 Copiado.mp4").exists() and not (folder / "03 Copiado.m4v").exists(), code)
    await ha.app_json("POST", f"api/edits/{new['id']}/undo")
    await edited(ha, new["id"], "undone")
    check("y vuelve a M4V", hashes(tree()) == before)
    clip = Path("/tmp/mlm-clip.mp4")
    filmed(clip, "-c:a", "aac")
    ident = await send(ha, {"Concierto.mp4": clip.read_bytes()}, extract=True)
    item = await wait(ha, ident, "waiting", "done", "rejected")
    check("un vídeo suelto queda en espera", (item["state"], item["reason"]) == ("waiting", "only_videos"), item["reason"])
    await ha.app_json("POST", f"api/imports/{ident}/decide", json={"action": "correct", "version": item["version"], "fields": {"albumartist": "Filmados", "album": f"Suelto {name}"}, "each": {}})
    item = await wait(ha, ident, "waiting")
    await decide(ha, item, action="as_is")
    item = await wait(ha, ident, "done", "waiting")
    there = sorted(k.split("/")[-1] for k in tree() if f"Suelto {name}" in k and "." in k.split("/")[-1])
    check("se importa con su audio", there == ["Concierto.m4a", "Concierto.mp4"], there or item["reason"])
    await ha.app_json("POST", f"api/imports/{ident}/undo", json={"version": item["version"]})
    await wait(ha, ident, "waiting")
    check("deshacer lo saca todo", hashes(tree()) == before)


async def repair(ha: Ha) -> None:
    """Songs that cannot be read, over the share: the rest is edited, and they are mended, replaced or taken away."""
    await ha.open_panel(SLUG)
    n = int(time.time())
    folder, place = NAS / "Reparar" / f"Disco {n}", f"Reparar/Disco {n}"
    folder.mkdir(parents=True)

    def song(kind: str, name: str, track: int) -> Path:
        return samples.make(kind, folder / name, TONES, seconds=20, track=track, title=f"Tema {track}", album=f"Disco {n}", artist="Alguien", albumartist="Reparar")
    song("aac", "01 Tema", 1)
    whole = song("aac", "02 Tema", 2)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", whole, "-c", "copy", "-map", "0:a", "-movflags", "+frag_keyframe+empty_moov", "-frag_duration", "500000", "-f", "mp4", str(folder / "x")], check=True)
    (folder / "x").rename(whole)
    song("mp3_v24", "otra", 3).rename(folder / "03 Tema.m4a")
    (folder / "04 Tema.m4a").touch()
    subprocess.run(["chown", "-R", "nasuser", NAS / "Reparar"], check=True)
    await ha.app_json("POST", "api/index/refresh")

    async def broken(path: str | None = None) -> list:
        return [f for f in (await ha.app_json("GET", "api/problems"))[1]["files"] if f["path"].startswith(place) and path in (None, f["path"])]
    for _ in range(300):
        if len(found := await broken()) == 3:
            break
        await asyncio.sleep(1)
    check("encuentra los tres y dice qué les pasa", {f["path"][-11:-4]: f["cause"] for f in found} == {"02 Tema": "structure", "03 Tema": "other_kind", "04 Tema": "empty"}, found)
    before, sound = tree(), {p.name: samples.pcm_md5(p) for p in (folder / "02 Tema.m4a", folder / "03 Tema.m4a")}

    album = (await ha.app_json("GET", f"api/albums?q=disco%20{n}"))[1]["albums"][0]["id"]
    got = (await ha.app_json("GET", f"api/editable?album={album}"))[1]
    code, made = await ha.app_json("POST", "api/edits", json={"songs": [{k: x[k] for k in ("path", "version")} for x in got["songs"]], "fields": {"year": 2005}})
    check("la canción sana se puede editar", len(got["songs"]) == 1 and code == 200 and (await edited(ha, made["id"], "done", "failed"))["state"] == "done", made)
    await back(ha, made["id"])

    async def ready(batch: str) -> dict:
        for _ in range(180):
            if not (now := (await ha.app_json("GET", f"api/repairs/{batch}"))[1])["working"]:
                return now
            await asyncio.sleep(1)
        raise SystemExit("FALLO la reparación no termina")
    code, made = await ha.app_json("POST", "api/repairs", json={"files": [{k: f[k] for k in ("path", "version")} for f in found]})
    batch = await ready(made["id"])
    by = {f["path"][-11:-9]: f for f in batch["files"]}
    check("dice cuáles tienen arreglo", [by[k]["state"] for k in ("02", "03", "04")] == ["ready", "ready", "hopeless"] and by["02"]["same"] is True and by["03"]["identical"], batch)
    check("y no ha cambiado nada", hashes(tree()) == hashes(before))
    status, data = await ha.app_bytes(f"api/repairs/{by['02']['id']}/listen")
    check("se puede escuchar la reparada", status == 200 and len(data) == by["02"]["size"], status)
    code, made = await ha.app_json("POST", f"api/repairs/{made['id']}/accept", json={"files": [by["02"]["id"], by["03"]["id"]], "sure": []})
    edits = made["edits"]
    ends = [(await edited(ha, e, "done", "failed"))["state"] for e in edits]
    check("las pone en su sitio", ends == ["done", "done"] and (folder / "03 Tema.mp3").exists() and not (folder / "03 Tema.m4a").exists(), ends)
    check("suenan igual", samples.pcm_md5(folder / "02 Tema.m4a") == sound["02 Tema.m4a"] and samples.pcm_md5(folder / "03 Tema.mp3") == sound["03 Tema.m4a"])
    check("y ya se pueden editar", len(await broken()) == 1)

    [empty], good = await broken(), (folder / "01 Tema.m4a").read_bytes()
    code, made = await ha.app_json("POST", "api/replacements", json={"file": {k: empty[k] for k in ("path", "version")}, "name": "buena.m4a", "size": len(good)})
    await ha.app_json("POST", f"api/replacements/{made['part']}?offset=0", data=good)
    batch = await ready(made["id"])
    code, made = await ha.app_json("POST", f"api/repairs/{made['id']}/accept", json={"files": [batch["files"][0]["id"]], "sure": [batch["files"][0]["id"]]})
    edits += made["edits"]
    check("sustituye la vacía", (await edited(ha, edits[-1], "done", "failed"))["state"] == "done" and (folder / "04 Tema.m4a").stat().st_size > 1000, made)
    check("no queda ninguna", not await broken())
    ends = [await back(ha, e) for e in reversed(edits)]
    after = hashes(tree())
    check("deshacer devuelve las originales", ends == ["undone"] * 3 and all(after.get(k) == v for k, v in hashes(before).items()) and not (folder / "03 Tema.mp3").exists())


async def changelog(ha: Ha) -> None:
    async with ha.http.get(f"{URL}/api/hassio/addons/{SLUG}/changelog", headers={"Authorization": f"Bearer {ha.token}"}) as r:
        text = await r.text()
        check("Home Assistant enseña el registro de cambios", r.status == 200 and text.count("## 0.1.0.dev") >= 6, r.status)


async def genres(ha: Ha) -> None:
    """One genre changed in several albums, killing the application halfway, and undone in one go."""
    await ha.open_panel(SLUG)
    n = int(time.time())
    old, new = f"Viejo {n}", f"Nuevo {n}"
    check("se crea un género", (await ha.app_json("POST", "api/genres", json={"name": new}))[0] == 200)
    for which in ("primero", "segundo", "tercero"):
        _, album = await placed(ha, f"Género {n} {which}", "Clasificados")
        got = (await ha.app_json("GET", f"api/editable?album={album['id']}"))[1]
        _, made = await ha.app_json("POST", "api/edits", json={"songs": [{k: s[k] for k in ("path", "version")} for s in got["songs"]], "fields": {"genres": f"{old}; Pop"}})
        await edited(ha, made["id"], "done")
    before = hashes(tree())
    body = {"names": [old], "to": new, "confirmed": -1}
    code, asked = await ha.app_json("POST", "api/genres/change", json=body)
    check("antes dice cuántas canciones son", code == 409 and asked["confirm"] > 0, asked)
    _, made = await ha.app_json("POST", "api/genres/change", json={**body, "confirmed": asked["confirm"]})

    async def ended() -> dict:
        for _ in range(300):
            try:
                got = (await ha.app_json("GET", f"api/genres/changes/{made['id']}"))[1]
                if not got["working"]:
                    return got
            except (OSError, ValueError, KeyError, asyncio.TimeoutError):
                pass  # it is starting again
            await asyncio.sleep(1)
        raise SystemExit("FALLO el cambio de género no termina")
    vm(f"docker kill app_{SLUG}")
    await asyncio.sleep(3)
    await ha.supervisor(f"/addons/{SLUG}/start", "post")
    await asyncio.sleep(10)
    await ha.open_panel(SLUG)
    got = await ended()
    check("termina aunque se corte a medias", all(a["state"] == "done" for a in got["albums"]) and len(got["albums"]) == 3, [a["state"] for a in got["albums"]])
    listed = {g["name"]: g for g in (await ha.app_json("GET", "api/genres"))[1]}
    check("el género nuevo sustituye al viejo", old not in listed and listed[new]["albums"] == 3, listed.get(new))
    await ha.app_json("POST", f"api/genres/changes/{made['id']}/undo")
    await ended()
    check("deshacer lo deja byte a byte como estaba", hashes(tree()) == before)


async def job(ha: Ha, path: str, *states) -> dict:
    for _ in range(300):
        found = (await ha.app_json("GET", path))[1]
        found = found if "state" in found else found["copies"][0]
        if found["state"] in states:
            return found
        await asyncio.sleep(1)
    raise SystemExit(f"FALLO sigue en {found['state']} {found['message']}")


async def restored(ha: Ha, source: dict, changes=False, killer=None, **scope) -> dict:
    ident = (await ha.app_json("POST", "api/restores", json=source))[1]["id"]
    if (await job(ha, f"api/restores/{ident}", "open", "rejected"))["state"] == "rejected":
        return {"id": ident, "state": "rejected"}
    await ha.app_json("POST", f"api/restores/{ident}/compare", json={"scope": "", "only": None, **scope})
    found = (await job(ha, f"api/restores/{ident}", "ready"))["found"]
    total = found["add"]["files"] + (found["change"]["files"] if changes else 0)
    kill = await killer() if killer else None
    await ha.app_json("POST", f"api/restores/{ident}/start", json={"changes": changes, "total": total})
    if kill:
        await asyncio.to_thread(kill.wait, 300)
        await asyncio.sleep(5)
        return {"id": ident, "found": found}
    return {"id": ident, "found": found, **await job(ha, f"api/restores/{ident}", "done", "failed")}


async def copies(ha: Ha) -> None:
    """A full copy in another share, losing everything, and getting it back with a cut half way."""
    vault = NAS.parent / "copias"
    mounts = [m["name"] for m in (await ha.supervisor("/mounts"))["mounts"]]
    if "mlm_copias" not in mounts:
        await ha.supervisor("/mounts", "post", **{**MOUNT, "name": "mlm_copias", "share": "copias"})
    await ha.open_panel(SLUG)
    n = int(time.time())
    folder, _ = await placed(ha, f"Disco {n}", "Copias")
    (folder / "cover.jpg").write_bytes(samples.image("teal"))
    for t in range(1, 9):  # big enough to be caught half way
        samples.make("flac", NAS / "Grande" / f"Largo {n}" / f"{t:02d}", TONES, seconds=600, track=t, title=f"Largo {t}",
                     album=f"Largo {n}", artist="Grande", albumartist="Grande")
    subprocess.run(["chown", "-R", "nasuser", NAS], check=True)
    await ha.app_json("POST", "api/index/refresh")
    await known(ha, f"largo {n}")
    before = tree()
    size = (await ha.app_json("GET", "api/copies/size"))[1]
    started = time.monotonic()
    code, made = await ha.app_json("POST", "api/copies", json={"type": "full"})
    done = await job(ha, "api/copies", "done", "failed")
    check("copia completa", done["state"] == "done", f"{done['message'] or ''} {len(before)} archivos, {size['size'] >> 20} MB, {time.monotonic() - started:.0f} s")
    check("la biblioteca no ha cambiado", tree() == before)
    here = {str(p.relative_to(vault / "musica")): hashlib.sha256(p.read_bytes()).hexdigest() for p in (vault / "musica").rglob("*") if p.is_file()}
    kept = {k: v for k, v in hashes(before).items() if not k.startswith("_papelera/")}
    check("y se puede abrir sin la aplicación", here == kept)
    code, made = await ha.app_json("POST", "api/copies", json={"type": "light"})
    done = await job(ha, "api/copies", "done", "failed")
    light = done["id"]
    check("copia ligera", done["state"] == "done", f"{done['size'] >> 10} KB")
    size = (await ha.app_json("GET", "api/copies/size?" + urlencode({"path": rel(folder)})))[1]
    code, data = await ha.app_bytes("api/copies/download?" + urlencode({"path": rel(folder), "part": 1, "version": size["version"]}))
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        check("se descarga un álbum", code == 200 and z.testzip() is None and len(z.namelist()) == 7, f"{len(data) >> 10} KB")

    # Everything is lost. In the test share only.
    aside = NAS.parent / "perdida"
    aside.mkdir()
    for one in NAS.iterdir():
        if one.name != "_papelera":
            one.rename(aside / one.name)
    [version, *_] = (await ha.app_json("GET", "api/copies"))[1]["vault"]["versions"]
    got = await restored(ha, {"vault": version}, killer=kill_while_copying)
    now = {k: v for k, v in hashes(tree()).items() if not k.startswith(("_mlm-", "_papelera/"))}
    check("cortada a mitad, nada dañado", len(now) < len(kept) and all(kept[k] == v for k, v in now.items()), f"{len(now)} de {len(kept)}")
    await ha.supervisor(f"/addons/{SLUG}/start", "post")
    await asyncio.sleep(10)
    await ha.open_panel(SLUG)
    done = await job(ha, f"api/restores/{got['id']}", "done", "failed")
    now = {k: v for k, v in hashes(tree()).items() if not k.startswith("_papelera/")}
    check("al volver, recupera todo con las mismas sumas", done["state"] == "done" and now == kept, done["message"] or "")
    subprocess.run(["rm", "-r", aside], check=True)

    done = await change(ha, "move", f"Grande/Largo {n}", f"Grande/LARGO {n}")
    await ha.app_json("POST", "api/copies", json={"type": "full"})
    asked = await job(ha, "api/copies", "done", "failed")
    if len(kept) >= 20:  # with fewer it does not ask
        check("tras restaurarlo todo, pregunta antes de copiar", asked["state"] == "failed" and "han cambiado" in asked["message"])
        await ha.app_json("POST", "api/copies", json={"type": "full", "force": True})
        await job(ha, "api/copies", "done", "failed")
    kept = {k.replace(f"Largo {n}", f"LARGO {n}"): v for k, v in kept.items()}
    here = {str(p.relative_to(vault / "musica")): hashlib.sha256(p.read_bytes()).hexdigest() for p in (vault / "musica").rglob("*") if p.is_file()}
    check("al cambiar solo mayúsculas, la copia sigue entera", done["state"] == "done" and here == kept)

    album = await known(ha, f"disco {n}")
    songs = (await ha.app_json("GET", f"api/editable?album={album['id']}"))[1]["songs"]
    code, made = await ha.app_json("POST", "api/edits", json={"fields": {"album": "Mal", "lyrics": "Mal"}, "songs": [{k: s[k] for k in ("path", "version")} for s in songs]})
    await edited(ha, made["id"], "done")
    done = await change(ha, "move", rel(folder), f"Copias/Otro nombre {n}")
    got = await restored(ha, {"copy": light}, changes=True)
    now = {k: v for k, v in hashes(tree()).items() if k.startswith(f"Copias/Otro nombre {n}/") and not k.endswith(".lrc")}
    wanted = {k.replace(rel(folder), f"Copias/Otro nombre {n}"): v for k, v in kept.items() if k.startswith(f"{rel(folder)}/")}
    check("la ligera arregla las etiquetas de un álbum renombrado", got["state"] == "done" and now == wanted, got.get("message") or got["found"]["change"]["files"])
    ident = await send_copy(ha, data[:len(data) // 2])
    state = tree()
    check("se rechaza una copia dañada", (await job(ha, f"api/restores/{ident}", "open", "rejected"))["state"] == "rejected" and tree() == state)
    ident = await send_copy(ha, data)
    check("y se admite la entera", (await job(ha, f"api/restores/{ident}", "open", "rejected"))["state"] == "open")


async def send_copy(ha: Ha, data: bytes) -> str:
    _, new = await ha.app_json("POST", "api/uploads")
    _, entry = await ha.app_json("POST", f"api/uploads/{new['id']}/files", json={"name": "copia.zip", "size": len(data)})
    await ha.app_json("POST", f"api/uploads/{new['id']}/files/{entry['file']}?offset=0", data=data)
    return (await ha.app_json("POST", "api/restores", json={"upload": new["id"]}))[1]["id"]


async def share(ha: Ha) -> None:
    """With a real Music Assistant that looks at the same folder: MLM_TEST_MA (address) and MLM_TEST_MA_TOKEN."""
    options = (await ha.supervisor(f"/addons/{SLUG}/info"))["options"]
    changed = {**options, "music_assistant_url": os.environ["MLM_TEST_MA"], "music_assistant_token": os.environ["MLM_TEST_MA_TOKEN"]}
    try:
        await ha.supervisor(f"/addons/{SLUG}/options", "post", options=changed)
        await ha.supervisor(f"/addons/{SLUG}/restart", "post")
        await ha.open_panel(SLUG)
        for _ in range(60):
            try:
                s = (await ha.app_json("GET", "api/status"))[1]
                if s["worker"] and s["index"]:
                    break
            except ValueError:
                pass
            await asyncio.sleep(1)
        albums = (await ha.app_json("GET", "api/albums?limit=100"))[1]["albums"]
        links = {a["id"]: (await ha.app_json("GET", f"api/albums/{a['id']}/share?mark={(await ha.app_json('GET', 'api/albums/' + str(a['id'])))[1]['mark']}")) for a in albums[:20]}
        good = [i for i, (status, _) in links.items() if status == 200]
        check("da enlaces", bool(good), f"{len(good)} de {len(links)}. Los demás: {sorted({b['error'] for s, b in links.values() if s != 200})}")
        album = (await ha.app_json("GET", f"api/albums/{good[0]}"))[1]
        song = album["songs"][0]
        status, body = await ha.app_json("GET", f"api/songs/{song['id']}/share?mark={song['mark']}")
        check("también de una canción", status == 200 and "track%2F" in body["url"], body)
        for _ in range(30):
            said = (await ha.app_json("GET", "api/status"))[1]["ma_genres"]
            if said is not None:
                break
            await asyncio.sleep(1)
        check("mira cómo reparte los géneros", said is not None, said)
        log = vm("docker logs app_local_music_library_manager 2>&1 | tail -200")
        check("sin claves en el registro", os.environ["MLM_TEST_MA_TOKEN"] not in log)
    finally:
        await ha.supervisor(f"/addons/{SLUG}/options", "post", options=options)
        await ha.supervisor(f"/addons/{SLUG}/restart", "post")


async def unmounted(ha: Ha) -> None:
    await ha.open_panel(SLUG)
    before, (item, _) = tree(), await ready(ha)
    await ha.supervisor(f"/mounts/{MOUNT['name']}", "delete")
    await decide(ha, item, action="as_is")
    start = time.monotonic()
    while (state := (await ha.app_json("GET", "api/status"))[1]["library"])["ok"] and time.monotonic() - start < 120:
        await asyncio.sleep(1)
    check("avisa de que no está montada en pocos segundos", not state["ok"] and time.monotonic() - start < 20, f"{state['error']}, a los {time.monotonic() - start:.0f} s")
    await asyncio.sleep(15)
    local = vm(f"find /mnt/data/supervisor/media/{MOUNT['name']} 2>/dev/null | tail -n +2 | wc -l")
    check("no escribe en el disco de HA", local == "0" and tree() == before, local)
    await ha.supervisor("/mounts", "post", **MOUNT)
    done = await wait(ha, item["id"], "done", "waiting")
    check("al volver a montarla, importa", done["state"] == "done")


async def readonly(ha: Ha) -> None:
    await ha.open_panel(SLUG)
    before = tree()
    await ha.supervisor(f"/mounts/{MOUNT['name']}", "delete")
    await ha.supervisor("/mounts", "post", **MOUNT, read_only=True)
    await asyncio.sleep(5)
    await ha.app_json("POST", "api/index/refresh")
    for _ in range(200):
        await asyncio.sleep(1)
        s = (await ha.app_json("GET", "api/status"))[1]
        if not s["indexing"] and not s["refresh"]:
            break
    check("lee la biblioteca en solo lectura", s["library"]["readable"] and not s["library"]["ok"], s["index"])
    check("sin cambiar ningún archivo", tree() == before)
    await ha.supervisor(f"/mounts/{MOUNT['name']}", "delete")
    await ha.supervisor("/mounts", "post", **MOUNT)


async def main() -> None:
    for name in sys.argv[1:]:
        print("---", name, flush=True)
        async with Ha("duena") as ha:
            await ha.login()
            await globals()[name](ha)
    sys.exit(bool(failed))


if __name__ == "__main__":
    asyncio.run(main())
