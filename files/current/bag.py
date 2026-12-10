"""Your bag: battle items won from battles (~/.local/share/poketerm/bag.json)."""
import json
import os
import random
import tempfile
from pathlib import Path

FILE = Path.home() / ".local/share/poketerm/bag.json"
MAX_EACH = 999


def load():
    """{item id: count} for items you have."""
    import battle
    try:
        data = json.loads(FILE.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    import items as finds
    return {k: v for k, v in data.items() if (k in battle.ITEM_IDS or k in finds.FINDS)
            and isinstance(v, int) and 0 < v <= MAX_EACH}


def _raw():
    try:
        data = json.loads(FILE.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(items, candy_count=None):
    """Save the items (and candy, which isn't an item: it levels Pokemon up)."""
    FILE.parent.mkdir(parents=True, exist_ok=True)
    out = {k: v for k, v in items.items() if v > 0}
    total = candy() if candy_count is None else candy_count
    if total > 0:
        out["candy"] = total
    fd, tmp = tempfile.mkstemp(dir=str(FILE.parent), prefix=".bag.")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(out, f, indent=2, sort_keys=True)
        os.replace(tmp, FILE)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def add(item, n=1):
    items = load()
    items[item] = min(MAX_EACH, items.get(item, 0) + n)
    _save(items)


def take(item):
    """Use one `item`. False if you don't have one."""
    items = load()
    if items.get(item, 0) < 1:
        return False
    items[item] -= 1
    _save(items)
    return True


def draw(n=1, rng=random):
    """`n` items won from a battle, each drawn by its chance: battle items (Rare
    Candy 0.01%) and the rarer finds in items.py (evolution stones 0.05% each)."""
    import battle
    import items as finds
    ids = [i[0] for i in battle.ITEMS] + list(finds.FINDS)
    weights = [i[3] for i in battle.ITEMS] + [f[3] for f in finds.FINDS.values()]
    won = rng.choices(ids, weights=weights, k=n)
    for item in won:
        add(item)
    return won


# -- candy (from releasing duplicates; levels up any Pokemon) --------------------
MAX_CANDY = 99999


def candy():
    v = _raw().get("candy", 0)
    return v if isinstance(v, int) and 0 <= v <= MAX_CANDY else 0


def add_candy(n):
    _save(load(), min(MAX_CANDY, candy() + max(0, int(n))))


def take_candy(n):
    """Spend `n` candy. False if you don't have that many."""
    have = candy()
    if have < n:
        return False
    _save(load(), have - n)
    return True
