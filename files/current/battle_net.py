"""Battles with a trainer on your network, over trading's secure connection.

The connection, finding trainers and the pairing code are exactly trading's
(trade_lan.py, trade_protocol.py); a battle is a hello with purpose "battle".
Then:

  team_commit / team   Both choose a team, send sha256(team + salt) first and
                       the team itself only once both commitments are in, so
                       neither can pick counters after seeing the other's.
  turn_commit / turn   Every turn (and every forced switch after a faint) both
                       choices are sealed the same way, then revealed.
  check                After each turn both send a fingerprint of the battle;
                       if they ever differ, the battle stops.
  forfeit              Giving up. Leaving or disconnecting counts as forfeiting.

Both computers run the same battle (battle.py). Its randomness for each turn
comes from both trainers' revealed salts, so nobody can know in advance
whether a move will miss or land a critical hit.
"""
import hashlib
import queue
import threading
import time

import readchar

import battle

import trade_protocol as proto
import trade_store as store

TURN_TIMEOUT = 240          # seconds to wait for the other trainer's choice
RESET, BOLD, GREY, YELLOW, GREEN, RED = "\033[0m", "\033[1m", "\033[38;5;245m", "\033[33m", "\033[38;5;77m", "\033[31m"


class BattleStopped(Exception):
    """The battle can't go on. `left`: the other trainer forfeited, left or
    stopped responding (a win for you); otherwise something didn't check out
    and the battle doesn't count."""

    def __init__(self, reason, left=False):
        super().__init__(reason)
        self.left = left


def seal(payload, salt):
    return hashlib.sha256(proto.canonical(["poketerm-battle", payload, salt])).hexdigest()


class BattleSession:
    """One battle's connection. role "a" invited; "b" was invited."""

    def __init__(self, channel, identity, my_name, role, size=None, first_hello=None, validator=None):
        self.ch = channel
        self.me = identity
        self.my_name = proto.clean_name(my_name)
        self.role = role
        self.size = size
        self.first_hello = first_hello
        self.validator = validator or proto.Validator()
        self.peer_name = "Trainer"
        self.code = None
        self.session_id = None
        self.inbox = queue.Queue()
        self.closed = threading.Event()

    # -- connection ----------------------------------------------------------
    def send(self, kind, **fields):
        self.ch.send(proto.message(kind, **fields))

    def handshake(self):
        """The same pairing as trading. Raises ProtocolError if it doesn't check out."""
        left = store.trades_left_today()
        if self.role == "a":
            self.send("hello", name=self.my_name, purpose="battle", trades_left=left, size=self.size,
                      engine=battle.ENGINE_VERSION)
            peer = self._recv("hello")
            self._same_rules(peer)
            if "commit" not in peer:
                raise proto.ProtocolError("malformed message")
            nonce_a = proto.new_nonce()
            self.send("reveal", nonce=nonce_a)
            nonce_b = self._recv("reveal")["nonce"]
            if hashlib.sha256(bytes.fromhex(nonce_b)).hexdigest() != peer["commit"]:
                raise proto.ProtocolError("the other trainer's pairing data didn't check out")
            fp_a, fp_b = self.me.fingerprint, self.ch.peer_fingerprint
        else:
            peer = self.first_hello
            if not peer or peer.get("purpose") != "battle" or peer.get("size") not in (3, 6):
                raise proto.ProtocolError("malformed message")
            self.size = peer["size"]
            nonce_b = proto.new_nonce()
            self.send("hello", name=self.my_name, purpose="battle",
                      commit=hashlib.sha256(bytes.fromhex(nonce_b)).hexdigest(), trades_left=left,
                      engine=battle.ENGINE_VERSION)
            self._same_rules(peer)
            nonce_a = self._recv("reveal")["nonce"]
            self.send("reveal", nonce=nonce_b)
            fp_a, fp_b = self.ch.peer_fingerprint, self.me.fingerprint
        self.peer_name = proto.clean_name(peer["name"])
        self.code = proto.pairing_code(fp_a, fp_b, nonce_a, nonce_b)
        self.session_id = hashlib.sha256(proto.canonical(["poketerm-battle-session", fp_a, fp_b,
                                                          nonce_a, nonce_b])).hexdigest()
        threading.Thread(target=self._reader, daemon=True).start()

    @staticmethod
    def _same_rules(peer):
        """Both computers must run the same battle rules, or the battle would fall
        out of step: refuse clearly instead."""
        if peer.get("engine") != battle.ENGINE_VERSION:
            raise proto.ProtocolError("you and the other trainer have different versions of poketerm's "
                                      "battles - update both (poketerm --update) and try again")

    def _recv(self, kind, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            raw = self.ch.recv(timeout=0.5)
            if raw is not None:
                msg = self.validator.check(raw, kind, "bye")
                if msg["type"] == "bye":
                    raise proto.ProtocolError(msg["reason"] or "the other trainer left")
                return msg
        raise proto.ProtocolError("the other trainer stopped responding")

    def _reader(self):
        """Every message from now on, checked, onto the inbox."""
        try:
            while not self.closed.is_set():
                raw = self.ch.recv(timeout=0.5)
                if raw is None:
                    continue
                self.inbox.put(self.validator.check(raw))
        except (proto.ProtocolError, OSError, EOFError, ConnectionError, ValueError) as e:
            self.inbox.put({"type": "lost", "reason": str(e)})

    def wait_for(self, kind, waiting_screen=None, timeout=TURN_TIMEOUT):
        """The next message of `kind`, redrawing `waiting_screen` meanwhile.
        A forfeit, a goodbye or a dropped connection stops the battle."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                msg = self.inbox.get(timeout=0.2)
            except queue.Empty:
                if waiting_screen:
                    waiting_screen()
                key = readchar.readkey_timeout(0.05)
                if key == "\x03":
                    raise KeyboardInterrupt
                continue
            if msg["type"] == kind:
                return msg
            if msg["type"] in ("forfeit", "bye", "lost"):
                raise BattleStopped(msg.get("reason") or "the other trainer left", left=True)
            raise BattleStopped("the other trainer's poketerm sent something unexpected")
        raise BattleStopped("the other trainer didn't respond in time", left=True)

    def exchange(self, commit_kind, reveal_kind, payload, waiting_screen, turn=None):
        """Swap sealed choices: send my seal, wait for theirs, then reveal both.
        Returns (their payload, my salt, their salt)."""
        salt = proto.new_nonce()
        extra = {} if turn is None else {"turn": turn}
        self.send(commit_kind, commit=seal(payload, salt), **extra)
        theirs = self.wait_for(commit_kind, waiting_screen)
        if turn is not None and theirs.get("turn") != turn:
            raise BattleStopped("the battle got out of step")
        field = "team" if reveal_kind == "team" else "choice"
        self.send(reveal_kind, salt=salt, **{field: payload}, **extra)
        reveal = self.wait_for(reveal_kind, waiting_screen)
        if seal(reveal[field], reveal["salt"]) != theirs["commit"]:
            raise BattleStopped("the other trainer changed their choice after sealing it")
        return reveal[field], salt, reveal["salt"]

    def close(self, reason=None):
        self.closed.set()
        try:
            if reason:
                self.send("forfeit", reason=reason)
        except OSError:
            pass
        try:
            self.ch.close()
        except OSError:
            pass


def turn_seed(session_id, turn, salts):
    digest = hashlib.sha256(proto.canonical(["poketerm-battle-rng", session_id, turn, sorted(salts)])).digest()
    return int.from_bytes(digest[:8], "big")


def team_for_wire(records):
    """Only what a battle needs from each of your Pokemon."""
    import collection
    out = []
    for r in records:
        w = {"name": r["name"], "shiny": bool(r.get("shiny")), "nickname": r.get("nickname"),
             "nature": r.get("nature"), "exp": int(r.get("exp") or 0), "moves": r.get("moves"),
             "ivs": battle.clean_ivs(r.get("ivs")), "obey": int(r.get("obey") or 100)}
        # Abilities, held items, EVs and friendship work in battle: both sides need them
        for key in ("ability", "gender", "held", "friendship"):
            if r.get(key) is not None:
                w[key] = r[key]
        if r.get("evs"):
            w["evs"] = collection.clean_evs(r["evs"])
        out.append(w)
    return out


# -- the battle, screen by screen ----------------------------------------------
def notice(title, lines, keys=(("any", "Continue"),)):
    import device
    import battle_ui
    device.show([f"{YELLOW}{BOLD}{title:^{battle_ui.WIDTH}}{RESET}", "", *lines], width=battle_ui.WIDTH,
                keys=list(keys), slots=("Battle", ""), status="Battle", title="Battle")


def run(session):
    """Play a battle over an open session (after its handshake). Records the
    result and plays the healing animation like a practice battle."""
    import battle
    import battle_ui
    import device
    me_name = session.my_name
    peer = session.peer_name
    size = session.size
    try:
        # 1. The invite: a waits for an answer; b decides.
        if session.role == "b":
            notice("BATTLE INVITE", [f"{BOLD}{peer}{RESET} wants to battle you, {size} against {size}!", "",
                                     f"Pairing code: {BOLD}{session.code}{RESET}",
                                     f"{GREY}Check {peer}'s screen shows the same code.{RESET}", "",
                                     "Accept?  y = yes   n = no"], keys=[("y", "Accept"), ("n", "Decline")])
            while True:
                key = readchar.readkey_timeout(60)
                if key in ("y", "Y"):
                    session.send("answer", accept=True, reason="")
                    break
                if key is None or key in ("n", "N", "q", "b", "\x1b"):
                    session.send("answer", accept=False, reason="declined")
                    return
        else:
            answer = session.wait_for("answer", lambda: notice("BATTLE", [
                f"Waiting for {BOLD}{peer}{RESET} to accept...", "",
                f"Pairing code: {BOLD}{session.code}{RESET}",
                f"{GREY}{peer}'s screen should show the same code. If it doesn't, cancel.{RESET}"],
                keys=[("^C", "Cancel")]), timeout=90)
            if not answer["accept"]:
                notice("BATTLE", [f"{peer} declined the battle."])
                device.wait_for_key()
                return
        # 2. Teams, sealed until both have chosen
        team = battle_ui.pick_team(size, title=f"YOUR TEAM vs {peer.upper()}")
        if not team:
            session.close("they changed their mind")
            return
        wire = team_for_wire(team)
        theirs, _, _ = session.exchange("team_commit", "team", wire, lambda: notice("BATTLE", [
            f"Waiting for {BOLD}{peer}{RESET} to choose their team..."]))
        if len(theirs) != size:
            raise BattleStopped("the other trainer's team isn't the agreed size")
        # Battle ids: keep your own records' ids so experience is saved to the right Pokemon.
        mine = [dict(w, id=r["id"]) for w, r in zip(wire, team)]
        a_name, b_name = (me_name, peer) if session.role == "a" else (peer, me_name)
        a_team, b_team = (mine, theirs) if session.role == "a" else (theirs, mine)
        s = 0 if session.role == "a" else 1
        game = battle.Battle(a_name, a_team, b_name, b_team, seed=turn_seed(session.session_id, 0, []))
        if game.sides[1 - s].trainer == game.sides[s].trainer:
            game.sides[1 - s].trainer = f"{game.sides[1 - s].trainer} (2)"   # two trainers with one name
            for f in game.sides[1 - s].team:
                f.owner = game.sides[1 - s].trainer
        title = f"BATTLE vs {peer.upper()}"
        for side in (0, 1):
            game.say(f"{game.sides[side].trainer} sent out {game.sides[side].current.short} "
                     f"(Lv. {game.sides[side].current.level})!")
        game.start()                        # abilities as they come out (both computers alike)
        import battle_record
        battle_record.begin("trainer", peer, size, their_size=size)   # leaving from now on counts as a loss
        battle_ui.replay(title, game, 0, [], me=s)
        step = 0
        waiting = lambda: battle_ui.screen(title, battle_ui.ordered(game.view(), s), game.log,
                                           [f"{GREY}Waiting for {peer}...{RESET}"], [], game.turn + 1, [])
        while game.winner is None:
            step += 1
            start = len(game.log)
            if game.needs_switch(0) or game.needs_switch(1):
                mine_choice = ["switch", battle_ui.choose_switch(game, s, forced=True)] if game.needs_switch(s) \
                    else ["none", 0]
                their_choice, a_salt, b_salt = session.exchange("turn_commit", "turn", mine_choice, waiting, step)
                swaps = {}
                for side, choice in ((s, mine_choice), (1 - s, their_choice)):
                    if game.needs_switch(side):
                        if choice[0] != "switch":
                            raise BattleStopped("the battle got out of step")
                        swaps[side] = choice[1]
                try:
                    game.replace_fainted(swaps)
                except battle.BattleError:
                    raise BattleStopped("the other trainer sent out a Pokemon they can't use")
            else:
                choice = battle_ui.choose_action(game, s, title)
                if choice[0] == "forfeit":
                    game.give_up(s)
                    session.close("forfeited")
                    battle_ui.replay(title, game, start, [], me=s)
                    break
                their_choice, a_salt, b_salt = session.exchange("turn_commit", "turn", list(choice), waiting, step)
                try:
                    game.check(1 - s, tuple(their_choice))
                except battle.BattleError:
                    raise BattleStopped("the other trainer chose something impossible")
                game.rng.seed(turn_seed(session.session_id, step, [a_salt, b_salt]))
                pair = (tuple(choice), tuple(their_choice)) if s == 0 else (tuple(their_choice), tuple(choice))
                game.play_turn(*pair)
            # Both computers must now agree on the battle exactly.
            mine_hash = game.state_hash()
            session.send("check", turn=step, hash=mine_hash)
            check = session.wait_for("check", waiting)
            if check["turn"] != step or check["hash"] != mine_hash:
                raise BattleStopped("the two computers disagree about the battle")
            battle_ui.replay(title, game, start, [], me=s)
    except (KeyboardInterrupt, SystemExit):
        # You left mid-battle (Ctrl+C, closing the window): it counts as a loss
        # (the other trainer is told you left, and it counts as a win for them).
        if "game" in locals() and game.winner is None:
            import battle_record
            battle_record.left_battle()
        raise
    except BattleStopped as e:
        if "game" not in locals() or game.winner is not None or not e.left:
            import battle_record
            battle_record.done()            # it stopped through no fault of yours: not a loss
            notice("BATTLE", [f"{RED}The battle stopped: {e}.{RESET}"])
            device.wait_for_key()
            return
        # The other trainer left or forfeited mid-battle: you win.
        game.give_up(1 - s)
        notice("BATTLE", [f"{peer} left the battle ({e}).", "", f"{GREEN}That counts as a win for you!{RESET}"])
        device.wait_for_key()
    except proto.ProtocolError as e:
        import battle_record
        battle_record.done()                # it stopped through no fault of yours: not a loss
        notice("BATTLE", [f"{RED}The battle stopped: {e}.{RESET}"])
        device.wait_for_key()
        return
    finally:
        session.close()
    battle_ui.finish(game, s, "trainer", peer)


def open_battle_page():
    """The trade page in battle mode: find a trainer nearby and invite them to battle."""
    import trade_ui
    trade_ui.open_trade_page(mode="battle")
