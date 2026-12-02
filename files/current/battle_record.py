"""Your battle history and what battles earn.

Every finished battle is one JSON line in ~/.local/share/poketerm/battles.log.
The win/loss record, battle achievements and the daily XP allowance are all
worked out from it.
"""
import json
import os
from datetime import date, datetime
from pathlib import Path

LOG = Path.home() / ".local/share/poketerm/battles.log"
XP = {("trainer", True): 100, ("trainer", False): 30, ("practice", True): 25, ("practice", False): 5,
      ("gym", True): 200, ("gym", False): 10, ("elite", True): 300, ("elite", False): 10}
KINDS = ("trainer", "practice", "gym", "elite")
XP_BATTLES_PER_DAY = 10          # only this many battles a day earn trainer XP (no farming)


def history():
    """Every battle, oldest first."""
    try:
        lines = LOG.read_text().splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    out = []
    for line in lines:
        try:
            b = json.loads(line)
        except ValueError:
            continue
        if isinstance(b, dict) and b.get("kind") in KINDS:
            out.append(b)
    return out


def record():
    """{"wins", "losses", "practice_wins", "practice_losses"}."""
    r = {"wins": 0, "losses": 0, "practice_wins": 0, "practice_losses": 0}
    for b in history():
        if b["kind"] not in ("trainer", "practice"):
            continue                       # gyms and the Elite Four are tracked as badges
        key = ("practice_" if b["kind"] == "practice" else "") + ("wins" if b.get("won") else "losses")
        r[key] += 1
    return r


PENDING = Path.home() / ".local/share/poketerm/battle_in_progress.json"   # a battle that hasn't ended yet


def begin(kind, opponent, size, gym=None, their_size=None):
    """A battle has started. Until it ends (done), leaving poketerm - Ctrl+C,
    closing the window - counts as losing it: see left_battle."""
    try:
        PENDING.parent.mkdir(parents=True, exist_ok=True)
        PENDING.write_text(json.dumps({"kind": kind, "opponent": str(opponent)[:24], "size": int(size),
                                       "gym": gym, "their_size": their_size}))
    except OSError:
        pass


def done():
    """The battle ended properly (its result is recorded)."""
    try:
        PENDING.unlink()
    except OSError:
        pass


def left_battle():
    """A battle you left before it ended counts as a loss, as forfeiting does (no
    trainer XP, and it uses up one of the day's XP battles); leaving the Elite
    Four sends the challenge back to the start, as losing does. Returns what
    the battle was ({"kind", "opponent", ...}), or None if there wasn't one."""
    try:
        b = json.loads(PENDING.read_text())
    except (OSError, ValueError):
        return None
    done()                                         # counted once, whatever happens next
    if not isinstance(b, dict) or b.get("kind") not in KINDS:
        return None
    gym = b.get("gym") if isinstance(b.get("gym"), int) else None
    their = b.get("their_size") if isinstance(b.get("their_size"), int) else None
    save(b["kind"], b.get("opponent", "?"), int(b.get("size") or 1), False, forfeit=True, gym=gym, their_size=their)
    if b["kind"] == "elite" and gym is not None:
        try:
            import gyms
            gyms.elite_result(gym, False)
        except Exception:
            pass
    return b


def xp_battles_left():
    """How many more battles today earn trainer XP (forfeits use one up too)."""
    today = date.today().isoformat()
    used = sum(1 for b in history() if b.get("date") == today and (b.get("xp", 0) > 0 or b.get("forfeit")))
    return max(0, XP_BATTLES_PER_DAY - used)


def save(kind, opponent, size, won, flawless=False, underdog=False, clutch=False, forfeit=False, gym=None,
         their_size=None):
    """Add a finished battle to the history. Returns the trainer XP it earned.
    Forfeiting earns none, but still uses up one of the day's XP battles, so
    forfeiting a battle you're losing can't be turned into XP."""
    today = date.today().isoformat()
    counted = XP_BATTLES_PER_DAY - xp_battles_left()
    xp = XP[(kind, bool(won))] if counted < XP_BATTLES_PER_DAY and not forfeit else 0
    entry = {"date": today, "time": datetime.now().astimezone().isoformat(timespec="seconds"),
             "kind": kind, "opponent": str(opponent)[:24], "size": int(size), "won": bool(won),
             "flawless": bool(flawless), "underdog": bool(underdog), "clutch": bool(clutch),
             "forfeit": bool(forfeit), "xp": xp}
    if gym is not None:
        entry["gym"] = int(gym)
    entry["their_size"] = int(their_size if their_size is not None else size)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(LOG), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, (json.dumps(entry, sort_keys=True) + "\n").encode())
    finally:
        os.close(fd)
    if xp:
        try:
            import trainer
            trainer.add_xp(xp)
        except Exception:
            pass                       # XP must never get in the way of a battle
    return xp


def highest_level():
    """The highest level any of your Pokemon has reached."""
    try:
        import battle
        import collection
        return max((battle.level_for_exp(int(r.get("exp") or 0), battle.growth_rate(r["name"]))
                    for r in collection.reconcile()), default=1)
    except Exception:
        return 1
