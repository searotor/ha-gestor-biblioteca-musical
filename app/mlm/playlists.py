"""The playlists of Music Assistant, after moving folders: each entry is the path of a song.

What each playlist has to have is worked out once and kept. So it does not matter if it is cut half way,
and two folders that exchange their names are not mixed up. An entry is only taken out once the new one is there.
"""

import asyncio
import logging
import time
from collections import Counter

from . import index

log = logging.getLogger("mlm.ma")
MAX_PLAYLISTS = 1000
TRIES, PAUSE = 5, 600  # for what Music Assistant does not find
ONE_BY_ONE = 50
STARTING = (5, 12)  # seconds, and times


class Failed(Exception):
    """The message is shown to the person."""


def after(path: str, moves: list[tuple[str, str]]) -> str:
    """Where a song of the library is now."""
    for old, new in moves:
        if path.startswith(f"{old}/"):
            path = new + path[len(old):]
    return path


def prefix_of(items: list[str], known: set[str], moves: list[tuple[str, str]]) -> str | None:
    """Music Assistant may look at a folder that has the library inside, so its paths may be longer. None: it is not our library."""
    votes = Counter()
    for item in items:
        at = 0
        while at >= 0:
            rest = item[at:]
            if rest in known or after(rest, moves) in known:
                votes[item[:at]] += 1
                break
            at = item.find("/", at) + 1 or -1
    return min(votes, key=lambda p: (-votes[p], len(p))) if votes else None


def plan(old: list[dict], now: list[tuple[str, str]], moved) -> list[dict]:
    """Each song of the playlist, in order: where it has to be (`to`) and what stood for it before (`was`).

    `old`: what was already planned and has not been finished. `moved`: gives the new place of an entry."""
    items = [{"was": list(i["was"]), "to": tuple(i["to"])} for i in old]
    known = {e for i in items for e in (i["to"], *map(tuple, i["was"]))}
    at = 0
    for entry in now:
        if entry in known:
            at = next(n for n, i in enumerate(items) if entry == i["to"] or list(entry) in [list(w) for w in i["was"]]) + 1
        else:
            items.insert(at, {"was": [], "to": entry})
            at += 1
    out = {}
    for i in items:
        to = moved(i["to"])
        was = [*i["was"], *([i["to"]] if to != i["to"] else [])]
        out.setdefault(to, []).extend(was)
    return [{"was": [list(w) for w in was], "to": list(to)} for to, was in out.items()]


def ordered(now: list[tuple[str, str]], items: list[dict]) -> list[tuple[int, int]]:
    """The steps (from, to) that leave the moved songs where they were. The rest are not touched."""
    now, steps, before = list(now), [], None
    for i in items:
        one = tuple(i["to"])
        if one not in now:
            continue
        at = now.index(one)
        if i["was"]:
            place = now.index(before) + 1 if before else 0
            if at != place:
                now.pop(at)
                place -= at < place
                now.insert(place, one)
                steps.append((at + 1, place + 1))
        before = one
    return steps


class Playlists:
    def __init__(self, client):
        self.client, self.store = client, client.store

    async def note(self, sources: list[str], moves_since) -> None:
        """Works out what has to change after the last moves, and leaves it written."""
        seen, kept = (self.store.meta("ma_lists") or {}).get("seen"), (self.store.meta("ma_lists") or {}).get("plans", {})
        for _ in range(3):
            last, moves = await asyncio.to_thread(moves_since, seen)
            if not moves or await self._plan(kept, sources, moves, lambda: moves_since(seen)[1] == moves):
                return await self._keep(last, kept)
        raise Failed("Se siguen moviendo carpetas. Se avisará a Music Assistant después")

    async def _plan(self, kept: dict, sources: list[str], moves: list, still) -> bool:
        """False if something else has been moved while Music Assistant answered: what was read is of no use."""
        entries, unread = {}, []
        for p in await self.client.ask("music/playlists/library_items", limit=MAX_PLAYLISTS):
            if p.get("is_editable") and any(m.get("provider_domain") == "builtin" for m in p.get("provider_mappings", [])):
                ident = str(p["item_id"])
                try:
                    entries[ident] = await self._entries(ident)
                except Failed as err:
                    await self._answers()
                    log.warning("no se pudo leer una lista de reproducción: %s", err)
                    unread.append(ident)
        known = await asyncio.to_thread(index.known_paths, self.store.data_dir)
        if not await asyncio.to_thread(still):
            return False
        prefixes = {s: self._prefix(s, [e for k, some in entries.items() for e in (*some, *self._planned(kept, k))], known, moves) for s in sources}
        for ident, now in entries.items():
            before = kept.get(ident, {})
            if owed := before.get("owed"):
                self._work_out(kept, ident, now, [*owed, *moves], known)
            else:
                self._work_out(kept, ident, now, moves, known, prefixes)
        for ident in unread:  # it is read later, and then it needs what was moved until now
            before = kept.get(ident, {})
            kept[ident] = {"items": before.get("items", []), "owed": [*before.get("owed", []), *moves], "tries": 0, "next": time.time() + PAUSE}
        return True

    @staticmethod
    def _planned(kept: dict, ident: str) -> list[tuple[str, str]]:
        """Where its songs should already be. The list may still have older places, that nobody knows any more."""
        return [tuple(i["to"]) for i in kept.get(ident, {}).get("items", [])]

    @staticmethod
    def _prefix(source: str, entries: list, known: set, moves: list) -> str | None:
        return prefix_of([path for s, path in entries if s == source], known, moves)

    @staticmethod
    def _work_out(kept: dict, ident: str, now: list, moves: list, known: set, prefixes: dict | None = None) -> None:
        if prefixes is None:  # only from what it has
            prefixes = {s: Playlists._prefix(s, [*now, *Playlists._planned(kept, ident)], known, moves) for s in {s for s, _ in now}}

        def moved(entry):
            source, path = entry
            prefix = prefixes.get(source)
            return (source, prefix + after(path[len(prefix):], moves)) if prefix is not None and path.startswith(prefix) else entry
        items = plan(kept.get(ident, {}).get("items", []), now, moved)
        kept.pop(ident, None)
        if any(i["was"] for i in items):
            kept[ident] = {"items": items, "tries": 0, "next": 0}

    async def _answers(self) -> None:
        """After a failure: if nothing can be asked, it is not the fault of that playlist, and everything waits."""
        await self.client.ask("config/providers", timeout=20)

    async def mend(self) -> bool:
        """Does what is written and is due. What fails in one playlist does not stop the others."""
        state = self.store.meta("ma_lists") or {}
        plans, done, lost, closed = state.get("plans", {}), 0, 0, 0
        due = [k for k, p in plans.items() if p["next"] <= time.time()]
        for ident in due:
            one = plans[ident]
            try:
                if one.get("owed"):
                    now, known = await self._entries(ident), await asyncio.to_thread(index.known_paths, self.store.data_dir)
                    if (await asyncio.to_thread(self.client.moves, state["seen"]))[1]:
                        continue  # moved again meanwhile: `note` adds it to what is owed
                    self._work_out(plans, ident, now, one["owed"], known)
                    await self._keep(state["seen"], plans)
                    if ident not in plans:
                        continue
                    one = plans[ident]
                left = await self._apply(ident, one["items"])
                done += sum(bool(i["was"]) for i in one["items"]) - left
            except Failed as err:
                await self._answers()
                log.warning("lista de reproducción sin terminar: %s", err)
                left = sum(bool(i["was"]) for i in one["items"])
            better = left < one.get("left", sum(bool(i["was"]) for i in one["items"]))  # a long one is done in several times
            one |= {"tries": one["tries"] + (not better), "next": time.time() + PAUSE, "left": left}
            if one.get("owed") and one["tries"] >= TRIES:
                closed += 1
                del plans[ident]
            elif not left and not one.get("owed") or one["tries"] >= TRIES:
                lost += left
                del plans[ident]
            await self._keep(state["seen"], plans)
        if done:
            log.info("listas de reproducción: %s canciones puestas al día", done)
        if lost or closed:
            text = " y ".join([*([f"{lost} {'canción' if lost == 1 else 'canciones'}"] if lost else []),
                               *([f"{closed} {'lista que no se puede leer' if closed == 1 else 'listas que no se pueden leer'}"] if closed else [])])
            log.warning("listas de reproducción sin poder poner al día: %s", text)
            await asyncio.to_thread(self.store.log, "", "Music Assistant", "playlists_left", text)
        return bool(due)

    async def _keep(self, seen: int, plans: dict) -> None:
        await asyncio.to_thread(self.store.set_meta, "ma_lists", {"seen": seen, "plans": plans})

    async def _entries(self, ident) -> list[tuple[str, str]]:
        """While Music Assistant starts, it gives the numbers of its own library instead of the paths."""
        for n in range(STARTING[1] + 1):
            got = await self.client.ask("music/playlists/playlist_tracks", item_id=str(ident), provider_instance_id_or_domain="library", force_refresh=True)
            entries = [(t.get("provider"), t["item_id"]) for t in got or []]
            if not any(source == "library" for source, _ in entries):
                return entries
            if n < STARTING[1]:
                await asyncio.sleep(STARTING[0])
        raise Failed("Music Assistant todavía no dice dónde están las canciones")

    async def _change(self, ident: str, command: str, **args) -> None:
        task = await self.client.ask(f"music/playlists/{command}", db_playlist_id=ident, **args)
        if isinstance(task, dict) and task.get("id"):
            await self.client._wait([task])

    async def _add(self, ident: str, entries: list[tuple[str, str]]) -> list[tuple[str, str]]:
        """If one of them cannot be found, the others go in anyway."""
        uris = [f"{source}://track/{path}" for source, path in entries]
        for some in [uris, *([u] for u in uris[:ONE_BY_ONE])]:
            now = await self._entries(ident)
            some = [u for u in some if tuple(u.split("://track/", 1)) not in now]
            if some:
                try:
                    await self._change(ident, "add_playlist_tracks", uris=some)
                except Failed as err:
                    log.info("Music Assistant no añade a una lista: %s", err)
        return await self._entries(ident)

    async def _apply(self, ident: str, items: list[dict]) -> int:
        """How many songs could not be changed."""
        now = await self._entries(ident)
        # What a person has taken out meanwhile does not come back.
        items = [i for i in items if tuple(i["to"]) in now or any(tuple(w) in now for w in i["was"])]
        if missing := [tuple(i["to"]) for i in items if i["was"] and tuple(i["to"]) not in now]:
            now = await self._add(ident, missing)
        left = [i for i in items if i["was"] and tuple(i["to"]) not in now]
        stay = {tuple(i["to"]) for i in items} | {tuple(w) for i in left for w in i["was"]}
        dead = {tuple(w) for i in items for w in i["was"]} - stay
        for _ in range(3):
            before = await self._entries(ident)
            if not (places := [n for n, e in enumerate(before, 1) if e in dead]):
                break
            await self._change(ident, "remove_playlist_tracks", positions_to_remove=places)
            now = await self._entries(ident)
            # They are taken out by their number: if somebody changed the playlist at that moment, another one may have gone.
            if any(e in dead for e in now) and (gone := [e for e in dict.fromkeys(before) if e not in now and e not in dead]):
                await self._add(ident, gone)
        now, targets = await self._entries(ident), {tuple(i["to"]) for i in items}
        # What could not be changed keeps its place with its old name.
        items = [i if i not in left else {"was": [], "to": next((w for w in i["was"] if tuple(w) in now and tuple(w) not in targets), i["to"])} for i in items]
        for start, end in ordered(now, items):
            await self._change(ident, "move_playlist_track", from_position=start, to_position=end)
        return len(left)
