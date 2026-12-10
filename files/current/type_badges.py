"""Type badges: each type's name on its colour, like the type labels in the
Pokemon games (Fire orange, Water blue, Grass green...).

Colours are the closest in the 256-colour palette to the games' own type
colours, with white or black text, whichever reads better on that colour.
"""

# type: (background, text)
COLOURS = {
    "normal": (144, 16), "fire": (208, 16), "water": (69, 231), "electric": (220, 16),
    "grass": (113, 16), "ice": (116, 16), "fighting": (160, 231), "poison": (133, 231),
    "ground": (179, 16), "flying": (141, 16), "psychic": (204, 16), "bug": (142, 16),
    "rock": (137, 231), "ghost": (97, 231), "dragon": (57, 231), "dark": (95, 231),
    "steel": (146, 16), "fairy": (218, 16),
}


def badge(kind, letters=None):
    """" FIRE " on Fire's colour. `letters` shortens the name (3 gives " FIR ")
    for tight spaces such as the battle move menu."""
    label = str(kind).replace("-", " ").upper()
    if letters:
        label = label[:letters].ljust(letters)
    bg, fg = COLOURS.get(str(kind).lower(), (244, 16))
    return f"\033[1;48;5;{bg};38;5;{fg}m {label} \033[0m"


def width(kind, letters=None):
    """How many columns badge(kind, letters) takes on screen."""
    return (letters if letters else len(str(kind))) + 2
