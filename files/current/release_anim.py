"""Releasing a Pokemon: it hops, turns round and walks off the edge of the
screen, back to the wild; a sparkle where it left, then "Bye, Kabuto!" and
what you got for it. Any key skips to the end; with animations off (Settings)
it shows the end straight away."""

RESET = "\033[0m"
BOLD = "\033[1m"
GREY = "\033[38;5;245m"
GREEN = "\033[38;5;77m"
YELLOW = "\033[33m"
WIDTH = 46
ART_W, ART_H = 30, 11          # the most room the Pokemon takes (columns, rows)


def _sprite(name, shiny):
    """The Pokemon facing you, and turned round (mirrored), at most ART_W x ART_H."""
    import battle_sprites
    import trade_ui
    lines = trade_ui.get_sprite({"name": name, "shiny": shiny})
    if not lines:
        return [], []
    lines = battle_sprites.fit(lines, ART_W, ART_H)
    grid = battle_sprites._trim(battle_sprites._pixels(lines))
    if not grid:
        return [], []
    return battle_sprites._draw(grid), battle_sprites._draw([list(reversed(r)) for r in grid])


def _place(line, x, width):
    """A sprite line drawn from column x, cut off at the screen's edges."""
    import trade_ui
    if x >= width:
        return ""
    return trade_ui.fit(" " * max(0, x) + line, width)


def play(name, shiny, who, reward, show, wait, animate=True):
    """The release. `show(lines, done)` draws a frame, `wait(seconds)` pauses
    (True once a key asks to skip), `reward` is the line about what you got."""
    front, back = _sprite(name, shiny)
    sw = max([len(__import__("trade_ui").ANSI_RE.sub("", l)) for l in front] + [0])
    sh = len(front)
    home = (WIDTH - sw) // 2
    hello = f"Go on, {who}... you're free!"
    bye = f"Bye, {who}!"

    def frame(art=None, x=home, lift=0, caption="", typed=None, sparkle=0, reward_line=False, done=False):
        rows = [""] * (sh + 6)                 # every frame the same height: room to hop, the words under it
        for i, line in enumerate(art or []):
            rows[1 - lift + i] = _place(line, x, WIDTH)
        if sparkle:
            y = 1 + sh // 2
            glints = {1: "·", 2: "✦", 3: "✧", 4: "·"}
            mark = f"{YELLOW}{glints.get(sparkle, '')}{RESET}"
            rows[y] = " " * (WIDTH - 4) + mark
            if sparkle in (2, 3):
                rows[y - 1] = " " * (WIDTH - 6) + f"{YELLOW}·{RESET}"
                rows[y + 1] = " " * (WIDTH - 3) + f"{YELLOW}·{RESET}"
        text = caption if typed is None else caption[:typed]
        rows[sh + 3] = " " * ((WIDTH - len(caption)) // 2) + f"{BOLD}{text}{RESET}" if text else ""
        if reward_line:
            rows[sh + 5] = " " * ((WIDTH - len(__import__("trade_ui").ANSI_RE.sub("", reward))) // 2) + reward
        show(rows, done)

    def end():
        frame(caption=bye, reward_line=True, done=True)

    if not animate or not front:
        end()
        return
    for n in range(0, len(hello) + 1, 2):                  # "Go on, Kabuto... you're free!"
        frame(front, caption=hello, typed=n)
        if wait(0.03):
            return end()
    if wait(0.6):
        return end()
    for lift in (1, 0, 1, 0):                              # two happy hops
        frame(front, lift=lift, caption=hello)
        if wait(0.13):
            return end()
    if wait(0.35):
        return end()
    frame(back, caption=hello)                             # it turns round...
    if wait(0.5):
        return end()
    step = 0
    for x in range(home, WIDTH + 1, 2):                    # ...and walks off, bobbing as it goes
        frame(back, x=x, lift=step % 2, caption=hello)
        step += 1
        if wait(0.06):
            return end()
    for glint in (1, 2, 3, 2, 4, 0):                       # a sparkle where it left
        frame(sparkle=glint)
        if wait(0.09):
            return end()
    for n in range(0, len(bye) + 1, 2):                    # "Bye, Kabuto!"
        frame(caption=bye, typed=n)
        if wait(0.04):
            return end()
    if wait(0.3):
        return end()
    end()
