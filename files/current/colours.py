"""Colour accessibility for everything poketerm draws.

Colour-blind friendly palette (a setting): every colour poketerm itself uses
in green or red - the ✔ and ✖, HP, stat and progress bars, messages, the
favourites' colour swatches, rank badges, achievement headings - becomes blue
or orange (Okabe-Ito colours, designed to stay distinct with the common kinds
of colour blindness). Pictures keep their real colours: Pokemon sprites and
Poke Balls look as they do in the games.

NO_COLOR (https://no-color.org): colours are removed, bold and inverse kept.
"""
import re

SGR_RE = re.compile(r"\x1b\[([0-9;]*)m")
BLUE, ORANGE = "39", "208"
GREENS = ["22", "28", "34", "40", "46", "71", "76", "77", "114"]     # 256-colour greens poketerm uses
REDS = ["9", "124", "160", "196", "203", "210"]                     # ...and reds
SWAPS = {"32": f"38;5;{BLUE}", "92": f"38;5;{BLUE}", "31": f"38;5;{ORANGE}", "91": f"38;5;{ORANGE}",
         "42": f"48;5;{BLUE}", "41": f"48;5;{ORANGE}",
         "38;5;65": "38;5;67", "38;5;108": "38;5;110"}             # soft greens -> soft blues
for g in GREENS:
    SWAPS[f"38;5;{g}"], SWAPS[f"48;5;{g}"] = f"38;5;{BLUE}", f"48;5;{BLUE}"
for r in REDS:
    SWAPS[f"38;5;{r}"], SWAPS[f"48;5;{r}"] = f"38;5;{ORANGE}", f"48;5;{ORANGE}"
COLOUR_PARAM = re.compile(r"(38|48);5;\d+|(38|48);2;\d+;\d+;\d+|3[0-79]|4[0-79]|9[0-7]|10[0-7]")
TRACK_RE = re.compile(r"(\x1b\[38;5;(?:236|238|108)m)(▆+|█+)")   # a gauge's empty part


def sgr_groups(params):
    """An SGR's parameters as separate settings, e.g. "1;38;5;71" -> ["1", "38;5;71"]."""
    parts, groups, i = params.split(";"), [], 0
    while i < len(parts):
        if parts[i] in ("38", "48") and i + 1 < len(parts):
            n = 3 if parts[i + 1] == "5" else 5 if parts[i + 1] == "2" else 1
            groups.append(";".join(parts[i:i + n]))
            i += n
        else:
            groups.append(parts[i])
            i += 1
    return groups


def recolour(text):
    """`text` in the colour-blind friendly palette (full-colour pictures untouched)."""
    return SGR_RE.sub(lambda m: "\x1b[" + ";".join(SWAPS.get(g, g) for g in sgr_groups(m.group(1))) + "m", text)


def strip_colour(text):
    """`text` with its colours removed (bold, dim and inverse kept). A gauge's
    empty part becomes ░ so the bar still reads without colour."""
    text = TRACK_RE.sub(lambda m: m.group(1) + "░" * len(m.group(2)), text)

    def fix(m):
        if m.group(1) in ("", "0"):
            return m.group(0)
        kept = [g for g in sgr_groups(m.group(1)) if not COLOUR_PARAM.fullmatch(g)]
        return f"\x1b[{';'.join(kept)}m" if kept else ""
    return SGR_RE.sub(fix, text)

