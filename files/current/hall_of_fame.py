"""The Hall of Fame: when you beat the Champion, the team that did it is
inducted, as in the Pokemon games. Each Pokemon is shown in turn with its
name and level, then "Welcome to the HALL OF FAME!". Every induction is kept,
and the gyms page (h) shows them again.
"""
import json
import os
from datetime import date
from pathlib import Path

RESET = "\033[0m"
RIBBON = "\033[1;48;5;220;38;5;16m ★ CHAMPION RIBBON ★ \033[0m"      # gold, as in the games
BOLD = "\033[1m"
GREY = "\033[38;5;245m"
YELLOW = "\033[33m"
GREEN = "\033[38;5;77m"
WIDTH = 46
FILE = Path.home() / ".local/share/poketerm/hall_of_fame.json"
MAX_ENTRIES = 100


def pretty(name):
    return name.replace("-", " ").title()


def entries():
    """Every induction, oldest first: [{date, trainer, team: [{name, nickname, level, shiny}]}]."""
    try:
        data = json.loads(FILE.read_text())
        return [e for e in data if isinstance(e, dict) and isinstance(e.get("team"), list)]
    except (OSError, ValueError, TypeError):
        return []


def induct(team, trainer, ribbons=False):
    """Add this team (battle Fighters) to the Hall of Fame and play the ceremony.
    ribbons: each of them has just been given the Champion Ribbon."""
    entry = {"date": date.today().isoformat(), "trainer": trainer, "ribbons": bool(ribbons),
             "team": [{"name": f.name, "nickname": f.nickname, "level": f.level, "shiny": f.shiny} for f in team]}
    saved = (entries() + [entry])[-MAX_ENTRIES:]
    try:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_name(FILE.name + ".tmp")
        tmp.write_text(json.dumps(saved, indent=1))
        os.replace(tmp, FILE)
    except OSError:
        pass                                  # the ceremony still plays
    play(entry, len(saved))


def _member_lines(entry, i, sprites, art_rows):
    """One Pokemon's screen: its sprite, number, name and level."""
    import device
    m = entry["team"][i]
    sprite = sprites[i]
    sw = max([device.visible_width(l) for l in sprite] + [0])
    lines = [f"{YELLOW}{BOLD}{'HALL OF FAME':^{WIDTH}}{RESET}", f"{GREY}{'─' * WIDTH}{RESET}", ""]
    if art_rows:
        pad = max(0, (WIDTH - sw) // 2)
        art = [" " * pad + l for l in sprite]
        art = [""] * (art_rows - len(art)) + art                # all sit on the same line
        lines += art
    else:
        lines.append(f"{GREY}{'(make the window bigger to see them)':^{WIDTH}}{RESET}")
    star = f"  {YELLOW}★{RESET}" if m.get("shiny") else ""
    name = f'"{m["nickname"]}" the {pretty(m["name"])}' if m.get("nickname") else pretty(m["name"]).upper()
    lines += ["", f"{BOLD}{f'No. {i + 1}':^{WIDTH}}{RESET}",
              " " * max(0, (WIDTH - device.visible_width(name)) // 2) + f"{BOLD}{name}{RESET}{star}",
              f"{'Lv. ' + str(m.get('level')):^{WIDTH}}",
              f"{GREY}{'Trainer: ' + str(entry.get('trainer') or ''):^{WIDTH}}{RESET}"]
    if entry.get("ribbons"):
        lines += ["", " " * ((WIDTH - 21) // 2) + RIBBON]
    else:
        lines += ["", ""]
    return lines


def _summary_lines(entry, number):
    lines = [f"{YELLOW}{BOLD}{'HALL OF FAME':^{WIDTH}}{RESET}", f"{GREY}{'─' * WIDTH}{RESET}", "",
             f"{GREEN}{BOLD}{'Welcome to the HALL OF FAME!':^{WIDTH}}{RESET}", ""]
    for i, m in enumerate(entry["team"], 1):
        star = f" {YELLOW}★{RESET}" if m.get("shiny") else ""
        name = m.get("nickname") or pretty(m["name"])
        lines.append(f"   {i}. {name[:16]:<16}{star}{' ' * (0 if star else 2)} Lv. {m.get('level')}")
    try:
        when = date.fromisoformat(entry.get("date", ""))
        when = f"{when.day} {when.strftime('%b %Y')}"
    except ValueError:
        when = entry.get("date", "")
    lines += ["", f"{'Champion ' + str(entry.get('trainer') or ''):^{WIDTH}}",
              f"{GREY}{f'Entry {number} · {when}':^{WIDTH}}{RESET}"]
    return lines


def play(entry, number):
    """The ceremony: each Pokemon in turn (any key moves on), then the whole team."""
    import device
    import trade_ui
    info = [f"{BOLD}HALL OF FAME{RESET}", "", f"Champion {entry.get('trainer') or ''}", "",
            f"Entry {number}", f"{len(entry['team'])} Pokemon"]
    keys = [("any", "Next")]
    sprites = [trade_ui.get_sprite({"name": m["name"], "shiny": m.get("shiny")}) or [] for m in entry["team"]]
    # Every screen is the standard size: the text takes 12 rows (title, name,
    # level, trainer, ribbon) and a sprite too big for the rest is drawn smaller.
    room = device.page_rows(info, keys) - 12
    if room >= 4:
        import battle_sprites
        sprites = [battle_sprites.fit(s, WIDTH - 2, room) if s and (
            len(s) > room or max(device.visible_width(l) for l in s) > WIDTH - 2) else s for s in sprites]
    tallest = max([len(s) for s in sprites] + [0])
    art_rows = tallest if tallest and room >= 4 else 0
    i = 0
    while i < len(entry["team"]):
        device.show(_member_lines(entry, i, sprites, art_rows), width=WIDTH, info=info, keys=keys,
                    slots=("Hall of Fame", f"{i + 1}/{len(entry['team'])}"), lights=(True, True, True),
                    status="Hall of Fame", title="Hall of Fame", wrap=False)
        device.key_within(2.5)                 # each one for a moment, or until a key
        i += 1
    summary = _summary_lines(entry, number)
    height = max(len(_member_lines(entry, 0, sprites, art_rows)), len(summary))
    while True:
        device.show(summary + [""] * (height - len(summary)), width=WIDTH, info=info, keys=[("any", "Continue")],
                    slots=("Hall of Fame", "Champion!"), lights=(True, True, True),
                    status="Hall of Fame", title="Hall of Fame")
        if device.wait_for_key() is not None:
            return


def page():
    """Every team in the Hall of Fame: ↑↓ to choose, ⏎ to watch its ceremony again."""
    import device
    import readchar
    cursor = None
    while True:
        all_entries = entries()
        if not all_entries:
            device.show([f"{YELLOW}{BOLD}{'HALL OF FAME':^{WIDTH}}{RESET}", f"{GREY}{'─' * WIDTH}{RESET}", "",
                         "No one's in the Hall of Fame yet.", "",
                         f"{GREY}Beat the Elite Four to put your team here.{RESET}"],
                        width=WIDTH, keys=[("any", "Back")], slots=("Hall of Fame", "Empty"),
                        status="Hall of Fame", title="Hall of Fame")
            if device.wait_for_key() is not None:
                return
            continue
        cursor = len(all_entries) - 1 if cursor is None else min(cursor, len(all_entries) - 1)
        lines = [f"{YELLOW}{BOLD}{'HALL OF FAME':^{WIDTH}}{RESET}", f"{GREY}{'─' * WIDTH}{RESET}"]
        top = max(0, min(cursor - 6, len(all_entries) - 12))
        for n, e in list(enumerate(all_entries))[top: top + 12]:
            team = ", ".join((m.get("nickname") or pretty(m["name"])) for m in e["team"])
            text = f"{n + 1:>3}. {e.get('date', ''):<10}  {team}"
            text = text[:WIDTH - 2]
            lines.append(f"\033[7m> {text:<{WIDTH - 2}}{RESET}" if n == cursor else f"  {text}")
        chosen = all_entries[cursor]
        side = [f"{BOLD}ENTRY {cursor + 1}{RESET}", chosen.get("date", ""), ""] + \
               [f"{(m.get('nickname') or pretty(m['name']))[:14]:<14} Lv{m.get('level')}" for m in chosen["team"]]
        side += [""] * (9 - len(side))
        device.show(lines, width=WIDTH, info=side,
                    keys=[("↑↓", "Move"), ("⏎", "Watch"), ("b", "Back")],
                    slots=("Hall of Fame", f"{len(all_entries)} teams"), status="Hall of Fame", title="Hall of Fame")
        key = device.readkey()
        if key == readchar.key.UP:
            cursor = max(0, cursor - 1)
        elif key == readchar.key.DOWN:
            cursor = min(len(all_entries) - 1, cursor + 1)
        elif key in (readchar.key.ENTER, "\n", " "):
            play(all_entries[cursor], cursor + 1)
        elif key in ("b", "q", "\x1b"):
            return
        elif key == "\x03":
            raise KeyboardInterrupt
