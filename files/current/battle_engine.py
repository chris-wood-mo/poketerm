"""The battle engine: one battle between two trainers, turn by turn, following
the main-series games' rules (Generation 8 where they differ between games).

battle.py has the data and the Pokemon (Fighter); this is the battle itself:
turn order, moves, abilities, held items, weather and terrain, the effects
that last on each side (screens, entry hazards...), switching and experience.

Everything random uses the battle's own random number generator (self.rng),
so the same seed and choices always give the same battle: that is what keeps
two computers in a network battle in step (see state_hash).
"""
import hashlib
import json
import math

import battle as B

WEATHER_BY = {"rain": "made it rain!", "sun": "turned the sunlight harsh!", "sand": "whipped up a sandstorm!",
              "hail": "made it hail!", "snow": "made it snow!"}
WEATHER_START = {"rain": "It started to rain!", "sun": "The sunlight turned harsh!", "sand": "A sandstorm kicked up!",
                 "hail": "It started to hail!", "snow": "It started to snow!"}
WEATHER_END = {"rain": "The rain stopped.", "sun": "The harsh sunlight faded.", "sand": "The sandstorm subsided.",
               "hail": "The hail stopped.", "snow": "The snow stopped."}
WEATHER_MOVES = {"rain-dance": "rain", "sunny-day": "sun", "sandstorm": "sand", "hail": "hail", "snowscape": "snow"}
WEATHER_ABILITIES = {"drizzle": "rain", "drought": "sun", "sand-stream": "sand", "snow-warning": "hail"}
TERRAINS = {"electric-terrain": "electric", "grassy-terrain": "grassy", "misty-terrain": "misty",
            "psychic-terrain": "psychic"}
# Abilities a Mold Breaker attacker ignores (the target's defensive ones)
BREAKABLE = {"levitate", "sturdy", "wonder-guard", "water-absorb", "volt-absorb", "flash-fire", "lightning-rod",
             "storm-drain", "sap-sipper", "motor-drive", "dry-skin", "soundproof", "bulletproof", "thick-fat",
             "heatproof", "fluffy", "filter", "solid-rock", "multiscale", "marvel-scale", "fur-coat", "ice-scales",
             "clear-body", "white-smoke", "hyper-cutter", "keen-eye", "big-pecks", "inner-focus", "own-tempo",
             "oblivious", "limber", "insomnia", "vital-spirit", "immunity", "water-veil", "magma-armor", "leaf-guard",
             "sweet-veil", "shield-dust", "battle-armor", "shell-armor", "sand-veil", "snow-cloak", "tangled-feet",
             "unaware", "simple", "contrary", "damp", "suction-cups", "sticky-hold", "overcoat", "flower-veil",
             "aroma-veil", "water-bubble", "punk-rock"}
STATUS_IMMUNE = {"limber": {"paralysis"}, "insomnia": {"sleep"}, "vital-spirit": {"sleep"}, "sweet-veil": {"sleep"},
                 "immunity": {"poison", "toxic"}, "water-veil": {"burn"}, "water-bubble": {"burn"},
                 "magma-armor": {"freeze"}, "comatose": {"sleep", "poison", "toxic", "burn", "paralysis", "freeze"}}
ABSORB = {"water-absorb": ("water", "heal"), "volt-absorb": ("electric", "heal"), "dry-skin": ("water", "heal"),
          "flash-fire": ("fire", "flash"), "lightning-rod": ("electric", "special-attack"),
          "storm-drain": ("water", "special-attack"), "sap-sipper": ("grass", "attack"), "motor-drive": ("electric", "speed")}
PINCH = {"overgrow": "grass", "blaze": "fire", "torrent": "water", "swarm": "bug"}
ATE = {"pixilate": "fairy", "refrigerate": "ice", "aerilate": "flying", "galvanize": "electric"}
TYPE_ITEMS = {"metal-coat": "steel"}
RECOIL_FIXED = {"double-edge", "brave-bird", "flare-blitz", "wood-hammer", "head-smash", "volt-tackle",
                "take-down", "submission", "wild-charge", "head-charge", "light-of-ruin", "wave-crash"}
LOCK_MOVES = {"thrash", "outrage", "petal-dance", "raging-fury"}
ROLLOUT = {"rollout", "ice-ball"}
DOUBLES_ONLY = {"helping-hand", "follow-me", "rage-powder", "after-you", "ally-switch", "aromatic-mist", "coaching",
                "magnetic-flux", "gear-up", "decorate", "quash", "spotlight", "hold-hands", "wide-guard"}
CALLS = {"metronome", "copycat", "mirror-move", "sleep-talk", "assist", "nature-power"}
NO_CALL = {"metronome", "copycat", "mirror-move", "sleep-talk", "assist", "nature-power", "protect", "detect",
           "endure", "transform", "struggle", "bide", "focus-punch", "counter", "mirror-coat", "sketch", "mimic"}
FORCE_SWITCH = {"roar", "whirlwind", "dragon-tail", "circle-throw"}
SELF_SWITCH = {"u-turn", "volt-switch", "flip-turn", "parting-shot", "teleport", "baton-pass"}
GRAVITY_BANNED = {"fly", "bounce", "high-jump-kick", "jump-kick", "magnet-rise", "splash", "sky-drop", "telekinesis",
                  "flying-press"}
TRAPPING_MOVES = {"mean-look", "block", "spider-web"}
SCREENS = {"reflect": "physical", "light-screen": "special", "aurora-veil": "both"}


class Battle:
    """A battle between two sides. Choices are ("move", i), ("switch", i) or ("item", code)."""

    def __init__(self, trainer_a, team_a, trainer_b, team_b, seed, trainer_battle=True, gains=(0, 1)):
        if not team_a or not team_b:
            raise B.BattleError("Both trainers need a team.")
        self.sides = [B.Side(trainer_a, team_a), B.Side(trainer_b, team_b)]
        self.trainer_battle = trainer_battle
        self.gains = set(gains)     # which sides' Pokemon earn experience (not the computer's)
        for s in (0, 1):
            self.sides[s].current.fought.add(self.sides[1 - s].active)
        self.rng = B.random.Random(seed)
        self.turn = 0
        self.log = []
        self.views = []             # what the screen showed as each log line happened
        self.winner = None          # 0 or 1 when the battle ends
        self.forfeit = None
        self.started = False
        self.weather, self.weather_turns = None, 0
        self.terrain, self.terrain_turns = None, 0
        self.trick_room = self.gravity = self.magic_room = self.wonder_room = 0   # turns left
        self.water_sport = self.mud_sport = 0
        # Effects on each side: screens, Safeguard, Mist, Tailwind, entry hazards...
        self.side_fx = [{}, {}]
        self.future = [None, None]          # Future Sight: [turns, damage] landing on that side
        self.wish = [None, None]            # Wish: [turns, HP] for that side
        self.pending = [None, None]         # U-turn, Baton Pass...: the side switches before the next turn
        self.healing_wish = [False, False]
        self.choices = [None, None]         # this turn's choices (Sucker Punch, Focus Punch...)
        self.last_used = None               # the last move used by anyone (Copycat)
        self.echoed = 0                     # Echoed Voice used turn after turn
        self.fairy_lock = 0
        self._queue = None                  # sides still to act this turn (None: between turns)
        self._actors = [None, None]         # the Pokemon that chose each side's action this turn

    # -- what each side may do now --------------------------------------------------
    def needs_switch(self, s):
        """True if side `s` must send out a new Pokemon before the next turn
        (it fainted, or a move like U-turn or Baton Pass switches it out)."""
        side = self.sides[s]
        if side.lost or self.winner is not None:
            return False
        if self.pending[s] is not None and side.can_switch_to():
            return True                 # U-turn, Baton Pass...: straight away, mid-turn
        if self._queue is not None:
            return False                # fainted mid-turn: replaced when the turn is over
        return side.current.fainted

    def forced(self, s):
        """The move side `s` must use this turn (the second turn of a two-turn
        move, recharging, Thrash, Rollout, Uproar, Bide), or None."""
        if self.needs_switch(s):
            return None
        f = self.sides[s].current
        for idx in (f.charging, f.recharging, f.lock_idx):
            if idx is not None:
                return ("move", idx)
        if f.bide:
            return ("move", f.bide[2])
        return None

    def move_problem(self, s, i):
        """Why side `s` can't choose its move `i` right now, in plain words (or None)."""
        f = self.sides[s].current
        if not (0 <= i < len(f.moves)):
            return None
        name = f.moves[i]
        title = B.pretty(name)
        if f.pp[i] <= 0:
            return f"There's no PP left for {title}!"
        if f.taunt and B.moves_data().get(name, {}).get("class") == "status":
            return f"{f.short} can't use {title} after the taunt!"
        if f.encore and f.encore_idx is not None and i != f.encore_idx:
            return f"{f.short} must use {B.pretty(f.moves[f.encore_idx])} (Encore)!"
        if f.disable and i == f.disable_idx:
            return f"{title} is disabled!"
        if f.torment and name == f.last_move:
            return f"{f.short} can't use the same move twice in a row (Torment)!"
        if self.gravity and name in GRAVITY_BANNED:
            return f"{title} can't be used because of Gravity!"
        if not self._can_choose(s, f, i):
            return f"{title} is sealed by Imprison!"
        return None

    def _can_choose(self, s, f, i):
        name = f.moves[i]
        mv = B.moves_data().get(name, {})
        if f.taunt and mv.get("class") == "status":
            return False
        if f.encore and f.encore_idx is not None and i != f.encore_idx:
            return False
        if f.disable and i == f.disable_idx:
            return False
        if f.torment and name == f.last_move:
            return False
        if self.gravity and name in GRAVITY_BANNED:
            return False
        foe = self.sides[1 - s].current
        if getattr(foe, "imprisoning", False) and name in foe.moves:
            return False
        return True

    def trapped(self, s):
        """True if side `s`'s Pokemon can't switch out (Fire Spin, Mean Look, Ingrain, Shadow Tag...)."""
        f, foe = self.sides[s].current, self.sides[1 - s].current
        if "ghost" in f.types:
            return False                       # Ghosts can always escape (since Gen 6)
        if f.bound or f.trapped or f.ingrain or f.octolock or self.fairy_lock:
            return True
        fa = self._ability(foe)
        if fa == "shadow-tag" and self._ability(f) != "shadow-tag":
            return True
        if fa == "arena-trap" and self._grounded(f):
            return True
        if fa == "magnet-pull" and "steel" in f.types:
            return True
        return False

    def valid_choices(self, s):
        side = self.sides[s]
        if self.needs_switch(s):
            return [("switch", i) for i in side.can_switch_to()]
        forced = self.forced(s)
        if forced:
            return [forced]
        f = side.current
        moves = [("move", i) for i, left in enumerate(f.pp) if left > 0 and self._can_choose(s, f, i)]
        switches = [] if self.trapped(s) else [("switch", i) for i in side.can_switch_to()]
        return (moves or [("move", -1)]) + switches   # -1: Struggle

    def check(self, s, choice):
        choice = tuple(choice)
        if choice[0] == "item" and not self.needs_switch(s) and self.forced(s) is None:
            code = choice[1]
            if isinstance(code, int) and 0 <= code < len(B.ITEM_IDS) * 10:
                item, target = B.item_from_code(code)
                team = self.sides[s].team
                if target < len(team) and B.item_usable(item, team[target]) is None \
                        and (item not in B.X_ITEMS or target == self.sides[s].active):
                    return
            raise B.BattleError("That item can't be used like that.")
        if choice not in self.valid_choices(s):
            raise B.BattleError("That choice isn't possible right now.")

    # -- the log --------------------------------------------------------------------
    def say(self, text):
        self.log.append(text)
        self.views.append(self.view())

    def _landed(self, user):
        """A move's damage has landed: the screen shows it with the move's own
        "X used Tackle!" message (the target flashes and its HP drains straight
        after the attack, as in the games), not with whatever is said next."""
        mark = f"{user.label} used "
        for u in range(len(self.log) - 1, -1, -1):
            if self.log[u].startswith(mark):
                for k in range(u, len(self.views)):
                    self.views[k] = self.view()
                return

    def view(self):
        """Both sides as the screen shows them right now."""
        out = []
        for sd in self.sides:
            f = sd.current
            out.append({"trainer": sd.trainer, "label": f.short, "name": f.name, "level": f.level,
                        "hp": f.hp, "max_hp": f.max_hp, "status": f.status, "shiny": f.shiny,
                        "alive": sum(not x.fainted for x in sd.team), "size": len(sd.team),
                        # The party's Poke Balls: greyed only once "... fainted!" has been said
                        "balls": ["out" if x.fainted_said else "status" if x.status else "ok" for x in sd.team],
                        "gender": f.gender, "weather": self._weather(), "terrain": self.terrain,
                        "out": f.fainted_said})     # fainted (not just at 0 HP): off the screen
        return out

    # -- switching ------------------------------------------------------------------
    def replace_fainted(self, choices):
        """Both sides' switches before the next turn (choices: {side: index}):
        after a faint, or a move like U-turn or Baton Pass."""
        self.start()
        for s, i in sorted(choices.items()):
            self.check(s, ("switch", i))
            kind, self.pending[s] = self.pending[s], None
            self._switch(s, i, kind=kind)
        if self._queue is not None:
            self._run_queue()           # the rest of the turn (after a U-turn...)

    def give_up(self, s):
        self.forfeit = s
        self.winner = 1 - s
        self.say(f"{self.sides[s].trainer} forfeited the battle.")

    def _side_of(self, f):
        return next(i for i in (0, 1) if f in self.sides[i].team)

    def start(self):
        """The battle's first moment: both lead Pokemon's abilities on entry
        (Intimidate, Drizzle...). Call it after the "sent out" lines; the first
        turn calls it anyway."""
        if self.started:
            return
        self.started = True
        for s in self._speed_order():
            self._on_entry(s)

    def _switch(self, s, i, kind=None):
        side = self.sides[s]
        old = side.current
        passed = None
        if kind == "baton-pass" and not old.fainted:
            passed = {"stages": dict(old.stages), "substitute": old.substitute, "confused": old.confused,
                      "seeded": old.seeded, "focus_energy": old.focus_energy, "aqua_ring": old.aqua_ring,
                      "ingrain": old.ingrain, "cursed": old.cursed, "perish": old.perish}
        if not old.fainted:
            self.say(f"{side.trainer} withdrew {old.short}.")
            ab = self._ability(old)
            if ab == "natural-cure" and old.status:
                old.status, old.toxic_n = None, 0
            if ab == "regenerator":
                old.hp = min(old.max_hp, old.hp + old.max_hp // 3)
        # Anyone it had trapped is freed
        for f in self.sides[1 - s].team:
            if f.bound_by and f.bound_by[0] == s:
                f.bound, f.bound_by = 0, None
        old.reset_volatile()
        if old.status == "toxic":
            old.toxic_n = 0
        side.active = i
        new = side.current
        new.entered = self.turn
        self.say(f"{side.trainer} sent out {new.short} (Lv. {new.level})!")
        new.fought.add(self.sides[1 - s].active)
        self.sides[1 - s].current.fought.add(i)
        if passed:
            for k, v in passed.items():
                setattr(new, k, v) if k != "stages" else new.stages.update(v)
        if self.healing_wish[s] and not new.fainted:
            self.healing_wish[s] = False
            new.hp, new.status, new.toxic_n = new.max_hp, None, 0
            self.say(f"The healing wish came true for {new.label}!")
        self._entry_hazards(s, new)
        if not new.fainted and self.started:
            self._on_entry(s)

    def _entry_hazards(self, s, f):
        fx = self.side_fx[s]
        if f.fainted or self._item(f) == "heavy-duty-boots":
            return
        if fx.get("stealth-rock"):
            mult = B.effectiveness("rock", f.types)
            self._lose(f, int(f.max_hp * mult / 8), f"Pointed stones dug into {f.label}!", indirect=True)
        if self._grounded(f):
            layers = fx.get("spikes", 0)
            if layers:
                self._lose(f, f.max_hp // {1: 8, 2: 6, 3: 4}[layers], f"{f.label} is hurt by the spikes!", indirect=True)
            tox = fx.get("toxic-spikes", 0)
            if tox:
                if "poison" in f.types:
                    fx["toxic-spikes"] = 0
                    self.say(f"{f.label} absorbed the poison spikes!")
                elif not f.status and "steel" not in f.types:
                    self._inflict(f, "toxic" if tox >= 2 else "poison", from_move=False)
            if fx.get("sticky-web"):
                self.say(f"{f.label} was caught in a sticky web!")
                self._boost(f, [["speed", -1]], source=self.sides[1 - s].current)
        if f.hp <= 0 and not f.fainted_said:
            self._fainted(f)

    def _on_entry(self, s):
        """Abilities that act as a Pokemon comes out."""
        f, foe = self.sides[s].current, self.sides[1 - s].current
        if f.fainted:
            return
        ab = self._ability(f)
        if ab in WEATHER_ABILITIES:
            self._set_weather(WEATHER_ABILITIES[ab], f.label)
        elif ab == "intimidate" and not foe.fainted:
            self.say(f"{f.label} intimidates {foe.label}!")
            if self._ability(foe) in ("inner-focus", "own-tempo", "oblivious", "scrappy"):
                self.say(f"{foe.label}'s {B.pretty_ability(self._ability(foe))} kept it from being intimidated!")
            elif foe.substitute:
                self.say("But it failed!")
            else:
                self._boost(foe, [["attack", -1]], source=f)
        elif ab == "download" and not foe.fainted:
            raise_stat = "attack" if foe.stats["defense"] < foe.stats["special-defense"] else "special-attack"
            self._boost(f, [[raise_stat, 1]])
        elif ab == "pressure":
            self.say(f"{f.label} is exerting its pressure!")
        elif ab in ("mold-breaker", "teravolt", "turboblaze"):
            self.say(f"{f.label} breaks the mold!")
        elif ab == "unnerve":
            self.say(f"{self.sides[1 - s].trainer}'s team is too nervous to eat berries!")
        elif ab == "trace" and not foe.fainted and self._ability(foe) not in ("trace", None, "multitype"):
            f.ability = foe.ability
            self.say(f"{f.label} traced {foe.label}'s {B.pretty_ability(foe.ability)}!")
            self._on_entry(s)
        elif ab == "frisk" and foe.item:
            self.say(f"{f.label} frisked {foe.label} and found its {B.item_name(foe.item)}!")
        elif ab == "anticipation" and any(B.effectiveness(B.moves_data().get(m, {}).get("type", "normal"), f.types) > 1
                                          for m in foe.moves):
            self.say(f"{f.label} shuddered!")
        elif ab == "forewarn" and foe.moves:
            strongest = max(foe.moves, key=lambda m: B.moves_data().get(m, {}).get("power") or 0)
            self.say(f"{f.label}'s Forewarn alerted it to {B.pretty(strongest)}!")
        elif ab == "air-lock" or ab == "cloud-nine":
            self.say("The effects of the weather disappeared.")

    # -- helpers ----------------------------------------------------------------------
    def _ability(self, f, attacker=None):
        """`f`'s ability as it works right now: none if suppressed (Gastro Acid),
        and none of its defensive ones against a Mold Breaker attacker."""
        if f.ability_off or not f.ability:
            return None
        if attacker is not None and attacker is not f and attacker.ability in ("mold-breaker", "teravolt", "turboblaze") \
                and not attacker.ability_off and f.ability in BREAKABLE:
            return None
        return f.ability

    def _item(self, f):
        return None if (self.magic_room or self._ability(f) == "klutz") else f.item

    def _weather(self):
        """The weather in effect (none while a Cloud Nine or Air Lock Pokemon is out)."""
        if self.weather and not any(self._ability(sd.current) in ("cloud-nine", "air-lock")
                                    for sd in self.sides if not sd.current.fainted):
            return self.weather
        return None

    def _grounded(self, f, attacker=None):
        """On the ground: hit by Ground moves, Spikes and terrains (not a Flying
        type, or one with Levitate or Magnet Rise - unless Gravity, Ingrain or
        Smack Down brought it down)."""
        if self.gravity or f.ingrain or f.grounded:
            return True
        if "flying" in f.types and not f.roosting:
            return False
        return self._ability(f, attacker) != "levitate" and not f.magnet_rise

    def _speed(self, f):
        s = self._side_of(f)
        v = f.stats["speed"] * B.stage_multiplier(f.stages["speed"])
        ab = self._ability(f)
        w = self._weather()
        if f.status == "paralysis" and ab != "quick-feet":
            v *= 0.5
        if ab == "quick-feet" and f.status:
            v *= 1.5
        if (ab == "swift-swim" and w == "rain") or (ab == "chlorophyll" and w == "sun") or \
                (ab == "sand-rush" and w == "sand") or (ab == "slush-rush" and w in ("hail", "snow")):
            v *= 2
        if ab == "unburden" and f.item_used and not f.item:
            v *= 2
        if ab == "slow-start" and self.turn - f.entered <= 5:
            v *= 0.5
        if self.side_fx[s].get("tailwind"):
            v *= 2
        return v

    def _speed_order(self):
        """Side numbers, fastest first (slowest first under Trick Room; ties: a coin flip)."""
        keys = []
        for s in (0, 1):
            v = self._speed(self.sides[s].current)
            keys.append((-v if self.trick_room else v, self.rng.random(), s))
        return [s for *_, s in sorted(keys, reverse=True)]

    def _lose(self, f, amount, text, indirect=False):
        """`f` loses HP (from something other than a move's damage)."""
        if amount <= 0 or f.fainted or f.hp <= 0:
            return
        if indirect and self._ability(f) == "magic-guard":
            return
        f.hp = max(0, f.hp - max(1, amount))
        self.say(text)

    def _heal(self, f, amount, text=None):
        if f.fainted or f.hp >= f.max_hp or amount <= 0:
            return False
        f.hp = min(f.max_hp, f.hp + amount)
        if text:
            self.say(text)
        return True

    def _set_weather(self, kind, by=None):
        if self.weather == kind:
            return False
        self.weather, self.weather_turns = kind, 5
        self.say(f"{by} {WEATHER_BY[kind]}" if by else WEATHER_START[kind])
        return True

    def _eff(self, move_type, target, user=None, name=""):
        """Type effectiveness, with the games' exceptions (Scrappy and Foresight
        let Normal and Fighting moves hit Ghosts; grounded Flying types...)."""
        types = list(target.types)
        if target.roosting and "flying" in types:
            types.remove("flying")
        if user is not None and move_type in ("normal", "fighting") and "ghost" in types and \
                (self._ability(user) == "scrappy" or target.foresight):
            types.remove("ghost")
        if move_type == "ground" and "flying" in types and (self.gravity or target.ingrain or target.grounded):
            types.remove("flying")
        mult = B.effectiveness(move_type, types)
        if name == "freeze-dry" and "water" in types:
            mult *= 4
        if target.tar_shot and move_type == "fire":
            mult *= 2
        return mult

    # -- a turn -------------------------------------------------------------------------
    def play_turn(self, choice_a, choice_b):
        """Run one turn. Returns the lines to show for it."""
        start = len(self.log)
        if self.winner is not None:
            return []
        self.start()
        choices = [tuple(choice_a), tuple(choice_b)]
        for s in (0, 1):
            self.check(s, choices[s])
        self.choices = choices
        self.turn += 1
        for s in (0, 1):
            f = self.sides[s].current
            f.flinched = f.protected = f.endure = f.moved = f.magic_coat = False
            f.hit_this_turn = None
            f.roosting = f.electrified = False
        # Focus Punch: the user tightens its focus before anyone moves
        for s in (0, 1):
            k, idx = choices[s]
            if k == "move" and idx >= 0 and self.sides[s].current.moves[idx] == "focus-punch":
                self.say(f"{self.sides[s].current.label} is tightening its focus!")
        # Switches and items first (the faster first), then moves by priority and
        # Speed (Trick Room: the slower first; ties: a coin flip)
        order = []
        for s in (0, 1):
            kind, idx = choices[s]
            f = self.sides[s].current
            speed = -self._speed(f) if self.trick_room else self._speed(f)
            if kind in ("switch", "item"):
                order.append((100, self._speed(f), self.rng.random(), s))
            else:
                order.append((self._priority(f, idx), speed, self.rng.random(), s))
        order.sort(reverse=True)
        self._actors = [sd.current for sd in self.sides]
        self._queue = [s for *_, s in order]
        self._run_queue()
        return self.log[start:]

    def _run_queue(self):
        """Each side's action this turn, in order, then the end of the turn. It
        stops early when a move like U-turn switches its user out: the trainer
        chooses who comes in (needs_switch), and replace_fainted carries on."""
        while self._queue:
            if self.winner is not None:
                break
            s = self._queue.pop(0)
            kind, idx = self.choices[s]
            if kind == "switch":
                self._switch(s, idx)
            elif kind == "item":
                self._use_item(s, *B.item_from_code(idx))
            elif self.sides[s].current is self._actors[s] and not self.sides[s].current.fainted:
                self._use_move(s, idx)  # (one dragged in by Roar doesn't move this turn)
            self.sides[s].current.moved = True
            self._faint_check()
            self._check_end()
            if self.winner is None and any(self.needs_switch(x) for x in (0, 1)):
                return
        self._queue = None
        self.pending = [None, None]
        if self.winner is None:
            self._end_of_turn()
            self._faint_check()
            self._check_end()

    def _priority(self, f, idx):
        name = "struggle" if idx < 0 else f.moves[idx]
        return self._move_priority(f, name, B.STRUGGLE if idx < 0 else B.moves_data()[name])

    def _move_priority(self, f, name, mv):
        """A move's priority, with Prankster, Gale Wings, Triage and Grassy Glide."""
        p = mv["priority"]
        ab = self._ability(f)
        if ab == "prankster" and mv["class"] == "status":
            p += 1
        if ab == "gale-wings" and mv["type"] == "flying" and f.hp == f.max_hp:
            p += 1
        if ab == "triage" and name in B.HEALING:
            p += 3
        if name == "grassy-glide" and self.terrain == "grassy" and self._grounded(f):
            p += 1
        return p

    def _use_item(self, s, item, target):
        side = self.sides[s]
        f = side.team[target]
        name = B.ITEM_NAMES[item]
        self.say(f"{side.trainer} used a {name} on {f.short}.")
        if item in ("potion", "super-potion", "hyper-potion", "max-potion", "full-restore"):
            amount = {"potion": 20, "super-potion": 60, "hyper-potion": 120}.get(item, f.max_hp)
            healed = min(amount, f.max_hp - f.hp)
            f.hp += healed
            if healed:
                self.say(f"{f.label} regained {healed} HP!")
        if item in ("full-heal", "full-restore"):
            if f.status or f.confused:
                f.status, f.confused, f.toxic_n = None, 0, 0
                self.say(f"{f.label} was cured!")
        if item in ("revive", "max-revive"):
            f.hp = f.max_hp if item == "max-revive" else max(1, f.max_hp // 2)
            f.status, f.toxic_n = None, 0
            f.fainted_said = False
            self.say(f"{f.label} was revived!")
        if item in B.X_ITEMS:
            self._boost(f, [[B.X_ITEMS[item], 2]])
            if f.friendship < 200:
                f.friendship += 1               # as in the games: it likes being helped

    def _check_end(self):
        for s in (0, 1):
            if self.sides[s].lost and self.winner is None:
                self.winner = 1 - s
                self.say(f"{self.sides[1 - s].trainer} won the battle!")

    # -- before a move -------------------------------------------------------------------
    def _can_act(self, f, name):
        if f.flinched:
            self.say(f"{f.label} flinched and couldn't move!")
            if self._ability(f) == "steadfast":
                self._boost(f, [["speed", 1]])
            return False
        if self._ability(f) == "truant" and f.loafing:
            f.loafing = False
            self.say(f"{f.label} is loafing around!")
            return False
        if f.status == "sleep":
            if f.sleep_turns > 0:                       # Early Bird: it wakes twice as fast
                f.sleep_turns = max(0, f.sleep_turns - (2 if self._ability(f) == "early-bird" else 1))
                self.say(f"{f.label} is fast asleep.")
                return name in ("sleep-talk", "snore")  # the only moves it can use asleep
            f.status = None
            self.say(f"{f.label} woke up!")
        if f.status == "freeze":
            thaws = name in ("flame-wheel", "sacred-fire", "flare-blitz", "fusion-flare", "scald", "steam-eruption",
                             "burn-up", "pyro-ball", "scorching-sands")
            if thaws or self.rng.random() < 0.2:
                f.status = None
                self.say(f"{f.label} thawed out!")
            else:
                self.say(f"{f.label} is frozen solid!")
                return False
        if f.status == "paralysis" and self.rng.random() < 0.25:
            self.say(f"{f.label} is paralysed! It can't move!")
            return False
        if f.confused:
            f.confused -= 1
            if f.confused == 0:
                self.say(f"{f.label} snapped out of its confusion!")
            else:
                self.say(f"{f.label} is confused!")
                if self.rng.random() < 1 / 3:
                    dmg = self._damage(f, f, 40, "physical", None, crit=False, rand=1.0)
                    f.hp = max(0, f.hp - dmg)
                    self.say("It hurt itself in its confusion!")
                    if f.fainted:
                        self._fainted(f)
                    return False
        if f.infatuated:
            foe = self.sides[1 - self._side_of(f)].current
            if foe.fainted:
                f.infatuated = False
            else:
                self.say(f"{f.label} is in love with {foe.label}!")
                if self.rng.random() < 0.5:
                    self.say(f"{f.label} is immobilized by love!")
                    return False
        return True

    def _use_move(self, s, idx, checked=False):
        """Use move `idx` (its choice for the turn). checked: the can-it-move
        checks have already run (a disobedient Pokemon using another move)."""
        side = self.sides[s]
        user = side.current
        name = "struggle" if idx < 0 else user.moves[idx]
        if user.recharging is not None and not checked:     # after Hyper Beam and the like
            user.recharging, user.protect_streak = None, 0
            self.say(f"{user.label} must recharge!")
            return
        continuing = (idx >= 0 and idx in (user.charging, user.lock_idx)) or (user.bide is not None)
        if not checked and not self._can_act(user, name):
            # Being unable to move ends a charge, Thrash, Rollout, Uproar and Bide
            user.charging, user.hidden, user.protect_streak = None, None, 0
            user.lock_idx, user.lock_turns, user.uproar, user.rollout, user.bide = None, 0, 0, 0, None
            user.last_failed = True
            return
        if not continuing and not checked and self._disobeys(s, user, idx):
            return
        if not continuing and idx >= 0:
            # Taunted (or Disabled) after choosing: it can't use that move after all
            mv0 = B.moves_data()[name]
            if user.taunt and mv0["class"] == "status":
                self.say(f"{user.label} can't use {B.pretty(name)} after the taunt!")
                return
            if user.disable and idx == user.disable_idx:
                self.say(f"{user.label}'s {B.pretty(name)} is disabled!")
                return
            foe = self.sides[1 - s].current
            pressure = 2 if self._ability(foe) == "pressure" and not foe.fainted and \
                B.moves_data()[name]["target"] not in ("user", "users-field", "user-and-allies", "entire-field") else 1
            user.pp[idx] = max(0, user.pp[idx] - pressure)
        if name not in B.PROTECT and name != "endure":
            user.protect_streak = 0
        if name in B.CHARGE and user.charging is None:          # turn 1 of a two-turn move
            text, hidden, stat = B.CHARGE[name]
            if name in ("solar-beam", "solar-blade") and self._weather() == "sun":
                pass                                             # in harsh sunlight: at once
            else:
                user.charging, user.hidden = idx, hidden or None
                self.say(text.format(u=user.label))
                if stat:
                    self._boost(user, [[stat, 1]])
                return
        user.charging, user.hidden = None, None
        if name != "destiny-bond":
            user.destiny_bond = False           # it lasts until the user's next move
        else:
            if user.last_move == "destiny-bond" and not user.last_failed:
                self.say(f"{user.label} used {B.pretty(name)}!")
                self.say("But it failed!")              # not twice in a row (Generation 7 on)
                user.last_move, user.last_failed = name, True
                return
        user.grudge = False
        self.say(f"{user.label} used {B.pretty(name)}!")
        self._execute(s, name, idx)
        if self._ability(user) == "truant":
            user.loafing = True                 # it loafs around next turn
        user.last_move = name
        if name not in CALLS:
            self.last_used = name

    def _disobeys(self, s, user, idx):
        """The games' obedience check, for a Pokemon above the level it obeys you
        at. True if it disobeyed (its turn is used up)."""
        if user.level <= user.obey or idx < 0:
            return False
        if self.rng.random() * (user.level + user.obey) < user.obey:
            return False                                   # it listened this time
        roll = self.rng.random()
        others = [i for i, left in enumerate(user.pp) if left > 0 and i != idx]
        if roll < 0.25 and others:
            other = others[self.rng.randint(0, len(others) - 1)]
            self.say(f"{user.label} won't obey!")
            self._use_move(s, other, checked=True)          # does its own thing instead
            return True
        if roll < 0.45 and user.status is None:
            user.status, user.sleep_turns = "sleep", self.rng.randint(1, 3)
            self.say(f"{user.label} began to nap!")
            return True
        if roll < 0.6:
            self.say(f"{user.label} won't obey!")
            dmg = min(user.hp, self._damage(user, user, 40, "physical", None, crit=False, rand=1.0))
            user.hp -= dmg
            self.say("It hurt itself in its confusion!")
            if user.fainted:
                self._fainted(user)
            return True
        loaf = ["{u} is loafing around!", "{u} won't obey!", "{u} turned away!", "{u} pretended not to notice!"]
        self.say(loaf[self.rng.randint(0, len(loaf) - 1)].format(u=user.label))
        return True

    # -- a move ----------------------------------------------------------------------------
    def _execute(self, s, name, idx):
        """A move's effect (it has been announced). Returns True if it did something."""
        side, other = self.sides[s], self.sides[1 - s]
        user, target = side.current, other.current
        mv = B.STRUGGLE if name == "struggle" else B.moves_data().get(name)
        if mv is None:
            self.say("But it failed!")
            return False
        if name in DOUBLES_ONLY:
            self.say("But it failed!")                     # only works with a partner (double battles)
            user.last_failed = True
            return False
        if name in CALLS:
            return self._call_move(s, name)
        if name == "bide":
            return self._bide(s, user, target, idx)
        if name == "snore" and user.status != "sleep":
            self.say("But it failed!")
            user.last_failed = True
            return False
        if name in ("fake-out", "first-impression") and self.turn != user.entered + 1:   # its first turn out only
            self.say("But it failed!")
            user.last_failed = True
            return False
        if name == "focus-punch" and user.hit_this_turn and user.hit_this_turn.get("damage"):
            self.say(f"{user.label} lost its focus and couldn't move!")
            return False
        if name == "sucker-punch":
            kind, tidx = self.choices[1 - s]
            tname = None if kind != "move" or tidx < 0 else target.moves[tidx]
            if target.moved or not tname or B.moves_data()[tname]["class"] == "status":
                self.say("But it failed!")
                user.last_failed = True
                return False
        if name in B.SELF_KO and any(self._ability(f, user) == "damp" for f in (user, target) if not f.fainted):
            self.say(f"{target.label}'s Damp prevents {B.pretty(name)}!")
            return False
        hits_self = mv["target"] in ("user", "users-field", "user-and-allies", "entire-field", "ally",
                                     "user-or-ally", "opponents-field")
        if target.fainted and not hits_self:
            self.say("But there was no target...")
            return False
        foe = user if hits_self else target
        move_type = self._move_type(user, name, mv)
        # Protection, being out of reach, and the target's ability
        if not hits_self:
            if target.protected and self._protects(user, target, name, mv):
                if name in ("feint", "shadow-force", "phantom-force", "hyperspace-fury"):
                    target.protected = False
                    self.say(f"{target.label} fell for the feint!")
                else:
                    self.say(f"{target.label} protected itself!")
                    if name in ("high-jump-kick", "jump-kick"):
                        self._lose(user, user.max_hp // 2, f"{user.label} kept going and crashed!")
                    return self._self_ko(user, name)
            if target.hidden and name not in B.HITS_HIDDEN.get(target.hidden, {}) and \
                    self._ability(user) != "no-guard" and self._ability(target) != "no-guard":
                self.say(f"{user.label}'s attack missed!")
                return self._self_ko(user, name)
            if mv["class"] == "status" and target.magic_coat and name not in ("roar", "whirlwind"):
                self.say(f"{target.label} bounced the {B.pretty(name)} back!")
                target, foe = user, user
            if self._blocked_by_ability(user, target, name, mv, move_type):
                return self._self_ko(user, name)
            if mv["class"] == "status" and target.substitute and name not in B.SOUND and \
                    mv["target"] not in ("all-pokemon", "entire-field") and name not in ("roar", "whirlwind", "transform"):
                self.say("But it failed!")
                return False
            if not self._hits(user, target, name, mv):
                self.say(f"{user.label}'s attack missed!")
                if name in ("high-jump-kick", "jump-kick"):
                    self._lose(user, user.max_hp // 2, f"{user.label} kept going and crashed!")
                user.rollout, user.fury_cutter, user.last_failed = 0, 0, True
                if name in ROLLOUT:
                    user.lock_idx, user.lock_turns = None, 0
                return self._self_ko(user, name)
        if mv["class"] == "status":
            done = self._status_move(s, user, foe, mv, name)
            user.last_failed = not done
            return done
        return self._attack(s, user, target, mv, name, move_type, idx)

    def _bide(self, s, user, target, idx):
        """Bide: it takes the hits for two turns, then strikes back with double
        the damage it took."""
        if user.bide is None:
            user.bide = [2, 0, max(0, idx)]          # [turns left, damage taken, move]
            self.say(f"{user.label} is storing energy!")
            return True
        user.bide[0] -= 1
        if user.bide[0] > 0:
            self.say(f"{user.label} is storing energy!")
            return True
        stored, user.bide = user.bide[1], None
        self.say(f"{user.label} unleashed its energy!")
        if not stored or target.fainted or "ghost" in target.types:
            self.say("But it failed!")
            return False
        if target.protected:
            self.say(f"{target.label} protected itself!")
            return False
        self._take_hit(user, target, stored * 2, B.moves_data()["bide"], "bide", s, 1, False)
        self._faint_check()
        return True

    def _protects(self, user, target, name, mv):
        """Does the target's Protect (or King's Shield, Quick Guard...) stop this
        move? Some punish an attacker that touches them."""
        kind = target.protected
        status = mv["class"] == "status"
        if kind == "quick-guard":
            return self._move_priority(user, name, mv) > 0
        if kind == "crafty-shield":
            return status
        if kind in ("mat-block", "kings-shield", "obstruct", "silk-trap") and status:
            return False
        if name in ("feint", "shadow-force", "phantom-force", "hyperspace-fury"):
            return True                     # (they break through: see _execute)
        if self._is_contact(name, mv) and not user.fainted:
            if kind == "kings-shield":
                self._boost(user, [["attack", -1]], source=target)
            elif kind == "obstruct":
                self._boost(user, [["defense", -2]], source=target)
            elif kind == "silk-trap":
                self._boost(user, [["speed", -1]], source=target)
            elif kind == "spiky-shield":
                self._lose(user, user.max_hp // 8, f"{user.label} was hurt by the spiky shield!", indirect=True)
            elif kind == "baneful-bunker":
                self._inflict(user, "poison", source=target, from_move=False)
            elif kind == "burning-bulwark":
                self._inflict(user, "burn", source=target, from_move=False)
        return True

    def _move_type(self, user, name, mv):
        t = mv["type"]
        ab = self._ability(user)
        if name == "weather-ball":
            t = {"rain": "water", "sun": "fire", "sand": "rock", "hail": "ice", "snow": "ice"}.get(self._weather(), "normal")
        elif name in ("judgment", "multi-attack", "techno-blast"):
            t = user.types[0]
        elif name == "hidden-power":
            t = B.hidden_power_type(user.ivs)
        elif name == "revelation-dance":
            t = user.types[0]
        elif name in ("terrain-pulse",) and self.terrain:
            t = {"electric": "electric", "grassy": "grass", "misty": "fairy", "psychic": "psychic"}[self.terrain]
        if ab in ATE and t == "normal":
            t = ATE[ab]
        if ab == "normalize":
            t = "normal"
        if user.electrified:
            t = "electric"
        return t

    def _immunity(self, user, target, name, mv, move_type):
        """Why the target can't be hit by this move - its ability (Levitate,
        Water Absorb, Soundproof...), Magnet Rise, or a Grass type against a
        powder move - or None. It only looks: nothing is said or changed."""
        ab = self._ability(target, user)
        damaging = mv["class"] != "status"
        if move_type == "ground" and damaging and name != "thousand-arrows" and "flying" not in target.types \
                and not self._grounded(target, user):
            return "levitate" if ab == "levitate" else "magnet-rise"
        if ab in ABSORB and ABSORB[ab][0] == move_type:
            return "absorb"
        if ab == "soundproof" and name in B.SOUND:
            return "soundproof"
        if ab == "bulletproof" and name in B.BALL_BOMB:
            return "bulletproof"
        if name in B.POWDER and ("grass" in target.types or ab == "overcoat"):
            return "powder"
        if ab == "wonder-guard" and damaging and name != "struggle" and self._eff(move_type, target, user, name) <= 1:
            return "wonder-guard"
        if ab in ("dazzling", "queenly-majesty") and self._move_priority(user, name, mv) > 0:
            return "dazzling"
        return None

    def _blocked_by_ability(self, user, target, name, mv, move_type):
        """The target is immune to this move (see _immunity): say so, and
        absorb it if its ability does. True if the move stops here."""
        why = self._immunity(user, target, name, mv, move_type)
        if why is None:
            return False
        ab = self._ability(target, user)
        if why == "levitate":
            self.say(f"{target.label} makes Ground moves miss with Levitate!")
        elif why == "magnet-rise":
            self.say(f"{target.label} makes Ground moves miss with Magnet Rise!")
        elif why == "absorb":
            effect = ABSORB[ab][1]
            if effect == "heal":
                if not self._heal(target, target.max_hp // 4,
                                  f"{target.label} restored HP using its {B.pretty_ability(ab)}!"):
                    self.say(f"It doesn't affect {target.label}...")
            elif effect == "flash":
                target.flash_fire = True
                self.say(f"The power of {target.label}'s Fire-type moves rose!")
            elif not self._boost(target, [[effect, 1]]):
                self.say(f"It doesn't affect {target.label}...")
        elif why in ("soundproof", "bulletproof"):
            self.say(f"{target.label}'s {B.pretty_ability(ab)} blocks the move!")
        elif why == "powder":
            self.say(f"It doesn't affect {target.label}...")
        elif why == "wonder-guard":
            self.say(f"{target.label} avoided damage with Wonder Guard!")
        else:
            self.say(f"{target.label} cannot use {B.pretty(name)}!")
        return True

    def _hits(self, user, target, name, mv):
        """The accuracy check."""
        acc = mv["accuracy"]
        w = self._weather()
        if name in ("thunder", "hurricane"):
            acc = None if w == "rain" else (50 if w == "sun" else acc)
        if name == "blizzard" and w in ("hail", "snow"):
            acc = None
        if name in ("toxic",) and "poison" in user.types:
            acc = None
        if user.lock_on or self._ability(user) == "no-guard" or self._ability(target) == "no-guard":
            user.lock_on = 0
            return True
        if acc is None:
            return True
        if mv["category"] == "ohko":
            if target.level > user.level or self._ability(target, user) == "sturdy":
                return False
            if name == "sheer-cold" and "ice" in target.types:
                return False
            return self.rng.random() * 100 < (30 + user.level - target.level)
        ev = 0 if (self._ability(user) in ("keen-eye", "unaware") or target.foresight) else target.stages["evasion"]
        acc *= B.stage_multiplier(user.stages["accuracy"] - ev, accuracy=True)
        if self.gravity:
            acc *= 5 / 3
        ua, ta = self._ability(user), self._ability(target, user)
        if ua == "compound-eyes":
            acc *= 1.3
        if ua == "hustle" and mv["class"] == "physical":
            acc *= 0.8
        if (ta == "sand-veil" and w == "sand") or (ta == "snow-cloak" and w in ("hail", "snow")):
            acc *= 0.8
        if ta == "tangled-feet" and target.confused:
            acc *= 0.5
        if target.minimized and name in ("stomp", "body-slam", "dragon-rush", "heat-crash", "heavy-slam", "flying-press"):
            return True
        return self.rng.random() * 100 < acc

    # -- damaging moves ----------------------------------------------------------------------
    def _power(self, user, target, name, mv, s, quiet=False):
        """The move's power right now (moves whose power depends on something).
        quiet: only an estimate (for the computer's choice): nothing random or said."""
        p = mv["power"] or 0
        hp_share = user.hp / user.max_hp if user.max_hp else 1
        if name in ("flail", "reversal"):
            r = math.floor(48 * user.hp / user.max_hp)
            p = 200 if r <= 1 else 150 if r <= 4 else 100 if r <= 9 else 80 if r <= 16 else 40 if r <= 32 else 20
        elif name in ("eruption", "water-spout", "dragon-energy"):
            p = max(1, math.floor(150 * hp_share))
        elif name in ("wring-out", "crush-grip"):
            p = max(1, math.floor(120 * target.hp / target.max_hp))
        elif name in ("low-kick", "grass-knot"):
            w = target.weight / 10
            p = 120 if w >= 200 else 100 if w >= 100 else 80 if w >= 50 else 60 if w >= 25 else 40 if w >= 10 else 20
        elif name in ("heavy-slam", "heat-crash"):
            r = user.weight / max(1, target.weight)
            p = 120 if r >= 5 else 100 if r >= 4 else 80 if r >= 3 else 60 if r >= 2 else 40
        elif name == "gyro-ball":
            p = min(150, math.floor(25 * self._speed(target) / max(1, self._speed(user))) + 1)
        elif name == "electro-ball":
            r = self._speed(user) / max(1, self._speed(target))
            p = 150 if r >= 4 else 120 if r >= 3 else 80 if r >= 2 else 60 if r >= 1 else 40
        elif name == "return":
            p = max(1, user.friendship * 10 // 25)
        elif name == "frustration":
            p = max(1, (255 - user.friendship) * 10 // 25)
        elif name in ("magnitude", "present") and quiet:
            p = 71 if name == "magnitude" else 52
        elif name == "magnitude":
            roll = self.rng.random() * 100
            for limit, (lvl, pw) in ((5, (4, 10)), (15, (5, 30)), (35, (6, 50)), (65, (7, 70)), (85, (8, 90)),
                                     (95, (9, 110)), (101, (10, 150))):
                if roll < limit:
                    self.say(f"Magnitude {lvl}!")
                    p = pw
                    break
        elif name == "present":
            roll = self.rng.random()
            p = 40 if roll < 0.4 else 80 if roll < 0.7 else 120 if roll < 0.8 else 0
        elif name == "spit-up":
            p = 100 * user.stockpile
        elif name == "trump-card":
            left = user.pp[user.moves.index(name)] if name in user.moves else 0
            p = {0: 200, 1: 80, 2: 60, 3: 50}.get(left, 40)
        elif name in ("stored-power", "power-trip"):
            p = 20 + 20 * sum(max(0, v) for v in user.stages.values())
        elif name == "punishment":
            p = min(200, 60 + 20 * sum(max(0, v) for v in target.stages.values()))
        elif name == "beat-up":
            p = 10                                   # per team member (each hits)
        elif name == "natural-gift":
            p = 80 if B.items_is_berry(self._item(user)) else 0
        elif name == "fling":
            p = 30 if self._item(user) else 0
        if name in ("hex",) and target.status:
            p *= 2
        if name == "venoshock" and target.status in ("poison", "toxic"):
            p *= 2
        if name == "brine" and target.hp * 2 <= target.max_hp:
            p *= 2
        if name in ("payback",) and target.moved:
            p *= 2
        if name in ("avalanche", "revenge") and user.hit_this_turn and user.hit_this_turn.get("by") == 1 - s:
            p *= 2
        if name == "assurance" and target.hit_this_turn:
            p *= 2
        if name == "acrobatics" and not self._item(user):
            p *= 2
        if name == "facade" and user.status in ("burn", "paralysis", "poison", "toxic"):
            p *= 2
        if name in ("smelling-salts",) and target.status == "paralysis":
            p *= 2
        if name in ("wake-up-slap",) and target.status == "sleep":
            p *= 2
        if name in ("bolt-beak", "fishious-rend") and not target.moved:
            p *= 2
        if name == "stomping-tantrum" and user.last_failed:
            p *= 2
        if name == "fury-cutter":
            p = min(160, 40 * (2 ** user.fury_cutter))
        if name == "echoed-voice":
            p = min(200, 40 * (1 + self.echoed))
        if name in ROLLOUT:
            p = p * (2 ** user.rollout) * (2 if user.defense_curl else 1)
        if name == "weather-ball" and self._weather():
            p *= 2
        if name in ("solar-beam", "solar-blade") and self._weather() in ("rain", "sand", "hail", "snow"):
            p //= 2
        if name == "knock-off" and self._item(target):
            p = p * 3 // 2
        if name in ("stomp", "body-slam", "dragon-rush", "heat-crash", "heavy-slam", "flying-press") and target.minimized:
            p *= 2
        return p

    def _counter_damage(self, user, name):
        hit = user.hit_this_turn
        if not hit or not hit.get("damage"):
            return 0
        if name == "counter" and hit["class"] == "physical":
            return hit["damage"] * 2
        if name == "mirror-coat" and hit["class"] == "special":
            return hit["damage"] * 2
        if name == "metal-burst":
            return hit["damage"] * 3 // 2
        return 0

    def _fixed_damage(self, user, target, name, quiet=False):
        """Damage for moves that do a set amount (None for ordinary moves; 0: it fails).
        quiet: Psywave's average, without a random roll."""
        if name in B.FIXED:
            return B.FIXED[name]
        if name in B.LEVEL_DAMAGE:
            return user.level
        if name in B.HALF_HP:
            return max(1, target.hp // 2)
        if name == "psywave":
            if quiet:
                return user.level
            return max(1, user.level * self.rng.randint(50, 150) // 100)
        if name == "endeavor":
            return max(0, target.hp - user.hp)
        if name == "final-gambit":
            return user.hp
        if name in ("counter", "mirror-coat", "metal-burst"):
            return self._counter_damage(user, name)
        return None

    def _hit_count(self, user, mv, name):
        if name in ("double-kick", "bonemerang", "dual-chop", "double-hit", "gear-grind", "dual-wingbeat",
                    "twineedle", "double-iron-bash", "dragon-darts"):
            return 2
        if name in ("triple-kick", "triple-axel", "surging-strikes"):
            return 3
        if name == "beat-up":
            return max(1, sum(1 for f in self.sides[self._side_of(user)].team if not f.fainted and not f.status))
        lo, hi = mv["min_hits"], mv["max_hits"]
        if not (lo and hi):
            return 1
        if self._ability(user) == "skill-link":
            return hi
        if (lo, hi) == (2, 5):                       # the games: 2 and 3 hits are more likely
            roll = self.rng.random()
            return 2 if roll < 0.35 else 3 if roll < 0.70 else 4 if roll < 0.85 else 5
        return self.rng.randint(lo, hi)

    def _attack(self, s, user, target, mv, name, move_type, idx):
        mult = self._eff(move_type, target, user, name)
        fixed = self._fixed_damage(user, target, name)
        if mult == 0 and name not in ("struggle",) and not (fixed is not None and name in ("counter", "metal-burst")):
            self.say(f"It doesn't affect {target.label}...")
            user.last_failed = True
            if name in ("high-jump-kick", "jump-kick"):
                self._lose(user, user.max_hp // 2, f"{user.label} kept going and crashed!")
            return self._self_ko(user, name)
        if mv["category"] == "ohko":
            if target.substitute:
                self.say("But it failed!")
                return False
            target.hp = 0
            self.say("It's a one-hit KO!")
            self._fainted(target)
            return True
        if fixed == 0:
            self.say("But it failed!")
            user.last_failed = True
            return False
        power = None
        if fixed is None:
            power = self._power(user, target, name, mv, s)
            if power <= 0:
                if name == "present":
                    self._heal(target, target.max_hp // 4, f"{target.label} regained health!")
                    return True
                self.say("But it failed!")
                user.last_failed = True
                return False
        hits = self._hit_count(user, mv, name) if fixed is None else 1
        total, crit_any, landed = 0, False, 0
        sheer = self._ability(user) == "sheer-force" and self._added_effect(mv)
        for n in range(hits):
            if target.fainted:
                break
            if fixed is not None:
                crit, dmg = False, fixed
            else:
                pw = power
                if name == "triple-kick":
                    pw = 10 * (n + 1)
                elif name == "triple-axel":
                    pw = 20 * (n + 1)
                crit = self._crit(user, target, mv, name)
                dmg = self._damage(user, target, pw, mv["class"], move_type, crit, self.rng.uniform(0.85, 1.0),
                                   name=name, mv=mv, sheer=sheer)
                if target.hidden:                  # Earthquake on a Pokemon using Dig...
                    dmg *= B.HITS_HIDDEN[target.hidden].get(name, 1)
            dealt = self._take_hit(user, target, dmg, mv, name, s, mult, crit)
            total += dealt
            landed += 1
            crit_any = crit_any or crit
            if crit:
                self.say("A critical hit!")
                if self._ability(target) == "anger-point" and not target.fainted:
                    target.stages["attack"] = 6
                    self.say(f"{target.label} maxed its Attack!")
            if self._ability(target) in ("rough-skin", "iron-barbs") or True:
                self._contact_effects(user, target, name, mv)
            if user.fainted:
                break
        if landed > 1:
            self.say(f"Hit {landed} times!")
        if fixed is None and total and not target.substitute_hit:
            if mult > 1:
                self.say("It's super effective!")
            elif mult < 1:
                self.say("It's not very effective...")
        target.substitute_hit = False
        self._after_attack(s, user, target, mv, name, idx, total, sheer)
        return True

    def _crit(self, user, target, mv, name):
        if self._ability(target, user) in ("battle-armor", "shell-armor") or name in ("seismic-toss",):
            return False
        if user.laser_focus or name in ("frost-breath", "storm-throw", "wicked-blow", "surging-strikes", "flower-trick"):
            return True
        stage = (mv["crit_rate"] or 0) + (2 if user.focus_energy else 0) + (1 if self._ability(user) == "super-luck" else 0) \
            + (1 if self._item(user) in ("razor-claw", "scope-lens") else 0)
        return self.rng.random() < [1 / 24, 1 / 8, 1 / 2, 1, 1][min(stage, 4)]

    def _take_hit(self, user, target, dmg, mv, name, s, mult, crit):
        """Damage lands: a substitute, Endure, Sturdy, False Swipe. Returns the damage done."""
        target.substitute_hit = False
        if target.substitute and name not in B.SOUND and name != "struggle":
            dealt = min(dmg, target.substitute)
            target.substitute -= dealt
            target.substitute_hit = True
            self.say(f"The substitute took damage for {target.label}!")
            if target.substitute <= 0:
                target.substitute = 0
                self.say(f"{target.label}'s substitute faded!")
            return dealt
        full = target.hp == target.max_hp
        if dmg >= target.hp:
            if name in ("false-swipe", "hold-back"):
                dmg = target.hp - 1
            elif target.endure:
                dmg = target.hp - 1
                self.say(f"{target.label} endured the hit!")
            elif full and self._ability(target, user) == "sturdy":
                dmg = target.hp - 1
                self.say(f"{target.label} endured the hit!")
        dmg = min(dmg, target.hp)
        target.hp -= dmg
        self._landed(user)
        target.hit_this_turn = {"damage": dmg, "class": mv["class"], "by": s}
        if dmg and target.status == "freeze" and not target.fainted and \
                (self._move_type(user, name, mv) == "fire" or name in ("scald", "steam-eruption", "scorching-sands")):
            target.status = None
            self.say(f"{target.label} thawed out!")
        if target.bide:
            target.bide[1] += dmg
        if dmg and not target.fainted:
            self._after_hit_abilities(user, target, mv, name, crit)
            self._berries(target)
        return dmg

    def _after_hit_abilities(self, user, target, mv, name, crit):
        ab = self._ability(target)
        t = self._move_type(user, name, mv)
        if ab == "weak-armor" and mv["class"] == "physical":
            self._boost(target, [["defense", -1], ["speed", 2]])
        elif ab == "justified" and t == "dark":
            self._boost(target, [["attack", 1]])
        elif ab == "stamina":
            self._boost(target, [["defense", 1]])
        elif ab == "steam-engine" and t in ("fire", "water"):
            self._boost(target, [["speed", 6]])
        elif ab == "rattled" and t in ("bug", "dark", "ghost"):
            self._boost(target, [["speed", 1]])
        elif ab == "water-compaction" and t == "water":
            self._boost(target, [["defense", 2]])
        if self._item(target) == "kings-rock":
            pass

    def _is_contact(self, name, mv):
        return (mv["class"] == "physical" and name not in B.NON_CONTACT) or name in B.SPECIAL_CONTACT

    def _contact_effects(self, user, target, name, mv):
        """Static, Flame Body, Rough Skin... when a move touches the target."""
        if not self._is_contact(name, mv) or user.fainted or target.substitute_hit:
            return
        ab = self._ability(target)
        if ab in ("rough-skin", "iron-barbs"):
            self._lose(user, user.max_hp // 8, f"{user.label} was hurt by {B.pretty_ability(ab)}!", indirect=True)
        elif ab in ("gooey", "tangling-hair"):
            self._boost(user, [["speed", -1]], source=target)
        elif ab in ("static", "flame-body", "poison-point", "effect-spore", "cute-charm") and self.rng.random() < 0.3:
            if ab == "static":
                self._inflict(user, "paralysis", source=target, from_move=False)
            elif ab == "flame-body":
                self._inflict(user, "burn", source=target, from_move=False)
            elif ab == "poison-point":
                self._inflict(user, "poison", source=target, from_move=False)
            elif ab == "effect-spore" and "grass" not in user.types and self._ability(user) != "overcoat":
                self._inflict(user, self.rng.choice(["sleep", "paralysis", "poison"]), source=target, from_move=False)
            elif ab == "cute-charm" and user.gender and target.gender and user.gender != target.gender \
                    and not user.infatuated and self._ability(user) != "oblivious":
                user.infatuated = True
                self.say(f"{user.label} fell in love!")
        if self._ability(user) == "poison-touch" and not target.fainted and self.rng.random() < 0.3:
            self._inflict(target, "poison", source=user, from_move=False)
        if user.hp <= 0 and not user.fainted_said:
            self._fainted(user)
        if target.hp <= 0 and ab == "aftermath" and not user.fainted:
            self._lose(user, user.max_hp // 4, f"{user.label} was caught in the aftermath!", indirect=True)

    def _added_effect(self, mv):
        """Does the move have an added effect (a chance of a status condition, a
        flinch, the target's stats falling, the user's rising)? Sheer Force
        removes them and powers the move up; drawbacks like Close Combat's stay."""
        if mv["ailment"] not in ("none", "unknown", "trap", "leech-seed") and (mv["ailment_chance"] or 0) > 0:
            return True
        if mv["flinch_chance"]:
            return True
        if mv["stats"] and mv["stat_chance"]:
            return mv["category"] != "damage-raise" or any(c > 0 for _, c in mv["stats"])
        return False

    def _after_attack(self, s, user, target, mv, name, idx, total, sheer):
        """Everything after a damaging move's hits: draining, recoil, added
        effects, abilities on a KO, and moves with an extra effect."""
        ua = self._ability(user)
        grace = 2 if ua == "serene-grace" else 1
        # The user's own stat changes: drawbacks (Close Combat, Overheat) always,
        # boosts (Charge Beam, Power-Up Punch) by chance - even if the target fainted
        if mv["stats"] and mv["category"] == "damage-raise" and total and not user.fainted:
            if all(c < 0 for _, c in mv["stats"]):
                self._boost(user, mv["stats"])
            elif not sheer and self.rng.random() * 100 < (mv["stat_chance"] or 100) * grace:
                self._boost(user, mv["stats"])
        # Drain or recoil
        if mv["drain"] and total and name != "struggle":
            amount = max(1, total * abs(mv["drain"]) // 100)
            if mv["drain"] > 0:
                if self._ability(target) == "liquid-ooze":
                    self._lose(user, amount, f"{user.label} sucked up the liquid ooze!", indirect=True)
                else:
                    self._heal(user, amount, f"{target.label} had its energy drained!")
            elif ua not in ("rock-head", "magic-guard"):
                self._lose(user, amount, f"{user.label} is damaged by recoil!")
        if name == "struggle":
            self._lose(user, max(1, user.max_hp // 4), f"{user.label} is damaged by recoil!")
        if target.hp <= 0 and not target.fainted_said:
            self._fainted(target)
            if ua == "moxie":
                self._boost(user, [["attack", 1]])
            elif ua == "beast-boost":
                best = max(("attack", "defense", "special-attack", "special-defense", "speed"), key=lambda k: user.stats[k])
                self._boost(user, [[best, 1]])
            if target.destiny_bond and not user.fainted:
                user.hp = 0
                self.say(f"{target.label} took its attacker down with it!")
            if target.grudge and idx >= 0:
                user.pp[idx] = 0
                self.say(f"{B.pretty(name)} lost all its PP due to the grudge!")
        elif not target.substitute_hit and total:
            # Added effects (Sheer Force removes them; Shield Dust protects; Serene Grace doubles the chances)
            shield = self._ability(target, user) == "shield-dust"
            if not sheer and not shield:
                chance = mv["ailment_chance"] or (mv["chance"] if mv["ailment"] != "none" else 0) or 0
                if mv["ailment"] not in ("none", "unknown", "trap", "leech-seed") and chance and \
                        self.rng.random() * 100 < chance * grace:
                    self._inflict(target, mv["ailment"], source=user, from_move=False)
                if mv["flinch_chance"] and self.rng.random() * 100 < mv["flinch_chance"] * grace and \
                        self._ability(target, user) != "inner-focus":
                    target.flinched = True
                elif self._item(user) in ("kings-rock", "razor-fang") or ua == "stench":
                    if not mv["flinch_chance"] and self.rng.random() < 0.1 and self._ability(target, user) != "inner-focus":
                        target.flinched = True
                if mv["stats"] and mv["stat_chance"] and mv["category"] != "damage-raise" and \
                        self.rng.random() * 100 < mv["stat_chance"] * grace:
                    self._boost(target, mv["stats"], source=user)
            if name in B.BIND and not target.bound:     # Fire Spin, Wrap...: 4-5 turns
                target.bound = self.rng.randint(4, 5)
                target.bound_by = (s, self.sides[s].active, name)
                self.say(B.BIND[name].format(t=target.label, u=user.label))
            if name in ("knock-off",) and self._item(target) and self._ability(target) != "sticky-hold":
                self.say(f"{user.label} knocked off {target.label}'s {B.item_name(target.item)}!")
                target.item, target.item_used = None, True
            if name in ("thief", "covet") and self._item(target) and not user.item and self._ability(target) != "sticky-hold":
                self.say(f"{user.label} stole {target.label}'s {B.item_name(target.item)}!")
                user.item, target.item = target.item, None
            if name in ("smack-down", "thousand-arrows") and not self._grounded(target):
                target.grounded = True
                self.say(f"{target.label} fell straight down!")
            if name in ("brick-break", "psychic-fangs"):
                fx = self.side_fx[1 - s]
                if any(fx.get(k) for k in SCREENS):
                    for k in SCREENS:
                        fx.pop(k, None)
                    self.say("It shattered the barrier!")
            if name in ("smelling-salts",) and target.status == "paralysis":
                target.status = None
                self.say(f"{target.label} was cured of paralysis.")
            if name in ("wake-up-slap",) and target.status == "sleep":
                target.status = None
                self.say(f"{target.label} woke up.")
            if name in FORCE_SWITCH:
                self._force_out(1 - s, target)
        if name == "rapid-spin" and not user.fainted:
            fx = self.side_fx[s]
            freed = user.bound or user.seeded or any(fx.get(k) for k in ("spikes", "toxic-spikes", "stealth-rock", "sticky-web"))
            user.bound, user.bound_by, user.seeded = 0, None, False
            for k in ("spikes", "toxic-spikes", "stealth-rock", "sticky-web"):
                fx.pop(k, None)
            if freed:
                self.say(f"{user.label} blew away the things holding it back!")
        if name in B.RECHARGE and total and not user.fainted:
            user.recharging = max(0, idx)                  # it must rest next turn
        if idx < 0:
            pass                                           # (called by Metronome...: no lock-in)
        elif name in LOCK_MOVES and not user.fainted:
            if user.lock_idx is None:
                user.lock_idx, user.lock_turns = idx, self.rng.randint(2, 3)
            user.lock_turns -= 1
            if user.lock_turns <= 0:
                user.lock_idx = None
                if not user.confused and self._ability(user) != "own-tempo":
                    user.confused = self.rng.randint(2, 5)
                    self.say(f"{user.label} became confused due to fatigue!")
        if name in ROLLOUT and not user.fainted and idx >= 0:
            user.rollout += 1
            user.lock_idx = idx if user.rollout < 5 else None
            if user.rollout >= 5:
                user.rollout = 0
        if name == "uproar" and not user.fainted and idx >= 0:
            if not user.uproar:
                user.uproar = 3
                self.say(f"{user.label} caused an uproar!")
                for sd in self.sides:
                    if sd.current.status == "sleep":
                        sd.current.status = None
                        self.say(f"The uproar woke up {sd.current.label}!")
            user.lock_idx = idx
        if name == "fury-cutter":
            user.fury_cutter = min(user.fury_cutter + 1, 3)
        else:
            user.fury_cutter = 0
        if name == "echoed-voice":
            self.echoed = min(self.echoed + 1, 4)
        if name == "spit-up":
            self._reset_stockpile(user)
        if name in ("u-turn", "volt-switch", "flip-turn") and not user.fainted and self.sides[s].can_switch_to():
            self.pending[s] = name
        if name in ("final-gambit",):
            user.hp = 0
        if name in ("natural-gift", "fling") and self._item(user):
            self._use_up(user)
        if name == "outrage" or name in LOCK_MOVES:
            pass
        self._self_ko(user, name)
        if user.hp <= 0 and not user.fainted_said:
            self._fainted(user)
        self._berries(user)

    def _force_out(self, s, f):
        """Roar, Whirlwind, Dragon Tail: the target is switched for a random team-mate."""
        side = self.sides[s]
        if f.fainted or self._ability(f) == "suction-cups" or f.ingrain:
            return False
        options = side.can_switch_to()
        if not options:
            return False
        self._switch(s, options[self.rng.randint(0, len(options) - 1)])
        self.say(f"{side.current.label} was dragged out!")
        return True

    def _self_ko(self, user, name):
        """Self-Destruct and Explosion: the user faints whether or not they hit."""
        if name in B.SELF_KO and not user.fainted_said:
            user.hp = 0
            self._fainted(user)
        return False

    def _damage(self, user, target, power, cls, move_type, crit, rand, name="", mv=None, sheer=False):
        """The games' damage formula, with abilities, items, weather, terrain and screens."""
        atk_s, def_s = ("attack", "defense") if cls == "physical" else ("special-attack", "special-defense")
        if name in ("psyshock", "psystrike", "secret-sword"):
            def_s = "defense"
        if self.wonder_room and def_s in ("defense", "special-defense"):
            def_s = "special-defense" if def_s == "defense" else "defense"
        attacker = target if name == "foul-play" else user
        if name == "body-press":
            atk_s = "defense"
        ua, ta = self._ability(user), self._ability(target, user) if target is not user else None
        a_stage = 0 if ta == "unaware" else attacker.stages[atk_s]
        d_stage = 0 if ua == "unaware" or name in ("chip-away", "sacred-sword", "darkest-lariat") else target.stages[def_s]
        a = attacker.stats[atk_s] * B.stage_multiplier(max(0, a_stage) if crit else a_stage)
        d = target.stats[def_s] * B.stage_multiplier(min(0, d_stage) if crit else d_stage)
        w = self._weather()
        if move_type:
            if ua in ("huge-power", "pure-power") and cls == "physical":
                a *= 2
            if ua == "hustle" and cls == "physical":
                a *= 1.5
            if ua == "guts" and user.status and cls == "physical":
                a *= 1.5
            if ua == "solar-power" and w == "sun" and cls == "special":
                a *= 1.5
            if ua == "slow-start" and cls == "physical" and self.turn - user.entered <= 5:
                a *= 0.5
            if ua == "defeatist" and user.hp * 2 <= user.max_hp:
                a *= 0.5
            if user.name == "clamperl" and self._item(user) == "deep-sea-tooth" and cls == "special":
                a *= 2
            if ta == "thick-fat" and move_type in ("fire", "ice"):
                a *= 0.5
            if ta == "marvel-scale" and target.status and def_s == "defense":
                d *= 1.5
            if ta == "fur-coat" and def_s == "defense":
                d *= 2
            if w == "sand" and "rock" in target.types and def_s == "special-defense":
                d *= 1.5
            if w == "snow" and "ice" in target.types and def_s == "defense":
                d *= 1.5
            if target.name == "clamperl" and self._item(target) == "deep-sea-scale" and def_s == "special-defense":
                d *= 2
            # Power changes
            if ua == "technician" and power <= 60:
                power *= 1.5
            if ua == "iron-fist" and name in B.PUNCH:
                power *= 1.2
            if ua == "strong-jaw" and name in B.BITE:
                power *= 1.5
            if ua == "mega-launcher" and name in B.PULSE:
                power *= 1.5
            if ua == "tough-claws" and mv is not None and self._is_contact(name, mv):
                power *= 1.3
            if ua == "reckless" and (name in RECOIL_FIXED or (mv is not None and (mv["drain"] or 0) < 0)):
                power *= 1.2
            if sheer:
                power *= 1.3
            if ua == "sand-force" and w == "sand" and move_type in ("rock", "ground", "steel"):
                power *= 1.3
            if ua in PINCH and PINCH[ua] == move_type and user.hp * 3 <= user.max_hp:
                power *= 1.5
            if ua in ATE and mv is not None and mv["type"] == "normal":
                power *= 1.2
            if ua == "rivalry" and user.gender and target.gender:
                power *= 1.25 if user.gender == target.gender else 0.75
            if user.flash_fire and move_type == "fire":
                power *= 1.5
            if user.charged and move_type == "electric":
                power *= 2
                user.charged = False
            if TYPE_ITEMS.get(self._item(user)) == move_type:
                power *= 1.2
            if self.terrain and self.terrain_turns:
                grounded_user, grounded_target = self._grounded(user), self._grounded(target)
                if grounded_user and (self.terrain, move_type) in (("electric", "electric"), ("grassy", "grass"),
                                                                   ("psychic", "psychic")):
                    power *= 1.3
                if self.terrain == "misty" and move_type == "dragon" and grounded_target:
                    power *= 0.5
                if self.terrain == "grassy" and name in ("earthquake", "bulldoze", "magnitude") and grounded_target:
                    power *= 0.5
            if ta == "heatproof" and move_type == "fire":
                power *= 0.5
            if (self.water_sport and move_type == "fire") or (self.mud_sport and move_type == "electric"):
                power *= 1352 / 4096
            if ta == "dry-skin" and move_type == "fire":
                power *= 1.25
        base = math.floor(math.floor(math.floor(2 * user.level / 5 + 2) * power * a / max(1, d)) / 50) + 2
        mod = rand
        if crit:
            mod *= 2.25 if ua == "sniper" else 1.5
        if move_type:
            if w == "rain":
                mod *= 1.5 if move_type == "water" else 0.5 if move_type == "fire" else 1
            elif w == "sun":
                mod *= 1.5 if move_type == "fire" else 0.5 if move_type == "water" else 1
            if move_type in user.types:
                mod *= 2 if ua == "adaptability" else 1.5
            eff = self._eff(move_type, target, user, name) if target is not user else 1
            mod *= eff
            if eff > 1 and ta in ("filter", "solid-rock", "prism-armor"):
                mod *= 0.75
            if eff < 1 and ua == "tinted-lens":
                mod *= 2
            if ta in ("multiscale", "shadow-shield") and target.hp == target.max_hp:
                mod *= 0.5
            if ta == "fluffy":
                if mv is not None and self._is_contact(name, mv):
                    mod *= 0.5
                if move_type == "fire":
                    mod *= 2
            if ta == "ice-scales" and cls == "special":
                mod *= 0.5
            if ta == "punk-rock" and name in B.SOUND:
                mod *= 0.5
            if ua == "punk-rock" and name in B.SOUND:
                mod *= 1.3
            # Screens (not on a critical hit)
            if not crit and target is not user and ua != "infiltrator":
                fx = self.side_fx[self._side_of(target)]
                if (fx.get("reflect") and cls == "physical") or (fx.get("light-screen") and cls == "special") \
                        or fx.get("aurora-veil"):
                    mod *= 0.5
        if cls == "physical" and user.status == "burn" and ua != "guts" and name != "facade":
            mod *= 0.5
        return max(1, math.floor(base * mod))

    # -- status, stats, berries -------------------------------------------------------------
    def _inflict(self, f, ailment, source=None, from_move=True):
        """A status condition (or confusion) - unless something prevents it."""
        if f.fainted:
            return False
        s = self._side_of(f)
        ab = self._ability(f, source)
        if ailment == "confusion":
            why = None
            if f.confused:
                why = f"{f.label} is already confused!"
            elif ab == "own-tempo":
                why = f"{f.label}'s Own Tempo prevents confusion!"
            elif self.side_fx[s].get("safeguard") and source is not None and source is not f:
                why = f"{f.label} is protected by Safeguard!"
            elif self.terrain == "misty" and self._grounded(f):
                why = f"{f.label} is protected by the Misty Terrain!"
            if why:
                if from_move:                   # (an added effect that doesn't happen says nothing)
                    self.say(why)
                return False
            f.confused = self.rng.randint(2, 5)
            self.say(f"{f.label} became confused!")
            return True
        if ailment == "infatuation":
            return False
        if ailment not in B.STATUS_NAMES:
            return False
        if f.status:
            if from_move:
                self.say(f"{f.label} is already {B.STATUS_NAMES[f.status]}.")
            return False
        immune = {"burn": "fire", "freeze": "ice", "paralysis": "electric", "poison": "poison", "toxic": "poison"}
        corrosion = source is not None and self._ability(source) == "corrosion"
        if immune.get(ailment) in f.types or (ailment in ("poison", "toxic") and "steel" in f.types and not corrosion):
            if from_move:
                self.say(f"It doesn't affect {f.label}...")
            return False
        if ab in STATUS_IMMUNE and ailment in STATUS_IMMUNE[ab]:
            if from_move:
                self.say(f"{f.label}'s {B.pretty_ability(ab)} prevents it!")
            return False
        if ab == "leaf-guard" and self._weather() == "sun":
            return False
        if self.side_fx[s].get("safeguard") and source is not None and source is not f:
            if from_move:
                self.say(f"{f.label} is protected by Safeguard!")
            return False
        if self._grounded(f) and self.terrain == "misty":
            if from_move:
                self.say(f"{f.label} surrounds itself with a protective mist!")
            return False
        if ailment == "sleep" and ((self._grounded(f) and self.terrain == "electric") or
                                   any(sd.current.uproar for sd in self.sides)):
            if from_move:
                self.say("But it failed!")
            return False
        f.status = ailment
        if ailment == "sleep":
            f.sleep_turns = self.rng.randint(1, 3)
        if ailment == "toxic":
            f.toxic_n = 0
        self.say(f"{f.label} is {B.STATUS_NAMES[ailment]}!")
        if ab == "synchronize" and source is not None and source is not f and ailment in ("burn", "paralysis", "poison", "toxic"):
            self._inflict(source, "poison" if ailment == "toxic" else ailment, source=f, from_move=False)
        self._berries(f)
        return True

    def _boost(self, f, changes, source=None):
        """Stat stage changes, with the abilities that change or block them."""
        if f.fainted:
            return False
        ab = self._ability(f, source)
        s = self._side_of(f)
        did = False
        for stat, change in changes:
            if stat not in f.stages:
                continue
            if ab == "simple":
                change *= 2
            if ab == "contrary":
                change = -change
            if change < 0 and source is not None and source is not f:
                if self.side_fx[s].get("mist"):
                    self.say(f"{f.label} is protected by the mist!")
                    continue
                if ab in ("clear-body", "white-smoke", "full-metal-body") or \
                        (ab == "hyper-cutter" and stat == "attack") or (ab == "keen-eye" and stat == "accuracy") or \
                        (ab == "big-pecks" and stat == "defense"):
                    self.say(f"{f.label}'s {B.pretty_ability(ab)} prevents its {B.SHORT[stat]} from being lowered!")
                    continue
            before = f.stages[stat]
            f.stages[stat] = max(-6, min(6, before + change))
            if f.stages[stat] == before:
                self.say(f"{f.label}'s {B.SHORT[stat]} won't go any {'higher' if change > 0 else 'lower'}!")
            else:
                did = True
                words = {1: "rose", 2: "rose sharply", 3: "rose drastically",
                         -1: "fell", -2: "harshly fell", -3: "severely fell"}
                self.say(f"{f.label}'s {B.SHORT[stat]} {words[max(-3, min(3, change))]}!")
                if change < 0 and source is not None and source is not f:
                    if ab == "competitive":
                        self._boost(f, [["special-attack", 2]])
                    elif ab == "defiant":
                        self._boost(f, [["attack", 2]])
        return did

    def _berries(self, f):
        """A held berry is eaten when it helps (once). Unnerve stops it."""
        item = self._item(f)
        if not item or f.fainted or not B.items_is_berry(item):
            return
        foe = self.sides[1 - self._side_of(f)].current
        if not foe.fainted and self._ability(foe) == "unnerve":
            return
        ripen = 2 if self._ability(f) == "ripen" else 1
        threshold = 4 if self._ability(f) == "gluttony" else 2
        used = False
        if item == "sitrus-berry" and f.hp * 2 <= f.max_hp:
            used = self._heal(f, ripen * f.max_hp // 4, f"{f.label} restored its health using its Sitrus Berry!")
        elif item == "oran-berry" and f.hp * threshold <= f.max_hp:
            used = self._heal(f, ripen * 10, f"{f.label} restored its health using its Oran Berry!")
        elif item == "lum-berry" and (f.status or f.confused):
            f.status, f.confused, f.toxic_n = None, 0, 0
            self.say(f"{f.label}'s Lum Berry cured its status!")
            used = True
        if used:
            self._use_up(f)
            if self._ability(f) == "cheek-pouch":
                self._heal(f, f.max_hp // 3)

    def _use_up(self, f):
        """`f` uses up its held item (eats its berry, flings it...): gone for good."""
        item = f.item
        f.item, f.item_used, f.consumed = None, True, item
        if item == f.original_item:
            f.lost_item = True

    def _reset_stockpile(self, f):
        if f.stockpile:
            self._boost(f, [["defense", -f.stockpile], ["special-defense", -f.stockpile]])
            f.stockpile = 0

    # -- status moves -------------------------------------------------------------------------------
    def _status_move(self, s, user, foe, mv, name):
        """Moves that don't do damage. Returns True if it did something."""
        side_fx, foe_fx = self.side_fx[s], self.side_fx[1 - s]
        target = self.sides[1 - s].current
        fail = lambda: self.say("But it failed!") or False
        if name in B.PROTECT:
            return self._protect(user, name)
        if name == "endure":
            if self.rng.random() < 1 / (3 ** user.protect_streak):
                user.endure = True
                user.protect_streak += 1
                self.say(f"{user.label} braced itself!")
                return True
            user.protect_streak = 0
            return fail()
        if name == "leech-seed":
            if "grass" in foe.types:
                self.say(f"It doesn't affect {foe.label}...")
                return False
            if foe.seeded:
                return fail()
            foe.seeded = True
            self.say(f"{foe.label} was seeded!")
            return True
        if name == "rest":
            if user.hp >= user.max_hp or user.status == "sleep" or self._ability(user) in ("insomnia", "vital-spirit"):
                return fail()
            user.status, user.sleep_turns, user.toxic_n = "sleep", 2, 0    # exactly two turns
            user.hp = user.max_hp
            self.say(f"{user.label} slept and became healthy!")
            return True
        if name in WEATHER_MOVES:
            if not self._set_weather(WEATHER_MOVES[name]):
                return fail()
            return True
        if name in TERRAINS:
            if self.terrain == TERRAINS[name]:
                return fail()
            self.terrain, self.terrain_turns = TERRAINS[name], 5
            self.say({"electric": "An electric current ran across the battlefield!",
                      "grassy": "Grass grew to cover the battlefield!",
                      "misty": "Mist swirled around the battlefield!",
                      "psychic": "The battlefield got weird!"}[TERRAINS[name]])
            return True
        if name in SCREENS:
            if side_fx.get(name) or (name == "aurora-veil" and self._weather() not in ("hail", "snow")):
                return fail()
            side_fx[name] = 5
            self.say({"reflect": f"Reflect made {self.sides[s].trainer}'s team stronger against physical moves!",
                      "light-screen": f"Light Screen made {self.sides[s].trainer}'s team stronger against special moves!",
                      "aurora-veil": f"Aurora Veil made {self.sides[s].trainer}'s team stronger against physical and special moves!"}[name])
            return True
        if name in ("safeguard", "mist", "tailwind", "lucky-chant"):
            if side_fx.get(name):
                return fail()
            side_fx[name] = 4 if name == "tailwind" else 5
            self.say({"safeguard": f"{self.sides[s].trainer}'s team cloaked itself in a mystical veil!",
                      "mist": f"{self.sides[s].trainer}'s team became shrouded in mist!",
                      "tailwind": f"The Tailwind blew from behind {self.sides[s].trainer}'s team!",
                      "lucky-chant": f"Lucky Chant shielded {self.sides[s].trainer}'s team from critical hits!"}[name])
            return True
        if name in ("spikes", "toxic-spikes", "stealth-rock", "sticky-web"):
            most = {"spikes": 3, "toxic-spikes": 2, "stealth-rock": 1, "sticky-web": 1}[name]
            if foe_fx.get(name, 0) >= most:
                return fail()
            foe_fx[name] = foe_fx.get(name, 0) + 1
            self.say({"spikes": f"Spikes were scattered around {self.sides[1 - s].trainer}'s team!",
                      "toxic-spikes": f"Poison spikes were scattered around {self.sides[1 - s].trainer}'s team!",
                      "stealth-rock": f"Pointed stones float in the air around {self.sides[1 - s].trainer}'s team!",
                      "sticky-web": f"A sticky web spreads out around {self.sides[1 - s].trainer}'s team!"}[name])
            return True
        if name == "defog":
            self._boost(target, [["evasion", -1]], source=user)
            for fx in (foe_fx, side_fx):
                for k in ("spikes", "toxic-spikes", "stealth-rock", "sticky-web"):
                    fx.pop(k, None)
            for k in list(SCREENS) + ["safeguard", "mist"]:
                foe_fx.pop(k, None)
            self.terrain, self.terrain_turns = None, 0
            return True
        if name == "court-change":
            self.side_fx[0], self.side_fx[1] = self.side_fx[1], self.side_fx[0]
            self.say(f"{user.label} swapped the battle effects affecting each side!")
            return True
        if name in ("water-sport", "mud-sport"):
            attr = name.replace("-", "_")
            if getattr(self, attr):
                return fail()
            setattr(self, attr, 5)
            self.say("Fire's power was weakened!" if name == "water-sport" else "Electricity's power was weakened!")
            return True
        if name in ("trick-room", "gravity", "magic-room", "wonder-room"):
            attr = name.replace("-", "_")
            if getattr(self, attr):
                setattr(self, attr, 0)
                self.say({"trick_room": "The twisted dimensions returned to normal!"}.get(attr, "It wore off."))
            else:
                setattr(self, attr, 5)
                self.say({"trick_room": f"{user.label} twisted the dimensions!",
                          "gravity": "Gravity intensified!",
                          "magic_room": "It created a bizarre area in which Pokemon's held items lose their effects!",
                          "wonder_room": "It created a bizarre area in which Defense and Sp. Def stats are swapped!"}[attr])
                if attr == "gravity":
                    for sd in self.sides:
                        if sd.current.hidden == "air":
                            sd.current.hidden, sd.current.charging = None, None
            return True
        if name in ("substitute",):
            cost = user.max_hp // 4
            if user.substitute:
                self.say(f"{user.label} already has a substitute!")
                return False
            if user.hp <= cost:
                self.say("But it does not have enough HP left to make a substitute!")
                return False
            user.hp -= cost
            user.substitute = cost
            self.say(f"{user.label} put in a substitute!")
            return True
        if name == "haze":
            for sd in self.sides:
                sd.current.stages = {k: 0 for k in B.BOOSTABLE}
            self.say("All stat changes were eliminated!")
            return True
        if name == "focus-energy" or name == "dragon-cheer":
            if user.focus_energy:
                return fail()
            user.focus_energy = True
            self.say(f"{user.label} is getting pumped!")
            return True
        if name == "laser-focus":
            user.laser_focus = 2
            self.say(f"{user.label} concentrated intensely!")
            return True
        if name in ("taunt",):
            if target.taunt or self._ability(target, user) == "oblivious":
                return fail()
            target.taunt = 3
            self.say(f"{target.label} fell for the taunt!")
            return True
        if name == "encore":
            if target.encore or not target.last_move or target.last_move not in target.moves or \
                    target.last_move in ("encore", "transform", "mimic", "sketch", "struggle"):
                return fail()
            target.encore, target.encore_idx = 3, target.moves.index(target.last_move)
            self.say(f"{target.label} received an encore!")
            return True
        if name == "disable":
            if target.disable or not target.last_move or target.last_move not in target.moves:
                return fail()
            target.disable, target.disable_idx = 4, target.moves.index(target.last_move)
            self.say(f"{target.label}'s {B.pretty(target.last_move)} was disabled!")
            return True
        if name == "torment":
            if target.torment:
                return fail()
            target.torment = True
            self.say(f"{target.label} was subjected to torment!")
            return True
        if name == "imprison":
            if not any(m in user.moves for m in target.moves):
                return fail()
            user.imprisoning = True
            self.say(f"{user.label} sealed any moves its target shares with it!")
            return True
        if name == "spite":
            if not target.last_move or target.last_move not in target.moves:
                return fail()
            i = target.moves.index(target.last_move)
            target.pp[i] = max(0, target.pp[i] - 4)
            self.say(f"It reduced the PP of {target.label}'s {B.pretty(target.last_move)} by 4!")
            return True
        if name == "grudge":
            user.grudge = True
            self.say(f"{user.label} wants its target to bear a grudge!")
            return True
        if name == "destiny-bond":
            user.destiny_bond = True
            self.say(f"{user.label} is hoping to take its attacker down with it!")
            return True
        if name == "perish-song":
            for sd in self.sides:
                f = sd.current
                if not f.perish and self._ability(f) != "soundproof":
                    f.perish = 4
            self.say("All Pokemon that heard the song will faint in three turns!")
            return True
        if name in TRAPPING_MOVES:
            if target.trapped:
                return fail()
            target.trapped = True
            self.say(f"{target.label} can no longer escape!")
            return True
        if name == "octolock":
            target.octolock = True
            self.say(f"{target.label} can no longer escape because of Octolock!")
            return True
        if name == "ingrain":
            if user.ingrain:
                return fail()
            user.ingrain = True
            self.say(f"{user.label} planted its roots!")
            return True
        if name == "aqua-ring":
            if user.aqua_ring:
                return fail()
            user.aqua_ring = True
            self.say(f"{user.label} surrounded itself with a veil of water!")
            return True
        if name == "wish":
            if self.wish[s]:
                return fail()
            self.wish[s] = [2, user.max_hp // 2, user.label]
            self.say(f"{user.label} made a wish!")
            return True
        if name in ("healing-wish", "lunar-dance"):
            if not self.sides[s].can_switch_to():
                return fail()
            user.hp = 0
            self.healing_wish[s] = True
            self._fainted(user)
            return True
        if name == "memento":
            self._boost(target, [["attack", -2], ["special-attack", -2]], source=user)
            user.hp = 0
            self._fainted(user)
            return True
        if name == "yawn":
            if target.status or target.yawn:
                return fail()
            target.yawn = 2
            self.say(f"{user.label} made {target.label} drowsy!")
            return True
        if name in ("attract",):
            if target.infatuated or not user.gender or not target.gender or user.gender == target.gender or \
                    self._ability(target, user) == "oblivious":
                return fail()
            target.infatuated = True
            self.say(f"{target.label} fell in love!")
            return True
        if name == "captivate":
            if not user.gender or not target.gender or user.gender == target.gender:
                return fail()
            return self._boost(target, [["special-attack", -2]], source=user)
        if name in ("swagger", "flatter"):
            self._boost(target, [["attack", 2]] if name == "swagger" else [["special-attack", 1]])
            self._inflict(target, "confusion", source=user)
            return True
        if name == "pain-split":
            total = user.hp + target.hp
            user.hp = min(user.max_hp, total // 2)
            target.hp = min(target.max_hp, total // 2)
            self.say("The battlers shared their pain!")
            return True
        if name == "belly-drum":
            if user.hp <= user.max_hp // 2 or user.stages["attack"] >= 6:
                return fail()
            user.hp -= user.max_hp // 2
            user.stages["attack"] = 6
            self.say(f"{user.label} cut its own HP and maximized its Attack!")
            return True
        if name == "curse":
            if "ghost" in user.types:
                if target.cursed:
                    return fail()
                user.hp = max(0, user.hp - user.max_hp // 2)
                target.cursed = True
                self.say(f"{user.label} cut its own HP and put a curse on {target.label}!")
                if user.hp <= 0:
                    self._fainted(user)
                return True
            return self._boost(user, [["attack", 1], ["defense", 1], ["speed", -1]])
        if name == "stockpile":
            if user.stockpile >= 3:
                return fail()
            user.stockpile += 1
            self.say(f"{user.label} stockpiled {user.stockpile}!")
            self._boost(user, [["defense", 1], ["special-defense", 1]])
            return True
        if name == "swallow":
            if not user.stockpile:
                return fail()
            share = {1: 4, 2: 2, 3: 1}[user.stockpile]
            self._heal(user, user.max_hp // share, f"{user.label} regained health!")
            self._reset_stockpile(user)
            return True
        if name in ("psych-up",):
            user.stages = dict(target.stages)
            self.say(f"{user.label} copied {target.label}'s stat changes!")
            return True
        if name in ("heart-swap", "power-swap", "guard-swap", "speed-swap"):
            keys = {"heart-swap": list(B.BOOSTABLE), "power-swap": ["attack", "special-attack"],
                    "guard-swap": ["defense", "special-defense"], "speed-swap": []}[name]
            if name == "speed-swap":
                user.stats["speed"], target.stats["speed"] = target.stats["speed"], user.stats["speed"]
            for k in keys:
                user.stages[k], target.stages[k] = target.stages[k], user.stages[k]
            self.say(f"{user.label} switched stat changes with its target!")
            return True
        if name in ("power-split", "guard-split"):
            keys = ["attack", "special-attack"] if name == "power-split" else ["defense", "special-defense"]
            for k in keys:
                avg = (user.stats[k] + target.stats[k]) // 2
                user.stats[k] = target.stats[k] = avg
            self.say(f"{user.label} shared its {'power' if name == 'power-split' else 'guard'} with the target!")
            return True
        if name == "power-trick":
            user.stats["attack"], user.stats["defense"] = user.stats["defense"], user.stats["attack"]
            self.say(f"{user.label} switched its Attack and Defense!")
            return True
        if name == "topsy-turvy":
            target.stages = {k: -v for k, v in target.stages.items()}
            self.say(f"{target.label}'s stat changes were all reversed!")
            return True
        if name == "acupressure":
            options = [k for k in B.BOOSTABLE if user.stages[k] < 6]
            if not options:
                return fail()
            return self._boost(user, [[options[self.rng.randint(0, len(options) - 1)], 2]])
        if name in ("transform",):
            if user.transformed or target.transformed or target.substitute:
                return fail()
            user._saved_stats, user._saved_moves, user._saved_pp = dict(user.stats), list(user.moves), list(user.pp)
            user.transformed = True
            user.stats = dict(target.stats, hp=user.stats["hp"])
            user.moves, user.pp = list(target.moves), [5] * len(target.moves)
            user.types, user.ability = list(target.types), target.ability
            user.stages = dict(target.stages)
            self.say(f"{user.label} transformed into {target.short}!")
            return True
        if name in ("mimic", "sketch"):
            copied = target.last_move
            if not copied or copied in user.moves or copied in ("struggle", "sketch", "mimic", "transform") \
                    or copied not in B.moves_data() or name not in user.moves or (name == "sketch" and user.transformed):
                return fail()
            i = user.moves.index(name)
            if name == "mimic":
                user.mimicked.setdefault(i, (name, user.pp[i]))   # it has the move until it leaves the field
            user.moves[i] = copied
            user.pp[i] = 5 if name == "mimic" else (B.moves_data()[copied]["pp"] or 10)
            if name == "sketch":
                user.sketched = True                       # kept for good, as in the games
            self.say(f"{user.label} {'learned' if name == 'mimic' else 'sketched'} {B.pretty(copied)}!")
            return True
        if name in ("soak", "magic-powder"):
            new = "water" if name == "soak" else "psychic"
            target.types = [new]
            self.say(f"{target.label} transformed into the {new.title()} type!")
            return True
        if name in ("forests-curse", "trick-or-treat"):
            extra = "grass" if name == "forests-curse" else "ghost"
            if extra in target.types:
                return fail()
            target.types = target.types[:2] + [extra]
            self.say(f"{extra.title()} type was added to {target.label}!")
            return True
        if name == "reflect-type":
            user.types = list(target.types)
            self.say(f"{user.label}'s type changed to match {target.label}'s!")
            return True
        if name in ("conversion",):
            first = B.moves_data().get(user.moves[0], {}).get("type", "normal")
            if user.types == [first]:
                return fail()
            user.types = [first]
            self.say(f"{user.label}'s type changed to {first.title()}!")
            return True
        if name in ("conversion-2",):
            last = target.last_move and B.moves_data().get(target.last_move, {}).get("type")
            if not last:
                return fail()
            resist = [t for t in B.TYPES if B.effectiveness(last, [t]) < 1]
            if not resist:
                return fail()
            new = resist[self.rng.randint(0, len(resist) - 1)]
            user.types = [new]
            self.say(f"{user.label}'s type changed to {new.title()}!")
            return True
        if name == "camouflage":
            new = {"electric": "electric", "grassy": "grass", "misty": "fairy", "psychic": "psychic"}.get(self.terrain, "normal")
            user.types = [new]
            self.say(f"{user.label}'s type changed to {new.title()}!")
            return True
        if name in ("worry-seed", "simple-beam", "entrainment", "skill-swap", "role-play", "gastro-acid"):
            if name == "gastro-acid":
                target.ability_off = True
                self.say(f"{target.label}'s Ability was suppressed!")
            elif name == "worry-seed":
                target.ability = "insomnia"
                if target.status == "sleep":
                    target.status = None
                self.say(f"{target.label} acquired Insomnia!")
            elif name == "simple-beam":
                target.ability = "simple"
                self.say(f"{target.label} acquired Simple!")
            elif name == "entrainment":
                target.ability = user.ability
                self.say(f"{target.label} acquired {B.pretty_ability(user.ability)}!")
            elif name == "role-play":
                user.ability = target.ability
                self.say(f"{user.label} copied {target.label}'s {B.pretty_ability(target.ability)}!")
            else:
                user.ability, target.ability = target.ability, user.ability
                self.say(f"{user.label} swapped Abilities with its target!")
            return True
        if name in ("trick", "switcheroo"):
            if (not user.item and not target.item) or self._ability(target, user) == "sticky-hold":
                return fail()
            user.item, target.item = target.item, user.item
            user.item_used = target.item_used = True        # (saved: who holds what after the battle)
            self.say(f"{user.label} switched items with its target!")
            return True
        if name == "recycle":
            if user.item or not user.consumed:
                return fail()
            user.item, user.consumed = user.consumed, None
            if user.item == user.original_item:
                user.lost_item = False
            self.say(f"{user.label} found one {B.item_name(user.item)}!")
            return True
        if name in ("heal-bell", "aromatherapy"):
            for f in self.sides[s].team:
                if f.status:
                    f.status, f.toxic_n = None, 0
            self.say("A bell chimed!" if name == "heal-bell" else "A soothing aroma wafted through the area!")
            return True
        if name in ("refresh", "purify", "take-heart"):
            target_f = target if name == "purify" else user
            if not target_f.status:
                if name != "take-heart":
                    return fail()
            target_f.status, target_f.toxic_n = None, 0
            if name == "purify":
                self._heal(user, user.max_hp // 2)
            if name == "take-heart":
                self._boost(user, [["special-attack", 1], ["special-defense", 1]])
            self.say(f"{target_f.label}'s status returned to normal!")
            return True
        if name in ("jungle-healing", "lunar-blessing", "life-dew"):
            self._heal(user, user.max_hp // 4, f"{user.label} regained health!")
            if name != "life-dew":
                user.status, user.toxic_n = None, 0
            return True
        if name in ("psycho-shift",):
            if not user.status or target.status:
                return fail()
            if self._inflict(target, user.status, source=user):
                user.status = None
                return True
            return False
        if name in ("magnet-rise",):
            if user.magnet_rise:
                return fail()
            user.magnet_rise = 5
            self.say(f"{user.label} levitated with electromagnetism!")
            return True
        if name in ("lock-on", "mind-reader"):
            user.lock_on = 2
            self.say(f"{user.label} took aim at {target.label}!")
            return True
        if name in ("foresight", "odor-sleuth", "miracle-eye"):
            target.foresight = True
            self.say(f"{target.label} was identified!")
            return True
        if name in ("minimize",):
            user.minimized = True
        if name in ("defense-curl",):
            user.defense_curl = True
        if name in ("charge",):
            user.charged = True
            self.say(f"{user.label} began charging power!")
            self._boost(user, [["special-defense", 1]])
            return True
        if name in ("tar-shot",):
            target.tar_shot = True
            self._boost(target, [["speed", -1]], source=user)
            self.say(f"{target.label} became weaker to fire!")
            return True
        if name == "electrify":
            if target.moved:
                return fail()
            target.electrified = True
            self.say(f"{target.label}'s moves have been electrified!")
            return True
        if name in ("magic-coat",):
            user.magic_coat = True
            self.say(f"{user.label} shrouded itself with Magic Coat!")
            return True
        if name == "fairy-lock":
            self.fairy_lock = 2
            self.say("No one will be able to run away during the next turn!")
            return True
        if name in ("crafty-shield", "quick-guard", "mat-block"):
            if name == "mat-block" and self.turn != user.entered + 1:      # its first turn out only
                return fail()
            user.protected = name               # (what each one blocks: see _execute)
            self.say({"crafty-shield": f"Crafty Shield protected {self.sides[s].trainer}'s team!",
                      "quick-guard": f"Quick Guard protected {self.sides[s].trainer}'s team!",
                      "mat-block": f"{user.label} intends to flip up a mat and block incoming attacks!"}[name])
            return True
        if name == "instruct":
            last = target.last_move
            if not last or last not in target.moves or last in NO_CALL or last in CALLS or last in B.CHARGE \
                    or last in B.RECHARGE or last in LOCK_MOVES or last in ROLLOUT or last == "instruct":
                return fail()
            i = target.moves.index(last)
            if target.pp[i] <= 0:
                return fail()
            target.pp[i] -= 1
            self.say(f"{target.label} followed {user.label}'s instructions!")
            self.say(f"{target.label} used {B.pretty(last)}!")
            self._execute(1 - s, last, i)
            return True
        if name in ("roar", "whirlwind"):
            if not self._force_out(1 - s, target):
                return fail()
            return True
        if name in ("teleport", "parting-shot", "baton-pass"):
            if name == "parting-shot":
                self._boost(target, [["attack", -1], ["special-attack", -1]], source=user)
            if not self.sides[s].can_switch_to():
                return fail()
            self.pending[s] = name
            return True
        if name in ("flower-shield",):
            for sd in self.sides:
                if "grass" in sd.current.types:
                    self._boost(sd.current, [["defense", 1]])
            return True
        if name in ("teatime",):
            for sd in self.sides:
                self._berries(sd.current)
            return True
        if name == "splash":
            self.say("But nothing happened!")
            return True
        if name in ("strength-sap",):
            amount = int(target.stats["attack"] * B.stage_multiplier(target.stages["attack"]))
            self._boost(target, [["attack", -1]], source=user)
            self._heal(user, amount, f"{user.label} regained health!")
            return True
        if name in ("roost",):
            user.roosting = True
        if name == "growth" and self._weather() == "sun":
            return self._boost(user, [["attack", 2], ["special-attack", 2]])
        if name == "rototiller":
            grass = [sd.current for sd in self.sides if "grass" in sd.current.types and self._grounded(sd.current)
                     and not sd.current.fainted]
            if not grass:
                return fail()
            for f in grass:
                self._boost(f, [["attack", 1], ["special-attack", 1]])
            return True
        if name == "stuff-cheeks":
            if not B.items_is_berry(self._item(user)):
                return fail()
            self.say(f"{user.label} ate its {B.item_name(user.item)}!")
            self._use_up(user)
            return self._boost(user, [["defense", 2]])
        if mv["healing"] and mv["healing"] < 0:             # Clangorous Soul, Fillet Away: they cost HP
            cost = user.max_hp * -mv["healing"] // 100
            if user.hp <= cost or not any(user.stages[k] < 6 for k, _ in mv["stats"]):
                return fail()
            user.hp -= cost
            return self._boost(user, mv["stats"])
        # Generic: healing, stat changes, conditions (as PokeAPI describes them)
        did = False
        if mv["healing"]:
            healed = foe                                    # (Heal Pulse, Floral Healing: the target)
            share = mv["healing"]
            if name in ("synthesis", "moonlight", "morning-sun"):
                w = self._weather()
                share = 66 if w == "sun" else 25 if w in ("rain", "sand", "hail", "snow") else 50
            if name == "shore-up" and self._weather() == "sand":
                share = 66
            if name == "floral-healing" and self.terrain == "grassy":
                share = 66
            if healed.hp >= healed.max_hp:
                self.say(f"{healed.label}'s HP is full!")
            else:
                self._heal(healed, max(1, healed.max_hp * share // 100), f"{healed.label} regained health!")
            did = True
        if mv["stats"]:
            self._boost(foe, mv["stats"], source=None if foe is user else user)
            did = True
        if mv["ailment"] not in ("none", "unknown", "trap"):
            if mv["type"] == "electric" and self._eff("electric", foe, user) == 0:
                self.say(f"It doesn't affect {foe.label}...")
            elif mv["ailment"] == "infatuation":
                pass
            else:
                self._inflict(foe, mv["ailment"], source=user)
            did = True
        if not did and name not in ("minimize", "defense-curl", "roost"):
            self.say("But nothing happened!")
        return did

    def _protect(self, user, name="protect"):
        """Protect and Detect. Used turn after turn, each is less likely to work (1/3, 1/9...)."""
        if self.rng.random() < 1 / (3 ** user.protect_streak):
            user.protected = name           # (King's Shield and the like do more: see _protects)
            user.protect_streak += 1
            self.say(f"{user.label} protected itself!")
            return True
        user.protect_streak = 0
        self.say("But it failed!")
        return False

    def _call_move(self, s, name):
        """Metronome, Copycat, Mirror Move, Sleep Talk, Assist, Nature Power."""
        user = self.sides[s].current
        target = self.sides[1 - s].current
        pick = None
        if name == "metronome":
            pool = sorted(m for m in B.moves_data() if m not in NO_CALL and m not in DOUBLES_ONLY)
            pick = pool[self.rng.randint(0, len(pool) - 1)]
        elif name == "copycat":
            pick = self.last_used if self.last_used not in NO_CALL else None
        elif name == "mirror-move":
            pick = target.last_move if target.last_move and target.last_move not in NO_CALL else None
        elif name == "sleep-talk":
            if user.status != "sleep":
                self.say("But it failed!")
                return False
            options = [m for m in user.moves if m not in NO_CALL and m not in B.CHARGE]
            pick = options[self.rng.randint(0, len(options) - 1)] if options else None
        elif name == "assist":
            options = sorted({m for f in self.sides[s].team if f is not user for m in f.moves if m not in NO_CALL})
            pick = options[self.rng.randint(0, len(options) - 1)] if options else None
        elif name == "nature-power":
            pick = {"electric": "thunderbolt", "grassy": "energy-ball", "misty": "moonblast",
                    "psychic": "psychic"}.get(self.terrain, "tri-attack")
        if not pick or pick not in B.moves_data():
            self.say("But it failed!")
            return False
        self.say(f"{user.label} used {B.pretty(pick)}!")
        return self._execute(s, pick, -2)

    # -- fainting and experience -----------------------------------------------------------------
    def _fainted(self, f):
        """`f` fainted. The Pokemon on the other side that fought it get its
        experience and EVs; the rest of the team get half the experience (and
        the EVs) from the Exp. Share, as in the games since Generation 6."""
        if f.fainted_said:
            return
        f.fainted_said = True
        f.hp = 0
        f.charging = f.hidden = f.recharging = f.lock_idx = None
        self.say(f"{f.label} fainted!")
        foe = self.sides[1 - self._side_of(f)].current
        big = foe.level - f.level >= 30                  # fainting to a far stronger Pokemon hurts more
        f.friendship = max(0, f.friendship - ((10 if f.friendship >= 200 else 5) if big else 1))
        s = self._side_of(f)
        idx = self.sides[s].team.index(f)
        if 1 - s not in self.gains:
            return                      # the computer's Pokemon stay at the level they started at
        rest = []
        for w in self.sides[1 - s].team:
            if w.fainted:
                continue
            amount = B.exp_gained(f.name, f.level, w.level, self.trainer_battle)
            if idx in w.fought:
                w.gain_exp(amount, self.say)
            else:
                rest.append((w, max(1, amount // 2)))
            w.add_evs(f.ev_yield)
        if rest:
            if any(w.level < B.MAX_LEVEL for w, _ in rest):
                self.say(f"The rest of {self.sides[1 - s].trainer}'s team gained Exp. Points thanks to the Exp. Share!")
            for w, amount in rest:
                w.gain_exp(amount, self.say, quiet=True)

    def _faint_check(self):
        """Anyone left at 0 HP whose fainting hasn't been dealt with yet."""
        for sd in self.sides:
            f = sd.current
            if f.hp <= 0 and not f.fainted_said:
                self._fainted(f)

    # -- the end of a turn ----------------------------------------------------------------------
    def _end_of_turn(self):
        order = self._speed_order()
        # Weather (it does nothing more on the turn it ends)
        if self.weather:
            self.weather_turns -= 1
            if self.weather_turns <= 0:
                self.say(WEATHER_END[self.weather])
                self.weather = None
            else:
                self.say({"rain": "Rain continues to fall.", "sun": "The sunlight is strong.",
                          "sand": "The sandstorm is raging.", "hail": "The hail is crashing down.",
                          "snow": "The snow is falling."}[self.weather])
        w = self._weather()
        for s in order:
            f = self.sides[s].current
            if f.fainted:
                continue
            ab = self._ability(f)
            if w == "sand" and not set(f.types) & {"rock", "ground", "steel"} and \
                    ab not in ("sand-veil", "sand-rush", "sand-force", "overcoat"):
                self._lose(f, f.max_hp // 16, f"{f.label} is buffeted by the sandstorm!", indirect=True)
            if w == "hail" and "ice" not in f.types and ab not in ("ice-body", "snow-cloak", "overcoat", "slush-rush"):
                self._lose(f, f.max_hp // 16, f"{f.label} is buffeted by the hail!", indirect=True)
            if (ab == "rain-dish" and w == "rain") or (ab == "ice-body" and w in ("hail", "snow")):
                self._heal(f, f.max_hp // 16, f"{f.label} restored a little HP with its {B.pretty_ability(ab)}!")
            if ab == "dry-skin" and w == "rain":
                self._heal(f, f.max_hp // 8, f"{f.label} restored HP with Dry Skin!")
            if ab in ("dry-skin", "solar-power") and w == "sun":
                self._lose(f, f.max_hp // 8, f"{f.label} was hurt by its {B.pretty_ability(ab)}!", indirect=True)
            if f.hp <= 0:
                self._fainted(f)
        for s in order:
            f = self.sides[s].current
            # Future Sight, Wish
            if self.future[s]:
                self.future[s][0] -= 1
                if self.future[s][0] <= 0:
                    dmg = self.future[s][1]
                    self.future[s] = None
                    if not f.fainted:
                        self.say(f"{f.label} took the Future Sight attack!")
                        f.hp = max(0, f.hp - dmg)
                        if f.fainted:
                            self._fainted(f)
            if self.wish[s]:
                self.wish[s][0] -= 1
                if self.wish[s][0] <= 0:
                    _, hp, who = self.wish[s]
                    self.wish[s] = None
                    self._heal(f, hp, f"{who}'s wish came true!")
            if f.fainted:
                continue
            item = self._item(f)
            if f.aqua_ring:
                self._heal(f, f.max_hp // 16, f"A veil of water restored {f.label}'s HP!")
            if f.ingrain:
                self._heal(f, f.max_hp // 16, f"{f.label} absorbed nutrients with its roots!")
            if self.terrain == "grassy" and self._grounded(f):
                self._heal(f, f.max_hp // 16, f"{f.label}'s HP was restored.")
            if item == "leftovers":
                self._heal(f, f.max_hp // 16, f"{f.label} restored a little HP using its Leftovers!")
            if f.seeded:                                   # Leech Seed: 1/8 of its HP to the other Pokemon
                other = self.sides[1 - s].current
                dmg = min(f.hp, max(1, f.max_hp // 8))
                if self._ability(f) != "magic-guard":
                    f.hp -= dmg
                    if not other.fainted:
                        if self._ability(f) == "liquid-ooze":
                            self._lose(other, dmg, f"{other.label} sucked up the liquid ooze!")
                        else:
                            other.hp = min(other.max_hp, other.hp + dmg)
                    self.say(f"{f.label}'s health is sapped by Leech Seed!")
                if f.fainted:
                    self._fainted(f)
                    continue
            if f.status in ("burn", "poison", "toxic"):
                if self._ability(f) == "poison-heal" and f.status in ("poison", "toxic"):
                    self._heal(f, f.max_hp // 8, f"{f.label} is healed by poison!")
                else:
                    if f.status == "toxic":
                        f.toxic_n += 1
                        dmg = max(1, f.max_hp * f.toxic_n // 16)
                    else:
                        dmg = max(1, f.max_hp // (16 if f.status == "burn" else 8))
                    self._lose(f, dmg, f"{f.label} is hurt by its {'burn' if f.status == 'burn' else 'poison'}!",
                               indirect=True)
                if f.hp <= 0:
                    self._fainted(f)
                    continue
            if f.cursed:
                self._lose(f, f.max_hp // 4, f"{f.label} is afflicted by the curse!", indirect=True)
                if f.hp <= 0:
                    self._fainted(f)
                    continue
            if f.bound:
                bs, bi, move = f.bound_by
                binder = self.sides[bs]
                if binder.active != bi or binder.current.fainted:      # the one trapping it has gone
                    f.bound, f.bound_by = 0, None
                else:
                    title = B.pretty(move)
                    f.bound -= 1
                    if f.bound > 0:
                        self._lose(f, max(1, f.max_hp // 8), f"{f.label} is hurt by {title}!", indirect=True)
                    else:
                        f.bound_by = None
                        self.say(f"{f.label} was freed from {title}!")
                    if f.hp <= 0:
                        self._fainted(f)
                        continue
            if f.octolock:
                self._boost(f, [["defense", -1], ["special-defense", -1]], source=self.sides[1 - s].current)
            for attr, text in (("taunt", "{u}'s taunt wore off!"), ("encore", "{u}'s encore ended!"),
                               ("disable", "{u}'s move is no longer disabled!"),
                               ("magnet_rise", "{u}'s electromagnetism wore off!")):
                left = getattr(f, attr)
                if left:
                    setattr(f, attr, left - 1)
                    if left - 1 == 0:
                        self.say(text.format(u=f.label))
            if f.uproar:
                f.uproar -= 1
                if f.uproar == 0:
                    f.lock_idx = None
                    self.say(f"{f.label} calmed down.")
            if f.yawn:
                f.yawn -= 1
                if f.yawn == 0 and not f.status:
                    self._inflict(f, "sleep", from_move=False)
            if f.perish:
                f.perish -= 1
                self.say(f"{f.label}'s perish count fell to {f.perish}!")
                if f.perish == 0:
                    f.hp = 0
                    self._fainted(f)
                    continue
            if f.laser_focus:
                f.laser_focus -= 1
            if f.lock_on:
                f.lock_on -= 1
            ab = self._ability(f)
            if ab == "speed-boost" and self.turn > f.entered:    # not the turn it came in
                self._boost(f, [["speed", 1]])
            if ab in ("shed-skin",) and f.status and self.rng.random() < 1 / 3:
                f.status, f.toxic_n = None, 0
                self.say(f"{f.label}'s Shed Skin cured its status!")
            if ab == "hydration" and f.status and w == "rain":
                f.status, f.toxic_n = None, 0
                self.say(f"{f.label}'s Hydration cured its status!")
            if ab == "moody":
                ups = [k for k in ("attack", "defense", "special-attack", "special-defense", "speed") if f.stages[k] < 6]
                if ups:
                    up = ups[self.rng.randint(0, len(ups) - 1)]
                    downs = [k for k in ("attack", "defense", "special-attack", "special-defense", "speed")
                             if k != up and f.stages[k] > -6]
                    self._boost(f, [[up, 2]] + ([[downs[self.rng.randint(0, len(downs) - 1)], -1]] if downs else []))
            self._berries(f)
        # Effects on each side, and on the field, wear off
        for s in (0, 1):
            fx = self.side_fx[s]
            for k, text in (("reflect", "Reflect wore off!"), ("light-screen", "Light Screen wore off!"),
                            ("aurora-veil", "Aurora Veil wore off!"), ("safeguard", "Safeguard wore off!"),
                            ("mist", "The mist faded!"), ("tailwind", "The Tailwind petered out!"),
                            ("lucky-chant", "Lucky Chant wore off!")):
                if fx.get(k):
                    fx[k] -= 1
                    if fx[k] <= 0:
                        fx.pop(k)
                        self.say(f"{self.sides[s].trainer}'s team's {text}")
        for attr, text in (("trick_room", "The twisted dimensions returned to normal!"),
                           ("gravity", "Gravity returned to normal!"),
                           ("magic_room", "Magic Room wore off, and held items' effects returned to normal!"),
                           ("wonder_room", "Wonder Room wore off, and Defense and Sp. Def stats returned to normal!"),
                           ("water_sport", "The effects of Water Sport have faded."),
                           ("mud_sport", "The effects of Mud Sport have faded.")):
            left = getattr(self, attr)
            if left:
                setattr(self, attr, left - 1)
                if left - 1 == 0:
                    self.say(text)
        if self.terrain:
            self.terrain_turns -= 1
            if self.terrain_turns <= 0:
                self.say("The battlefield returned to normal.")
                self.terrain = None
        if self.fairy_lock:
            self.fairy_lock -= 1
        if not any(sd.current.last_move == "echoed-voice" for sd in self.sides):
            self.echoed = 0

    # -- sharing -----------------------------------------------------------------------------
    def state(self):
        def fighter(f):
            return {"name": f.name, "hp": f.hp, "status": f.status, "pp": f.pp, "stages": f.stages,
                    "confused": f.confused, "level": f.level, "exp": f.exp, "moves": f.moves,
                    "charging": f.charging, "hidden": f.hidden, "recharging": f.recharging, "bound": f.bound,
                    "seeded": f.seeded, "streak": f.protect_streak, "obey": f.obey, "sub": f.substitute,
                    "types": f.types, "ability": f.ability, "item": f.item, "lock": f.lock_idx, "taunt": f.taunt,
                    "encore": f.encore, "disable": f.disable, "perish": f.perish, "friendship": f.friendship}
        return {
            "turn": self.turn, "winner": self.winner, "weather": [self.weather, self.weather_turns],
            "terrain": [self.terrain, self.terrain_turns], "room": [self.trick_room, self.gravity, self.magic_room, self.wonder_room,
                                                       self.water_sport, self.mud_sport, self.fairy_lock],
            "fx": self.side_fx, "pending": self.pending,
            "sides": [{"active": sd.active, "team": [fighter(f) for f in sd.team]} for sd in self.sides],
        }

    def state_hash(self):
        """A fingerprint of the battle after this turn: both sides must agree."""
        return hashlib.sha256(json.dumps(self.state(), sort_keys=True).encode()).hexdigest()
