"""The healing animation shown after a battle: your team's Poke Balls go into a
healing machine one by one, glow while they're restored, and come out fully
healed. Original pixel art, drawn on the Pokedex's screen like the trade
animations. Any key skips it; it's skipped entirely when animations are off.
"""
import readchar

RESET = "\033[0m"
BOLD = "\033[1m"
GREY = "\033[38;5;245m"
YELLOW = "\033[33m"
GREEN = "\033[38;5;77m"

W, H = 44, 21

# Colours (256-colour palette)
BODY, BODY_DARK, BODY_EDGE = 252, 246, 240      # the machine's casing
SCREEN_BG, SCREEN_FG = 23, 49                   # its little monitor
TRAY = 238                                      # the tray the balls sit in
SLOT = 235
RED, WHITE, BAND = 197, 255, 16          # a Poke Ball's own red (pictures keep their colours)
GLOW = [229, 222, 216, 225, 255]                 # warm glow, cycling


def cell(text, fg=None, bg=None, bold=False):
    codes = []
    if bold:
        codes.append("1")
    if fg is not None:
        codes.append(f"38;5;{fg}")
    if bg is not None:
        codes.append(f"48;5;{bg}")
    return (f"\033[{';'.join(codes)}m" if codes else "") + text + RESET


BALL_W = 6


def ball(glow=None, bg=TRAY):
    """A Poke Ball, 6 wide and 3 tall (six half-height pixel rows: a rounded red
    top, a black band with a white button, a rounded white base), sitting on
    `bg`. `glow` tints its white parts while it heals, cycling through GLOW."""
    white = GLOW[glow % len(GLOW)] if glow is not None else WHITE
    return [
        cell("▄", RED, bg) + cell("████", RED, bg) + cell("▄", RED, bg),
        cell("▀▀", RED, BAND) + cell("▀▀", RED, white) + cell("▀▀", RED, BAND),
        cell("▀", white, bg) + cell("████", white, bg) + cell("▀", white, bg),
    ]


def empty_slot(bg=TRAY):
    """A recessed, empty slot the same size as a ball."""
    return [cell(" " * BALL_W, None, bg),
            cell(" ▄▄▄▄ ", SLOT, bg),
            cell(" ▀▀▀▀ ", SLOT, bg)]


def machine(placed, lit=None, pulse=0, all_lit=False, label=None):
    """The healing machine's rows: `placed` balls in its six slots."""
    mx = 4                                   # left edge of the machine
    mw = W - 2 * mx                          # its width (36)
    side = cell("  ", None, BODY)
    rows = [" " * mx + cell("▄" * mw, BODY_EDGE)]
    # monitor with a heartbeat line
    beat = list("─" * (mw - 8))
    if pulse:
        p = pulse % len(beat)
        for i, ch in zip(range(p, p + 5), "╱╲╱─╲"):
            if 0 <= i < len(beat):
                beat[i] = ch
    rows.append(" " * mx + side + cell("  ", None, SCREEN_BG) + cell("".join(beat), SCREEN_FG, SCREEN_BG)
                + cell("  ", None, SCREEN_BG) + side)
    rows.append(" " * mx + side + cell(f"{label or ('HEALING' if pulse else 'READY'):^{mw - 4}}", SCREEN_FG, SCREEN_BG, bold=True)
                + side)
    rows.append(" " * mx + cell(" " * mw, None, BODY))
    # the tray: two rows of three slots, with a gap between the rows
    gap = 3
    inner = mw - 4
    used = 3 * BALL_W + 2 * gap
    left = (inner - used) // 2
    right = inner - used - left
    tray = lambda text="": cell(text, None, TRAY)
    rows.append(" " * mx + side + tray(" " * inner) + side)
    for r in range(2):
        parts = []
        for c in range(3):
            i = r * 3 + c
            if i < placed:
                parts.append(ball(pulse + i if all_lit else (pulse if lit == i else None)))
            else:
                parts.append(empty_slot())
        for line in range(3):
            row = tray(" " * left) + tray(" " * gap).join(p[line] for p in parts) + tray(" " * right)
            rows.append(" " * mx + side + row + side)
        rows.append(" " * mx + side + tray(" " * inner) + side)
    rows.append(" " * mx + cell(" " * mw, None, BODY))
    rows.append(" " * mx + cell("▀" * mw, BODY_DARK))
    return rows


def frame(device, team, rows_mid, caption, info_extra=None, healed=False):
    rows = [""] * H
    rows[0] = f"{YELLOW}{BOLD}{'HEALING YOUR POKEMON':^{W}}{RESET}"
    for i, r in enumerate(rows_mid):
        rows[2 + i] = r
    if caption:
        plain = caption.replace(RESET, "")
        rows[H - 2] = " " * max(0, (W - len(_visible(caption))) // 2) + caption
    info = [f"{BOLD}YOUR TEAM{RESET}", ""]
    for p in team:
        name = (p.get("nickname") or p["name"].replace("-", " ").title())[:12]
        hp = f"{p['max_hp']}/{p['max_hp']}" if healed else "..."
        info.append(f"{name:<12} Lv{p['level']:<3} {hp}")
    if info_extra:
        info += ["", *info_extra]
    device.show(rows, width=W, wrap=False, info=info, keys=[("any", "Skip")],
                slots=("Healing", f"{len(team)} Pokemon"), lights=(True, not healed, healed),
                status="Healing..." if not healed else "All healed!", title="Healing", middle=True)


def _visible(text):
    import re
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def play(team):
    """Play the animation for `team`: [{name, nickname, level, max_hp}, ...] (3 or 6)."""
    import device
    skip = [False]

    def pause(seconds):
        if not skip[0] and device.key_within(seconds) is not None:
            skip[0] = True

    n = min(6, len(team))
    if not skip[0]:
        frame(device, team, machine(0), f"{GREY}Let's get your team healed up.{RESET}")
        pause(0.9)
    for placed in range(1, n + 1):                      # balls go in one at a time
        if skip[0]:
            break
        frame(device, team, machine(placed), f"{GREY}Placing your Pokemon... {placed}/{n}{RESET}")
        pause(0.35)
    for step in range(n * 2):                          # each one glows in turn while it heals
        if skip[0]:
            break
        frame(device, team, machine(n, lit=step % n, pulse=step + 1), f"{GREEN}Healing...{RESET}")
        pause(0.18)
    for step in range(6):                              # then all together
        if skip[0]:
            break
        frame(device, team, machine(n, pulse=step + 1, all_lit=True), f"{GREEN}Healing...{RESET}")
        pause(0.15)
    frame(device, team, machine(n, label="✔ ALL HEALED"), f"{GREEN}{BOLD}Your Pokemon are fully healed!{RESET}", healed=True,
          info_extra=[f"{GREY}We hope to see{RESET}", f"{GREY}you again!{RESET}"])
    readchar.readkey_timeout(2.5)
