"""Kanto's eight gym badges as small pictures (drawn with half-blocks, two
pixels to a character), and the ceremony when you win one: the badge pops in,
a shine sweeps across it, sparkles twinkle round it, then it drops into your
badge case.

The shapes are simple ones of my own that suggest each badge (a grey
octagon, a water drop, a star, a flower, a heart, rings, a flame, a leaf), in
the badges' colours from the games."""
import math
import random

RESET = "\033[0m"
BOLD = "\033[1m"
GREY = "\033[38;5;245m"
YELLOW = "\033[33m"
SIZE = 16                                   # pixels across and down (16 columns, 8 rows)

# Each badge: its shape and (main, light, dark) colours. The order is the gyms'.
BADGES = [
    ("boulder", (246, 252, 240)),           # Brock: grey
    ("cascade", (39, 117, 25)),             # Misty: blue
    ("thunder", (214, 222, 166)),           # Lt. Surge: orange
    ("rainbow", (220, 229, 178)),           # Erika: a flower in every colour
    ("soul", (205, 218, 162)),              # Koga: pink
    ("marsh", (220, 229, 178)),             # Sabrina: gold
    ("volcano", (196, 208, 124)),           # Blaine: red
    ("earth", (71, 114, 28)),               # Giovanni: green
]
CASE_COLOURS = [250, 39, 214, 177, 205, 220, 196, 71]      # the trainer card's badge colours
PETALS = [196, 208, 226, 46, 51, 129]                       # the Rainbow Badge's petals


def _drop(u, v):
    """A drop with its point at the top."""
    if math.hypot(u, v - 0.3) <= 0.59:          # its round bottom...
        return True
    return -0.95 <= v < 0.3 and abs(u) <= 0.59 * (v + 0.95) / 1.25      # ...and its point


def _pixel(kind, colours, u, v):
    """The colour of the badge at (u, v), both -1..1 (v downwards), or None."""
    main, light, dark = colours
    r, a = math.hypot(u, v), math.atan2(v, u)
    shade = light if u + v < -0.55 else dark if u + v > 0.75 else main
    if kind == "boulder":
        return shade if max(abs(u), abs(v)) <= 0.85 and abs(u) + abs(v) <= 1.2 else None
    if kind == "cascade":
        return shade if _drop(u, v) else None
    if kind == "thunder":
        return shade if r <= 0.95 * (0.58 + 0.42 * math.cos(4 * a) ** 2) else None
    if kind == "rainbow":
        if r <= 0.28:
            return 231 if u + v < 0 else 220
        if r <= 0.95 * (0.5 + 0.5 * abs(math.cos(3 * a))):
            return PETALS[int((a + math.pi) / (2 * math.pi) * 6 + 0.5) % 6]
        return None
    if kind == "soul":
        x, y = u * 1.2, -v * 1.2 + 0.3
        return shade if (x * x + y * y - 1) ** 3 - x * x * y ** 3 <= 0 else None
    if kind == "marsh":
        return shade if r <= 0.95 and (r >= 0.6 or r <= 0.28) else None
    if kind == "volcano":
        bend = u - 0.3 * max(0.0, -v) ** 2                      # the flame's tip leans over
        if not _drop(bend, v):
            return None
        return 220 if _drop(bend * 1.8, (v - 0.35) * 1.8) else shade      # a yellow heart to the flame
    if kind == "earth":
        c = 0.55                                               # a leaf: where two circles overlap
        if math.hypot(u - c, v - c) <= 1.2 and math.hypot(u + c, v + c) <= 1.2:
            return dark if abs(u + v) <= 0.09 else shade        # its vein, corner to corner
        return None
    return None


def picture(index, scale=1.0, shine=None):
    """Badge `index` (0-7) as SIZE // 2 lines of half-blocks. `scale` (0-1)
    draws it smaller (popping in); `shine` is where a band of light crossing
    it diagonally is (0 to 2 * SIZE), or None."""
    kind, colours = BADGES[index]
    half = (SIZE - 1) / 2
    grid = []
    for y in range(SIZE):
        row = []
        for x in range(SIZE):
            u, v = (x - half) / half, (y - half) / half
            c = _pixel(kind, colours, u / scale, v / scale) if scale > 0.05 else None
            if c is not None and shine is not None and 0 <= (x + y) - shine <= 1:
                c = 231                                         # the shine: white
            row.append(c)
        grid.append(row)
    lines = []
    for y in range(0, SIZE, 2):
        out = []
        for top, bottom in zip(grid[y], grid[y + 1]):
            if top is None and bottom is None:
                out.append(" ")
            elif bottom is None:
                out.append(f"\033[38;5;{top}m▀{RESET}")
            elif top is None:
                out.append(f"\033[38;5;{bottom}m▄{RESET}")
            else:
                out.append(f"\033[38;5;{top};48;5;{bottom}m▀{RESET}")
        lines.append("".join(out))
    return lines


def case_row(won, blink_off=None):
    """Your badge case: a dot for each of the eight, in its colour once won.
    `blink_off` leaves that one empty (the new badge blinking in)."""
    dots = []
    for i, c in enumerate(CASE_COLOURS):
        dots.append(f"\033[38;5;{c}m●{RESET}" if i < won and i != blink_off else f"{GREY}○{RESET}")
    return f"{BOLD}BADGES{RESET}  " + " ".join(dots) + f"  {won}/8"      # (readable on the dark screen and the green display)


SPARKLES = "✦✧·+"


def ceremony(index, leader, badge, next_line, width, show, wait, animate=True):
    """The badge ceremony. `show(lines, done)` draws a frame; `wait(seconds)`
    pauses (returning True once a key asks to skip); `next_line` is the line
    about the next gym (or ""). Every frame has the same height."""
    rng = random.Random(index)
    art_w, art_h = SIZE, SIZE // 2
    margin = (width - art_w) // 2
    spots = [(rng.randrange(art_h), rng.choice([rng.randrange(2, margin - 2),
                                                 margin + art_w + rng.randrange(2, margin - 2)]))
             for _ in range(10)]
    won = index + 1
    said = f"You received the {badge}"
    said2 = f"from {leader}!"

    def frame(scale=1.0, shine=None, lit=(), typed=None, blink_off=None, case=False, last=False, done=False):
        art = picture(index, scale, shine)
        rows = []
        for y, line in enumerate(art):
            cells = [" "] * width
            for (sy, sx) in lit:
                if sy == y:
                    cells[sx] = f"{YELLOW}{'✦' if done else rng.choice(SPARKLES)}{RESET}"   # the end: always the same
            rows.append("".join(cells[:margin]) + line + "".join(cells[margin + art_w:]))
        n = len(said) + len(said2) if typed is None else typed
        one, two = said[:n], said2[:max(0, n - len(said))]
        lines = ["", f"{YELLOW}{BOLD}{'★  VICTORY!  ★':^{width}}{RESET}", "", *rows, "",
                 f"{BOLD}{one:^{width}}{RESET}" if one else "", f"{two:^{width}}" if two else "", "",
                 (" " * ((width - 28) // 2) + case_row(won, blink_off)) if case else "", "",
                 next_line if last else ""]
        show(lines, done)

    if animate:
        for scale in (0.15, 0.35, 0.6, 0.85, 1.08, 1.0):        # it pops in, a little too big, then settles
            frame(scale=scale)
            if wait(0.05):
                break
        else:
            for step, shine in enumerate(range(-2, 2 * SIZE + 2, 2)):   # a shine sweeps across, sparkles twinkle
                frame(shine=shine, lit=rng.sample(spots, 4))
                if wait(0.04):
                    break
            else:
                total = len(said) + len(said2)
                for n in range(0, total + 1, 2):                  # "You received the Cascade Badge from Misty!"
                    frame(lit=rng.sample(spots, 2), typed=n)
                    if wait(0.03):
                        break
                else:
                    for k in range(5):                            # it drops into the badge case
                        frame(lit=rng.sample(spots, 2), case=True, blink_off=index if k % 2 == 0 else None)
                        if wait(0.16):
                            break
    frame(lit=spots[:3], case=True, last=True, done=True)
