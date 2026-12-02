"""Daily challenges: three a day, for bonus trainer XP.

Each day's three are picked from the date (everyone gets the same ones), from:
  * catch N Pokemon of a type          ("Catch 3 Water types")
  * catch a Pokemon from a region      ("Catch something from Johto")
  * catch N Pokemon
  * catch a species you've never caught
  * win a battle
Progress comes from your catches (pokemon.log) and battles (battles.log).

Turning the clock forward to get more challenges doesn't work:
  * Before awarding anything, the real time is checked online (the Date header
    of a request to github.com, which poketerm's update check already talks to).
    If this computer's clock is ahead, nothing is awarded, and catches stamped
    in the "future" don't count.
  * The latest time poketerm has seen is remembered: if the clock goes back
    after a jump forward, challenges pause until real time catches up.
  * Each day's rewards can be claimed once, in date order.
Offline, rewards still work for up to OFFLINE_GRACE_DAYS after the last online
check, then wait until poketerm can check the time again.
"""
import email.utils
import hashlib
import json
import os
import random
import tempfile
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

APP = Path.home() / ".local/share/poketerm"
STATE = APP / "daily.json"
TIME_URL = "https://github.com"
CLOCK_SLACK = timedelta(minutes=10)     # small differences between clocks are fine
OFFLINE_GRACE_DAYS = 2
TRUST_FOR = timedelta(minutes=30)       # re-check the real time at most this often
REGIONS = ["Kanto", "Johto", "Hoenn", "Sinnoh", "Unova", "Kalos", "Alola", "Galar"]
TYPES = ["normal", "fire", "water", "electric", "grass", "ice", "fighting", "poison", "ground",
         "flying", "psychic", "bug", "rock", "ghost", "dragon", "dark", "steel", "fairy"]
COMMON_TYPES = ["normal", "water", "grass", "bug", "fire", "poison", "flying", "psychic", "rock", "ground"]
ALL_DONE_BONUS = 100


# -- the day's challenges ------------------------------------------------------
def challenges(day):
    """The three challenges for `day` (a date): [{id, kind, text, target, xp, ...}]."""
    rng = random.Random(f"poketerm-daily-{day.isoformat()}")
    kinds = rng.sample(["type", "region", "count", "new", "battle"], 3)
    out = []
    for n, kind in enumerate(kinds):
        c = {"id": f"{day.isoformat()}-{n}", "kind": kind}
        if kind == "type":
            t = rng.choice(COMMON_TYPES if rng.random() < .7 else TYPES)
            c["target"] = 3 if t in COMMON_TYPES else 1
            c["type"] = t
            c["text"] = f"Catch {c['target']} {t.title()}-type Pokemon" if c["target"] > 1 \
                else f"Catch a {t.title()}-type Pokemon"
            c["xp"] = 75 if c["target"] > 1 else 100
        elif kind == "region":
            g = rng.randint(1, 8)
            c.update(target=1, gen=g, text=f"Catch something from {REGIONS[g - 1]}", xp=75)
        elif kind == "count":
            c["target"] = rng.choice([4, 5, 6])
            c.update(text=f"Catch {c['target']} Pokemon", xp=50)
        elif kind == "new":
            c.update(target=1, text="Catch a Pokemon you've never caught before", xp=100)
        else:
            c.update(target=1, text="Win a battle", xp=75)
        out.append(c)
    return out


def _gen_of(name):
    for g in range(1, 9):
        try:
            if name in (APP / f"gen_files/gen{g}_list.txt").read_text().split():
                return g
        except OSError:
            pass
    return None


def _types_of(name):
    import battle
    return battle.types_of(name)


def _local(iso):
    try:
        t = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None
    return t.astimezone() if t.tzinfo else t.astimezone()


def progress(day, now=None):
    """{challenge id: count done} for `day`, counting only catches and battles
    that happened on that day and not after `now` (the checked real time)."""
    import collection
    caught, seen_before = [], set()
    for e in collection._events():
        p = e.get("pokemon") or {}
        if e.get("e") == "legacy":
            seen_before.add(p.get("name"))
        if e.get("e") != "caught" or not isinstance(p.get("name"), str):
            continue
        t = _local(p.get("caught_at"))
        if t is None:
            continue
        if t.date() < day:
            seen_before.add(p["name"])
        elif t.date() == day and (now is None or t <= now + CLOCK_SLACK):
            caught.append(p["name"])
    wins = 0
    try:
        import battle_record
        for b in battle_record.history():
            t = _local(b.get("time"))
            if b.get("won") and t and t.date() == day and (now is None or t <= now + CLOCK_SLACK):
                wins += 1
    except Exception:
        pass
    done = {}
    for c in challenges(day):
        if c["kind"] == "type":
            n = sum(1 for name in caught if c["type"] in _types_of(name))
        elif c["kind"] == "region":
            n = sum(1 for name in caught if _gen_of(name) == c["gen"])
        elif c["kind"] == "count":
            n = len(caught)
        elif c["kind"] == "new":
            n = len({name for name in caught if name not in seen_before})
        else:
            n = wins
        done[c["id"]] = min(n, c["target"])
    return done


# -- the clock -------------------------------------------------------------------
def _load():
    try:
        data = json.loads(STATE.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(state):
    APP.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(APP), prefix=".daily.")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(state, f, indent=2, sort_keys=True)
        os.replace(tmp, STATE)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def network_time(timeout=3):
    """The real time, from a web server's Date header (None when offline, or
    when POKETERM_OFFLINE is set - e.g. for tests - so no rewards are given)."""
    if os.environ.get("POKETERM_OFFLINE"):
        return None
    try:
        req = urllib.request.Request(TIME_URL, method="HEAD", headers={"User-Agent": "poketerm"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            stamp = r.headers.get("Date")
        return email.utils.parsedate_to_datetime(stamp).astimezone() if stamp else None
    except Exception:
        return None


def check_clock(state, now=None, online=network_time):
    """(trusted time or None, problem or None). Updates `state`'s records."""
    now = now or datetime.now().astimezone()
    high = _local(state.get("high_water"))
    if high and now < high - CLOCK_SLACK:
        return None, (f"Your computer's clock went backwards. Daily challenges pause until it's "
                      f"{high.strftime('%-d %b, %-I:%M%p').lower()} again.")
    last = _local(state.get("last_checked"))
    real = None
    if last is None or now - last > TRUST_FOR or now < last:
        real = online()
        if real is not None:
            state["last_checked"] = now.isoformat(timespec="seconds")
            state["last_real"] = real.isoformat(timespec="seconds")
    else:
        # Checked recently: the real time now is the real time then, plus the time since.
        real = _local(state.get("last_real")) + (now - last) if state.get("last_real") else None
    if real is not None:
        if now > real + CLOCK_SLACK:
            return None, "Your computer's clock is ahead of the real time, so daily challenges are paused."
        state["high_water"] = max(now, high or now).isoformat(timespec="seconds")
        return now, None
    last_real = _local(state.get("last_real"))
    if last_real is None:
        return None, "Daily challenge rewards need one online check of the time first."
    if now - last_real > timedelta(days=OFFLINE_GRACE_DAYS):
        return None, "Go online so poketerm can check the time, then your rewards will arrive."
    state["high_water"] = max(now, high or now).isoformat(timespec="seconds")
    return now, None


# -- rewards ---------------------------------------------------------------------
def claim(online=network_time, now=None):
    """Award XP for today's finished challenges (once each). Returns
    (newly finished challenge texts, XP awarded, problem or None)."""
    state = _load()
    trusted, problem = check_clock(state, now, online)
    if problem:
        _save(state)
        return [], 0, problem
    today = trusted.date()
    claimed = state.get("claimed", {})
    if any(d > today.isoformat() for d in claimed):
        _save(state)
        return [], 0, "Today's challenges were already claimed on an earlier visit."
    mine = set(claimed.get(today.isoformat(), []))
    done = progress(today, trusted)
    new, xp = [], 0
    for c in challenges(today):
        if c["id"] not in mine and done[c["id"]] >= c["target"]:
            mine.add(c["id"])
            new.append(c["text"])
            xp += c["xp"]
    if new and len(mine) == 3:
        xp += ALL_DONE_BONUS
    if new:
        claimed = {d: v for d, v in claimed.items() if d >= (today - timedelta(days=7)).isoformat()}
        claimed[today.isoformat()] = sorted(mine)
        state["claimed"] = claimed
        try:
            import trainer
            trainer.add_xp(xp)
        except Exception:
            pass
    _save(state)
    return new, xp, None


def ready(now=None):
    """True if one of today's challenges looks finished but isn't claimed yet (by
    this computer's clock, without going online) - i.e. a claim is worth running."""
    try:
        today = (now or datetime.now().astimezone()).date()
        claimed = set(_load().get("claimed", {}).get(today.isoformat(), []))
        done = progress(today)
        return any(done[c["id"]] >= c["target"] and c["id"] not in claimed for c in challenges(today))
    except Exception:
        return True                       # not sure: let claim() decide


def status(now=None, online=network_time):
    """Everything the Daily page shows."""
    state = _load()
    trusted, problem = check_clock(state, now, online)
    _save(state)
    today = (trusted or datetime.now().astimezone()).date()
    done = progress(today, trusted)
    claimed = set(state.get("claimed", {}).get(today.isoformat(), []))
    items = [dict(c, done=done[c["id"]], claimed=c["id"] in claimed) for c in challenges(today)]
    reset = datetime.combine(today + timedelta(days=1), datetime.min.time()).astimezone()
    return {"day": today, "items": items, "problem": problem, "reset": reset}


if __name__ == "__main__":
    # `python3 daily.py claim` - run by poketerm in the background after a catch.
    import sys
    if sys.argv[1:] == ["claim"]:
        try:
            claim()
        except Exception:
            pass
