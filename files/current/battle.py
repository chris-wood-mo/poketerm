"""poketerm's battle engine: pure rules, no screens and no network.

Every Pokemon has its own level (1-100) and experience, kept in its story
(collection.py). Its stats come from its species' base stats (the offline data
cache), its level and its own nature; its four moves are the last four it has
learned by levelling up, from the newest game it appears in. Experience,
growth rates and moves all come from PokeAPI's data, built by
tools/build_battle_data.py into cache/battle_data.

A battle is deterministic: given the same teams, the same seed and the same
choices each turn, it produces exactly the same result. Both trainers'
computers run it and compare `state_hash()` after every turn, so neither side
can quietly change the outcome. All randomness comes from `self.rng`.
"""
import hashlib
import json
import math
import random
from pathlib import Path

import items as _items

MAX_LEVEL = 100
# Both computers in a network battle run this engine and must agree turn by
# turn: bump this whenever the rules change, so different versions refuse to
# battle (with a clear message) instead of falling out of step.
ENGINE_VERSION = 5
IV_MAX = 31

# Moves the games treat specially (see Battle._use_move).
PROTECT = {"protect", "detect", "kings-shield", "spiky-shield", "baneful-bunker", "obstruct", "silk-trap",
           "burning-bulwark"}
# Two-turn moves: (what's said on the first turn, semi-invulnerable while charging, stat raised)
CHARGE = {
    "solar-beam": ("{u} absorbed light!", False, None), "solar-blade": ("{u} absorbed light!", False, None),
    "skull-bash": ("{u} tucked in its head!", False, "defense"),
    "sky-attack": ("{u} became cloaked in a harsh light!", False, None),
    "razor-wind": ("{u} whipped up a whirlwind!", False, None),
    "meteor-beam": ("{u} is overflowing with space power!", False, "special-attack"),
    "fly": ("{u} flew up high!", "air", None), "bounce": ("{u} sprang up!", "air", None),
    "dig": ("{u} burrowed its way under the ground!", "ground", None),
    "dive": ("{u} hid underwater!", "water", None),
    "phantom-force": ("{u} vanished instantly!", "gone", None),
    "geomancy": ("{u} is absorbing power!", False, None),
    "shadow-force": ("{u} vanished instantly!", "gone", None),
}
# Moves that still hit a Pokemon in the air / underground / underwater (and do double damage)
HITS_HIDDEN = {"air": {"gust": 2, "twister": 2, "thunder": 1, "sky-uppercut": 1, "hurricane": 1, "smack-down": 1},
               "ground": {"earthquake": 2, "magnitude": 2, "fissure": 1},
               "water": {"surf": 2, "whirlpool": 2}, "gone": {}}
RECHARGE = {"hyper-beam", "giga-impact", "blast-burn", "frenzy-plant", "hydro-cannon", "rock-wrecker",
            "roar-of-time", "prismatic-laser", "eternabeam", "meteor-assault"}
BIND = {"fire-spin": "{t} became trapped in the fiery vortex!", "wrap": "{t} was wrapped by {u}!",
        "bind": "{t} was squeezed by {u}!", "whirlpool": "{t} became trapped in the vortex!",
        "sand-tomb": "{t} became trapped by the quicksand!", "clamp": "{u} clamped down on {t}!",
        "magma-storm": "{t} became trapped by swirling magma!",
        "infestation": "{t} has been afflicted with an infestation by {u}!",
        "snap-trap": "{t} got trapped by a snap trap!", "thunder-cage": "{u} trapped {t}!"}
FIXED = {"dragon-rage": 40, "sonic-boom": 20}          # always this much damage
LEVEL_DAMAGE = {"seismic-toss", "night-shade"}         # damage = the user's level
HALF_HP = {"super-fang", "natures-madness"}            # half the target's HP
SELF_KO = {"self-destruct", "explosion", "misty-explosion"}

# Move flags the games use (PokeAPI doesn't have them). Physical moves make
# contact except these; a few special moves do.
NON_CONTACT = {
    "earthquake", "magnitude", "bulldoze", "fissure", "precipice-blades", "thousand-arrows", "thousand-waves",
    "lands-wrath", "rock-slide", "rock-throw", "rock-tomb", "rock-blast", "stone-edge", "rock-wrecker",
    "diamond-storm", "stone-axe", "bone-club", "bonemerang", "bone-rush", "shadow-bone", "bullet-seed",
    "seed-bomb", "icicle-spear", "icicle-crash", "ice-shard", "freeze-shock", "glacial-lance", "mountain-gale",
    "pin-missile", "twineedle", "spike-cannon", "egg-bomb", "barrage", "gunk-shot", "poison-sting",
    "barb-barrage", "razor-leaf", "leafage", "petal-blizzard", "psycho-cut", "self-destruct", "explosion",
    "misty-explosion", "sand-tomb", "beat-up", "fling", "present", "smack-down", "magnet-bomb", "sky-attack",
    "drum-beating", "scale-shot", "pyro-ball", "metal-burst", "spirit-shackle", "pay-day", "fusion-bolt",
    "aqua-cutter", "aura-wheel", "attack-order", "sacred-fire", "dragon-darts", "grav-apple", "meteor-assault",
    "poltergeist", "triple-arrows", "salt-cure", "gigaton-hammer", "ivy-cudgel", "bitter-malice",
}
SPECIAL_CONTACT = {"draining-kiss", "petal-dance", "grass-knot", "wring-out", "infestation", "trump-card"}
SOUND = {"growl", "roar", "sing", "supersonic", "screech", "snore", "uproar", "hyper-voice", "metal-sound",
         "grass-whistle", "bug-buzz", "chatter", "round", "echoed-voice", "relic-song", "snarl", "noble-roar",
         "disarming-voice", "parting-shot", "boomburst", "confide", "sparkling-aria", "perish-song", "heal-bell",
         "clanging-scales", "overdrive", "eerie-spell", "torch-song", "alluring-voice", "psychic-noise"}
PUNCH = {"mega-punch", "comet-punch", "fire-punch", "ice-punch", "thunder-punch", "dizzy-punch", "mach-punch",
         "dynamic-punch", "focus-punch", "meteor-mash", "shadow-punch", "sky-uppercut", "drain-punch",
         "bullet-punch", "hammer-arm", "power-up-punch", "ice-hammer", "plasma-fists", "double-iron-bash",
         "wicked-blow", "surging-strikes", "jet-punch", "rage-fist", "headlong-rush"}
BITE = {"bite", "crunch", "fire-fang", "ice-fang", "thunder-fang", "poison-fang", "hyper-fang", "psychic-fangs",
        "jaw-lock", "fishious-rend"}
BALL_BOMB = {"egg-bomb", "barrage", "sludge-bomb", "seed-bomb", "shadow-ball", "electro-ball", "energy-ball",
             "focus-blast", "gyro-ball", "mist-ball", "octazooka", "zap-cannon", "weather-ball", "acid-spray",
             "magnet-bomb", "mud-bomb", "pollen-puff", "beak-blast", "pyro-ball", "rock-blast", "aura-sphere"}
POWDER = {"sleep-powder", "stun-spore", "poison-powder", "spore", "cotton-spore", "rage-powder", "magic-powder",
          "powder"}
PULSE = {"aura-sphere", "dark-pulse", "dragon-pulse", "water-pulse", "heal-pulse", "origin-pulse", "terrain-pulse"}
HEALING = {"recover", "soft-boiled", "milk-drink", "roost", "slack-off", "synthesis", "moonlight", "morning-sun",
           "heal-order", "rest", "wish", "shore-up", "floral-healing", "strength-sap", "draining-kiss",
           "drain-punch", "giga-drain", "absorb", "mega-drain", "leech-life", "horn-leech", "parabolic-charge",
           "oblivion-wing", "life-dew", "jungle-healing", "lunar-blessing"}
APP = Path.home() / ".local/share/poketerm"
DATA = APP / "cache" / "battle_data"
SPECIES = APP / "cache" / "api_data"

TYPES = ["normal", "fire", "water", "electric", "grass", "ice", "fighting", "poison", "ground",
         "flying", "psychic", "bug", "rock", "ghost", "dragon", "dark", "steel", "fairy"]
# Attacking type -> {defending type: multiplier} (anything not listed is x1)
CHART = {
    "normal": {"rock": .5, "ghost": 0, "steel": .5},
    "fire": {"fire": .5, "water": .5, "grass": 2, "ice": 2, "bug": 2, "rock": .5, "dragon": .5, "steel": 2},
    "water": {"fire": 2, "water": .5, "grass": .5, "ground": 2, "rock": 2, "dragon": .5},
    "electric": {"water": 2, "electric": .5, "grass": .5, "ground": 0, "flying": 2, "dragon": .5},
    "grass": {"fire": .5, "water": 2, "grass": .5, "poison": .5, "ground": 2, "flying": .5, "bug": .5,
              "rock": 2, "dragon": .5, "steel": .5},
    "ice": {"fire": .5, "water": .5, "grass": 2, "ice": .5, "ground": 2, "flying": 2, "dragon": 2, "steel": .5},
    "fighting": {"normal": 2, "ice": 2, "poison": .5, "flying": .5, "psychic": .5, "bug": .5, "rock": 2,
                 "ghost": 0, "dark": 2, "steel": 2, "fairy": .5},
    "poison": {"grass": 2, "poison": .5, "ground": .5, "rock": .5, "ghost": .5, "steel": 0, "fairy": 2},
    "ground": {"fire": 2, "electric": 2, "grass": .5, "poison": 2, "flying": 0, "bug": .5, "rock": 2, "steel": 2},
    "flying": {"electric": .5, "grass": 2, "fighting": 2, "bug": 2, "rock": .5, "steel": .5},
    "psychic": {"fighting": 2, "poison": 2, "psychic": .5, "dark": 0, "steel": .5},
    "bug": {"fire": .5, "grass": 2, "fighting": .5, "poison": .5, "flying": .5, "psychic": 2, "ghost": .5,
            "dark": 2, "steel": .5, "fairy": .5},
    "rock": {"fire": 2, "ice": 2, "fighting": .5, "ground": .5, "flying": 2, "bug": 2, "steel": .5},
    "ghost": {"normal": 0, "psychic": 2, "ghost": 2, "dark": .5},
    "dragon": {"dragon": 2, "steel": .5, "fairy": 0},
    "dark": {"fighting": .5, "psychic": 2, "ghost": 2, "dark": .5, "fairy": .5},
    "steel": {"fire": .5, "water": .5, "electric": .5, "ice": 2, "rock": 2, "steel": .5, "fairy": 2},
    "fairy": {"fire": .5, "fighting": 2, "poison": .5, "dragon": 2, "dark": 2, "steel": .5},
}
# Nature -> (raised stat, lowered stat); the five neutral natures change nothing.
NATURE_STATS = {
    "Lonely": ("attack", "defense"), "Brave": ("attack", "speed"), "Adamant": ("attack", "special-attack"),
    "Naughty": ("attack", "special-defense"), "Bold": ("defense", "attack"), "Relaxed": ("defense", "speed"),
    "Impish": ("defense", "special-attack"), "Lax": ("defense", "special-defense"),
    "Timid": ("speed", "attack"), "Hasty": ("speed", "defense"), "Jolly": ("speed", "special-attack"),
    "Naive": ("speed", "special-defense"), "Modest": ("special-attack", "attack"),
    "Mild": ("special-attack", "defense"), "Quiet": ("special-attack", "speed"),
    "Rash": ("special-attack", "special-defense"), "Calm": ("special-defense", "attack"),
    "Gentle": ("special-defense", "defense"), "Sassy": ("special-defense", "speed"),
    "Careful": ("special-defense", "special-attack"),
}
STAT_NAMES = ["hp", "attack", "defense", "special-attack", "special-defense", "speed"]
BOOSTABLE = ["attack", "defense", "special-attack", "special-defense", "speed", "accuracy", "evasion"]
SHORT = {"attack": "Attack", "defense": "Defense", "special-attack": "Sp. Atk", "special-defense": "Sp. Def",
         "speed": "Speed", "accuracy": "accuracy", "evasion": "evasiveness"}
STATUS_NAMES = {"paralysis": "paralysed", "burn": "burned", "poison": "poisoned", "sleep": "asleep",
                "freeze": "frozen", "toxic": "badly poisoned"}
STATUS_TAGS = {"paralysis": "PAR", "burn": "BRN", "poison": "PSN", "sleep": "SLP", "freeze": "FRZ", "toxic": "TOX"}
STRUGGLE = {"type": "normal", "class": "physical", "power": 50, "accuracy": None, "pp": None, "priority": 0,
            "target": "selected-pokemon", "chance": None, "effect": "", "text": "", "ailment": "none",
            "ailment_chance": 0, "category": "damage", "crit_rate": 0, "drain": -25, "flinch_chance": 0,
            "healing": 0, "min_hits": None, "max_hits": None, "stat_chance": 0, "stats": []}

_moves = _learnsets = _growth = _species = _evolution = None

# Battle items: (id, name, what it does, chance per win in %). Using one takes
# your turn and happens before any moves. Rare Candy is used outside battles.
ITEMS = [
    ("potion", "Potion", "Restores 20 HP", 40),
    ("super-potion", "Super Potion", "Restores 60 HP", 18),
    ("full-heal", "Full Heal", "Cures any status condition", 12),
    ("x-attack", "X Attack", "Raises Attack by 2 stages", 2),
    ("x-defense", "X Defense", "Raises Defense by 2 stages", 2),
    ("x-sp-atk", "X Sp. Atk", "Raises Sp. Atk by 2 stages", 2),
    ("x-sp-def", "X Sp. Def", "Raises Sp. Def by 2 stages", 2),
    ("x-speed", "X Speed", "Raises Speed by 2 stages", 2),
    ("revive", "Revive", "Revives a fainted Pokemon with half its HP", 8),
    ("hyper-potion", "Hyper Potion", "Restores 120 HP", 7),
    ("max-potion", "Max Potion", "Fully restores HP", 3),
    ("max-revive", "Max Revive", "Revives a fainted Pokemon with full HP", 1.39),
    ("full-restore", "Full Restore", "Fully restores HP and cures status", 0.6),
    ("rare-candy", "Rare Candy", "One level up (use from bag)", 0.01),
]
ITEM_IDS = [i[0] for i in ITEMS]
ITEM_NAMES = {i[0]: i[1] for i in ITEMS}
X_ITEMS = {"x-attack": "attack", "x-defense": "defense", "x-sp-atk": "special-attack",
           "x-sp-def": "special-defense", "x-speed": "speed"}


def item_code(item, target):
    """An item choice as one number (for the network): item index * 10 + team slot."""
    return ITEM_IDS.index(item) * 10 + target


def item_from_code(code):
    return ITEM_IDS[code // 10], code % 10


def item_usable(item, fighter):
    """None if `item` would do something to `fighter`, else why it wouldn't."""
    if item == "rare-candy":
        return "Rare Candy is used from your bag, outside battles."
    if item in ("revive", "max-revive"):
        return None if fighter.fainted else f"{fighter.short} hasn't fainted."
    if fighter.fainted:
        return f"{fighter.short} has fainted - it needs a Revive."
    if item in ("potion", "super-potion", "hyper-potion", "max-potion"):
        return None if fighter.hp < fighter.max_hp else f"{fighter.short}'s HP is already full."
    if item == "full-heal":
        return None if fighter.status or fighter.confused else f"{fighter.short} has no status condition."
    if item == "full-restore":
        return None if fighter.hp < fighter.max_hp or fighter.status or fighter.confused \
            else f"{fighter.short} is already in perfect shape."
    if item in X_ITEMS:
        return None
    return "That item can't be used here."


class BattleError(Exception):
    """Something about a team or a choice that isn't allowed, in plain words."""


def moves_data():
    global _moves
    if _moves is None:
        _moves = json.loads((DATA / "moves.json").read_text())
        if "hidden-power" in _moves:          # the newer games' Hidden Power: always 60 power
            _moves["hidden-power"] = dict(_moves["hidden-power"], power=60,
                                          effect="Its type depends on the user's IVs: every Pokemon's is its own.")
    return _moves


# Hidden Power's type, from the lowest bit of each IV (the games' formula)
HIDDEN_POWER_TYPES = ["fighting", "flying", "poison", "ground", "rock", "bug", "ghost", "steel",
                      "fire", "water", "grass", "electric", "psychic", "ice", "dragon", "dark"]


def hidden_power_type(ivs):
    """The type of a Pokemon's Hidden Power: each IV's lowest bit, in the order
    HP, Attack, Defense, Speed, Sp. Atk, Sp. Def, makes a number 0-63 that
    picks one of 16 types (never Normal or Fairy). Perfect IVs give Dark."""
    ivs = clean_ivs(ivs)
    order = ["hp", "attack", "defense", "speed", "special-attack", "special-defense"]
    bits = sum((ivs[s] & 1) << i for i, s in enumerate(order))
    return HIDDEN_POWER_TYPES[bits * 15 // 63]


def move_for(fighter, name):
    """A move's data as this Pokemon uses it: Hidden Power takes its type from its IVs."""
    d = moves_data()[name]
    if name == "hidden-power" and fighter is not None:
        d = dict(d, type=hidden_power_type(getattr(fighter, "ivs", None)))
    return d


def learnsets():
    global _learnsets
    if _learnsets is None:
        _learnsets = json.loads((DATA / "learnsets.json").read_text())
    return _learnsets


def growth_data():
    global _growth
    if _growth is None:
        _growth = json.loads((DATA / "growth.json").read_text())
    return _growth


# -- levels and experience ------------------------------------------------------
def exp_for_level(level, rate):
    """Total experience needed to reach `level` on a growth rate (the games' curves)."""
    n = max(1, min(MAX_LEVEL, level))
    if n == 1:
        return 0
    if rate == "fast":
        return 4 * n ** 3 // 5
    if rate == "medium":                      # "Medium Fast"
        return n ** 3
    if rate == "medium-slow":
        return max(0, 6 * n ** 3 // 5 - 15 * n ** 2 + 100 * n - 140)
    if rate == "slow":
        return 5 * n ** 3 // 4
    if rate == "slow-then-very-fast":          # "Erratic"
        if n < 50:
            return n ** 3 * (100 - n) // 50
        if n < 68:
            return n ** 3 * (150 - n) // 100
        if n < 98:
            return n ** 3 * ((1911 - 10 * n) // 3) // 500
        return n ** 3 * (160 - n) // 100
    if rate == "fast-then-very-slow":          # "Fluctuating"
        if n < 15:
            return n ** 3 * ((n + 1) // 3 + 24) // 50
        if n < 36:
            return n ** 3 * (n + 14) // 50
        return n ** 3 * (n // 2 + 32) // 50
    return n ** 3


def growth_rate(name):
    return growth_data().get(name, {}).get("growth", "medium")


def level_for_exp(exp, rate):
    level = 1
    while level < MAX_LEVEL and exp >= exp_for_level(level + 1, rate):
        level += 1
    return level


def exp_gained(fainted_name, fainted_level, winner_level, trainer_battle=True):
    """Experience for beating a Pokemon (the modern games' scaled formula):
    more for beating a stronger Pokemon, much less for beating a weaker one."""
    b = growth_data().get(fainted_name, {}).get("base_exp", 64)
    L, Lp = fainted_level, winner_level
    exp = (b * L / 5) * ((2 * L + 10) / (L + Lp + 10)) ** 2.5 + 1
    return max(1, math.floor(exp * (1.5 if trainer_battle else 1)))


def available():
    """None if battles can run here, else the reason (plain words)."""
    try:
        moves_data(), learnsets()
    except (OSError, ValueError):
        return "Battle data is missing. Run `poketerm --update` to reinstall it."
    return None


def species_data():
    """Every Pokemon's types, base stats and colour, from one bundled file
    (battle_data/species.json) - read once, instead of a file per Pokemon."""
    global _species
    if _species is None:
        try:
            _species = json.loads((DATA / "species.json").read_text())
        except (OSError, ValueError):
            return {}                   # not remembered: it's read again next time
    return _species


def _species_entry(name):
    entry = species_data().get(name)
    if entry is None:                             # not bundled: its own cached file
        entry = json.loads((SPECIES / f"{name}.json").read_text())
    return entry


def species(name):
    data = _species_entry(name)
    return {"types": data["types"], "base": dict(data["stats"]), "weight": data.get("weight") or 100,
            "gender_rate": data.get("gender_rate", 4), "happiness": data.get("happiness", 70),
            "abilities": list(data.get("abilities") or []), "ev_yield": dict(data.get("ev_yield") or {})}


def types_of(name):
    """A Pokemon's types ([] if unknown)."""
    try:
        return list(_species_entry(name).get("types", []))[:2]
    except (OSError, ValueError, KeyError, AttributeError):
        return []


def colour_of(name):
    """A Pokemon's colour category from PokeAPI ("red", "green"...), or None."""
    try:
        return _species_entry(name).get("color")
    except (OSError, ValueError, KeyError, AttributeError):
        return None


def evolution_data():
    """evolution.json (tools/build_battle_data.py): level-up evolutions, what each
    Pokemon evolves from, start levels, legendaries. Empty if it's missing."""
    global _evolution
    if _evolution is None:
        try:
            _evolution = json.loads((DATA / "evolution.json").read_text())
        except (OSError, ValueError):
            return {}                   # not remembered: it's read again next time
    return _evolution


def pre_evolutions(name):
    """What `name` evolved from, nearest first (e.g. venusaur: ivysaur, bulbasaur)."""
    came_from, out = evolution_data().get("from", {}), []
    while name in came_from and came_from[name] not in out and len(out) < 4:
        name = came_from[name]
        out.append(name)
    return out


def learnable(name, level):
    """Every move `name` can have learned by `level` (level-up moves, in order),
    including moves it learned before it evolved, as in the games."""
    seen = []
    for who in [name] + pre_evolutions(name):
        for lv, mv in learnsets().get(who, {}).get("moves", []):
            if lv <= level and mv in moves_data() and mv not in seen:
                seen.append(mv)
    return seen


def new_moves_at(name, level):
    """The moves `name` learns on reaching exactly `level`."""
    return [mv for lv, mv in learnsets().get(name, {}).get("moves", [])
            if lv == level and mv in moves_data()]


def valid_moves(name, level, moves):
    """True if `moves` (a Pokemon's saved moves) are 1-4 different moves it
    could really know at `level`."""
    known = set(moves_data()) if name == "smeargle" else learnable(name, level)    # Sketch: any move, for good
    return (isinstance(moves, list) and 1 <= len(moves) <= 4 and len(set(moves)) == len(moves)
            and all(isinstance(m, str) and m in known for m in moves))


def moveset(name, level):
    """The moves a Pokemon of `name` knows at `level` before anyone has chosen:
    the last four it learned by levelling up (a new Pokemon: its base moves).
    If none of them can do damage, the newest damaging move it knows replaces
    the oldest, so it can always fight."""
    entry = learnsets().get(name)
    if not entry:
        return []
    known = []
    for lv, mv in entry["moves"]:
        if lv <= level and mv in moves_data():
            if mv in known:
                known.remove(mv)
            known.append(mv)
    four = known[-4:]
    if four and not any(moves_data()[m]["class"] != "status" for m in four):
        damaging = [m for m in known if moves_data()[m]["class"] != "status"]
        if damaging:
            four = [damaging[-1]] + four[1:]
    return four


def clean_ivs(ivs):
    """A Pokemon's IVs (0-31 per stat), or perfect 31s for one without any
    (computer trainers' Pokemon come with their own: see gyms.trainer_iv)."""
    if isinstance(ivs, dict) and all(isinstance(ivs.get(s), int) and not isinstance(ivs.get(s), bool)
                                     and 0 <= ivs[s] <= IV_MAX for s in STAT_NAMES):
        return {s: ivs[s] for s in STAT_NAMES}
    return {s: IV_MAX for s in STAT_NAMES}


def clean_evs(evs):
    """EVs: up to 252 per stat, 510 in all (as in the games)."""
    out, total = {}, 0
    for s in STAT_NAMES:
        v = evs.get(s) if isinstance(evs, dict) else None
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            v = min(v, 252, 510 - total)
            if v > 0:
                out[s], total = v, total + v
    return out


def random_ivs(rng=random):
    """New IVs for a Pokemon just caught: 0-31 for each stat, as in the games."""
    return {s: rng.randint(0, IV_MAX) for s in STAT_NAMES}


def stat_value(stat, base, nature, level, iv=IV_MAX, ev=0):
    """A stat at `level`: the games' formula (IVs, EVs and nature)."""
    if stat == "hp":
        return math.floor((2 * base + iv + ev // 4) * level / 100) + level + 10
    value = math.floor((2 * base + iv + ev // 4) * level / 100) + 5
    up, down = NATURE_STATS.get(nature, (None, None))
    if stat == up:
        value = math.floor(value * 1.1)
    elif stat == down:
        value = math.floor(value * 0.9)
    return value


def effectiveness(move_type, defender_types):
    mult = 1.0
    for t in defender_types:
        mult *= CHART.get(move_type, {}).get(t, 1)
    return mult


def stage_multiplier(stage, accuracy=False):
    if accuracy:
        return (3 + stage) / 3 if stage >= 0 else 3 / (3 - stage)
    return (2 + stage) / 2 if stage >= 0 else 2 / (2 - stage)


# Moves whose names aren't just their id in title case
MOVE_NAMES = {"u-turn": "U-turn", "x-scissor": "X-Scissor", "double-edge": "Double-Edge", "will-o-wisp": "Will-O-Wisp",
              "soft-boiled": "Soft-Boiled", "self-destruct": "Self-Destruct", "lock-on": "Lock-On",
              "wake-up-slap": "Wake-Up Slap", "mud-slap": "Mud-Slap", "freeze-dry": "Freeze-Dry",
              "power-up-punch": "Power-Up Punch", "trick-or-treat": "Trick-or-Treat", "baby-doll-eyes": "Baby-Doll Eyes",
              "kings-shield": "King's Shield", "forests-curse": "Forest's Curse", "natures-madness": "Nature's Madness",
              "lands-wrath": "Land's Wrath", "multi-attack": "Multi-Attack", "v-create": "V-create",
              "topsy-turvy": "Topsy-Turvy", "kings-rock": "King's Rock", "up-grade": "Up-Grade",
              "rks-system": "RKS System"}


def pretty(name):
    """A move's (or anything's) id as the games write it: "thunder-punch" -> "Thunder Punch"."""
    return MOVE_NAMES.get(name) or (name or "").replace("-", " ").title()


def pretty_ability(ability):
    return pretty(ability) if ability else "ability"


def item_name(item):
    """A held item's or a battle item's name."""
    return ITEM_NAMES.get(item) or _items.name(item)


def items_is_berry(item):
    return _items.is_berry(item)


def default_ability(rec):
    """The ability of a Pokemon whose record doesn't say (a computer trainer's,
    or one from before abilities): one of its species' normal abilities, picked
    from its id the way collection.ability_for does, so it's always the same."""
    choices = species(rec["name"]).get("abilities") or []
    if not choices:
        return None
    pid = rec.get("id") or ""
    roll = hashlib.sha256(f"poketerm-ability:{pid}".encode()).digest()[0] if pid else 0
    return choices[roll % len(choices)]


class Fighter:
    """One Pokemon in a battle."""

    def __init__(self, rec):
        self.name = rec["name"]
        self.shiny = bool(rec.get("shiny"))
        self.nickname = rec.get("nickname")
        self.nature = rec.get("nature") or "Hardy"
        self.id = rec.get("id", "")
        self.rate = growth_rate(self.name)
        self.exp = max(0, int(rec.get("exp") or 0))
        self.level = level_for_exp(self.exp, self.rate)
        self.gained = 0                 # experience earned in this battle
        self.fought = set()             # opponents' Pokemon it has faced (they share experience)
        sp = species(self.name)
        self.base_types = list(sp["types"])
        self.types = list(sp["types"])
        self.base = sp["base"]
        self.ivs = clean_ivs(rec.get("ivs"))
        self.evs = clean_evs(rec.get("evs"))
        sp_all = species(self.name)
        self.gender = rec.get("gender") if rec.get("gender") in ("male", "female") else None
        self.base_ability = rec.get("ability") if isinstance(rec.get("ability"), str) else default_ability(rec)
        f = rec.get("friendship")
        self.friendship = f if isinstance(f, int) and not isinstance(f, bool) and 0 <= f <= 255 else sp_all.get("happiness", 70)
        self.start_friendship = self.friendship
        self.item = rec.get("held") if isinstance(rec.get("held"), str) else None
        self.original_item = self.item  # what it holds after the battle, unless...
        self.lost_item = False          # ...it used it up (ate its berry, flung it...), as in the games
        self.item_used = False          # it has lost an item in this battle (Unburden)
        self.consumed = None            # the last item it used up (Recycle)
        self.weight = sp_all.get("weight") or 100
        self.ev_yield = sp_all.get("ev_yield") or {}
        # The highest level it obeys you at (your badges decide it, as in the
        # games; see gyms.obedience_level). Above it, it may not do as it's told.
        obey = rec.get("obey")
        self.obey = obey if isinstance(obey, int) and not isinstance(obey, bool) and 1 <= obey <= MAX_LEVEL else MAX_LEVEL
        self.stats = self.calc_stats()
        self.max_hp = self.hp = self.stats["hp"]
        saved = rec.get("moves")
        fixed = rec.get("trainer_moves")        # a Gym Leader's moveset from the games (never from the network)
        if isinstance(fixed, list) and 1 <= len(fixed) <= 4 and len(set(fixed)) == len(fixed) \
                and all(m in moves_data() for m in fixed):
            self.moves = list(fixed)
        else:
            self.moves = list(saved) if valid_moves(self.name, self.level, saved) else moveset(self.name, self.level)
        self.to_learn = []              # moves reached by levelling up in this battle (offered afterwards)
        self.level_ups = []             # {level, before, after}: stats each time it grew a level (for the popup)
        if not self.moves:
            raise BattleError(f"{self.label} doesn't know any moves poketerm can use yet.")
        self.pp = [moves_data()[m]["pp"] or 10 for m in self.moves]
        self.status, self.sleep_turns, self.toxic_n = None, 0, 0
        self.fainted_said = False       # its fainting has been dealt with (experience shared...)
        self.sketched = False           # learned a move for good with Sketch (saved afterwards)
        self.evs_gained = {}            # EVs earned in this battle (saved afterwards)
        self.reset_volatile()

    def kept_moves(self):
        """The moves it knows after the battle: not ones it has only for now
        (Transform, Mimic), but a move it Sketched, for good."""
        moves = list(self._saved_moves if self.transformed else self.moves)
        if not self.transformed:
            for i, (move, _pp) in self.mimicked.items():
                moves[i] = move
        return moves

    def calc_stats(self):
        stats = {s: stat_value(s, self.base.get(s, 50), self.nature, self.level, self.ivs[s], self.evs.get(s, 0))
                 for s in STAT_NAMES}
        if self.name == "shedinja":
            stats["hp"] = 1                 # always exactly 1 HP, as in the games
        return stats

    def reset_volatile(self):
        """Everything that ends when it leaves the field (or the battle starts)."""
        self.stages = {s: 0 for s in BOOSTABLE}
        self.confused = 0
        self.flinched = False
        self.protected = False          # Protect/Detect this turn
        self.protect_streak = 0         # used them turn after turn (each less likely to work)
        self.charging = None            # the move it's charging (two-turn moves), by index
        self.hidden = None              # "air"/"ground"/"water"/"gone" during Fly, Dig, Dive...
        self.recharging = None          # must rest next turn after Hyper Beam... (the move's index)
        self.bound = 0                  # turns left trapped by Fire Spin, Wrap...
        self.bound_by = None            # (side, team index, move) of the one trapping it
        self.seeded = False             # Leech Seed
        # Restored on switching out: Transform, type and ability changes
        if getattr(self, "transformed", False):
            self.stats, self.moves, self.pp = self._saved_stats, self._saved_moves, self._saved_pp
        self.transformed = False
        for i, (move, pp) in getattr(self, "mimicked", {}).items():
            self.moves[i], self.pp[i] = move, pp            # Mimic lasts while it's out
        self.mimicked = {}
        self.types = list(self.base_types)
        self.ability = self.base_ability
        self.ability_off = False        # Gastro Acid
        self.substitute = 0             # HP of its substitute
        self.taunt = self.encore = self.disable = self.yawn = self.perish = self.magnet_rise = 0
        self.encore_idx = self.disable_idx = None
        self.lock_idx, self.lock_turns = None, 0          # Thrash, Outrage, Petal Dance, Uproar, Rollout
        self.rollout = 0
        self.uproar = 0
        self.bide = None                # [turns left, damage stored]
        self.focus_energy = self.endure = self.infatuated = self.cursed = False
        self.destiny_bond = self.aqua_ring = self.ingrain = self.trapped = self.charged = False
        self.defense_curl = self.minimized = self.flash_fire = self.foresight = self.grounded = False
        self.torment = self.tar_shot = self.octolock = self.grudge = self.magic_coat = False
        self.stockpile = 0
        self.laser_focus = self.lock_on = 0
        self.fury_cutter = 0
        self.last_move = None           # the name of the last move it used (Encore, Disable, Mimic...)
        self.last_failed = False        # Stomping Tantrum
        self.entered = 0                # the turn it came out on (Fake Out works on its first turn)
        self.loafing = False            # Truant: it loafs around every other turn
        self.moved = False              # has it moved this turn (Payback, Bolt Beak...)
        self.hit_this_turn = None       # {"damage", "class", "by"} the last hit it took this turn
        self.roosting = False
        self.substitute_hit = False     # the last hit landed on its substitute, not on it
        self.imprisoning = False        # Imprison: the other side can't use moves it knows
        self.electrified = False        # Electrify: its move this turn is Electric

    owner = ""                      # set by its Side: the trainer's name

    @property
    def short(self):
        """Its nickname or species name, e.g. "Sparky" or "Charizard"."""
        return self.nickname or self.name.replace("-", " ").title()

    @property
    def label(self):
        """How battle messages name it, e.g. "Ash's Charizard" (both trainers may
        have a Charizard; each screen shows its own as "Your Charizard")."""
        return f"{self.owner}'s {self.short}" if self.owner else self.short

    @property
    def fainted(self):
        return self.hp <= 0

    def stat(self, s):
        value = self.stats[s] * stage_multiplier(self.stages[s])
        if s == "speed" and self.status == "paralysis":
            value *= 0.5
        return value

    def public(self):
        """What the other trainer sees of this Pokemon."""
        return {"name": self.name, "shiny": self.shiny, "nickname": self.nickname, "hp": self.hp,
                "max_hp": self.max_hp, "status": self.status, "types": self.types, "level": self.level}

    def add_evs(self, yield_):
        """EVs for defeating a Pokemon (its species' EV yield), up to 252 per
        stat and 510 in all. Its stats use them from its next level up."""
        for s in STAT_NAMES:
            room = min(252 - self.evs.get(s, 0), 510 - sum(self.evs.values()))
            add = min(max(0, int(yield_.get(s) or 0)), room)
            if add > 0:
                self.evs[s] = self.evs.get(s, 0) + add
                self.evs_gained[s] = self.evs_gained.get(s, 0) + add

    def gain_exp(self, amount, say, quiet=False):
        """Add experience; level up (stats and new moves) as it's earned.
        quiet: don't announce the experience itself (the Exp. Share's)."""
        if self.level >= MAX_LEVEL:
            return
        self.exp += amount
        self.gained += amount
        if not quiet:
            say(f"{self.label} gained {amount} Exp. Points!")
        while self.level < MAX_LEVEL and self.exp >= exp_for_level(self.level + 1, self.rate):
            self.level += 1
            old_max, before = self.max_hp, dict(self.stats)
            self.stats = self.calc_stats()
            self.level_ups.append({"level": self.level, "before": before, "after": dict(self.stats)})
            self.max_hp = self.stats["hp"]
            if not self.fainted:
                self.hp += self.max_hp - old_max
            say(f"{self.label} grew to Lv. {self.level}!")
            self.friendship = min(255, self.friendship + (5 if self.friendship < 100 else 3 if self.friendship < 200 else 2))
            # New moves are offered after the battle (the trainer chooses what to
            # forget), so both computers' battles stay identical meanwhile.
            for mv in new_moves_at(self.name, self.level):
                if mv not in self.moves and mv not in self.to_learn:
                    self.to_learn.append(mv)
        if self.level >= MAX_LEVEL:
            self.exp = exp_for_level(MAX_LEVEL, self.rate)


class Side:
    def __init__(self, trainer, team):
        self.trainer = trainer
        self.team = [Fighter(r) for r in team]
        for f in self.team:
            f.owner = trainer
        self.active = 0

    @property
    def current(self):
        return self.team[self.active]

    def can_switch_to(self):
        return [i for i, f in enumerate(self.team) if i != self.active and not f.fainted]

    @property
    def lost(self):
        return all(f.fainted for f in self.team)


# -- the computer opponent (practice battles) --------------------------------
HAZARDS = {"spikes": 3, "toxic-spikes": 2, "stealth-rock": 1, "sticky-web": 1}


def ai_choice(battle, s):
    """A sensible move for the computer: mostly its best expected damage, a
    status move when it would do something useful, a little randomness so it
    isn't predictable, and a fresh Pokemon with a good type match-up when one
    faints."""
    side, foe = battle.sides[s], battle.sides[1 - s].current
    if battle.needs_switch(s):
        options = side.can_switch_to()
        return ("switch", max(options, key=lambda i: _matchup(side.team[i], foe)))
    me = side.current
    best, best_score = None, -1
    for kind, idx in battle.valid_choices(s):
        if kind != "move":
            continue
        name = "struggle" if idx == -1 else me.moves[idx]
        mv = STRUGGLE if idx == -1 else moves_data()[name]
        if mv["class"] == "status":
            score = _status_score(battle, s, me, foe, name, mv)
        else:
            move_type = battle._move_type(me, name, mv)
            mult = battle._eff(move_type, foe, me, name)
            if battle._immunity(me, foe, name, mv, move_type) is not None:
                mult = 0
            fixed = battle._fixed_damage(me, foe, name, quiet=True)
            if fixed is not None:                   # a set amount: what share of the foe's HP it takes
                mult = 1 if mult else 0
                power = min(150, 200 * fixed / max(1, foe.max_hp))
            else:
                power = battle._power(me, foe, name, mv, s, quiet=True)
            if mv["category"] == "ohko":
                power = 150 if me.level >= foe.level else 0
            score = power * (mv["accuracy"] or 100) / 100 * mult
            score *= 1.5 if move_type in me.types else 1
            if name in SELF_KO:
                score *= 0.3 if me.hp * 2 > me.max_hp else 1
            if name in RECHARGE or name in CHARGE:
                score *= 0.7
        score *= battle.rng.uniform(0.8, 1.2)
        if score > best_score:
            best, best_score = ("move", idx), score
    return best


def _status_score(battle, s, me, foe, name, mv):
    """How useful a status move is right now (0: it would fail or do nothing)."""
    fx, foe_fx = battle.side_fx[s], battle.side_fx[1 - s]
    first_turns = battle.turn - me.entered <= 1
    if name in PROTECT:
        return 10 if me.protect_streak == 0 else 1
    if name in HAZARDS:
        return 30 if foe_fx.get(name, 0) < HAZARDS[name] and len(battle.sides[1 - s].can_switch_to()) else 0
    if name in ("reflect", "light-screen", "aurora-veil", "safeguard", "mist", "tailwind"):
        return 0 if fx.get(name) else 22
    if name in ("rain-dance", "sunny-day", "sandstorm", "hail", "snowscape"):
        return 0 if battle.weather else 18
    if name in ("electric-terrain", "grassy-terrain", "misty-terrain", "psychic-terrain"):
        return 0 if battle.terrain else 18
    if name in ("trick-room", "gravity", "magic-room", "wonder-room"):
        return 0 if getattr(battle, name.replace("-", "_")) else (20 if name == "trick-room" and
                                                                    battle._speed(me) < battle._speed(foe) else 5)
    if name == "substitute":
        return 0 if me.substitute or me.hp * 4 <= me.max_hp else 15
    if name == "leech-seed":
        return 0 if foe.seeded or "grass" in foe.types else 25
    if name in ("taunt", "encore", "disable", "torment", "attract", "yawn", "curse", "destiny-bond", "perish-song",
                "mean-look", "block", "spider-web", "ingrain", "aqua-ring", "wish", "focus-energy", "lock-on",
                "mind-reader", "stockpile", "charge", "magnet-rise", "laser-focus"):
        return 12 if first_turns else 6
    if name in ("rest",):
        return 30 if me.hp * 3 < me.max_hp or me.status else 0
    if name in ("belly-drum",):
        return 25 if me.hp * 3 > me.max_hp * 2 else 0
    if name in ("haze",):
        return 25 if sum(foe.stages.values()) >= 2 else 0
    if name in ("splash", "celebrate", "hold-hands", "happy-hour"):
        return 0
    useful = 0
    if mv["healing"]:
        useful = max(useful, 35 if me.hp * 2 < me.max_hp else 0)
    if mv["ailment"] not in ("none", "unknown", "trap"):
        target = me if mv["target"] == "user" else foe
        if mv["ailment"] == "confusion":
            useful = max(useful, 0 if target.confused else 15)
        elif not target.status:
            immune = battle._eff(mv["type"], target, me) == 0 and mv["type"] == "electric"
            useful = max(useful, 0 if immune else 25)
    if mv["stats"]:
        target = me if mv["target"] in ("user", "users-field", "user-and-allies") else foe
        up = sum(c for _, c in mv["stats"])
        room = any(-6 < target.stages.get(k, 0) < 6 for k, _ in mv["stats"])
        if room and ((target is me and up > 0) or (target is foe and up < 0)):
            useful = max(useful, 18 if first_turns else 9)
    return useful if useful else 3


def _matchup(f, foe):
    attack = max((effectiveness(t, foe.types) for t in f.types), default=1)
    defend = max((effectiveness(t, f.types) for t in foe.types), default=1)
    return attack - defend + f.hp / f.max_hp


# The battle itself (it uses everything above; imported last on purpose).
from battle_engine import Battle  # noqa: E402,F401
