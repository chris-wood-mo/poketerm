import os
import sys
import json
import re
import fcntl
import readchar
from pathlib import Path
from datetime import date

POKEDEX_FILE = Path.home() / ".local/share/poketerm/pokedex.txt"
GEN_DIR = Path.home() / ".local/share/poketerm/gen_files"
TRAINER_FILE = Path.home() / ".local/share/poketerm/trainer.json"
RESET = "\033[0m"
BOLD = "\033[1m"
INVERT = "\033[7m"
RED = "\033[38;5;196m"
GREEN = "\033[38;5;46m"
YELLOW = "\033[38;5;226m"
CYAN = "\033[38;5;51m"
MAGENTA = "\033[38;5;201m"
ORANGE = "\033[38;5;208m"
LAVENDER = "\033[38;5;183m"
WIDTH = 85

gen_regions = {
    "gen1": "Kanto",
    "gen2": "Johto",
    "gen3": "Hoenn",
    "gen4": "Sinnoh",
    "gen5": "Unova",
    "gen6": "Kalos",
    "gen7": "Alola",
    "gen8": "Galar",
    "gen9": "Paldea"
}

SPECIAL_COLLECTIONS = {
    "all_legendaries": {
        "name": "Legendary Conqueror",
        "event": "Caught All Legendary Pokemon",
        "category": "special",
        "required": {
            # Gen 1
            "articuno", "zapdos", "moltres", "mewtwo",
            # Gen 2
            "raikou", "entei", "suicune", "lugia", "ho-oh", "celebi",
            # Gen 3
            "regirock", "regice", "registeel", "latias", "latios", 
            "kyogre", "groudon", "rayquaza", "jirachi", "deoxys",
            # Gen 4
            "uxie", "mesprit", "azelf", "dialga", "palkia", "heatran", 
            "regigigas", "giratina", "cresselia", "phione", "manaphy", 
            "darkrai", "shaymin", "arceus",
            # Gen 5
            "victini", "cobalion", "terrakion", "virizion", "tornadus", 
            "thundurus", "reshiram", "zekrom", "landorus", "kyurem", 
            "keldeo", "meloetta", "genesect",
            # Gen 6
            "xerneas", "yveltal", "zygarde", "diancie", "hoopa", "volcanion",
            # Gen 7
            "type-null", "silvally", "tapu-koko", "tapu-lele", "tapu-bulu", 
            "tapu-fini", "cosmog", "cosmoem", "solgaleo", "lunala", 
            "necrozma", "magearna", "marshadow", "zeraora", "meltan", "melmetal",
            # Gen 8 (Including Hisui)
            "zacian", "zamazenta", "eternatus", "kubfu", "urshifu", 
            "zarude", "regieleki", "regidrago", "glastrier", "spectrier", 
            "calyrex", "enamorus"
        }
    },

    "all_mythicals": {
        "name": "Myth Hunter",
        "event": "Caught All Mythical Pokemon",
        "category": "special",
        "required": {
            # Gen 1
            "mew",
            # Gen 2
            "celebi",
            # Gen 3
            "jirachi", "deoxys",
            # Gen 4
            "phione", "manaphy", "darkrai", "shaymin", "arceus",
            # Gen 5
            "victini", "keldeo", "meloetta", "genesect",
            # Gen 6
            "diancie", "hoopa", "volcanion",
            # Gen 7
            "magearna", "marshadow", "zeraora", "meltan", "melmetal",
            # Gen 8
            "zarude"
        }
    },

    "kanto_birds": {
        "name": "Legendary Trio Master - Kanto Birds",
        "event": "Completed the Legendary Birds",
        "category": "special",
        "required": {"articuno", "zapdos", "moltres"}
    },

    "weather_trio": {
        "name": "Weather Dominator",
        "event": "Completed the Weather Trio",
        "category": "pokedex",
        "required": {"kyogre", "groudon", "rayquaza"}
    },

    "all_starters": {
        "name": "Starter Supreme",
        "event": "Caught All Starter Pokemon",
        "category": "special",
        "required": {
            # Gen 1
            "bulbasaur", "charmander", "squirtle",
            # Gen 2
            "chikorita", "cyndaquil", "totodile",
            # Gen 3
            "treecko", "torchic", "mudkip",
            # Gen 4
            "turtwig", "chimchar", "piplup",
            # Gen 5
            "snivy", "tepig", "oshawott",
            # Gen 6
            "chespin", "fennekin", "froakie",
            # Gen 7
            "rowlet", "litten", "popplio",
            # Gen 8
            "grookey", "scorbunny", "sobble"
        }
    },

    "all_pseudo_legendaries": {
        "name": "Pseudo-Legend Slayer",
        "event": "Caught All Pseudo-Legendaries",
        "category": "special",
        "required": {
            # Gen 1
            "dragonite",
            # Gen 2
            "tyranitar",
            # Gen 3
            "salamence", "metagross",
            # Gen 4
            "garchomp",
            # Gen 5
            "hydreigon",
            # Gen 6
            "goodra",
            # Gen 7
            "kommo-o",
            # Gen 8
            "dragapult"
        }
    },

    "all_eeveelutions": {
        "name": "Eeveelution Enthusiast",
        "event": "Caught All Eeveelutions",
        "category": "special",
        "required": {
            "eevee",          # The Base
            "vaporeon",       # Water (Gen 1)
            "jolteon",        # Electric (Gen 1)
            "flareon",        # Fire (Gen 1)
            "espeon",         # Psychic (Gen 2)
            "umbreon",        # Dark (Gen 2)
            "leafeon",        # Grass (Gen 4)
            "glaceon",        # Ice (Gen 4)
            "sylveon"         # Fairy (Gen 6)
        }
    },

    "all_fossils": {
        "name": "Paleontologist",
        "event": "Caught All Fossil Pokemon",
        "category": "special",
        "required": {
            # Gen 1 (Helix, Dome, Old Amber)
            "omanyte", "kabuto", "aerodactyl",
            
            # Gen 2 (None - No fossils introduced in Johto)
            
            # Gen 3 (Root, Claw)
            "lileep", "anorith",
            
            # Gen 4 (Skull, Armor)
            "cranidos", "shieldon",
            
            # Gen 5 (Cover, Plume)
            "tirtouga", "archen",
            
            # Gen 6 (Jaw, Sail)
            "tyrunt", "amaura",
            
            # Gen 7 (None - Standard fossils weren't introduced)

            # Gen 8 (Fossilized Bird, Fish, Drake, Dino)
            # Note: These are the unique "Chimera" fossils
            "dracozolt", "arctozolt", "dracovish", "arctovish"
        }
    }
}

# -----------------------
# Trading achievements
# -----------------------
# (name, event) for every trading achievement, in display order. The last four
# are hidden in the README.
TRADE_ACHIEVEMENTS = [
    ("Nice doing business with you", "Completed your first trade"),
    ("Regular at the Trade Centre", "Completed 5 trades"),
    ("Swap Shop", "Completed 25 trades"),
    ("Trade Tycoon", "Completed 100 trades"),
    ("Making friends", "Traded with 3 different trainers"),
    ("Busy day at the Trade Centre", "Used all 5 trades in one day"),
    ("Special Delivery", "Received a Shiny Pokemon in a trade"),
    ("That's very generous!", "Traded away a Shiny Pokemon"),
    ("A Legend Arrives", "Received a Legendary Pokemon in a trade"),
    ("Boomerang", "Got back a Pokemon you once traded away"),
]


def trade_achievements(trades, daily_limit=5):
    """The trading achievements these completed trades earn, as a set of names.
    `trades`: oldest first, as from trade_store.completed_trades()."""
    earned = set()
    if not trades:
        return earned
    count = len(trades)
    for needed, name in ((1, "Nice doing business with you"), (5, "Regular at the Trade Centre"),
                         (25, "Swap Shop"), (100, "Trade Tycoon")):
        if count >= needed:
            earned.add(name)
    if len({t["peer"] for t in trades if t.get("peer")}) >= 3:
        earned.add("Making friends")
    per_day = {}
    for t in trades:
        per_day[t["date"]] = per_day.get(t["date"], 0) + 1
    if max(per_day.values()) >= daily_limit:
        earned.add("Busy day at the Trade Centre")
    if any(t["got"].get("shiny") for t in trades):
        earned.add("Special Delivery")
    if any(t["gave"].get("shiny") for t in trades):
        earned.add("That's very generous!")
    legendaries = {n.lower() for n in SPECIAL_COLLECTIONS["all_legendaries"]["required"]}
    if any(t["got"]["name"] in legendaries for t in trades):
        earned.add("A Legend Arrives")
    given = set()
    for t in trades:                                   # received something given away earlier
        if t["got"]["name"] in given:
            earned.add("Boomerang")
            break
        given.add(t["gave"]["name"])
    return earned


# -----------------------
# Battle achievements
# -----------------------
# (name, event) for every battle achievement, in display order. The last four
# are hidden in the README.
BATTLE_ACHIEVEMENTS = [
    ("Battle Ready", "Won your first battle against a trainer"),
    ("Sparring Partner", "Won 10 practice battles"),
    ("Battle Hardened", "Won 10 battles against trainers"),
    ("Battle Master", "Won 50 battles against trainers"),
    ("Full Squad", "Won a 6 against 6 battle"),
    ("Rising Star", "Raised a Pokemon to level 50"),
    ("Not a Scratch", "Won a battle without any of your Pokemon fainting"),
    ("Against the Odds", "Beat a team 10 or more levels higher than yours"),
    ("By a Thread", "Won with your last Pokemon on under 10% HP"),
    ("Peak Performance", "Raised a Pokemon to level 100"),
]


def battle_achievements(battles, top_level=1):
    """The battle achievements earned, as a set of names. `battles`: the battle
    history (battle_record.history()); `top_level`: your highest Pokemon's level."""
    earned = set()
    wins = [b for b in battles if b.get("won")]
    trainer_wins = [b for b in wins if b.get("kind") == "trainer"]
    practice_wins = [b for b in wins if b.get("kind") == "practice"]
    for needed, name in ((1, "Battle Ready"), (10, "Battle Hardened"), (50, "Battle Master")):
        if len(trainer_wins) >= needed:
            earned.add(name)
    if len(practice_wins) >= 10:
        earned.add("Sparring Partner")
    if any(b.get("size") == 6 and b.get("their_size", 6) == 6 for b in wins):      # 6 against 6
        earned.add("Full Squad")
    if any(b.get("flawless") for b in wins):
        earned.add("Not a Scratch")
    if any(b.get("underdog") for b in wins):
        earned.add("Against the Odds")
    if any(b.get("clutch") for b in wins):
        earned.add("By a Thread")
    if top_level >= 50:
        earned.add("Rising Star")
    if top_level >= 100:
        earned.add("Peak Performance")
    return earned


def _battles():
    """Battle history and highest Pokemon level ([] and 1 if this trainer never battled)."""
    if not (Path.home() / ".local/share/poketerm/battles.log").exists():
        return [], 1
    try:
        import battle_record
        return battle_record.history(), battle_record.highest_level()
    except Exception:
        return [], 1


def _completed_trades():
    """Completed trades from the trade history ([] if this trainer never traded).
    Only loads the trading code when there's a history, so catching stays fast."""
    if not (Path.home() / ".local/share/poketerm/trade/trades.log").exists():
        return []
    try:
        import trade_store
        return trade_store.completed_trades()
    except Exception:
        return []


def clear():
    import device
    device.clear()          # in place, not ESC[2J / ESC[3J (see device.fullscreen())

# -----------------------------
# Utility
# -----------------------------

def load_trainer():
    if not TRAINER_FILE.exists():
        return {"hall_of_fame": []}

    try:
        data = json.loads(TRAINER_FILE.read_text())
        return data if isinstance(data, dict) else {"hall_of_fame": []}
    except (json.JSONDecodeError, OSError):
        return {"hall_of_fame": []}


def _write_trainer_unlocked(data):
    tmp_path = TRAINER_FILE.with_suffix(".tmp")
    with tmp_path.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
    os.replace(tmp_path, TRAINER_FILE)


def update_trainer(update_fn):
    """Read, modify and write trainer.json while holding the lock for the whole
    cycle, so concurrent terminals cannot overwrite each other's XP/progress."""
    TRAINER_FILE.parent.mkdir(parents=True, exist_ok=True)
    lock_path = TRAINER_FILE.with_suffix(".lock")
    with lock_path.open("a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            if TRAINER_FILE.exists():
                # Same rules as trainer._locked_trainer_update: an unreadable
                # file propagates (never overwritten); a corrupt one is kept.
                text = TRAINER_FILE.read_text()
                try:
                    trainer = json.loads(text)
                    if not isinstance(trainer, dict):
                        raise ValueError("not an object")
                except ValueError:
                    from datetime import datetime
                    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                    try:
                        TRAINER_FILE.with_name(f"{TRAINER_FILE.name}.corrupt-{stamp}").write_text(text)
                    except OSError:
                        pass
                    trainer = {"hall_of_fame": []}
            else:
                trainer = {"hall_of_fame": []}
            result = update_fn(trainer)
            _write_trainer_unlocked(result if isinstance(result, dict) else trainer)
            return trainer
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def save_trainer(data):
    if not isinstance(data, dict):
        data = {"hall_of_fame": []}

    TRAINER_FILE.parent.mkdir(parents=True, exist_ok=True)
    lock_path = TRAINER_FILE.with_suffix(".lock")
    with lock_path.open("a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            _write_trainer_unlocked(data)
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def unlock(trainer, name, event, category):
    hall = trainer.setdefault("hall_of_fame", [])

    unlocked_names = {entry["name"] for entry in hall}

    if name in unlocked_names:
        return False

    hall.append({
        "category": category,
        "date": str(date.today()),
        "name": name,
        "event": event
    })

    return True

def get_generation_species(gen_file):
    return set(gen_file.read_text().splitlines())

def analyze_pokedex():
    if not POKEDEX_FILE.exists():
        return set(), 0, 0, 0

    unique_species = set()
    total_shinies = 0
    highest_catch = 0
    total_pokemon_caught = 0

    for line in POKEDEX_FILE.read_text().splitlines():
        if not line.strip():
            continue

        match = re.search(r"(\d+)$", line)
        count = int(match.group(1)) if match else 1

        total_pokemon_caught += count

        if count > highest_catch:
            highest_catch = count

        if "(shiny)" in line:
            total_shinies += count

        name = re.sub(r"\s+\d+$", "", line)
        name = re.sub(r"\s+\(shiny\)$", "", name)
        unique_species.add(name.strip().lower())

    return unique_species, total_shinies, highest_catch, total_pokemon_caught


def update_daily_catch():
    def update(trainer):
        today_str = str(date.today())
        daily = trainer.get("daily_catch")
        if not isinstance(daily, dict):
            daily = {}

        if daily.get("date") != today_str:
            daily = {"date": today_str, "count": 1}
        else:
            daily["count"] = int(daily.get("count", 0)) + 1

        trainer["daily_catch"] = daily
        return trainer

    update_trainer(update)

# -----------------------------
# Main Checker
# -----------------------------

def check_pokedex_achievements():
    update_trainer(_apply_pokedex_achievements)


def _apply_pokedex_achievements(trainer):
    unique_species, total_shinies, highest_catch, total_pokemon_caught = analyze_pokedex()
    total_unique = len(unique_species)
    lvl = trainer.get('level') or 0
    total_xp = trainer.get('total_xp') or 0
    streak_data = trainer.get("streak", {})
    longest = streak_data.get("longest", 0)
    daily_catch = trainer.get("daily_catch", {})
    daily_catch_count = daily_catch.get('count', 0)
    all_achievements = True

    # -----------------
    # Count Milestones
    # -----------------
    if total_unique >= 1:
        unlock(trainer, "Just getting started", "Caught your first Pokemon", "pokedex")
    else:
        all_achievements = False

    if total_unique >= 50:
        unlock(trainer, "You're getting the hang of this!", "Caught 50 Pokemon", "pokedex")
    else:
        all_achievements = False
    
    if total_unique >= 100:
        unlock(trainer, "A true pro", "Caught 100 Pokemon", "pokedex")
    else:
        all_achievements = False

    if total_unique >= 905:
        unlock(trainer, "You sure can open a terminal!", "Caught all 905 Pokemon", "pokedex")
    else:
        all_achievements = False

    if total_pokemon_caught >= 10000:
        unlock(trainer, "How many terminals?", "Caught 10000 Pokemon", "pokedex")
    else:
        all_achievements = False

    # -----------------
    # Daily Streaks
    # -----------------

    if longest >= 3:
        unlock(trainer, "Warming Up", "3 Day Catch Streak", "catch")
    else:
        all_achievements = False

    if longest >= 7:
        unlock(trainer, "Weeklong Catcher", "7 Day Catch Streak", "catch")
    else:
        all_achievements = False
        
    if longest >= 30:
        unlock(trainer, "No longer casual thing", "30 Day Catch Streak", "catch")
    else:
        all_achievements = False

    if longest >= 100:
        unlock(trainer, "At this point, the Pokemon fear you", "100 Day Catch Streak", "catch")
    else:
        all_achievements = False

    if longest >= 365:
        unlock(trainer, "You have not missed a single day", "365 Day Catch Streak", "catch")
    else:
        all_achievements = False

    # -----------------
    # Shiny Milestones
    # -----------------

    if total_shinies >= 1:
        unlock(trainer, "Oooo a Shiny!", "Caught your first Shiny Pokemon", "catch")
    else:
        all_achievements = False

    if total_shinies >= 5:
        unlock(trainer, "You're really lucky!", "Caught 5 Shiny Pokemon", "catch")
    else:
        all_achievements = False

    if total_shinies >= 100:
        unlock(trainer, "Is this even luck anymore", "Caught 100 Shiny Pokemon", "catch")
    else:
        all_achievements = False
        
    # -----------------
    # Daily Catch Milestones
    # -----------------

    if daily_catch_count >= 5:
        unlock(trainer, "You can almost make a full team!", "Caught 5 Pokemon in a day", "catch")
    else:
        all_achievements = False

    if daily_catch_count >= 10:
        unlock(trainer, "You must like opening terminals", "Caught 10 Pokemon in a day", "catch")
    else:
        all_achievements = False

    if daily_catch_count >= 50:
        unlock(trainer, "Time to log off now!", "Caught 50 Pokemon in a day", "catch")
    else:
        all_achievements = False
    
    # -----------------
    # Highest Catch Milestones
    # -----------------
    if highest_catch >= 10:
        unlock(trainer, "I hope its not a weedle again!", "Caught a Pokemon 10 times", "catch")
    else:
        all_achievements = False
    
    if highest_catch >= 25:
        unlock(trainer, "Not another one!", "Caught a Pokemon 25 times", "catch")
    else:
        all_achievements = False
        
    # -----------------
    # Level Milestones
    # -----------------

    if lvl >= 10:
        unlock(trainer, "Apprentice Trainer", "Reach level 10", "rank")
    else:
        all_achievements = False

    if lvl >= 25:
        unlock(trainer, "Veteran Trainer", "Reach level 25", "rank")
    else:
        all_achievements = False

    if lvl >= 50:
        unlock(trainer, "Master Trainer", "Reach level 50", "rank")
    else:
        all_achievements = False

    if total_xp >= 1000:
        unlock(trainer, "XP Initiate - The grind has begun", "Reach a total XP of 1000", "rank")
    else:
        all_achievements = False

    if total_xp >= 10000:
        unlock(trainer, "XP Adept - Momentum is undeniable", "Reach a total XP of 10000", "rank")
    else:
        all_achievements = False

    if total_xp >= 50000:
        unlock(trainer, "XP Elite - You’re operating at scale", "Reach a total XP of 50000", "rank")
    else:
        all_achievements = False

    if total_xp >= 100000:
        unlock(trainer, "XP Grandmaster - The numbers fear you", "Reach a total XP of 100000", "rank")
    else:
        all_achievements = False

    # -----------------
    # Generation Completion
    # -----------------
    all_complete = True

    for gen_file in sorted(GEN_DIR.glob("gen*_list.txt")):
        gen_species = get_generation_species(gen_file)
        if gen_species.issubset(unique_species):
            region = gen_regions[gen_file.stem.replace('_list','')]
            generation_number = gen_file.stem.replace('_list','').replace('gen', '')
            unlock(
                trainer,
                f"{region} Master",
                f"Completed Generation {generation_number}",
                "pokedex"
            )
        else:
            all_complete = False
            all_achievements = False

    if all_complete:
        unlock(trainer, "Lets collect some shinys now!", "Completed all Generations", "pokedex")

    # -----------------
    # Pokemon specific collection
    # -----------------
    for collection in SPECIAL_COLLECTIONS.values():
        required = {name.lower() for name in collection["required"] }
        if required.issubset(unique_species):
            unlock(
                trainer,
                collection["name"],
                collection["event"],
                collection["category"]
            )
        else:
            all_achievements = False

    # -----------------
    # Trading
    # -----------------
    earned = trade_achievements(_completed_trades())
    for name, event in TRADE_ACHIEVEMENTS:
        if name in earned:
            unlock(trainer, name, event, "trade")
        elif name not in {a["name"] for a in trainer.get("hall_of_fame", [])}:
            all_achievements = False

    # -----------------
    # Battles
    # -----------------
    earned = battle_achievements(*_battles())
    for name, event in BATTLE_ACHIEVEMENTS:
        if name in earned:
            unlock(trainer, name, event, "battle")
        elif name not in {a["name"] for a in trainer.get("hall_of_fame", [])}:
            all_achievements = False

    # -----------------
    # Hall of Fame Induction
    # -----------------
    if all_achievements:
        unlock(trainer, "Poketerm - Completed it mate!", "Completed all achievements", "special")

    return trainer

def get_visible_len(text):
    ansi_escape = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-v])')
    stripped = ansi_escape.sub('', text)

    count = 0
    for char in stripped:
        count += 2 if ord(char) > 10000 else 1
    return count

def line(text=""):
    visible_width = get_visible_len(text)
    padding = WIDTH - visible_width
    return f"{MAGENTA}║{RESET} {text}{' ' * padding} {MAGENTA}║{RESET}"

def dashed_line():
    return f"{MAGENTA}╟{RESET}{'─' * (WIDTH + 2)}{MAGENTA}╢{RESET}"

def centered_line(text="", color=MAGENTA):
    vis_len = get_visible_len(text)
    
    total_padding = WIDTH - vis_len
    
    left_padding = total_padding // 2
    right_padding = total_padding - left_padding
    
    return f"{MAGENTA}║{RESET} {' ' * left_padding}{text}{' ' * right_padding} {MAGENTA}║{RESET}"

def display_hall_of_fame():
    import device
    check_pokedex_achievements()
    trainer = load_trainer()
    hall = trainer.get("hall_of_fame", [])
    W = device.STANDARD_WIDTH
    GREY, BOLD = "\033[38;5;245m", "\033[1m"

    categories = {
        "pokedex": {"name": "Pokedex Milestones", "emoji": "🏆", "color": LAVENDER},
        "catch": {"name": "Catch Achievements", "emoji": "🔥", "color": YELLOW},
        "rank": {"name": "Level Milestones", "emoji": "🎓", "color": GREEN},
        "special": {"name": "Special Collections", "emoji": "🔹", "color": CYAN},
        "trade": {"name": "Trading Achievements", "emoji": "🤝", "color": ORANGE},
        "battle": {"name": "Battle Achievements", "emoji": "🥊", "color": RED},
    }
    earned = [a for a in hall if "Hall of Fame" not in a["name"]]

    rows, counts = [], []
    for key, cat in categories.items():
        items = [a for a in earned if a.get("category") == key]
        counts.append(f"{cat['emoji']} {len(items):>3}  {cat['name'].split()[0]}")
        if not items:
            continue
        if rows:
            rows.append("")
        rows.append(f"{INVERT} {cat['emoji']} {cat['name']} {RESET}")
        for a in items:
            rows.append(f"{cat['color']}{BOLD}{a['name']}{RESET}")
            rows.append(f"{GREY}  {a['event']} · {a['date']}{RESET}")
    if not rows:
        rows = ["", f"{RED}{'No achievements yet.':^{W}}{RESET}", "",
                f"{'Catch some Pokemon to earn some!':^{W}}"]

    info = [f"{BOLD}AWARDS{RESET}", "", f"{len(earned)} achievements", ""] + counts
    header = [f"{YELLOW}{BOLD}{'🌟 AWARDS 🌟':^{W - 2}}{RESET}", f"{GREY}{'─' * W}{RESET}"]
    rows = device.wrap_lines(rows, W)          # long lines wrapped first, so scrolling counts real rows
    top = 0
    while True:
        visible = max(4, device.page_rows(info, [("↑↓", "Scroll"), ("b", "Back")]) - len(header))
        top = max(0, min(top, len(rows) - visible))
        shown = rows[top: top + visible]
        more = f"{GREY}↓ more{RESET}" if top + visible < len(rows) else ""
        device.show(header + shown, width=W, info=info,
                    keys=[("↑↓", "Scroll"), ("b", "Back")],
                    slots=(f"{len(earned)} earned", more and "↓ more"),
                    lights=(True, bool(earned), bool(earned)), status="Awards",
                    title="Awards")
        key = device.readkey()
        if key is None:
            continue                          # window resized: redraw to fit
        if key == readchar.key.UP:
            top -= 1
        elif key == readchar.key.DOWN:
            top += 1
        elif key.lower() in ("b", "q") or key == readchar.key.ENTER:
            break
