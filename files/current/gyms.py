"""Gyms and the Elite Four: Kanto's 8 gym leaders from Level 10 to 60, then
the Elite Four from 60 to 100 (the last, Lance, fields an all Level 100 team).
Each one unlocks when you've beaten the one before it.

Every leader uses their real team from Pokemon Red and Blue (the same as
FireRed and LeafGreen): Brock's Geodude and Onix, Misty's Staryu and Starmie,
through to Lance's Dragonite. Their levels are fitted into poketerm's level
ranges, keeping each team's order of strength: the Pokemon that was strongest
in the games is strongest here.
"""
import random

# (title, leader, type, badge, (lowest level, highest level),
#  [(Pokemon, its level in Red and Blue), ...] in the order they're sent out)
KANTO = [
    ("Gym 1", "Brock", "rock", "Boulder Badge", (10, 12),
     [("geodude", 12), ("onix", 14)]),
    ("Gym 2", "Misty", "water", "Cascade Badge", (15, 20),
     [("staryu", 18), ("starmie", 21)]),
    ("Gym 3", "Lt. Surge", "electric", "Thunder Badge", (21, 26),
     [("voltorb", 21), ("pikachu", 18), ("raichu", 24)]),
    ("Gym 4", "Erika", "grass", "Rainbow Badge", (27, 32),
     [("victreebel", 29), ("tangela", 24), ("vileplume", 29)]),
    ("Gym 5", "Koga", "poison", "Soul Badge", (33, 38),
     [("koffing", 37), ("muk", 39), ("koffing", 37), ("weezing", 43)]),
    ("Gym 6", "Sabrina", "psychic", "Marsh Badge", (40, 46),
     [("kadabra", 38), ("mr-mime", 37), ("venomoth", 38), ("alakazam", 43)]),
    ("Gym 7", "Blaine", "fire", "Volcano Badge", (47, 53),
     [("growlithe", 42), ("ponyta", 40), ("rapidash", 42), ("arcanine", 47)]),
    ("Gym 8", "Giovanni", "ground", "Earth Badge", (54, 60),
     [("rhyhorn", 45), ("dugtrio", 42), ("nidoqueen", 44), ("nidoking", 45), ("rhydon", 50)]),
    ("Elite Four 1", "Lorelei", "ice", None, (60, 70),
     [("dewgong", 54), ("cloyster", 53), ("slowbro", 54), ("jynx", 56), ("lapras", 56)]),
    ("Elite Four 2", "Bruno", "fighting", None, (70, 80),
     [("onix", 53), ("hitmonchan", 55), ("hitmonlee", 55), ("onix", 56), ("machamp", 58)]),
    ("Elite Four 3", "Agatha", "ghost", None, (80, 90),
     [("gengar", 56), ("golbat", 56), ("haunter", 55), ("arbok", 58), ("gengar", 60)]),
    ("Elite Four 4", "Lance", "dragon", None, (100, 100),
     [("gyarados", 58), ("dragonair", 56), ("dragonair", 56), ("aerodactyl", 60), ("dragonite", 62)]),
]
# The Elite Four's rematch teams from FireRed and LeafGreen, which they use
# once you've been Champion: from your second run on, every one at Level 100.
REMATCH = {
    "Lorelei": ["dewgong", "cloyster", "piloswine", "jynx", "lapras"],
    "Bruno": ["steelix", "hitmonchan", "hitmonlee", "steelix", "machamp"],
    "Agatha": ["gengar", "crobat", "misdreavus", "arbok", "gengar"],
    "Lance": ["gyarados", "dragonite", "kingdra", "aerodactyl", "dragonite"],
}

# The Gym Leaders' movesets from FireRed and LeafGreen, in team order: each
# ace knows the TM its leader gives you (Brock's Rock Tomb, Misty's Water
# Pulse...). A move the newer games dropped (Sonic Boom, Constrict, Barrier)
# leaves its slot to one of the Pokemon's own level-up moves.
GYM_MOVES = {
    "Brock": [["tackle", "defense-curl"], ["tackle", "bind", "rock-tomb"]],
    "Misty": [["tackle", "harden", "recover", "water-pulse"], ["swift", "recover", "rapid-spin", "water-pulse"]],
    "Lt. Surge": [["sonic-boom", "tackle", "screech", "shock-wave"],
                  ["quick-attack", "thunder-wave", "double-team", "shock-wave"],
                  ["quick-attack", "thunder-wave", "double-team", "shock-wave"]],
    "Erika": [["stun-spore", "acid", "poison-powder", "giga-drain"], ["poison-powder", "constrict", "ingrain", "giga-drain"],
              ["sleep-powder", "acid", "stun-spore", "giga-drain"]],
    "Koga": [["self-destruct", "sludge", "smokescreen", "toxic"], ["minimize", "sludge", "acid-armor", "toxic"],
             ["self-destruct", "sludge", "smokescreen", "toxic"], ["tackle", "sludge", "smokescreen", "toxic"]],
    "Sabrina": [["psybeam", "reflect", "future-sight", "calm-mind"], ["barrier", "psybeam", "baton-pass", "calm-mind"],
                ["psybeam", "gust", "leech-life", "supersonic"], ["psychic", "recover", "future-sight", "calm-mind"]],
    "Blaine": [["bite", "roar", "take-down", "fire-blast"], ["stomp", "bounce", "fire-spin", "fire-blast"],
               ["stomp", "bounce", "fire-spin", "fire-blast"], ["bite", "roar", "take-down", "fire-blast"]],
    "Giovanni": [["take-down", "rock-blast", "scary-face", "earthquake"], ["slash", "sand-tomb", "mud-slap", "earthquake"],
                 ["body-slam", "double-kick", "poison-sting", "earthquake"],
                 ["thrash", "double-kick", "poison-sting", "earthquake"],
                 ["take-down", "rock-blast", "scary-face", "earthquake"]],
}
# The items each trainer uses in battle (FireRed and LeafGreen): healing when
# their Pokemon is in danger, a Full Heal for a status condition.
GYM_ITEMS = {
    "Brock": [], "Misty": ["super-potion"], "Lt. Surge": ["super-potion", "full-heal"],
    "Erika": ["hyper-potion", "full-heal"], "Koga": ["hyper-potion", "hyper-potion", "full-heal"],
    "Sabrina": ["hyper-potion", "hyper-potion", "full-heal"], "Blaine": ["hyper-potion", "hyper-potion", "full-heal"],
    "Giovanni": ["hyper-potion", "hyper-potion", "full-heal"],
}

# (title, leader, type, badge, (lowest level, highest level), team size)
LEADERS = [(title, leader, kind, badge, levels, len(team)) for title, leader, kind, badge, levels, team in KANTO]
GYM_COUNT = 8


def is_elite(index):
    return index >= GYM_COUNT


def your_team_size(index):
    """How many Pokemon you bring: 3 against a leader with up to 3, otherwise 6."""
    return 3 if LEADERS[index][5] <= 3 else 6


def trainer_iv(index):
    """Every IV of this trainer's Pokemon, as in FireRed and LeafGreen, where each
    trainer has one IV value (0-255) and every stat gets value x 31 / 255: the
    Gym Leaders 0 (so 0 IVs), the Elite Four 250 (30) and, once you've been
    Champion, their rematch teams 255 (perfect 31s)."""
    if not is_elite(index):
        return 0
    return 31 if elite_run() >= 2 else 250 * 31 // 255


def team(index):
    """The leader's real team: [{name, nature, exp, id}] in the order they're sent
    out, at levels fitted into their range (their strongest Pokemon at the top).
    The Elite Four bring their rematch teams, all Level 100, after your first
    time as Champion."""
    import battle
    import collection
    low, high = KANTO[index][4]
    members = KANTO[index][5]
    if is_elite(index) and elite_run() >= 2:
        members, (low, high) = [(name, 100) for name in REMATCH[KANTO[index][1]]], (100, 100)
    rng = random.Random(f"poketerm-gym-{index}")          # the same natures every time
    lo_real = min(lv for _, lv in members)
    hi_real = max(lv for _, lv in members)
    out = []
    sets = GYM_MOVES.get(KANTO[index][1]) if not is_elite(index) else None
    for n, (name, real) in enumerate(members):
        share = (real - lo_real) / (hi_real - lo_real) if hi_real > lo_real else 1
        level = round(low + (high - low) * share)
        rec = {"name": name, "nature": rng.choice(collection.NATURES),
               "exp": battle.exp_for_level(level, battle.growth_rate(name)), "id": "",
               "ivs": {s: trainer_iv(index) for s in battle.STAT_NAMES}}
        if sets:
            rec["trainer_moves"] = _trainer_moves(name, level, sets[n])
        out.append(rec)
    return out


def _trainer_moves(name, level, wanted):
    """A leader's moveset from the games, each move poketerm has kept; any slot
    left over gets one of the Pokemon's own level-up moves."""
    import battle
    moves = [m for m in wanted if m in battle.moves_data()]
    for m in reversed(battle.moveset(name, level)):
        if len(moves) >= len(wanted):
            break
        if m not in moves:
            moves.append(m)
    return moves[:4]


def trainer_items(index):
    """The items a Gym Leader or Elite Four member uses in the battle: the
    leaders' from FireRed and LeafGreen; the Elite Four carry two Full
    Restores, as in the games, and one more for each run after your second
    (up to four), so each new run is harder."""
    if not is_elite(index):
        return list(GYM_ITEMS.get(KANTO[index][1], []))
    return ["full-restore"] * elite_heals()


def _gyms_beaten():
    """How many of the 8 gyms you've beaten in order."""
    try:
        import battle_record
        won = {b.get("gym") for b in battle_record.history() if b.get("kind") == "gym" and b.get("won")}
    except Exception:
        won = set()
    n = 0
    while n in won and n < GYM_COUNT:
        n += 1
    return n


# -- the Elite Four ------------------------------------------------------------
# As in the games, the Elite Four are one challenge: beat all four in a row to
# become Champion. Lose to any of them and it starts again from Lorelei. Once
# you're Champion you can challenge them all again (each time is harder), but
# re-beating Lance alone never makes you Champion again.

def _elite_file():
    import battle_record
    return battle_record.LOG.with_name("elite.json")


def elite_state():
    """{"titles": times you've been Champion, "progress": 0-4 beaten in this run}."""
    try:
        import json
        data = json.loads(_elite_file().read_text())
        titles, progress = int(data.get("titles", 0)), int(data.get("progress", 0))
        return {"titles": max(0, titles), "progress": max(0, min(4, progress))}
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    # Never saved: Elite Four wins from before this existed still count.
    try:
        import battle_record
        won = {b.get("gym") for b in battle_record.history() if b.get("kind") == "elite" and b.get("won")}
    except Exception:
        won = set()
    n = 0
    while GYM_COUNT + n in won and n < 4:
        n += 1
    return {"titles": 1 if n == 4 else 0, "progress": n}


def _save_elite(state):
    import json
    import os
    f = _elite_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps(state))
    os.replace(tmp, f)


def elite_run():
    """Which run at the Elite Four this is (1 the first time; it goes up each time
    you become Champion and challenge them again)."""
    st = elite_state()
    return st["titles"] + (1 if st["progress"] < 4 else 0)


def elite_heals():
    """Full Restores each Elite Four member carries: two, as in FireRed and
    LeafGreen, and one more for each run after your second (up to four)."""
    return 2 + max(0, min(2, elite_run() - 2))


def elite_result(index, won):
    """Record a battle against Elite Four member `index`. Returns True if it made
    you Champion. A loss sends the challenge back to the start."""
    st = elite_state()
    if st["progress"] >= 4 or index != GYM_COUNT + st["progress"]:
        return False                       # not the one you're due to face
    if not won:
        st["progress"] = 0
        _save_elite(st)
        return False
    st["progress"] += 1
    champion = st["progress"] == 4
    if champion:
        st["titles"] += 1
    _save_elite(st)
    return champion


def challenge_again():
    """After becoming Champion: start a new run at the Elite Four (from Lorelei)."""
    st = elite_state()
    if st["progress"] >= 4:
        st["progress"] = 0
        _save_elite(st)


def titles():
    return elite_state()["titles"]


def beaten():
    """How many leaders you've beaten in order (so index `beaten()` is the next to
    face): the gyms, then the Elite Four in this run."""
    gyms = _gyms_beaten()
    return gyms + (elite_state()["progress"] if gyms == GYM_COUNT else 0)


# The highest level a new catch can start at, by badges: the games' badge rules
# (FireRed/LeafGreen). Earning badges lets you catch stronger Pokemon.
CATCH_CAPS = [(8, 100), (6, 70), (4, 50), (2, 30), (0, 10)]


def catch_level_cap():
    """The highest level a Pokemon you catch now can start at."""
    won = len(badges())
    return next(cap for needed, cap in CATCH_CAPS if won >= needed)


def badges_for_level(level):
    """How many badges you need for a Pokemon of `level` to obey you (and to
    catch one that strong)."""
    return next(needed for needed, cap in reversed(CATCH_CAPS) if level <= cap)


def is_legendary(name):
    import battle
    data = battle.evolution_data()
    return name in data.get("legendary", []) or name in data.get("mythical", [])


def obedience_level(rec):
    """The highest level `rec` obeys you at in battle (the same badge levels as
    catching: 10, 30, 50, 70, then any). As in the games, a Pokemon you caught
    yourself always obeys; one you got in a trade, and legendary and mythical
    Pokemon, only obey once your badges allow their level."""
    limited = is_legendary(rec.get("name", "")) or bool(rec.get("history"))     # history: it came in a trade
    return catch_level_cap() if limited else 100


def badges():
    return [LEADERS[i][3] for i in range(min(beaten(), GYM_COUNT))]
