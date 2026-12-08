"""Battle screens on the Pokedex device. This part: choosing your team.

Only Pokemon you own can battle. Each one is listed individually (two Pikachu
at different levels are two entries), highest level first, and `/` searches
them by name or number like the Pokedex's own search.
"""
import re
import textwrap
from pathlib import Path

import readchar

import type_badges

RESET = "\033[0m"
BOLD = "\033[1m"
GREY = "\033[38;5;245m"
YELLOW = "\033[33m"
GREEN = "\033[38;5;77m"
RED = "\033[31m"
CYAN = "\033[38;5;80m"
INVERT = "\033[7m"
WIDTH = 46
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def pretty(name):
    import battle
    return battle.pretty(name)


def dex_no(name):
    try:
        import trade_store
        return trade_store.dex_order().get(name, 0)
    except Exception:
        return 0


def team_entries():
    """Every Pokemon you own that could battle, highest level first."""
    import battle
    import collection
    entries = []
    for rec in collection.reconcile():
        try:
            rate = battle.growth_rate(rec["name"])
            level = battle.level_for_exp(int(rec.get("exp") or 0), rate)
            moves = battle.moveset(rec["name"], level)
            types = battle.species(rec["name"])["types"]
        except (OSError, ValueError, KeyError):
            continue                                   # no data for it: it can't battle
        entries.append({
            "rec": rec, "name": rec["name"], "no": dex_no(rec["name"]), "shiny": bool(rec.get("shiny")),
            "level": level, "exp": int(rec.get("exp") or 0), "moves": moves, "types": types,
            "label": rec.get("nickname") or pretty(rec["name"]),
        })
    entries.sort(key=lambda e: (-e["level"], -e["exp"], e["no"], e["shiny"]))
    return entries


def describe(e, chosen=None):
    mark = f"{GREEN}✓{RESET}" if chosen else " "
    heart = f"{RED}♥{RESET}" if e["rec"].get("favourite") else " "
    star = f"{YELLOW}★{RESET}" if e["shiny"] else " "
    ribbon = "\033[1;38;5;220m✪\033[0m" if any(r.get("kind") == "champion" for r in e["rec"].get("ribbons") or []) else " "
    kinds = "/".join(t[:3].title() for t in e["types"])
    name = e["label"][:12]
    import gyms
    if e["level"] > gyms.obedience_level(e["rec"]):      # a legendary your badges can't command yet
        kinds = f"{RED}won't obey{RESET}"
    text = f"{mark} Lv{e['level']:<3} {name:<12}{star}{heart}{ribbon} {GREY}{kinds}{RESET}"
    if not e["moves"]:
        text = f"{GREY}{ANSI.sub('', text)}  can't battle yet{RESET}"
    return text


def pick_team(size, title="CHOOSE YOUR TEAM", heading_info=None):
    """Let the player choose `size` of their Pokemon. Returns the chosen
    records (in the order chosen) or None if they cancel."""
    import device
    import search
    entries = team_entries()
    usable = [e for e in entries if e["moves"]]
    if len(usable) < size:
        device.show([f"{RED}You need {size} Pokemon that can battle.{RESET}", "",
                     f"You have {len(usable)}. Keep catching and try again!"],
                    width=WIDTH, keys=[("any", "Back")], slots=("Battle", f"{len(usable)}/{size}"),
                    status="Battle", title="Battle", middle=True)
        device.wait_for_key()
        return None
    chosen, cursor, note = [], 0, ""
    while True:
        W = min(WIDTH, device.available_width())
        keys = [("↑↓", "Move"), ("←→", "Page"), ("⏎", "Add"), ("/", "Search"), ("c", "Confirm"), ("b", "Back")]
        header = [f"{YELLOW}{BOLD}{title:^{W}}{RESET}",
                  f"{GREY}Pick {size}. Highest levels are listed first.{RESET}",
                  f"{GREY}{'─' * W}{RESET}"]
        room = max(4, device.page_rows([""] * (size + 9), keys) - len(header) - 2)   # the list fills the screen
        cursor = max(0, min(cursor, len(entries) - 1))
        page = cursor // room
        lines = list(header)
        for i in range(page * room, min(len(entries), page * room + room)):
            e = entries[i]
            text = describe(e, e in chosen)
            if i == cursor:
                lines.append(f"{INVERT}> {ANSI.sub('', text)[:W - 2]:<{W - 2}}{RESET}")
            else:
                lines.append("  " + text)
        pages = (len(entries) + room - 1) // room
        lines += [device.FOOTER, f"{GREY}Page {page + 1}/{pages}{RESET}", note]     # at the bottom of the screen
        sel = entries[cursor]
        info = [f"{BOLD}YOUR TEAM {len(chosen)}/{size}{RESET}", ""]
        info += [f"{n}. {e['label'][:12]:<12} Lv{e['level']}" for n, e in enumerate(chosen, 1)]
        info += [f"{GREY}{n}. ...{RESET}" for n in range(len(chosen) + 1, size + 1)]
        info += ["", f"{BOLD}{sel['label'][:16]}{RESET}  Lv{sel['level']}",
                 *(f"· {m.replace('-', ' ').title()}" for m in sel["moves"][:4])]
        info += [""] * (4 - len(sel["moves"][:4]))       # always room for 4 moves: the device never changes size
        device.show(lines, width=W, info=info, keys=keys, slots=("Battle", f"Team {len(chosen)}/{size}"),
                    lights=(True, False, len(chosen) == size), status="Choose your team", title="Battle")
        key = device.readkey()
        if key is None:
            continue
        note = ""
        if key == readchar.key.UP:
            cursor -= 1
        elif key == readchar.key.DOWN:
            cursor += 1
        elif key == readchar.key.RIGHT:
            cursor = min(len(entries) - 1, (page + 1) * room)
        elif key == readchar.key.LEFT:
            cursor = max(0, (page - 1) * room)
        elif key in (readchar.key.ENTER, "\n", " "):
            e = entries[cursor]
            if e in chosen:
                chosen.remove(e)
            elif not e["moves"]:
                note = f"{RED}{e['label']} doesn't know any moves it can battle with yet.{RESET}"
            elif len(chosen) >= size:
                note = f"{RED}Your team is full - remove one first (Enter on it).{RESET}"
            else:
                chosen.append(e)
        elif key == "/":
            found = search.search(entries, "FIND A POKEMON FOR YOUR TEAM",
                                  lambda e: describe(e, e in chosen), width=W,
                                  slots=("Battle", f"{len(entries)} Pokemon"), status="Search")
            if found:
                cursor = entries.index(found)
        elif key == "c":
            if len(chosen) == size:
                import gyms                       # each one's obedience level goes with it into battle
                return [dict(e["rec"], obey=gyms.obedience_level(e["rec"])) for e in chosen]
            note = f"{RED}Choose {size - len(chosen)} more first.{RESET}"
        elif key in ("b", "q", "\x1b"):
            return None
        elif key == "\x03":
            raise KeyboardInterrupt


# -- learning new moves (after a battle) ---------------------------------------
CARD_W = WIDTH - 2                  # a move card's width on the learning screens
KIND = {"physical": "Physical", "special": "Special", "status": "Status"}


def move_card(name, data, colour=GREY):
    """A move as a small card: its name and type badge, then its kind, power,
    accuracy and PP, in a rounded frame (coloured `colour`).

        ╭──────────────────────────────────────────╮
        │ PROTECT                         NORMAL   │
        │ Status    Power –   Accuracy –    PP 10  │
        ╰──────────────────────────────────────────╯
    """
    inner = CARD_W - 4
    title = pretty(name).upper()
    badge_w = type_badges.width(data["type"])
    top = f"{BOLD}{title[:inner - badge_w - 1]}{RESET}" + " " * max(1, inner - len(title[:inner - badge_w - 1]) - badge_w) \
        + type_badges.badge(data["type"])
    power = str(data["power"]) if data["power"] else "–"
    acc = f"{data['accuracy']}%" if data["accuracy"] else "–"
    facts = [KIND.get(data["class"], ""), f"Power {power}", f"Accuracy {acc}", f"PP {data['pp'] or 10}"]
    gap = max(1, (inner - sum(len(f) for f in facts)) // (len(facts) - 1))
    stats = (" " * gap).join(facts)
    stats += " " * max(0, inner - len(stats))
    pad = " " * ((WIDTH - CARD_W) // 2)                 # centred on the screen
    return [f"{pad}{colour}╭{'─' * (CARD_W - 2)}╮{RESET}",
            f"{pad}{colour}│{RESET} {top} {colour}│{RESET}",
            f"{pad}{colour}│{RESET} {GREY}{stats}{RESET} {colour}│{RESET}",
            f"{pad}{colour}╰{'─' * (CARD_W - 2)}╯{RESET}"]


def move_about(data, rows=2):
    """The move's description, wrapped under its card (at most `rows` lines)."""
    import textwrap
    text = textwrap.wrap(data.get("effect") or data.get("text") or "", CARD_W - 4)
    if len(text) > rows:
        text = text[:rows - 1] + [textwrap.shorten(" ".join(text[rows - 1:]), CARD_W - 4, placeholder="...")]
    return [f"  {GREY}{l}{RESET}" for l in text]


MOVE_HEAD = f"     {GREY}{'MOVE':<14} {'TYPE':<5} {'KIND':<8} {'POW':>3} {'ACC':>5}{RESET}"


def move_row(name, data):
    """One move in a list, lined up under MOVE_HEAD: name, type, kind, power, accuracy."""
    power = data["power"] if data["power"] else "–"
    acc = f"{data['accuracy']}%" if data["accuracy"] else "–"
    return (f"{pretty(name)[:14]:<14} {type_badges.badge(data['type'], 3)} {KIND.get(data['class'], ''):<8} "
            f"{power:>3} {acc:>5}")


def learn_new_moves(fighter):
    """Offer `fighter` each move it reached by levelling up in the battle, like
    the games: it learns it straight away if it knows fewer than four moves,
    otherwise the trainer picks one to forget (or keeps the moves it has).
    Saves the result and returns the moves it now knows."""
    import battle
    import collection
    import device
    moves = fighter.kept_moves()
    changed = False
    for new in fighter.to_learn:
        if new in moves:
            continue
        data = battle.move_for(fighter, new)
        if len(moves) < 4:
            moves.append(new)
            changed = True
            device.show(["", f"{GREEN}{BOLD}{f'{fighter.short} learned {pretty(new)}!':^{WIDTH}}{RESET}", "",
                         *move_card(new, data, GREEN), *move_about(data, 3)],
                        width=WIDTH, keys=[("any", "Continue")], slots=("Battle", f"Lv {fighter.level}"),
                        status="New move!", title="Battle", middle=True)
            device.wait_for_key()
            continue
        note = ""
        while True:
            lines = [f"{YELLOW}{BOLD}{'NEW MOVE':^{WIDTH}}{RESET}", "",
                     f"{fighter.short} wants to learn {BOLD}{pretty(new)}{RESET}!", "",
                     *move_card(new, data, YELLOW), *move_about(data), "",
                     f"But {fighter.short} already knows four moves.",
                     f"Which move should it {BOLD}forget{RESET}?", "", MOVE_HEAD]
            for i, m in enumerate(moves, 1):
                lines.append(f"  {BOLD}{i}{RESET}  {move_row(m, battle.move_for(fighter, m))}")
            lines += ["", f"  {BOLD}k{RESET}  {GREY}Don't learn {pretty(new)}{RESET}"]     # fits the longest move names
            if note:
                lines += ["", note]
            device.show(lines, width=WIDTH, info=[f"{BOLD}{fighter.short.upper()}{RESET}", f"Lv {fighter.level}", "",
                                                   "Choose a move to", "forget, or k to keep", "the ones it knows."],
                        keys=[("1-4", "Forget"), ("k", "Keep")], slots=("Battle", f"Lv {fighter.level}"),
                        status="New move!", title="Battle")
            key = device.readkey()
            if key is None:
                continue
            if key in ("1", "2", "3", "4") and int(key) <= len(moves):
                old = moves[int(key) - 1]
                moves[int(key) - 1] = new
                changed = True
                forget_scene(fighter, old, new)
                break
            if key in ("k", "b", "\x1b"):
                device.show(["", f"{f'{fighter.short} did not learn {pretty(new)}.':^{WIDTH}}", "",
                             *move_card(new, data, GREY)], width=WIDTH,
                            keys=[("any", "Continue")], slots=("Battle", f"Lv {fighter.level}"),
                            status="New move", title="Battle", middle=True)
                device.wait_for_key()
                break
            note = f"{RED}Press 1-{len(moves)} or k.{RESET}"
    if changed and fighter.id:
        collection.set_moves(fighter.id, moves)
    return moves


PUFF = "*+·. "                      # the old move puffs away, character by character


def _cut(line, n):
    """The first `n` columns of a coloured line (its colours kept)."""
    out, shown, i = [], 0, 0
    while i < len(line) and shown < n:
        m = ANSI.match(line, i)
        if m:
            out.append(m.group(0))
            i = m.end()
            continue
        out.append(line[i])
        shown += 1
        i += 1
    return "".join(out) + RESET


def forget_scene(fighter, old, new):
    """The games' "1, 2 and... Poof!": the count types out a beat at a time, the
    old move's card puffs away, then the new one's draws in. Any key skips to
    the end; with animations off (Settings) it shows the end straight away."""
    import battle
    import device
    old_card = move_card(old, battle.move_for(fighter, old), GREY)
    new_card = move_card(new, battle.move_for(fighter, new), GREEN)
    blank_card = [""] * len(old_card)
    forgot = f"{fighter.short} forgot {BOLD}{pretty(old)}{RESET}..."
    forgot_w = len(ANSI.sub("", forgot))
    learned = f"...and learned {pretty(new)}!"
    centre = lambda width: " " * max(0, (WIDTH - width) // 2)       # each message centred (typed from its start)
    forgot = centre(forgot_w) + forgot
    forgot_w += len(centre(forgot_w))
    skip = [False]
    try:
        import settings
        skip[0] = not settings.animations_on()
    except Exception:
        pass

    def frame(count, card, lines=(), done=False):
        lines = list(lines) + [""] * (3 - len(lines))        # always the same height: the device never jumps
        body = ["", f"{YELLOW}{BOLD}{count:^{WIDTH}}{RESET}", "", *card, "", *lines]
        device.show(body, width=WIDTH, keys=[("any", "Continue" if done else "Skip")],
                    slots=("Battle", f"Lv {fighter.level}"), status="New move!", title="Battle", middle=True)

    def wait(seconds):
        if not skip[0] and device.key_within(seconds) is not None:
            skip[0] = True

    count = ""
    for beat, pause in (("1, ", 0.5), ("2 and...", 0.7)):      # the count, a beat at a time
        for ch in beat:
            if skip[0]:
                break
            count += ch
            frame(count, old_card)
            wait(0.04)
        wait(pause)
    count = "1, 2 and... Poof!"
    plain = [ANSI.sub("", l) for l in old_card]
    for step in range(len(PUFF)):                               # the old card puffs away
        if skip[0]:
            break
        puffed = ["".join(c if c == " " else PUFF[min(step + ((i + r) % 3), len(PUFF) - 1)] for i, c in enumerate(l))
                  for r, l in enumerate(plain)]
        frame(count, [f"{YELLOW}{l}{RESET}" for l in puffed])
        wait(0.09)
    for n in range(len(forgot) - len(forgot.lstrip(" ")) + 1, forgot_w + 1):   # "Kingler forgot Wide Guard..."
        if skip[0]:
            break
        frame(count, blank_card, [_cut(forgot, n)])
        wait(0.03)
    wait(0.5)
    for n in range(1, len(learned) + 1):                        # the new card draws in as it's said
        if skip[0]:
            break
        frame(count, [_cut(l, n * WIDTH // len(learned)) for l in new_card],
              [forgot, "", f"{centre(len(learned))}{GREEN}{BOLD}{learned[:n]}{RESET}"])
        wait(0.03)
    frame(count, new_card, [forgot, "", f"{centre(len(learned))}{GREEN}{BOLD}{learned}{RESET}"], done=True)
    device.wait_for_key()


def learn_during_battle(game, s):
    """New moves as soon as they're reached, as in the games (battles against
    the computer; in a network battle both sides must keep the same moves until
    the end, so they're offered afterwards). It waits while the Pokemon is in
    the middle of something (Fly, Outrage...) or isn't itself (Transform)."""
    import battle
    side = game.sides[s]
    if game.needs_switch(0) or game.needs_switch(1):
        return                                  # mid-turn (U-turn...) or a faint: after the switch
    for f in side.team:
        if not f.to_learn or f.transformed or f.mimicked or game.winner is not None:
            continue
        if f is side.current and (game.forced(s) is not None or f.encore or f.disable):
            continue
        old_moves, old_pp = list(f.moves), list(f.pp)
        moves = learn_new_moves(f)
        f.to_learn = []
        f.moves = list(moves)
        f.pp = [old_pp[old_moves.index(m)] if m in old_moves else (battle.moves_data()[m]["pp"] or 10)
                for m in moves]


# -- the battle screen ---------------------------------------------------------
STATUS_TAG = {"paralysis": "PAR", "burn": "BRN", "poison": "PSN", "toxic": "TOX", "sleep": "SLP", "freeze": "FRZ"}
TYPE_SHORT = {"normal": "Nor", "fire": "Fir", "water": "Wat", "electric": "Ele", "grass": "Gra", "ice": "Ice",
              "fighting": "Fig", "poison": "Poi", "ground": "Gro", "flying": "Fly", "psychic": "Psy", "bug": "Bug",
              "rock": "Roc", "ghost": "Gho", "dragon": "Dra", "dark": "Dar", "steel": "Ste", "fairy": "Fai"}
LOG_ROWS = 3                         # the battle log's rows at the least (it grows to fill the screen)
MENU_ROWS = 5                        # room under the log for the menu: the four moves and Switch / Bag / Forfeit
WEATHER_LABEL = {"rain": "Rain", "sun": "Harsh sunlight", "sand": "Sandstorm", "hail": "Hail", "snow": "Snow"}
TERRAIN_LABEL = {"electric": "Electric Terrain", "grassy": "Grassy Terrain", "misty": "Misty Terrain",
                 "psychic": "Psychic Terrain"}


def team_row(f, after, selected):
    """One of your Pokemon in a list: name, level, HP bar, then `after`. The
    highlighted one is a single bar, but its HP bar keeps its colours (as the
    move menu's type badges do), so it never turns black."""
    before = f"{f.short[:12]:<12} Lv{f.level:<3} "
    bar = hp_bar(f.hp, f.max_hp, 12, smooth=False)       # rows of bars: kept apart
    if not selected:
        return f"  {before}{bar} {after}"
    rest = " " + ANSI.sub("", after)
    rest += " " * max(0, WIDTH - 2 - len(before) - 12 - len(rest))
    # The gauge sits on the highlight's own light colour, so the bar has no dark hole in it
    on_highlight = "\033[48;5;255m" + bar.replace(RESET, "") + RESET
    return f"{INVERT}> {before}{RESET}{on_highlight}{INVERT}{rest}{RESET}"


HP_EIGHTHS = " ▏▎▍▌▋▊▉"          # part of a character filled, in eighths: the bar moves smoothly
HP_BAR_CELLS = 15                 # the battle panels' HP bars are this wide (for the drain's timing)


def record_panel(r):
    """Your battle record on the green display: battles against trainers and
    practice battles, each with a win-rate gauge (the stat bars' style), then
    your badge case. Always the same height."""
    import badge_art
    import gyms
    soft = "\033[38;5;65m"                          # lighter text on the green display

    def block(title, won, lost):
        total = won + lost
        if not total:
            return [f"{BOLD}{title}{RESET}", f"{soft}No battles yet{RESET}", ""]
        filled = round(18 * won / total)
        gauge = f"\033[38;5;28m{'▆' * filled}\033[38;5;108m{'▆' * (18 - filled)}{RESET}"
        return [f"{BOLD}{title}{RESET}", f"Won {won:<5} Lost {lost}", f"{gauge} {round(100 * won / total):>3}% won"]

    return ([f"{BOLD}YOUR RECORD{RESET}", ""] + block("VS TRAINERS", r["wins"], r["losses"]) + [""]
            + block("PRACTICE", r["practice_wins"], r["practice_losses"]) + ["", badge_art.case_row(len(gyms.badges()))])


def hp_bar(hp, max_hp, width, smooth=True):
    """An HP gauge: green, then yellow below half, red below a fifth. In battle
    (`smooth`) it's drawn to an eighth of a character, so it drains smoothly, as
    in the games. In a list (not smooth) it's the stat bars' ▆, whose gap on top
    keeps the bars on rows next to each other apart."""
    share = hp / max_hp if max_hp else 0
    if not smooth:
        filled = max(1, round(share * width)) if hp > 0 else 0
        colour = "\033[38;5;71m" if share > .5 else "\033[38;5;178m" if share > .2 else "\033[38;5;160m"
        return f"{colour}{'▆' * filled}\033[38;5;238m{'▆' * (width - filled)}{RESET}"
    eighths = round(share * width * 8)
    if hp > 0:
        eighths = max(1, eighths)                     # any HP left shows
    full, part = divmod(min(eighths, width * 8), 8)
    colour = "\033[38;5;71m" if share > .5 else "\033[38;5;178m" if share > .2 else "\033[38;5;160m"
    track = "\033[38;5;238m"
    edge = f"\033[48;5;238m{colour}{HP_EIGHTHS[part]}\033[49m" if part else ""
    rest = width - full - (1 if part else 0)
    return f"{colour}{'█' * full}{edge}{track}{'█' * rest}{RESET}"


BALL_COLOUR = {"ok": "\033[38;5;196m", "status": "\033[38;5;214m", "out": "\033[38;5;240m"}


def party_balls(v, gap=" "):
    """The team as Poke Balls, like the games' party indicator: red for each
    Pokemon that can battle, amber with a status condition, grey once fainted."""
    import device
    states = v.get("balls") or ["ok"] * v["alive"] + ["out"] * (v["size"] - v["alive"])
    if device.no_color():                      # no colours: a fainted one is an empty circle
        return gap.join("○" if s == "out" else "◓" for s in states)
    return gap.join(f"{BALL_COLOUR[s]}◓{RESET}" for s in states)


def panel(v, mine, W, own_row=False):
    """The lines for one side's Pokemon: its name and team, then its HP.

    Beside a sprite (`own_row`: there are spare rows there) the team's Poke Balls
    get a row of their own above the name, lined up with it and the HP bar on the
    left, the same for both sides and any team size. Without that room they sit
    at the end of the name line, spaced out, closing up only if they must."""
    balls = party_balls(v)
    status = f" {YELLOW}{STATUS_TAG[v['status']]}{RESET}" if v.get("status") in STATUS_TAG else ""
    star = f" {YELLOW}★{RESET}" if v.get("shiny") else ""
    sign = {"male": f"\033[38;5;75m♂{RESET}", "female": f"\033[38;5;204m♀{RESET}"}.get(v.get("gender"), "")
    vis = lambda text: len(ANSI.sub("", text))

    def name_line(room):
        """The name line, at most `room` wide: "Your" goes first, then the trainer's name is shortened."""
        owner = "Your" if mine else f"{v['trainer']}'s"
        rest = f"{BOLD}{v['label']}{RESET}{sign}{star} Lv{v['level']}{status}"
        head = f"{GREY}{owner}{RESET} {rest}"
        over = vis(head) - room
        if over > 0 and mine:
            head = rest
        elif over > 0:
            owner = v["trainer"][:max(1, len(v["trainer"]) - over - 1)] + "…'s"
            head = f"{GREY}{owner}{RESET} {rest}"
            if vis(head) > room:                        # even shortened it doesn't fit: just the Pokemon
                head = rest
        return head

    # As in the games: your own Pokemon's HP in numbers, the opponent's only as its bar
    hp_text = f"{round(v['hp']):>3}/{v['max_hp']:<3}" if mine else ""      # (mid-drain the HP isn't whole)
    hp_line = f"{hp_bar(v['hp'], v['max_hp'], max(8, W - 12))} {hp_text}"
    head = name_line(W)
    if own_row:
        return [balls, head, hp_line]                   # above the name, from its left edge
    if vis(head) + 1 + vis(balls) <= W:
        return [head + " " * (W - vis(head) - vis(balls)) + balls, hp_line]
    balls = party_balls(v, gap="")                      # no room anywhere else: the balls close up
    head = name_line(W - 1 - vis(balls))
    return [head + " " * max(1, W - vis(head) - vis(balls)) + balls, hp_line]


def move_rows(fighter, cursor, W):
    import battle
    rows = []
    for i, m in enumerate(fighter.moves):
        d = battle.move_for(fighter, m)
        power = d["power"] or "-"
        pp = f"{fighter.pp[i]}/{d['pp'] or 10}"
        # The type badge keeps its colour even on the highlighted row, as in the games.
        before, after = f"{i + 1} {pretty(m)[:14]:<14} ", f" {str(power):>3}  PP {pp:>5}"
        badge = type_badges.badge(d["type"], 3)
        if i == cursor:
            rest = W - 2 - len(before) - type_badges.width(d["type"], 3) - len(after)
            rows.append(f"{INVERT}> {before}{RESET}{badge}{INVERT}{after}{' ' * max(0, rest)}{RESET}")
        elif fighter.pp[i] == 0:
            rows.append(f"  {GREY}{before}{RESET}{badge}{GREY}{after}{RESET}")
        else:
            rows.append(f"  {before}{badge}{after}")
    return rows


def move_info(fighter, cursor):
    import battle
    if not (0 <= cursor < len(fighter.moves)):
        return []
    m = fighter.moves[cursor]
    d = battle.move_for(fighter, m)
    words, line, out = (d["effect"] or d["text"] or "").split(), "", []
    for w in words:
        if len(line) + len(w) + 1 > 26:
            out.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    if line:
        out.append(line)
    return [f"{BOLD}{pretty(m).upper()}{RESET}", "",
            f"Type      {type_badges.badge(d['type'])}", f"Kind      {d['class'].title()}",
            f"Power     {d['power'] or '-'}", f"Accuracy  {str(d['accuracy']) + '%' if d['accuracy'] else '-'}",
            f"PP        {fighter.pp[cursor]}/{d['pp'] or 10}", "", *out[:6]]


def yours(log, me):
    """Battle messages as you read them: your own Pokemon are "Your ..."."""
    mine = f"{me}'s "
    shown = [l for l in log if (" Exp. Points!" not in l and "Exp. Share" not in l)
             or l.startswith(mine) or f"of {mine}team" in l]          # only your Pokemon's experience
    return [line.replace(mine, "Your ", 1) if line.startswith(mine) else line.replace(mine, "your ") for line in shown]


SPRITE_W, SPRITE_H = 18, 7          # the box each small sprite fits in


def place(sprite, width, height, dx=0, hide=False, sink=0, right=False):
    """A sprite in a width x height box: shifted dx columns (a lunge or shake),
    hidden (a hit flash) or sunk `sink` rows (fainting)."""
    rows = [] if hide else sprite[: max(0, len(sprite) - sink)]
    rows = [""] * (height - len(rows)) + rows                 # sits on the bottom of its box
    out = []
    for r in rows[-height:]:
        w = len(ANSI.sub("", r))
        lead = (width - w - 1 if right else 1) + dx
        lead = max(0, min(lead, width - w))
        out.append(" " * lead + r + " " * max(0, width - w - lead))
    return out


BALL_ICON = ["\033[38;5;196m▄██▄\033[0m", "\033[38;5;255m▀██▀\033[0m"]     # a Poke Ball, red over white
TINT_RE = re.compile(r"\b(38|48);(?:5;\d+|2;\d+;\d+;\d+)")      # a sprite's colours (256 or full colour)


def sprite_block(v, mine, W, anim):
    """The rows for one side: sprite and HP panel side by side."""
    import battle_sprites
    a = anim or {}
    # Fainted (and done dropping out of view): its sprite and HP box are gone, as in
    # the games, and the spot stays empty until the next Pokemon is sent out.
    gone = v.get("out") and "sink" not in a
    scale = a.get("scale", 1)
    if a.get("ball"):
        sprite = list(BALL_ICON)                       # being sent out: the Poke Ball first
    else:
        sprite = battle_sprites.small(v["name"], v.get("shiny"), max(2, round((SPRITE_W - 2) * scale)),
                                      max(1, round(SPRITE_H * scale)), mirror=mine)
    if a.get("tint"):                                  # a red glow going back, a white flash coming out
        sprite = [TINT_RE.sub(lambda m: f"{m.group(1)};5;{a['tint']}", l) for l in sprite]
    pw = W - SPRITE_W - 1
    pan = ["", ""] if gone or a.get("nopanel") else panel(v, mine, pw, own_row=True)
    box = place(sprite, SPRITE_W, SPRITE_H, a.get("dx", 0), a.get("hide") or gone, a.get("sink", 0), right=not mine)
    rows = []
    for i in range(SPRITE_H):
        # Opponent: panel at the top left, sprite on the right. You: sprite left, panel bottom right.
        first = SPRITE_H - len(pan)
        text = pan[i] if (not mine and i < len(pan)) else pan[i - first] if (mine and i >= first) else ""
        text += " " * max(0, pw - len(ANSI.sub("", text)))
        rows.append(f"{text} {box[i]}" if not mine else f"{box[i]} {text}")
    return rows


def screen(title, view, log, menu, info, status, keys, W=WIDTH, anim=None, typed=None):
    """The battle screen. view[0] is always you. anim: {0 or 1: {"dx", "hide", "sink"}}.
    typed: show only this many letters of the newest message (it's being typed out)."""
    import device
    newest_shown = bool(log) and bool(yours(log[-1:], view[0]["trainer"]))
    log = yours(log, view[0]["trainer"])
    if typed is not None and newest_shown and log:
        log = log[:-1] + [log[-1][:typed]]
    lines = [f"{YELLOW}{BOLD}{title:^{W}}{RESET}", f"{GREY}{'─' * W}{RESET}"]
    menu_rows = max(len(menu), MENU_ROWS)
    needed = 2 + 2 * SPRITE_H + 2 + LOG_ROWS + menu_rows
    log_least = LOG_ROWS
    if device.fit_rows(W, info, keys) >= needed:
        lines += sprite_block(view[1], False, W, (anim or {}).get(1))
        lines += sprite_block(view[0], True, W, (anim or {}).get(0))
    elif device.page_rows(info, keys) >= 2 + 5 + 1 + LOG_ROWS + 1 + menu_rows:
        lines += panel(view[1], False, W) + [""] + panel(view[0], True, W)     # a small window: no sprites
    else:
        # A very short window: no title or gap either, and fewer log rows, so the
        # four moves always fit (the device's own label already says "Battle")
        lines = panel(view[1], False, W) + panel(view[0], True, W)
        log_least = 1
    field = " · ".join(x for x in (WEATHER_LABEL.get(view[0].get("weather")),
                                   TERRAIN_LABEL.get(view[0].get("terrain"))) if x)
    if field:                            # the weather and terrain, as the games show them
        label = f" {field} "
        left = (W - len(label)) // 2
        lines.append(f"{GREY}{'─' * left}{RESET}{CYAN}{label}{RESET}{GREY}{'─' * (W - left - len(label))}{RESET}")
    else:
        lines.append(f"{GREY}{'─' * W}{RESET}")
    # The log fills the screen down to the menu, which always has room for the
    # four moves at the bottom (so nothing moves between choosing and watching).
    # A message too long for one line wraps onto the next (never cut off); the newest rows show.
    log_rows = max(log_least, device.page_rows(info, keys) - len(lines) - 1 - menu_rows)
    rows = [row for l in log[-log_rows:] for row in (textwrap.wrap(l, W) or [""])]
    shown = rows[-log_rows:]
    lines += shown + [""] * (log_rows - len(shown))
    lines += [device.FOOTER, f"{GREY}{'─' * W}{RESET}"] + menu + [""] * (menu_rows - len(menu))
    device.show(lines, width=W, info=info, keys=keys, slots=("Battle", f"Turn {status}"),
                lights=(True, view[0]["hp"] < view[0]["max_hp"] // 5, view[0]["hp"] > 0),
                status="Battle!", title="Battle", wrap=False)


STAT_LABELS = [("hp", "MAX. HP"), ("attack", "ATTACK"), ("defense", "DEFENSE"),
               ("special-attack", "SP. ATK"), ("special-defense", "SP. DEF"), ("speed", "SPEED")]


def level_up_box(up, totals=False):
    """The games' level-up box: each stat's increase, then (next key) the new totals."""
    cells = []
    for key, label in STAT_LABELS:
        if totals:
            cells.append(f"{BOLD}{label:<8}{RESET} {up['after'][key]:>4}")
        else:
            cells.append(f"{BOLD}{label:<8}{RESET} {GREEN}+{up['after'][key] - up['before'][key]:<3}{RESET}")
    rows = [f"{YELLOW}{BOLD}{('NEW STATS' if totals else 'LEVEL UP!')} · Lv. {up['level']}{RESET}"]
    for left, right in zip(cells[:3], cells[3:]):            # two columns, as in the games
        rows.append(f"  {left}     {right}")
    return rows


def replay(title, game, start, menu_hint, me=0):
    """Show a turn's messages one at a time, as the games do: each message types
    out letter by letter, the attacker lunges, the one hit flashes (and shakes
    when it's super effective), HP bars drain (or fill) smoothly, a fainted
    Pokemon sinks away, and your Pokemon's level-ups show their new stats.
    Any key speeds it up (the level-up box still waits for a key)."""
    import copy
    import device
    fast = [False]
    device.flush_input()            # a key pressed while choosing a move mustn't skip the turn

    def mine_first(v):
        return v if me == 0 else [v[1], v[0]]

    # Sides with nobody out right now: before they're sent out at the start, and
    # between a Pokemon being withdrawn and the next one being sent out
    hidden = {0, 1} if start == 0 else set()

    def draw(i, view, anim=None, typed=None, menu=None, keys=None):
        anim = dict(anim or {})
        for s in hidden:
            anim[s] = dict(anim.get(s, {}), hide=True, nopanel=True)
        screen(title, view, game.log[: i + 1], menu_hint if menu is None else menu, [], game.turn,
               keys or [("any", "Faster")], anim=anim, typed=typed)

    def switching(line):
        """("in" or "out", screen side) for a Pokemon being sent out or withdrawn, or None."""
        for s in (0, 1):
            t = game.sides[s].trainer
            if line.startswith(f"{t} withdrew "):
                return "out", (0 if s == me else 1)
            if line.startswith(f"{t} sent out "):
                return "in", (0 if s == me else 1)
        if line.startswith("Go, "):
            return "in", 0
        return None

    def wait(seconds):
        if seconds and not fast[0] and device.key_within(seconds) is not None:
            fast[0] = True

    def side_of(line):
        for s in (0, 1):
            if line.startswith(f"{game.sides[s].trainer}'s "):
                return 0 if s == me else 1          # screen side: 0 = you, 1 = them
        return None

    def level_up(line):
        """Your Pokemon's level-up for a "... grew to Lv. N!" message, if it's yours."""
        if " grew to Lv. " not in line:
            return None
        for f in game.sides[me].team:
            for up in f.level_ups:
                if line == f"{f.label} grew to Lv. {up['level']}!":
                    return up
        return None

    for i in range(start, len(game.log)):
        line = game.log[i]
        now = mine_first(game.views[i])
        was = mine_first(game.views[i - 1]) if i > 0 else now
        who = side_of(line)
        if not fast[0] and who is not None and line.endswith("fainted!"):
            # As in the games: a beat with its HP at zero, then it drops down out of view
            draw(i - 1 if i else i, was, {who: {"sink": 0}})
            wait(0.35)
            for sink in range(1, SPRITE_H + 1):
                draw(i - 1 if i else i, was, {who: {"sink": sink}})
                wait(0.04)
        swap = switching(line)
        if swap and swap[0] == "in":
            hidden.add(swap[1])                     # its spot stays empty until the ball opens
        # The message types out first, with the screen as it was before it happened.
        same = [s for s in (0, 1) if now[s]["name"] == was[s]["name"]]
        before = copy.deepcopy(now)
        for s in same:
            before[s]["hp"], before[s]["max_hp"] = was[s]["hp"], was[s]["max_hp"]
        text = yours([line], now[0]["trainer"])
        if not fast[0] and text:
            for n in range(0, len(text[0]), 2):             # about 65 letters a second
                draw(i, before, typed=n)
                wait(0.03)
        if swap:
            kind, side = swap
            if kind == "out":
                # As in the games: it glows red and shrinks back into its Poke Ball
                if not fast[0]:
                    for scale, tint in ((1, 196), (0.75, 196), (0.5, 196), (0.25, 196)):
                        draw(i, before, {side: {"scale": scale, "tint": tint}})
                        wait(0.08)
                hidden.add(side)
            else:
                # The Poke Ball, a white flash as it opens, and the Pokemon grows out of it
                hidden.discard(side)
                if not fast[0]:
                    draw(i, now, {side: {"ball": True, "nopanel": True}})
                    wait(0.35)
                    for scale, tint in ((0.25, 255), (0.5, 255), (0.75, None), (1, None)):
                        draw(i, now, {side: dict({"scale": scale, "nopanel": scale < 1},
                                                 **({"tint": tint} if tint else {}))})
                        wait(0.07)
        if not fast[0] and who is not None and " used " in line:
            draw(i, before)
            wait(0.3)                                       # the message, then the attack
            push = 3 if who == 0 else -3                    # toward the other Pokemon
            for dx in (push // 2, push, push // 2):
                draw(i, before, {who: {"dx": dx}})
                wait(0.08)
        hit = [s for s in same if now[s]["hp"] < was[s]["hp"]]
        if not fast[0] and hit:
            strong = i + 1 < len(game.log) and "super effective" in game.log[i + 1]
            for k in range(3 if strong else 2):
                draw(i, before, {s: {"hide": True} for s in hit})
                wait(0.07)
                draw(i, before, {s: {"dx": (1 if k % 2 else -1) if strong else 0} for s in hit})
                wait(0.07)
        # HP bars drain (or fill) instead of jumping, and your HP number counts with them.
        changed = [s for s in same if now[s]["hp"] != was[s]["hp"]]
        if not fast[0] and changed:
            # One frame for each eighth of a character the bar moves, at a steady speed
            # (a full bar empties in about a second), so it slides rather than jumps.
            moved = max(abs(now[s]["hp"] - was[s]["hp"]) / max(1, now[s]["max_hp"]) for s in changed)
            steps = max(2, min(60, round(moved * HP_BAR_CELLS * 8)))
            for k in range(1, steps):
                frame = copy.deepcopy(now)
                for s in changed:
                    frame[s]["hp"] = was[s]["hp"] + (now[s]["hp"] - was[s]["hp"]) * k / steps
                draw(i, frame)
                wait(0.018)
        draw(i, now)
        # Each message stays a moment; a longer beat before the other Pokemon makes its move
        nxt = game.log[i + 1] if i + 1 < len(game.log) else ""
        new_turn = " used " in nxt and side_of(nxt) != who
        wait(0.1 if fast[0] else 1.2 if new_turn else 0.8)
        up = level_up(line)
        if up:                                           # the games always stop for this
            for totals in (False, True):
                draw(i, now, menu=level_up_box(up, totals), keys=[("any", "Continue")])
                device.wait_for_key()


def choose_switch(game, s, forced):
    """Pick which of your Pokemon to send out. Returns its index, or None (cancelled)."""
    import device
    side = game.sides[s]
    options = side.can_switch_to()
    if not forced:
        prompt = "Switch to which Pokemon?"
    elif side.current.fainted:
        prompt = "Your Pokemon fainted - send out another."
    else:                                       # U-turn, Baton Pass...
        prompt = f"{side.current.short} is coming back - who goes in?"
    cursor = 0
    while True:
        lines = [f"{YELLOW}{BOLD}{'CHOOSE A POKEMON':^{WIDTH}}{RESET}",
                 f"{GREY}{prompt}{RESET}",
                 f"{GREY}{'─' * WIDTH}{RESET}"]
        for n, i in enumerate(options):
            f = side.team[i]
            tag = f" {YELLOW}{STATUS_TAG[f.status]}{RESET}" if f.status in STATUS_TAG else ""
            lines.append(team_row(f, f"{f.hp:>3}/{f.max_hp}{tag}", n == cursor))
        f = side.team[options[cursor]]
        info = [f"{BOLD}{f.short.upper()}{RESET}", f"Lv {f.level}  {'/'.join(t.title() for t in f.types)}", "",
                *(f"· {pretty(m)}" for m in f.moves[:4])] + [""] * (4 - len(f.moves[:4]))   # a steady size
        keys = [("↑↓", "Move"), ("⏎", "Send out")] + ([] if forced else [("b", "Back")])
        device.show(lines, width=WIDTH, info=info, keys=keys, slots=("Battle", "Switch"), status="Battle!",
                    title="Battle")
        key = device.readkey()
        if key == readchar.key.UP:
            cursor = (cursor - 1) % len(options)
        elif key == readchar.key.DOWN:
            cursor = (cursor + 1) % len(options)
        elif key in (readchar.key.ENTER, "\n", " "):
            return options[cursor]
        elif key in ("b", "\x1b") and not forced:
            return None
        elif key == "\x03":
            raise KeyboardInterrupt


def choose_item(game, s):
    """Pick an item from your bag and the Pokemon to use it on. Returns
    ("item", code) - the item is taken from your bag - or None."""
    import battle
    import bag
    import device
    side = game.sides[s]
    cursor, note = 0, ""
    while True:
        # Battle items only (stones and items to hold are used from the bag outside battles)
        have = [(i, n) for i, n in sorted(((i, n) for i, n in bag.load().items() if i in battle.ITEM_IDS),
                                          key=lambda kv: battle.ITEM_IDS.index(kv[0]))
                if i != "rare-candy"]
        lines = [f"{YELLOW}{BOLD}{'YOUR BAG':^{WIDTH}}{RESET}", f"{GREY}{'─' * WIDTH}{RESET}"]
        if not have:
            lines += ["", "Your bag is empty.", "", f"{GREY}Win battles to find items: Potions,{RESET}",
                      f"{GREY}Revives, X items and rarer things...{RESET}"]
        cursor = max(0, min(cursor, len(have) - 1))
        for n, (item, count) in enumerate(have):
            text = f"{battle.ITEM_NAMES[item]:<13} x{count:<3} {GREY}{dict((i[0], i[2]) for i in battle.ITEMS)[item][:WIDTH - 23]}{RESET}"
            lines.append(f"{INVERT}> {ANSI.sub('', text):<{WIDTH - 2}}{RESET}" if n == cursor else "  " + text)
        if note:
            lines += ["", note]
        device.show(lines, width=WIDTH, keys=[("↑↓", "Move"), ("⏎", "Use"), ("b", "Back")], slots=("Battle", "Bag"),
                    status="Battle!", title="Battle")
        key = device.readkey()
        note = ""
        if key == readchar.key.UP and have:
            cursor = (cursor - 1) % len(have)
        elif key == readchar.key.DOWN and have:
            cursor = (cursor + 1) % len(have)
        elif key in (readchar.key.ENTER, "\n", " ") and have:
            item = have[cursor][0]
            if item in battle.X_ITEMS:
                target = side.active
            else:
                target = choose_target(game, s, item)
                if target is None:
                    continue
            problem = battle.item_usable(item, side.team[target])
            if problem:
                note = f"{RED}{problem}{RESET}"
                continue
            if bag.take(item):
                return ("item", battle.item_code(item, target))
        elif key in ("b", "\x1b"):
            return None
        elif key == "\x03":
            raise KeyboardInterrupt


def choose_target(game, s, item):
    """Which of your Pokemon to use `item` on."""
    import battle
    import device
    side = game.sides[s]
    cursor = 0
    while True:
        lines = [f"{YELLOW}{BOLD}{'USE ' + battle.ITEM_NAMES[item].upper() + ' ON...':^{WIDTH}}{RESET}",
                 f"{GREY}{'─' * WIDTH}{RESET}"]
        for n, f in enumerate(side.team):
            state = f"{RED}fainted{RESET}" if f.fainted else f"{f.hp:>3}/{f.max_hp}"
            tag = f" {YELLOW}{STATUS_TAG[f.status]}{RESET}" if f.status in STATUS_TAG else ""
            lines.append(team_row(f, f"{state}{tag}", n == cursor))
        device.show(lines, width=WIDTH, keys=[("↑↓", "Move"), ("⏎", "Use"), ("b", "Back")],
                    slots=("Battle", "Bag"), status="Battle!", title="Battle")
        key = device.readkey()
        if key == readchar.key.UP:
            cursor = (cursor - 1) % len(side.team)
        elif key == readchar.key.DOWN:
            cursor = (cursor + 1) % len(side.team)
        elif key in (readchar.key.ENTER, "\n", " "):
            return cursor
        elif key in ("b", "\x1b"):
            return None


def confirm(question):
    import device
    device.show(["", f"{BOLD}{question}{RESET}", "", f"{GREY}y = yes, any other key = no{RESET}"],
                width=WIDTH, keys=[("y", "Yes"), ("n", "No")], slots=("Battle", ""), status="Battle!",
                title="Battle")
    return device.wait_for_key() in ("y", "Y")


def ordered(view, s):
    """A view with your side first (the screen always draws you at the bottom)."""
    return view if s == 0 else [view[1], view[0]]


def choose_action(game, s, title):
    """Your choice for this turn: ("move", i), ("switch", i) or ("forfeit", 0)."""
    side = game.sides[s]
    f = side.current
    forced = game.forced(s)
    if forced:
        return forced                           # finishing Fly / Solar Beam, or recharging
    valid = game.valid_choices(s)
    if valid == [("move", -1)] or (("move", -1) in valid and not any(k == "move" and i >= 0 for k, i in valid)):
        return ("move", -1)                     # no PP left: Struggle
    cursor, note = 0, ""
    while True:
        menu = move_rows(f, cursor, WIDTH) + [note or f"{GREY}  s Switch   i Bag   f Forfeit{RESET}"]
        keys = [("1-4", "Move"), ("↑↓", "Choose"), ("⏎", "Use"), ("s", "Switch"), ("i", "Bag"), ("f", "Forfeit")]
        screen(title, ordered(game.view(), s), game.log, menu, move_info(f, cursor), game.turn + 1, keys)
        import device
        key = device.readkey()
        if key is None:
            continue
        note = ""
        if key == readchar.key.UP:
            cursor = (cursor - 1) % len(f.moves)
        elif key == readchar.key.DOWN:
            cursor = (cursor + 1) % len(f.moves)
        elif key in ("1", "2", "3", "4") or key in (readchar.key.ENTER, "\n", " "):
            i = int(key) - 1 if key.isdigit() else cursor
            if i < len(f.moves):
                if ("move", i) in valid:
                    return ("move", i)
                problem = game.move_problem(s, i) or f"{pretty(f.moves[i])} can't be used right now!"
                note = f"{RED}  {problem}{RESET}"                  # your screen only
        elif key == "s":
            if game.trapped(s):                               # Fire Spin, Mean Look, Shadow Tag...
                note = f"{RED}{f.short} is trapped and can't be switched out!{RESET}"
            elif side.can_switch_to():
                i = choose_switch(game, s, forced=False)
                if i is not None:
                    return ("switch", i)
            else:
                note = f"{RED}There's no other Pokemon that can battle.{RESET}"
        elif key == "i":
            picked = choose_item(game, s)
            if picked:
                return picked
        elif key == "f":
            if confirm("Forfeit this battle? It counts as a loss."):
                return ("forfeit", 0)
        elif key == "\x03":
            raise KeyboardInterrupt


# -- after a battle ------------------------------------------------------------
DRAWS = {"practice": 1, "trainer": 1, "gym": 2, "elite": 3}       # items found for a win


def finish(game, s, kind, opponent, record_kind=None, gym=None):
    """Results, experience, items, new moves, the record, achievements and healing."""
    import battle_record
    import collection
    import device
    me, foe = game.sides[s], game.sides[1 - s]
    won = game.winner == s
    team = me.team
    lines = [f"{YELLOW}{BOLD}{('YOU WON!' if won else 'YOU LOST'):^{WIDTH}}{RESET}", "",
             (f"You beat {opponent}!" if won else f"{opponent} won this time."), ""]
    for f in team:
        gain = f"+{f.gained} Exp" if f.gained else ""
        lines.append(f"  {f.short[:12]:<12} Lv{f.level:<3} {GREY}{gain}{RESET}")
    # Save experience, EVs, friendship and held items (a berry it ate is gone), then offer new moves
    exp = {f.id: f.exp for f in team if f.gained and f.id}
    if exp:
        collection.set_exp(exp)
    save_growth(team, bonus=kind in ("gym", "elite"))
    flawless = won and not any(f.fainted for f in team)
    avg = lambda side: sum(f.level for f in side.team) / len(side.team)
    underdog = won and avg(foe) - avg(me) >= 10
    alive = [f for f in team if not f.fainted]
    clutch = won and len(alive) == 1 and len(team) > 1 and alive[0].hp < alive[0].max_hp / 10
    xp = battle_record.save(record_kind or kind, opponent, len(team), won, flawless, underdog, clutch,
                            game.forfeit == s, gym=gym, their_size=len(foe.team))
    battle_record.done()                          # it ended properly: leaving now doesn't count as a loss
    if won:
        import bag
        import battle
        import items
        found = bag.draw(DRAWS.get(kind, 1))
        lines += ["", f"{YELLOW}You found: {', '.join(battle.item_name(i) for i in found)}!{RESET}"]
        rare = [i for i in found if items.kind(i) == "stone"]
        if rare:                            # about 1 item in 200: worth a fanfare
            lines += [f"{YELLOW}{BOLD}✦ A rare find! {' and '.join(battle.item_name(i) for i in rare)} - "
                      f"it's in your bag.{RESET}"]
    lines += ["", f"{GREEN}+{xp} trainer XP{RESET}" if xp else
              f"{GREY}No trainer XP for forfeiting.{RESET}" if game.forfeit == s else
              f"{GREY}No trainer XP (daily battle limit reached).{RESET}"]
    info = record_panel(battle_record.record())
    new = new_achievements()
    if new:
        lines += ["", f"{YELLOW}Achievement unlocked: {', '.join(new)}!{RESET}"]
    device.show(lines, width=WIDTH, info=info, keys=[("any", "Continue")], slots=("Battle", "Won" if won else "Lost"),
                lights=(True, False, won), status="Battle over", title="Battle")
    device.wait_for_key()
    for f in team:
        if f.to_learn:
            learn_new_moves(f)
    import evolution                        # after the battle, as in the games
    evolution.after_level_ups(team, weather=game.weather)
    try:
        import settings
        if settings.animations_on():
            import heal_anim
            heal_anim.play([{"name": f.name, "nickname": f.nickname, "level": f.level, "max_hp": f.max_hp}
                            for f in team])
    except Exception:
        pass                              # an animation problem must never hide the result


def save_growth(team, bonus=False):
    """After a battle: each Pokemon's new EVs and friendship (bonus: a Gym Leader
    or Elite Four battle, +3/+2/+1 friendship as in the games), the berry or
    other item it used up, and a move it learned for good with Sketch."""
    import collection
    growth = {}
    for f in team:
        if not f.id:
            continue
        friendship = f.friendship
        if bonus:
            friendship = min(255, friendship + (3 if friendship < 100 else 2 if friendship < 200 else 1))
        change = {}
        if f.evs_gained:
            change["evs"] = dict(f.evs)
        if friendship != f.start_friendship:
            change["friendship"] = friendship
        if change:
            growth[f.id] = change
        if f.lost_item:
            collection.set_held(f.id, None)
        if f.sketched:
            collection.set_moves(f.id, f.kept_moves())
    if growth:
        collection.set_growth(growth)


def new_achievements():
    try:
        import achievements
        before = {a["name"] for a in achievements.load_trainer().get("hall_of_fame", [])}
        achievements.check_pokedex_achievements()
        return [a["name"] for a in achievements.load_trainer().get("hall_of_fame", []) if a["name"] not in before]
    except Exception:
        return []


# -- practice battles ------------------------------------------------------------
PRACTICE_NAMES = ["Red", "Blue", "Leaf", "Gary", "Joey", "Bill"]        # trainers from Kanto


def choose_size(interrupt=None):
    """3 or 6 Pokemon each (None: back). `interrupt`: checked while you choose -
    when it returns True (another trainer's battle invite has arrived) the
    screen gives way at once and this returns None."""
    import device

    def draw():
        device.show([f"{YELLOW}{BOLD}{'BATTLE':^{WIDTH}}{RESET}", "", "How many Pokemon each?", "",
                     f"  {BOLD}3{RESET}  A quick battle (3 against 3)",
                     f"  {BOLD}6{RESET}  A full battle (6 against 6)"],
                    width=WIDTH, keys=[("3", "Three"), ("6", "Six"), ("b", "Back")], slots=("Battle", ""),
                    status="Battle", title="Battle")
    draw()
    while True:
        key = device.readkey(timeout=0.2 if interrupt else None)
        if key == device.TICK:
            if interrupt():
                return None
            continue
        if key is None:
            draw()                          # the window was resized
            continue
        if key in ("3", "6"):
            return int(key)
        if key in ("b", "q", "\x1b"):
            return None


def computer_team(size, levels, kind=None):
    """A computer team based on your strongest Pokemon: each of its Pokemon is
    from 2 levels below your highest-level team member up to the same level."""
    import random
    import battle
    import collection
    import trade_store
    names = list(trade_store.dex_order())          # every Pokemon, in National Dex order
    top = max(levels)
    if kind:                                      # a themed team: only Pokemon of that type
        typed = []
        for n in names:
            try:
                if kind in battle.species(n)["types"]:
                    typed.append(n)
            except (OSError, ValueError, KeyError):
                pass
        names = typed or names
    team = []
    tries = 0
    while len(team) < size and tries < 2000:
        tries += 1
        name = random.choice(names)
        level = max(1, min(100, top + random.randint(-2, 0)))
        try:
            rate = battle.growth_rate(name)
            if not battle.moveset(name, level):
                continue
            battle.species(name)
        except (OSError, ValueError, KeyError):
            continue
        # An ordinary trainer's Pokemon: 0 IVs, like most trainers' in FireRed and LeafGreen
        team.append({"name": name, "nature": random.choice(collection.NATURES),
                     "exp": battle.exp_for_level(level, rate), "id": "",
                     "ivs": {s: 0 for s in battle.STAT_NAMES}})
    return team


HEAL_ORDER = ["full-restore", "max-potion", "hyper-potion", "super-potion", "potion"]


def computer_choice(game, items):
    """The computer's choice. A Gym Leader or Elite Four member uses the items
    they carry (a list, used up as they go) as in the games: their best
    healing item when their Pokemon is in danger (1/4 HP or less), a Full Heal
    (or Full Restore) for a status condition."""
    import battle
    side = game.sides[1]
    f = side.current
    if items and not game.needs_switch(1) and game.forced(1) is None and not f.fainted:
        wanted = []
        if f.hp <= f.max_hp // 4:
            wanted = [i for i in HEAL_ORDER if i in items]
        elif f.status in ("sleep", "freeze", "paralysis", "burn", "toxic", "poison"):
            wanted = [i for i in ("full-heal", "full-restore") if i in items]
        for item in wanted[:1]:
            choice = ("item", battle.item_code(item, side.active))
            try:
                game.check(1, choice)              # raises if it wouldn't do anything
            except battle.BattleError:
                continue
            items.remove(item)
            return choice
    return battle.ai_choice(game, 1)


def fight_computer(title, opponent, intro, their_team, size, kind, record_kind=None, gym=None, team=None, items=()):
    """A battle against a computer-controlled trainer. Returns True if you won.
    items: what the computer carries to use in the battle (Hyper Potions...)."""
    import random
    import battle
    team = team or pick_team(size, title=f"YOUR TEAM vs {opponent.upper()}")
    if not team:
        return None
    me = trainer_name()
    game = battle.Battle(me, team, opponent, their_team, seed=random.getrandbits(64),
                         trainer_battle=kind != "practice", gains=(0,))
    for line in intro:
        game.say(line)
    game.say(f"{opponent} sent out {game.sides[1].current.short} (Lv. {game.sides[1].current.level})!")
    game.say(f"Go, {game.sides[0].current.short}!")
    game.start()                                 # abilities as they come out (Intimidate, Drizzle...)
    import battle_record
    battle_record.begin(record_kind or kind, opponent, len(team), gym, len(their_team))
    try:
        replay(title, game, 0, [])
        carried = list(items)
        while game.winner is None:
            if game.needs_switch(0) or game.needs_switch(1):
                start = len(game.log)
                swaps = {}
                if game.needs_switch(0):
                    swaps[0] = choose_switch(game, 0, forced=True)
                if game.needs_switch(1):
                    swaps[1] = battle.ai_choice(game, 1)[1]
                game.replace_fainted(swaps)
                replay(title, game, start, [])
                continue
            choice = choose_action(game, 0, title)
            start = len(game.log)
            if choice[0] == "forfeit":
                game.give_up(0)
            else:
                game.play_turn(choice, computer_choice(game, carried))
            replay(title, game, start, [])
            learn_during_battle(game, 0)
    except (KeyboardInterrupt, SystemExit):
        # Leaving mid-battle (Ctrl+C, closing the window) counts as a loss. If the
        # battle had already been decided, its real result is kept.
        if game.winner is None:
            battle_record.left_battle()
        else:
            battle_record.save(record_kind or kind, opponent, len(team), game.winner == 0, gym=gym,
                               their_size=len(their_team))
            battle_record.done()
            if kind == "elite" and gym is not None:
                __import__("gyms").elite_result(gym, game.winner == 0)
        raise
    finish(game, 0, kind, opponent, record_kind=record_kind, gym=gym)
    global LAST_TEAM
    LAST_TEAM = game.sides[0].team               # for the Hall of Fame
    return game.winner == 0


LAST_TEAM = []


def theme_info(kind):
    """The green display for a practice team: what a team of this type is good
    against, and which types are good to bring against it (from the type chart)."""
    import battle
    import textwrap
    soft = "\033[38;5;65m"
    if kind is None:
        return [f"{BOLD}RANDOM TEAM{RESET}", "", "Pokemon of any type,", "about as strong as", "your best one.", "",
                f"{soft}Anything could turn up!{RESET}"]
    names = lambda ts: textwrap.wrap(", ".join(t.title() for t in ts) or "nothing", 28)
    strong = [d for d, m in battle.CHART.get(kind, {}).items() if m > 1]
    bring = [a for a in battle.TYPES if battle.CHART.get(a, {}).get(kind, 1) > 1]
    return ([f"{BOLD}{kind.upper()} TEAM{RESET}", f"{soft}Every Pokemon is {kind.title()} type{RESET}", "",
             f"{BOLD}THEIR MOVES HIT HARD{RESET}"] + names(strong) + ["", f"{BOLD}GOOD TO BRING{RESET}"] + names(bring))


def choose_theme():
    """A random team, or one of a single type. Returns None (random), a type, or False (back).
    Random is at the top; under it the 18 types, three to a row, as type badges."""
    import battle
    import device
    types = list(battle.TYPES)
    cursor = 0                                         # 0: random; 1..18: types[cursor - 1]
    cols = 3
    while True:
        mark = lambda on: (f"{YELLOW}{BOLD}▶{RESET}", f"{YELLOW}{BOLD}◀{RESET}") if on else (" ", " ")
        l, r = mark(cursor == 0)
        random_row = f"{INVERT} ? RANDOM TEAM {RESET}" if cursor == 0 else f"{BOLD} ? RANDOM TEAM {RESET}"
        lines = [f"{YELLOW}{BOLD}{'WHO DO YOU WANT TO BATTLE?':^{WIDTH}}{RESET}", f"{GREY}{'─' * WIDTH}{RESET}", "",
                 f" {l} {random_row} {r}  {GREY}any type{RESET}", "",
                 f"{GREY}  A TEAM OF ONE TYPE{RESET}", ""]
        for row in range(0, len(types), cols):
            cells = []
            for n in range(row, min(row + cols, len(types))):
                left, right = mark(cursor == n + 1)
                badge = type_badges.badge(types[n], 8)          # every badge the same width
                cells.append(f"{left}{badge}{right}")
            lines += ["  " + "  ".join(cells), ""]          # a gap between rows: easy to read
        lines += [device.FOOTER, f"{GREY}A themed team uses Pokemon of one type only.{RESET}"]
        device.show(lines, width=WIDTH, info=theme_info(None if cursor == 0 else types[cursor - 1]),
                    keys=[("↑↓←→", "Move"), ("⏎", "Choose"), ("b", "Back")],
                    slots=("Battle", "Practice"), status="Battle", title="Battle")
        key = device.readkey()
        if key == readchar.key.RIGHT:
            cursor = (cursor + 1) % (len(types) + 1)
        elif key == readchar.key.LEFT:
            cursor = (cursor - 1) % (len(types) + 1)
        elif key == readchar.key.DOWN:
            cursor = 1 if cursor == 0 else min(len(types), cursor + cols)
        elif key == readchar.key.UP:
            cursor = 0 if cursor <= cols else cursor - cols
        elif key in (readchar.key.ENTER, "\n", " "):
            return None if cursor == 0 else types[cursor - 1]
        elif key in ("b", "q", "\x1b"):
            return False


def practice():
    """A practice battle against the computer: a random team, or a themed one."""
    import random
    import battle
    import device
    reason = battle.available()
    if reason:
        device.show([f"{RED}{reason}{RESET}"], width=WIDTH, keys=[("any", "Back")], title="Battle", middle=True)
        device.wait_for_key()
        return
    theme = choose_theme()
    if theme is False:
        return
    size = choose_size()
    if not size:
        return
    opponent = random.choice(PRACTICE_NAMES)
    team = pick_team(size, title=f"YOUR TEAM vs {opponent.upper()}")
    if not team:
        return
    levels = [battle.level_for_exp(int(r.get("exp") or 0), battle.growth_rate(r["name"])) for r in team]
    title = f"PRACTICE vs {opponent.upper()}" + (f" ({theme.upper()})" if theme else "")
    fight_computer(title, opponent, [f"{opponent} wants to battle!"], computer_team(size, levels, theme),
                   size, "practice", team=team)


def gyms_page():
    """The 8 gyms and the Elite Four, unlocked one at a time."""
    import badge_art
    import device
    import gyms
    cursor = None
    while True:
        done = gyms.beaten()
        cleared = done >= len(gyms.LEADERS)           # Champion: the Elite Four wait for a new run
        cursor = min(done, len(gyms.LEADERS) - 1) if cursor is None else cursor
        lines = [f"{YELLOW}{BOLD}{'GYMS & ELITE FOUR':^{WIDTH}}{RESET}", f"{GREY}{'─' * WIDTH}{RESET}", "",
                 f"  {GREY}KANTO GYMS{RESET}"]
        for i, (title, leader, kind, badge, (low, high), size) in enumerate(gyms.LEADERS):
            if i == gyms.GYM_COUNT:
                lines += ["", f"  {GREY}ELITE FOUR{RESET}"]
            # Beaten (with its badge's colour), the one to challenge next, or locked.
            # Their levels aren't shown: you find out when they send their Pokemon out.
            if i < done:
                won = f"\033[38;5;{badge_art.CASE_COLOURS[i]}m●{RESET}" if i < gyms.GYM_COUNT else " "
                status = f"{GREEN}✓{RESET}{won}"
            elif i == done:
                status = f"{YELLOW}●{RESET} "
            else:
                status = f"{GREY}·{RESET} "
            sel = i == cursor
            locked = i > done
            arrow = f"{YELLOW}{BOLD}▶{RESET}" if sel else " "
            name_style = f"{YELLOW}{BOLD}" if sel else GREY if locked else BOLD
            where = title.replace("Elite Four ", "E4 ")
            lines.append(f" {arrow} {status} {name_style}{leader:<10}{RESET} {GREY}{where:<6}{RESET} "
                         f"{type_badges.badge(kind, 3)} {GREY}{'●' * size} {size} Pokemon{RESET}")
        got = gyms.badges()

        def panel_for(i):
            title, leader, kind, badge, _levels, size = gyms.LEADERS[i]
            info = [f"{BOLD}{title.upper()}{RESET}", f"{leader}, {kind.title()} type",
                    f"{size} Pokemon (you bring {gyms.your_team_size(i)})", ""]
            if badge:
                info += [f"Badge: {badge}", ""]
            else:
                run = gyms.titles() + 1 if cleared else gyms.elite_run()      # this run, or the next one
                heals = max(0, min(3, run - 2))
                info += ["Beat all four in a row", "to become Champion.", "A loss: back to Lorelei.",
                         ("Next: run " if cleared else "Run ") + str(run) + (" · rematch teams" if run >= 2 else "")]
                info += [f"They carry {heals} Full Restore{'s' if heals != 1 else ''}"] if heals else [""]
                info += [""]
            info += [badge_art.case_row(len(got))]                # the badge case: one dot per badge, in colour
            if i > done:
                info += ["", f"{GREY}Locked: beat {gyms.LEADERS[i - 1][1]} first.{RESET}"]
            elif cleared and gyms.is_elite(i):
                info += ["", f"{YELLOW}Champion ×{gyms.titles()}!{RESET}", "Press r for a rematch."]
            return info

        # Every entry's panel is as tall as the tallest one, so the page keeps its size as you scroll.
        info = panel_for(cursor)
        info += [""] * (max(len(panel_for(i)) for i in range(len(gyms.LEADERS))) - len(info))
        device.show(lines, width=WIDTH, info=info,
                    keys=[("↑↓", "Move"), ("⏎", "Challenge"), ("h", "Champions"), ("r", "Rematch"),
                          ("b", "Back")],
                    slots=("Gyms", f"{len(got)}/8 badges"), lights=(True, False, cursor <= done),
                    status="Gyms", title="Battle")
        key = device.readkey()
        if key == readchar.key.UP:
            cursor = max(0, cursor - 1)
        elif key == readchar.key.DOWN:
            cursor = min(len(gyms.LEADERS) - 1, cursor + 1)
        elif key in (readchar.key.ENTER, "\n", " "):
            if cursor > done:
                continue
            if gyms.is_elite(cursor) and (cleared or cursor != done):
                continue                             # the Elite Four: in order, one run at a time
            challenge(cursor)
        elif key == "r" and cleared:
            if confirm(f"Challenge the Elite Four again (run {gyms.titles() + 1}, harder)? "
                       f"You start from {gyms.LEADERS[gyms.GYM_COUNT][1]}."):
                gyms.challenge_again()
                cursor = gyms.GYM_COUNT
        elif key == "h":
            import hall_of_fame
            hall_of_fame.page()
        elif key in ("b", "q", "\x1b"):
            return
        elif key == "\x03":
            raise KeyboardInterrupt


def badge_ceremony(index, leader, badge):
    """Winning a gym badge: the badge pops in and shines, "You received the
    Cascade Badge from Misty!", and it drops into your badge case. Any key
    skips to the end; with animations off it shows the end straight away."""
    import badge_art
    import device
    import gyms
    nxt = gyms.beaten()
    next_line = ""
    if nxt < len(gyms.LEADERS) and nxt == index + 1:
        n = gyms.LEADERS[nxt]
        text = f"{GREY}Next:{RESET} {n[0]} · {n[1]}  {type_badges.badge(n[2])}"
        next_line = " " * max(0, (WIDTH - len(ANSI.sub("", text))) // 2) + text
    try:
        import settings
        animate = settings.animations_on()
    except Exception:
        animate = True

    def show(lines, done):
        device.show(lines, width=WIDTH, keys=[("any", "Continue" if done else "Skip")], slots=("Gyms", "Victory!"),
                    lights=(True, True, True), status="Victory!", title="Battle", middle=True)

    badge_art.ceremony(index, leader, badge, next_line, WIDTH, show,
                       lambda seconds: device.key_within(seconds) is not None, animate)
    device.wait_for_key()


def challenge(index):
    import device
    import gyms
    title, leader, kind, badge, levels, size = gyms.LEADERS[index]
    elite = gyms.is_elite(index)
    run = gyms.elite_run() if elite else 1
    if elite:
        intro = [f"{leader} of the Elite Four is ready!" + (f" (Run {run})" if run > 1 else "")]
    else:
        intro = [f"Gym Leader {leader} wants to battle!"]
    won = fight_computer(f"{title.upper()} · {leader.upper()}", leader, intro, gyms.team(index),
                         gyms.your_team_size(index), "elite" if elite else "gym", gym=index,
                         items=gyms.trainer_items(index))
    if won is None:
        return                                  # backed out before the battle
    champion = gyms.elite_result(index, won) if elite else False
    if not won:
        if elite:
            msg = [f"{RED}{BOLD}{leader} was too strong...{RESET}", "",
                   "Your Elite Four challenge starts again from",
                   f"{gyms.LEADERS[gyms.GYM_COUNT][1]}: you have to beat all four in a row.", "",
                   f"{GREY}Level up your team in other battles{RESET}", f"{GREY}(trainers nearby, practice, gyms){RESET}",
                   f"{GREY}and try again!{RESET}"]
            device.show(msg, width=WIDTH, keys=[("any", "Continue")], slots=("Elite Four", "Lost"),
                        lights=(True, False, False), status="Elite Four", title="Battle", middle=True)
            device.wait_for_key()
        return
    if badge:
        badge_ceremony(index, leader, badge)
        return
    if champion:
        msg = [f"{GREEN}{BOLD}You beat the Elite Four!{RESET}", "",
               f"You're the Champion{'' if gyms.titles() == 1 else ' again'}!" +
               (f"  {YELLOW}(×{gyms.titles()}){RESET}" if gyms.titles() > 1 else "")]
    else:
        msg = [f"{GREEN}{BOLD}You beat {leader}!{RESET}"]
    nxt = gyms.beaten()
    if not champion and nxt < len(gyms.LEADERS) and nxt == index + 1:
        n = gyms.LEADERS[nxt]
        msg += ["", f"{n[0]} ({n[1]}, {n[2].title()} type) is now open."]
    device.show(msg, width=WIDTH, keys=[("any", "Continue")], slots=("Gyms", "Victory!"),
                lights=(True, True, True), status="Victory!", title="Battle", middle=True)
    device.wait_for_key()
    if champion and LAST_TEAM:                    # the Champion: ribbons, then the Hall of Fame
        import collection
        import hall_of_fame
        collection.add_ribbon([f.id for f in LAST_TEAM], "champion", gyms.titles(), trainer_name())
        hall_of_fame.induct(LAST_TEAM, trainer_name(), ribbons=True)


def bag_page():
    """Your bag outside battles: battle items, Rare Candy, evolution stones and
    items to hold. Choose one with ↑↓ and press ⏎ to use or give it."""
    import battle
    import bag
    import collection
    import device
    import items as finds
    note, cursor, flash = "", 0, False
    keys = [("↑↓", "Move"), ("⏎", "Use / give"), ("b", "Back"), ("r", "Duplicates")]
    while True:
        held = bag.load()
        # Grouped like the games' bag pockets; a group you have nothing in isn't shown
        groups = [("BATTLE ITEMS", [i for i in battle.ITEM_IDS if i in held and i != "rare-candy"]),
                  ("TRAINING", ["rare-candy"] if "rare-candy" in held else []),
                  ("EVOLUTION STONES", [i for i in finds.FINDS if i in held and finds.kind(i) == "stone"]),
                  ("HELD ITEMS", [i for i in finds.FINDS if i in held and finds.kind(i) == "held"])]
        order = [i for _, its in groups for i in its]
        cursor = max(0, min(cursor, len(order) - 1))
        rule = f"{GREY}{'─' * WIDTH}{RESET}"
        lines = [f"{YELLOW}{BOLD}{'YOUR BAG':^{WIDTH}}{RESET}",
                 f"   {BOLD}Candy{RESET} ×{bag.candy()}  {GREY}from releasing duplicates (r){RESET}", rule]
        desc = {i[0]: i[2] for i in battle.ITEMS}
        if not order:
            lines += ["", "   Your bag is empty.", "", f"   {GREY}Every battle you win, you find an item.{RESET}"]
        # Every row: group headings and items, as the battle menu shows its choices
        shown = []
        for title, its in groups:
            if its:
                shown += [("", None), (f"  {GREY}{title}{RESET}", None)]
            for item in its:
                name = battle.ITEM_NAMES.get(item) or finds.name(item)
                count = f"{GREY}×{held[item]}{RESET}"
                if order.index(item) == cursor:
                    row = f" {YELLOW}{BOLD}▶{RESET} {YELLOW}{BOLD}{name[:32]:<34}{RESET}{count}"
                else:
                    row = f"   {name[:32]:<34}{count}"
                shown.append((row, item))
        # Room above the item's box at the bottom: a long bag scrolls to keep the chosen one in view
        room = max(4, device.page_rows([], keys) - len(lines) - 7)
        at = next((n for n, (_, it) in enumerate(shown) if it == (order[cursor] if order else None)), 0)
        first = max(0, min(at - room // 2, len(shown) - room))
        lines += [row for row, _ in shown[first:first + room]]
        if len(shown) > room:
            lines.append(f"{GREY}{f'{cursor + 1} of {len(order)}  ↑↓ for more':>{WIDTH}}{RESET}")
        if order:
            # The chosen item, as the games' bag shows it: its name, what it does, how to use it
            item = order[cursor]
            name = battle.ITEM_NAMES.get(item) or finds.name(item)
            about = textwrap.wrap(desc.get(item) or finds.FINDS[item][2], WIDTH)[:2]
            if item in battle.ITEM_IDS and item != "rare-candy":
                how = "Used in battle: press i on your turn."
            elif item == "rare-candy" or finds.kind(item) == "stone":
                how = "⏎ Use it on one of your Pokemon."
            else:
                how = "⏎ Give it to one of your Pokemon to hold."
            # The hint, or what just happened, always in the same two rows: the page never changes size.
            # The chosen item's box sits at the bottom of the screen, like the games' bag.
            said = device.wrap_lines([note], WIDTH)[:2] if note else \
                [f"{YELLOW if flash else GREY}{how}{RESET}"]
            lines += [device.FOOTER, rule, f"{BOLD}{name.upper()}{RESET}", *about, *[""] * (2 - len(about)),
                      *said, *[""] * (2 - len(said))]
        elif note:
            lines += ["", note]
        flash = False
        info = [f"{BOLD}YOUR BAG{RESET}", "", f"Candy  {bag.candy()}", ""]
        info += [f"{title.title():<18}{sum(held[i] for i in its):>3}" for title, its in groups]
        device.show(lines, width=WIDTH, info=info, keys=keys, slots=("Battle", "Bag"), status="Bag", title="Battle")
        key = device.readkey()
        note = ""
        if key == readchar.key.UP:
            cursor = max(0, cursor - 1)
        elif key == readchar.key.DOWN:
            cursor = min(max(0, len(order) - 1), cursor + 1)
        elif key in (readchar.key.ENTER, "\n", " ") and order:
            if order[cursor] in battle.ITEM_IDS and order[cursor] != "rare-candy":
                flash = True                  # a battle item: point at how to use it
            else:
                note = use_from_bag(order[cursor])
        elif key == "r":
            note = release_duplicates()
        elif key in ("b", "q", "\x1b"):
            return
        elif key == "\x03":
            raise KeyboardInterrupt


def use_from_bag(item):
    """Use `item` outside a battle. Returns a note for the bag page."""
    import battle
    import bag
    import collection
    import device
    import evolution
    import items as finds
    if item == "rare-candy":
        picked = pick_team(1, title="USE A RARE CANDY ON...")
        if not picked:
            return ""
        f = battle.Fighter(picked[0])
        if f.level >= battle.MAX_LEVEL:
            return f"{RED}{f.short} is already Level 100.{RESET}"
        if not bag.take("rare-candy"):
            return ""
        f.gain_exp(battle.exp_for_level(f.level + 1, f.rate) - f.exp, lambda _t: None)
        collection.set_exp({f.id: f.exp})
        collection.set_growth({f.id: {"friendship": f.friendship}})
        device.show([f"{GREEN}{BOLD}{f.short} grew to Lv. {f.level}!{RESET}"], width=WIDTH,
                    keys=[("any", "Continue")], slots=("Battle", "Bag"), status="Bag", title="Battle", middle=True)
        device.wait_for_key()
        if f.to_learn:
            learn_new_moves(f)
        evolution.after_level_ups([f])
        return ""
    if item in battle.ITEM_IDS:
        return f"{GREY}{battle.ITEM_NAMES[item]} is used in battle: press i on your turn.{RESET}"
    if finds.kind(item) == "stone":
        picked = pick_team(1, title=f"USE THE {finds.name(item).upper()} ON...")
        if not picked:
            return ""
        rec = collection.get(picked[0]["id"]) or picked[0]
        into = evolution.item_target(rec, item)
        if not into:
            return f"{GREY}It won't have any effect.{RESET}"       # the games' words
        if not bag.take(item):
            return ""
        if not evolution.run(rec, into, can_stop=False):            # stones can't be stopped
            bag.add(item)                                           # it couldn't be saved: keep the stone
        return ""
    # An item to hold
    picked = pick_team(1, title=f"GIVE THE {finds.name(item).upper()} TO...")
    if not picked:
        return ""
    rec = collection.get(picked[0]["id"]) or picked[0]
    if not bag.take(item):
        return ""
    if rec.get("held"):
        bag.add(rec["held"])                                        # what it held goes back in the bag
    collection.set_held(rec["id"], item)
    name = rec.get("nickname") or pretty(rec["name"])
    return f"{GREEN}{name} is now holding the {finds.name(item)}.{RESET}"


def release_duplicates():
    """Release every extra at once (favourites, shinies and the highest level of
    each kind are kept). Returns a note for the bag page."""
    import collection
    import device
    import release
    import trade_store
    try:
        counts = trade_store._parse(trade_store._read_pokedex())
    except trade_store.TradeError as e:
        return f"{RED}{e}{RESET}"
    going = release.extras(collection.reconcile(), counts)
    if not going:
        return f"{GREY}No duplicates to release (favourites, shinies and your best of each are kept).{RESET}"
    kinds = {}
    for r in going:
        kinds[r["name"]] = kinds.get(r["name"], 0) + 1
    top = sorted(kinds.items(), key=lambda kv: -kv[1])[:8]
    xp = len(going) * release.XP[False]
    lines = [f"{YELLOW}{BOLD}{'RELEASE DUPLICATES':^{WIDTH}}{RESET}", "",
             f"Release {BOLD}{len(going)}{RESET} duplicate Pokemon?", "",
             *(f"  {pretty(n):<14} x{c}" for n, c in top),
             *([f"  {GREY}...and {len(kinds) - len(top)} more kinds{RESET}"] if len(kinds) > len(top) else []), "",
             f"{GREY}Kept: favourites, shinies, and your highest level of each.{RESET}",
             f"You'll get {GREEN}+{xp} XP{RESET} and {GREEN}{len(going)} candy{RESET}.", "",
             f"{GREY}y = release them   any other key = keep them{RESET}"]
    device.show(lines, width=WIDTH, keys=[("y", "Release"), ("n", "Keep")], slots=("Bag", "Release"), title="Release")
    if device.wait_for_key() not in ("y", "Y"):
        return ""
    try:
        gone, xp, candy = release.release([r["id"] for r in going])
    except release.ReleaseError as e:
        return f"{RED}{e}{RESET}"
    return f"{GREEN}✓ Released {len(gone)} duplicates: +{xp} XP and {candy} candy.{RESET}"


def trainer_name():
    try:
        import achievements
        return achievements.load_trainer().get("name") or "You"
    except Exception:
        return "You"


# -- the battle menu (press b in the Pokedex) -----------------------------------
def keycap(k):
    """A key as one of the device's blue buttons: " 1 "."""
    return f"\033[1;48;5;25;38;5;231m {k} {RESET}"


def battle_menu():
    """The battle menu: four choices, each with a blue key cap, a title and a
    line about it (your badges, what's in your bag). ↑↓ and ⏎, or the numbers."""
    import device
    import bag
    import badge_art
    import battle_record
    import gyms
    cursor = 0
    while True:
        r = battle_record.record()
        won = len(gyms.badges())
        dots = " ".join(f"\033[38;5;{c}m●{RESET}" if i < won else f"{GREY}○{RESET}"
                        for i, c in enumerate(badge_art.CASE_COLOURS))
        progress = f"{YELLOW}★ Champion{RESET}" if gyms.titles() else f"{GREY}{won}/8 badges{RESET}"
        items = sum(bag.load().values())
        options = [
            ("1", "Battle a trainer nearby", f"{GREY}Someone on your network{RESET}",
             lambda: __import__("battle_net").open_battle_page()),
            ("2", "Practice against the computer", f"{GREY}A random or one-type team{RESET}", practice),
            ("3", "Gyms & Elite Four", f"{dots}  {progress}", gyms_page),
            ("4", "Your bag", f"{GREY}{items} item{'s' if items != 1 else ''} · {bag.candy()} candy{RESET}", bag_page),
        ]
        lines = [f"{YELLOW}{BOLD}{'BATTLE':^{WIDTH}}{RESET}", f"{GREY}{'─' * WIDTH}{RESET}", ""]
        for n, (k, title, about, _) in enumerate(options):
            if n == cursor:
                lines.append(f" {YELLOW}{BOLD}▶{RESET} {keycap(k)} {YELLOW}{BOLD}{title}{RESET}")
            else:
                lines.append(f"   {keycap(k)} {BOLD}{title}{RESET}")
            lines += [f"       {about}", ""]
        lines += [device.FOOTER, f"{GREY}Your Pokemon gain experience in every battle.{RESET}"]
        device.show(lines, width=WIDTH, info=record_panel(r),
                    keys=[("↑↓", "Move"), ("⏎", "Choose"), ("1-4", "Go"), ("b", "Back")],
                    slots=("Battle", f"{r['wins']}-{r['losses']}"), status="Battle", title="Battle")
        key = device.readkey()
        if key == readchar.key.UP:
            cursor = (cursor - 1) % len(options)
        elif key == readchar.key.DOWN:
            cursor = (cursor + 1) % len(options)
        elif key in ("1", "2", "3", "4") or key in (readchar.key.ENTER, "\n", " "):
            cursor = int(key) - 1 if key in ("1", "2", "3", "4") else cursor
            options[cursor][3]()
        elif key in ("b", "q", "\x1b"):
            return
        elif key == "\x03":
            raise KeyboardInterrupt
