"""The Pokedex device: draws every Pokedex screen inside a handheld Pokedex.

    left half                                   right half
    ┌──────────────────────────┐
    │ (lens)  ● ● ●            │╲___
    │  ┌────────────────────┐  │    ┌──────────────────────┐
    │  │                    │  │    │  green info display  │
    │  │   page content     │  │    └──────────────────────┘
    │  │                    │  │     [key][key][key][key]
    │  └────────────────────┘  │     [key][key][key][key]
    │  ●  ▬ ▬    ✚             │      ▬  ▬      ●
    │     [status]             │     [slot]    [slot]
    └──────────────────────────┘

A page calls show() with the lines for the screen (they may contain colours)
plus what the right half should show. Everything is drawn into a grid of
cells first and written in one go, so frames never flicker or tear.

The device needs a big enough window. When it doesn't fit, it drops the right
half (keys and info move under the screen), and in a small window it draws a
plain framed page, so poketerm works in any terminal size.

Colours use the 256-colour palette, which every terminal supports (including
macOS Terminal, which can't show 24-bit colour chrome reliably).
"""
import contextlib
import os
import re
import shutil
import sys
import unicodedata

# -- palette (xterm 256 colours) ----------------------------------------------
CASE = 167        # body red
CASE_DARK = 124   # edges, hinge, shading
CASE_LINE = 88    # darkest red: seams
BEZEL = 252       # light grey screen surround
BEZEL_DARK = 245
SCREEN = 236      # the screen itself
SCREEN_FG = 255
GREEN = 107       # info display
GREEN_DARK = 22   # text on the info display
GREEN_BTN = 71
BLUE = 110        # buttons, lens, d-pad
BLUE_DARK = 25
YELLOW = 222
LIGHT_RED = 160
LIGHT_YELLOW = 220
LIGHT_GREEN = 76
LIGHT_OFF = 95
LIGHT_OFFS = (88, 94, 22)  # the three lights when they're off
SLOT = 238        # small dark displays
SLOT_FG = 151

RIGHT_WIDTH = 38
# Every page is drawn on a screen of the same size, so the Pokedex never
# changes size as you move between pages: STANDARD_WIDTH wide, and as many
# rows as the window gives the device, up to STANDARD_ROWS (see page_rows).
STANDARD_WIDTH = 46
STANDARD_ROWS = 30
FOOTER = "\x00footer"     # in a page's lines: what follows sits at the bottom of the screen
HINGE = 3
MAX_KEYS = 12     # blue buttons on the right half: up to six rows of two
SIDE = 3          # casing margin left/right of the bezel
FRAME = 3         # bezel (2) + the screen's own inner margin (1), each side
BEZEL_ROWS = 4    # bezel rows above + below the screen: the ⊕ row, the screen's edge (x2), the speaker row
SCREEN_EDGE = 240 # the thin dark edge between the black screen and the white bezel
TOP_ROWS = 6      # casing above the screen bezel
BOTTOM_ROWS = 6   # casing below the screen bezel (controls)

SGR_RE = re.compile(r"\x1b\[([0-9;]*)m")
CSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def char_width(ch):
    if unicodedata.combining(ch) or ch in "​‍️︎":
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def fit_words(text, width):
    """`text` cut to `width` at a word boundary, never mid-word."""
    if len(text) <= width:
        return text
    cut = text[:width].rsplit(" ", 1)[0] if " " in text[:width] else text[:width]
    return cut.rstrip(" ·-/")


def visible_width(text):
    return sum(char_width(c) for c in CSI_RE.sub("", text))


def sgr(fg=None, bg=None, bold=False):
    codes = []
    if bold:
        codes.append("1")
    if fg is not None:
        codes.append(f"38;5;{fg}")
    if bg is not None:
        codes.append(f"48;5;{bg}")
    return f"\x1b[{';'.join(codes)}m" if codes else ""


# macOS Terminal draws block characters (█ ▀ ▄ ▌ ...) from the font, a little
# short of the line's height and with hairline gaps between cells, so solid
# shapes built from them come out striped. There the device's own blocks are
# drawn as coloured spaces instead (a space in reverse video shows its colour
# across the whole cell): its edges and displays come out solid, a little bolder.
# Sprites keep their half-block pixels, but drawn as lower blocks, which reach
# the bottom of the line (see Canvas.put_ansi).
BLOCKS = set("▀▄█▌▐▖▗▘▝")
REVERSE = "\x1b[7m"


def solid_blocks():
    """Whether to draw block characters as solid cells (macOS Terminal)."""
    return os.environ.get("TERM_PROGRAM") == "Apple_Terminal"


class Canvas:
    """A grid of cells; each cell is (text, style). Wide characters take two
    cells: the second holds None and is skipped when writing."""

    def __init__(self, width, height, bg=None):
        self.w, self.h = width, height
        blank = sgr(bg=bg) if bg is not None else ""
        self.cells = [[(" ", blank) for _ in range(width)] for _ in range(height)]
        self.solid = solid_blocks() and not no_color()

    def put(self, x, y, text, fg=None, bg=None, bold=False):
        style = sgr(fg, bg, bold)
        for ch in text:
            w = char_width(ch)
            if w == 0:
                continue
            if 0 <= y < self.h and 0 <= x and x + w <= self.w:
                if self.solid and ch in BLOCKS and fg is not None:
                    self.cells[y][x] = (" ", sgr(bg=fg))          # the block's colour, across the cell
                    x += w
                    continue
                self.cells[y][x] = (ch, style)
                if w == 2:
                    self.cells[y][x + 1] = (None, style)
            x += w
        return x

    def fill(self, x, y, w, h, bg, ch=" ", fg=None):
        for yy in range(y, y + h):
            self.put(x, yy, ch * max(0, w), fg=fg, bg=bg)

    def put_ansi(self, x, y, line, width, base):
        """Draw a line that carries its own colour codes, clipped to `width`
        cells. A reset (ESC[0m) returns to `base` (the screen's own colours)."""
        style, col, i = base, 0, 0
        while i < len(line) and col < width:
            m = SGR_RE.match(line, i)
            if m:
                params = m.group(1)
                if params in ("", "0"):
                    style = base
                elif params.startswith("0;"):
                    style = base + f"\x1b[{params[2:]}m"
                else:
                    style += m.group(0)
                i = m.end()
                continue
            m = CSI_RE.match(line, i)
            if m:                                   # other control codes: ignore
                i = m.end()
                continue
            ch = line[i]
            i += 1
            w = char_width(ch)
            if w == 0 or ch in "\r\n":
                continue
            if col + w > width:
                break
            if 0 <= y < self.h and x + col + w <= self.w:
                if ch == "█" and self.solid:
                    self.cells[y][x + col] = (" ", style + REVERSE)   # the same colour, with no gaps
                    col += w
                    continue
                if ch in "▀▄" and self.solid:
                    # the same two pixels as a lower block (in reverse video for "▀"): macOS
                    # Terminal draws "▀" short of the top of the line, leaving a stripe of
                    # the colour below, and in its fonts "▅" splits the line more evenly
                    # than "▄" (see the poketerm script)
                    self.cells[y][x + col] = ("▅", style + REVERSE if ch == "▀" else style)
                    col += w
                    continue
                self.cells[y][x + col] = (ch, style)
                if w == 2:
                    self.cells[y][x + col + 1] = (None, style)
            col += w

    def render(self):
        out = []
        for row in self.cells:
            parts, last = [], None
            for text, style in row:
                if text is None:
                    continue
                if style != last:
                    parts.append("\x1b[0m" + style)
                    last = style
                parts.append(text)
            out.append("".join(parts) + "\x1b[0m")
        return out


# -- layout -------------------------------------------------------------------
def terminal_size():
    size = shutil.get_terminal_size((80, 24))
    return size.columns, size.lines


SLIM_CHROME = 8   # slim device rows besides the screen and its key buttons: top strip (2), bezel (4), gap, bottom edge
SHORT_CHROME = 6  # the same in a short window: the bezel is just the screen's edges (no ⊕ row or status row)
SHORT_WINDOW = 30 # windows shorter than this get the short bezel


def slim_chrome():
    """Rows of the slim device around its screen (and key buttons) in this window."""
    return SHORT_CHROME if terminal_size()[1] < SHORT_WINDOW else SLIM_CHROME


def _slim_key_rows(keys, width):
    """Rows the slim device's key buttons take, with a gap between rows like the full device."""
    n = max(1, _button_rows(keys, width))
    return 2 * n - 1


SIDE_KEYS_MAX = 2   # columns of key buttons beside the slim device's screen


def _side_keys(content_width, keys):
    """How many columns of key buttons fit beside the slim device's screen in
    this window (0: they go under it). Most terminals open at about 80x24, too
    short for the full device; with the keys beside the screen instead of under
    it, the screen gets the window's whole height."""
    keys = list(keys)
    if not keys:
        return 0
    cols, rows = terminal_size()
    _, _, cap = _button_grid(keys, 1000)
    need = cap + 1 + max(len(label) for _, label in keys) + 1
    spare = cols - (content_width + 2 * (1 + FRAME)) - 2      # beside the screen, inside the body
    n = min(SIDE_KEYS_MAX, (spare + 1) // (need + 1))
    if n < 1 or -(-len(keys) // n) > rows - 1 - slim_chrome() + 4:
        return 0
    return n


def _slim_below(content_width, keys):
    """Rows the slim device needs under its screen for the key buttons."""
    if _side_keys(content_width, keys):
        return 0
    return _slim_key_rows(keys, content_width + 2 * FRAME - 2)


def layout(content_width, content_height, right_rows=0, keys=()):
    """'full', 'half', 'slim' or 'plain' for a screen of this size in this window."""
    cols, rows = terminal_size()
    left = content_width + 2 * (SIDE + FRAME)
    height = content_height + TOP_ROWS + BEZEL_ROWS + BOTTOM_ROWS
    if left + HINGE + RIGHT_WIDTH <= cols and max(height, right_rows) <= rows - 1:
        return "full"
    slim_w = content_width + 2 * (1 + FRAME)
    if slim_w <= cols and content_height + slim_chrome() + _slim_below(content_width, keys) <= rows - 1:
        return "slim"
    return "plain"


def screen_rows(content_width, wanted, extra_plain=0):
    """How many content rows a page can use (at most `wanted`), so a page can
    shrink its list to fit the window."""
    cols, rows = terminal_size()
    chrome = TOP_ROWS + BEZEL_ROWS + BOTTOM_ROWS
    for mode_rows in (rows - 1 - chrome, rows - 1 - slim_chrome() - 3):
        n = min(wanted, mode_rows, STANDARD_ROWS)
        if n >= 6 and layout(content_width, n, keys=[("x", "x")] * 7) != "plain":
            return n
    return max(3, min(wanted, rows - 1 - PLAIN_EXTRA - extra_plain))


def full_rows(content_width, info=(), keys=()):
    """Screen rows the full device (both halves) can give a page of this width
    in this window, or 0 if the full device doesn't fit (too narrow, or the right
    half's info and keys too tall)."""
    cols, rows = terminal_size()
    if content_width + 2 * (SIDE + FRAME) + HINGE + RIGHT_WIDTH > cols or right_height(list(info), list(keys)) > rows - 1:
        return 0
    return max(0, min(STANDARD_ROWS, rows - 1 - (TOP_ROWS + BEZEL_ROWS + BOTTOM_ROWS)))


def page_rows(info=(), keys=()):
    """The screen's height for every page right now: as many rows as the
    window gives the full device, up to STANDARD_ROWS (or the slim device's
    rows when the full one doesn't fit). Pages that list things use this to
    fill the screen."""
    full = full_rows(STANDARD_WIDTH, info, keys)
    if full:
        return full
    cols, rows = terminal_size()
    return max(3, min(STANDARD_ROWS, rows - 1 - slim_chrome() - _slim_below(STANDARD_WIDTH, keys)))


def _fill(lines, rows, middle):
    """`lines` made `rows` tall: the spare rows go under the page (above its
    FOOTER part, if it has one), or around it for a short message (`middle`)."""
    if FOOTER in lines:
        i = lines.index(FOOTER)
        head, foot = lines[:i], lines[i + 1:]
    else:
        head, foot = lines, []
    spare = rows - len(head) - len(foot)
    if spare <= 0:
        return head + foot
    if middle and not foot:
        return [""] * (spare // 2) + head + [""] * (spare - spare // 2)
    return head + [""] * spare + foot


def fit_rows(content_width, info=(), keys=()):
    """The most screen rows that will be visible right now without anything
    scrolling off: on the device if it fits, otherwise the compact layout.
    Pages with tall content (big sprites) use this to decide what to show."""
    cols, rows = terminal_size()
    chrome = TOP_ROWS + BEZEL_ROWS + BOTTOM_ROWS
    left = content_width + 2 * (SIDE + FRAME)
    best = 0
    if left + HINGE + RIGHT_WIDTH <= cols and right_height(list(info), list(keys)) <= rows - 1:
        best = rows - 1 - chrome                                  # full device
    slim_w = content_width + 2 * (1 + FRAME)
    if slim_w <= cols:                                            # slim device
        best = max(best, rows - 1 - slim_chrome() - _slim_below(content_width, keys))
    width = min(content_width, max(10, cols - 4))
    plain = rows - 1 - 2 - 2 - len(_wrap_keys(list(keys), width))  # compact: borders, rule, status, keys
    return max(min(STANDARD_ROWS, max(best, plain)), 3)


# -- the terminal ---------------------------------------------------------------
# The Pokedex is drawn on the terminal's alternate screen, like vim or less:
# nothing it shows goes into your scroll history, and quitting puts your
# terminal back exactly as it was. Screens are redrawn in place, never with
# "clear screen" (ESC[2J): some terminals copy a cleared screen into the
# scroll history, a few even on the alternate screen. (Nothing scrolls off
# the top either: the layouts below always fit a page to the window.)
SCROLL_KEYS = ("\x1b[A", "\x1b[B")      # ↑ ↓ - what the mouse wheel sends on the alternate screen


# -- 24-bit colour ---------------------------------------------------------------
# Sprites carry 24-bit colours (from pokemon-colorscripts). macOS Terminal before
# macOS 26 can't show them, so there every 24-bit colour is swapped for the
# nearest of the 256 colours, the way tools like bat do.
RGB_RE = re.compile(r"(?<=[\[;])([34])8;2;(\d+);(\d+);(\d+)(?=[;m])")
CUBE = (0, 95, 135, 175, 215, 255)


def truecolour():
    """Whether this terminal shows 24-bit colour."""
    if os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit"):
        return True
    return os.environ.get("TERM_PROGRAM") != "Apple_Terminal"


def nearest_256(r, g, b):
    """The xterm 256-colour palette entry closest to this colour: from the 6x6x6
    colour cube or the 24 greys, whichever is nearer."""
    idx = [0 if v < 48 else 1 if v < 115 else (v - 35) // 40 for v in (r, g, b)]
    cube = [CUBE[i] for i in idx]
    grey_i = max(0, min(23, ((r + g + b) // 3 - 8) // 10))
    grey = 8 + 10 * grey_i
    d_cube = sum((a - c) ** 2 for a, c in zip((r, g, b), cube))
    d_grey = sum((a - grey) ** 2 for a in (r, g, b))
    if d_grey < d_cube:
        return 232 + grey_i
    return 16 + 36 * idx[0] + 6 * idx[1] + idx[2]


def to_256(text):
    """`text` with every 24-bit colour replaced by its nearest 256-colour one."""
    if ";2;" not in text:
        return text
    return RGB_RE.sub(lambda m: f"{m.group(1)}8;5;{nearest_256(*map(int, m.groups()[1:]))}", text)


class _Colour256:
    """Standard output for a terminal without 24-bit colour."""

    def __init__(self, stream):
        self._stream = stream

    def write(self, text):
        return self._stream.write(to_256(text))

    def __getattr__(self, name):
        return getattr(self._stream, name)


@contextlib.contextmanager
def fullscreen():
    """Run the Pokedex on the alternate screen (see above)."""
    if not sys.stdout.isatty():
        yield
        return
    # No echo for the whole visit, not just while a key is being read: keys that
    # arrive while a page is drawing (the mouse wheel sends ↑ ↓ in bursts) would
    # otherwise be echoed onto the screen as ^[[A ^[[B.
    saved = None
    try:
        import termios
        import tty
        if sys.stdin.isatty():
            saved = termios.tcgetattr(sys.stdin.fileno())
            tty.setcbreak(sys.stdin.fileno(), termios.TCSANOW)
    except (ImportError, OSError):
        saved = None
    sys.stdout.write("\x1b[?1049h\x1b[H")
    sys.stdout.flush()
    plain_stdout = sys.stdout
    if not truecolour():
        sys.stdout = _Colour256(sys.stdout)
    import ratty
    if saved is not None:
        ratty.start()
    try:
        yield
    finally:
        ratty.stop()
        sys.stdout = plain_stdout
        sys.stdout.write("\x1b[0m\x1b[?25h\x1b[?1049l")     # colours off, cursor on, your terminal back
        sys.stdout.flush()
        if saved is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, saved)


def blank():
    """What blanks the screen in place, row by row (not ESC[2J: see above)."""
    _, rows = terminal_size()
    return "".join(f"\x1b[{r}H\x1b[2K" for r in range(1, rows + 1)) + "\x1b[H"


def clear():
    sys.stdout.write(blank())
    sys.stdout.flush()


def wait_for_key():
    """For "press any key" screens: the next key that isn't ↑ or ↓, so scrolling
    the mouse wheel doesn't close the page. None if the window is resized
    first, so the page can redraw itself."""
    while True:
        key = readkey()
        if key not in SCROLL_KEYS:
            return key


def flush_input():
    """Forget keys pressed before now (a held key's repeats, a double press), so
    they can't skip what comes next."""
    try:
        import termios
        termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    except Exception:
        pass


def key_within(seconds):
    """A key pressed within `seconds` (for "any key skips" waits), or None.
    ↑ and ↓ don't count: the mouse wheel sends those."""
    import time
    import readchar
    end = time.monotonic() + seconds
    while True:
        left = end - time.monotonic()
        if left <= 0:
            return None
        key = readchar.readkey_timeout(left)
        if key is None or key not in SCROLL_KEYS:
            return key


# -- drawing ------------------------------------------------------------------
_last_size = None


MIN_SLIM_WIDTH = 24      # narrowest screen the slim device will draw


def available_width():
    """The widest screen that fits this window (in the slim device, the
    narrowest form of the Pokedex). Pages with wide content - sprites, tables -
    use this to decide what to show."""
    cols, _ = terminal_size()
    return max(MIN_SLIM_WIDTH, cols - 2 * (1 + FRAME))


def wrap_lines(lines, width):
    """Wrap lines that are wider than `width` at word boundaries, keeping
    their colours (each continuation line restarts with the colours in effect)."""
    out = []
    for line in lines:
        if visible_width(line) <= width:
            out.append(line)
            continue
        plain = CSI_RE.sub("", line)
        if plain.strip() and set(plain.strip()) <= set("─━═-"):
            # a divider: trim it to the screen
            m = re.match(r"^((?:\x1b\[[0-9;]*m)*)", line)
            out.append(f"{m.group(1)}{plain.strip()[0] * width}\x1b[0m")
            continue
        if len(plain.strip()) <= width and plain != plain.lstrip(" "):
            # centred (or padded) text that only overflows because of its
            # padding: centre it again in the narrower screen
            body = re.sub(r"^((?:\x1b\[[0-9;]*m)*) +", r"\1", line)
            body = re.sub(r" +((?:\x1b\[[0-9;]*m)*)$", r"\1", body.rstrip())
            pad = max(0, (width - visible_width(body)) // 2)
            out.append(" " * pad + body)
            continue
        line = line.rstrip()
        if visible_width(line) <= width:
            out.append(line)
            continue
        active, current, col, last_space = "", "", 0, None
        i = 0
        while i < len(line):
            m = SGR_RE.match(line, i) or CSI_RE.match(line, i)
            if m:
                code = m.group(0)
                active = "" if code in ("\x1b[0m", "\x1b[m") else active + code
                current += code
                i = m.end()
                continue
            ch = line[i]
            w = char_width(ch)
            if col + w > width:
                if last_space is not None and last_space > 0:
                    head, tail = current[:last_space], current[last_space + 1:]
                    out.append(head + "\x1b[0m")
                    current = active_at_break + tail
                    col = visible_width(tail)
                else:
                    out.append(current + "\x1b[0m")
                    current, col = active, 0
                last_space = None
            if ch == " ":
                last_space, active_at_break = len(current), active
            current += ch
            col += w
            i += 1
        if CSI_RE.sub("", current).strip():
            out.append(current)
    return out


# -- accessibility ------------------------------------------------------------
# NO_COLOR (https://no-color.org): no colours at all - the plain layout, with
# bold and highlighted rows kept so you can still see what's selected.
# The colour-blind friendly palette (a setting): the greens that mean "good" and
# the reds that mean "bad" become blue and orange (from the Okabe-Ito palette,
# designed to stay distinct with the common kinds of colour blindness).
# Pictures (sprites, Poke Balls) keep their own colours.
from colours import recolour, strip_colour     # colour-blind palette and NO_COLOR (see colours.py)
_palette_cache = [None, None]

# The device's own colours, standard and colour-blind friendly. The colour-blind
# set keeps the red casing and blue buttons (red against blue reads clearly) but
# swaps the green displays and the red/yellow/green lights, which rely on telling
# red from green, for blues, yellow and orange.
CASING = {
    False: {"GREEN": 107, "GREEN_DARK": 22, "GREEN_BTN": 71, "LIGHT_RED": 160, "LIGHT_YELLOW": 220,
            "LIGHT_GREEN": 76, "LIGHT_OFFS": (88, 94, 22), "SLOT_FG": 151},
    True: {"GREEN": 153, "GREEN_DARK": 18, "GREEN_BTN": 74, "LIGHT_RED": 208, "LIGHT_YELLOW": 220,
           "LIGHT_GREEN": 39, "LIGHT_OFFS": (94, 94, 17), "SLOT_FG": 153},
}


def use_casing(cb):
    globals().update(CASING[bool(cb)])


def no_color():
    return bool(os.environ.get("NO_COLOR"))


def colourblind():
    """The colour-blind friendly palette setting (re-read only when it changes)."""
    try:
        import settings
        stamp = settings.FILE.stat().st_mtime
    except (OSError, ImportError):
        return False
    if _palette_cache[0] != stamp:
        try:
            _palette_cache[:] = [stamp, bool(settings.load().get("colourblind"))]
        except Exception:
            _palette_cache[:] = [stamp, False]
    return _palette_cache[1]


def show(lines, width=None, info=None, keys=(), slots=("", ""), lights=(True, False, False),
         status="", title="", wrap=True, info_on_screen=False, middle=False):
    """Draw one frame of the Pokedex.

    lines   - the screen's content (may contain colours)
    width   - screen width in cells (default: widest line)
    info    - lines for the green display on the right
    keys    - [(key, label)] shown on the blue buttons
    slots   - two short texts for the small dark displays
    lights  - which of the red / yellow / green lights are on
    status  - short text for the green slot under the screen
    wrap    - in a window narrower than the page, wrap long lines (True) or
              clip them (False, for pictures such as animation frames)
    info_on_screen - in the slim and compact layouts (no green display), add
              `info` under the page's own lines. Only for pages where it says
              something the screen doesn't (e.g. a Pokemon's stats).
    middle  - a short message: in the middle of the screen, across and down
              (every page is the same size; other pages start at the top).
    """
    global _last_size
    info = info or []
    cb = not no_color() and colourblind()
    use_casing(cb)                         # the device itself, as well as what's on its screens
    if cb:
        lines = [recolour(l) for l in lines]
        info = [recolour(l) for l in info]
    # A page's stated width is fixed: wider lines are clipped, never allowed to
    # stretch the device (e.g. a Poke Ball flying off the edge of the screen).
    width = width or max([visible_width(l) for l in lines if l != FOOTER] + [20])
    page_width = width
    width = max(width, STANDARD_WIDTH)        # every page: the standard screen (or wider, if it must be)
    rows_for_page = page_rows(info, keys)
    height = max(rows_for_page, len(lines) - (FOOTER in lines))
    mode = "plain" if no_color() else layout(width, height, right_height(info, keys), keys)
    cols, rows = terminal_size()
    if mode == "plain" and not no_color() and cols >= MIN_SLIM_WIDTH + 2 * (1 + FRAME) and rows >= SLIM_CHROME + 6:
        # Too narrow or short for the page as designed: keep the Pokedex look
        # with the slim device, narrowing its screen (and wrapping text) to fit.
        width = min(width, available_width())
        mode = "slim"
    if page_width < width:
        # A narrower page sits in the middle of the screen
        pad = " " * ((width - page_width) // 2)
        lines = [pad + l if l and l != FOOTER else l for l in lines]
    if wrap:
        lines = wrap_lines(lines, width)      # text wider than the screen wraps, never gets cut off
    if mode == "plain":
        lines = [l for l in lines if l != FOOTER]
    else:
        # Every page is the same height: a short message in the middle of the
        # screen, anything else from the top (its FOOTER part at the bottom)
        if middle:
            widest = max([visible_width(l) for l in lines if l != FOOTER] + [0])
            lines = [" " * ((width - widest) // 2) + l if l else l for l in lines]
        lines = _fill(lines, rows_for_page, middle)
    size = terminal_size()
    out = []
    if size != _last_size:
        out.append(blank())              # window changed: clear what was there
        _last_size = size
    small_info = info if info_on_screen else []
    if mode == "plain":
        frame = _plain(lines, width, small_info, keys, slots, status, title)
    elif mode == "slim":
        frame = _slim(lines, width, small_info, keys, slots, lights, status)
    else:
        frame = _device(lines, width, info, keys, slots, lights, status, mode)
    if no_color():
        frame = [strip_colour(l) for l in frame]
    import ratty
    ratty.fit(max((visible_width(l) for l in frame[:3]), default=0), len(frame))
    # ESC[K after each row: clear anything left of a wider earlier frame.
    sys.stdout.write("".join(out) + "\x1b[H" + "\x1b[K\n".join(frame) + "\x1b[K\n\x1b[J")
    sys.stdout.flush()


def _key_text(keys):
    return "  ".join(f"\x1b[1m{k}\x1b[22m {label}" for k, label in keys)


PLAIN_EXTRA = 6   # rows the compact layout adds: 2 borders, a rule, a status line, 2 key lines


def _wrap_keys(keys, width):
    """Key hints over as many lines as needed to fit `width`."""
    lines, line = [], ""
    for k, label in keys:
        part = f"\x1b[1m{k}\x1b[22m {label}"
        plain_len = len(k) + 1 + len(label)
        if line and visible_width(line) + 2 + plain_len > width:
            lines.append(line)
            line = part
        else:
            line = f"{line}  {part}" if line else part
    if line:
        lines.append(line)
    return lines


def _plain(lines, width, info, keys, slots, status, title):
    """A compact framed screen for small windows: the content, one status
    line, the keys, and the info block too if there's room for it."""
    cols, rows = terminal_size()
    width = min(width, max(10, cols - 4))
    seen, parts = set(), []
    for x in list(slots) + [status]:                  # no repeated words
        if x and x.lower() not in seen:
            seen.add(x.lower())
            parts.append(x)
    status_line = "  ".join(parts)
    key_lines = _wrap_keys(keys, width)
    extra = [l for l in info if CSI_RE.sub("", l).strip()]
    footer = ["\x1b[38;5;245m" + "─" * width + "\x1b[0m", status_line] + key_lines
    room = max(1, rows - 1 - 2 - len(footer))       # never taller than the window
    body = list(lines)
    if extra and len(body) + 1 + len(extra) <= room:
        body += [""] + extra                        # the info block only when there's room
    if len(body) > room:
        body = body[: room - 1] + ["\x1b[38;5;245m(make the window taller to see more)\x1b[0m"]
    body += footer
    c = Canvas(width + 4, len(body) + 2)
    c.put(0, 0, "┌" + "─" * (width + 2) + "┐", fg=CASE)
    if title:
        c.put(2, 0, f" {title} ", fg=YELLOW, bold=True)
    for i, line in enumerate(body, 1):
        c.put(0, i, "│", fg=CASE)
        c.put_ansi(2, i, line, width, "")
        c.put(width + 3, i, "│", fg=CASE)
    c.put(0, len(body) + 1, "└" + "─" * (width + 2) + "┘", fg=CASE)
    return c.render()


KEYCAP = 255      # the key's letter, on a darker blue cap
BUTTON_COLUMNS = 2  # on the full device's right half
PILL_W = 6          # the small green and yellow buttons above the displays


def _button_grid(keys, width, columns=None):
    """How key buttons fit `width`: (per_row, cell, cap). Every button is the
    same width; each shows its key on a darker cap, then the label, so keys and
    labels line up in columns from row to row."""
    keys = list(keys)
    if not keys:
        return 1, width, 0
    cap = max(visible_width(k) for k, _ in keys) + 2
    need = cap + 1 + max(len(label) for _, label in keys) + 1
    per_row = columns or max(1, min(len(keys), (width + 1) // (need + 1)))
    if not columns and per_row >= 3 and len(keys) % per_row == 1:
        per_row -= 1                  # no button left on its own in the last row
    cell = (width - (per_row - 1)) // per_row
    return per_row, cell, cap


def _button_rows(keys, width, columns=None):
    per_row, _, _ = _button_grid(keys, width, columns)
    return (len(list(keys)) + per_row - 1) // per_row


def _draw_buttons(c, x0, y0, width, keys, columns=None, step=2):
    """Draw the key buttons as an even grid (a blank row between rows, or
    none with step=1)."""
    keys = list(keys)
    per_row, _, cap = _button_grid(keys, width, columns)
    # Column edges spread over the whole width, so the grid's right edge lines
    # up with whatever is above it even when the width doesn't divide evenly.
    edges = [round(i * (width + 1) / per_row) for i in range(per_row + 1)]
    for i, (key, label) in enumerate(keys):
        r, col = divmod(i, per_row)
        x, y = x0 + edges[col], y0 + r * step
        cell = edges[col + 1] - edges[col] - 1
        c.fill(x, y, cell, 1, BLUE)
        pad = cap - visible_width(key)
        c.put(x, y, " " * (pad // 2) + key + " " * (pad - pad // 2), fg=KEYCAP, bg=BLUE_DARK, bold=True)
        c.put(x + cap + 1, y, fit_words(label, max(0, cell - cap - 2)), fg=BLUE_DARK, bg=BLUE, bold=True)


def _slim(lines, width, info, keys, slots, lights, status):
    """The Pokedex for split or narrow terminals: the same red body, bezelled
    screen and blue key buttons, with the lens and lights tucked into the top
    edge and the controls replaced by the keys. About 7 rows of frame instead
    of 16, so it fits where the full device can't."""
    cols, rows = terminal_size()
    side = 1
    keys = list(keys)
    side_cols = _side_keys(width, keys)
    screen_w = width + 2 * (side + FRAME)
    if side_cols:
        # The keys beside the screen: as wide as their buttons need, in one or two columns
        _, _, cap = _button_grid(keys, 1000)
        need = cap + 1 + max(len(label) for _, label in keys) + 1
        keys_w = side_cols * need + side_cols - 1
        total_w = screen_w + keys_w + 2
        key_h = 0
    else:
        total_w = screen_w
        key_h = _slim_key_rows(keys, total_w - 4)            # a gap between rows, like the full device
    room = rows - 1 - slim_chrome() - key_h
    body = list(lines)
    extra = [l for l in info if CSI_RE.sub("", l).strip()]
    if extra and len(body) + 1 + len(extra) <= room:
        body += [""] + extra                           # the info block too, when there's room
    if len(body) > room:
        body = body[: max(1, room - 1)] + ["\x1b[38;5;245m(make the window taller to see more)\x1b[0m"]
    height = len(body)
    total_h = height + slim_chrome() + key_h
    c = Canvas(total_w, total_h)
    c.fill(0, 0, total_w, total_h, CASE)
    c.put(0, 0, "▀" * total_w, fg=CASE_DARK, bg=CASE)              # top edge
    c.fill(0, 0, 1, total_h, CASE_DARK)
    c.fill(total_w - 1, 0, 1, total_h, CASE_DARK)
    c.fill(0, total_h - 1, total_w, 1, CASE_DARK)
    if side_cols:
        # a seam between the screen and its keys, like the hinge on the full device
        c.fill(screen_w - 1, 2, 1, total_h - 3, CASE_DARK)
    # lens and lights, small, in the top strip
    c.put(2, 1, "▐", fg=255, bg=CASE)
    c.put(3, 1, "▀", fg=153, bg=BLUE)
    c.put(4, 1, " ", bg=BLUE)
    c.put(5, 1, "▌", fg=255, bg=CASE)
    for i, (on, col, off) in enumerate(zip(lights, (LIGHT_RED, LIGHT_YELLOW, LIGHT_GREEN), LIGHT_OFFS)):
        c.put(8 + i * 3, 1, "■", fg=col if on else off, bg=CASE)
    label = "  ".join(x for x in slots if x)
    c.put(total_w - 2 - len(label[: total_w - 20]), 1, label[: total_w - 20], fg=255, bg=CASE, bold=True)
    # bezel and screen
    bx, by = side, 2
    bw = width + 2 * FRAME
    short = slim_chrome() == SHORT_CHROME                    # no ⊕ row or status row: the screen gets them
    c.fill(bx, by, bw, height + (2 if short else 4), BEZEL)
    sx, sy, sw = bx + 2, by + (1 if short else 2), width + 2
    if not short:
        c.put(bx + bw // 2 - 2, by, "⊕ ⊕", fg=LIGHT_RED, bg=BEZEL)
    c.put(sx - 1, sy - 1, "▗" + "▄" * sw + "▖", fg=SCREEN_EDGE, bg=BEZEL)
    for y in range(sy, sy + height):
        c.put(sx - 1, y, "▐", fg=SCREEN_EDGE, bg=BEZEL)
        c.put(sx + sw, y, "▌", fg=SCREEN_EDGE, bg=BEZEL)
    c.put(sx - 1, sy + height, "▝" + "▀" * sw + "▘", fg=SCREEN_EDGE, bg=BEZEL)
    c.fill(sx, sy, sw, height, SCREEN)
    base = sgr(SCREEN_FG, SCREEN)
    for i, line in enumerate(body):
        c.put_ansi(bx + FRAME, sy + i, line, width, base)
    if not short:
        c.put(bx + 2, by + height + 3, "●", fg=LIGHT_RED, bg=BEZEL)
        if status:
            c.put(bx + 4, by + height + 3, fit_words(status, bw - 14), fg=BEZEL_DARK, bg=BEZEL)
        c.put(bx + bw - 7, by + height + 3, "≡≡≡≡≡", fg=BEZEL_DARK, bg=BEZEL)
    if side_cols:
        # the key buttons beside the screen, spaced out like the full device's when there's room
        n_rows = -(-len(keys) // side_cols)
        step = 2 if 2 * n_rows - 1 <= total_h - by - 2 else 1
        _draw_buttons(c, screen_w + 1, by, keys_w, keys, side_cols, step)
    else:
        # the key buttons, where the controls would be
        _draw_buttons(c, 2, by + height + (3 if short else 5), total_w - 4, keys)
    return c.render()


def right_height(info, keys):
    """Rows the right half needs for this info and these keys."""
    key_rows = _button_rows(list(keys)[:MAX_KEYS], RIGHT_WIDTH - 6, BUTTON_COLUMNS)
    # The green display is never shorter than 5 rows (see _right_half): count it
    # the same way, or the keys would be pushed down onto the lights.
    return 3 + 5 + max(5, len(info) + 2) + key_rows * 2 + 9


def _device(lines, width, info, keys, slots, lights, status, mode):
    left_w = width + 2 * (SIDE + FRAME)
    if mode == "full":
        # Make the screen taller (blank rows) if the right half needs the room.
        need = right_height(info, keys) - (TOP_ROWS + BEZEL_ROWS + BOTTOM_ROWS)
        lines = list(lines) + [""] * max(0, need - len(lines))
    height = len(lines)
    total_h = TOP_ROWS + height + BEZEL_ROWS + BOTTOM_ROWS
    right = mode == "full"
    total_w = left_w + (HINGE + RIGHT_WIDTH if right else 0)
    extra = 0 if right else 3                      # half mode: keys/info under the device
    c = Canvas(total_w, total_h + extra)

    # ---- left half: body --------------------------------------------------
    c.fill(0, 0, left_w, total_h, CASE)
    c.fill(0, total_h - 1, left_w, 1, CASE_DARK)                 # bottom edge
    c.fill(left_w - 1, 0, 1, total_h, CASE_DARK)                 # right edge shading
    c.fill(0, 0, 1, total_h, CASE_DARK)                          # left edge
    c.put(0, 0, "▀" * left_w, fg=CASE_DARK, bg=CASE)              # top edge
    # lens: a blue disc with a white rim and a glint
    c.put(4, 1, "▗▄▄▄▄▖", fg=255, bg=CASE)
    for y in (2, 3):
        c.put(3, y, "▐", fg=255, bg=CASE)
        c.fill(4, y, 6, 1, BLUE)
        c.put(10, y, "▌", fg=255, bg=CASE)
    c.put(4, 2, "▘", fg=255, bg=BLUE)                             # rim follows the corners
    c.put(9, 2, "▝", fg=255, bg=BLUE)
    c.put(4, 3, "▖", fg=255, bg=BLUE)
    c.put(9, 3, "▗", fg=255, bg=BLUE)
    c.put(6, 2, "▀", fg=153, bg=BLUE)                             # glint
    c.put(4, 4, "▝▀▀▀▀▘", fg=255, bg=CASE)
    # three lights: red, yellow, green (dim when off)
    for i, (on, col, off) in enumerate(zip(lights, (LIGHT_RED, LIGHT_YELLOW, LIGHT_GREEN), LIGHT_OFFS)):
        c.put(13 + i * 4, 1, "██", fg=col if on else off, bg=CASE)
    # the seam under the lens, stepping up towards the hinge
    seam_y = TOP_ROWS - 1
    step_x = max(24, left_w - 14)
    c.put(0, seam_y, "▀" * step_x, fg=CASE_LINE, bg=CASE)
    for i in range(3):
        c.put(step_x + i * 2, seam_y - i - 1, "▄▀", fg=CASE_LINE, bg=CASE)
    c.put(step_x + 6, seam_y - 4, "▀" * max(0, left_w - step_x - 7), fg=CASE_LINE, bg=CASE)

    # ---- screen bezel and screen --------------------------------------------
    bx, by = SIDE, TOP_ROWS
    bw, bh = width + 2 * FRAME, height + BEZEL_ROWS
    c.fill(bx, by, bw, bh, BEZEL)
    mid = bx + bw // 2
    c.put(mid - 2, by, "⊕ ⊕", fg=LIGHT_RED, bg=BEZEL)
    # The screen, set into the bezel: a thin dark edge (half a cell, drawn
    # with half-blocks) so the black doesn't cut straight into the white.
    sx, sy, sw = bx + 2, by + 2, width + 2
    c.put(sx - 1, sy - 1, "▗" + "▄" * sw + "▖", fg=SCREEN_EDGE, bg=BEZEL)
    for y in range(sy, sy + height):
        c.put(sx - 1, y, "▐", fg=SCREEN_EDGE, bg=BEZEL)
        c.put(sx + sw, y, "▌", fg=SCREEN_EDGE, bg=BEZEL)
    c.put(sx - 1, sy + height, "▝" + "▀" * sw + "▘", fg=SCREEN_EDGE, bg=BEZEL)
    c.fill(sx, sy, sw, height, SCREEN)
    base = sgr(SCREEN_FG, SCREEN)
    for i, line in enumerate(lines):
        c.put_ansi(bx + FRAME, sy + i, line, width, base)
    c.put(bx + 2, by + bh - 1, "●", fg=LIGHT_RED, bg=BEZEL)
    c.put(bx + bw - 8, by + bh - 1, "≡≡≡≡≡", fg=BEZEL_DARK, bg=BEZEL)

    # ---- controls under the screen ------------------------------------------
    cy = by + bh + 1
    c.put(SIDE, cy, "▄██▄", fg=BLUE, bg=CASE)                      # round button
    c.put(SIDE, cy + 1, "▀██▀", fg=BLUE, bg=CASE)
    c.put(SIDE + 6, cy, "▄▄▄▄", fg=CASE_LINE, bg=CASE)              # two pills
    c.put(SIDE + 12, cy, "▄▄▄▄", fg=GREEN_BTN, bg=CASE)
    status_w = min(max(14, len(status) + 4), max(14, left_w - 26))
    # green status display: an inset screen like the two on the right, text centred
    if not c.solid:                    # (solid cells: just the middle row, or it would run into the pills)
        c.put(SIDE + 6, cy + 1, "▄" * status_w, fg=GREEN_BTN, bg=CASE)
        c.put(SIDE + 6, cy + 3, "▀" * status_w, fg=GREEN_BTN, bg=CASE)
    c.fill(SIDE + 6, cy + 2, status_w, 1, GREEN_BTN)
    shown = fit_words(status, status_w - 2)
    c.put(SIDE + 6 + (status_w - len(shown)) // 2, cy + 2, shown, fg=GREEN_DARK, bg=GREEN_BTN, bold=True)
    dx = left_w - SIDE - 9                                          # d-pad
    c.put(dx + 3, cy, "██", fg=BLUE, bg=CASE)
    c.put(dx, cy + 1, "███", fg=BLUE, bg=CASE)
    c.put(dx + 3, cy + 1, "▪▪", fg=BLUE_DARK, bg=BLUE)
    c.put(dx + 5, cy + 1, "███", fg=BLUE, bg=CASE)
    c.put(dx + 3, cy + 2, "██", fg=BLUE, bg=CASE)

    if right:
        _right_half(c, left_w, total_h, info, keys, slots)
    else:
        # half mode: what the right half would show goes under the device
        summary = "  ".join(CSI_RE.sub("", l).strip() for l in info[:2] if CSI_RE.sub("", l).strip())
        c.put_ansi(1, total_h, summary, total_w - 2, "")
        c.put_ansi(1, total_h + 1, " · ".join(s for s in slots if s), total_w - 2, "")
        c.put_ansi(1, total_h + 2, _key_text(keys), total_w - 2, "")
    return c.render()


def _right_half(c, left_w, total_h, info, keys, slots):
    x0 = left_w + HINGE
    top = 3
    # hinge between the halves
    c.fill(left_w, top, HINGE, total_h - top, CASE_DARK)
    for y in (top + 2, top + 4, total_h - 4, total_h - 2):
        c.put(left_w, y, "▀" * HINGE, fg=CASE_LINE, bg=CASE_DARK)
    # body, with the stepped top-left edge
    c.fill(x0, top, RIGHT_WIDTH, total_h - top, CASE)
    c.fill(x0, total_h - 1, RIGHT_WIDTH, 1, CASE_DARK)
    c.fill(x0 + RIGHT_WIDTH - 1, top, 1, total_h - top, CASE_DARK)
    c.put(x0, top, "▀" * 6, fg=CASE_LINE, bg=CASE)
    for i in range(3):
        c.put(x0 + 6 + i * 2, top + i, "▀▄", fg=CASE_LINE, bg=CASE)
    c.put(x0 + 12, top + 3, "▀" * (RIGHT_WIDTH - 13), fg=CASE_LINE, bg=CASE)

    # green info display: grows to fill the space above the keys
    gx, gy, gw = x0 + 3, top + 5, RIGHT_WIDTH - 6
    keys = list(keys)[:MAX_KEYS]
    key_rows = _button_rows(keys, gw, BUTTON_COLUMNS)
    gh = max(5, total_h - gy - key_rows * 2 - 9)
    c.fill(gx, gy, gw, gh, GREEN)
    base = sgr(GREEN_DARK, GREEN)
    for i, line in enumerate(info[: gh - 2]):
        c.put_ansi(gx + 2, gy + 1 + i, line, gw - 4, base)

    # blue key buttons: two columns, key caps and labels lined up
    ky = gy + gh + 1
    _draw_buttons(c, gx, ky, gw, keys, BUTTON_COLUMNS)
    rows_used = key_rows
    # Two small displays along the bottom, the same width as the green display
    # above them, each with a small button centred over it. Each display is an
    # inset screen: half-block top and bottom edges, text centred on the middle row.
    gap = 2
    slot_w = (gw - gap) // 2
    for i, (text, pill) in enumerate(zip(list(slots[:2]) + [""] * (2 - len(slots[:2])), (GREEN_BTN, YELLOW))):
        x = gx if i == 0 else gx + gw - slot_w
        c.put(x + (slot_w - PILL_W) // 2, total_h - 7, "▄" * PILL_W, fg=pill, bg=CASE)
        c.put(x, total_h - 5, "▄" * slot_w, fg=SLOT, bg=CASE)
        c.fill(x, total_h - 4, slot_w, 1, SLOT)
        c.put(x, total_h - 3, "▀" * slot_w, fg=SLOT, bg=CASE)
        shown = fit_words(str(text), slot_w - 2)
        c.put(x + (slot_w - len(shown)) // 2, total_h - 4, shown, fg=SLOT_FG, bg=SLOT, bold=True)


# -- typing on the device -------------------------------------------------------
def prompt(lines, question, width=44, info=None, keys=(("⏎", "OK"),), slots=("", ""), status="",
           max_len=24, allowed=None):
    """Ask a question on the device's screen and return what was typed.

    `lines` are shown above the question (e.g. instructions, earlier answers,
    an error). Typing works like a normal prompt: letters appear on the
    screen, Backspace deletes, Enter answers. When there's no terminal to
    draw on (input piped in), it falls back to a plain input()."""
    if not sys.stdin.isatty():
        return input(f"{question} ")
    import readchar
    text = ""
    while True:
        cursor = "\x1b[7m \x1b[27m"
        body = list(lines) + ["", f"\x1b[1m{question}\x1b[22m", f" > {text}{cursor}"]
        show(body, width=width, info=info, keys=keys, slots=slots, status=status)
        key = readkey()
        if key is None:
            continue
        if key in (readchar.key.ENTER, "\n"):
            return text
        if key in ("\x7f", "\b"):
            text = text[:-1]
        elif key == "\x03":
            raise KeyboardInterrupt
        elif len(key) == 1 and key.isprintable() and len(text) < max_len and (allowed is None or allowed(key)):
            text += key


class _Resized(Exception):
    pass


TICK = "tick"       # readkey(timeout=...): no key in that time


def readkey(timeout=None):
    """readchar.readkey(), but returns None as soon as the window is resized,
    so a page can redraw itself to fit straight away. With a timeout, returns
    TICK if no key is pressed in that many seconds (a page that keeps itself
    up to date checks for changes then)."""
    import signal
    import readchar

    def read():
        if timeout is None:
            return readchar.readkey()
        key = readchar.readkey_timeout(timeout)
        return TICK if key is None else key

    def resized(signum, frame):
        raise _Resized()

    try:
        old = signal.signal(signal.SIGWINCH, resized)
    except (ValueError, OSError):           # not the main thread: just read
        return read()
    try:
        return read()
    except _Resized:
        return None
    finally:
        signal.signal(signal.SIGWINCH, old)
