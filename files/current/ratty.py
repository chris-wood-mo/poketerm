"""Ratty (https://github.com/orhun/ratty) draws the terminal as a plane in 3D
that you can turn around (Ctrl+Alt+Enter, then drag). Turn the Pokedex round
there and there's something on the back.

Ratty is found with its graphics protocol's support query, sent together with
a primary device attributes query that every terminal answers: the answer to
that says the reply has had time to come, so no other terminal waits on a
timeout. The lettering is a 3D model just behind the screen, so turned round it
looks printed on the back. Ratty scales an object's depth by 4 in flat 2D and
by 1.5 in 3D: a large negative depth, with an offset forward to match, puts it
14 units behind the screen in 3D (hidden by the screen from the front) but far
past the camera's range in flat 2D, where 3D objects would draw over the terminal.
"""
import base64
import os
import re
import select
import sys
import time

OBJECT_ID = 31415
DEPTH_FIELD = -600.0      # flat 2D: z = 10 + 4 * depth + pz = -1512, past the camera's 1200
FORWARD = 878.0           # 3D:      z = 8 + 1.5 * depth + pz = -14, just behind the screen
CHUNK = 3 * 1024          # bytes per payload chunk, a multiple of 3 so no chunk is padded with "="
LETTERS = "1 0.597 0.002" # Pokemon yellow (ffcb05), as linear vertex colour
PLATE = "0 0 0"           # the black plate behind them
PLATE_GAP = 0.3           # how far behind the letters the plate is, in font pixels
MARGIN = 1.5              # how far the plate reaches past the letters
DA_REPLY = re.compile(rb"\x1b\[\?[\d;]*c")

GLYPHS = {
    "M": ["10001", "11011", "10101", "10101", "10001", "10001", "10001"],
    "I": ["11111", "00100", "00100", "00100", "00100", "00100", "11111"],
    "C": ["01111", "10000", "10000", "10000", "10000", "10000", "01111"],
    "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    "W": ["10001", "10001", "10001", "10101", "10101", "11011", "10001"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "K": ["10001", "10010", "10100", "11000", "10100", "10010", "10001"],
    "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
    "!": ["00100", "00100", "00100", "00100", "00100", "00000", "00100"],
    " ": ["000"] * 7,
}
LINES = ("MICHAEL", "IT WORKS!")

_active = False


def _apc(body):
    return f"\x1b_ratty;g;{body}\x1b\\"


def detect(fd_in=None, fd_out=None, timeout=0.5):
    """Whether the terminal is Ratty. Needs the terminal in cbreak/raw mode."""
    fd_in = sys.stdin.fileno() if fd_in is None else fd_in
    fd_out = sys.stdout.fileno() if fd_out is None else fd_out
    try:
        os.write(fd_out, (_apc("s") + "\x1b[0c").encode())
        buf, end = b"", time.monotonic() + timeout
        while not DA_REPLY.search(buf):
            left = end - time.monotonic()
            if left <= 0 or not select.select([fd_in], [], [], left)[0]:
                break
            data = os.read(fd_in, 1024)
            if not data:
                break
            buf += data
    except OSError:
        return False
    return b"\x1b_ratty;g;s;v=" in buf


def model():
    """The lettering as an OBJ mesh: one flat rectangle per run of lit pixels,
    in yellow, on a black plate just behind it (on the screen's side).

    Ratty's sample config makes the window 80% opaque, so in 3D whatever is just
    behind the screen shows through from the front. From the front only the
    plate can show: a plain black panel behind a dark screen, which barely
    differs from the window's own background. Turned round, the lettering is in
    front of its plate: yellow letters on a black plaque."""
    rows = []
    for line in LINES:
        glyphs = [GLYPHS[ch] for ch in line]
        rows += ["0".join(g[r] for g in glyphs) for r in range(7)] + ["0"]
    rows = rows[:-1]
    width = max(len(r) for r in rows)
    verts, faces = [], []

    def rect(x0, y0, x1, y1, z, colour):
        b = len(verts) + 1
        for (x, y) in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            verts.append(f"v {x:g} {y:g} {z:g} {colour}")
        faces.append(f"f {b}//1 {b + 1}//1 {b + 2}//1")
        faces.append(f"f {b}//1 {b + 2}//1 {b + 3}//1")

    for y, row in enumerate(rows):
        top = len(rows) - y
        for m in re.finditer("1+", row):
            rect(m.start() - width / 2, top - 1, m.end() - width / 2, top, 0, LETTERS)
    rect(-width / 2 - MARGIN, -MARGIN, width / 2 + MARGIN, len(rows) + MARGIN, -PLATE_GAP, PLATE)
    text = "o back\n" + "\n".join(verts) + "\nvn 0 0 1\n" + "\n".join(faces) + "\n"
    text += " " * (-len(text) % 3)                 # a whole number of base64 groups: no "=" padding
    return text.encode()


def register():
    """Send the lettering to the terminal (it isn't shown until it's placed)."""
    data = model()
    out = []
    for i in range(0, len(data), CHUNK):
        more = 1 if i + CHUNK < len(data) else 0
        out.append(_apc(f"r;id={OBJECT_ID};fmt=obj;source=payload;more={more};name=back.obj;"
                        + base64.b64encode(data[i:i + CHUNK]).decode()))
    return "".join(out)


def place(cols, rows):
    """Behind the middle of a Pokedex `cols` x `rows` cells (drawn from the top left),
    turned to read from behind. It stays within the Pokedex: cells with nothing
    drawn in them are see-through in Ratty's 3D view."""
    w = max(10, int(cols * 0.8))
    h = max(4, rows // 2)
    return _apc(f"p;id={OBJECT_ID};row={rows // 2};col={cols // 2};w={w};h={h};"
                f"color=ffffff;brightness=1.4;depth={DEPTH_FIELD:g};pz={FORWARD:g};ry=180")


_placed = None


def start():
    """Get the lettering ready if this is Ratty."""
    global _active, _placed
    if not sys.stdin.isatty() or not sys.stdout.isatty() or not detect():
        return
    _active, _placed = True, None
    sys.stdout.write(register())
    sys.stdout.flush()


def fit(cols, rows):
    """The Pokedex was just drawn this size: keep the lettering behind it."""
    global _placed
    if _active and (cols, rows) != _placed:
        _placed = (cols, rows)
        sys.stdout.write(place(cols, rows))


def stop():
    global _active
    if _active:
        sys.stdout.write(_apc(f"d;id={OBJECT_ID}"))
        sys.stdout.flush()
        _active = False
