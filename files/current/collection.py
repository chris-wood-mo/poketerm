"""Your individual Pokemon: when each was caught, its nature, who caught it,
and every trainer it has belonged to.

pokedex.txt stays the source of truth for *how many* of each Pokemon you have
(it's tamper-checked, and poketerm writes it on every catch). This module keeps
the story of each one in pokemon.log, an append-only list of events:

    caught     a new Pokemon (date and time, nature, catch number, you as trainer)
    legacy     one you had before poketerm 1.0 (no date or place known)
    sent       one that left in a trade (with the trade it left in)
    received   one that arrived in a trade (with its whole history)
    returned   one that came back because a trade was cancelled
    released   one that no longer appears in your Pokedex (e.g. poketerm --remove)
    renamed    you gave one a nickname (or cleared it)
    favourite  you marked one as a favourite (or unmarked it): favourites can't be traded
    exp        its experience after a battle (its level comes from this; everything starts at Lv. 1)
    moves      the moves it knows (it starts with its base moves; the trainer chooses as it learns more)

Replaying the events gives the Pokemon you have now. reconcile() makes that
agree with pokedex.txt: missing ones are added as "legacy" (so Pokemon from
older versions just appear, with unknown dates), and extra ones are released
(legacy ones first). So the details can never drift from the real counts, even
after a crash or a manual repair.
"""
import fcntl
import json
import os
import random
import re
import shutil
from datetime import datetime
from pathlib import Path

APP_DIR = Path.home() / ".local/share/poketerm"
LOG = APP_DIR / "pokemon.log"
EVOLVING = APP_DIR / "evolving.json"     # an evolution being saved (see evolution.py)
LOG_LOCK = APP_DIR / "pokemon.log.lock"

NATURES = [
    "Hardy", "Lonely", "Brave", "Adamant", "Naughty", "Bold", "Docile", "Relaxed", "Impish",
    "Lax", "Timid", "Hasty", "Serious", "Jolly", "Naive", "Modest", "Mild", "Quiet", "Bashful",
    "Rash", "Calm", "Gentle", "Sassy", "Careful", "Quirky",
]
MAX_HISTORY = 20
MAX_EXP = 2_000_000          # more than any growth rate needs for Level 100
MOVE_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_NICKNAME = 12
NICKNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .'-]{0,11}$")
ID_RE = re.compile(r"^[0-9a-f]{16}$")
TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?([+-]\d{2}:\d{2}|Z)?$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def new_id():
    return os.urandom(8).hex()          # what secrets.token_hex does, without loading secrets (~7 ms)


def _clean_name(value, limit=16):
    if not isinstance(value, str):
        return "Trainer"
    text = "".join(ch for ch in value if ch.isprintable() and ch not in "\x1b\u009b")
    return re.sub(r"\s+", " ", text).strip()[:limit] or "Trainer"


# ---------------------------------------------------------------------------
# The event log
# ---------------------------------------------------------------------------
class _log_lock:
    """Held while appending to the log, and for the whole of a compaction, so a
    catch can never be written into a log that is being rewritten."""

    def __enter__(self):
        APP_DIR.mkdir(parents=True, exist_ok=True)
        self._fh = open(LOG_LOCK, "a+")
        fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        try:
            fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()


def _append(*events):
    """Append events. Each line is far below the size the OS writes atomically,
    so terminals catching at the same time never interleave lines."""
    data = "".join(json.dumps(e, separators=(",", ":"), sort_keys=True) + "\n" for e in events)
    with _log_lock():
        fd = os.open(str(LOG), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, data.encode())
        finally:
            os.close(fd)


# -- compaction ----------------------------------------------------------------
COMPACT_AT = 256 * 1024          # bytes: below this the log is left alone (~1,500 lines)
ORIGINS = ("caught", "legacy", "received", "returned")


def compacted(events):
    """The same history in fewer lines: each Pokemon you still have becomes one
    line holding its current state (nickname, favourite, level, moves...), and
    every catch is kept - even of Pokemon since released or traded away - with
    the line saying it left, because catch history and daily challenges count
    catches. Everything in between (each level gained, each rename...) goes."""
    have = _replay(events)
    first, caught_event, left = {}, {}, {}
    for i, e in enumerate(events):
        pid, kind = e["id"], e["e"]
        if kind in ORIGINS and pid not in first:
            first[pid] = i
        if kind == "caught" and pid not in caught_event:
            caught_event[pid] = e
        if kind in ("sent", "released"):
            left[pid] = e
        elif kind in ORIGINS:
            left.pop(pid, None)
    out = []
    for pid in sorted(first, key=first.get):
        if pid in have:
            kind = "caught" if pid in caught_event else events[first[pid]]["e"]
            if kind == "returned":
                kind = "received"
            out.append({"e": kind, "id": pid, "pokemon": {k: v for k, v in have[pid].items() if k != "id"}})
        elif pid in caught_event:                     # caught, then released or traded away
            out.append(caught_event[pid])
            out.append(left.get(pid) or {"e": "released", "id": pid, "at": now()})
    return out


def maybe_compact(force=False):
    """Compact the log when it has grown big and compacting would at least halve
    it. The previous log is kept as pokemon.log.before-compact. Returns True if
    it compacted."""
    try:
        if not force and LOG.stat().st_size < COMPACT_AT:
            return False
    except FileNotFoundError:
        return False
    with _log_lock():
        lines = LOG.read_text(errors="replace").splitlines()
        events = _events()
        new = compacted(events)
        if not force and len(new) * 2 > len(lines):
            return False
        text = "".join(json.dumps(e, separators=(",", ":"), sort_keys=True) + "\n" for e in new)
        backup = LOG.with_name(LOG.name + ".before-compact")
        import tempfile                     # only for the rare compaction
        fd, tmp = tempfile.mkstemp(dir=str(APP_DIR), prefix=".pokemon.log.")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o644)
            shutil.copy2(LOG, backup)                 # keep the old log, just in case
            os.replace(tmp, LOG)                      # one atomic swap: readers see old or new, never neither
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    return True


def _events():
    try:
        lines = LOG.read_text(errors="replace").splitlines()
    except FileNotFoundError:
        return []
    out = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue                    # a torn or damaged line: skip it, keep the rest
        if isinstance(e, dict) and isinstance(e.get("e"), str) and isinstance(e.get("id"), str):
            out.append(e)
    return out


def ivs_for(pid):
    """IVs for one of your Pokemon caught before IVs were recorded: random-looking
    (0-31 per stat, like any catch) but always the same for that Pokemon, worked
    out from its id, so nothing needs saving and it never changes."""
    digest = __import__("hashlib").sha256(f"poketerm-ivs:{pid}".encode()).digest()
    return {s: digest[i] % 32 for i, s in enumerate(STATS)}


MAX_FRIENDSHIP = 255
GENDERS = ("male", "female")
EV_MAX, EV_TOTAL = 252, 510


def _species(name):
    try:
        import battle
        return battle.species(name)
    except Exception:
        return {"gender_rate": 4, "happiness": 70, "abilities": []}


def gender_for(pid, name, rng=None):
    """A Pokemon's gender from its species' ratio (PokeAPI gender_rate: -1
    genderless, else eighths female). With rng: random (a new catch); without:
    worked out from its id, so a Pokemon from before genders keeps the same one."""
    rate = _species(name).get("gender_rate", 4)
    if rate is None or rate < 0:
        return None
    roll = rng.randrange(8) if rng else __import__("hashlib").sha256(f"poketerm-gender:{pid}".encode()).digest()[0] % 8
    return "female" if roll < rate else "male"


def ability_for(pid, name, rng=None):
    """One of its species' normal abilities (as in the games, a 50/50 pick when
    there are two). Without rng: from its id, the same every time."""
    choices = _species(name).get("abilities") or []
    if not choices:
        return None
    roll = rng.randrange(len(choices)) if rng else __import__("hashlib").sha256(f"poketerm-ability:{pid}".encode()).digest()[0]
    return choices[roll % len(choices)]


def clean_evs(evs):
    """EVs as stored: up to 252 per stat and 510 in all (as in the games)."""
    if not isinstance(evs, dict):
        return {}
    out, total = {}, 0
    for s in STATS:
        v = evs.get(s)
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            v = min(v, EV_MAX, EV_TOTAL - total)
            if v > 0:
                out[s] = v
                total += v
    return out


def _your_name():
    """Your trainer name, or None before you've chosen one (it's "None" until then)."""
    try:
        name = json.loads((APP_DIR / "trainer.json").read_text()).get("name")
    except (OSError, ValueError, AttributeError):
        return None
    return _clean_name(name) if isinstance(name, str) and name.strip() and name != "None" else None


def _fill(rec, pid, you=None):
    """Gender, ability and friendship for a Pokemon from before they existed, and
    its trainer: one you caught before you'd chosen your name is yours."""
    name = rec.get("name", "")
    if rec.get("original_trainer") in (None, "None") and not rec.get("history") and not rec.get("legacy"):
        rec["original_trainer"] = you
    if rec.get("gender") not in GENDERS:
        # None too: one from before genders, or traded from a poketerm before 1.1, gets its
        # own (from its id, so it never changes). A genderless species stays None.
        rec["gender"] = gender_for(pid, name)
    if not isinstance(rec.get("ability"), str):
        rec["ability"] = ability_for(pid, name)
    f = rec.get("friendship")
    if not (isinstance(f, int) and not isinstance(f, bool) and 0 <= f <= MAX_FRIENDSHIP):
        rec["friendship"] = _species(name).get("happiness", 70)
    rec["evs"] = clean_evs(rec.get("evs"))
    if rec.get("held") is not None and not (isinstance(rec.get("held"), str) and MOVE_RE.match(rec["held"])):
        rec["held"] = None
    return rec


def _replay(events):
    """{id: record} of the Pokemon you have now, in the order you got them."""
    have = {}
    you = _your_name()
    for e in events:
        kind, pid = e["e"], e["id"]
        if kind in ("caught", "legacy", "received", "returned"):
            rec = e.get("pokemon")
            if isinstance(rec, dict):
                have[pid] = dict(rec, id=pid)
                if not isinstance(rec.get("ivs"), dict):
                    have[pid]["ivs"] = ivs_for(pid)          # from before IVs: its own, not perfect ones
                _fill(have[pid], pid, you)
        elif kind in ("sent", "released"):
            have.pop(pid, None)
        elif kind == "renamed" and pid in have:
            have[pid]["nickname"] = clean_nickname(e.get("nickname"))
        elif kind == "favourite" and pid in have:
            have[pid]["favourite"] = bool(e.get("on"))
        elif (kind == "evolved" and pid in have and isinstance(e.get("to"), str) and NAME_RE.match(e["to"])
              and have[pid].get("name") == e.get("from")):
            old_choices = _species(e["from"]).get("abilities") or []
            slot = old_choices.index(have[pid].get("ability")) if have[pid].get("ability") in old_choices else 0
            new_choices = _species(e["to"]).get("abilities") or []
            have[pid]["name"] = e["to"]
            if new_choices:                                   # its ability keeps its slot, as in the games
                have[pid]["ability"] = new_choices[min(slot, len(new_choices) - 1)]
            have[pid]["evolutions"] = (list(have[pid].get("evolutions") or [])
                                       + [{"from": e["from"], "to": e["to"], "date": str(e.get("at", ""))[:10]}])[-10:]
        elif kind == "held" and pid in have:
            item = e.get("item")
            have[pid]["held"] = item if isinstance(item, str) and MOVE_RE.match(item) else None
        elif kind == "growth" and pid in have:
            if "evs" in e:
                have[pid]["evs"] = clean_evs(e.get("evs"))
            f = e.get("friendship")
            if isinstance(f, int) and not isinstance(f, bool):
                have[pid]["friendship"] = max(0, min(MAX_FRIENDSHIP, f))
        elif kind == "ribbon" and pid in have and e.get("ribbon") in RIBBONS:
            have[pid]["ribbons"] = (list(have[pid].get("ribbons") or []) + [_ribbon(e)])[-MAX_RIBBONS:]
        elif kind == "moves" and pid in have:
            moves = e.get("moves")
            if (isinstance(moves, list) and 1 <= len(moves) <= 4
                    and all(isinstance(m, str) and MOVE_RE.match(m) for m in moves)):
                have[pid]["moves"] = list(moves)
        elif kind == "exp" and pid in have:
            exp = e.get("exp")
            if isinstance(exp, int) and not isinstance(exp, bool) and 0 <= exp <= MAX_EXP:
                have[pid]["exp"] = exp
    return have


def clean_nickname(value):
    """A nickname, or None: letters, numbers, spaces and . ' - only, up to 12."""
    if not isinstance(value, str):
        return None
    value = re.sub(r"\s+", " ", value).strip()
    return value if NICKNAME_RE.match(value) else None


def _counts_from_pokedex():
    counts = {}
    try:
        text = (APP_DIR / "pokedex.txt").read_text()
    except FileNotFoundError:
        return counts
    for line in text.splitlines():
        m = re.match(r"^(\S+)( \(shiny\))? (\d+)$", line.strip())
        if m:
            key = (m.group(1), bool(m.group(2)))
            counts[key] = counts.get(key, 0) + int(m.group(3))
    return counts


# ---------------------------------------------------------------------------
# Recording catches
# ---------------------------------------------------------------------------
STATS = ["hp", "attack", "defense", "special-attack", "special-defense", "speed"]


def _start_exp(name):
    """Experience for a new catch: an evolved Pokemon starts at the level its
    evolution happens (Ivysaur 16, Dragonite 55), others at Level 1 - but never
    above what your gym badges allow (gyms.catch_level_cap: Lv 10 with no
    badges, up to no limit with all 8), so strong Pokemon have to be earned."""
    try:
        import battle
        import gyms
        if gyms.is_legendary(name):
            level = 55                  # legendaries are found strong, as in the games (they may not obey yet)
        else:
            level = min(int(battle.evolution_data().get("start_level", {}).get(name, 1)), gyms.catch_level_cap())
        return battle.exp_for_level(level, battle.growth_rate(name)) if 1 < level <= 100 else 0
    except Exception:
        return 0                        # no battle data: Level 1, as before


def record_catch(name, shiny, trainer, caught_at=None, level=None):
    """Record a new catch (called by poketerm for every Pokemon caught).
    Returns the new Pokemon's record."""
    events = _events()
    caught_before = sum(1 for e in events
                        if e["e"] == "caught" and isinstance(e.get("pokemon"), dict) and e["pokemon"].get("name") == name)
    # Older catches aren't in the log; the Pokedex count (which already
    # includes this catch) tells us how many of this kind you had.
    counts = _counts_from_pokedex()
    had = counts.get((name, False), 0) + counts.get((name, True), 0) - 1
    pid = new_id()
    rec = {
        "name": name, "shiny": bool(shiny), "caught_at": caught_at or now(),
        "nature": random.choice(NATURES), "catch_no": max(caught_before, had) + 1,
        "original_trainer": _clean_name(trainer) if isinstance(trainer, str) and trainer not in ("", "None") else None,
        "history": [],
        "met_level": level if isinstance(level, int) and not isinstance(level, bool) and 0 <= level <= 1000 else None,
        "ivs": {s: random.randint(0, 31) for s in STATS},     # hidden 0-31 per stat, as in the games
        "exp": _start_exp(name),
        "gender": gender_for(None, name, random), "ability": ability_for(None, name, random),
        "friendship": _species(name).get("happiness", 70), "held": None, "evs": {},
    }
    _append({"e": "caught", "id": pid, "pokemon": rec})
    return dict(rec, id=pid)


# ---------------------------------------------------------------------------
# Reading (and keeping in step with the Pokedex)
# ---------------------------------------------------------------------------
def _evolving_kinds():
    """The two kinds ((name, shiny), before and after) of an evolution that was
    being saved when poketerm stopped, if any."""
    try:
        data = json.loads(EVOLVING.read_text())
        kinds = {(data["from"][0], bool(data["from"][1])), (data["to"][0], bool(data["to"][1]))}
        if isinstance(data.get("extra"), dict) and data["extra"].get("name"):      # Nincada's Shedinja
            kinds.add((data["extra"]["name"], bool(data["to"][1])))
        return kinds
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return set()


def reconcile():
    """Make the recorded Pokemon match the Pokedex counts and return them all.
    Call with the Pokedex lock held when changing anything else at the same time."""
    events = _events()
    have = _replay(events)
    counts = _counts_from_pokedex()
    by_kind = {}
    for rec in have.values():
        by_kind.setdefault((rec.get("name"), bool(rec.get("shiny"))), []).append(rec)
    fixes = []
    pending = _evolving_kinds()
    for key in set(counts) | set(by_kind):
        if key in pending:
            continue                    # an evolution is being saved: evolution.recover() finishes it
        want, recs = counts.get(key, 0), by_kind.get(key, [])
        if len(recs) < want:                              # from before 1.0, or a missed record
            for _ in range(want - len(recs)):
                pid = new_id()
                fixes.append({"e": "legacy", "id": pid, "pokemon": {
                    "name": key[0], "shiny": key[1], "caught_at": None, "nature": None,
                    "catch_no": None, "original_trainer": None, "history": [], "legacy": True}})
        elif len(recs) > want:                            # removed outside poketerm's knowledge
            extra = sorted(recs, key=lambda r: (not r.get("legacy"), bool(r.get("favourite")), r.get("caught_at") or ""))
            for rec in extra[: len(recs) - want]:
                fixes.append({"e": "released", "id": rec["id"], "at": now()})
    if fixes:
        _append(*fixes)
        have = _replay(events + fixes)
    return list(have.values())


def of_kind(name, shiny=None):
    """Your Pokemon of one kind (both normal and shiny unless `shiny` is given),
    oldest catch first, with unknown dates (legacy) first."""
    recs = [r for r in reconcile() if r.get("name") == name and (shiny is None or bool(r.get("shiny")) == shiny)]
    return sorted(recs, key=lambda r: (r.get("caught_at") is not None, r.get("caught_at") or ""))


def get(pid):
    return _replay(_events()).get(pid)


# ---------------------------------------------------------------------------
# Trading (called by trade_store with the Pokedex lock held)
# ---------------------------------------------------------------------------
def can_trade(rec):
    """Whether this Pokemon can go in a trade. ♥ favourites stay with you, and
    so do Pokemon you got in a trade: only ones you caught can be traded."""
    return not rec.get("favourite") and not rec.get("history")


def choose(pid, name, shiny):
    """The Pokemon that will go in a trade (nothing is changed yet). If `pid`
    isn't one we have (e.g. its record was lost), the oldest of that kind that
    can be traded goes."""
    have = {r["id"]: r for r in reconcile()}    # every Pokemon in the Pokedex, even ones without a record yet
    rec = have.get(pid) if pid else None
    title = name.replace('-', ' ').title()
    if rec and rec.get("favourite"):
        raise FavouriteError(f"That {title} is one of your favourites, so it can't be "
                             f"traded. Unmark it in the Pokedex first.")
    if rec and rec.get("history"):
        raise FavouriteError(f"That {title} came to you in a trade, so it can't be traded again.")
    if not rec or rec.get("name") != name or bool(rec.get("shiny")) != bool(shiny):
        kind = [r for r in have.values() if r.get("name") == name and bool(r.get("shiny")) == bool(shiny)]
        same = sorted((r for r in kind if can_trade(r)),
                      key=lambda r: (r.get("caught_at") is not None, r.get("caught_at") or ""))
        rec = same[0] if same else None
        if rec is None and kind:
            if all(r.get("favourite") for r in kind):
                raise FavouriteError(f"All your {title} are favourites, so none can be "
                                     f"traded. Unmark one in the Pokedex first.")
            raise FavouriteError(f"None of your {title} can be traded: ♥ favourites and Pokemon "
                                 f"you got in trades stay with you.")
    return rec


class FavouriteError(Exception):
    """A trade tried to send a Pokemon that stays with you: a ♥ favourite, or
    one you got in a trade (see can_trade)."""


def set_nickname(pid, nickname):
    """Name one of your Pokemon (an empty name clears it). Returns the name kept."""
    clean = clean_nickname(nickname) if nickname else None
    if nickname and not clean:
        raise ValueError("Nicknames can use letters, numbers, spaces and . ' - (up to 12).")
    _append({"e": "renamed", "id": pid, "nickname": clean, "at": now()})
    return clean


def set_favourite(pid, on):
    _append({"e": "favourite", "id": pid, "on": bool(on), "at": now()})


def set_moves(pid, moves):
    """Save the moves a Pokemon knows (after it learns one, or the trainer changes them)."""
    if ID_RE.match(str(pid)) and 1 <= len(moves) <= 4 and all(MOVE_RE.match(m) for m in moves):
        _append({"e": "moves", "id": pid, "moves": list(moves), "at": now()})


def _known_item(item):
    try:
        import items, battle
        return item in items.FINDS or item in battle.ITEM_IDS
    except Exception:
        return False


def set_held(pid, item):
    """Give a Pokemon an item to hold (None: take it back)."""
    if ID_RE.match(str(pid)) and (item is None or _known_item(item)):
        _append({"e": "held", "id": pid, "item": item, "at": now()})


def set_growth(changes):
    """Save EVs and friendship after a battle or a level-up: {id: {"evs", "friendship"}}."""
    events = []
    for pid, c in changes.items():
        if ID_RE.match(str(pid)):
            e = {"e": "growth", "id": pid, "at": now()}
            if "evs" in c:
                e["evs"] = clean_evs(c["evs"])
            if isinstance(c.get("friendship"), int):
                e["friendship"] = max(0, min(MAX_FRIENDSHIP, c["friendship"]))
            events.append(e)
    if events:
        _append(*events)


def received_in(trade_id):
    """Your Pokemon that arrived in this trade (its record), or None."""
    pid = next((e["id"] for e in reversed(_events()) if e["e"] == "received" and e.get("trade_id") == trade_id), None)
    return _replay(_events()).get(pid) if pid else None


def set_exp(changes):
    """Save the experience Pokemon earned in a battle: {pokemon id: new total}."""
    events = [{"e": "exp", "id": pid, "exp": int(exp), "at": now()}
              for pid, exp in changes.items() if ID_RE.match(str(pid)) and 0 <= int(exp) <= MAX_EXP]
    if events:
        _append(*events)


def mark_sent(rec, trade_id, to_trainer):
    """Record that this Pokemon left in a trade."""
    if rec and rec.get("id"):
        _append({"e": "sent", "id": rec["id"], "trade_id": trade_id, "to": _clean_name(to_trainer), "at": now()})


def unsend(rec, trade_id):
    """A trade was cancelled: the Pokemon comes back exactly as it was."""
    if rec and isinstance(rec, dict) and rec.get("id"):
        pokemon = {k: v for k, v in rec.items() if k != "id"}
        _append({"e": "returned", "id": rec["id"], "trade_id": trade_id, "pokemon": pokemon, "at": now()})


def receive(details, name, shiny, trade_id, from_trainer, me):
    """Add a Pokemon received in a trade, keeping its story and adding this trade."""
    rec = clean_details(details, name, shiny) or {
        "name": name, "shiny": bool(shiny), "caught_at": None, "nature": None, "catch_no": None,
        "original_trainer": None, "history": [], "legacy": True}
    rec["history"] = (rec.get("history") or [])[-(MAX_HISTORY - 1):] + [
        {"from": _clean_name(from_trainer), "to": _clean_name(me), "date": now()[:10]}]
    pid = details.get("id") if isinstance(details, dict) and ID_RE.match(str(details.get("id", ""))) else new_id()
    if pid in _replay(_events()):
        pid = new_id()                  # never let an incoming id overwrite one we have
    _append({"e": "received", "id": pid, "trade_id": trade_id, "pokemon": rec, "at": now()})
    return dict(rec, id=pid)


# ---------------------------------------------------------------------------
# Ribbons
# ---------------------------------------------------------------------------
RIBBONS = {"champion"}          # the Champion Ribbon: in the team that entered the Hall of Fame
MAX_RIBBONS = 50


def _ribbon(e):
    """A ribbon as stored: {kind, date, run, trainer}, every field checked."""
    date_ = e.get("date") if isinstance(e.get("date"), str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", e.get("date")) else None
    run = e.get("run") if isinstance(e.get("run"), int) and not isinstance(e.get("run"), bool) and 0 < e["run"] < 10**6 else None
    return {"kind": e.get("kind") or e.get("ribbon"), "date": date_, "run": run,
            "trainer": _clean_name(e["trainer"]) if isinstance(e.get("trainer"), str) else None}


def add_ribbon(pids, kind, run, trainer):
    """Give each of these Pokemon a ribbon (e.g. "champion" for the Hall of Fame team)."""
    today = now()[:10]
    _append(*({"e": "ribbon", "id": pid, "ribbon": kind, "kind": kind, "date": today, "run": run,
               "trainer": trainer, "at": now()} for pid in pids if pid))


def ribbon_count(rec, kind="champion"):
    return sum(1 for r in rec.get("ribbons") or [] if r.get("kind") == kind)


def for_trade(rec):
    """The details of one of your Pokemon to send to the other trainer."""
    if not rec:
        return None
    keep = ("name", "shiny", "caught_at", "nature", "catch_no", "original_trainer", "history", "legacy",
            "nickname", "met_level", "ribbons", "ivs", "evolutions", "gender", "ability", "held", "evs")
    out = {k: rec.get(k) for k in keep if k in rec}
    out["id"] = rec.get("id")
    return out


def clean_details(details, name, shiny):
    """Details from another trainer, checked field by field. Anything unexpected
    is dropped (never trusted), and it must be the Pokemon being traded."""
    if not isinstance(details, dict):
        return None
    if details.get("name") != name or bool(details.get("shiny")) != bool(shiny) or not NAME_RE.match(name):
        return None
    caught = details.get("caught_at")
    nature = details.get("nature")
    num = details.get("catch_no")
    ot = details.get("original_trainer")
    history = []
    for h in details.get("history") or []:
        if isinstance(h, dict) and DATE_RE.match(str(h.get("date", ""))):
            history.append({"from": _clean_name(h.get("from")), "to": _clean_name(h.get("to")), "date": h["date"]})
    return {
        "name": name, "shiny": bool(shiny),
        "caught_at": caught if isinstance(caught, str) and TIME_RE.match(caught) else None,
        "nature": nature if nature in NATURES else None,
        "catch_no": num if isinstance(num, int) and not isinstance(num, bool) and 0 < num < 10**7 else None,
        "original_trainer": _clean_name(ot) if isinstance(ot, str) and ot.strip() and ot != "None" else None,
        "history": history[-MAX_HISTORY:],
        "legacy": bool(details.get("legacy")) and not caught,
        "nickname": clean_nickname(details.get("nickname")),
        "exp": (details["exp"] if isinstance(details.get("exp"), int) and not isinstance(details.get("exp"), bool)
                and 0 <= details["exp"] <= MAX_EXP else 0),
        # Checked properly against what it can learn when it battles (battle.valid_moves)
        "moves": (list(details["moves"]) if isinstance(details.get("moves"), list) and 1 <= len(details["moves"]) <= 4
                  and all(isinstance(m, str) and MOVE_RE.match(m) for m in details["moves"]) else None),
        "met_level": (details["met_level"] if isinstance(details.get("met_level"), int)
                      and not isinstance(details.get("met_level"), bool) and 0 <= details["met_level"] <= 1000 else None),
        "gender": details.get("gender") if details.get("gender") in GENDERS else None,
        "ability": (details["ability"] if isinstance(details.get("ability"), str)
                    and details["ability"] in (_species(name).get("abilities") or []) else None),
        "held": (details["held"] if isinstance(details.get("held"), str) and _known_item(details["held"]) else None),
        "evs": clean_evs(details.get("evs")),
        "ivs": ({s: details["ivs"][s] for s in STATS} if isinstance(details.get("ivs"), dict) and all(
            isinstance(details["ivs"].get(s), int) and not isinstance(details["ivs"].get(s), bool)
            and 0 <= details["ivs"][s] <= 31 for s in STATS) else None),
        "evolutions": [{"from": h["from"], "to": h["to"], "date": h.get("date") if isinstance(h.get("date"), str)
                        and re.fullmatch(r"\d{4}-\d{2}-\d{2}", h.get("date")) else None}
                       for h in (details.get("evolutions") if isinstance(details.get("evolutions"), list) else [])
                       if isinstance(h, dict) and isinstance(h.get("from"), str) and NAME_RE.match(h["from"])
                       and isinstance(h.get("to"), str) and NAME_RE.match(h["to"])][-10:],
        # Ribbons stay with a Pokemon for life, as in the games (checked like everything else).
        "ribbons": [_ribbon(r) for r in (details.get("ribbons") if isinstance(details.get("ribbons"), list) else [])
                    if isinstance(r, dict) and r.get("kind") in RIBBONS][-MAX_RIBBONS:],
    }


# ---------------------------------------------------------------------------
# Words for the Pokedex
# ---------------------------------------------------------------------------
def ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def when_text(iso):
    """'25 Nov 2026, 9:41pm' from a stored time."""
    try:
        t = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None
    hour = t.hour % 12 or 12
    return f"{t.day} {t.strftime('%b %Y')}, {hour}:{t.minute:02d}{'am' if t.hour < 12 else 'pm'}"


def time_of_day(iso):
    try:
        h = datetime.fromisoformat(iso).hour
    except (TypeError, ValueError):
        return None
    return "morning" if 5 <= h < 12 else "afternoon" if h < 17 else "evening" if h < 21 else "night"


def date_text(iso_date):
    try:
        t = datetime.fromisoformat(iso_date)
    except (TypeError, ValueError):
        return str(iso_date)
    return f"{t.day} {t.strftime('%b %Y')}"


def summary(rec):
    """One line about one Pokemon, e.g. 'Jolly · caught 25 Nov 2026 by Ash'."""
    if not rec:
        return ""
    nick = f'"{rec["nickname"]}" ' if rec.get("nickname") else ""
    heart = "♥ " if rec.get("favourite") else ""
    if rec.get("legacy") and not rec.get("caught_at"):
        return f"{heart}{nick}Caught before poketerm 1.0".replace('" C', '" · c')
    parts = [f"{heart}{nick}".strip()] if (heart or nick) else []
    if rec.get("nature"):
        parts.append(rec["nature"])
    when = rec.get("caught_at")
    if when:
        t = when_text(when)
        parts.append(f"caught {t.split(',')[0]}" if t else "caught")
    if rec.get("original_trainer"):
        parts.append(f"by {rec['original_trainer']}")
    return " · ".join(parts).replace("· by", "by") or "Details unknown"


def display_name(rec, species):
    """'Sparky (Pikachu)' if it has a nickname, else 'Pikachu'."""
    pretty = species.replace("-", " ").title()
    return f"{rec['nickname']} ({pretty})" if rec and rec.get("nickname") else pretty
