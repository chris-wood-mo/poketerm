"""Small Pokemon sprites for the battle screen.

The sprites poketerm shows when you catch a Pokemon (pokemon-colorscripts) are
drawn with half-block characters: each character is two pixels, one above the
other. Here they're read back into pixels, shrunk to fit a small box (each
block of pixels keeps its most common colour, so outlines and shapes survive),
and drawn again with half blocks. Your own Pokemon is mirrored so the two face
each other, as in the games.
"""
import math
import re
from collections import Counter

SGR = re.compile(r"\x1b\[([0-9;]*)m")
_cache = {}


def _pixels(lines):
    """Sprite lines -> grid of colours (None = transparent), two rows per line."""
    grid = []
    for line in lines:
        top, bottom = [], []
        fg = bg = None
        i = 0
        while i < len(line):
            m = SGR.match(line, i)
            if m:
                codes = [c for c in m.group(1).split(";") if c != ""] or ["0"]
                j = 0
                while j < len(codes):
                    c = codes[j]
                    if c == "0":
                        fg = bg = None
                    elif c == "39":
                        fg = None
                    elif c == "49":
                        bg = None
                    elif c in ("38", "48") and j + 1 < len(codes):
                        if codes[j + 1] == "2" and j + 4 < len(codes):
                            colour = ("rgb", int(codes[j + 2]), int(codes[j + 3]), int(codes[j + 4]))
                            j += 4
                        elif codes[j + 1] == "5" and j + 2 < len(codes):
                            colour = ("256", int(codes[j + 2]))
                            j += 2
                        else:
                            colour = None
                        if c == "38":
                            fg = colour
                        else:
                            bg = colour
                    j += 1
                i = m.end()
                continue
            ch = line[i]
            if ch == "▀":
                top.append(fg); bottom.append(bg)
            elif ch == "▄":
                top.append(bg); bottom.append(fg)
            elif ch == "█":
                top.append(fg); bottom.append(fg)
            else:
                top.append(bg); bottom.append(bg)
            i += 1
        grid += [top, bottom]
    width = max((len(r) for r in grid), default=0)
    return [r + [None] * (width - len(r)) for r in grid]


def _trim(grid):
    rows = [r for r in grid if any(r)]
    if not rows:
        return []
    first = next(i for i, r in enumerate(grid) if any(r))
    last = len(grid) - next(i for i, r in enumerate(reversed(grid)) if any(r))
    grid = grid[first:last]
    cols = [x for x in range(len(grid[0])) if any(r[x] for r in grid)]
    return [r[cols[0]: cols[-1] + 1] for r in grid]


def _shrink(grid, factor):
    if factor <= 1:
        return grid
    h, w = len(grid), len(grid[0])
    out = []
    for y in range(0, h, factor):
        row = []
        for x in range(0, w, factor):
            block = [grid[yy][xx] for yy in range(y, min(h, y + factor)) for xx in range(x, min(w, x + factor))]
            filled = [c for c in block if c]
            # Keep a pixel if a fair share of the block is drawn; use its most common colour.
            row.append(Counter(filled).most_common(1)[0][0] if len(filled) * 2.5 >= len(block) else None)
        out.append(row)
    return out


def _code(colour, background=False):
    if colour[0] == "rgb":
        return f"\x1b[{48 if background else 38};2;{colour[1]};{colour[2]};{colour[3]}m"
    return f"\x1b[{48 if background else 38};5;{colour[1]}m"


def _draw(grid):
    lines = []
    for y in range(0, len(grid), 2):
        top = grid[y]
        bottom = grid[y + 1] if y + 1 < len(grid) else [None] * len(top)
        out = []
        for t, b in zip(top, bottom):
            if t and b:
                out.append(_code(t) + _code(b, True) + "▀\x1b[0m")
            elif t:
                out.append(_code(t) + "▀\x1b[0m")
            elif b:
                out.append(_code(b) + "▄\x1b[0m")
            else:
                out.append(" ")
        lines.append("".join(out))
    return lines


def small(name, shiny, max_w, max_h, mirror=False):
    """Lines of a small sprite that fits max_w columns by max_h rows ([] if none)."""
    key = (name, shiny, max_w, max_h, mirror)
    if key not in _cache:
        try:
            import trade_ui
            lines = trade_ui.get_sprite({"name": name, "shiny": shiny})
        except Exception:
            lines = []
        grid = _trim(_pixels(lines)) if lines else []
        if grid:
            factor = max(1, math.ceil(len(grid[0]) / max_w), math.ceil(len(grid) / (2 * max_h)))
            grid = _trim(_shrink(grid, factor)) or grid
            if mirror:
                grid = [list(reversed(r)) for r in grid]
        _cache[key] = _draw(grid) if grid else []
    return _cache[key]


def fit(lines, max_w, max_h):
    """A sprite (half-block lines) resized to fit max_w columns by max_h rows,
    keeping its shape: each new pixel takes the most common colour of the part
    of the picture it covers. Unlike small(), any size, not only halves."""
    grid = _trim(_pixels(lines)) if lines else []
    if not grid:
        return []
    h, w = len(grid), len(grid[0])
    scale = min(1.0, max_w / w, (2 * max_h) / h)
    if scale >= 1.0:
        return list(lines)
    nh, nw = max(1, int(h * scale)), max(1, int(w * scale))
    out = []
    for ty in range(nh):
        y0, y1 = int(ty / scale), max(int(ty / scale) + 1, int((ty + 1) / scale))
        row = []
        for tx in range(nw):
            x0, x1 = int(tx / scale), max(int(tx / scale) + 1, int((tx + 1) / scale))
            block = [grid[y][x] for y in range(y0, min(h, y1)) for x in range(x0, min(w, x1))]
            filled = [c for c in block if c]
            row.append(Counter(filled).most_common(1)[0][0] if filled and len(filled) * 2.5 >= len(block) else None)
        out.append(row)
    out = _trim(out) or out
    return _draw(out)
