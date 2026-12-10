#!/usr/bin/env python3
import sys
import os

import readchar
import json
import subprocess
import re
import textwrap
import signal
import trainer
import achievements
from pathlib import Path

# -----------------------
# Paths
# -----------------------
POKEDEX_FILE = Path.home() / ".local/share/poketerm/pokedex.txt"
GEN_DIR = Path.home() / ".local/share/poketerm/gen_files"
TRAINER_FILE = Path.home() / ".local/share/poketerm/trainer.json"

# -----------------------
# ANSI colours (EXACT)
# -----------------------
RED     = "\033[31m"
GREEN   = "\033[32m"
YELLOW  = "\033[33m"
RESET   = "\033[0m"
INVERT  = "\033[7m"

# -----------------------
# Terminal helpers
# -----------------------
def clear():
    """Blank the screen - in place, never with ESC[2J or ESC[3J, which would
    put old screens in (or wipe) your scroll history (see device.fullscreen())."""
    import device
    device.clear()

def hide_cursor():
    sys.stdout.write("\033[?25l")

def show_cursor():
    sys.stdout.write("\033[?25h")

GO_COLORSCRIPTS = Path.home() / ".local/share/pokemon-go-colorscripts/pokemon-go-colorscripts"

def colorscripts_cmd():
    """Prefer the much faster Go build; it prints identical sprites."""
    if os.access(GO_COLORSCRIPTS, os.X_OK):
        return str(GO_COLORSCRIPTS)
    import shutil
    return shutil.which("pokemon-go-colorscripts") or "pokemon-colorscripts"

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[mK]")

def strip_ansi(s):
    return ANSI_RE.sub("", s)

# -----------------------
# Data loading
# -----------------------
def load_generation(gen):
    f = GEN_DIR / f"gen{gen}_list.txt"
    if not f.exists():
        sys.exit(f"Generation {gen} not found")
    return [l.strip() for l in f.read_text().splitlines() if l.strip()]

def pokedex_stamp():
    """When pokedex.txt last changed (and its size): a catch in another terminal
    changes it, and the open Pokedex reloads."""
    try:
        st = POKEDEX_FILE.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


CHECK_EVERY = 2     # seconds: how often an open Pokedex looks for new catches


def load_pokedex():
    data = {}
    if not POKEDEX_FILE.exists():
        return data

    for line in POKEDEX_FILE.read_text().splitlines():
        parts = line.split()
        name = parts[0]
        if "(shiny)" in parts:
            data.setdefault(name, {})["shiny"] = int(parts[-1])
        else:
            data.setdefault(name, {})["normal"] = int(parts[-1])
    return data

def get_all_gen_progress():
    pokedex_data = load_pokedex()
    progress = {}
    
    for gen in range(1, 9):
        try:
            # Load the list for this specific generation
            pkm_list = load_generation(gen)
            total = len(pkm_list)
            
            # Count how many in this list have at least one normal or shiny entry
            caught = sum(
                1 for p in pkm_list 
                if pokedex_data.get(p, {}).get("normal", 0) > 0 
                or pokedex_data.get(p, {}).get("shiny", 0) > 0
            )
            
            progress[gen] = (caught, total)
        except Exception:
            # If a gen file is missing, default to 0
            progress[gen] = (0, 0)
            
    return progress

# -----------------------
# Rendering
# -----------------------
LIST_WIDTH = 46          # the list screen's width inside the device (the standard screen)
LIST_HEADER = 6          # rows above the list: title, gap, caught count, progress bar, rule, column names
GREY = "\033[38;5;245m"
BOLD = "\033[1m"

_dex_numbers = None


def dex_number(name):
    """National Pokedex number, from the generation lists."""
    global _dex_numbers
    if _dex_numbers is None:
        _dex_numbers, n = {}, 0
        for gen in range(1, 9):
            try:
                for p in load_generation(gen):
                    n += 1
                    _dex_numbers.setdefault(p, n)
            except SystemExit:
                pass
    return _dex_numbers.get(name, 0)


REGIONS = ["Kanto", "Johto", "Hoenn", "Sinnoh", "Unova", "Kalos", "Alola", "Galar"]


def ask_nickname(rec, name):
    """Ask for a nickname on the device's screen. Empty clears it; returns the name kept."""
    import collection, device
    error = ""
    while True:
        lines = [f"{YELLOW}{BOLD}Nickname your {pretty(name)}{RESET}", "",
                 f"{collection.summary(rec)}", "",
                 "Up to 12 letters, numbers, spaces and . ' -",
                 "Leave it empty and press Enter to clear it."]
        if rec.get("nickname"):
            lines.append(f"Current nickname: {rec['nickname']}")
        if error:
            lines += ["", f"{RED}{error}{RESET}"]
        typed = device.prompt(lines, "Nickname:", width=46, info=[f"{BOLD}NICKNAME{RESET}", "",
                              "It travels with this", "Pokemon if you trade it."],
                              keys=[("⏎", "Save")], slots=("Nickname", pretty(name)[:12]),
                              max_len=collection.MAX_NICKNAME,
                              allowed=lambda ch: ch.isalnum() or ch in " .'-")
        try:
            return collection.set_nickname(rec["id"], typed.strip())
        except ValueError as e:
            error = str(e)


def home_region(name):
    """The region a Pokemon comes from (from its generation)."""
    for gen in range(1, 9):
        try:
            if name in load_generation(gen):
                return REGIONS[gen - 1]
        except SystemExit:
            pass
    return "Unknown"


MIN_SPRITE_ROWS = 8                             # a sprite drawn smaller than this isn't worth it
INFO_ROWS = 10                                  # the list's info panel: always this tall
INFO_SOFT = "\033[38;5;65m"                      # lighter text on the green display
INFO_RULE = f"{INFO_SOFT}{'─' * 28}\033[0m"     # a divider on the green display
_region_cache = {}


def region_of(name):
    if name not in _region_cache:
        _region_cache[name] = home_region(name)
    return _region_cache[name]


def types_of(name):
    """A Pokemon's types (from the bundled species data; empty if unknown)."""
    import battle
    return [t for t in battle.types_of(name.lower()) if isinstance(t, str)]


def pretty(name):
    return name.replace("-", " ").title()


_traded_cache = {}


def traded_from(name):
    """Who you've received this Pokemon from in trades (cached per name)."""
    if name not in _traded_cache:
        try:
            import trade_store
            got = trade_store.received_from(name, False) + trade_store.received_from(name, True)
        except Exception:
            got = []
        _traded_cache[name] = got
    return _traded_cache[name]


def search_pokedex(pokedex):
    """Search all 905 Pokemon by name or number. Returns {"name", "no", "gen"} or None."""
    import search
    entries = []
    for gen in range(1, 9):
        try:
            entries += [{"name": p, "no": dex_number(p), "gen": gen} for p in load_generation(gen)]
        except SystemExit:
            pass

    def describe(e):
        n = pokedex.get(e["name"], {}).get("normal", 0)
        sh = pokedex.get(e["name"], {}).get("shiny", 0)
        mark = (f"{GREEN}✓{RESET}" if n else f"{GREY}·{RESET}") + (f" {YELLOW}★{RESET}" if sh else "  ")
        return f"{e['no']:03d}  {pretty(e['name'])[:16]:<16} {GREY}Gen {e['gen']}{RESET}  {mark}"

    return search.search(entries, "SEARCH THE POKEDEX", describe, width=LIST_WIDTH,
                         slots=("Search", "905 Pokemon"), status="Search")


def level_line(rec, nature=None):
    """ "Lv 12 · Modest nature · next level: 2 candy" for one of your Pokemon."""
    dot = f" {GREY}·{RESET} "
    kind = f"{nature} nature" if nature else ""
    try:
        import battle
        import release
        level = battle.level_for_exp(int(rec.get("exp") or 0), battle.growth_rate(rec["name"]))
    except Exception:
        return f"{BOLD}Lv 1{RESET}" + (dot + kind if kind else "")
    parts = [f"{BOLD}Lv {level}{RESET}"] + ([kind] if kind else [])
    if level >= battle.MAX_LEVEL:
        parts.append(f"{GREY}the highest level{RESET}")
    else:
        cap = release.candy_cap()
        parts.append(f"{GREY}next level: {release.candy_cost(level)} candy{RESET}" if level < cap
                     else f"{GREY}candy: Lv {cap} max for now{RESET}")       # more badges raise the limit
    return dot.join(parts)


def message_screen(lines, title="Pokedex"):
    import device
    device.show(lines, width=46, keys=[("any", "Continue")], slots=("Pokedex", ""), title=title, middle=True)
    device.readkey()


def release_screen(rec, name):
    """Confirm, then release one Pokemon. True if it was released."""
    import collection
    import device
    import release
    who = collection.display_name(rec, name)
    shiny = bool(rec.get("shiny"))
    device.show(["", f"{BOLD}Release {who}?{RESET}", "",
                 f"You'll get {GREEN}+{release.XP[shiny]} XP{RESET} and {GREEN}{release.CANDY[shiny]} candy{RESET}.",
                 f"{GREY}It goes back to the wild - this can't be undone.{RESET}", "",
                 f"{GREY}y = release   any other key = keep it{RESET}"],
                width=46, keys=[("y", "Release"), ("n", "Keep")], slots=("Pokedex", "Release"), title="Release")
    if device.readkey() not in ("y", "Y"):
        return False
    try:
        gone, xp, candy = release.release([rec["id"]])
    except (release.ReleaseError, Exception) as e:
        message_screen([f"{RED}{e}{RESET}"])
        return False
    # It goes back to the wild: it hops, turns round and walks off the screen
    import release_anim
    try:
        animate = __import__("settings").animations_on()
    except Exception:
        animate = True

    def show_frame(rows, done):
        keys = [("any", "Continue" if done else "Skip")]
        top = max(0, (device.page_rows([], keys) - len(rows)) // 2)       # in the middle of the screen
        device.show([""] * top + rows, width=46, keys=keys, slots=("Pokedex", "Released"),
                    lights=(True, False, done), status="Bye!", title="Release", wrap=False)

    release_anim.play(name, shiny, who, f"{GREEN}+{xp} XP and {candy} candy{RESET}", show_frame,
                      lambda seconds: device.key_within(seconds) is not None, animate)
    device.wait_for_key()
    return True


def feed_candy_screen(rec, name):
    """Spend candy to raise this Pokemon a level. Returns its updated record."""
    import battle_ui
    import bag
    import release
    try:
        f = release.feed_candy(rec)
    except release.ReleaseError as e:
        short = "candy - you have" in str(e)            # not enough candy (rather than the badge limit)
        message_screen([f"{RED}{e}{RESET}"] + (["", f"{GREY}Release duplicates (r) to get candy.{RESET}"] if short else []))
        return rec
    message_screen([f"{GREEN}{BOLD}{f.short} grew to Lv {f.level}!{RESET}", "", f"{GREY}{bag.candy()} candy left.{RESET}"])
    moves = battle_ui.learn_new_moves(f) if f.to_learn else f.moves
    import collection
    import evolution
    evolution.after_level_ups([f])               # a level-up can make it evolve, as in the games
    return collection.get(rec["id"]) or dict(rec, exp=f.exp, moves=moves)


def poketerm_version():
    """The installed version, e.g. "1.0.0" (from the VERSION file the installer writes)."""
    try:
        return (Path.home() / ".local/share/poketerm/VERSION").read_text().strip() or "unknown"
    except OSError:
        return "unknown"


def settings_page():
    """The settings page (press s on the Pokedex list). Every change is saved at
    once and applies from the next terminal you open."""
    import device, settings
    values = settings.load()
    W = 46
    counts = {}
    for g in settings.ALL_GENERATIONS:
        try:
            counts[g] = len(load_generation(g))
        except SystemExit:
            counts[g] = 0
    toggles = [("system_details", "System details next to your catch",
                ["SYSTEM DETAILS", "", "The OS, host, uptime", "and so on shown next to", "each new Pokemon.", "",
                 "Turning it off also makes", "new terminals a little", "faster."]),
               ("animations", "Animations",
                ["ANIMATIONS", "", "The Poke Ball animations", "when a trade completes,", "and healing your team",
                 "after a battle.", "", "Off: skip straight to", "the result."]),
               ("shiny_sparkle", "Shiny sparkle in new terminals",
                ["SHINY SPARKLE", "IN NEW TERMINALS", "", "For the catch shown", "when you open a new",
                 "terminal: stars burst", "around a shiny, like", "in the games.", "",
                 "Takes about half a", "second. Off: the shiny", "just appears."]),
               ("colourblind", "Colour-blind friendly colours",
                ["COLOUR-BLIND", "FRIENDLY", "", "Blue and orange instead", "of green and red for", "good and bad, e.g. the",
                 "✓ and ✗ and the HP and", "stat bars."]
                + (["", "(NO_COLOR is set, so", "colours are off.)"] if __import__("os").environ.get("NO_COLOR") else [])),
               ("update_check", "Daily update check",
                ["UPDATE CHECK", "", "Once a day, check for a", "new poketerm version", "and tell you about it.", "",
                 "Off: update when you", "like with", "poketerm --update"])]
    rows = len(settings.ALL_GENERATIONS) + len(toggles)
    cursor, note = 0, ""
    while True:
        lines = [f"{YELLOW}{BOLD}{'SETTINGS':^{W}}{RESET}", f"{GREY}{'─' * W}{RESET}",
                 f"{YELLOW}Catch Pokemon from{RESET}"]
        for i, g in enumerate(settings.ALL_GENERATIONS):
            on = g in values["generations"]
            box = f"{GREEN}[✓]{RESET}" if on else f"{GREY}[ ]{RESET}"
            text = f"{box} Gen {g}  {REGIONS[g - 1]:<7} {GREY}{counts[g]} Pokemon{RESET}"
            lines.append(row(text, i == cursor, W))
        lines += ["", f"{YELLOW}Other{RESET}"]
        for j, (key, label, _) in enumerate(toggles):
            i = len(settings.ALL_GENERATIONS) + j
            state = f"{GREEN}[On ]{RESET}" if values[key] else f"{RED}[Off]{RESET}"
            lines.append(row(f"{state} {label}", i == cursor, W))
        caught_from = len(values["generations"])
        # The "✓ Saved" line always has its place, so a change never moves the page.
        lines += ["", f"{GREY}Changes save straight away and apply from{RESET}",
                  f"{GREY}the next terminal you open.{RESET}", note or "",
                  device.FOOTER, f"{GREY}{'─' * W}{RESET}",                 # the version: at the bottom
                  f"{GREY}{'poketerm ' + poketerm_version():^{W}}{RESET}"]
        if cursor < len(settings.ALL_GENERATIONS):
            g = settings.ALL_GENERATIONS[cursor]
            info = [f"{BOLD}GENERATION {g}{RESET}", REGIONS[g - 1], "", f"{counts[g]} Pokemon", "",
                    "New terminals catch", "from every generation", "that's ticked.", "",
                    f"{caught_from} of 8 ticked"]
        else:
            info = list(toggles[cursor - len(settings.ALL_GENERATIONS)][2])
        info += [""] * (max(10, *(len(t[2]) for t in toggles)) - len(info))   # same height for every row
        device.show(lines, width=W, info=info,
                    keys=[("↑↓", "Move"), ("⏎", "Change"), ("a", "All gens"), ("b", "Back")],
                    slots=("Settings", f"{caught_from}/8 gens"), lights=(True, False, True),
                    status="Settings", title="Settings")
        key = device.readkey()
        if key is None:
            continue
        note = ""
        if key == readchar.key.UP:
            cursor = (cursor - 1) % rows
        elif key == readchar.key.DOWN:
            cursor = (cursor + 1) % rows
        elif key in (readchar.key.ENTER, " "):
            if cursor < len(settings.ALL_GENERATIONS):
                g = settings.ALL_GENERATIONS[cursor]
                if g in values["generations"]:
                    if len(values["generations"]) == 1:
                        note = f"{RED}At least one generation has to stay on.{RESET}"
                        continue
                    values["generations"] = [x for x in values["generations"] if x != g]
                else:
                    values["generations"] = sorted(values["generations"] + [g])
            else:
                key_name = toggles[cursor - len(settings.ALL_GENERATIONS)][0]
                values[key_name] = not values[key_name]
            settings.save(values)
            note = f"{GREEN}✓ Saved{RESET}"
        elif key == "a":
            values["generations"] = list(settings.ALL_GENERATIONS)
            settings.save(values)
            note = f"{GREEN}✓ All 8 generations on{RESET}"
        elif key in ("b", "q", "\x1b"):
            return


def row(text, selected, width):
    """A settings row; the selected one is highlighted as a single bar."""
    if not selected:
        return f"  {text}"
    plain = re.sub(r"\x1b\[[0-9;]*m", "", text)
    return f"{INVERT}> {plain:<{width - 2}}{RESET}"


LIST_KEYS = [("↑↓", "Move"), ("←→", "Page"), ("⏎", "Entry"), ("/", "Search"), ("1-8", "Gens"),
             ("s", "Settings"), ("p", "Trainer"), ("h", "History"), ("a", "Awards"), ("t", "Trade"),
             ("b", "Battle"), ("q", "Quit")]


def list_page_size():
    """List rows per page: as many as fill the screen under the list's header
    (every page of the Pokedex is the same size, so the list uses all of it)."""
    import device
    return max(3, device.page_rows([""] * INFO_ROWS, LIST_KEYS) - LIST_HEADER)


def draw(gen, cursor, pkm_list, pokedex):
    """The Pokedex list, on the device's screen. Returns the page size used."""
    import device
    page_size = list_page_size()
    total = len(pkm_list)
    pages = max(1, (total + page_size - 1) // page_size)
    page = cursor // page_size + 1
    start = (page - 1) * page_size
    caught = sum(1 for p in pkm_list
                 if pokedex.get(p, {}).get("normal", 0) > 0 or pokedex.get(p, {}).get("shiny", 0) > 0)

    W = min(LIST_WIDTH, device.available_width())
    tight = W < 36                              # narrow window: single spaces between columns
    gap, name_w = (" ", max(6, W - 19)) if tight else ("  ", W - 25)
    # Caught count on the left, percentage on the right, and a full-width
    # progress bar under them (the same gauge style as the stat bars).
    pct = round(100 * caught / total) if total else 0
    count = f"Caught {caught} of {total}"
    bar_w = W - 2
    filled = round(bar_w * caught / total) if total else 0
    if caught and not filled:
        filled = 1                                  # any progress shows
    bar = f"\033[38;5;71m{'▆' * filled}\033[38;5;238m{'▆' * (bar_w - filled)}{RESET}"
    lines = [
        f"{YELLOW}{BOLD}{f'GENERATION {gen} POKEDEX':^{W}}{RESET}",
        "",
        f" {GREEN if caught else RED}{count}{RESET}{' ' * max(1, W - 2 - len(count) - len(f'{pct}%'))}{BOLD}{pct}%{RESET}",
        f" {bar}",
        f"{GREY}{'─' * W}{RESET}",
        f"{GREY} No.{gap}{'Pokemon':<{name_w}}{gap}Normal{gap}Shiny{RESET}" if not tight
        else f"{GREY} No. {'Pokemon':<{name_w}} Norm.  Shiny{RESET}",
    ]
    for idx in range(start, start + page_size):
        if idx >= total:
            lines.append("")
            continue
        p = pkm_list[idx]
        n = pokedex.get(p, {}).get("normal", 0)
        sh = pokedex.get(p, {}).get("shiny", 0)
        ncell = f"{GREEN}✓{RESET} {n:<4}" if n else f"{RED}✗{RESET} {n:<4}"
        scell = f"{YELLOW}★{RESET} {sh:<4}" if sh else f"{RED}✗{RESET} {sh:<4}"
        row = (f" {dex_number(p):03d}{gap}{pretty(p)[:name_w]:<{name_w}}{gap}{ncell}{' ' if tight else '   '}{scell}")
        if idx == cursor:
            plain = re.sub(r"\x1b\[[0-9;]*m", "", row)
            row = f"{INVERT}{plain:<{W}}{RESET}"
        lines.append(row)

    # The selected Pokemon, on the green display
    sel = pkm_list[cursor]
    n = pokedex.get(sel, {}).get("normal", 0)
    sh = pokedex.get(sel, {}).get("shiny", 0)
    info = [f"No. {dex_number(sel):03d}", f"{BOLD}{pretty(sel).upper()}{RESET}"]
    kinds = " · ".join(t.title() for t in types_of(sel))
    info += [f"{kinds}{'  ' if kinds else ''}{INFO_SOFT}{region_of(sel)}{RESET}", INFO_RULE]
    if n or sh:
        info += [f"{'Normal':<10}{'✓' if n else INFO_SOFT + '✗' + RESET}  {n}",
                 f"{'Shiny':<10}{'★' if sh else INFO_SOFT + '✗' + RESET}  {sh}"]
        trades = traded_from(sel)
        if trades:
            peers = list(dict.fromkeys(t["peer"] for t in trades))
            more = f" +{len(peers) - 1}" if len(peers) > 1 else ""
            info += [INFO_RULE, f"Traded from {peers[0][:12]}{more}"]
        info += ["", f"{INFO_SOFT}⏎ to see your {pretty(sel)[:12]}{RESET}"]
    else:
        info += ["Not caught yet", "", f"{INFO_SOFT}Keep opening terminals{RESET}",
                 f"{INFO_SOFT}to find one!{RESET}"]
    # Always as tall as its longest version (a caught, traded Pokemon: 10 lines),
    # so the Pokedex doesn't change size as you move through the list.
    info += [""] * (INFO_ROWS - len(info))
    keys = LIST_KEYS
    device.show(lines, width=W, info=info, keys=keys,
                slots=(f"Gen {gen}", f"Page {page}/{pages}"),
                lights=(True, sh > 0, n > 0 or sh > 0),
                status=f"{caught}/{total} caught", title=f"Generation {gen}")
    return page_size

CYAN = "\033[38;5;39m"
PINK = "\033[38;5;211m"


def friendship_words(value):
    """What the games' friendship checker says (the number itself is hidden)."""
    if value >= 255:
        return "It adores you! It can't possibly love you any more."
    if value >= 200:
        return "It seems to be very happy with you."
    if value >= 150:
        return "It's quite friendly toward you."
    if value >= 100:
        return "It's feeling quite content."
    if value >= 50:
        return "It's not very used to you yet."
    return "It doesn't seem to like you much..." if value else "It really doesn't like you."


def friendship_hearts(value):
    """Friendship as five hearts (like the games' Pokemon Refresh): one for
    every 50 points, the fifth only when it can't love you any more."""
    filled = 5 if value >= 255 else max(0, min(4, value // 50))
    return f"{RED}{'♥' * filled}{GREY}{'♥' * (5 - filled)}{RESET}"


SPACER = "\033[0m"             # a blank row on the entry page that a short window can drop
INFO_W = 28                     # the green display's text width
LABEL_W = 9                     # its labels: "ABILITY  Overgrow"


def info_row(label, value):
    """A labelled row on the green display, every value starting in the same column."""
    return f"{BOLD}{label:<{LABEL_W}}{RESET}{value}"


def info_heading(title):
    """A section's title on the green display, set in a divider: ── YOUR VENUSAUR ────"""
    return f"{INFO_SOFT}── {RESET}{BOLD}{title}{RESET} {INFO_SOFT}{'─' * max(0, INFO_W - len(title) - 4)}{RESET}"


def iv_text(value):
    """One IV (0-31), coloured like the base stat gauges beside it (the games'
    words for each: 31 "Best", 26-30 "Very good", 16-25 "Pretty good", lower
    "Decent"), with a ★ for a perfect 31."""
    if value == 31:
        return f"{BOLD}31★{RESET}"
    colour = "\033[38;5;22m" if value >= 26 else "\033[38;5;94m" if value >= 16 else "\033[38;5;124m"
    return f"{colour}{value:>2}{RESET} "


_ability_texts = None


def ability_text(ability, limit=60):
    """A short description of an ability (from PokeAPI, bundled), at most `limit` characters."""
    global _ability_texts
    if _ability_texts is None:
        try:
            import battle
            _ability_texts = json.loads((battle.DATA / "abilities.json").read_text())
        except (OSError, ValueError):
            return ""
    text = _ability_texts.get(ability, "")
    return text if len(text) <= limit else text[:limit - 3].rsplit(" ", 1)[0] + "..."


def item_screen(rec, name):
    """Give this Pokemon an item to hold from the bag, or take its item back."""
    import bag
    import collection
    import device
    import items
    title = rec.get("nickname") or pretty(name)
    holdable = [i for i in items.FINDS if items.kind(i) == "held" and bag.load().get(i)]
    options = (["take"] if rec.get("held") else []) + holdable
    cursor = 0
    while True:
        lines = [f"{YELLOW}{BOLD}{'HOLD AN ITEM':^46}{RESET}", "",
                 f"{title} is holding: {items.name(rec['held']) if rec.get('held') else 'nothing'}", ""]
        if not options:
            lines += [f"{GREY}You have no items to hold. Win battles to find some{RESET}",
                      f"{GREY}(Leftovers, berries, an Everstone...).{RESET}"]
        for i, opt in enumerate(options):
            text = f"Take back the {items.name(rec['held'])}" if opt == "take" else \
                f"{items.name(opt):<16} {GREY}{items.FINDS[opt][2][:26]}{RESET}"
            plain = re.sub(r"\x1b\[[0-9;]*m", "", text)
            lines.append(f"{INVERT}> {plain:<44}{RESET}" if i == cursor else "  " + text)
        device.show(lines, width=46, keys=[("↑↓", "Move"), ("⏎", "Choose"), ("b", "Back")],
                    slots=("Item", title[:12]), status="Hold item", title="Item")
        key = device.readkey()
        if key == readchar.key.UP:
            cursor = max(0, cursor - 1)
        elif key == readchar.key.DOWN:
            cursor = min(max(0, len(options) - 1), cursor + 1)
        elif key in (readchar.key.ENTER, "\n", " ") and options:
            choice = options[cursor]
            if choice == "take":
                bag.add(rec["held"])
                collection.set_held(rec["id"], None)
            elif bag.take(choice):
                if rec.get("held"):
                    bag.add(rec["held"])
                collection.set_held(rec["id"], choice)
            return collection.get(rec["id"]) or rec
        elif key in ("b", "q", "\x1b"):
            return rec


JUDGE_STATS = [("hp", "HP"), ("attack", "Attack"), ("defense", "Defense"), ("special-attack", "Sp. Atk"),
               ("special-defense", "Sp. Def"), ("speed", "Speed")]


def judge(ivs):
    """The games' judge (Sun and Moon) for a Pokemon's IVs: its overall potential
    in words, with the total it's based on (out of 186, six stats of 0-31).
    None for a Pokemon without IVs."""
    if not (isinstance(ivs, dict) and all(isinstance(ivs.get(k), int) for k, _ in JUDGE_STATS)):
        return None
    total = sum(ivs[k] for k, _ in JUDGE_STATS)
    overall = ("Outstanding" if total >= 151 else "Relatively superior" if total >= 121
               else "Above average" if total >= 91 else "Decent")
    return f"{overall} ({total}/186)"


def has_ivs(rec):
    ivs = (rec or {}).get("ivs")
    return isinstance(ivs, dict) and all(isinstance(ivs.get(k), int) for k, _ in JUDGE_STATS)


def draw_details(name, has_normal, has_shiny, showcase=False):
    """A Pokemon's Pokedex entry. Normally it shows the ones you've caught, each
    with its story. `showcase` (the trainer profile's favourites) shows the
    species itself instead: its normal and shiny looks, type and stats."""
    def handle_resize(signum, frame): pass
    signal.signal(signal.SIGWINCH, handle_resize)

    CACHE_DIR = Path.home() / ".local/share/poketerm/cache"
    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    current = "normal" if has_normal else "shiny"

    cache_file = CACHE_DIR / f"api_data/{name.lower()}.json"
    if cache_file.exists():
        data = json.loads(cache_file.read_text())
    else:
        try:
            import urllib.request          # only here: loading it takes ~20 ms, and the data is usually cached
            req = urllib.request.Request(
                f"https://pokeapi.co/api/v2/pokemon/{name.lower()}",
                headers={"User-Agent": "poketerm/1.0"}
            )
            with urllib.request.urlopen(req, timeout=10) as r:
                info = json.loads(r.read().decode())
            data = {
                "id": info["id"],
                "types": [t["type"]["name"] for t in info["types"]],
                "height": info["height"],
                "weight": info["weight"],
                "stats": [(s["stat"]["name"], s["base_stat"]) for s in info["stats"]],
            }
            cache_file.write_text(json.dumps(data))
        except Exception:
            import device
            while True:
                device.show(["", f"{RED}{'Couldn' + chr(39) + 't load this Pokemon' + chr(39) + 's data.':^40}{RESET}", "",
                             f"{'Check your internet connection':^40}", f"{'and try again.':^40}"],
                            width=40, info=[f"{BOLD}{pretty(name).upper()}{RESET}", "", "No data yet"],
                            keys=[("any", "Back")], lights=(True, False, False), status="Offline?")
                if device.wait_for_key() is not None:
                    return

    pid = data["id"]
    import type_badges
    types = " ".join(type_badges.badge(t) for t in data["types"])     # in the games' order: Grass then Poison
    height = data["height"]
    weight = data["weight"]
    stats = [(s[0].replace("-", " ").title(), s[1]) for s in data["stats"]]

    # Sprites exactly as a new terminal shows them (from colorscripts, trimmed).
    import trade_ui
    sprites = {variant: trade_ui.get_sprite({"name": name, "shiny": variant == "shiny"})
               for variant, owned in (("normal", has_normal), ("shiny", has_shiny)) if owned}

    # Your Pokemon of this kind, each with its own story.
    try:
        import collection, trade_store
        if showcase:
            yours = []
        else:
            with trade_store.pokedex_lock():
                yours = collection.of_kind(name)
    except Exception:
        collection, yours = None, []          # the story is a bonus: never break this page
    # Normal and shiny ones are browsed separately; each starts at number 1.
    groups = {"normal": [r for r in yours if not r.get("shiny")], "shiny": [r for r in yours if r.get("shiny")]}
    if not groups[current] and groups["shiny" if current == "normal" else "normal"]:
        current = "shiny" if current == "normal" else "normal"
    picks = {"normal": 0, "shiny": 0}

    import device
    # PokeAPI gives height in decimetres and weight in hectograms.
    head = [info_row("TYPE", types), info_row("REGION", home_region(name)),
            info_row("SIZE", f"{height / 10:g} m · {weight / 10:g} kg"), ""]
    stat_rows = []
    short = {"Hp": "HP", "Attack": "ATK", "Defense": "DEF", "Special Attack": "SP.ATK",
             "Special Defense": "SP.DEF", "Speed": "SPEED"}
    for stat, val in stats:
        # A gauge per stat: 12 cells against the maximum (255), the filled part
        # coloured by how strong it is, the rest a faint track. "▆" leaves a gap
        # above each bar so the six don't merge into one block.
        filled = max(1, min(12, round(val / 255 * 12)))
        colour = "\033[38;5;160m" if val < 50 else "\033[38;5;178m" if val < 90 else "\033[38;5;28m"
        track = "\033[38;5;108m"
        bar = f"{colour}{'▆' * filled}{track}{'▆' * (12 - filled)}{RESET}"
        stat_rows.append(f"{short.get(stat, stat[:6]):<6} {val:>3} {bar}")
    stat_keys = ["hp", "attack", "defense", "special-attack", "special-defense", "speed"]
    base_total = sum(val for _, val in stats)

    def facts_for(rec):
        """The green display's facts: the species' type, size and base stats (with
        their total) and, for one of yours, its IVs in a column beside them."""
        total = f"{INFO_SOFT}{'TOTAL':<6} {base_total:>3}{RESET}"
        if not has_ivs(rec):
            return head + [f"{BOLD}BASE STATS{RESET}"] + stat_rows + [total]
        ivs = rec["ivs"]
        rows = [f"{row} {iv_text(ivs[k])}" for row, k in zip(stat_rows, stat_keys)]
        iv_total = sum(ivs[k] for k in stat_keys)
        return head + [f"{BOLD}{'BASE STATS':<24}IV{RESET}"] + rows + \
            [f"{total}{' ' * 13}{INFO_SOFT}{iv_total:>3}{RESET}"]

    facts = facts_for(None)

    def story(rec, W):
        """Lines about one of your Pokemon (it may be from before 1.0): its level,
        then a small table (grey labels, the values lined up beside them)."""
        title = pretty(name)

        def fact(label, value):
            """A row of the table: a long value wraps under itself, not under the label."""
            lines = device.wrap_lines([value], max(10, W - 11))
            return "\n".join([f"{GREY}{label:<11}{RESET}{lines[0]}"] + [" " * 11 + l for l in lines[1:]])

        out = [level_line(rec, rec.get("nature")), SPACER]
        if rec.get("legacy") and not rec.get("caught_at"):
            out.append(fact("Caught", f"{GREY}before poketerm 1.0{RESET}"))
        else:
            when = collection.when_text(rec.get("caught_at"))
            out.append(fact("Caught", f"{when} ({collection.time_of_day(rec['caught_at'])})" if when
                            else f"{GREY}date unknown{RESET}"))
            who = rec.get("original_trainer")
            by = who or f"{GREY}unknown{RESET}"
            if rec.get("met_level") is not None:
                by += f" {GREY}·{RESET} met at Lv {rec['met_level']}"
            out.append(fact("Trainer", by))
        for hop in (rec.get("history") or [])[-1:]:
            earlier = len(rec["history"]) - 1
            more = f" {GREY}(+{earlier} earlier){RESET}" if earlier else ""
            out.append(fact("Traded", f"from {hop.get('from')} on {collection.date_text(hop.get('date'))}{more}"))
        for ev in (rec.get("evolutions") or [])[-1:]:
            when = f" on {collection.date_text(ev.get('date'))}" if ev.get("date") else ""
            out.append(fact("Evolved", f"from {pretty(ev['from'])}{when}"))
        friendship = rec.get("friendship", 70)
        out.append(fact("Friendship", f"{friendship_hearts(friendship)} {GREY}{friendship_words(friendship)}{RESET}"))
        # The highlights, each on its own line under the table
        no = rec.get("catch_no")
        if not (rec.get("legacy") and not rec.get("caught_at")):
            mine = not rec.get("history")
            if mine and no == 1:
                out.append(f"{GREEN}✦ Your very first {title}!{RESET}")
            elif mine and no:
                out.append(f"{GREY}✦ Your {collection.ordinal(no)} {title}{RESET}")
            elif no:
                out.append(f"{GREY}✦ Their {collection.ordinal(no)} {title}{RESET}")
        # Legendaries only obey once your badges allow their level, as in the games.
        try:
            import gyms, battle
            level = battle.level_for_exp(int(rec.get("exp") or 0), battle.growth_rate(name))
            if level > gyms.obedience_level(rec):
                need = gyms.badges_for_level(level)
                out.append(f"{RED}Won't obey in battle until you have {need} badges{RESET}")
        except Exception:
            pass
        # (Its ability, held item and judge are on the green display: see battle_info)
        # The Champion Ribbon: only Pokemon in a team that beat the Elite Four have one.
        ribbons = [r for r in rec.get("ribbons") or [] if r.get("kind") == "champion"]
        if ribbons:
            import hall_of_fame
            times = f"  {YELLOW}{BOLD}×{len(ribbons)}{RESET}" if len(ribbons) > 1 else ""
            first = ribbons[0]
            with_whom = f" with {first['trainer']}" if first.get("trainer") else ""
            out += ["", hall_of_fame.RIBBON + times,
                    f"{YELLOW}Champion · entered the Hall of Fame{RESET}",
                    f"{GREY}First won {collection.date_text(first.get('date'))}{with_whom}{RESET}"]
        return [line for row in out for line in row.split("\n")]     # a wrapped fact is two rows

    def battle_info(rec, detail=3):
        """Your Pokemon's ability, held item and the judge's verdict on its IVs,
        for the green display under the species' base stats (in a small window
        it goes under the page). Kept off the main screen so a big Pokemon's
        sprite and story fit on the full device. `detail` 3 is everything; a
        short window gets less (2: no ability description, 1: no note on the
        IVs, 0: no gap above the section)."""
        if rec is None or showcase:
            return []
        import items
        out = ([""] if detail >= 1 else []) + [info_heading(f"YOUR {pretty(name).upper()}")]
        if rec.get("ability"):
            out.append(info_row("ABILITY", pretty(rec["ability"])))
            about_it = ability_text(rec["ability"], limit=200) if detail >= 3 else ""
            lines = textwrap.wrap(about_it, INFO_W)
            if len(lines) > 2:                       # two lines at most: the rest is "..."
                lines = [lines[0], textwrap.shorten(" ".join(lines[1:]), INFO_W, placeholder="...")]
            out += [f"{INFO_SOFT}{l}{RESET}" for l in lines]
        out.append(info_row("ITEM", items.name(rec["held"]) if rec.get("held") else f"{INFO_SOFT}none{RESET}"))
        judged = judge(rec.get("ivs"))                                   # the games' judge
        if judged:
            out.append(info_row("JUDGE", judged.split(" (")[0]))
            if detail >= 2:
                out.append(f"{INFO_SOFT}IVs: 0-31 each, ★ is perfect{RESET}")
        return device.wrap_lines(out, INFO_W)

    try:
        sys.stdout.write("\033[?7l")
        clear()
        while True:
            group = groups[current]
            pick = min(picks[current], max(0, len(group) - 1))
            rec = group[pick] if group else None
            other = "shiny" if current == "normal" else "normal"
            sprite = sprites.get(current)
            if sprite is None:
                sprite = sprites[current] = trade_ui.get_sprite({"name": name, "shiny": current == "shiny"})
            sprite_w = max([device.visible_width(l) for l in sprite] + [0])
            W = min(device.STANDARD_WIDTH, device.available_width())   # the standard screen (a big sprite is drawn to fit)
            label = "★ SHINY" if current == "shiny" else "NORMAL"

            def about(r, i):
                """The lines under the sprite for Pokemon `r` (number i+1 of this kind)."""
                if r is None:
                    return [f"{GREY}You don't have a {pretty(name)} right now.{RESET}"]
                n = len(group)
                heart = f"{RED}♥{RESET} " if r.get("favourite") else ""
                sign = {"male": f" {CYAN}♂{RESET}", "female": f" {PINK}♀{RESET}"}.get(r.get("gender"), "")
                shiny = f" {YELLOW}★{RESET}" if r.get("shiny") else ""
                title_text = (f'{YELLOW}{BOLD}"{r["nickname"]}"{RESET} {GREY}the {pretty(name)}{RESET}'
                              if r.get("nickname") else f"{YELLOW}{BOLD}YOUR {pretty(name).upper()}{RESET}")
                title = f"{heart}{title_text}{sign}{shiny}"
                count = f"◀ {i + 1} of {n} ▶" if n > 1 else ""      # which one of yours this is
                gap = W - device.visible_width(title) - len(count)
                out = [title + " " * max(2, gap) + f"{GREY}{count}{RESET}" if count else title]
                out += story(r, W)
                if r.get("favourite"):
                    out.append(f"{RED}♥ Favourite{RESET} {GREY}· protected from trading{RESET}")
                return device.wrap_lines(out, W)          # counted as drawn: long lines wrap

            below = [] if showcase else [f"{GREY}{'─' * W}{RESET}"]
            if not showcase:
                below += about(rec, pick)
                if rec and groups[other]:
                    below.append(f"{GREY}You also have {len(groups[other])} {other} - press s{RESET}")
                # Every one of this Pokemon - normal or shiny, favourite or not,
                # traded or not - gets the same height, so stepping through them,
                # switching with s or pressing f never resizes the page. The spare
                # rows go at the very bottom, so the text itself never has gaps.
                everyone = [r for g in ("normal", "shiny") for r in groups[g]]
                tallest = max([len(about(dict(r, favourite=True), 0)) for r in everyone] or [0])
                tallest += 1 if groups["normal"] and groups["shiny"] else 0     # the "press s" line
                below += [""] * (tallest - (len(below) - 1))

            if showcase:
                keys = [("←→", other.title()), ("b", "Back")]
            else:
                keys = ([("←→", "Next")] if len(group) > 1 else [])
            if groups[other] and not showcase:
                keys.append(("s", other.title()))
            if rec and not showcase:
                keys += [("n", "Nickname"), ("f", "Unfav" if rec.get("favourite") else "Fav"),
                         ("c", "Candy"), ("i", "Item"), ("r", "Release")]
            if not showcase:
                keys += [("b", "Back")]

            # The green display: the species' facts, then yours (the same height for
            # every one of this kind, so stepping through them never resizes the page)
            # As much of it as the green display has room for (everything in a tall
            # window, or when there's no right half and it goes under the page)
            facts = facts_for(rec if not showcase else None)
            everyone_here = [r for g in ("normal", "shiny") for r in groups[g]]
            _, win_rows = device.terminal_size()
            mine = []
            for detail in (3, 2, 1, 0):
                tallest_info = max([len(battle_info(r, detail)) for r in everyone_here] or [0])
                fits = device.right_height(facts + [""] * tallest_info, keys) <= win_rows - 1
                if fits or not device.full_rows(W, facts, keys):
                    mine = battle_info(rec, detail)
                    mine += [""] * (tallest_info - len(mine))
                    break
            info = facts + mine

            # The sprite only if the window has room for it and the story:
            # nothing important may scroll off a small window.
            header = [f"{YELLOW}{BOLD}{f'No. {pid:03d}  {name.replace(chr(45), chr(32)).upper()}':^{W}}{RESET}",
                      f"{GREY}{label:^{W}}{RESET}", ""]
            room = device.fit_rows(W, info, keys) - len(header) - len(below)
            full_room = device.full_rows(W, info, keys) - len(header) - len(below)
            if sprite and SPACER in below and len(sprite) > full_room:
                below.remove(SPACER)      # a tight window: the sprite's size matters more than a gap
                room, full_room = room + 1, full_room + 1
            if sprite and sprite_w <= W and len(sprite) <= max(room, full_room) and \
                    (len(sprite) <= full_room or full_room < MIN_SPRITE_ROWS):
                pad = (W - sprite_w) // 2
                art = [" " * pad + l for l in sprite]
            elif sprite and full_room >= MIN_SPRITE_ROWS:
                # The window has room for the whole Pokedex but not a big sprite (Venusaur,
                # Charizard...): keep the full device and draw the sprite a little smaller.
                import battle_sprites
                small = battle_sprites.fit(sprite, W - 2, full_room)
                small_w = max([device.visible_width(l) for l in small] + [0])
                art = [" " * ((W - small_w) // 2) + l for l in small]
            elif sprite:
                which = "wider" if sprite_w > W else "taller"     # never draw part of a Pokemon
                art = [f"{GREY}(make the window {which} to see the sprite){RESET}"]
            else:
                art = [f"{GREY}{'(no sprite available)':^{W}}{RESET}"]
            # The same size for every Pokemon: a small sprite sits in the middle
            # of the space it has, with its story at the bottom of the screen
            spare = device.page_rows(info, keys) - len(header) - len(art) - len(below)
            if spare > 0:
                art = [""] * (spare // 2) + art + [""] * (spare - spare // 2)
            lines = header + art + below

            nature = (rec or {}).get("nature") or ""
            device.show(lines, width=W, info=info, keys=keys,
                        slots=(f"No. {pid:03d}", (nature or f"{pick + 1} of {len(group)}") if rec else current.title()),
                        lights=(True, current == "shiny", bool(rec)),
                        status=pretty(name), title=f"No. {pid} {pretty(name)}", info_on_screen=True)

            key = device.readkey()
            if key is None:
                continue                      # window resized: redraw to fit
            if showcase:
                if key in (readchar.key.LEFT, readchar.key.RIGHT, "s"):
                    current = other           # normal <-> shiny
                    continue
                if key in device.SCROLL_KEYS:
                    continue                  # the mouse wheel: nothing to scroll here
                break
            if len(group) > 1 and key in (readchar.key.LEFT, readchar.key.RIGHT, readchar.key.UP, readchar.key.DOWN):
                step = 1 if key in (readchar.key.RIGHT, readchar.key.DOWN) else -1
                picks[current] = (pick + step) % len(group)
            elif key in device.SCROLL_KEYS:
                pass                          # just one (the mouse wheel sends these): stay
            elif key == "s" and groups[other]:
                current = other
            elif rec and key == "f":
                collection.set_favourite(rec["id"], not rec.get("favourite"))
                group[pick] = dict(rec, favourite=not rec.get("favourite"))
            elif rec and key == "n":
                group[pick] = dict(rec, nickname=ask_nickname(rec, name))
            elif rec and key == "i":
                group[pick] = item_screen(rec, name)
            elif rec and key == "c":
                group[pick] = feed_candy_screen(rec, name)
                if group[pick].get("name") != name:
                    break                         # it evolved: back to the list, where it now is
            elif rec and key == "r":
                if release_screen(rec, name):
                    group.pop(pick)
                    picks[current] = max(0, min(pick, len(group) - 1))
                    if not group:
                        if groups[other]:
                            current = other
                        else:
                            break
            else:
                break
    finally:
        sys.stdout.write("\033[?7h")
        signal.signal(signal.SIGWINCH, signal.SIG_DFL)

# -----------------------
# Help
# -----------------------
def print_help():
    print(f"""
    {YELLOW}Poketerm Pokedex Help{RESET}  (poketerm {poketerm_version()})
    -----------------------
    Usage:
    {GREEN}pokedex [gen]{RESET}    Open the Pokedex for a specific generation (1-8).
    {GREEN}pokedex --help{RESET}   Display this help message.

    Controls:
    {GREEN}↑/↓{RESET}           Move the cursor up and down.
    {GREEN}←/→{RESET}           Change pages quickly.
    {GREEN}Enter{RESET}         View detailed stats and sprites (if caught).
    {GREEN}/{RESET}             Search for a Pokemon by name or number (any generation).
    {GREEN}1-8{RESET}           Switch to that generation's Pokedex.
    {GREEN}s{RESET}             Settings: generations to catch from, system details, animations, update check.
    {GREEN}p{RESET}             View trainer profile, progression and today's daily challenges.
    {GREEN}h{RESET}             Catch history: first, latest and rarest catch, busiest day, time of day.
    {GREEN}a{RESET}             View achievements.
    {GREEN}t{RESET}             Trade Pokemon with a trainer on your local network.
    {GREEN}b{RESET}             Battle: a trainer on your network, or practice against the computer.
    {GREEN}q{RESET}             Exit the Pokedex.
        """)

# -----------------------
# Main loop
# -----------------------
def settle_left_battle():
    """A battle left last time before it ended (the window was closed, or
    poketerm stopped) counts as a loss: say so."""
    try:
        import battle_record
        left = battle_record.left_battle()
    except Exception:
        return                        # never stop the Pokedex opening
    if left:
        lines = [f"{RED}{BOLD}You left a battle before it ended.{RESET}", "",
                 f"Your battle against {left.get('opponent', '?')} counts as a loss."]
        if left.get("kind") == "elite":
            lines += ["", "Your Elite Four challenge starts again", "from the beginning."]
        message_screen(lines, title="Battle")


def main():
    if len(sys.argv) > 1:
        arg = sys.argv[1].lower()
        if arg in ("-h", "--help", "help"):
            print_help()
            sys.exit(0)
        elif arg.isdigit() and 1 <= int(arg) <= 8:
            gen = int(arg)
        else:
            sys.exit(1)
    else:
        gen = 1
    
    pkm_list = load_generation(gen)
    stamp = pokedex_stamp()
    pokedex = load_pokedex()
    cursor = 0
    cursors = {}                      # where you were in each generation, to come back to
    redraw = True

    def switch_gen(new):
        nonlocal gen, pkm_list, cursor
        cursors[gen] = cursor
        gen, pkm_list = new, load_generation(new)
        cursor = min(cursors.get(new, 0), len(pkm_list) - 1)

    hide_cursor()
    try:
        while True:
            import device
            if redraw:
                page_size = draw(gen, cursor, pkm_list, pokedex)
            redraw = True
            key = device.readkey(timeout=CHECK_EVERY)
            if key == device.TICK:
                # Caught something in another terminal? Show it straight away
                # (and don't redraw when nothing changed: no flicker).
                now = pokedex_stamp()
                if now != stamp:
                    stamp, pokedex = now, load_pokedex()
                    _traded_cache.clear()
                else:
                    redraw = False
                continue
            if key is None:
                continue                      # window resized: redraw to fit
            last = len(pkm_list) - 1

            if key == "q": break
            elif key == "p": 
                trainer.render_trainer_profile(gen_progress=get_all_gen_progress())
                clear()
            elif key == "a": 
                achievements.display_hall_of_fame()
                clear()
            elif key == "t":
                import trade_ui
                clear()
                trade_ui.open_trade_page()
                pokedex = load_pokedex()      # trades change what you own
                _traded_cache.clear()
                clear()
                trade_ui.debug("pokedex: list redrawn")
            elif key == "s":
                settings_page()
                clear()
            elif key == "b":
                import battle_ui
                clear()
                battle_ui.battle_menu()
                pokedex = load_pokedex()
                clear()
            elif key == "h":
                import catch_history
                catch_history.history_page()
                clear()
            elif key == "/":
                found = search_pokedex(pokedex)
                if found:
                    if found["gen"] != gen:            # it's in another generation: go there
                        switch_gen(found["gen"])
                    cursor = pkm_list.index(found["name"])
                clear()
            elif key in "12345678" and len(key) == 1:
                switch_gen(int(key))                  # that generation's Pokedex
            elif key == readchar.key.UP:
                cursor = max(0, cursor - 1)
            elif key == readchar.key.DOWN:
                cursor = min(last, cursor + 1)
            elif key == readchar.key.RIGHT:
                cursor = min(last, (cursor // page_size + 1) * page_size)
            elif key == readchar.key.LEFT:
                cursor = max(0, (cursor // page_size - 1) * page_size)
            elif key == readchar.key.ENTER:
                pkm = pkm_list[cursor]
                n = pokedex.get(pkm, {}).get("normal", 0)
                s = pokedex.get(pkm, {}).get("shiny", 0)
                if n > 0 or s > 0:
                    clear()
                    draw_details(pkm, n > 0, s > 0)
                    pokedex = load_pokedex()      # candy can make it evolve
                    clear()
                else:
                    import device
                    device.show(["", f"{RED}{'Not caught yet!':^40}{RESET}", "",
                                 f"{'Catch a normal or shiny one to':^40}", f"{'see its Pokedex entry.':^40}"],
                                width=40, info=[f"No. {dex_number(pkm):03d}", f"{BOLD}{pretty(pkm).upper()}{RESET}",
                                                "", "Not caught yet"],
                                keys=[("any", "Back")], slots=(f"Gen {gen}", ""), lights=(True, False, False),
                                status="Keep catching!")
                    device.wait_for_key()
    finally:
        show_cursor()
        sys.stdout.write(RESET)
        sys.stdout.flush()

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1].lower() in ("-h", "--help", "help"):
        print_help()          # no trainer profile needed just to read the help
        sys.exit(0)
    import device
    # Closing the window (SIGHUP) or being stopped (SIGTERM) exits like Ctrl+C
    # does, so a battle left half way is counted (as a loss) before poketerm goes
    signal.signal(signal.SIGHUP, lambda *_: sys.exit(129))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        with device.fullscreen():     # off the scroll history; quitting restores the terminal
            clear()
            try:
                import evolution
                evolution.recover()       # finish an evolution that was being saved when poketerm stopped
            except Exception:
                pass                      # never stop the Pokedex opening
            trainer.load_trainer_profile()
            settle_left_battle()
            main()
    except KeyboardInterrupt:
        sys.exit(130)                 # Ctrl+C: just quit
