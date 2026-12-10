"""Evolution, as in the Pokemon games.

A Pokemon evolves when it levels up (in a battle, or with a Rare Candy) and
has reached its evolution level: "What? Bulbasaur is evolving!", the old and
new forms flicker, and you can press b to stop it ("Huh? Bulbasaur stopped
evolving!"); it will try again the next time it levels up. The evolutions come
from PokeAPI (tools/build_battle_data.py -> evolution.json), with every
condition the games check: a level, friendship, the time of day, gender, a
held item, a move it knows, a team-mate, rain (Goodra), Tyrogue's stats. An
evolution stone (or apple, pot...) is used from the bag (item_target), and a
trade evolves a Pokemon on arrival (trade_target), holding an item if it
needs one. Only the few that need something poketerm doesn't have (turning
the device upside down, a special place, a spin) can't happen.

Saving an evolution changes two things, the Pokemon's record (pokemon.log) and
the Pokedex counts (pokedex.txt and its checksum). So that stopping half-way
(a closed laptop, a killed terminal) can never lose the Pokemon or its story,
an evolution is saved in steps, under the Pokedex lock:

    1. write evolving.json, saying which Pokemon is evolving into what
    2. add the "evolved" event to its record
    3. update the Pokedex counts and checksum
    4. remove evolving.json

While evolving.json exists, collection.reconcile() leaves those two kinds
alone, and recover() (run when the Pokedex opens, and before every evolution)
finishes the job: it applies step 3 only if step 2 happened and step 3 didn't.
"""
import hashlib
import json
import re
from datetime import datetime

import battle
import collection
import trade_store as store

RESET = "\033[0m"
BOLD = "\033[1m"
GREY = "\033[38;5;245m"
YELLOW = "\033[33m"
GREEN = "\033[38;5;77m"
RED = "\033[31m"
WIDTH = 46


class EvolutionError(Exception):
    """An evolution that can't be saved (in plain words)."""


def pretty(name):
    return name.replace("-", " ").title()


# -- the rules -------------------------------------------------------------------
def is_day(now=None):
    """Daytime as the games count it: 6:00 to 17:59."""
    return 6 <= (now or datetime.now()).hour < 18


def _methods(name):
    seen, out = set(), []
    for way in battle.evolution_data().get("methods", {}).get(name, []):
        key = json.dumps(way, sort_keys=True)
        if key not in seen:
            seen.add(key)
            out.append(way)
    return out


def _gender_ok(rec, way):
    """PokeAPI's gender: 1 female, 2 male."""
    if "gender" not in way:
        return True
    return rec.get("gender") == {1: "female", 2: "male"}.get(way["gender"])


def _time_ok(way, now):
    return way.get("time") not in ("day", "night") or (way["time"] == "day") == is_day(now)


def _pick(rec, options):
    options = sorted(set(options))
    if len(options) <= 1:
        return options[0] if options else None
    # Wurmple (Silcoon or Cascoon), Cosmoem (Solgaleo or Lunala): the Pokemon decides
    pick = int(hashlib.sha256(f"poketerm-evolution:{rec.get('id', '')}".encode()).hexdigest(), 16)
    return options[pick % len(options)]


def target(rec, level, now=None, team=(), weather=None):
    """What `rec` evolves into on levelling up to `level`, or None. Checks
    everything the games check: level, friendship, time of day, gender, a held
    item, a known move (or move type), a team-mate of a species or type (the
    battle team stands in for the party), rain (Goodra) and Tyrogue's stats.
    An Everstone stops it."""
    if rec.get("held") == "everstone":
        return None
    options = []
    for way in _methods(rec.get("name")):
        if way.get("trigger") != "level-up" or way.get("upside_down") or way.get("beauty") or way.get("location"):
            continue
        if level < way.get("level", 0) or rec.get("friendship", 0) < way.get("happiness", 0):
            continue
        if not _time_ok(way, now) or not _gender_ok(rec, way):
            continue
        if way.get("held") and rec.get("held") != way["held"]:
            continue
        moves = rec.get("moves") or battle.moveset(rec["name"], level)
        if way.get("move") and way["move"] not in moves:
            continue
        if way.get("move_type") and not any(battle.moves_data().get(m, {}).get("type") == way["move_type"] for m in moves):
            continue
        if way.get("party_species") and not any(t.get("name") == way["party_species"] for t in team):
            continue
        if way.get("party_type") and not any(way["party_type"] in battle.types_of(t.get("name", "")) for t in team):
            continue
        if way.get("rain") and weather != "rain":
            continue
        if "stats" in way:                     # Tyrogue: Attack against Defense
            ivs = battle.clean_ivs(rec.get("ivs"))
            base = battle.species(rec["name"])["base"]
            nature = rec.get("nature") or "Hardy"
            atk = battle.stat_value("attack", base.get("attack", 50), nature, level, ivs["attack"])
            dfn = battle.stat_value("defense", base.get("defense", 50), nature, level, ivs["defense"])
            if way["stats"] != (atk > dfn) - (atk < dfn):
                continue
        options.append(way["to"])
    return _pick(rec, options)


def item_target(rec, item, now=None):
    """What `rec` evolves into if you use `item` (a stone...) on it, or None."""
    if rec.get("held") == "everstone":
        return None
    return _pick(rec, [w["to"] for w in _methods(rec.get("name")) if w.get("trigger") == "use-item"
                       and w.get("item") == item and _gender_ok(rec, w) and _time_ok(w, now)])


def trade_target(rec, traded_for=None):
    """What `rec` evolves into on arriving in a trade (Kadabra, Machoke; Onix
    holding a Metal Coat; Karrablast traded for a Shelmet...), or None."""
    if rec.get("held") == "everstone":
        return None
    options = []
    for w in _methods(rec.get("name")):
        if w.get("trigger") != "trade":
            continue
        if w.get("held") and rec.get("held") != w["held"]:
            continue
        if w.get("trade_species") and w["trade_species"] != traded_for:
            continue
        options.append(w["to"])
    return _pick(rec, options)


def uses_held_item(rec, into):
    """True if evolving into `into` uses up the item it's holding (Metal Coat, Razor Claw...)."""
    return any(w.get("to") == into and w.get("held") and w["held"] == rec.get("held") for w in _methods(rec.get("name")))


def sheds(name, into):
    """Nincada leaves a Shedinja behind when it evolves into Ninjask."""
    return [w["to"] for w in _methods(name) if w.get("trigger") == "shed"] if into != "shedinja" else []


# -- saving it safely -------------------------------------------------------------
def _write_counts(counts):
    """The Pokedex and its checksum, each replaced in one step."""
    text = store._render(counts)
    store._atomic_write(store.POKEDEX_FILE, text, 0o444)
    store._atomic_write(store.POKEDEX_HASH, f"{hashlib.sha256(text.encode()).hexdigest()}  {store.POKEDEX_FILE}\n",
                        0o644)


def _recover_locked():
    """Finish an evolution that was being saved when poketerm stopped (the
    Pokedex lock must be held)."""
    try:
        intent = json.loads(collection.EVOLVING.read_text())
    except FileNotFoundError:
        return
    except (OSError, ValueError):
        intent = None
    try:
        if not isinstance(intent, dict):
            return
        pid = intent.get("id")
        kind_from = (intent["from"][0], bool(intent["from"][1]))
        kind_to = (intent["to"][0], bool(intent["to"][1]))
        rec = collection._replay(collection._events()).get(pid)
        if not rec or rec.get("name") != kind_to[0]:
            return                              # it never evolved: nothing to finish
        text = store._read_pokedex()
        if not store._pokedex_untampered(text):
            return
        counts = store._parse(text)
        records = {}
        for r in collection._replay(collection._events()).values():
            key = (r.get("name"), bool(r.get("shiny")))
            records[key] = records.get(key, 0) + 1
        # Step 3 didn't happen: the Pokedex still has one too many of the old
        # kind and one too few of the new.
        if counts.get(kind_from, 0) > records.get(kind_from, 0) and counts.get(kind_to, 0) < records.get(kind_to, 0):
            counts[kind_from] -= 1
            counts[kind_to] = counts.get(kind_to, 0) + 1
            extra = intent.get("extra")
            if isinstance(extra, dict) and extra.get("name"):
                kind_extra = (extra["name"], kind_to[1])
                if counts.get(kind_extra, 0) < records.get(kind_extra, 0):
                    counts[kind_extra] = counts.get(kind_extra, 0) + 1
            _write_counts(counts)
    except (KeyError, TypeError, IndexError):
        pass
    finally:
        try:
            collection.EVOLVING.unlink()
        except FileNotFoundError:
            pass


def recover():
    """Finish any half-saved evolution. Run before anything reads your Pokemon."""
    if collection.EVOLVING.exists():
        with store.pokedex_lock():
            _recover_locked()


def evolve(pid, into):
    """Evolve your Pokemon `pid` into `into`, saved safely (see above): it uses
    up a held evolution item, and Nincada leaves a Shedinja. Returns (its new
    record, True if it's the first of its kind in your Pokedex)."""
    with store.pokedex_lock():
        _recover_locked()
        text = store._read_pokedex()
        if not store._pokedex_untampered(text):
            raise EvolutionError("Your Pokedex was changed outside poketerm - run `poketerm --fix-pokedex` first.")
        recs = {r["id"]: r for r in collection.reconcile()}       # every Pokemon has its record
        rec = recs.get(pid)
        if not rec:
            raise EvolutionError("That Pokemon isn't in your Pokedex any more.")
        if into not in battle.evolution_data().get("from", {}) or \
                battle.evolution_data()["from"][into] != rec["name"]:
            raise EvolutionError(f"{pretty(rec['name'])} can't evolve into {pretty(into)}.")
        counts = store._parse(store._read_pokedex())
        shiny = bool(rec.get("shiny"))
        kind_from, kind_to = (rec["name"], shiny), (into, shiny)
        if counts.get(kind_from, 0) < 1:
            raise EvolutionError("That Pokemon isn't in your Pokedex any more.")
        first = counts.get((into, False), 0) + counts.get((into, True), 0) == 0
        shed = sheds(rec["name"], into)
        extra = {"id": collection.new_id(), "name": shed[0]} if shed else None
        store._atomic_write(collection.EVOLVING, json.dumps({"id": pid, "from": list(kind_from), "to": list(kind_to),
                                                              "extra": extra, "at": collection.now()}), 0o644)
        events = [{"e": "evolved", "id": pid, "from": rec["name"], "to": into, "at": collection.now()}]
        if uses_held_item(rec, into):
            events.append({"e": "held", "id": pid, "item": None, "at": collection.now()})
        if extra:                                           # Shedinja: a new Pokemon of your own
            events.append({"e": "caught", "id": extra["id"], "pokemon": {
                "name": extra["name"], "shiny": shiny, "caught_at": collection.now(), "nature": rec.get("nature"),
                "catch_no": 1, "original_trainer": rec.get("original_trainer"), "history": [],
                "ivs": rec.get("ivs"), "exp": rec.get("exp", 0), "met_level": rec.get("met_level")}})
        collection._append(*events)
        counts[kind_from] -= 1
        counts[kind_to] = counts.get(kind_to, 0) + 1
        if extra:
            counts[(extra["name"], shiny)] = counts.get((extra["name"], shiny), 0) + 1
        _write_counts(counts)
        collection.EVOLVING.unlink()
    return collection.get(pid), first


# -- the scene ------------------------------------------------------------------------
COLOUR = re.compile(r"\x1b\[(38|48);(?:2;\d+;\d+;\d+|5;\d+)m")


def silhouette(sprite):
    """The sprite all in white, as the games show a Pokemon mid-evolution."""
    return [COLOUR.sub(lambda m: f"\x1b[{m.group(1)};2;255;255;255m", line) for line in sprite]


def centred(line):
    """A line in the middle of the screen."""
    import device
    return " " * max(0, (WIDTH - device.visible_width(line)) // 2) + line


def fit_sprite(sprite, rows):
    """A sprite drawn smaller if it's taller than `rows` or wider than the screen."""
    import device
    if sprite and rows >= 4 and (len(sprite) > rows or max(device.visible_width(l) for l in sprite) > WIDTH - 2):
        import battle_sprites
        return battle_sprites.fit(sprite, WIDTH - 2, rows)
    return sprite


def scene(rec, into, can_stop=True):
    """The evolution animation. Returns True if it evolved, False if you stopped
    it (an evolution stone's can't be stopped, as in the games)."""
    import device
    import readchar
    import trade_ui
    shiny = bool(rec.get("shiny"))
    name = rec.get("nickname") or pretty(rec["name"])
    old = trade_ui.get_sprite({"name": rec["name"], "shiny": shiny}) or []
    new = trade_ui.get_sprite({"name": into, "shiny": shiny}) or []
    info = [f"{BOLD}EVOLUTION{RESET}", "", pretty(rec["name"]), f"  → {pretty(into)}", "",
            "Press b to stop it." if can_stop else ""]
    # Both forms fit the standard screen (a big one is drawn a little smaller, never hidden)
    room = device.page_rows(info, [("b", "Stop")]) - 6
    old, new = fit_sprite(old, room), fit_sprite(new, room)
    height = max(len(old), len(new), 1)
    width = max([device.visible_width(l) for l in old + new] + [0])
    show_art = room >= 4

    def frame(sprite, caption, keys):
        lines = [f"{YELLOW}{BOLD}{'EVOLUTION':^{WIDTH}}{RESET}", f"{GREY}{'─' * WIDTH}{RESET}", ""]
        if show_art:
            pad = max(0, (WIDTH - width) // 2)
            art = [" " * pad + l for l in sprite]
            lines += [""] * (height - len(art)) + art             # always the same size
        lines += ["", *[centred(c) for c in caption]]
        device.show(lines, width=WIDTH, info=info, keys=keys, slots=("Evolution", pretty(rec["name"])[:12]),
                    lights=(True, True, True), status="Evolving!", title="Evolution", wrap=False,
                    middle=True)                                  # every frame the same size, in the middle

    def wait_for_b(seconds):
        """Wait, unless b is pressed (stop the evolution). Other keys don't count."""
        import time
        end = time.monotonic() + seconds
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return False
            key = readchar.readkey_timeout(left)
            if key is None:
                return False
            if key in ("b", "B") and can_stop:
                return True

    def say(lines):
        while True:
            frame(lines[0], lines[1:], [("any", "Continue")])
            if device.wait_for_key() is not None:
                return

    stop_keys = [("b", "Stop")] if can_stop else [("…", "Evolving")]
    frame(old, [f"What? {BOLD}{name}{RESET} is evolving!"], stop_keys)
    if wait_for_b(1.6):
        say([old, f"Huh? {BOLD}{name}{RESET} stopped evolving!"])
        return False
    # The old and new forms flicker, faster and faster.
    for delay in (0.45, 0.4, 0.34, 0.28, 0.22, 0.18, 0.14, 0.11, 0.09, 0.07, 0.06, 0.05, 0.05, 0.05):
        for sprite in (silhouette(new), silhouette(old)):
            frame(sprite, [f"What? {BOLD}{name}{RESET} is evolving!"], stop_keys)
            if wait_for_b(delay):
                say([old, f"Huh? {BOLD}{name}{RESET} stopped evolving!"])
                return False
    frame(silhouette(new), [f"What? {BOLD}{name}{RESET} is evolving!"], stop_keys)
    if wait_for_b(0.6):
        say([old, f"Huh? {BOLD}{name}{RESET} stopped evolving!"])
        return False
    return True


def after_level_ups(fighters, weather=None):
    """After a battle (or a Rare Candy): every one of your Pokemon that levelled
    up and can now evolve gets the chance, one at a time, as in the games.
    `fighters`: battle Fighters (their team-mates count as the party)."""
    team = [{"name": f.name} for f in fighters]
    for f in fighters:
        if not getattr(f, "level_ups", None) or not f.id:
            continue
        rec = collection.get(f.id)
        if not rec:
            continue
        into = target(rec, f.level, team=team, weather=weather)
        if into:
            run(rec, into)


def run(rec, into, can_stop=True):
    """Play the evolution and save it; then its new moves. Returns True if it evolved."""
    if not scene(rec, into, can_stop):
        return False
    name = rec.get("nickname") or pretty(rec["name"])
    try:
        new_rec, first = evolve(rec["id"], into)
    except (EvolutionError, store.TradeError) as e:
        _show_result(["", f"{RED}{e}{RESET}"], into, rec)
        return False
    lines = ["", f"{GREEN}{BOLD}Congratulations! Your {name}{RESET}", f"{GREEN}{BOLD}evolved into {pretty(into)}!{RESET}"]
    if first:
        lines += ["", f"{YELLOW}{pretty(into)} was registered in your Pokedex!{RESET}"]
    for extra in sheds(rec["name"], into):
        lines += ["", f"{YELLOW}...and a {pretty(extra)} appeared! It joined your Pokedex.{RESET}"]
    _show_result(lines, into, rec)
    # The new form's moves: its evolution moves (learned on evolving) and its move for this level.
    try:
        evolved = battle.Fighter(new_rec)
        fresh = [m for lv, m in battle.learnsets().get(into, {}).get("moves", []) if lv == 0]
        fresh += battle.new_moves_at(into, evolved.level)
        evolved.to_learn = [m for m in dict.fromkeys(fresh) if m in battle.moves_data() and m not in evolved.moves]
        if evolved.to_learn:
            import battle_ui
            battle_ui.learn_new_moves(evolved)
    except battle.BattleError:
        pass
    return True


def _show_result(lines, into, rec):
    import device
    import trade_ui
    sprite = trade_ui.get_sprite({"name": into, "shiny": bool(rec.get("shiny"))}) or []
    info = [f"{BOLD}EVOLUTION{RESET}", "", pretty(rec["name"]), f"  → {pretty(into)}"]
    lines = device.wrap_lines(lines, WIDTH)
    sprite = fit_sprite(sprite, device.page_rows(info, [("any", "Continue")]) - len(lines) - 4)
    width = max([device.visible_width(l) for l in sprite] + [0])
    art = [" " * max(0, (WIDTH - width) // 2) + l for l in sprite] + [""] if sprite else []
    while True:
        device.show([f"{YELLOW}{BOLD}{'EVOLUTION':^{WIDTH}}{RESET}", f"{GREY}{'─' * WIDTH}{RESET}", "", *art,
                     *[centred(l) for l in lines]],
                    width=WIDTH, info=info, keys=[("any", "Continue")], slots=("Evolution", pretty(into)[:12]),
                    lights=(True, True, True), status="Evolved!", title="Evolution", wrap=False, middle=True)
        if device.wait_for_key() is not None:
            return
