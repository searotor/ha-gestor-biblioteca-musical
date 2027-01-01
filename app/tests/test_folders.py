"""Folders, the trash and replacing an album: nothing is lost or written over, and all can be undone.

Everything happens inside the temporary folder of each test. The tests that try to leave the
trash have deleting replaced by something that only takes note.
"""

import hashlib
import os
import shutil

import pytest

import samples
from conftest import names, tree_state
from mlm import folders, guard, index, songs


def contents(root):
    """Files with what they have inside, and folders."""
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None for p in root.rglob("*")}


def kept(root):
    """Every file, wherever it is now."""
    return sorted(hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file())


def ask(bench, action, path, to=None):
    seen = folders.look(bench.library, bench.data_dir, action, path, to)
    ident = bench.store.new_id()
    bench.store.create_edit(ident, "u1", "Persona", path, {
        "kind": "folder", "action": action, "path": path, "to": to, "version": seen["version"]})
    return ident


def act(bench, *args):
    ident = ask(bench, *args)
    bench.run()
    return bench.store.get_edit(ident)


def undo(bench, ident):
    assert bench.store.request_edit_undo(ident, "u2", "Otra")
    bench.run()
    return bench.store.get_edit(ident)


def purge(bench, *entries):
    ident = bench.store.new_id()
    bench.store.create_edit(ident, "u1", "Persona", "Papelera", {
        "kind": "folder", "action": "purge", "entries": list(entries), "files": 1})
    bench.run()
    return bench.store.get_edit(ident)


def indexed(bench):
    return sorted(s["path"] for a in index.albums(bench.data_dir) for s in index.album(bench.data_dir, a["id"])["songs"])


@pytest.fixture
def two(bench, root):
    bench.import_as_is(samples.simple_album(1))
    bench.import_as_is(samples.simple_album(2))
    (root / "Grupo 1/Disco 1/notas.txt").write_text("mías")
    return bench


CASES = [("create", "Grupo 1/Directos"), ("move", "Grupo 1/Disco 1", "Grupo 1/Otro nombre"),
         ("move", "Grupo 1/Disco 1", "Grupo 2/Disco 1"), ("move", "Grupo 1", "Los uno"),
         ("move", "Grupo 1/Disco 1", "Grupo 1/DISCO 1"), ("delete", "Grupo 1/Disco 1"), ("delete", "Grupo 1")]


@pytest.mark.parametrize("case", CASES, ids=" ".join)
def test_do_and_undo(case, two, root):
    before, files, known = contents(root), kept(root), indexed(two)
    done = act(two, *case)
    assert done["state"] == "done", done
    assert kept(root) == files
    assert (root / case[1]).exists() == (case[0] == "create")
    assert indexed(two) == [n for n in names(root) if n.endswith(".flac") and not n.startswith("_papelera/")]
    assert not two.store.pending()
    log = two.store.history()[0]
    assert log["ref"] == f"cambio/{done['id']}"
    assert log["action"] == {"create": "folder_created", "move": "folder_moved", "delete": "trashed"}[case[0]]
    assert undo(two, done["id"])["state"] == "undone"
    assert contents(root) == before and indexed(two) == known


@pytest.mark.parametrize("undoing", [False, True])
@pytest.mark.parametrize("case", CASES[1:], ids=" ".join)
def test_power_cut_at_any_moment(case, undoing, two, root):
    before, files, known = contents(root), kept(root), indexed(two)
    ident, n = ask(two, *case), 0
    if undoing:
        two.run()
        assert two.store.request_edit_undo(ident, "u1", "P")
    while two.crash_at(n):  # each run goes one step further, over what the last one left
        assert kept(root) == files, n
        n += 1
    assert n >= 3
    assert kept(root) == files and not [p for p in root.iterdir() if p.name.startswith("_mlm-")]
    if not undoing:
        assert two.store.get_edit(ident)["state"] == "done"
        undo(two, ident)
    assert contents(root) == before and indexed(two) == known and two.store.get_edit(ident)["state"] == "undone"


def test_empty_folder_is_deleted_and_comes_back(two, root):
    (root / "Vacía/Dentro").mkdir(parents=True)
    done = act(two, "delete", "Vacía")
    assert done["state"] == "done" and not (root / "Vacía").exists() and not (root / "_papelera").exists()
    undo(two, done["id"])
    assert (root / "Vacía/Dentro").is_dir()


# --- Never over something else ----------------------------------------------------------------------------

@pytest.mark.parametrize("args", [
    ("move", "Grupo 1/Disco 1", "Grupo 2/Disco 2"), ("move", "Grupo 1/Disco 1", "Grupo 2/disco 2"), ("move", "Grupo 1", "grupo 2"),
    ("move", "Grupo 1", "Grupo 1/Dentro"), ("move", "Grupo 1", "Grupo 1/Disco 1/Dentro"), ("move", "Grupo 1", "Grupo 1"),
    ("move", "Grupo 1", ""), ("move", "Grupo 1", "No existe/Grupo 1"), ("move", "", "Grupo 3"), ("delete", ""),
    ("create", "Grupo 1"), ("create", "GRUPO 1"), ("create", ""), ("create", "a:b"), ("create", "_oculta"), ("create", ".oculta"),
    ("create", "con"), ("create", "punto."), ("create", " espacio"), ("create", "../fuera"), ("move", "Grupo 1", "../fuera"),
    ("move", "../library/Grupo 1", "x"), ("delete", "../library/Grupo 1"), ("delete", "Grupo 1/Disco 1/notas.txt"),
    ("delete", "enlace"), ("move", "Grupo 1", "enlace/x"), ("delete", "_papelera"), ("move", "Grupo 1", "_papelera/x"),
    ("create", "_papelera/x"), ("delete", "_mlm-abc"),
], ids=str)
def test_what_is_refused(args, two, root, tmp_path):
    """The preview only reads, and says no."""
    (tmp_path / "ajeno").mkdir()
    (root / "enlace").symlink_to(tmp_path / "ajeno")
    for name in ("_papelera", "_mlm-abc"):
        (root / name).mkdir()
    before = tree_state(root)
    with pytest.raises(songs.Invalid):
        folders.look(two.library, two.data_dir, *args)
    assert tree_state(root) == before


def test_something_appears_at_the_destination(two, root):
    ident = ask(two, "move", "Grupo 1/Disco 1", "Grupo 1/Nuevo")
    (root / "Grupo 1/Nuevo").mkdir()
    before = contents(root)
    two.run()
    edit = two.store.get_edit(ident)
    assert (edit["state"], edit["reason"]) == ("failed", "invalid") and contents(root) == before


def test_something_appears_at_the_last_moment(two, root, monkeypatch):
    ident = ask(two, "move", "Grupo 1/Disco 1", "Grupo 1/Nuevo")
    monkeypatch.setattr(guard, "checkpoint",
                        lambda name: name == "rename" and (root / "Grupo 1/Nuevo").mkdir(exist_ok=True))
    before = contents(root)
    two.run()
    edit = two.store.get_edit(ident)
    assert (edit["state"], edit["reason"]) == ("failed", "occupied")
    assert contents(root) == {**before, "Grupo 1/Nuevo": None}


def test_content_changes_after_the_preview(two, root):
    ident = ask(two, "delete", "Grupo 1/Disco 1")
    (root / "Grupo 1/Disco 1/nuevo.txt").write_text("x")
    before = contents(root)
    two.run()
    assert two.store.get_edit(ident)["reason"] == "changed_folder" and contents(root) == before


@pytest.mark.parametrize("case", [CASES[1], CASES[3], CASES[5]], ids=" ".join)
def test_undo_does_not_write_over_what_is_there_now(case, two, root):
    done = act(two, *case)
    (root / case[1]).mkdir()
    (root / case[1] / "otra.txt").write_text("x")
    before = contents(root)
    after = undo(two, done["id"])
    assert (after["state"], after["reason"]) == ("done", "occupied") and contents(root) == before


def test_a_new_folder_with_something_inside_stays(two, root):
    done = act(two, "create", "Nueva")
    (root / "Nueva/x.txt").write_text("x")
    after = undo(two, done["id"])
    assert (after["state"], after["reason"]) == ("done", "not_empty") and (root / "Nueva/x.txt").exists()


def test_undo_when_the_artist_folder_is_gone(two, root):
    before = contents(root)
    done = act(two, "delete", "Grupo 1/Disco 1")
    act(two, "delete", "Grupo 1")
    assert not (root / "Grupo 1").exists()
    assert undo(two, done["id"])["state"] == "undone"
    assert {k: v for k, v in contents(root).items() if not k.startswith("_papelera")} == before


@pytest.mark.parametrize("failing", ["rename", "mkdir"])
def test_without_permission_all_stays_as_it_was(failing, two, root, monkeypatch):
    before = contents(root)
    ident = ask(two, "delete", "Grupo 1/Disco 1")

    def deny(name):
        if name == failing and two.store.pending() and "returning" not in two.store.pending()[0][1]:
            raise PermissionError(13, "no")
    monkeypatch.setattr(guard, "checkpoint", deny)
    two.run()
    edit = two.store.get_edit(ident)
    assert (edit["state"], edit["reason"]) == ("failed", "not_allowed")
    assert contents(root) == before and not two.store.pending()


def test_nothing_is_written_without_library(two, root):
    ident = ask(two, "move", "Grupo 1", "Otro")
    away = root.with_name("away")
    os.rename(root, away)
    two.run()
    assert not root.exists() and (away / "Grupo 1").is_dir() and two.store.get_edit(ident)["state"] == "queued"


# --- The trash --------------------------------------------------------------------------------------------

def test_trash_is_not_part_of_the_library_and_only_empties_when_asked(two, root):
    first, second = act(two, "delete", "Grupo 1/Disco 1"), act(two, "delete", "Grupo 2/Disco 2")
    two.store.set_meta("refresh", True)
    two.run()
    assert indexed(two) == [] and "_papelera" not in folders.listing(two.library, "")["folders"]
    two.store.expire_edits(-1)
    there = {t["title"]: t for t in folders.trash(two.library, two.store)}
    assert there["Grupo 1/Disco 1"]["files"] == 3 and there["Grupo 1/Disco 1"]["edit"] == first["id"]
    done = purge(two, there["Grupo 1/Disco 1"]["entry"])
    assert done["state"] == "purged" and two.store.get_edit(first["id"])["state"] == "purged"
    assert not two.store.request_edit_undo(first["id"], "u", "P")
    assert [t["title"] for t in folders.trash(two.library, two.store)] == ["Grupo 2/Disco 2"]
    assert undo(two, second["id"])["state"] == "undone" and (root / "Grupo 2/Disco 2").is_dir()


@pytest.fixture
def no_deleting(monkeypatch):
    asked = []
    monkeypatch.setattr(shutil, "rmtree", lambda path, *a, **kw: asked.append(path))
    return asked


@pytest.mark.parametrize("entry", ["..", ".", "", "a/b", "../Grupo 1"])
def test_emptying_never_leaves_the_trash(entry, two, no_deleting):
    """The name is rejected before trying to delete anything."""
    with two.library.opened() as lib, pytest.raises(guard.UnsafePath):
        lib.remove_from_trash(entry)
    assert no_deleting == []


def test_emptying_does_not_follow_links(two, root, tmp_path):
    (tmp_path / "ajeno").mkdir()
    (tmp_path / "ajeno/x").write_text("x")
    (root / "_papelera/uno").mkdir(parents=True)
    (root / "_papelera/uno/enlace").symlink_to(tmp_path / "ajeno")
    (root / "_papelera/dos").symlink_to(tmp_path / "ajeno")
    assert {t["entry"]: t["files"] for t in folders.trash(two.library, two.store)}["dos"] == 1
    purge(two, "uno", "dos")
    assert (tmp_path / "ajeno/x").exists() and not list((root / "_papelera").iterdir())


# --- Replacing --------------------------------------------------------------------------------------------

def better(bench):
    """The same album again, waiting because it is already there."""
    ident = bench.upload_album(samples.simple_album(1, 3))
    bench.run()
    item = bench.get(ident)
    assert item["state"] == "waiting" and [d["path"] for d in item["data"]["duplicates"]] == ["Grupo 1/Disco 1"]
    return ident


def undo_import(bench, ident):
    assert bench.store.request_undo(ident, bench.get(ident)["version"], "u1", "P")


def test_replace_and_go_back(two, root):
    before, known = contents(root), indexed(two)
    ident = better(two)
    two.decide(ident, action="as_is", replace="Grupo 1/Disco 1")
    two.run()
    assert two.get(ident)["state"] == "done", two.get(ident)
    now = [n for n in names(root) if n.startswith("Grupo 1/")]
    assert len(now) == 3 and set(now) <= set(indexed(two)) and len(indexed(two)) == 5
    [old] = folders.trash(two.library, two.store)
    assert old["files"] == 3 and {h["action"] for h in two.store.history()[:2]} == {"imported", "trashed"}
    # The old one cannot come back while the new one is in its place.
    assert undo(two, old["edit"])["reason"] == "occupied"
    undo_import(two, ident)
    two.run()
    assert contents(root) == before and indexed(two) == known
    assert two.store.get_edit(old["edit"])["state"] == "undone" and two.get(ident)["state"] == "waiting"


@pytest.mark.parametrize("undoing", [False, True])
def test_power_cut_while_replacing(undoing, two, root):
    before, files = contents(root), kept(root)
    ident, n = better(two), 0
    two.decide(ident, action="as_is", replace="Grupo 1/Disco 1")
    if undoing:
        two.run()
        undo_import(two, ident)
    while two.crash_at(n):
        now = kept(root)
        assert all(now.count(f) >= files.count(f) for f in files), n
        n += 1
    assert n > 8 and not [p for p in root.iterdir() if p.name.startswith("_mlm-")] and not two.store.pending()
    if undoing:
        assert contents(root) == before
    else:
        assert two.get(ident)["state"] == "done" and len(folders.trash(two.library, two.store)) == 1
        assert len(indexed(two)) == 5


def test_undo_the_replacement_with_something_else_in_the_folder(two, root):
    """The old one stays in the trash: it is never mixed with what somebody left there."""
    ident = better(two)
    two.decide(ident, action="as_is", replace="Grupo 1/Disco 1")
    two.run()
    (root / "Grupo 1/Disco 1/mío.txt").write_text("x")
    undo_import(two, ident)
    two.run()
    assert [n for n in names(root) if n.startswith("Grupo 1/")] == ["Grupo 1/Disco 1/mío.txt"]
    assert folders.trash(two.library, two.store)[0]["files"] == 3 and two.get(ident)["state"] == "waiting"


def test_undo_the_replacement_after_emptying_the_trash(two, root):
    ident = better(two)
    two.decide(ident, action="as_is", replace="Grupo 1/Disco 1")
    two.run()
    purge(two, folders.trash(two.library, two.store)[0]["entry"])
    undo_import(two, ident)
    two.run()
    assert two.get(ident)["state"] == "waiting" and not (root / "Grupo 1/Disco 1").exists() and len(indexed(two)) == 2


def test_only_what_was_on_the_screen_can_be_replaced(two):
    ident = better(two)
    decision = {"action": "as_is", "replace": "Grupo 2/Disco 2"}
    assert not two.store.decide(ident, two.get(ident)["version"], decision, "u1", "P")


def test_a_folder_with_another_album_is_not_replaced(two, root, sample):
    sample("flac", "Grupo 1/Disco 1/Extra/01", album="Otro distinto")
    two.store.set_meta("refresh", True)
    two.run()
    ident = better(two)
    before = contents(root)
    two.decide(ident, action="as_is", replace="Grupo 1/Disco 1")
    two.run()
    assert two.get(ident)["reason"] == "shared_folder" and contents(root) == before


def test_loose_songs_of_the_artist_are_replaced(bench, root, tones):
    (root / "Grupo 1").mkdir()
    for name, data in samples.album_files(samples.simple_album(1), tones).items():
        (root / "Grupo 1" / name).write_bytes(data)
    bench.run()
    before = contents(root)
    ident = bench.upload_album(samples.simple_album(1, 3))
    bench.run()
    bench.decide(ident, action="as_is", replace="Grupo 1")
    bench.run()
    assert bench.get(ident)["state"] == "done", bench.get(ident)
    assert len([n for n in names(root) if n.startswith("Grupo 1/Disco 1/")]) == 3
    undo_import(bench, ident)
    bench.run()
    assert contents(root) == before


# --- With what was done before ----------------------------------------------------------------------------

def test_older_changes_can_be_undone_once_the_folder_is_back(bench, root):
    """An edit and an import remember where the files were. Meanwhile nothing is touched."""
    first = bench.import_as_is(samples.simple_album(1))
    imported = contents(root)
    edited = bench.store.new_id()
    paths = [n for n in names(root) if n.endswith(".flac")]
    bench.store.create_edit(edited, "u1", "P", "x", {"fields": {"year": 1999}, "songs": [
        {"path": p, "version": songs.read(bench.library, p)["version"]} for p in paths]})
    bench.run()
    moved = act(bench, "move", "Grupo 1/Disco 1", "Otro")
    before = contents(root)
    after = undo(bench, edited)
    assert after["state"] == "done" and after["reason"] == "changed_since" and contents(root) == before
    undo_import(bench, first)
    bench.run()
    assert (bench.get(first)["state"], bench.get(first)["reason"]) == ("done", "changed_since") and contents(root) == before
    assert undo(bench, moved["id"])["state"] == undo(bench, edited)["state"] == "undone" and contents(root) == imported
    undo_import(bench, first)
    bench.run()
    assert bench.get(first)["state"] == "waiting" and names(root) == []


def test_emptying_that_fails_half_way_can_be_repeated(two, root, monkeypatch):
    act(two, "delete", "Grupo 1/Disco 1")
    [there] = folders.trash(two.library, two.store)
    with monkeypatch.context() as m:
        m.setattr(shutil, "rmtree", lambda *a, **kw: (_ for _ in ()).throw(PermissionError(13, "no")))
        assert purge(two, there["entry"])["reason"] == "not_emptied"
    assert purge(two, there["entry"])["state"] == "purged" and folders.trash(two.library, two.store) == []
