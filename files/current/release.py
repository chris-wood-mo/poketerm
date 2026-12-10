"""Releasing duplicates, and candy.

Release a Pokemon you have more than one of and you get trainer XP and candy;
candy levels up any Pokemon you like (a favourite, say). ♥ Favourites can't be
released, and neither can your last one of a kind - it isn't a duplicate.

A release changes pokedex.txt the same careful way a trade does: under the
Pokedex lock, only if the file hasn't been changed outside poketerm, and with
its checksum updated so poketerm keeps trusting it. The Pokemon's story gets a
"released" entry.
"""
import hashlib

import collection
import trade_store as store

XP = {False: 5, True: 50}          # per release: normal, shiny
CANDY = {False: 1, True: 10}


class ReleaseError(Exception):
    """Why a release can't happen, in plain words."""


def candy_cost(level):
    """Candy to raise a Pokemon from `level` to the next: 1 below Level 5, 2 for
    5-9, 3 for 10-14 and so on - higher levels cost more, like experience does."""
    return 1 + level // 5


def candy_cap():
    """The highest level candy can raise a Pokemon to: your badges decide it, as
    they do for catching and obedience (Lv 10 with no badges, 30 with 2, 50 with
    4, 70 with 6, any with 8). Past it, a Pokemon levels up by battling."""
    try:
        import gyms
        return gyms.catch_level_cap()
    except Exception:
        return 100


def extras(recs, counts):
    """Which of `recs` are duplicates a bulk release may take: every one except
    favourites, shinies, and the highest-level one of each kind."""
    import battle
    level = lambda r: battle.level_for_exp(int(r.get("exp") or 0), battle.growth_rate(r["name"]))
    out, by_kind = [], {}
    for r in recs:
        by_kind.setdefault((r["name"], bool(r.get("shiny"))), []).append(r)
    for (name, shiny), group in by_kind.items():
        if shiny or counts.get((name, shiny), 0) < 2:
            continue
        keep = max(group, key=lambda r: (level(r), int(r.get("exp") or 0)))     # your best of the kind
        out += [r for r in group if r is not keep and not r.get("favourite")]
    return out


def release(pids):
    """Release these Pokemon (collection record ids). Returns (released records,
    trainer XP, candy). Releases nothing if any of them can't go."""
    with store.pokedex_lock():
        text = store._read_pokedex()
        if not store._pokedex_untampered(text):
            raise ReleaseError("Your Pokedex was changed outside poketerm - run `poketerm --fix-pokedex` first.")
        counts = store._parse(text)
        have = {r["id"]: r for r in collection.reconcile()}
        going = []
        for pid in dict.fromkeys(pids):
            rec = have.get(pid)
            if rec is None:
                raise ReleaseError("That Pokemon isn't in your Pokedex any more.")
            if rec.get("favourite"):
                raise ReleaseError(f"{collection.display_name(rec, rec['name'])} is a ♥ favourite - "
                                   "unmark it (f) to release it.")
            key = (rec["name"], bool(rec.get("shiny")))
            if counts.get(key, 0) < 2:
                raise ReleaseError(f"That's your only {'shiny ' if key[1] else ''}"
                                   f"{rec['name'].replace('-', ' ').title()} - it isn't a duplicate.")
            counts[key] -= 1
            going.append(rec)
        if not going:
            return [], 0, 0
        new_text = store._render(counts)
        store._atomic_write(store.POKEDEX_FILE, new_text, 0o444)
        digest = hashlib.sha256(new_text.encode()).hexdigest()
        store._atomic_write(store.POKEDEX_HASH, f"{digest}  {store.POKEDEX_FILE}\n", 0o644)
        collection._append(*({"e": "released", "id": r["id"], "at": collection.now(), "why": "released"}
                             for r in going))
    xp = sum(XP[bool(r.get("shiny"))] for r in going)
    candy = sum(CANDY[bool(r.get("shiny"))] for r in going)
    import bag
    bag.add_candy(candy)
    try:
        import trainer
        trainer.add_xp(xp)
    except Exception:
        pass
    return going, xp, candy


def feed_candy(rec):
    """Spend candy to raise `rec` one level. Returns the battle Fighter (with any
    new moves waiting in `to_learn`), or raises ReleaseError."""
    import bag
    import battle
    f = battle.Fighter(rec)
    if f.level >= battle.MAX_LEVEL:
        raise ReleaseError(f"{f.short} is already Level 100.")
    cap = candy_cap()
    if f.level >= cap:
        import gyms
        need = gyms.badges_for_level(f.level + 1)
        raise ReleaseError(f"Candy can't raise {f.short} past Lv {cap} until you have {need} badges. "
                           f"Battles still level it up.")
    cost = candy_cost(f.level)
    if not bag.take_candy(cost):
        raise ReleaseError(f"Raising {f.short} to Lv {f.level + 1} needs {cost} candy - you have {bag.candy()}.")
    f.gain_exp(battle.exp_for_level(f.level + 1, f.rate) - f.exp, lambda _t: None)
    collection.set_exp({f.id: f.exp})
    return f
