#!/usr/bin/env python3
"""Trading tests, run by test.sh: real trades between separate processes
(each its own HOME, like two users) over the real network code, including
trainers that crash at each critical moment.

  python3 files/tests/test_trade.py SANDBOX_DIR      run all scenarios, print PASS/FAIL lines
  python3 files/tests/test_trade.py party ...        (internal) one side of a trade
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time


def patience():
    """How much longer to wait when this machine is busy: 1 when idle, rising
    with the load average per CPU core (at most 5). A busy machine makes the
    tests slower instead of failing them."""
    try:
        per_core = os.getloadavg()[0] / (os.cpu_count() or 1)
    except OSError:
        return 1.0
    return min(5.0, 1.0 + max(0.0, per_core - 0.5) * 2)

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))    # this file is in files/tests


# ---------------------------------------------------------------------------
# One side of a trade (runs in its own process with its own HOME)
# ---------------------------------------------------------------------------
def party(argv):
    mode, give, rendezvous = argv[0], argv[1], argv[2]
    faults = set((argv[3] if len(argv) > 3 else "none").split(","))
    app = os.path.expanduser("~/.local/share/poketerm")
    sys.path.insert(0, app)
    import trade_lan as lan
    import trade_protocol as proto
    import trade_store as store

    ident = store.load_identity()
    name, _, variant = give.partition(":")
    offer = {"name": name, "shiny": variant == "shiny"}
    details = None
    pick = os.environ.get("POKETERM_TEST_PICK")          # offer this exact Pokemon (by nature)
    if pick:
        import collection
        with store.pokedex_lock():
            recs = [r for r in collection.of_kind(offer["name"], offer["shiny"]) if r.get("nature") == pick]
        details = collection.for_trade(recs[0]) if recs else None
    me = "Ash" if mode.startswith("connect") else "Misty"
    result = {}

    # Faults are injected from outside the production code.
    real_prepare = store.prepare
    if "die_before_ready" in faults:
        def prepare(*a, **k):
            real_prepare(*a, **k)
            os._exit(9)
        store.prepare = prepare

    def wrap(ch):
        real_send = ch.send

        def send(obj):
            if "die_before_confirm" in faults and obj.get("type") == "confirm":
                os._exit(9)
            real_send(obj)
            if "die_after_confirm" in faults and obj.get("type") == "confirm":
                os._exit(9)
            if "die_after_ready" in faults and obj.get("type") == "ready":
                os._exit(9)
        ch.send = send
        return ch

    def run(sess):
        sess.start()
        deadline = time.time() + 60 * patience()
        while time.time() < deadline:
            try:
                kind, data = sess.events.get(timeout=1)
            except Exception:
                continue
            snap = sess.snapshot()
            if kind == "handshake":
                result["code"] = snap["code"]
                if sess.role == "b":
                    if "decline" in faults:
                        sess.decline()
                    else:
                        sess.accept()
                        sess.set_offer(offer, details)
            elif kind == "changed":
                if snap["phase"] == "choosing" and snap["my_offer"] and snap["peer_offer"] and not snap["my_sig"]:
                    if "slow_confirm" in faults:
                        time.sleep(2)
                    sess.confirm()
                    if "cancel_after_confirm" in faults:
                        result["cancelled"] = sess.cancel()
            elif kind in ("done", "failed", "pending"):
                result.update(outcome=kind, detail=data)
                return
        result["outcome"] = "timeout"

    if mode in ("listen", "listen_resolve"):
        done = threading.Event()

        def on_channel(ch):
            try:
                hello, v = proto.read_first_hello(ch)
                if mode == "listen_resolve":
                    result["settled"] = proto.resolve_session(ch, ident, me, first_hello=hello, validator=v)
                else:
                    run(proto.TradeSession(wrap(ch), ident, me, "b", first_hello=hello, validator=v))
            except Exception as e:
                result["error"] = repr(e)
            finally:
                done.set()

        listener = lan.Listener(ident, on_channel, host="127.0.0.1")
        tmp = rendezvous + ".tmp"
        with open(tmp, "w") as f:
            f.write(f"{listener.port} {ident.fingerprint}")
        os.rename(tmp, rendezvous)
        done.wait(90 * patience())
    else:
        deadline = time.time() + 30 * patience()
        while not os.path.exists(rendezvous) and time.time() < deadline:
            time.sleep(0.05)
        port, fp = open(rendezvous).read().split()
        if mode == "connect_wrong_fp":
            try:
                lan.connect(ident, "127.0.0.1", int(port), "0" * 64)
                result["outcome"] = "connected"
            except lan.ChannelClosed as e:
                result["outcome"] = "refused"
                result["detail"] = str(e)
        else:
            ch = lan.connect(ident, "127.0.0.1", int(port), fp)
            if mode == "connect_resolve":
                result["settled"] = proto.resolve_session(ch, ident, me)
            else:
                sess = proto.TradeSession(wrap(ch), ident, me, "a", my_offer=offer)
                sess.my_details = details
                run(sess)
    time.sleep(0.3)
    print(json.dumps(result, default=str))


# ---------------------------------------------------------------------------
# Test runner
# ---------------------------------------------------------------------------
class Runner:
    def __init__(self, sandbox):
        self.sandbox = sandbox
        self.homes = {who: os.path.join(sandbox, who, "home") for who in ("ash", "misty")}
        self.failures = 0

    def check(self, desc, ok, detail=""):
        if ok:
            print(f"PASS {desc}")
        else:
            self.failures += 1
            print(f"FAIL {desc}" + (f" :: {detail}" if detail else ""))

    def app(self, who):
        return os.path.join(self.homes[who], ".local/share/poketerm")

    def install(self):
        for who, home in self.homes.items():
            os.makedirs(home, exist_ok=True)
            env = dict(os.environ, HOME=home, POKETERM_REAL_HOME=home, POKETERM_ZSHRC=os.path.join(home, ".zshrc"))
            r = subprocess.run(["bash", os.path.join(REPO, "install.sh")], env=env, capture_output=True, text=True)
            if r.returncode != 0:
                raise SystemExit(f"install failed for {who}: {r.stdout[-500:]}{r.stderr[-500:]}")

    def set_pokedex(self, who, lines, keep_history=False):
        app = self.app(who)
        dex = os.path.join(app, "pokedex.txt")
        if os.path.exists(dex):
            os.chmod(dex, 0o644)
        text = "".join(l + "\n" for l in lines)
        with open(dex, "w") as f:
            f.write(text)
        os.chmod(dex, 0o444)
        with open(dex + ".sha256", "w") as f:
            f.write(f"{hashlib.sha256(text.encode()).hexdigest()}  {dex}\n")
        trade = os.path.join(app, "trade")
        if not keep_history:
            try:
                os.unlink(os.path.join(app, "pokemon.log"))
            except FileNotFoundError:
                pass
            for n in ("trades.log", "known_trainers.json", "inflight.json", "pokedex.staged"):
                try:
                    os.unlink(os.path.join(trade, n))
                except FileNotFoundError:
                    pass

    def pokedex(self, who):
        with open(os.path.join(self.app(who), "pokedex.txt")) as f:
            return [l.strip() for l in f if l.strip()]

    def hash_ok(self, who):
        dex = os.path.join(self.app(who), "pokedex.txt")
        recorded = open(dex + ".sha256").read().split()[0]
        return hashlib.sha256(open(dex, "rb").read()).hexdigest() == recorded

    def trade(self, ash_gives, misty_gives, ash_fault="none", misty_fault="none",
              ash_mode="connect", misty_mode="listen", flood=False, ash_pick=None):
        rv = os.path.join(self.sandbox, f"rv-{time.time_ns()}")
        procs = {}
        junk = []
        for who, mode, give, fault in (("misty", misty_mode, misty_gives, misty_fault),
                                       ("ash", ash_mode, ash_gives, ash_fault)):
            if who == "ash" and flood:
                junk = self.flood(rv)
            env = dict(os.environ, HOME=self.homes[who])
            env.pop("POKETERM_TEST_PICK", None)
            if who == "ash" and ash_pick:
                env["POKETERM_TEST_PICK"] = ash_pick
            procs[who] = subprocess.Popen([self.python(who), os.path.abspath(__file__), "party", mode, give, rv, fault],
                                          env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        out = {}
        for s_ in junk:
            try:
                s_.close()
            except OSError:
                pass
        for who, p in procs.items():
            try:
                stdout, stderr = p.communicate(timeout=120 * patience())
            except subprocess.TimeoutExpired:
                p.kill()
                stdout, stderr = p.communicate()
            line = stdout.strip().splitlines()[-1] if stdout.strip() else ""
            try:
                out[who] = json.loads(line) if line else {"outcome": f"exit {p.returncode}"}
            except ValueError:
                out[who] = {"outcome": f"bad output {line[:200]}"}
            out[who]["exit"] = p.returncode
            out[who]["stderr"] = stderr[-400:]
        return out

    def flood(self, rv):
        """Junk, oversized and idle connections to Misty's trade port."""
        import socket, struct
        deadline = time.time() + 30 * patience()
        while not os.path.exists(rv) and time.time() < deadline:
            time.sleep(0.05)
        port = int(open(rv).read().split()[0])
        socks = []
        for i in range(12):
            s_ = socket.create_connection(("127.0.0.1", port))
            if i % 3 == 0:
                s_.sendall(b"GET / HTTP/1.1\r\n\r\n")           # not poketerm
            elif i % 3 == 1:
                s_.sendall(struct.pack(">I", 50_000_000))          # claims a huge message
            socks.append(s_)                                       # every third: silent
        return socks

    def settle(self):
        """The two trainers meet again on the trade page."""
        return self.trade("x", "x", ash_mode="connect_resolve", misty_mode="listen_resolve")

    def catch(self, who):
        home = self.homes[who]
        env = {"HOME": home, "USER": "tester", "PATH": f"{home}/.local/bin:{os.environ['PATH']}",
               "TERM": "xterm-256color", "LANG": "en_US.UTF-8", "POKETERM_NO_UPDATE_CHECK": "1", "POKETERM_OFFLINE": "1"}
        r = subprocess.run(["zsh", os.path.join(self.app(who), "poketerm")], env=env,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout + r.stderr

    # -- scenarios ---------------------------------------------------------
    def run_all(self):
        # A private discovery channel for this run: test trainers must never see,
        # or be seen by, real trainers on the network.
        os.environ["POKETERM_DISCOVERY_PORT"] = str(47400 + os.getpid() % 500)
        self.install()
        # Ask the Python poketerm will really use (its own, or the system one).
        r = subprocess.run([self.python("ash"), "-c", "import trade_store as s; print(s.check_requirements() or '')"],
                           cwd=self.app("ash"), env=dict(os.environ, HOME=self.homes["ash"]),
                           capture_output=True, text=True)
        if r.stdout.strip() or r.returncode:
            print(f"SKIP all trading tests: {r.stdout.strip() or r.stderr.strip()[-200:]}")
            return 0
        ash0, misty0 = ["bulbasaur 1", "pikachu 2", "eevee (shiny) 1"], ["squirtle 1", "staryu 3"]

        # 1. A normal trade
        self.set_pokedex("ash", ash0); self.set_pokedex("misty", misty0)
        r = self.trade("pikachu", "staryu")
        self.check("trade completes on both sides", r["ash"].get("outcome") == "done" and r["misty"].get("outcome") == "done", r)
        self.check("both trainers see the same pairing code", r["ash"].get("code") and r["ash"].get("code") == r["misty"].get("code"), r)
        self.check("Ash loses one Pikachu and gets Staryu",
                   self.pokedex("ash") == ["bulbasaur 1", "pikachu 1", "staryu 1", "eevee (shiny) 1"], self.pokedex("ash"))
        self.check("Misty loses one Staryu and gets Pikachu",
                   self.pokedex("misty") == ["squirtle 1", "pikachu 1", "staryu 2"], self.pokedex("misty"))
        self.check("both Pokedex checksums are valid after the trade", self.hash_ok("ash") and self.hash_ok("misty"))
        rc, out = self.catch("ash")
        self.check("catching still works after a trade", rc == 0 and "modified outside" not in out, out[-300:])
        got = self.achievements("ash")
        self.check("after a first real trade: 'Nice doing business with you' unlocked",
                   "Nice doing business with you" in got, got)
        # The Staryu Ash just received (his only one) stays with him: it can't be traded on.
        self.set_pokedex("ash", ["bulbasaur 1", "pikachu 1", "staryu 1"], keep_history=True)
        self.set_pokedex("misty", ["squirtle 1", "pikachu 1", "staryu 2"], keep_history=True)
        r = self.trade("staryu", "squirtle")
        self.check("a Pokemon received in a trade can't be traded on: refused, nothing changes on either side",
                   r["ash"].get("outcome") == "failed" and "stay with you" in str(r["ash"].get("detail"))
                   and self.pokedex("ash") == ["bulbasaur 1", "pikachu 1", "staryu 1"]
                   and self.pokedex("misty") == ["squirtle 1", "pikachu 1", "staryu 2"] and not self.pending("misty"),
                   (r["ash"].get("outcome"), r["ash"].get("detail"), self.pokedex("ash"), self.pokedex("misty")))
        # A Staryu he caught himself can go, and Misty getting a Staryu back earns 'Boomerang'.
        self.set_pokedex("ash", ["bulbasaur 1", "pikachu 1", "staryu 2"], keep_history=True)
        r = self.trade("staryu", "squirtle")
        got = self.achievements("misty")
        self.check("Misty gets a Staryu back after trading one away: 'Boomerang' unlocked",
                   r["ash"].get("outcome") == "done" and "Boomerang" in got, (r["ash"].get("outcome"), got))

        # 2. Trading away the last one removes it; shiny stays shiny
        self.set_pokedex("ash", ash0); self.set_pokedex("misty", misty0)
        r = self.trade("eevee:shiny", "squirtle")
        self.check("trading a shiny: 'That's very generous!' for the giver, 'Special Delivery' for the receiver",
                   "That's very generous!" in self.achievements("ash") and "Special Delivery" in self.achievements("misty"),
                   (self.achievements("ash"), self.achievements("misty")))
        self.check("shiny trade: Ash's last shiny Eevee is gone, Misty has it as shiny",
                   "eevee (shiny) 1" not in self.pokedex("ash") and "eevee (shiny) 1" in self.pokedex("misty")
                   and "squirtle 1" in self.pokedex("ash") and "squirtle 1" not in self.pokedex("misty"),
                   (self.pokedex("ash"), self.pokedex("misty")))

        # 3. Declined / cancelled trades change nothing
        # (cancelling only works before the trade starts, i.e. while the other
        # trainer hasn't confirmed yet - so the other one confirms slowly)
        for fault_who, fault in (("misty", "decline"), ("ash", "cancel_after_confirm"), ("misty", "cancel_after_confirm")):
            self.set_pokedex("ash", ash0); self.set_pokedex("misty", misty0)
            other = "ash" if fault_who == "misty" else "misty"
            r = self.trade("pikachu", "staryu", **{f"{fault_who}_fault": fault, f"{other}_fault": "slow_confirm"})
            self.check(f"{fault} ({fault_who}): nothing traded on either side",
                       self.pokedex("ash") == ash0 and self.pokedex("misty") == misty0
                       and r["ash"].get("outcome") == "failed" and r["misty"].get("outcome") == "failed",
                       (r, self.pokedex("ash"), self.pokedex("misty")))

        # 4. Offering a Pokemon you don't have
        self.set_pokedex("ash", ash0); self.set_pokedex("misty", misty0)
        r = self.trade("mewtwo", "staryu")
        self.check("offering a Pokemon you don't own: refused, nothing changes, nothing left pending",
                   self.pokedex("ash") == ash0 and self.pokedex("misty") == misty0
                   and not self.pending("misty") and r["misty"].get("outcome") == "failed", (r, self.pokedex("misty")))
        # ...and the other order: the one who can't complete confirms first
        self.set_pokedex("ash", ash0); self.set_pokedex("misty", misty0)
        r = self.trade("mewtwo", "staryu", misty_fault="slow_confirm")
        self.check("offering a Pokemon you don't own (confirming first): nothing changes",
                   self.pokedex("ash") == ash0 and self.pokedex("misty") == misty0 and not self.pending("misty"),
                   (r, self.pokedex("misty")))
        # A cancel that comes too late is refused, and the trade completes on both sides
        self.set_pokedex("ash", ash0); self.set_pokedex("misty", misty0)
        r = self.trade("pikachu", "staryu", ash_fault="cancel_after_confirm", misty_fault="none")
        traded = (self.pokedex("ash") == ["bulbasaur 1", "pikachu 1", "staryu 1", "eevee (shiny) 1"]
                  and self.pokedex("misty") == ["squirtle 1", "pikachu 1", "staryu 2"])
        unchanged = self.pokedex("ash") == ash0 and self.pokedex("misty") == misty0
        self.check("a cancel racing the other trainer's confirm: either both traded or neither",
                   (traded and r["ash"].get("cancelled") is False) or (unchanged and r["ash"].get("cancelled") is True),
                   (r["ash"].get("cancelled"), self.pokedex("ash"), self.pokedex("misty")))

        # 5. Crashes at every step: never lost, never duplicated, settles when they meet again
        cases = [
            ("ash", "die_before_confirm", "unchanged"),
            ("ash", "die_after_confirm", "unchanged"),
            ("misty", "die_after_confirm", "unchanged"),
            ("ash", "die_before_ready", "traded"),
            ("misty", "die_before_ready", "traded"),
            ("ash", "die_after_ready", "traded"),
            ("misty", "die_after_ready", "traded"),
        ]
        for who, fault, expect in cases:
            self.set_pokedex("ash", ash0); self.set_pokedex("misty", misty0)
            self.trade("pikachu", "staryu", **{f"{who}_fault": fault})
            before = (self.pokedex("ash"), self.pokedex("misty"))
            total_before = sum(int(l.split()[-1]) for l in before[0] + before[1])
            original = sum(int(l.split()[-1]) for l in ash0 + misty0)
            self.check(f"{who} crashes ({fault}): no Pokemon created from nothing",
                       total_before <= original, before)
            self.settle()
            a, m = self.pokedex("ash"), self.pokedex("misty")
            traded = (a == ["bulbasaur 1", "pikachu 1", "staryu 1", "eevee (shiny) 1"]
                      and m == ["squirtle 1", "pikachu 1", "staryu 2"])
            unchanged = a == ash0 and m == misty0
            self.check(f"{who} crashes ({fault}): after meeting again the trade is {expect} on both sides",
                       traded if expect == "traded" else unchanged, (a, m))
            self.check(f"{who} crashes ({fault}): checksums valid, nothing left pending",
                       self.hash_ok("ash") and self.hash_ok("misty") and not self.pending("ash") and not self.pending("misty"))

        # 5b. Each Pokemon's story travels with it, and comes back if cancelled
        self.set_pokedex("ash", ["pikachu 2"]); self.set_pokedex("misty", ["staryu 2"])
        seeded = self.collection("ash", """
import random
with trade_store.pokedex_lock():
    collection.reconcile()                       # the 2 Pikachu appear (from before 1.0)
# give them known natures, like two real catches would have
recs = collection.of_kind("pikachu")
events = []
for rec, nature in zip(recs, ("Jolly", "Timid")):
    collection._append({"e": "released", "id": rec["id"]},
                       {"e": "caught", "id": rec["id"], "pokemon": {"name": "pikachu", "shiny": False,
                        "caught_at": "2026-11-03T09:41:00+00:00", "nature": nature, "catch_no": 1,
                        "original_trainer": "Ash", "history": []}})
print(json.dumps(sorted(r["nature"] for r in collection.of_kind("pikachu"))))""")
        self.check("older Pokemon get records; a catch's details are stored", seeded == ["Jolly", "Timid"], seeded)
        r = self.trade("pikachu", "staryu", ash_pick="Timid")
        ash_left = self.collection("ash", "print(json.dumps([r['nature'] for r in collection.of_kind('pikachu')]))")
        got = self.collection("misty", "print(json.dumps(collection.of_kind('pikachu')))")
        self.check("the exact Pokemon chosen is the one that leaves (Timid goes, Jolly stays)",
                   r["ash"].get("outcome") == "done" and ash_left == ["Jolly"], (r["ash"].get("outcome"), ash_left))
        rec = got[0] if isinstance(got, list) and got else {}
        self.check("its story arrives with it: nature, catch date, original trainer, and this trade",
                   rec.get("nature") == "Timid" and rec.get("original_trainer") == "Ash"
                   and rec.get("caught_at", "").startswith("2026-11-03")
                   and (rec.get("history") or [{}])[-1].get("from") == "Ash"
                   and (rec.get("history") or [{}])[-1].get("to") == "Misty", rec)
        # cancelled: Jolly must come back exactly as it was
        self.set_pokedex("ash", ["pikachu 1"], keep_history=True); self.set_pokedex("misty", ["staryu 2"], keep_history=True)
        before = self.collection("ash", "print(json.dumps(collection.of_kind('pikachu')))")
        self.trade("pikachu", "staryu", ash_pick="Jolly", ash_fault="cancel_after_confirm", misty_fault="slow_confirm")
        after = self.collection("ash", "print(json.dumps(collection.of_kind('pikachu')))")
        self.check("a cancelled trade gives back the very same Pokemon, story intact",
                   isinstance(before, list) and before == after and after and after[0]["nature"] == "Jolly", (before, after))

        # 5c. Nicknames and met level travel; favourites are refused
        self.set_pokedex("ash", ["pikachu 1"]); self.set_pokedex("misty", ["staryu 1"])
        self.collection("ash", """
with trade_store.pokedex_lock():
    rec = collection.of_kind("pikachu")[0]
collection._append({"e": "released", "id": rec["id"]},
                   {"e": "caught", "id": rec["id"], "pokemon": {"name": "pikachu", "shiny": False,
                    "caught_at": "2026-11-03T09:41:00+00:00", "nature": "Jolly", "catch_no": 1,
                    "original_trainer": "Ash", "history": [], "met_level": 7}})
collection.set_nickname(rec["id"], "Sparky")
print("{}")""")
        r = self.trade("pikachu", "staryu", ash_pick="Jolly")
        got = self.collection("misty", "print(json.dumps(collection.of_kind('pikachu')))")
        rec = got[0] if isinstance(got, list) and got else {}
        self.check("a nickname and 'met at Lv' travel with the Pokemon",
                   r["ash"].get("outcome") == "done" and rec.get("nickname") == "Sparky" and rec.get("met_level") == 7,
                   (r["ash"].get("outcome"), rec))
        self.set_pokedex("ash", ["pikachu 1"]); self.set_pokedex("misty", ["staryu 1"])
        self.collection("ash", """
with trade_store.pokedex_lock():
    rec = collection.of_kind("pikachu")[0]
collection.set_favourite(rec["id"], True)
print("{}")""")
        r = self.trade("pikachu", "staryu")
        self.check("a ♥ favourite can't be traded: refused, nothing changes on either side",
                   r["ash"].get("outcome") == "failed" and "favourite" in str(r["ash"].get("detail"))
                   and self.pokedex("ash") == ["pikachu 1"] and self.pokedex("misty") == ["staryu 1"]
                   and not self.pending("misty"), (r["ash"].get("detail"), self.pokedex("ash"), self.pokedex("misty")))

        # 6. Five trades a day
        self.set_pokedex("ash", ["pikachu 10"]); self.set_pokedex("misty", ["staryu 10"])
        outcomes = [self.trade("pikachu", "staryu")["ash"].get("outcome") for _ in range(6)]
        self.check("5 trades allowed per day, the 6th is refused", outcomes == ["done"] * 5 + ["failed"], outcomes)
        got = self.achievements("ash")
        self.check("5 trades in a day: 'Regular at the Trade Centre' and 'Busy day at the Trade Centre'",
                   {"Regular at the Trade Centre", "Busy day at the Trade Centre"} <= got, got)
        self.check("after the limit: exactly 5 traded each way",
                   self.pokedex("ash") == ["pikachu 5", "staryu 5"] and self.pokedex("misty") == ["pikachu 5", "staryu 5"],
                   (self.pokedex("ash"), self.pokedex("misty")))

        # 7. Tampering
        self.set_pokedex("ash", ash0); self.set_pokedex("misty", misty0)
        dex = os.path.join(self.app("ash"), "pokedex.txt")
        os.chmod(dex, 0o644)
        with open(dex, "a") as f:
            f.write("mew 99\n")
        r = self.trade("pikachu", "staryu")
        self.check("hand-edited Pokedex: trade refused, other trainer unchanged",
                   r["ash"].get("outcome") == "failed" and self.pokedex("misty") == misty0, (r["ash"], self.pokedex("misty")))
        self.set_pokedex("ash", ash0); self.set_pokedex("misty", misty0)
        self.trade("pikachu", "staryu")
        log = os.path.join(self.app("ash"), "trade", "trades.log")
        lines = open(log).read().splitlines()
        lines[0] = lines[0].replace('"pikachu"', '"mew"')
        with open(log, "w") as f:
            f.write("\n".join(lines) + "\n")
        r = self.trade("pikachu", "staryu")
        self.check("edited trade history: trading refused", r["ash"].get("outcome") == "failed", r["ash"])

        # 7b. Junk connections don't stop a real trade
        self.set_pokedex("ash", ash0); self.set_pokedex("misty", misty0)
        r = self.trade("pikachu", "staryu", flood=True)
        self.check("12 junk/oversized/silent connections during a trade: the real trade still completes",
                   r["ash"].get("outcome") == "done" and r["misty"].get("outcome") == "done", r)

        # 8. Identity checks
        self.set_pokedex("ash", ash0); self.set_pokedex("misty", misty0)
        r = self.trade("pikachu", "staryu", ash_mode="connect_wrong_fp")
        self.check("connecting to a trainer whose identity doesn't match is refused",
                   r["ash"].get("outcome") == "refused", r["ash"])

        # 9. Trades and new terminals at the same time
        self.set_pokedex("ash", ["pikachu 3"]); self.set_pokedex("misty", ["staryu 3"])
        catches = []
        threads = [threading.Thread(target=lambda: catches.append(self.catch("ash"))) for _ in range(15)]
        for t in threads:
            t.start()
        r = self.trade("pikachu", "staryu")
        for t in threads:
            t.join()
        total = sum(int(l.split()[-1]) for l in self.pokedex("ash"))
        # 3 Pokemon + 15 catches, minus 1 traded away, plus 1 received = 18
        self.check("15 terminals catching during a trade: every catch and the trade recorded",
                   r["ash"].get("outcome") == "done" and total == 18,
                   (r["ash"].get("outcome"), total, self.pokedex("ash")))
        self.check("...with a valid checksum and no catch refused", self.hash_ok("ash") and all(rc == 0 for rc, _ in catches),
                   [o[-200:] for rc, o in catches if rc])

        # 10. Interrupted write is repaired by the next terminal
        self.set_pokedex("ash", ash0)
        trade_dir = os.path.join(self.app("ash"), "trade")
        staged = os.path.join(trade_dir, "pokedex.staged")
        with open(staged, "w") as f:
            f.write("mew 1\n")
        with open(os.path.join(trade_dir, "inflight.json"), "w") as f:
            json.dump({"trade_id": "f" * 64, "event": "committed", "new_hash": hashlib.sha256(b"mew 1\n").hexdigest()}, f)
        rc, out = self.catch("ash")
        # Applied, the staged Pokedex (just a Mew) would replace all of Ash's Pokemon. (Not
        # "no Mew": the catch itself is random, and can be a Mew.)
        kinds = lambda dex: {line.rsplit(" ", 1)[0] for line in dex}
        self.check("a half-finished write with no journal entry is discarded, not applied",
                   rc == 0 and kinds(ash0) <= kinds(self.pokedex("ash")) and self.hash_ok("ash")
                   and not os.path.exists(staged), (rc, out[-200:], self.pokedex("ash")))
        # 12. Updating poketerm keeps the trading identity and history
        self.set_pokedex("ash", ash0); self.set_pokedex("misty", misty0)
        self.trade("pikachu", "staryu")
        trade_dir = os.path.join(self.app("ash"), "trade")
        before = {n: open(os.path.join(trade_dir, n), "rb").read() for n in ("identity.crt", "identity.key", "trades.log")}
        home = self.homes["ash"]
        env = dict(os.environ, HOME=home, POKETERM_REAL_HOME=home, POKETERM_ZSHRC=os.path.join(home, ".zshrc"))
        r = subprocess.run(["bash", os.path.join(REPO, "install.sh"), "--update"], env=env, capture_output=True, text=True)
        after = {n: open(os.path.join(trade_dir, n), "rb").read() for n in before}
        self.check("update keeps the trading identity and trade history", r.returncode == 0 and before == after,
                   r.stdout[-300:])
        backups = sorted(os.listdir(os.path.join(self.app("ash"), "backups")))
        key = os.path.join(self.app("ash"), "backups", backups[-1], "trade", "identity.key")
        self.check("update backup includes trade data, with the private key still private",
                   os.path.exists(key) and (os.stat(key).st_mode & 0o077) == 0, key)

        # 10b. Nickname and favourite on a real Pokedex entry page
        self.set_pokedex("ash", ["bulbasaur 1"])
        f = entry_actions(self)
        self.check("entry page: f marks a favourite, n sets a nickname, both saved", f.get("ok"), f)

        # 10b1. A catch in another terminal shows up in the open Pokedex
        self.set_pokedex("ash", ["bulbasaur 1"])
        self.repo_gen1 = open(os.path.join(REPO, "files", "gen_files", "gen1_list.txt")).read().split()
        f = live_catch_actions(self)
        self.check("open Pokedex: a Pokemon caught in another terminal shows up without reopening it "
                   "(and it doesn't redraw while nothing changes)", f.get("ok"), f)

        # 10b2. The settings page
        f = settings_actions(self)
        self.check("settings page: untick a generation, keep the last one, 'a' for all, turn details off",
                   f.get("ok"), f)
        try:
            os.unlink(os.path.join(self.app("ash"), "settings.conf"))
        except FileNotFoundError:
            pass

        # 10b4. The battle menu, gyms and bag
        f = battle_menu_actions(self)
        self.check("battle menu: b opens it, with the gyms (8 + Elite Four) and your bag", f.get("ok"), f)

        # 10b5. Leaving a battle half way counts as a loss
        f = battle_quit_actions(self)
        self.check("leaving a battle half way is a loss: Ctrl+C, closing the window, or killed (counted next time)",
                   f.get("ok"), f)

        # 10b3. The catch history page
        f = history_actions(self)
        self.check("catch history page: h opens it from the Pokedex, b comes back", f.get("ok"), f)

        # 10b4. Full screen: nothing in the scroll history, the mouse wheel closes nothing
        self.set_pokedex("ash", ["bulbasaur 1"])
        f = scroll_actions(self)
        self.check("full screen: every page (and the trade page) leaves nothing in the scroll history, quitting "
                   "gives the terminal back, and the mouse wheel neither closes pages nor shows ^[[A", f.get("ok"), f)

        # 10b6. Battling a trainer nearby: invites both ways at once, and taking your time
        f = battle_invite_actions(self)
        self.check("network battles: when both trainers pick each other at once, one invite goes ahead at once "
                   "(same pairing code); a slow team-size choice still reaches the other trainer; an invite "
                   "arriving while you choose 3 or 6 is shown straight away", f.get("ok"), f)

        # 10b5. Switching generations from the list
        f = gen_switch_actions(self)
        self.check("Pokedex: 1-8 switch to that generation's Pokedex, and each remembers your place",
                   f.get("ok"), f)

        # 10c. Search in the real Pokedex
        self.set_pokedex("ash", ash0)
        f = search_actions(self)
        self.check("Pokedex search: / jumps to Mewtwo, switches generation for Pichu, handles no match and Esc",
                   f.get("ok"), f)

        # 11. The real screens, two windows, found automatically and by address
        for by_address in (False, True):
            how = "typed address" if by_address else "found on the network"
            self.set_pokedex("ash", ash0); self.set_pokedex("misty", misty0)
            f = ui_trade(self, by_address)
            if not by_address and "[ >] Misty" in f.get("error", ""):     # Misty never showed up at all
                print(f"SKIP trade screens, {how}: this network doesn't allow discovery (multicast/broadcast)")
                continue
            ok = (f.get("complete") and f.get("code_a") == f.get("code_b") and f.get("animations")
                  and f.get("traded_label") and f.get("picker") and f.get("trade_search")
                  and f.get("exit_Ash") == 0 and f.get("exit_Misty") == 0
                  and f.get("history") == {"Ash": [], "Misty": []}
                  and self.pokedex("ash") == ["bulbasaur 1", "pikachu 1", "staryu 1", "eevee (shiny) 1"]
                  and self.pokedex("misty") == ["squirtle 1", "pikachu 1", "staryu 2"])
            self.check(f"trade screens ({how}): search, pick which one, codes match, animations, Pokedexes, 'Traded', "
                       f"nothing in the scroll history", ok,
                       {k: v for k, v in f.items() if k != "screen"} if ok else f)
        return self.failures

    def python(self, who):
        """The Python poketerm itself uses for this trainer (its own, if installed)."""
        own = os.path.join(self.homes[who], ".local/share/poketerm-python/bin/python3")
        return own if os.access(own, os.X_OK) else sys.executable

    def collection(self, who, code):
        """Run Python against this trainer's individual-Pokemon records."""
        r = subprocess.run([self.python(who), "-c", "import collection, json, trade_store\n" + code],
                           cwd=self.app(who), env=dict(os.environ, HOME=self.homes[who]), capture_output=True, text=True)
        try:
            return json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"error": r.stderr[-400:]}

    def achievements(self, who):
        """Run the achievement check for this trainer; return the trading ones they have."""
        code = ("import achievements as a, json; a.check_pokedex_achievements(); "
                "print(json.dumps([h['name'] for h in a.load_trainer()['hall_of_fame'] if h['category'] == 'trade']))")
        r = subprocess.run([self.python(who), "-c", code], cwd=self.app(who),
                           env=dict(os.environ, HOME=self.homes[who]), capture_output=True, text=True)
        try:
            return set(json.loads(r.stdout.strip().splitlines()[-1]))
        except (ValueError, IndexError):
            return {"ERROR: " + r.stderr[-300:]}

    def pending(self, who):
        r = subprocess.run([self.python(who), "-c", "import trade_store as s; print(len(s.pending_trades()))"],
                           cwd=self.app(who), env=dict(os.environ, HOME=self.homes[who]), capture_output=True, text=True)
        return r.stdout.strip() != "0"


# ---------------------------------------------------------------------------
# Two real Pokedex windows, driven through pseudo-terminals like a person would
# ---------------------------------------------------------------------------
class Term:
    ANSI = None
    ALL = []

    def __init__(self, name, home):
        import pty, fcntl, termios, struct, re
        Term.ANSI = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Z0-9]")
        self.name, self.buf = name, b""
        self.log = b""                  # what was drawn before the last mark()
        pid, fd = pty.fork()
        if pid == 0:
            # Like a real terminal window: Ctrl+C works. (test.sh runs these tests in the
            # background, and background commands start with Ctrl+C ignored.)
            import signal
            signal.signal(signal.SIGINT, signal.SIG_DFL)
            os.environ.update(HOME=home, TERM="xterm-256color", LANG=os.environ.get("LANG", "C.UTF-8"),
                              PATH=f"{home}/.local/bin:{os.environ['PATH']}", POKETERM_OFFLINE="1")
            os.execvp("pokedex", ["pokedex"])
        self.pid, self.fd = pid, fd
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 100, 0, 0))
        Term.ALL.append(self)

    def pump(self, t=0.1):
        import select
        end = time.time() + t
        while time.time() < end:
            fds = {x.fd: x for x in Term.ALL if x.fd is not None}
            if not fds:
                return
            r, _, _ = select.select(list(fds), [], [], 0.05)
            for fd in r:
                try:
                    fds[fd].buf += os.read(fd, 65536)
                except OSError:
                    fds[fd].fd = None

    def text(self):
        return Term.ANSI.sub(b"", self.buf).decode("utf-8", "replace")

    def mark(self):
        self.log += self.buf
        self.buf = b""

    def everything(self):
        """Every byte the window has drawn since it opened."""
        return self.log + self.buf

    def wait(self, pattern, timeout=25):
        import re
        end = time.time() + timeout * patience()
        while time.time() < end:
            self.pump(0.2)
            m = re.search(pattern, self.text())
            if m:
                return m
        raise TimeoutError(f"{self.name}: no {pattern!r} on screen")

    def send(self, keys):
        os.write(self.fd, keys.encode())

    def close(self):
        """Stop the window. Our end of its terminal is closed *before* waiting:
        a process can't finish exiting while its screen output is unread, so
        waiting first could hang forever. Never waits more than 5 seconds."""
        try:
            os.kill(self.pid, 9)
        except OSError:
            pass
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
        end = time.time() + 5
        while time.time() < end:
            try:
                if os.waitpid(self.pid, os.WNOHANG)[0]:
                    break
            except ChildProcessError:
                break
            time.sleep(0.05)
        if self in Term.ALL:
            Term.ALL.remove(self)


def entry_actions(runner):
    """Open Bulbasaur's entry, press f, then n and type a nickname."""
    import re
    found = {}
    path = os.path.join(runner.app("ash"), "trainer.json")
    data = json.load(open(path)); data["name"] = "Ash"; json.dump(data, open(path, "w"))
    A = Term("Ash", runner.homes["ash"])
    try:
        A.wait(r"Page 1/"); A.mark(); A.send("\r")
        A.wait(r"YOUR BULBASAUR"); A.mark(); A.send("f"); A.wait(r"♥ Favourite")
        A.mark(); A.send("n"); A.wait(r"Nickname:")
        for ch in "Leafy":
            A.send(ch)
        A.pump(0.4); A.mark(); A.send("\r"); A.wait(r'"Leafy"')
        A.send("b"); A.wait(r"Page 1/"); A.send("q")
        saved = runner.collection("ash", "print(json.dumps(collection.of_kind('bulbasaur')))")
        rec = saved[0] if isinstance(saved, list) and saved else {}
        found["saved"] = {k: rec.get(k) for k in ("nickname", "favourite")}
        found["ok"] = rec.get("nickname") == "Leafy" and rec.get("favourite") is True
    except (TimeoutError, OSError) as e:
        found["error"] = str(e); found["screen"] = A.text()[-1200:]
    finally:
        if A in Term.ALL:
            A.close()
    return found


def live_catch_actions(runner):
    """With the Pokedex open, catch a Pokemon in another terminal (the real
    poketerm script): the open list shows it within a few seconds, and while
    nothing changes it doesn't keep redrawing."""
    import re
    found = {}
    conf = os.path.join(runner.app("ash"), "settings.conf")
    with open(conf, "w") as f:
        f.write("generations=1\n")                    # so it's on the Gen 1 list that's open
    A = Term("Ash", runner.homes["ash"])
    try:
        A.wait(r"Page 1/"); A.wait(r"Caught 1 of 151")
        A.pump(CHECK_SECONDS + 1); A.mark(); A.pump(CHECK_SECONDS * 2 + 1)
        found["quiet"] = A.buf == b""                  # no redraws while nothing changes
        code, out = runner.catch("ash")
        found["catch"] = code
        gen1 = set((runner.repo_gen1 or []))
        names = {l.split()[0] for l in runner.pokedex("ash")}
        expected = len(names & gen1)
        A.mark(); A.wait(rf"Caught {expected} of 151", timeout=10)
        found["shown"] = expected
        found["ok"] = found["quiet"] and code == 0 and expected >= 1
        A.send("q")
    except (TimeoutError, OSError) as e:
        found["error"] = str(e); found["screen"] = A.text()[-800:]
    finally:
        if A in Term.ALL:
            A.close()
        try:
            os.unlink(conf)
        except FileNotFoundError:
            pass
    return found


CHECK_SECONDS = 2               # pokedex.CHECK_EVERY


def settings_actions(runner):
    """Use the real settings page: untick Gen 1, try to untick the last one, 'a' for all."""
    found = {}
    conf = os.path.join(runner.app("ash"), "settings.conf")
    try:
        os.unlink(conf)
    except FileNotFoundError:
        pass
    A = Term("Ash", runner.homes["ash"])
    try:
        A.wait(r"Page 1/"); A.mark(); A.send("s"); A.wait(r"Catch Pokemon from")
        A.mark(); A.send("\r"); A.wait(r"Saved")
        found["gen1_off"] = "generations=2,3,4,5,6,7,8" in open(conf).read()
        for g in range(2, 8):                         # untick 2..7: only Gen 8 left
            A.send("\x1b[B"); A.pump(0.15); A.send("\r"); A.pump(0.3)
        A.mark(); A.send("\x1b[B"); A.pump(0.15); A.send("\r")
        A.wait(r"At least one generation has to stay on")
        found["last_kept"] = "generations=8" in open(conf).read()
        A.mark(); A.send("a"); A.wait(r"All 8 generations on")
        found["all_on"] = "generations=1,2,3,4,5,6,7,8" in open(conf).read()
        A.send("\x1b[B"); A.pump(0.15); A.mark(); A.send("\r"); A.wait(r"Saved")
        found["details_off"] = "system_details=off" in open(conf).read()
        A.mark(); A.send("b"); A.wait(r"Page 1/"); A.send("q")
    except (TimeoutError, OSError) as e:
        found["error"] = str(e); found["screen"] = A.text()[-1500:]
    finally:
        if A in Term.ALL:
            A.close()
    found["ok"] = all(found.get(k) for k in ("gen1_off", "last_kept", "all_on", "details_off"))
    return found


def battle_menu_actions(runner):
    """Open the battle menu with b, look at the gyms and the bag, and come back."""
    import re
    found = {}
    A = Term("Ash", runner.homes["ash"])
    try:
        A.wait(r"Page 1/"); A.mark(); A.send("b"); A.wait(r"Gyms & Elite Four"); found["menu"] = True
        A.mark(); A.send("3"); A.wait(r"Brock"); found["gyms"] = bool(re.search(r"ELITE FOUR", A.text()) and re.search(r"Lance", A.text()))
        A.mark(); A.send("b"); A.wait(r"Gyms & Elite Four")
        A.mark(); A.send("4"); A.wait(r"YOUR BAG"); found["bag"] = True
        A.mark(); A.send("b"); A.wait(r"Gyms & Elite Four")
        A.mark(); A.send("b"); A.wait(r"Page 1/"); found["back"] = True
        A.send("q")
    except (TimeoutError, OSError) as e:
        found["error"] = str(e); found["screen"] = A.text()[-1500:]
    finally:
        if A in Term.ALL:
            A.close()
    found["ok"] = all(found.get(k) for k in ("menu", "gyms", "bag", "back"))
    return found


def battle_quit_actions(runner):
    """Leaving a practice battle half way counts as a loss: Ctrl+C, closing the
    window (SIGHUP), and a hard kill (counted the next time the Pokedex opens)."""
    import json, re, signal
    found = {}
    log = os.path.join(runner.app("ash"), "battles.log")
    pending = os.path.join(runner.app("ash"), "battle_in_progress.json")

    def battles():
        try:
            return [json.loads(l) for l in open(log) if l.strip()]
        except OSError:
            return []

    def into_battle(T):
        T.wait(r"Page 1/"); T.mark(); T.send("b"); T.wait(r"Gyms & Elite Four")
        T.mark(); T.send("2"); T.wait(r"WHO DO YOU WANT TO BATTLE")
        T.mark(); T.send("\r"); T.wait(r"Three")
        T.mark(); T.send("3"); T.wait(r"Pick 3")
        for _ in range(3):
            T.send("\r"); T.pump(0.3); T.send("\x1b[B"); T.pump(0.3)
        T.mark(); T.send("c"); T.wait(r"s Switch", timeout=40)       # the battle is on: choose a move

    def gone(T, seconds=10):
        end = time.time() + seconds
        while time.time() < end:
            T.pump(0.2)
            try:
                if os.waitpid(T.pid, os.WNOHANG)[0]:
                    return True
            except ChildProcessError:
                return True
        return False

    runner.set_pokedex("ash", ["bulbasaur 1", "charmander 1", "squirtle 1", "pikachu 1"])   # a team of 3 to pick
    before = len(battles())
    try:
        A = Term("Ash", runner.homes["ash"])                       # 1. Ctrl+C mid-battle
        into_battle(A)
        found["pending"] = os.path.exists(pending)
        A.pump(1.0)                                                # let the move menu settle
        A.send("\x03")
        found["ctrl_c_exits"] = gone(A, 20)
        if not found["ctrl_c_exits"]:
            found["after_ctrl_c"] = A.text()[-1200:]
        b = battles()
        found["ctrl_c_loss"] = (len(b) == before + 1 and b[-1]["kind"] == "practice" and not b[-1]["won"]
                                and b[-1]["forfeit"] and b[-1]["xp"] == 0 and not os.path.exists(pending))
        A.close()
        B = Term("Ash", runner.homes["ash"])                       # 2. the window closes (SIGHUP)
        into_battle(B)
        os.kill(B.pid, signal.SIGHUP)
        found["hangup_exits"] = gone(B)
        b = battles()
        found["hangup_loss"] = len(b) == before + 2 and not b[-1]["won"] and not os.path.exists(pending)
        B.close()
        C = Term("Ash", runner.homes["ash"])                       # 3. killed outright: counted next time
        into_battle(C)
        os.kill(C.pid, signal.SIGKILL)
        gone(C)
        C.close()
        found["kill_leaves_note"] = os.path.exists(pending) and len(battles()) == before + 2
        D = Term("Ash", runner.homes["ash"])
        D.wait(r"You left a battle before it ended")
        found["told"] = bool(re.search(r"counts as a loss", D.text()))
        b = battles()
        found["kill_loss"] = len(b) == before + 3 and not b[-1]["won"] and not os.path.exists(pending)
        D.mark(); D.send(" "); D.wait(r"Page 1/"); D.send("q")
    except (TimeoutError, OSError) as e:
        found["error"] = str(e)
        found["screen"] = Term.ALL[-1].text()[-1500:] if Term.ALL else ""
    finally:
        for t in list(Term.ALL):
            t.close()
    found["ok"] = all(found.get(k) for k in ("pending", "ctrl_c_exits", "ctrl_c_loss", "hangup_exits", "hangup_loss",
                                             "kill_leaves_note", "told", "kill_loss"))
    return found


def history_actions(runner):
    """Open the real catch history page with h, and come back with b."""
    import re
    found = {}
    A = Term("Ash", runner.homes["ash"])
    try:
        A.wait(r"Page 1/"); A.mark(); A.send("h"); A.wait(r"CATCH HISTORY")
        found["opened"] = True
        found["content"] = bool(re.search(r"No catch times recorded yet|First catch", A.text()))
        A.mark(); A.send("b"); A.wait(r"Page 1/"); found["back"] = True
        A.send("q")
    except (TimeoutError, OSError) as e:
        found["error"] = str(e); found["screen"] = A.text()[-1500:]
    finally:
        if A in Term.ALL:
            A.close()
    found["ok"] = all(found.get(k) for k in ("opened", "content", "back"))
    return found


def search_actions(runner):
    """Use / in the real Pokedex: jump to Mewtwo, to Pichu in Gen 2, a miss, and Esc."""
    found = {}
    A = Term("Ash", runner.homes["ash"])
    try:
        A.wait(r"Page 1/")
        A.mark(); A.send("/"); A.wait(r"Search:")
        for ch in "mewtwo":
            A.send(ch)
        A.pump(0.4); A.mark(); A.send("\r")
        A.wait(r"> ?150\s+Mewtwo|150\s+Mewtwo"); A.wait(r"Page \d+/")       # pages vary with window size
        found["mewtwo"] = True
        A.mark(); A.send("/"); A.wait(r"Search:")
        for ch in "pichu":
            A.send(ch)
        A.pump(0.4); A.mark(); A.send("\r"); A.wait(r"GENERATION 2 POKEDEX")
        found["other_generation"] = True
        A.mark(); A.send("/"); A.wait(r"Search:")
        for ch in "zzzz":
            A.send(ch)
        A.wait(r"No Pokemon match"); found["no_match"] = True
        A.mark(); A.send("\x1b"); A.wait(r"GENERATION 2 POKEDEX"); found["escape"] = True
        A.send("q")
    except (TimeoutError, OSError) as e:
        found["error"] = str(e); found["screen"] = A.text()[-1500:]
    finally:
        if A in Term.ALL:
            A.close()
    found["ok"] = all(found.get(k) for k in ("mewtwo", "other_generation", "no_match", "escape"))
    return found


def scrolled_rows(out, rows=50):
    """How many rows `out` would push off the top of a window `rows` tall (into
    the terminal's scroll history). Follows cursor positioning and line feeds,
    which is all poketerm draws with."""
    import re
    y, scrolled = 1, 0
    for m in re.finditer(rb"\x1b\[(\d*)(?:;\d*)?H|\n", out):
        if m.group(0) == b"\n":
            if y >= rows:
                scrolled += 1
            else:
                y += 1
        else:
            y = min(max(int(m.group(1) or 1), 1), rows)
    return scrolled


def history_problems(out, rows=50):
    """Anything in a window's output that would leave old screens in the
    terminal's scroll history, or wipe it. Empty if there's nothing."""
    problems = []
    if not out.startswith(b"\x1b[?1049h"):
        problems.append("not on the alternate screen from the start")
    if not out.rstrip(b"\r\n").endswith(b"\x1b[?1049l"):
        problems.append("terminal not given back at the end")
    if b"\x1b[2J" in out:
        problems.append("clear screen (ESC[2J): some terminals keep the old screen")
    if b"\x1b[3J" in out:
        problems.append("ESC[3J wipes your scroll history")
    n = scrolled_rows(out, rows)
    if n:
        problems.append(f"{n} rows scrolled off the top of the window")
    return problems


def scroll_actions(runner):
    """Every page of the real Pokedex, and the trade page: nothing left in the
    scroll history, quitting gives the terminal back, and the mouse wheel
    (which sends up/down on the alternate screen) doesn't close a page."""
    found = {}
    A = Term("Ash", runner.homes["ash"])
    try:
        A.wait(r"Page 1/")
        A.mark(); A.send("\r"); A.wait(r"No\. 001  BULBASAUR")           # you have just one
        A.mark(); A.send("\x1b[A\x1b[B\x1b[A"); A.pump(0.8)
        found["entry_stays"] = "Page 1/" not in A.text()
        A.mark(); A.send("b"); A.wait(r"Page 1/")
        A.send("\x1b[B"); A.pump(0.3); A.mark(); A.send("\r"); A.wait(r"Not caught yet!")   # Ivysaur
        A.mark(); A.send("\x1b[B\x1b[A"); A.pump(0.8)
        found["not_caught_stays"] = "Page 1/" not in A.text()
        A.mark(); A.send("b"); A.wait(r"Page 1/")
        for key, title, back in (("p", r"TRAINER PROFILE", "b"), ("a", r"AWARDS", "b"),
                                 ("h", r"CATCH HISTORY", "b"), ("s", r"SETTINGS", "b"),
                                 ("/", r"Search:", "\x1b"), ("t", r"Trainers nearby", "q")):
            A.mark(); A.send(key); A.wait(title)
            A.mark(); A.send(back); A.wait(r"Page \d+/")
        found["pages"] = True
        A.mark()
        for i in range(60):                     # the mouse wheel: arrows a few ms apart, while pages redraw
            A.send("\x1b[B" if i % 3 else "\x1b[A"); time.sleep(0.004)
        A.pump(0.8)
        found["no_echo"] = "^[" not in A.text()   # not echoed onto the screen as ^[[A / ^[[B
        A.send("q")
        end = time.time() + 10
        while time.time() < end:
            A.pump(0.2)
            pid, st = os.waitpid(A.pid, os.WNOHANG)
            if pid:
                found["exit"] = os.WEXITSTATUS(st)
                break
        A.pump(0.3)
        found["history"] = history_problems(A.everything())
    except (TimeoutError, OSError) as e:
        found["error"] = str(e); found["screen"] = A.text()[-1500:]
    finally:
        if A in Term.ALL:
            A.close()
    found["ok"] = (found.get("entry_stays") and found.get("not_caught_stays") and found.get("pages")
                   and found.get("no_echo")
                   and found.get("exit") == 0 and found.get("history") == [])
    return found


def gen_switch_actions(runner):
    """1-8 switch to that generation's Pokedex, and each generation remembers
    where you were in it."""
    found = {}
    A = Term("Ash", runner.homes["ash"])
    try:
        A.wait(r"GENERATION 1 POKEDEX")
        A.send("\x1b[B\x1b[B"); A.pump(0.4)                      # down to Venusaur
        A.mark(); A.send("2"); A.wait(r"GENERATION 2 POKEDEX")
        found["next"] = "Gen 2" in A.text()
        A.mark(); A.send("8"); A.wait(r"GENERATION 8 POKEDEX")
        A.mark(); A.send("g"); A.pump(0.8)                       # not a key any more: nothing happens
        found["no_g"] = "GENERATION 8 POKEDEX" in A.text()
        A.mark(); A.send("1"); A.wait(r"GENERATION 1 POKEDEX")
        A.pump(0.4)
        found["remembered"] = "No. 003" in A.text()                  # still on Venusaur
        A.mark(); A.send("5"); A.wait(r"GENERATION 5 POKEDEX")
        found["direct"] = True
        A.send("q")
        A.pump(1.0)
    except (TimeoutError, OSError) as e:
        found["error"] = str(e); found["screen"] = A.text()[-1500:]
    finally:
        if A in Term.ALL:
            A.close()
    found["ok"] = found.get("next") and found.get("no_g") and found.get("remembered") and found.get("direct")
    return found


def battle_invite_actions(runner):
    """Battling a trainer nearby: (1) both pick each other at the same moment -
    one invite goes ahead at once, the other trainer is asked to accept it; (2)
    taking your time over "How many Pokemon each?" still gets the invite through."""
    import re
    found = {}
    for who, name in (("ash", "Ash"), ("misty", "Misty")):
        path = os.path.join(runner.app(who), "trainer.json")
        data = json.load(open(path))
        data["name"] = name
        json.dump(data, open(path, "w"))

    def open_battle_page(T):
        T.wait(r"Page 1/"); T.mark(); T.send("b"); T.wait(r"Gyms & Elite Four")
        T.mark(); T.send("1"); T.wait(r"Trainers nearby")
        return T.wait(r"Your address: [0-9.]+:(\d+)").group(1)

    def dial(T, port):
        T.mark(); T.send("c"); T.wait(r"Connect by address")
        T.send(f"127.0.0.1:{port}"); T.mark(); T.send("\r"); T.wait(r"How many Pokemon each")

    def state(T):
        text = T.text()                            # everything since the mark before choosing 3
        code = re.search(r"Pairing code: (\d{3} \d{3})", text)
        kind = "invite" if "wants to battle you" in text else "waiting" if "to accept" in text else None
        return kind, code.group(1) if code else None

    A, B = Term("Ash", runner.homes["ash"]), Term("Misty", runner.homes["misty"])
    try:
        # 1. Both pick each other at once
        port_a, port_b = open_battle_page(A), open_battle_page(B)
        dial(A, port_b); dial(B, port_a)
        A.mark(); B.mark(); A.send("3"); B.send("3")
        start, end = time.time(), time.time() + 20
        while time.time() < end:
            A.pump(0.2); B.pump(0.2)
            sa, sb = state(A), state(B)
            if sa[0] and sb[0] and sa[1] and sb[1]:
                break
        found["crossed"] = (sorted([str(sa[0]), str(sb[0])]) == ["invite", "waiting"] and sa[1] == sb[1],
                            round(time.time() - start, 1), sa, sb)
        if not found["crossed"][0]:
            raise TimeoutError(f"after both chose 3: Ash {sa}, Misty {sb}")
        found["crossed_fast"] = found["crossed"][0] and found["crossed"][1] < 8
        inviter = B if sa[0] == "invite" else A
        for T, (kind, _) in ((A, sa), (B, sb)):
            if kind == "invite":
                T.mark(); T.send("n")                   # decline: both go back to the trainers page
        inviter.wait(r"declined the battle", 20)
        for T in (A, B):
            T.mark()
        inviter.send(" ")                               # past "... declined the battle."
        for T in (A, B):
            T.send("\x1b[B")                            # a key: the page redraws
            T.wait(r"Trainers nearby", 30)
        # 2. Ash takes his time choosing how many (the other computer used to give up after 10 seconds)
        A.pump(1.0); B.pump(1.0)
        dial(A, port_b)
        A.pump(12.0); B.pump(0.1)
        A.mark(); B.mark(); A.send("6")
        B.wait(r"Ash wants to battle you, 6 against 6", 20)
        A.wait(r"Waiting for Misty to accept", 20)
        found["slow"] = True
        B.mark(); B.send("n")
        A.wait(r"declined", 20)
        # 3. Misty is still on "How many Pokemon each?" when Ash's invite arrives: it's shown to her at once
        A.mark(); A.send(" "); A.send("\x1b[B"); A.wait(r"Trainers nearby", 30)
        B.mark(); B.send("\x1b[B"); B.wait(r"Trainers nearby", 30)
        dial(B, port_a)                                  # Misty picks Ash, then leaves it there
        dial(A, port_b)
        B.mark(); A.mark(); A.send("3")
        B.wait(r"Ash wants to battle you, 3 against 3", 10)
        A.wait(r"Waiting for Misty to accept", 10)
        found["while_choosing"] = True
        B.mark(); B.send("n")
        A.wait(r"declined", 20)
        for T in (A, B):
            T.send("q")
    except (TimeoutError, OSError) as e:
        found["error"] = str(e); found["screens"] = (A.text()[-1200:], B.text()[-1200:])
    finally:
        for T in (A, B):
            if T in Term.ALL:
                T.close()
    found["ok"] = bool(found.get("crossed_fast") and found.get("slow") and found.get("while_choosing"))
    return found


def ui_trade(runner, by_address):
    """Ash offers Pikachu to Misty through the real screens. Returns a dict of findings."""
    import re
    found = {}
    for who, name in (("ash", "Ash"), ("misty", "Misty")):
        path = os.path.join(runner.app(who), "trainer.json")
        data = json.load(open(path))
        data["name"] = name
        json.dump(data, open(path, "w"))
    A, B = Term("Ash", runner.homes["ash"]), Term("Misty", runner.homes["misty"])
    try:
        for t in (A, B):
            t.wait(r"Page 1/"); t.mark(); t.send("t")
        for t in (A, B):
            t.wait(r"Trades left today: 5/5"); t.wait(r"Trainers nearby")
        # 1. Find each other
        if by_address:
            addr = B.wait(r"Your address: [0-9.]+:(\d+)").group(1)
            A.mark(); A.send("c"); A.wait(r"Connect by address")
            A.send(f"127.0.0.1:{addr}"); A.mark(); A.send("\r")
        else:
            # Other trainers on the network may be listed too: move down to Misty.
            A.wait(r"[ >] Misty\b", 15)
            for _ in range(10):
                if re.search(r"> Misty", A.text()[-4000:]):
                    break
                A.mark(); A.send("\x1b[B"); A.pump(0.6)
            A.wait(r"> Misty", 5)
            A.mark(); A.send("\r")
        # 2. Pairing code, accept
        found["code_a"] = A.wait(r"Pairing code: (\d{3} \d{3})").group(1)
        B.wait(r"Ash wants to trade with you")
        found["code_b"] = B.wait(r"Pairing code: (\d{3} \d{3})").group(1)
        B.mark(); A.mark(); B.send("y")
        # 3. Both choose (Ash: 2nd = Pikachu, Misty: 2nd = Staryu)
        A.wait(r"choose below"); B.wait(r"choose below")
        # Both have several of the Pokemon they offer, so each is asked which one to send.
        A.mark(); A.send("/"); A.wait(r"FIND A POKEMON TO TRADE")        # search for it
        for ch in "pika":
            A.send(ch)
        A.pump(0.4); A.mark(); A.send("\r"); A.wait(r"> Pikachu")
        found["trade_search"] = True
        A.mark(); A.send("\r"); A.wait(r"Which Pikachu will you send")
        found["picker"] = True
        A.mark(); A.send("\r"); A.wait(r"You give: Pikachu")
        B.send("\x1b[B"); B.mark(); B.send("\r"); B.wait(r"Which Staryu will you send")
        B.mark(); B.send("\r"); B.wait(r"You give: Staryu")
        A.wait(r"You get:\s+Staryu"); B.wait(r"You get:\s+Pikachu")
        A.mark(); A.send("y"); B.wait(r"Ash confirmed")
        B.mark(); B.send("y")
        # Each side plays two ~2.5s animations; allow for slow or busy machines.
        A.wait(r"Misty sent you Staryu!", 45); B.wait(r"Ash sent you Pikachu!", 45)
        found["animations"] = True
        for t in (A, B):
            t.wait(r"Trade complete!", 45)
        A.wait(r"Trades left today: 4/5")
        found["complete"] = True
        # The received Pokemon's Pokedex entry says who it came from.
        for t, name, other in ((A, "staryu", "Misty"), (B, "pikachu", "Ash")):
            t.mark(); t.send("q"); t.wait(r"Page 1/")
            t.mark(); t.send("/"); t.wait(r"Search:")        # jump straight to it (pages vary with window size)
            for ch in name:
                t.send(ch)
            t.pump(0.4); t.mark(); t.send("\r"); t.wait(r"Page \d+/"); t.pump(0.3)
            t.mark(); t.send("\r")
            t.wait(rf"Traded\s+from {other} on \d+ \w+ \d{{4}}")
            t.mark(); t.send("x"); t.wait(r"Page \d+/")
        found["traded_label"] = True
        for t in (A, B):
            t.mark(); t.send("q")
        for t in (A, B):
            end = time.time() + 10 * patience()
            while time.time() < end:
                t.pump(0.2)
                pid, st = os.waitpid(t.pid, os.WNOHANG)
                if pid:
                    found[f"exit_{t.name}"] = os.WEXITSTATUS(st)
                    break
        A.pump(0.3)
        found["history"] = {t.name: history_problems(t.everything()) for t in (A, B)}
    except (TimeoutError, OSError) as e:
        found["error"] = str(e)
        found["pokedexes"] = (runner.pokedex("ash"), runner.pokedex("misty"))
        found["screen"] = (A.text()[-1500:], B.text()[-1500:])
    finally:
        for t in (A, B):
            if t in Term.ALL:
                t.close()
    return found


def secrets_hex():
    import secrets
    return secrets.token_hex(8)


ANSI_STRIP = __import__("re").compile(r"\x1b\[[0-9;]*m")


def unit_tests():
    """Protocol checks that don't need two processes."""
    import tempfile
    import re
    home = tempfile.mkdtemp(prefix="poketerm-unit.")
    os.environ["HOME"] = home
    sys.path.insert(0, os.path.join(REPO, "files", "current"))
    import importlib
    import trade_store as store
    store.GEN_DIR = __import__("pathlib").Path(REPO, "files", "gen_files")
    import trade_protocol as proto
    failures = 0

    def check(desc, ok):
        nonlocal failures
        print(("PASS " if ok else "FAIL ") + desc)
        failures += 0 if ok else 1

    v = proto.Validator()
    good = proto.message("offer", pokemon={"name": "pikachu", "shiny": False})
    check("valid message accepted", v.check(dict(good))["pokemon"]["name"] == "pikachu")
    try:
        v.check(dict(good)); check("replayed message rejected", False)
    except proto.ProtocolError:
        check("replayed message rejected", True)
    for desc, msg in [
        ("old message rejected", dict(proto.message("offer", pokemon=None), ts=time.time() - 3600)),
        ("message from the future rejected", dict(proto.message("offer", pokemon=None), ts=time.time() + 3600)),
        ("unknown Pokemon rejected", proto.message("offer", pokemon={"name": "agumon", "shiny": False})),
        ("Pokemon name with escape codes rejected", proto.message("offer", pokemon={"name": "pikachu\x1b[2J", "shiny": False})),
        ("extra fields rejected", dict(proto.message("offer", pokemon=None), evil=1)),
        ("unknown message type rejected", dict(proto.message("offer", pokemon=None), type="give_me_everything")),
        ("wrong protocol version rejected", dict(proto.message("offer", pokemon=None), v=99)),
        ("non-boolean shiny rejected", proto.message("offer", pokemon={"name": "pikachu", "shiny": "yes"})),
    ]:
        try:
            proto.Validator().check(msg); check(desc, False)
        except proto.ProtocolError:
            check(desc, True)
    check("trainer names can't inject terminal codes", proto.clean_name("Ash\x1b[31m\x1b]0;pwned\x07") == "Ash[31m]0;pwned")
    check("pairing code is the same for both sides' view",
          proto.pairing_code("a" * 64, "b" * 64, "1" * 32, "2" * 32) == proto.pairing_code("a" * 64, "b" * 64, "1" * 32, "2" * 32))
    check("pairing code changes if either identity changes",
          proto.pairing_code("a" * 64, "b" * 64, "1" * 32, "2" * 32) != proto.pairing_code("a" * 64, "c" * 64, "1" * 32, "2" * 32))
    # The two crypto paths (cryptography, and the openssl command used on a
    # system Python) must understand each other's identities and signatures.
    if store.HAVE_CRYPTOGRAPHY and store.openssl_cmd():
        os.makedirs(store.TRADE_DIR, exist_ok=True)
        ident_c = store.load_identity()                       # made with cryptography
        for n in (store.KEY_FILE, store.CERT_FILE):
            n.rename(str(n) + ".c")
        store._create_identity_openssl()
        ident_o = store.Identity(store.CERT_FILE.read_text())  # made with openssl
        data = b"the exact trade terms"
        # put the cryptography-made identity back to sign with it
        for n in (store.KEY_FILE, store.CERT_FILE):
            n.rename(str(n) + ".o")
        for n in (store.KEY_FILE, store.CERT_FILE):
            os.rename(str(n) + ".c", n)
        store._key_cache.clear()
        sig_c = store.sign(ident_c, data)
        check("openssl verifies a signature made with cryptography",
              store._verify_openssl(ident_c.cert_pem, __import__("base64").b64decode(sig_c), data))
        class O:                       # the openssl-made identity, signed with openssl
            key_path, cert_pem = str(store.KEY_FILE) + ".o", ident_o.cert_pem
        sig_o = store._sign_openssl(O, data)
        check("cryptography verifies a signature made with openssl", store.verify(ident_o.cert_pem, data, sig_o))
        check("a signature doesn't verify for different terms", not store.verify(ident_o.cert_pem, b"other terms", sig_o))
        check("a signature doesn't verify with another trainer's identity", not store.verify(ident_c.cert_pem, data, sig_o))
    else:
        print("SKIP crypto interoperability: needs both cryptography and the openssl command")

    # You can't trade with yourself: you never see your own announcements,
    # and connecting to your own trade port is refused.
    os.environ["POKETERM_DISCOVERY_PORT"] = str(47400 + os.getpid() % 500)
    import trade_lan as lan
    os.makedirs(store.TRADE_DIR, exist_ok=True)
    for n in (store.KEY_FILE, store.CERT_FILE):
        if n.exists():
            n.unlink()
    me = store.load_identity()
    listener = lan.Listener(me, lambda ch: ch.close(), host="127.0.0.1")
    disc = lan.Discovery(me, "Ash", listener.port)
    time.sleep(2.5)
    check("you never appear in your own list of nearby trainers",
          all(p["fp"] != me.fingerprint for p in disc.nearby()))
    try:
        lan.connect(me, "127.0.0.1", listener.port, timeout=5)
        check("connecting to your own trade page is refused", False)
    except (lan.ChannelClosed, OSError):
        check("connecting to your own trade page is refused", True)
    if disc.interfaces:
        check("finds this computer's networks to announce on",
              all(len(i) == 3 and not i[1].startswith("127.") for i in disc.interfaces))
    else:
        print("SKIP network detection: this computer has no network")
    disc.close(); listener.close()

    # Individual Pokemon records
    import collection as col
    import trade_store as ts2
    ts2.APP_DIR.mkdir(parents=True, exist_ok=True)
    (ts2.APP_DIR / "pokedex.txt").write_text("bulbasaur 2\npikachu 1\npikachu (shiny) 1\n")
    recs = col.reconcile()
    check("Pokemon from before 1.0 appear, one record each", len(recs) == 4 and all(r.get("legacy") for r in recs))
    (ts2.APP_DIR / "pokedex.txt").write_text("bulbasaur 3\npikachu 1\npikachu (shiny) 1\n")
    new = col.record_catch("bulbasaur", False, "Ash", "2026-11-25T21:41:00+00:00")
    check("a catch is recorded with nature, time, trainer and catch number",
          new["nature"] in col.NATURES and new["original_trainer"] == "Ash" and new["catch_no"] == 3
          and col.when_text(new["caught_at"]) == "25 Nov 2026, 9:41pm" and col.time_of_day(new["caught_at"]) == "night")
    check("records match the Pokedex after a catch (no duplicates)", len(col.reconcile()) == 5)
    (ts2.APP_DIR / "pokedex.txt").write_text("bulbasaur 1\npikachu 1\npikachu (shiny) 1\n")
    left = [r for r in col.reconcile() if r["name"] == "bulbasaur"]
    check("removing Pokemon outside poketerm drops records, unknown-date ones first, keeping real catches",
          len(left) == 1 and left[0].get("nature") == new["nature"] and not left[0].get("legacy"))
    nasty = {"name": "pikachu", "shiny": False, "nature": "Evil\x1b[2J", "caught_at": "yesterday",
             "catch_no": "lots", "original_trainer": "Misty\x1b]0;pwned\x07",
             "history": [{"from": "A\x1b[31m", "to": "B", "date": "2026-11-01"}, "junk", {"date": "x"}], "extra": 1}
    clean = col.clean_details(nasty, "pikachu", False)
    check("details from another trainer are cleaned: bad nature/date/number dropped, no terminal codes",
          clean["nature"] is None and clean["caught_at"] is None and clean["catch_no"] is None
          and "\x1b" not in json.dumps(clean) and len(clean["history"]) == 1 and "extra" not in clean)
    check("details for a different Pokemon than the one traded are refused",
          col.clean_details(dict(nasty, name="mew"), "pikachu", False) is None)
    nick_ok = col.clean_nickname("Sparky") == "Sparky" and col.clean_nickname("Mr. Bubbles") == "Mr. Bubbles"
    nick_bad = all(col.clean_nickname(v) is None for v in
                   ("", "x" * 13, "Spar\x1b[2Jky", "-dash", "emoji🙂", None, 42))
    check("nicknames: letters/numbers/space . ' - up to 12; anything else refused", nick_ok and nick_bad)
    (ts2.APP_DIR / "pokedex.txt").write_text("pikachu 2\n")
    col.reconcile()
    a = col.record_catch("pikachu", False, "Ash", "2026-11-25T10:00:00+00:00", level=7)
    (ts2.APP_DIR / "pokedex.txt").write_text("pikachu 3\n")
    col.reconcile()
    check("the trainer's level is recorded at catch time ('met at Lv 7')", col.get(a["id"]).get("met_level") == 7)
    col.set_nickname(a["id"], "Sparky")
    col.set_favourite(a["id"], True)
    rec = col.get(a["id"])
    check("a nickname and a favourite mark are kept", rec.get("nickname") == "Sparky" and rec.get("favourite") is True)
    try:
        col.choose(a["id"], "pikachu", False); refused = False
    except col.FavouriteError:
        refused = True
    check("a favourite can't be chosen for a trade", refused)
    fallback = col.choose(None, "pikachu", False)
    check("picking 'any' Pikachu never picks the favourite", fallback and fallback["id"] != a["id"])
    out = col.for_trade(rec)
    check("its nickname and met level travel in trades, the favourite mark doesn't",
          out.get("nickname") == "Sparky" and out.get("met_level") == 7 and "favourite" not in out)
    for r in col.of_kind("pikachu"):
        col.set_favourite(r["id"], True)
    try:
        col.choose(None, "pikachu", False); all_refused = False
    except col.FavouriteError:
        all_refused = True
    check("when they're all favourites, none can be traded", all_refused)
    dex = "bulbasaur 1\npikachu 3\nstaryu 1\n"
    (ts2.APP_DIR / "pokedex.txt").write_text(dex)
    ts2.POKEDEX_HASH.write_text(hashlib.sha256(dex.encode()).hexdigest() + "\n")
    got = col.receive({"name": "staryu", "shiny": False}, "staryu", False, "t" * 64, "Misty", "Ash")
    try:
        col.choose(got["id"], "staryu", False); kept_traded = False
    except col.FavouriteError as e:
        kept_traded = "came to you in a trade" in str(e)
    try:
        col.choose(None, "staryu", False); any_traded = False
    except col.FavouriteError as e:
        any_traded = "stay with you" in str(e)
    check("a Pokemon you got in a trade can't be traded on (chosen, or as 'any' Staryu)", kept_traded and any_traded)
    items, kept = ts2.trade_list()
    check("the trade list leaves out ♥ favourites and Pokemon from trades, and counts how many it left out",
          [(i["name"], i["count"]) for i in items] == [("bulbasaur", 1)] and kept == 4)
    col.set_nickname(a["id"], "")
    check("an empty nickname clears it", col.get(a["id"]).get("nickname") is None)
    hostile = col.clean_details({"name": "pikachu", "shiny": False, "nickname": "\x1b]0;pwn\x07", "met_level": True},
                                "pikachu", False)
    check("a hostile nickname or level from another trainer is dropped",
          hostile["nickname"] is None and hostile["met_level"] is None)
    check("catch numbers read naturally", [col.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 101)] ==
          ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "101st"])

    # Search
    import search as srch
    names = []
    for f in sorted(store.GEN_DIR.glob("gen*_list.txt"), key=lambda p: int(re.sub(r"\D", "", p.name) or 0)):
        names += f.read_text().split()
    entries = [{"name": n, "no": i + 1} for i, n in enumerate(names)]
    top = lambda q: [e["name"] for e in srch.rank(entries, q)[:3]]
    check("search: 'char' finds Charmander, Charmeleon, Charizard first", top("char") == ["charmander", "charmeleon", "charizard"])
    check("search: '150' and '#150' find Mewtwo", top("150")[:1] == ["mewtwo"] and top("#150")[:1] == ["mewtwo"])
    check("search: spaces, hyphens and capitals don't matter (Mr. Mime)",
          top("mr mime")[:1] == top("Mr-Mime")[:1] == top("mrmime")[:1] == ["mr-mime"])
    check("search: a word inside the name matches ('mime' -> Mime Jr. and Mr. Mime)", set(top("mime")[:2]) == {"mime-jr", "mr-mime"})
    check("search: nothing matches nonsense", top("zzzz") == [])
    check("search: the exact name always comes first ('mew' -> Mew before Mewtwo)", top("mew")[:2] == ["mew", "mewtwo"])

    # Settings
    import settings as st
    st.FILE = store.APP_DIR / "settings.conf"
    check("settings: defaults when there's no file", st.load() == st.DEFAULTS)
    st.save({"generations": [3, 1], "system_details": False, "animations": False, "update_check": True})
    got = st.load()
    check("settings: what's saved is what's loaded",
          got["generations"] == [1, 3] and got["system_details"] is False and got["animations"] is False
          and got["update_check"] is True)
    st.FILE.write_text("generations=0,9\nanimations=sometimes\nsystem_details=off\n")
    got = st.load()
    check("settings: invalid values are ignored (defaults used), valid ones kept",
          got["generations"] == st.ALL_GENERATIONS and got["animations"] is True and got["system_details"] is False)
    st.save({"generations": []})
    check("settings: you can never end up with no generations", st.load()["generations"] == st.ALL_GENERATIONS)
    import trade_ui
    played = []
    real = trade_ui.animate_send, trade_ui.animate_receive
    trade_ui.animate_send = lambda *a: played.append("send")
    trade_ui.animate_receive = lambda *a: played.append("receive")
    page = trade_ui.TradePage.__new__(trade_ui.TradePage)
    page.refresh_items = page.new_achievements = lambda: []
    flashed = []
    page.flash = flashed.append
    result = {"gave": {"name": "pikachu", "shiny": False}, "got": {"name": "staryu", "shiny": False}, "peer": "Misty"}
    try:
        for on in (True, False):
            played.clear()
            st.save({"animations": on})
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()):   # it clears the screen
                page.finish_trade(result)
            check(f"trade animations {'on' if on else 'off'} in settings: "
                  f"{'played' if on else 'skipped'}, and the trade still completes",
                  played == (["send", "receive"] if on else []) and "Trade complete!" in flashed[-1])
    finally:
        trade_ui.animate_send, trade_ui.animate_receive = real
    st.FILE.unlink()
    flashed.clear()
    page.flash = lambda text, colour=None: flashed.append(text)
    page.items, page.kept, page.view = [], 2, "trainers"
    on_trainers = page.can_trade()
    shown_twice = bool(flashed)                   # the trainers page already shows why
    page.view = "address"
    on_address = page.can_trade()
    check("nothing to trade: the trainers page says why once (no repeat flash); connecting by address says why",
          not on_trainers and not shown_twice and not on_address and len(flashed) == 1
          and "stay with you" in flashed[0])

    # Catch history (catch_history.py)
    import catch_history as ch
    def ev(kind, name, when=None, shiny=False):
        p = {"name": name, "shiny": shiny}
        if when:
            p["caught_at"] = when
        return {"e": kind, "id": secrets_hex(), "pokemon": p}
    special = ({"mewtwo"}, {"mew"}, {"dragonite"})
    events = [ev("legacy", "rattata"), ev("legacy", "pidgey"),
              ev("caught", "pidgey", "2026-11-02T23:30:00+00:00"),
              ev("caught", "rattata", "2026-11-01T22:10:00+00:00"),            # earliest, though logged second
              ev("caught", "pidgey", "2026-11-02T23:45:00+00:00"),
              ev("caught", "dragonite", "2026-11-03T08:00:00+00:00"),
              ev("caught", "mewtwo", "2026-11-04T14:00:00+00:00"),
              ev("caught", "pidgey", "2026-11-05T01:00:00+00:00"),
              ev("received", "mew", "2026-11-06T12:00:00+00:00"),              # traded in: not your catch
              ev("caught", "zubat", "not a time")]                             # unreadable: skipped
    st_ = ch.stats(events, special)
    check("history: counts catches with times, and those from before 1.0",
          st_["total"] == 6 and st_["before"] == 2 and st_["days"] == 5)
    check("history: first and latest catch go by time, not log order",
          st_["first"][1]["name"] == "rattata" and st_["latest"][1]["name"] == "pidgey")
    check("history: rarest is Legendary over pseudo-legendary (a traded-in Mythical doesn't count)",
          st_["rarest"][1]["name"] == "mewtwo" and st_["rarest"][2] == "Legendary")
    st_ = ch.stats(events + [ev("caught", "caterpie", "2026-11-07T10:00:00+00:00", shiny=True)], special)
    check("history: a shiny beats a Legendary", st_["rarest"][1]["name"] == "caterpie")
    st_ = ch.stats(events + [ev("caught", "mew", "2026-11-08T10:00:00+00:00", shiny=True)], special)
    check("history: a shiny Mythical beats everything", st_["rarest"][2] == "Shiny and Mythical!")
    st_ = ch.stats(events, special)
    check("history: busiest day is the day with most catches", str(st_["busiest"][0]) == "2026-11-02" and st_["busiest"][1] == 2)
    check("history: catches sorted into morning/afternoon/evening/night",
          st_["parts"] == {"morning": 1, "afternoon": 1, "evening": 0, "night": 4})
    check("history: 'You're a night-time catcher'", st_["verdict"] == "You're a night-time catcher")
    few = ch.stats(events[:4], special)
    check("history: no verdict from too few catches", few["verdict"] is None and few["total"] == 2)
    tie = ch.stats([ev("caught", "pidgey", f"2026-11-0{d}T{h}:00:00+00:00") for d, h in
                    ((1, "08"), (2, "09"), (3, "14"), (4, "15"), (5, "18"), (6, "19"))], special)
    check("history: a tie says you catch at all hours", tie["verdict"] == "You catch at all hours")
    empty = ch.stats([ev("legacy", "rattata")], special)
    lines, _info = ch.screen(empty, 46)
    check("history: nothing recorded yet is explained, not an error",
          empty["total"] == 0 and any("No catch times recorded yet" in l for l in lines))
    import re as _re
    for w in (24, 30, 46):
        lines, _info = ch.screen(ch.stats(events, special), w)
        widest = max(len(_re.sub(r"\x1b\[[0-9;]*m", "", l)) for l in lines)
        check(f"history: the page fits a {w}-wide screen", widest <= w)

    # Battles (battle.py), with the shipped battle data
    import battle as bt
    from pathlib import Path as _P
    bt.DATA = _P(REPO, "files", "cache", "battle_data")
    bt.SPECIES = _P(REPO, "files", "cache", "api_data")
    check("battle data: every Pokemon has moves to learn",
          all(bt.learnsets().get(n) for g in range(1, 9)
              for n in (store.GEN_DIR / f"gen{g}_list.txt").read_text().split()))
    curves = {r: bt.exp_for_level(100, r) for r in ("fast", "medium", "medium-slow", "slow",
                                                  "slow-then-very-fast", "fast-then-very-slow")}
    check("levels: Level 100 costs what the games say on every growth rate",
          curves == {"fast": 800000, "medium": 1000000, "medium-slow": 1059860, "slow": 1250000,
                     "slow-then-very-fast": 600000, "fast-then-very-slow": 1640000})
    check("levels: everything starts at Level 1, and each level costs more than the last",
          all(bt.level_for_exp(0, r) == 1 for r in curves)
          and all(bt.exp_for_level(n + 1, "medium") - bt.exp_for_level(n, "medium")
                  > bt.exp_for_level(n, "medium") - bt.exp_for_level(n - 1, "medium") for n in range(2, 99)))
    check("levels: capped at 100", bt.level_for_exp(10 ** 7, "medium") == 100)
    hp = [bt.stat_value("hp", 35, "Hardy", lv) for lv in (1, 50, 100)]
    check("stats: HP follows the games' formula and grows with level (Pikachu: 12, 110, 211)", hp == [12, 110, 211])
    check("natures: +10% to one stat, -10% to another",
          bt.stat_value("speed", 90, "Timid", 50) > bt.stat_value("speed", 90, "Hardy", 50)
          > bt.stat_value("speed", 90, "Brave", 50))
    check("type chart: super effective, resisted and immune",
          bt.effectiveness("water", ["fire", "rock"]) == 4 and bt.effectiveness("fire", ["water"]) == .5
          and bt.effectiveness("normal", ["ghost"]) == 0)
    check("moves: a Pokemon knows only moves it learns, up to 4, newer as it levels",
          len(bt.moveset("pikachu", 1)) <= 4 and set(bt.moveset("pikachu", 25)) <= {m for _, m in bt.learnsets()["pikachu"]["moves"]}
          and bt.moveset("pikachu", 25) != bt.moveset("pikachu", 1))

    def mon(name, lv, pid):
        return {"name": name, "nature": "Hardy", "exp": bt.exp_for_level(lv, bt.growth_rate(name)), "id": pid}

    def fight(seed, a=None, b=None):
        game = bt.Battle("Ash", a or [mon("pikachu", 20, "a1"), mon("bulbasaur", 18, "a2"), mon("geodude", 19, "a3")],
                         "Gary", b or [mon("squirtle", 19, "b1"), mon("pidgey", 17, "b2"), mon("charmander", 20, "b3")],
                         seed=seed)
        while game.winner is None and game.turn < 300:
            for side in (0, 1):
                if game.needs_switch(side):
                    game.replace_fainted({side: bt.ai_choice(game, side)[1]})
            if game.winner is None:
                game.play_turn(bt.ai_choice(game, 0), bt.ai_choice(game, 1))
        return game
    g1, g2 = fight(7), fight(7)
    check("battles: the same seed and choices give exactly the same battle (both laptops agree)",
          g1.state_hash() == g2.state_hash() and g1.log == g2.log)
    check("battles: every battle ends with a winner", all(fight(s).winner in (0, 1) for s in range(20)))
    check("battles: beating Pokemon earns experience", any(f.gained > 0 for f in g1.sides[g1.winner].team))
    strong = fight(3, a=[mon("pikachu", 60, "x")], b=[mon("pikachu", 10, "y")])
    check("battles: a much higher level Pokemon wins", strong.winner == 0)
    maxed = fight(3, a=[mon("rattata", 100, "m")], b=[mon("pidgey", 5, "n")])
    check("levels: a Level 100 Pokemon gains no more experience",
          maxed.sides[0].team[0].level == 100 and maxed.sides[0].team[0].gained == 0)
    lv1 = bt.Fighter(mon("pikachu", 1, "p")); lv1.gain_exp(5000, lambda _t: None)
    check("levels: experience levels a Pokemon up, with stats and new moves",
          lv1.level == bt.level_for_exp(5000, "medium") and lv1.max_hp == bt.stat_value("hp", 35, "Hardy", lv1.level)
          and set(lv1.moves) <= {m for _, m in bt.learnsets()["pikachu"]["moves"]} and len(lv1.moves) <= 4)
    base = bt.moveset("pikachu", 1)
    check("moves: a new Pokemon starts with its base moves (the ones it knows at Level 1)",
          base and set(base) <= set(bt.learnable("pikachu", 1)))
    mine = dict(mon("pikachu", 30, "s"), moves=["thunder-shock", "quick-attack"])
    check("moves: a Pokemon battles with the moves it has been taught",
          bt.Fighter(mine).moves == ["thunder-shock", "quick-attack"])
    fake = dict(mon("pikachu", 5, "f"), moves=["thunder", "hyper-beam"])
    check("moves: moves it couldn't really know at its level are refused",
          bt.Fighter(fake).moves == bt.moveset("pikachu", 5))
    grower = bt.Fighter(dict(mon("pikachu", 1, "g"), moves=list(base)))
    grower.gain_exp(bt.exp_for_level(30, "medium"), lambda _t: None)
    check("moves: levelling up offers its new moves after the battle (current moves unchanged meanwhile)",
          grower.moves == base and grower.to_learn and set(grower.to_learn) <= set(bt.learnable("pikachu", 30)))
    trained = bt.Battle("Ash", [mon("pikachu", 8, "c1")], "Sam", [mon("onix", 30, "")], seed=5, gains=(0,))
    while trained.winner is None and trained.turn < 300:
        trained.play_turn(bt.ai_choice(trained, 0), bt.ai_choice(trained, 1))
    check("practice: the computer's Pokemon stay at the level they started at",
          trained.sides[1].team[0].level == 30 and trained.sides[1].team[0].gained == 0)
    # Items
    check("items: drop chances add up to 100%, rarest is Rare Candy at 0.01%",
          round(sum(i[3] for i in bt.ITEMS), 6) == 100 and min(bt.ITEMS, key=lambda i: i[3])[0] == "rare-candy"
          and min(i[3] for i in bt.ITEMS) == 0.01)
    healer = bt.Battle("Ash", [mon("pikachu", 20, "h1"), mon("eevee", 20, "h2")], "Sam", [mon("geodude", 20, "h3")], seed=2)
    healer.sides[0].team[0].hp = 5
    healer.play_turn(("item", bt.item_code("potion", 0)), ("move", 0))
    check("items: a Potion heals 20 HP, used before any move", "used a Potion" in healer.log[0]
          and "regained 20 HP" in healer.log[1])
    healer.sides[0].team[1].hp = 0
    healer.play_turn(("item", bt.item_code("revive", 1)), ("move", 0))
    check("items: a Revive brings back a fainted Pokemon with half its HP",
          healer.sides[0].team[1].hp == healer.sides[0].team[1].max_hp // 2)
    try:
        healer.check(0, ("item", bt.item_code("revive", 0))); bad = False
    except bt.BattleError:
        bad = True
    check("items: an item that would do nothing is refused (Revive on a healthy Pokemon)", bad)
    import bag as _bag
    _bag.FILE = store.APP_DIR / "bag.json"
    import random as _r
    found = _bag.draw(2000, _r.Random(1))
    check("items: wins drop items by rarity (Potions common, rare ones rare)",
          found.count("potion") > 600 and found.count("full-restore") < 30 and _bag.load().get("potion", 0) > 600)
    check("items: using one takes it from your bag", _bag.take("potion") and _bag.load()["potion"] == found.count("potion") - 1)

    # Gyms and the Elite Four
    import gyms as _gyms
    lv = lambda p: bt.level_for_exp(p["exp"], bt.growth_rate(p["name"]))
    teams = [_gyms.team(i) for i in range(len(_gyms.LEADERS))]
    gym_levels = [[lv(p) for p in t] for t in teams]
    check("gyms: 8 gyms then the Elite Four, each with a full team",
          len(_gyms.LEADERS) == 12 and _gyms.GYM_COUNT == 8
          and [len(t) for t in teams] == [L[5] for L in _gyms.LEADERS])
    check("gyms: the 1st gym is Lv 10-12, the 2nd Lv 15-20, all 8 within Lv 1-60",
          all(10 <= x <= 12 for x in gym_levels[0]) and all(15 <= x <= 20 for x in gym_levels[1])
          and all(1 <= x <= 60 for t in gym_levels[:8] for x in t))
    check("gyms: the Elite Four are Lv 60-100, the last all Lv 100",
          all(60 <= x <= 100 for t in gym_levels[8:] for x in t) and all(x == 100 for x in gym_levels[11]))
    names = [[p["name"] for p in t] for t in teams]
    check("gyms: every leader fields their real team from Red and Blue",
          names[0] == ["geodude", "onix"] and names[1] == ["staryu", "starmie"]
          and names[2] == ["voltorb", "pikachu", "raichu"] and names[7][-1] == "rhydon"
          and names[11] == ["gyarados", "dragonair", "dragonair", "aerodactyl", "dragonite"])
    check("gyms: each team keeps its real order of strength (the ace is strongest)",
          gym_levels[0] == [10, 12] and gym_levels[1] == [15, 20] and max(gym_levels[7]) == gym_levels[7][-1])
    check("gyms: you bring 3 against small teams, 6 against the rest",
          [_gyms.your_team_size(i) for i in range(12)] == [3, 3, 3, 3] + [6] * 8)
    check("gyms: a leader always fields the same team", _gyms.team(3) == _gyms.team(3))

    import achievements as _ach
    w = lambda size, theirs: {"kind": "gym", "won": True, "size": size, "their_size": theirs}
    check("achievements: 'Full Squad' needs a real 6 against 6 win (not 6 against a gym's 5)",
          "Full Squad" not in _ach.battle_achievements([w(6, 5)]) and "Full Squad" in _ach.battle_achievements([w(6, 6)]))
    import battle_record as _br
    _br.LOG = store.APP_DIR / "battles.log"
    _br.LOG.write_text("")
    check("gyms: only Gym 1 is open at the start", _gyms.beaten() == 0)
    _br.save("gym", "Brock", 3, True, gym=0)
    _br.save("gym", "Lt. Surge", 3, True, gym=2)          # out of order: doesn't count yet
    check("gyms: each opens only after the one before is beaten", _gyms.beaten() == 1)
    _br.save("gym", "Misty", 3, True, gym=1)
    check("gyms: ...and earlier wins count once the gap is filled", _gyms.beaten() == 3
          and _gyms.badges() == ["Boulder Badge", "Cascade Badge", "Thunder Badge"])
    # The Elite Four: one challenge, in a row; a loss starts it again; Champion again only after a full new run
    for i in range(3, 8):
        _br.save("gym", "Leader", 6, True, gym=i)
    check("elite four: open once all 8 gyms are beaten", _gyms.beaten() == 8 and _gyms.elite_run() == 1)
    _gyms.elite_result(8, True); _gyms.elite_result(9, True)
    check("elite four: beating Lorelei and Bruno opens Agatha", _gyms.beaten() == 10)
    _gyms.elite_result(10, False)
    check("elite four: losing to any of them sends you back to Lorelei", _gyms.beaten() == 8)
    became = [_gyms.elite_result(i, True) for i in (8, 9, 10, 11)]
    check("elite four: beating all four in a row makes you Champion",
          became == [False, False, False, True] and _gyms.titles() == 1 and _gyms.beaten() == 12)
    check("elite four: beating Lance again on his own doesn't make you Champion again",
          _gyms.elite_result(11, True) is False and _gyms.titles() == 1)
    first_lance = [p["name"] for p in _gyms.team(11)]
    first_ivs = [set(p["ivs"].values()) for p in _gyms.team(11) + _gyms.team(0) + _gyms.team(7)]
    _gyms.challenge_again()
    rematch = _gyms.team(11)
    check("trainer IVs as in FireRed/LeafGreen: Gym Leaders 0, the Elite Four 30, their rematch teams 31",
          first_ivs[:5] == [{30}] * 5 and all(v == {0} for v in first_ivs[5:])
          and all(set(p["ivs"].values()) == {31} for p in rematch)
          and bt.Fighter(_gyms.team(0)[0]).ivs["attack"] == 0)
    check("elite four: a new run starts from Lorelei, with their FireRed/LeafGreen rematch teams at Lv 100",
          _gyms.beaten() == 8 and _gyms.elite_run() == 2 and first_lance[-1] == "dragonite"
          and [p["name"] for p in rematch] == ["gyarados", "dragonite", "kingdra", "aerodactyl", "dragonite"]
          and all(lv(p) == 100 for p in rematch) and _gyms.elite_heals() == 2)
    for i in (8, 9, 10, 11):
        _gyms.elite_result(i, True)
    _gyms.challenge_again()
    check("elite four: two Full Restores each (as in FireRed/LeafGreen), one more from the third run",
          _gyms.titles() == 2 and _gyms.elite_run() == 3 and _gyms.elite_heals() == 3
          and _gyms.trainer_items(8) == ["full-restore"] * 3)
    fight = bt.Battle("Ash", [{"name": "pikachu", "exp": bt.exp_for_level(50, bt.growth_rate("pikachu"))}],
                      "Lance", [{"name": "dragonite", "exp": bt.exp_for_level(100, bt.growth_rate("dragonite"))}],
                      seed=1)
    fight.sides[1].current.hp = 10
    heals = ["full-restore"]
    import battle_ui as _bui
    first = _bui.computer_choice(fight, heals)
    second = _bui.computer_choice(fight, heals)
    check("elite four: a Pokemon in danger gets a Full Restore while they have one",
          first[0] == "item" and bt.item_from_code(first[1])[0] == "full-restore" and heals == []
          and second[0] == "move")
    fight.sides[1].current.hp = fight.sides[1].current.max_hp
    fight.sides[1].current.status = "paralysis"
    bag_ = ["hyper-potion", "full-heal"]
    cure = _bui.computer_choice(fight, bag_)
    check("gym leaders: a Full Heal for a status condition (and the Hyper Potion kept for later)",
          cure[0] == "item" and bt.item_from_code(cure[1])[0] == "full-heal" and bag_ == ["hyper-potion"])
    brock, misty, giovanni = _gyms.team(0), _gyms.team(1), _gyms.team(7)
    check("gym leaders: their FireRed/LeafGreen movesets - each ace knows the leader's TM",
          "rock-tomb" in bt.Fighter(brock[1]).moves and "water-pulse" in bt.Fighter(misty[1]).moves
          and "earthquake" in bt.Fighter(giovanni[-1]).moves and _gyms.trainer_items(1) == ["super-potion"]
          and _gyms.trainer_items(0) == [])
    check("gym leaders: a move the newer games dropped (Sonic Boom) leaves its slot to a level-up move",
          all(len(bt.Fighter(r).moves) == 4 for r in _gyms.team(2)) and "sonic-boom" not in bt.Fighter(_gyms.team(2)[0]).moves)
    check("gym moves can't come over the network (only a computer trainer's record has them)",
          "trainer_moves" not in str(proto._team([dict(name="pikachu", exp=0)] * 3)))
    # The battle screen wraps a long message onto the next line instead of cutting it off
    import device as _dev
    _shown = []
    _real_show, _real_fit = _dev.show, _dev.fit_rows
    _dev.show = lambda lines, **kw: _shown.append(lines)
    _dev.fit_rows = lambda *a, **kw: 0
    try:
        _g = bt.Battle("Ash", [{"name": "pikachu", "exp": 0, "id": ""}], "Red", [{"name": "eevee", "exp": 0, "id": ""}], seed=1)
        _long = ["Red's Gumshoos fainted!", "Your Slowbro grew to Lv. 11!",
                 "The rest of Ash's team gained Exp. Points thanks to the Exp. Share!"]
        _bui.screen("BATTLE", _g.view(), _long, [], [], 1, [])
        _text = " ".join(_bui.ANSI.sub("", l).strip() for l in _shown[-1])
        _widest = max(len(_bui.ANSI.sub("", l)) for l in _shown[-1])
    finally:
        _dev.show, _dev.fit_rows = _real_show, _real_fit
    check("battle screen: a long message wraps onto the next line instead of being cut off",
          "The rest of your team gained Exp. Points thanks to the Exp. Share!" in _text and _widest <= _bui.WIDTH)
    # Fainting as in the games: it drops out of view, then its sprite and HP box are gone until the next one comes out
    _v = {"trainer": "Red", "label": "Gumshoos", "name": "gumshoos", "level": 10, "hp": 20, "max_hp": 30,
          "status": None, "shiny": False, "alive": 1, "size": 2}
    _plain = lambda rows: "".join(_bui.ANSI.sub("", r) for r in rows).strip()
    _up = _bui.sprite_block(_v, False, _bui.WIDTH, None)
    _dropping = _bui.sprite_block(dict(_v, hp=0), False, _bui.WIDTH, {"sink": 2})
    _gone = _bui.sprite_block(dict(_v, hp=0, out=True), False, _bui.WIDTH, None)
    _zero = _bui.sprite_block(dict(_v, hp=0), False, _bui.WIDTH, None)
    check("fainting: the Pokemon drops out of view, then it and its HP box are gone (not back on screen at 0 HP)",
          "Gumshoos" in _plain(_up) and "Gumshoos" in _plain(_dropping) and _plain(_gone) == ""
          and "Gumshoos" in _plain(_zero)
          and len(_gone) == len(_up))
    # A big Pokemon's entry (Venusaur: a 20-row sprite) keeps the full device in a 50-row window: its
    # ability, item, friendship and judge go on the green display, not under the sprite
    import shutil as _sh, contextlib as _ctx
    import io
    import pokedex as _pdx, trade_ui as _tui, trade_store as _ts2
    _cl4 = __import__("collection")
    _api = _P(os.environ["HOME"], ".local/share/poketerm/cache/api_data")
    _api.mkdir(parents=True, exist_ok=True)
    _sh.copy(_P(REPO, "files/cache/api_data/venusaur.json"), _api / "venusaur.json")
    _venu = {"id": "venu1", "name": "venusaur", "nature": "Modest", "gender": "female",
             "exp": bt.exp_for_level(36, "medium-slow"), "caught_at": "2026-11-01T09:00:00", "original_trainer": "Ash",
             "catch_no": 1, "met_level": 16, "evolutions": [{"from": "ivysaur", "date": "2026-11-20"}],
             "ability": "overgrow", "held": "leftovers", "friendship": 120, "ivs": {k: 20 for k in bt.STAT_NAMES},
             "favourite": True}
    _saved = (_dev.show, _dev.readkey, _dev.terminal_size, _tui.get_sprite, _cl4.of_kind, _ts2.pokedex_lock)
    _drawn = []
    _dev.show = lambda lines, **kw: _drawn.append((lines, kw))
    _dev.readkey = lambda: "b"
    _dev.terminal_size = lambda: (200, 50)
    _tui.get_sprite = lambda r: ["\033[38;5;28m" + "▀" * 43 + "\033[0m"] * 20
    _cl4.of_kind = lambda name: [_venu]
    _ts2.pokedex_lock = _ctx.nullcontext
    try:
        with _ctx.redirect_stdout(io.StringIO()):
            _pdx.draw_details("venusaur", True, False)
        _lines, _kw = _drawn[-1]
        _mode = _dev.layout(_kw["width"], len(_lines), _dev.right_height(_kw["info"], _kw["keys"]), _kw["keys"])
        _dev.terminal_size = lambda: (160, 43)              # a shorter window: the sprite is drawn smaller
        with _ctx.redirect_stdout(io.StringIO()):
            _pdx.draw_details("venusaur", True, False)
        _l43, _k43 = _drawn[-1]
        _mode43 = _dev.layout(_k43["width"], len(_l43), _dev.right_height(_k43["info"], _k43["keys"]), _k43["keys"])
        _art43 = [l for l in _l43 if "▀" in _bui.ANSI.sub("", l)]
    finally:
        _dev.show, _dev.readkey, _dev.terminal_size, _tui.get_sprite, _cl4.of_kind, _ts2.pokedex_lock = _saved
    _page = " ".join(_bui.ANSI.sub("", l) for l in _lines)
    _green = " ".join(_bui.ANSI.sub("", l) for l in _kw["info"])
    _art50 = [l for l in _lines if "▀" in _bui.ANSI.sub("", l)]
    check("Pokedex: Venusaur's entry keeps the full device (sprite and story) in a 50-row window",
          _mode == "full" and 8 <= len(_art43) <= len(_art50) < 20 and "from Ivysaur on 20 Nov 2026" in _page
          and "Overgrow" in _green and "Leftovers" in _green and "JUDGE" in _green and "Overgrow" not in _page
          and "BASE STATS              IV" in _green and "HP      80" in _green and " 20" in _green)
    check("Pokedex: in a shorter window (43 rows) it still keeps the full device, drawing the sprite a little smaller",
          _mode43 == "full" and 8 <= len(_art43) < 20
          and "from Ivysaur on 20 Nov 2026" in " ".join(_bui.ANSI.sub("", l) for l in _l43))
    # Every page of the Pokedex is drawn the same size: a short message, the list, a tall entry
    import contextlib as _ctx2
    def _drawn_size(lines, **kw):
        buf = io.StringIO()
        with _ctx2.redirect_stdout(buf):
            _dev.show(lines, **kw)
        rows = [_dev.CSI_RE.sub("", r) for r in buf.getvalue().split("\n")]
        rows = [r.rstrip() for r in rows if r.strip()]
        return len(rows), max(len(r) for r in rows)
    _keep = _dev.terminal_size
    try:
        for _size in ((100, 43), (120, 52)):
            _dev.terminal_size = lambda _s=_size: _s
            _sizes = {_drawn_size(["Not caught yet!"], width=46, keys=[("any", "Continue")], middle=True),
                      _drawn_size(["A", "short", "page"], width=40, info=["x"], keys=[("b", "Back")]),
                      _drawn_size(_l43[:26], width=46, info=_k43["info"], keys=_k43["keys"]),
                      _drawn_size(["line"] * 10 + [_dev.FOOTER, "at the bottom"], width=46, keys=[("↑↓", "Move")] * 6)}
            check(f"Pokedex: every page is drawn the same size in a {_size[0]}x{_size[1]} window", len(_sizes) == 1)
        # Most terminals open at about 80x24 (macOS Terminal, Alacritty, GNOME Terminal, Konsole), too
        # short for the full device: the slim device puts its keys beside the screen and gives the
        # screen the window's height, so the list still shows plenty of Pokemon.
        _list_keys = [("↑↓", "Move"), ("←→", "Page"), ("⏎", "Entry"), ("/", "Search"), ("s", "Settings"),
                      ("p", "Trainer"), ("h", "History"), ("a", "Awards"), ("t", "Trade"), ("b", "Battle"), ("q", "Quit")]
        _small = {}
        for _size in ((80, 24), (100, 30), (60, 40)):
            _dev.terminal_size = lambda _s=_size: _s
            _rows = _dev.page_rows([], _list_keys)
            _n, _w = _drawn_size(["row"] * _rows, width=46, keys=_list_keys)
            buf = io.StringIO()
            with _ctx2.redirect_stdout(buf):
                _dev.show(["row"] * _rows, width=46, keys=_list_keys)
            _text = _dev.CSI_RE.sub("", buf.getvalue())
            _small[_size] = (_rows, _n, _w, _dev._side_keys(46, _list_keys),
                             all(label in _text for _, label in _list_keys), _text.count("row"))
        check("Pokedex: in an 80x24 window the keys sit beside the screen, which gets 17 rows, and it all fits",
              _small[(80, 24)][0] == 17 and _small[(80, 24)][3] == 1 and _small[(80, 24)][1] <= 23
              and _small[(80, 24)][2] <= 80 and _small[(80, 24)][4] and _small[(80, 24)][5] == 17)
        check("Pokedex: in a 100x30 window the keys sit beside the screen in two columns",
              _small[(100, 30)][3] == 2 and _small[(100, 30)][0] == 21 and _small[(100, 30)][1] <= 29
              and _small[(100, 30)][2] <= 100 and _small[(100, 30)][4])
        check("Pokedex: in a narrow window (60 wide) the keys go under the screen, still within the window",
              _small[(60, 40)][3] == 0 and _small[(60, 40)][2] <= 60 and _small[(60, 40)][1] <= 39 and _small[(60, 40)][4])
    finally:
        _dev.terminal_size = _keep
    # 24-bit colour: kept where the terminal shows it, the nearest of the 256 colours in macOS Terminal
    _env_keep = {k: os.environ.get(k) for k in ("TERM_PROGRAM", "COLORTERM")}
    def _tc(term, colorterm):
        for k, v in (("TERM_PROGRAM", term), ("COLORTERM", colorterm)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return _dev.truecolour()
    try:
        _tcs = [_tc("Apple_Terminal", None), _tc("Apple_Terminal", "truecolor"), _tc("iTerm.app", None), _tc("ghostty", None)]
    finally:
        for k, v in _env_keep.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    check("24-bit colour: off only in macOS Terminal without COLORTERM=truecolor", _tcs == [False, True, True, True])
    _sprite = "\x1b[38;2;255;164;82m▀\x1b[48;2;0;0;0m▄\x1b[0m\x1b[38;2;128;128;128;48;2;255;0;0m▀\x1b[38;5;12m x 38;2;1;2;3\x1b[0m"
    check("24-bit colour: each colour becomes the nearest 256-colour one (cube or grey); other text is untouched",
          _dev.to_256(_sprite) == "\x1b[38;5;215m▀\x1b[48;5;16m▄\x1b[0m\x1b[38;5;244;48;5;196m▀\x1b[38;5;12m x 38;2;1;2;3\x1b[0m")
    # The catch sprite is printed by the zsh script: it converts the same way there
    _script = open(os.path.join(REPO, "files", "current", "poketerm")).read()
    _block = _script[_script.index("# === 256 COLOURS FOR macOS TERMINAL ==="):]
    _block = _block[: _block.index("\nfi\n") + 4]
    _zsprite = "\n".join(f"\x1b[38;2;{r};{g};{b}m▀\x1b[48;2;{b};{r};{g}m▄\x1b[0m" for r, g, b in
                         [(255, 164, 82), (0, 0, 0), (128, 128, 128), (205, 106, 106), (17, 99, 250), (250, 250, 240)])
    _zsprite += "\n\x1b[38;2;10;20;30;48;2;200;100;50m▀\x1b[0m"       # both colours in one code
    _zr = subprocess.run(["zsh", "-f", "-c", 'sprite="$1"; ' + _block + '\nprint -rn -- "$sprite"', "zsh", _zsprite],
                         env=dict(os.environ, TERM_PROGRAM="Apple_Terminal", COLORTERM=""), capture_output=True, text=True)
    # Battles: the team's Poke Balls stay spaced out (a row of their own beside a sprite if need be)
    _pw = _bui.WIDTH - _bui.SPRITE_W - 1
    _panel_rows, _squished = [], 0
    for _label in ("Geodude", "Charmeleon", "Crabominable"):
        for _size in range(1, 7):
            for _st, _shiny, _lv in ((None, False, 5), ("paralysis", True, 100)):
                _v = dict(label=_label, trainer="Lt. Surge", level=_lv, status=_st, shiny=_shiny, gender="female",
                          alive=_size, size=_size, hp=50, max_hp=90)
                for _mine in (False, True):
                    _rows = [_bui.ANSI.sub("", r) for r in _bui.panel(_v, _mine, _pw, own_row=True)]
                    _panel_rows += _rows
                    _squished += any("◓◓" in r for r in _rows)
    check("battles: the team's Poke Balls never close up beside a sprite, and nothing runs past the panel",
          _squished == 0 and max(len(r) for r in _panel_rows) <= _pw and any("◓ ◓ ◓ ◓ ◓ ◓" in r for r in _panel_rows))
    # macOS Terminal leaves gaps in block characters: there the device's blocks are solid cells
    _keep_tp = os.environ.get("TERM_PROGRAM")
    _keep3 = _dev.terminal_size
    _drawn_in = {}
    try:
        _dev.terminal_size = lambda: (120, 45)
        for _tp in ("Apple_Terminal", "iTerm.app"):
            os.environ["TERM_PROGRAM"] = _tp
            buf = io.StringIO()
            with _ctx2.redirect_stdout(buf):
                _dev.show(["row", "\x1b[32m███\x1b[0m bar", "\x1b[38;5;1;48;5;2m▀\x1b[0m"], width=46, info=["x"],
                          keys=_list_keys, slots=("Gen 1", "Page 1/7"))
            _drawn_in[_tp] = buf.getvalue()
    finally:
        _dev.terminal_size = _keep3
        if _keep_tp is None:
            os.environ.pop("TERM_PROGRAM", None)
        else:
            os.environ["TERM_PROGRAM"] = _keep_tp
    _apple, _iterm = _drawn_in["Apple_Terminal"], _drawn_in["iTerm.app"]
    check("macOS Terminal: the Pokedex is drawn with no block characters (solid cells instead); others keep them",
          not (set(_apple) & _dev.BLOCKS) and "\x1b[38;5;1;48;5;2m\x1b[7m▅" in _apple
          and "\x1b[7m" in _apple and "Page 1/7" in _apple
          and "▀" in _iterm and "███" in _iterm and _dev.CSI_RE.sub("", _apple).count("\n") == _dev.CSI_RE.sub("", _iterm).count("\n"))
    # Ratty: found with its support query (any other terminal just answers the device attributes query)
    import ratty as _rt
    import pty as _pty, threading as _thr
    def _fake_terminal(reply_ratty, answer=True):
        master, slave = _pty.openpty()
        __import__("tty").setcbreak(slave)               # as the Pokedex has it when it asks
        def _respond():
            got = b""
            while b"\x1b[0c" not in got:
                got += os.read(master, 1024)
            if answer:
                os.write(master, (b"\x1b_ratty;g;s;v=1;fmt=obj|glb|stl;payload=1\x1b\\" if reply_ratty else b"") + b"\x1b[?62;22c")
        _t = _thr.Thread(target=_respond, daemon=True)
        _t.start()
        _t0 = time.monotonic()
        found = _rt.detect(slave, slave, timeout=0.6)
        _took = time.monotonic() - _t0
        os.close(master); os.close(slave)
        return found, _took
    _yes, _no, _silent = _fake_terminal(True), _fake_terminal(False), _fake_terminal(False, answer=False)
    check("Ratty: found by its reply; any other terminal answers at once, so there's no waiting",
          _yes[0] and not _no[0] and _no[1] < 0.3 and not _silent[0])
    _obj = _rt.model()
    _reg = _rt.register()
    _payloads = [part.rsplit(";", 1)[1] for part in _reg.split("\x1b\\") if "source=payload" in part]
    import base64 as _b64
    check("Ratty: the model goes in whole base64 chunks with no '=' (Ratty reads '=' as a field)",
          len(_obj) % 3 == 0 and _payloads and all("=" not in p for p in _payloads)
          and b"".join(_b64.b64decode(p) for p in _payloads) == _obj
          and _reg.count("more=0") == 1 and _obj.count(b"\nf ") == 2 * _obj.count(b"\nv ") // 4
          and b"vn 0 0 1" in _obj and b"vn 0 0 -1" not in _obj)        # flat, facing the way it reads
    _rt._active, _rt._placed = True, None
    try:
        _keep2 = _dev.terminal_size
        _dev.terminal_size = lambda: (80, 24)
        buf = io.StringIO()
        with _ctx2.redirect_stdout(buf):
            _dev.show(["row"] * 10, width=46, keys=_list_keys)
            _dev.show(["row"] * 10, width=46, keys=_list_keys)       # same size: placed once
        _out = buf.getvalue()
        _frame_w = max(_dev.visible_width(l) for l in _out.split("\x1b[H", 1)[1].split("\n")[:3])
    finally:
        _rt._active = False
        _dev.terminal_size = _keep2
    _placements = re.findall(r"\x1b_ratty;g;p;([^\x1b]*)", _out)
    check("Ratty: placed once, in the middle of the Pokedex as drawn, behind it and turned to read from the back",
          len(_placements) == 1 and f"col={_frame_w // 2};" in _placements[0] and "ry=180" in _placements[0]
          and "depth=-600" in _placements[0] and "pz=878" in _placements[0])
    _solid = _script[_script.index("# === SOLID SPRITES IN macOS TERMINAL ==="):]
    _solid = _solid[: _solid.index("\nfi\n") + 4]
    _sp = "\x1b[38;5;1m\x1b[48;5;2m▀\x1b[0m \x1b[38;5;3m▄\x1b[0m\n\x1b[38;5;4m▀\x1b[0m"
    _sr = [subprocess.run(["zsh", "-f", "-c", 'sprite="$1"; ' + _solid + '\nprint -rn -- "$sprite"', "zsh", _sp],
                          env=dict(os.environ, TERM_PROGRAM=_tp), capture_output=True, text=True).stdout
           for _tp in ("Apple_Terminal", "iTerm.app")]
    check("macOS Terminal: the catch sprite's half blocks become even lower blocks, reversed for top halves (no stripes); others unchanged",
          _sr[0] == _sp.replace("▄", "▅").replace("▀", "\x1b[7m▅\x1b[27m") and _sr[1] == _sp)
    check("24-bit colour: the catch sprite gets the same 256 colours as the Pokedex in macOS Terminal",
          _zr.returncode == 0 and _zr.stdout == _dev.to_256(_zsprite) and ";2;" not in _zr.stdout)
    # After a battle: EVs, friendship (a Gym Leader's +3) and an eaten berry are saved to the Pokemon's story
    _cl4 = __import__("collection")
    _rec = _cl4.reconcile()[0]
    _cl4.set_held(_rec["id"], "sitrus-berry")
    _rec = _cl4.get(_rec["id"])
    _g = bt.Battle("Ash", [_rec], "Brock", [{"name": "magikarp", "exp": 0, "id": ""}], seed=1, gains=(0,))
    _f = _g.sides[0].current
    _f.hp = max(1, _f.max_hp // 2)
    _g._berries(_f)
    _f.add_evs({"speed": 1})
    _before = _f.friendship
    _bui.save_growth([_f], bonus=True)
    _after = _cl4.get(_rec["id"])
    check("after a battle: its new EVs, friendship (+3 for a Gym Leader) and an eaten berry are saved",
          _after.get("held") is None and _after.get("evs", {}).get("speed", 0) >= 1
          and _after.get("friendship") == min(255, _before + (3 if _before < 100 else 2 if _before < 200 else 1)))
    # Champion Ribbons: kept for life, shown, travel in trades (checked like everything else)
    _cl3 = __import__("collection")
    recs = _cl3.reconcile()
    _cl3.add_ribbon([recs[0]["id"]], "champion", 1, "Ash")
    _cl3.add_ribbon([recs[0]["id"]], "champion", 2, "Ash")
    rec0 = _cl3.get(recs[0]["id"])
    check("ribbons: the Hall of Fame team gets the Champion Ribbon (each time)",
          _cl3.ribbon_count(rec0) == 2 and rec0["ribbons"][0]["run"] == 1 and rec0["ribbons"][0]["trainer"] == "Ash")
    sent = _cl3.for_trade(rec0)
    arrived = _cl3.clean_details(dict(sent, ribbons=sent["ribbons"] + [{"kind": "fake"}, "junk"]),
                                 rec0["name"], rec0.get("shiny"))
    check("ribbons: they travel with a traded Pokemon, and made-up ones are dropped",
          [r["kind"] for r in arrived["ribbons"]] == ["champion", "champion"])
    import battle_ui as _bui
    themed = _bui.computer_team(6, [25], "water")
    check("practice: a themed team is all one type, at your strongest Pokemon's level",
          len(themed) == 6 and all("water" in bt.species(p["name"])["types"] for p in themed)
          and all(23 <= lv(p) <= 25 for p in themed))

    try:
        g1.check(0, ("move", 9)); check("battles: impossible choices are refused", False)
    except bt.BattleError:
        check("battles: impossible choices are refused", True)

    # Moving to a new computer (transfer.py): the parts that guard against bad files
    import io as _io, tarfile as _tar
    import transfer as tr
    tr.SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}          # quicker, same code paths

    def sealed(members, pw="right-passphrase"):
        buf = _io.BytesIO()
        with _tar.open(fileobj=buf, mode="w:gz") as t:
            for name, data in members:
                info = _tar.TarInfo(name); info.size = len(data)
                t.addfile(info, _io.BytesIO(data))
        return tr.seal(buf.getvalue(), pw)

    def refused(fn):
        try:
            fn(); return False
        except tr.TransferError:
            return True

    good = {"pokedex.txt": b"pikachu 2\n", "trainer.json": b'{"name": "Ash"}'}
    payload = tr._bundle(good, "test")
    got, _m = tr._unbundle(tr.unseal(tr.seal(payload, "right-passphrase"), "right-passphrase"))
    check("export file: what's sealed comes back exactly", got == good)
    blob = tr.seal(payload, "right-passphrase")
    check("export file: a wrong passphrase is refused", refused(lambda: tr.unseal(blob, "wrong-passphrase")))
    _ok = {"pokedex.txt": b"pikachu 1\n", "battles.log": b'{"kind": "gym", "gym": 0, "won": true}\n',
           "bag.json": b'{"potion": 2}', "elite.json": b"{}", "hall_of_fame.json": b"[]", "daily.json": b"{}"}
    tr._validate(dict(_ok))
    check("export file: the 1.1 parts (battles, bag, Elite Four, Hall of Fame, daily) are checked like the rest",
          refused(lambda: tr._validate(dict(_ok, **{"battles.log": b"not a battle"})))
          and refused(lambda: tr._validate(dict(_ok, **{"bag.json": b"[1, 2]"})))
          and refused(lambda: tr._validate(dict(_ok, **{"hall_of_fame.json": b"{}"})))
          and tr._summary(_ok)["badges"] == 1)
    flipped = bytearray(blob); flipped[len(blob) // 2] ^= 1
    check("export file: a single changed byte is refused", refused(lambda: tr.unseal(bytes(flipped), "right-passphrase")))
    check("export file: a cut-short copy is refused", refused(lambda: tr.unseal(blob[:-40], "right-passphrase")))
    evil = sealed([("../../.zshrc", b"rm -rf ~"), ("manifest.json", b"{}")])
    check("export file: a path outside poketerm's folder is refused, never written",
          refused(lambda: tr._unbundle(tr.unseal(evil, "right-passphrase"))))
    lnk = _io.BytesIO()
    with _tar.open(fileobj=lnk, mode="w:gz") as t:
        info = _tar.TarInfo("pokedex.txt"); info.type = _tar.SYMTYPE; info.linkname = "/etc/passwd"; t.addfile(info)
    check("export file: links inside it are refused",
          refused(lambda: tr._unbundle(tr.unseal(tr.seal(lnk.getvalue(), "pw-pw-pw-pw"), "pw-pw-pw-pw"))))
    import json as _json, hashlib as _h
    man = _json.dumps({"format": 1, "files": {"pokedex.txt": _h.sha256(b"mew 1\n").hexdigest()}}).encode()
    swapped = sealed([("manifest.json", man), ("pokedex.txt", b"mew 99\n")])
    check("export file: contents that don't match its list are refused",
          refused(lambda: tr._unbundle(tr.unseal(swapped, "right-passphrase"))))
    check("export file: a Pokedex with odd lines is refused",
          refused(lambda: tr._validate({"pokedex.txt": b"pikachu lots\n"})))
    e1 = {"seq": 1, "event": "commit", "trade_id": "t1", "prev": store.GENESIS}; e1["hash"] = store._entry_hash(e1)
    e2 = {"seq": 2, "event": "commit", "trade_id": "t2", "prev": e1["hash"]}; e2["hash"] = store._entry_hash(e2)
    journal = (_json.dumps(e1) + "\n" + _json.dumps(e2) + "\n").encode()
    check("export file: a sound trade history is accepted (and counted)", tr._check_journal(journal.decode()) == 2)
    check("export file: an edited trade history is refused",
          refused(lambda: tr._validate({"pokedex.txt": b"", "trade/trades.log": journal.replace(b'"t1"', b'"t9"')})))
    ident = store.load_identity()
    key, crt = store.KEY_FILE.read_bytes(), store.CERT_FILE.read_bytes()
    check("export file: a matching identity key and certificate are accepted",
          tr._check_identity(key, crt) == ident.fingerprint)
    store.KEY_FILE, store.CERT_FILE = store.KEY_FILE.with_name("other.key"), store.CERT_FILE.with_name("other.crt")
    store._create_identity()
    other_key = store.KEY_FILE.read_bytes()
    store.KEY_FILE, store.CERT_FILE = store.KEY_FILE.with_name("identity.key"), store.CERT_FILE.with_name("identity.crt")
    check("export file: someone else's key with your certificate is refused",
          refused(lambda: tr._check_identity(other_key, crt)))
    check("export file: half an identity (key, no certificate) is refused",
          refused(lambda: tr._validate({"pokedex.txt": b"", "trade/identity.key": key})))
    os.environ[tr.PASSPHRASE_ENV] = "short"
    check("export file: a passphrase under 8 characters isn't allowed", refused(lambda: tr._passphrase(confirm=True)))
    del os.environ[tr.PASSPHRASE_ENV]

    # A page is never cleared with ESC[2J (some terminals keep the old screen in
    # the scroll history), and never drawn taller than the window (it would scroll).
    import contextlib, io, device
    real_size = device.terminal_size
    try:
        device.terminal_size = lambda: (60, 12)
        device._last_size = None
        drawn = io.StringIO()
        with contextlib.redirect_stdout(drawn):
            device.show([f"line {i}" for i in range(40)], width=40, keys=[("b", "Back")])
        out = drawn.getvalue()
        check("a page taller than the window fits in it: nothing scrolled into the history, no ESC[2J or ESC[3J",
              "\x1b[2J" not in out and "\x1b[3J" not in out and scrolled_rows(out.encode(), 12) == 0
              and "line 0" in out)
    finally:
        device.terminal_size = real_size
        device._last_size = None

    # The Pokedex list stays the same size whichever Pokemon is selected
    import pokedex as pdx
    pdx.GEN_DIR = __import__("pathlib").Path(REPO, "files", "gen_files")
    real = pdx.traded_from, device.terminal_size
    heights = []
    try:
        pdx.traded_from = lambda name: [{"peer": "Misty"}] if name == "bulbasaur" else []
        device.terminal_size = lambda: (120, 50)
        dex = {"bulbasaur": {"normal": 1, "shiny": 0}, "ivysaur": {"normal": 1, "shiny": 0}}
        for cursor in (0, 1, 2):                    # traded, caught, not caught yet
            drawn = io.StringIO()
            with contextlib.redirect_stdout(drawn):
                pdx.draw(1, cursor, pdx.load_generation(1), dex)
            heights.append(drawn.getvalue().count("\n"))
    finally:
        pdx.traded_from, device.terminal_size = real
        device._last_size = None
    check("the Pokedex is the same size whichever Pokemon is selected (traded, caught or not caught)",
          len(set(heights)) == 1)

    # Daily challenges (daily.py)
    import daily as _daily
    from datetime import datetime as _dt, timedelta as _td, date as _date
    _daily.STATE = store.APP_DIR / "daily.json"
    _daily._types_of = lambda n: {"squirtle": ["water"], "psyduck": ["water"], "pidgey": ["normal", "flying"],
                                  "chikorita": ["grass"]}.get(n, ["normal"])
    _daily._gen_of = lambda n: 2 if n == "chikorita" else 1
    day = _date(2026, 12, 1)
    check("daily: three challenges a day, the same for everyone that day",
          len(_daily.challenges(day)) == 3 and _daily.challenges(day) == _daily.challenges(day)
          and _daily.challenges(day) != _daily.challenges(day + _td(days=1)))
    noon = _dt(2026, 12, 1, 12, 0).astimezone()
    real_noon = lambda: noon
    if os.path.exists(_daily.STATE):
        os.unlink(_daily.STATE)
    st0 = {}
    check("daily: rewards need one online time check first", _daily.check_clock(st0, noon, lambda: None)[1] is not None)
    st1 = {}
    check("daily: a clock that matches the real time is fine", _daily.check_clock(st1, noon, real_noon) == (noon, None))
    st2 = {}
    check("daily: a clock turned forward is caught (the real time is checked online)",
          _daily.check_clock(st2, noon + _td(days=1), real_noon)[1] is not None)
    st3 = {"high_water": (noon + _td(days=2)).isoformat(), "last_real": noon.isoformat(), "last_checked": noon.isoformat()}
    check("daily: turning the clock back after a jump forward pauses challenges",
          "backwards" in (_daily.check_clock(st3, noon, real_noon)[1] or ""))
    st4 = {"last_real": noon.isoformat(), "last_checked": noon.isoformat()}
    check("daily: offline, rewards work for a while after the last check...",
          _daily.check_clock(st4, noon + _td(days=1), lambda: None)[1] is None)
    st5 = {"last_real": noon.isoformat(), "last_checked": noon.isoformat()}
    check("daily: ...and then wait for an online check",
          _daily.check_clock(st5, noon + _td(days=5), lambda: None)[1] is not None)
    import collection as _cl
    _cl.LOG.write_text("")
    for i, (name, hour) in enumerate([("squirtle", 9), ("psyduck", 10), ("pidgey", 11), ("chikorita", 11),
                                      ("squirtle", 23)]):          # the last one is "in the future" at noon
        _cl._append({"e": "caught", "id": f"d{i:015d}", "pokemon": {"name": name, "shiny": False,
                     "caught_at": _dt(2026, 12, 1, hour, 0).astimezone().isoformat()}})
    got = _daily.progress(day, noon)
    kinds = {c["kind"]: c for c in _daily.challenges(day)}
    ok = True
    if "count" in kinds:
        ok &= got[kinds["count"]["id"]] == min(4, kinds["count"]["target"])
    if "type" in kinds and kinds["type"]["type"] == "water":
        ok &= got[kinds["type"]["id"]] == min(2, kinds["type"]["target"])
    check("daily: progress counts that day's catches, but not ones stamped in the future", ok
          and _daily.progress(day, noon + _td(hours=12))[kinds.get("count", {"id": "x"})["id"]] >= 4
          if "count" in kinds else ok)
    if os.path.exists(_daily.STATE):
        os.unlink(_daily.STATE)
    new1, xp1, p1 = _daily.claim(online=real_noon, now=noon)
    new2, xp2, p2 = _daily.claim(online=real_noon, now=noon + _td(minutes=1))
    check("daily: each finished challenge pays out once", p1 is None and new2 == [] and xp2 == 0)

    # Releasing duplicates and candy (release.py)
    import release as _rel, bag as _bg, hashlib as _hl, collection as _cl2
    _bg.FILE = store.APP_DIR / "bag.json"
    store.POKEDEX_FILE.chmod(0o644) if store.POKEDEX_FILE.exists() else None
    dex = "rattata 3\nrattata (shiny) 1\npidgey 1\n"
    store.POKEDEX_FILE.write_text(dex)
    store.POKEDEX_HASH.write_text(f"{_hl.sha256(dex.encode()).hexdigest()}  {store.POKEDEX_FILE}\n")
    _cl2.LOG.write_text("")
    recs = _cl2.reconcile()
    rats = [r for r in recs if r["name"] == "rattata" and not r.get("shiny")]
    _cl2.set_exp({rats[2]["id"]: bt.exp_for_level(12, bt.growth_rate("rattata"))})    # the best Rattata
    _cl2.set_favourite(rats[1]["id"], True)
    recs = _cl2.reconcile()
    counts = store._parse(store.POKEDEX_FILE.read_text())
    plan = _rel.extras(recs, counts)
    check("release: bulk release keeps favourites, shinies and your highest level of each",
          [r["id"] for r in plan] == [rats[0]["id"]])
    candy0 = _bg.candy()
    gone, xp, candy = _rel.release([rats[0]["id"]])
    text = store.POKEDEX_FILE.read_text()
    check("release: it leaves your Pokedex (still trusted) and gives XP and candy",
          "rattata 2" in text and store._pokedex_untampered(text) and xp == 5 and candy == 1
          and _bg.candy() == candy0 + 1 and rats[0]["id"] not in {r["id"] for r in _cl2.reconcile()})
    def refused(pid):
        try:
            _rel.release([pid]); return False
        except _rel.ReleaseError:
            return True
    pidgey = next(r for r in _cl2.reconcile() if r["name"] == "pidgey")
    shiny_rat = next(r for r in _cl2.reconcile() if r["name"] == "rattata" and r.get("shiny"))
    check("release: favourites can't be released", refused(rats[1]["id"]))
    check("release: nor your last one of a kind (it isn't a duplicate)", refused(pidgey["id"]) and refused(shiny_rat["id"]))
    check("candy: higher levels cost more (1 more candy every 5 levels)",
          [_rel.candy_cost(l) for l in (1, 4, 5, 10, 55, 99)] == [1, 1, 2, 3, 12, 20])
    _bg.add_candy(5)
    _keep_cap = _rel.candy_cap
    try:
        _rel.candy_cap = lambda: 10                     # no badges: candy stops at Lv 10
        try:
            _rel.feed_candy(next(r for r in _cl2.reconcile() if r["id"] == rats[2]["id"]))
            _capped = ""
        except _rel.ReleaseError as e:
            _capped = str(e)
        check("candy: it can't raise a Pokemon past your badge level (battles still can)",
              "past Lv 10 until you have 2 badges" in _capped and _bg.candy() >= 5)
        _rel.candy_cap = lambda: 100
        fed = _rel.feed_candy(next(r for r in _cl2.reconcile() if r["id"] == rats[2]["id"]))
    finally:
        _rel.candy_cap = _keep_cap
    check("candy: feeding raises a Pokemon one level and is saved", fed.level == 13
          and next(r for r in _cl2.reconcile() if r["id"] == rats[2]["id"])["exp"] == fed.exp)

    # Efficiency: bundled species data, log compaction, daily check only when needed
    import json as _js
    pika_file = _js.loads(_P(REPO, "files", "cache", "api_data", "pikachu.json").read_text())
    check("species data: one bundled file, the same as each Pokemon's own file",
          len(bt.species_data()) == 905 and bt.species("pikachu")["base"] == dict(pika_file["stats"])
          and bt.species("pikachu")["weight"] == pika_file["weight"]
          and bt.types_of("bulbasaur") == ["grass", "poison"] and bt.colour_of("pikachu") == "yellow")
    _cl2.LOG.write_text("")
    for i in range(3):                               # three catches...
        _cl2._append({"e": "caught", "id": f"c{i:015d}", "pokemon": {"name": "rattata", "shiny": False,
                      "caught_at": f"2026-11-0{i + 1}T10:00:00+00:00", "nature": "Bold", "catch_no": i + 1}})
    for n in range(40):                              # ...lots of levelling and renaming...
        _cl2._append({"e": "exp", "id": "c000000000000000", "exp": n * 10},
                     {"e": "renamed", "id": "c000000000000001", "nickname": f"Rat{n % 3}"})
    _cl2._append({"e": "favourite", "id": "c000000000000000", "on": True},
                 {"e": "released", "id": "c000000000000002", "at": "2026-11-05T10:00:00+00:00"})
    before_events = _cl2._events()
    before = _cl2._replay(before_events)
    lines_before = len(_cl2.LOG.read_text().splitlines())
    check("log compaction: compacting the log is done only when asked or when it's big",
          _cl2.maybe_compact() is False)
    check("log compaction: your Pokemon come out exactly the same, in far fewer lines",
          _cl2.maybe_compact(force=True) and _cl2._replay(_cl2._events()) == before
          and len(_cl2.LOG.read_text().splitlines()) < lines_before / 10)
    check("log compaction: every catch is kept, even a released one (catch history counts it)",
          sum(1 for e in _cl2._events() if e["e"] == "caught") == 3
          and _cl2.LOG.with_name(_cl2.LOG.name + ".before-compact").exists())
    # A day whose challenges include "Catch N Pokemon", so the test doesn't depend on today's.
    cday = next(_date(2026, 12, 1) + _td(days=n) for n in range(60)
                if any(c["kind"] == "count" for c in _daily.challenges(_date(2026, 12, 1) + _td(days=n))))
    count = next(c for c in _daily.challenges(cday) if c["kind"] == "count")
    at = _dt(cday.year, cday.month, cday.day, 12, 0).astimezone()
    _daily.STATE.write_text(_js.dumps({"claimed": {}}))
    _cl2.LOG.write_text("")
    _br.LOG.write_text("")
    check("daily: no claim is started after a catch that finishes nothing", _daily.ready(now=at) is False)
    for i in range(count["target"]):
        _cl2._append({"e": "caught", "id": f"r{i:015d}", "pokemon": {"name": "pidgey", "shiny": False,
                      "caught_at": (at - _td(hours=1)).isoformat()}})
    check("daily: ...but one is when a challenge looks finished", _daily.ready(now=at) is True)
    # Leaving a battle half way: a loss (as a forfeit), the Elite Four back to the start
    _br.PENDING = store.APP_DIR / "battle_in_progress.json"
    _br.LOG.write_text("")
    _br.begin("practice", "Gary", 3, their_size=3)
    _left = _br.left_battle()
    _hist = _br.history()
    _br.begin("trainer", "Misty", 3); _br.done()
    _nothing = _br.left_battle()
    import gyms as _gyq
    _keep_elite = _gyq.elite_result
    _reset = []
    _gyq.elite_result = (lambda real: (lambda i, won: (_reset.append((i, won)), real(i, won))[1]))(_gyq.elite_result)
    _br.begin("elite", "Bruno", 6, gym=9, their_size=5)
    _br.left_battle()
    _gyq.elite_result = _keep_elite
    check("leaving a battle: it counts as a forfeited loss (no XP), once; a battle that ended isn't counted",
          _left and _left["opponent"] == "Gary" and len(_hist) == 1 and not _hist[0]["won"] and _hist[0]["forfeit"]
          and _hist[0]["xp"] == 0 and _nothing is None and not _br.PENDING.exists())
    check("leaving an Elite Four battle sends the challenge back to the start, as losing does", _reset == [(9, False)])
    _br.LOG.write_text("")
    # Trainer XP: a forfeit earns none, but uses up one of the day's 10 XP battles
    _br.LOG.write_text("")
    _ff = _br.save("trainer", "Misty", 3, False, forfeit=True)
    _wins = [_br.save("practice", "Gary", 3, True) for _ in range(_br.XP_BATTLES_PER_DAY)]
    check("trainer XP: no XP for forfeiting, and a forfeit counts toward the 10 XP battles a day",
          _ff == 0 and _wins[:-1] == [25] * (_br.XP_BATTLES_PER_DAY - 1) and _wins[-1] == 0
          and _br.save("trainer", "Brock", 3, False) == 0)
    _br.LOG.write_text("")

    # Accessibility (device.py)
    import device as _dev
    check("colour-blind palette: green (good) becomes blue and red (bad) becomes orange",
          _dev.recolour("\x1b[32m✔") == "\x1b[38;5;39m✔" and _dev.recolour("\x1b[1;38;5;160mx") == "\x1b[1;38;5;208mx")
    import colours as _col
    check("colour-blind palette: favourites' swatches, rank badges and achievement headings swap too",
          _dev.recolour("\x1b[38;5;114m▆▆") == "\x1b[38;5;39m▆▆"              # a green species swatch
          and _dev.recolour("\x1b[48;5;210m\x1b[38;5;16m ✦ Elite Four ✦") == "\x1b[48;5;208m\x1b[38;5;16m ✦ Elite Four ✦"
          and _dev.recolour("\x1b[38;5;46mLevel") == "\x1b[38;5;39mLevel"
          and _dev.recolour("\x1b[1;31mUbuntu") == "\x1b[1;38;5;208mUbuntu")
    check("colour-blind palette: pictures keep their colours (sprites, Poke Balls)",
          _dev.recolour("\x1b[38;2;10;200;30m▀") == "\x1b[38;2;10;200;30m▀"
          and _dev.recolour("\x1b[38;5;197m█") == "\x1b[38;5;197m█")
    check("NO_COLOR: colours are removed, bold is kept",
          _dev.strip_colour("\x1b[1;31;47mX\x1b[0m") == "\x1b[1mX\x1b[0m")
    check("NO_COLOR: a bar's empty part becomes ░ so it still reads",
          _dev.strip_colour("\x1b[38;5;71m▆▆\x1b[38;5;238m▆▆▆") == "▆▆░░░")
    _dev.use_casing(True)
    cb_casing = (_dev.GREEN, _dev.GREEN_BTN, _dev.LIGHT_RED, _dev.LIGHT_GREEN)
    _dev.use_casing(False)
    check("colour-blind palette: the device itself changes too (displays and lights), and back again",
          cb_casing == (153, 74, 208, 39) and (_dev.GREEN, _dev.LIGHT_RED, _dev.LIGHT_GREEN) == (107, 160, 76)
          and _dev.recolour("\x1b[38;5;65mhint") == "\x1b[38;5;67mhint")
    st.save({"colourblind": True})
    check("settings: the colour-blind palette can be turned on", st.load()["colourblind"] is True)
    st.save({"shiny_sparkle": False})
    check("settings: the shiny sparkle can be turned off (and is on by default)",
          st.load()["shiny_sparkle"] is False and "shiny_sparkle=off" in st.FILE.read_text()
          and st.DEFAULTS["shiny_sparkle"] is True)
    st.save({})

    # The right half's key buttons never collide with the lights, whatever the page
    # (short pages with little on the green display used to push them down)
    hidden = 0
    for info_n in range(0, 7):
        for k in range(1, device.MAX_KEYS + 1):
            keys = [(chr(97 + i), f"Key{i}") for i in range(k)]
            for h in range(1, 21):
                frame = [ANSI_STRIP.sub("", r) for r in device._device(
                    [f"x{i}" for i in range(h)], 46, [f"i{i}" for i in range(info_n)], keys, ("A", "B"),
                    (True, True, True), "S", "full")]
                rows = [i for i, r in enumerate(frame) if any(f"{c}  {l}" in r for c, l in keys)]
                if any(not any(f"{c}  {l}" in r for r in frame) for c, l in keys) or max(rows) >= len(frame) - 7:
                    hidden += 1
    check("every key button is fully shown above the lights, on any page (short ones too)", hidden == 0)

    # Every key button's label fits its button (on the full device, in the column it lands in)
    import ast as _ast, glob as _glob
    gw = device.RIGHT_WIDTH - 6
    edges = [round(i * (gw + 1) / 2) for i in range(3)]
    cut = []
    for path in sorted(_glob.glob(os.path.join(REPO, "files", "current", "*.py"))):
        if path.endswith("sysinfo.py"):
            continue                                  # its (version, name) pairs aren't keys
        for node in _ast.walk(_ast.parse(open(path).read())):
            if isinstance(node, _ast.List) and node.elts and all(
                    isinstance(e, _ast.Tuple) and len(e.elts) == 2
                    and all(isinstance(x, _ast.Constant) and isinstance(x.value, str) for x in e.elts) for e in node.elts):
                pairs = [(e.elts[0].value, e.elts[1].value) for e in node.elts]
                if any(len(k) > 6 for k, _ in pairs):
                    continue
                cap = max(device.visible_width(k) for k, _ in pairs) + 2
                for i, (k, label) in enumerate(pairs):
                    room = edges[i % 2 + 1] - edges[i % 2] - 1 - cap - 2
                    if device.fit_words(label, max(0, room)) != label:
                        cut.append(f"{os.path.basename(path)}:{node.lineno} {label}")
    check("every key button's label fits on its button (none cut off)", cut == [])

    # Closer to the games: IVs, caught levels, evolution, special moves, rarer legendaries
    import evolution as _evo, pokedex as _pdx, hashlib as _hl2
    from datetime import datetime as _dt2
    check("IVs: the games' stat formula (HP at Lv 50 from base 45: 105 with IV 0, 120 with IV 31)",
          bt.stat_value("hp", 45, "Hardy", 50, 0) == 105 and bt.stat_value("hp", 45, "Hardy", 50, 31) == 120
          and bt.clean_ivs(None) == {k: 31 for k in bt.STAT_NAMES}
          and bt.clean_ivs({k: 32 for k in bt.STAT_NAMES}) == {k: 31 for k in bt.STAT_NAMES})
    weak = bt.Fighter({"name": "pikachu", "exp": bt.exp_for_level(50, bt.growth_rate("pikachu")),
                       "ivs": {k: 0 for k in bt.STAT_NAMES}})
    old = bt.Fighter({"name": "pikachu", "exp": bt.exp_for_level(50, bt.growth_rate("pikachu"))})
    check("IVs: a Pokemon's own IVs set its stats; computer trainers' Pokemon have perfect ones",
          all(weak.stats[k] < old.stats[k] for k in bt.STAT_NAMES))

    def dex_with(text):
        (ts2.APP_DIR / "pokedex.txt").chmod(0o644) if (ts2.APP_DIR / "pokedex.txt").exists() else None
        (ts2.APP_DIR / "pokedex.txt").write_text(text)
        ts2.POKEDEX_HASH.write_text(_hl2.sha256(text.encode()).hexdigest() + "  x\n")
        col.LOG.write_text("")

    import gyms as _gy, battle_record as _brec
    caught_at = {}
    for won in (0, 3, 8):
        _brec.LOG.write_text("".join(_js.dumps({"kind": "gym", "won": True, "gym": i, "date": "2026-11-01"}) + "\n"
                                     for i in range(won)))
        dex_with("dragonite 1\nivysaur 1\nrattata 1\n")
        caught_at[won] = [bt.level_for_exp(col.record_catch(n, False, "Ash")["exp"], bt.growth_rate(n))
                          for n in ("dragonite", "ivysaur", "rattata")]
    _brec.LOG.write_text("")
    dex_with("mewtwo 1\nmew 1\n")
    legend_levels = [bt.level_for_exp(col.record_catch(n, False, "Ash")["exp"], bt.growth_rate(n)) for n in ("mewtwo", "mew")]
    obey_with = {}
    for won in (1, 6):
        _brec.LOG.write_text("".join(_js.dumps({"kind": "gym", "won": True, "gym": i, "date": "2026-11-01"}) + "\n"
                                     for i in range(won)))
        obey_with[won] = (_gy.obedience_level({"name": "mewtwo"}), _gy.obedience_level({"name": "rattata"}),
                          _gy.obedience_level({"name": "rattata", "history": [{"from": "Misty"}]}))
    check("obedience: legendaries are caught at Lv 55 but, like traded Pokemon, obey only up to your badges' level "
          "(Lv 10 with 1 badge, 70 with 6); your own catches always obey",
          legend_levels == [55, 55] and obey_with == {1: (10, 100, 10), 6: (70, 100, 70)} and _gy.badges_for_level(55) == 6)
    drago = col.record_catch("dragonite", False, "Ash")
    check("caught levels: an evolved Pokemon starts at its evolution level, but never above what your badges "
          "allow (Lv 10 with none, 30 with 2-3, no limit with all 8), as in the games",
          caught_at == {0: [10, 10, 1], 3: [30, 16, 1], 8: [55, 16, 1]})
    dex_with("pidgey 2\n")
    olds = col.reconcile()                                  # from before IVs (no IVs saved)
    again = {r["id"]: r["ivs"] for r in col.reconcile()}
    check("IVs: Pokemon from before IVs get their own random ones (not perfect), the same every time",
          all(set(r["ivs"]) == set(bt.STAT_NAMES) and again[r["id"]] == r["ivs"] for r in olds)
          and olds[0]["ivs"] != olds[1]["ivs"] and any(r["ivs"] != {k: 31 for k in bt.STAT_NAMES} for r in olds)
          and col.ivs_for(olds[0]["id"]) == olds[0]["ivs"])
    check("IVs: every new catch gets its own hidden 0-31 for each stat",
          set(drago["ivs"]) == set(bt.STAT_NAMES) and all(0 <= v <= 31 for v in drago["ivs"].values()))
    check("judge: the games' verdict for IVs with the total it's based on (out of 186)",
          _pdx.judge({k: 31 for k in bt.STAT_NAMES}) == "Outstanding (186/186)"
          and _pdx.judge({k: 0 for k in bt.STAT_NAMES}) == "Decent (0/186)"
          and _pdx.judge({k: 20 for k in bt.STAT_NAMES}) == "Above average (120/186)"
          and _pdx.judge({k: 21 for k in bt.STAT_NAMES}) == "Relatively superior (126/186)"
          and _pdx.judge(None) is None)

    # Evolution rules
    lv_rec = lambda name, **kw: dict({"name": name, "id": "e" * 16, "nature": "Hardy"}, **kw)
    noon, night = _dt2(2026, 12, 1, 12), _dt2(2026, 12, 1, 23)
    check("evolution: Bulbasaur evolves at Lv 16 (not 15), Dratini at 30, Dragonair at 55",
          _evo.target(lv_rec("bulbasaur"), 15) is None and _evo.target(lv_rec("bulbasaur"), 16) == "ivysaur"
          and _evo.target(lv_rec("dratini"), 30) == "dragonair" and _evo.target(lv_rec("dragonair"), 55) == "dragonite")
    tyro = lambda atk, dfn: _evo.target(lv_rec("tyrogue", ivs=dict({k: 15 for k in bt.STAT_NAMES}, attack=atk, defense=dfn)), 20)
    check("evolution: Tyrogue becomes Hitmonlee, Hitmonchan or Hitmontop by Attack against Defense",
          (tyro(31, 0), tyro(0, 31), tyro(15, 15)) == ("hitmonlee", "hitmonchan", "hitmontop"))
    check("evolution: Rockruff becomes (Midday) Lycanroc if it levels up in the daytime, as in the games",
          _evo.target(lv_rec("rockruff"), 25, now=noon) == "lycanroc" and _evo.target(lv_rec("rockruff"), 25, now=night) is None)
    picks = {_evo.target(dict(lv_rec("wurmple"), id=f"{i:016x}"), 7) for i in range(40)}
    check("evolution: each Wurmple always goes the same way (Silcoon or Cascoon), as in the games",
          picks == {"silcoon", "cascoon"} and len({_evo.target(lv_rec("wurmple"), 7) for _ in range(5)}) == 1)
    ev = bt.evolution_data()
    ours = set()
    for g in range(1, 9):
        ours |= set((_P(REPO, "files", "gen_files", f"gen{g}_list.txt")).read_text().split())
    check("evolution data: every evolution is between poketerm's Pokemon; Meowth becomes Persian (not Galar's Perrserker)",
          all(w["to"] in ours and f in ours for f, ws in ev["evolves"].items() for w in ws)
          and ev["evolves"]["meowth"] == [{"level": 28, "to": "persian"}] and "linoone" not in ev["evolves"])
    check("evolution: a Pokemon keeps the moves it learned before it evolved",
          set(bt.learnable("bulbasaur", 20)) <= set(bt.learnable("ivysaur", 20)))

    # Saving an evolution safely (and finishing one interrupted part-way)
    dex_with("bulbasaur 1\n")
    bulba = col.reconcile()[0]
    new_rec, first = _evo.evolve(bulba["id"], "ivysaur")
    text = (ts2.APP_DIR / "pokedex.txt").read_text()
    check("evolution: saved - same Pokemon (story kept), Pokedex counts moved, checksum valid, nothing left pending",
          new_rec["id"] == bulba["id"] and new_rec["name"] == "ivysaur" and new_rec["evolutions"][0]["from"] == "bulbasaur"
          and first and ts2._parse(text) == {("ivysaur", False): 1} and ts2._pokedex_untampered(text)
          and not col.EVOLVING.exists())
    try:
        _evo.evolve(bulba["id"], "charizard"); refused = False
    except _evo.EvolutionError:
        refused = True
    check("evolution: only into what it really evolves into", refused)
    dex_with("charmander 1\n")
    char = col.reconcile()[0]
    col.EVOLVING.write_text(_js.dumps({"id": char["id"], "from": ["charmander", False], "to": ["charmeleon", False]}))
    col._append({"e": "evolved", "id": char["id"], "from": "charmander", "to": "charmeleon", "at": col.now()})
    middle = col.reconcile()                      # poketerm stopped here: the Pokedex still says Charmander
    _evo.recover()
    text = (ts2.APP_DIR / "pokedex.txt").read_text()
    after = col.reconcile()
    check("evolution: stopped part-way, nothing is lost - the Pokemon keeps its story and the next start finishes it",
          [r["id"] for r in middle] == [char["id"]] and ts2._parse(text) == {("charmeleon", False): 1}
          and ts2._pokedex_untampered(text) and [(r["id"], r["name"]) for r in after] == [(char["id"], "charmeleon")]
          and not col.EVOLVING.exists())
    col.EVOLVING.write_text(_js.dumps({"id": char["id"], "from": ["charmander", False], "to": ["charmeleon", False]}))
    _evo.recover()
    check("evolution: finishing it twice changes nothing (no double count)",
          ts2._parse((ts2.APP_DIR / "pokedex.txt").read_text()) == {("charmeleon", False): 1})

    # The battle engine's special moves
    class Rolls:
        """A stand-in for the battle's dice: every roll is `value` (randint gives the lowest)."""
        def __init__(self, value): self.value = value
        def random(self): return self.value
        def uniform(self, a, b): return b
        def randint(self, a, b): return a
    def duel(a, a_moves, b, b_moves, a_level=50, b_level=50, b_team=1):
        g = bt.Battle("Ash", [{"name": a, "exp": bt.exp_for_level(a_level, bt.growth_rate(a))}],
                      "Gary", [{"name": b, "exp": bt.exp_for_level(b_level, bt.growth_rate(b))}] * b_team, seed=3)
        for f, mv in ((g.sides[0].current, a_moves), (g.sides[1].current, b_moves)):
            f.moves, f.pp = list(mv), [10] * len(mv)
        g.rng = Rolls(0.5)
        return g
    g = duel("pikachu", ["protect"], "rattata", ["tackle"])
    hp = g.sides[0].current.hp
    g.play_turn(("move", 0), ("move", 0))
    first_ok = g.sides[0].current.hp == hp and g.log.count("Ash's Pikachu protected itself!") == 2
    g.play_turn(("move", 0), ("move", 0))
    check("Protect: it blocks the attack; used again next turn it's likely to fail (1/3)",
          first_ok and "But it failed!" in g.log and g.sides[0].current.hp < hp)
    g = duel("pidgeot", ["fly"], "rattata", ["tackle"])
    hp = g.sides[0].current.hp
    g.play_turn(("move", 0), ("move", 0))
    turn1 = ("Ash's Pidgeot flew up high!" in g.log and g.sides[0].current.hp == hp
             and g.forced(0) == ("move", 0) and g.valid_choices(0) == [("move", 0)])
    g.play_turn(("move", 0), ("move", 0))
    check("Fly: up high on the first turn (out of reach), attacks on the second",
          turn1 and "Ash's Pidgeot used Fly!" in g.log and g.forced(0) is None and g.sides[1].current.hp < g.sides[1].current.max_hp)
    g = duel("pidgeot", ["fly"], "pidgeot", ["gust"])
    g.play_turn(("move", 0), ("move", 0))
    check("Gust still hits a Pokemon using Fly", g.sides[0].current.hp < g.sides[0].current.max_hp)
    g = duel("snorlax", ["hyper-beam"], "snorlax", ["rest"], b_level=100)
    g.play_turn(("move", 0), ("move", 0))
    resting = g.forced(0)
    g.play_turn(resting, ("move", 0))
    check("Hyper Beam: the user must recharge the next turn", resting == ("move", 0) and "Ash's Snorlax must recharge!" in g.log)
    g = duel("charmander", ["fire-spin"], "rattata", ["tackle"], b_team=2)
    g.play_turn(("move", 0), ("move", 0))
    trapped = g.sides[1].current.bound
    check("Fire Spin: traps for 4-5 turns, hurts each turn, and the trapped Pokemon can't switch out",
          trapped in (3, 4) and "Gary's Rattata is hurt by Fire Spin!" in g.log      # 4-5, less this turn's
          and not any(k == "switch" for k, _ in g.valid_choices(1)))
    g = duel("machop", ["seismic-toss"], "snorlax", ["rest"], a_level=37, b_level=100)
    before = g.sides[1].current.hp
    g.play_turn(("move", 0), ("move", 0))
    check("Seismic Toss: damage equal to the user's level", before - g.sides[1].current.hp == 37)
    g = duel("rattata", ["super-fang"], "snorlax", ["rest"], b_level=100)
    before = g.sides[1].current.hp
    g.play_turn(("move", 0), ("move", 0))
    check("Super Fang: halves the target's HP", g.sides[1].current.hp == before - before // 2)
    g = duel("bulbasaur", ["leech-seed"], "rattata", ["tail-whip"])
    g.sides[0].current.hp -= 20
    g.play_turn(("move", 0), ("move", 0))
    seeded = g.sides[1].current
    g2 = duel("bulbasaur", ["leech-seed"], "oddish", ["tail-whip"])
    g2.play_turn(("move", 0), ("move", 0))
    check("Leech Seed: drains 1/8 HP each turn to the other Pokemon; Grass types are immune",
          seeded.seeded and seeded.hp == seeded.max_hp - seeded.max_hp // 8 and "Gary's Rattata was seeded!" in g.log
          and not g2.sides[1].current.seeded)
    g = duel("snorlax", ["rest"], "rattata", ["tackle"])
    g.sides[0].current.hp = 100                  # Rattata is faster: it hits first, then Snorlax rests
    g.play_turn(("move", 0), ("move", 0))
    sl = g.sides[0].current
    check("Rest: full HP, then asleep for exactly two turns", sl.hp == sl.max_hp and sl.status == "sleep" and sl.sleep_turns == 2)
    g = duel("geodude", ["explosion"], "pikachu", ["protect"])
    g.play_turn(("move", 0), ("move", 0))
    check("Explosion: the user faints even when the other protects itself",
          g.sides[0].current.fainted and g.sides[1].current.hp == g.sides[1].current.max_hp)
    check("battle state: the new move effects are part of what both computers compare each turn",
          all(k in g.state()["sides"][0]["team"][0] for k in ("charging", "hidden", "recharging", "bound", "seeded")))

    def obedience_battle(obey, seed):
        g = bt.Battle("Ash", [{"name": "mewtwo", "exp": bt.exp_for_level(55, bt.growth_rate("mewtwo")), "obey": obey}],
                      "Gary", [{"name": "snorlax", "exp": bt.exp_for_level(100, bt.growth_rate("snorlax"))}], seed=seed)
        g.sides[1].current.moves, g.sides[1].current.pp = ["rest"], [99]
        me = g.sides[0].current
        me.moves, me.pp = ["confusion", "swift"], [99, 99]
        for _ in range(30):
            if g.winner is not None:
                break
            if me.status == "sleep":
                me.status, me.sleep_turns = None, 0           # count its choices, not its naps
            g.play_turn(("move", 0), ("move", 0))
        used = sum(1 for l in g.log if l == "Ash's Mewtwo used Confusion!")
        refused = sum(1 for l in g.log if any(w in l for w in ("loafing", "won't obey", "turned away", "pretended", "began to nap")))
        return used, refused
    low, high = obedience_battle(10, 7), obedience_battle(70, 7)
    check("obedience: a Lv 55 legendary with 1 badge mostly won't do as it's told; with 6 badges it always does",
          low[1] > low[0] and high[1] == 0 and high[0] >= 25)

    # Many random battles (special moves included): none crash, all end, and the
    # same seed and choices always give the same battle (what keeps two computers in step)
    import random as _rnd
    special = sorted(bt.PROTECT | set(bt.CHARGE) | bt.RECHARGE | set(bt.BIND) | bt.LEVEL_DAMAGE | bt.HALF_HP
                     | bt.SELF_KO | {"leech-seed", "rest", "rapid-spin", "psywave", "endeavor"})
    special = [m for m in special if m in bt.moves_data()]
    pool = sorted(n for n in ours if bt.learnsets().get(n))
    problems = []
    import items as _items
    _abilities = sorted(json.loads((bt.DATA / "abilities.json").read_text()))
    _held = sorted(k for k in _items.FINDS if _items.kind(k) == "held") + [None] * 6
    for b in range(40):
        r = _rnd.Random(b)
        teams = [[{"name": r.choice(pool), "exp": bt.exp_for_level(r.randint(5, 100), "medium-slow"),
                   "ivs": bt.random_ivs(r), "obey": r.choice([10, 30, 100]), "ability": r.choice(_abilities),
                   "held": r.choice(_held), "gender": r.choice(["male", "female", None])}
                  for _ in range(3)] for _ in range(2)]
        moves = [[r.sample(special, 2) + r.sample(sorted(bt.moves_data()), 2) for _ in range(3)] for _ in range(2)]
        def play():
            g = bt.Battle("A", teams[0], "B", teams[1], seed=b)
            for s_ in (0, 1):
                for f, mv in zip(g.sides[s_].team, moves[s_]):
                    f.moves, f.pp = list(mv), [5] * 4
            pick = _rnd.Random(1000 + b)
            for _ in range(300):
                if g.winner is not None:
                    break
                if g.needs_switch(0) or g.needs_switch(1):
                    g.replace_fainted({s_: pick.choice(g.valid_choices(s_))[1] for s_ in (0, 1) if g.needs_switch(s_)})
                    continue
                g.play_turn(pick.choice(g.valid_choices(0)), pick.choice(g.valid_choices(1)))
            return g.winner, g.state_hash(), len(g.log)
        try:
            first, again = play(), play()
            if first[0] is None or first != again:
                problems.append((b, first, again))
        except Exception as e:
            problems.append((b, repr(e)))
    check("battles: 40 random battles (any move, ability and held item) - none crash, all finish, each replays exactly",
          problems == [])

    # The games' battle rules (battle_engine.py): weather, abilities, screens and
    # hazards, moves whose power varies, lock-in moves, held items, the Exp. Share
    def rmon(name, lv, moves, **kw):
        """A Pokemon for the rules tests: its moves, ability, item... as given."""
        return dict({"name": name, "nature": "Hardy", "exp": bt.exp_for_level(lv, bt.growth_rate(name)),
                     "id": kw.pop("pid", ""), "ability": None, "held": None}, **kw, _moves=moves)

    def duel(a, b, seed=1, gains=(0,)):
        """A battle between teams `a` and `b` (lists of rmon), moves set as given."""
        g = bt.Battle("Ash", a, "Gary", b, seed=seed, gains=gains)
        for sd, team in zip(g.sides, (a, b)):
            for f, r in zip(sd.team, team):
                f.moves, f.pp = list(r["_moves"]), [20] * len(r["_moves"])
                f.status = r.get("status")
        g.start()
        return g

    def turns(g, *pairs):
        for a, b in pairs:
            if g.winner is None:
                g.play_turn(a, b)
        return g

    M0, M1, M2, M3 = ("move", 0), ("move", 1), ("move", 2), ("move", 3)

    def dmg(attacker, defender, move, weather=None, terrain=None, **fx):
        """The damage `attacker` (rmon) does to `defender` with `move`: no random roll, no critical hit."""
        g = duel([attacker], [defender])
        g.weather, g.weather_turns = weather, 5 if weather else 0
        g.terrain, g.terrain_turns = terrain, 5 if terrain else 0
        g.side_fx[1].update(fx)
        u, t = g.sides[0].current, g.sides[1].current
        mv = bt.moves_data()[move]
        t_ = g._move_type(u, move, mv)
        return g._damage(u, t, g._power(u, t, move, mv, 0, quiet=True), mv["class"], t_, False, 1.0, name=move, mv=mv)

    # Learning a move: every move's card and list row fit the screen without wrapping
    import battle_ui as _bui_l
    _wide = [m for m, d in bt.moves_data().items()
             if any(len(_bui_l.ANSI.sub("", l)) > _bui_l.WIDTH for l in _bui_l.move_card(m, d) + _bui_l.move_about(d, 3))
             or len(_bui_l.ANSI.sub("", "  1  " + _bui_l.move_row(m, d))) > _bui_l.WIDTH]
    check("learning a move: every move's card and row fit the screen (no wrapping)", _wide == [])

    # The party's Poke Balls: a ball only greys once "... fainted!" is said (not when its HP hits 0)
    _g = duel([rmon("charizard", 60, ["flamethrower"])], [rmon("togedemaru", 20, ["splash"]), rmon("pidgey", 20, ["splash"])])
    _st = len(_g.log)
    turns(_g, (M0, M0))
    _rows = [(_g.log[i], _g.views[i][1]["balls"]) for i in range(_st, len(_g.log))]
    _at = next(n for n, (l, _) in enumerate(_rows) if l.endswith("fainted!"))
    check("battle: a Poke Ball greys out only when the faint is shown, not as the HP hits 0",
          all(b[0] == "ok" for _, b in _rows[:_at]) and _rows[_at][1] == ["out", "ok"])

    # The gym badge ceremony: eight badge pictures, every frame the same size, skippable
    import badge_art as _ba
    _pics = [_ba.picture(i) for i in range(8)]
    check("badges: each of the eight is a 16x8 picture, and each looks different",
          all(len(p) == 8 and all(len(_bui_l.ANSI.sub("", l)) == 16 for l in p) for p in _pics)
          and len({tuple(p) for p in _pics}) == 8)
    _frames = []
    _ba.ceremony(1, "Misty", "Cascade Badge", "Next: Gym 3", 46, lambda l, d: _frames.append((l, d)), lambda s: False)
    _quick = []
    _ba.ceremony(1, "Misty", "Cascade Badge", "Next: Gym 3", 46, lambda l, d: _quick.append((l, d)), lambda s: False,
                 animate=False)
    _end = " ".join(_bui_l.ANSI.sub("", l) for l in _frames[-1][0])
    check("badges: the ceremony keeps one size, ends on the badge case, and shows just the end with animations off",
          len(_frames) > 20 and len({len(l) for l, _ in _frames}) == 1 and _frames[-1][1] is True
          and "You received the Cascade Badge" in _end and "from Misty!" in _end and "2/8" in _end
          and "Next: Gym 3" in _end and len(_quick) == 1 and _quick[0][0] == _frames[-1][0])
    _skip = []
    _ba.ceremony(1, "Misty", "Cascade Badge", "", 46, lambda l, d: _skip.append(l), lambda s: True)
    check("badges: a key press skips straight to the end", len(_skip) == 2)

    # Releasing a Pokemon: it walks off the screen, every frame the same size, skippable
    import release_anim as _ra, trade_ui as _tu3
    _keep_sprite = _tu3.get_sprite
    _tu3.get_sprite = lambda p: ["\033[38;5;178m" + "▀" * 20 + "\033[0m"] * 8
    try:
        _rf = []
        _ra.play("kabuto", False, "Kabuto", "+5 XP and 1 candy", lambda r, d: _rf.append((r, d)), lambda s: False)
        _rq = []
        _ra.play("kabuto", False, "Kabuto", "+5 XP and 1 candy", lambda r, d: _rq.append((r, d)), lambda s: False,
                 animate=False)
        _rs = []
        _ra.play("kabuto", False, "Kabuto", "+5 XP and 1 candy", lambda r, d: _rs.append(r), lambda s: True)
    finally:
        _tu3.get_sprite = _keep_sprite
    _plain = lambda rows: " ".join(_bui_l.ANSI.sub("", r) for r in rows)
    check("release: the Pokemon walks off the screen, every frame the same size, ending on 'Bye, Kabuto!' and the reward",
          len(_rf) > 20 and len({len(r) for r, _ in _rf}) == 1 and _rf[-1][1] is True
          and "Bye, Kabuto!" in _plain(_rf[-1][0]) and "+5 XP and 1 candy" in _plain(_rf[-1][0])
          and "▀" not in _plain(_rf[-1][0]) and any("Go on, Kabuto... you're free!" in _plain(r) for r, _ in _rf)
          and all(len(_bui_l.ANSI.sub("", l)) <= 46 for r, _ in _rf for l in r))
    check("release: animations off or a key press show just the end",
          len(_rq) == 1 and _rq[0][0] == _rf[-1][0] and len(_rs) == 2)

    # Finding a battle: no daily limit is shown (only trades have one); trading still shows trades left
    import trade_ui as _tui4
    _heads = {}
    for _mode in ("battle", "trade"):
        _tp = _tui4.TradePage(_mode)
        _tp.trainer = {"name": "Ash", "level": 3}
        _tp.journal_info = lambda: (5, [])
        _scr = _tui4.Screen(_tp)
        _tp.header(_scr)
        _heads[_mode] = " ".join(_bui_l.ANSI.sub("", l) for l in _scr.lines)
    check("battle page: shows your record, no daily limit; the trade page still shows trades left",
          "Record vs trainers" in _heads["battle"] and "left today" not in _heads["battle"]
          and "Trades left today: 5/5" in _heads["trade"])

    # Catches made before you chose your trainer name are still yours, never "by None"
    _cl6 = __import__("collection")
    _keep_you = _cl6._your_name
    try:
        _cl6._your_name = lambda: "Ash"
        _mine, _theirs = {"name": "pidgey", "original_trainer": "None", "history": []}, \
            {"name": "pidgey", "original_trainer": None, "history": [{"from": "Misty"}]}
        _cl6._fill(_mine, "p1", "Ash"); _cl6._fill(_theirs, "p2", "Ash")
    finally:
        _cl6._your_name = _keep_you
    check("a Pokemon caught before you chose your name is yours ('by Ash', not 'by None'); a traded one isn't changed",
          _mine["original_trainer"] == "Ash" and _theirs["original_trainer"] is None
          and _cl6.clean_details({"name": "pidgey", "shiny": False, "original_trainer": "None"}, "pidgey", False)
          ["original_trainer"] is None)

    # A Pokemon traded from a poketerm before 1.1 arrives with no gender: it gets its own
    _cl5 = __import__("collection")
    _r1, _r2 = {"name": "bellsprout", "gender": None}, {"name": "magnemite", "gender": None}
    _cl5._fill(_r1, "abc123"); _cl5._fill(_r2, "abc123")
    _again = {"name": "bellsprout", "gender": None}; _cl5._fill(_again, "abc123")
    check("a Pokemon from an older poketerm gets a gender (the same every time); a genderless species stays genderless",
          _r1["gender"] in ("male", "female") and _again["gender"] == _r1["gender"] and _r2["gender"] is None)

    # Hidden Power: its type from the IVs' lowest bits (the games' formula), power 60
    check("Hidden Power: its type comes from the IVs (31s Dark, 0s Fighting, the usual Fire and Ice spreads)",
          bt.hidden_power_type({k: 31 for k in bt.STAT_NAMES}) == "dark"
          and bt.hidden_power_type({k: 0 for k in bt.STAT_NAMES}) == "fighting"
          and bt.hidden_power_type({"hp": 31, "attack": 30, "defense": 31, "special-attack": 30,
                                    "special-defense": 31, "speed": 30}) == "fire"
          and bt.hidden_power_type({"hp": 31, "attack": 30, "defense": 30, "special-attack": 31,
                                    "special-defense": 31, "speed": 31}) == "ice"
          and bt.moves_data()["hidden-power"]["power"] == 60)
    _fire_ivs = {"hp": 31, "attack": 30, "defense": 31, "special-attack": 30, "special-defense": 31, "speed": 30}
    _hp_fire = dmg(rmon("pikachu", 50, ["hidden-power"], ivs=_fire_ivs), rmon("bulbasaur", 50, ["splash"]), "hidden-power")
    _hp_ghost = dmg(rmon("pikachu", 50, ["hidden-power"], ivs=dict(_fire_ivs, hp=30, defense=30, **{"special-defense": 30, "special-attack": 31, "attack": 31, "speed": 31})),
                   rmon("bulbasaur", 50, ["splash"]), "hidden-power")
    _g = duel([rmon("pikachu", 50, ["hidden-power"], ivs=_fire_ivs)], [rmon("bulbasaur", 50, ["splash"])])
    check("Hidden Power: the battle uses that type (Hidden Power Fire is super effective on Bulbasaur)",
          _g._move_type(_g.sides[0].current, "hidden-power", bt.moves_data()["hidden-power"]) == "fire"
          and bt.move_for(_g.sides[0].current, "hidden-power")["type"] == "fire" and _hp_fire > _hp_ghost * 1.5)

    # Weather
    wet = dmg(rmon("squirtle", 50, ["surf"]), rmon("snorlax", 50, ["splash"]), "surf", weather="rain")
    dry = dmg(rmon("squirtle", 50, ["surf"]), rmon("snorlax", 50, ["splash"]), "surf")
    sunny_fire = dmg(rmon("charmander", 50, ["flamethrower"]), rmon("snorlax", 50, ["splash"]), "flamethrower", weather="sun")
    fire = dmg(rmon("charmander", 50, ["flamethrower"]), rmon("snorlax", 50, ["splash"]), "flamethrower")
    rain_fire = dmg(rmon("charmander", 50, ["flamethrower"]), rmon("snorlax", 50, ["splash"]), "flamethrower", weather="rain")
    check("weather: rain powers up Water moves (x1.5) and weakens Fire moves; harsh sunlight the reverse",
          abs(wet / dry - 1.5) < 0.05 and abs(sunny_fire / fire - 1.5) < 0.05 and abs(rain_fire / fire - 0.5) < 0.05)
    g = duel([rmon("pikachu", 50, ["sandstorm", "splash"])], [rmon("geodude", 50, ["splash"])])
    turns(g, (M0, M0))
    pk, geo = g.sides[0].current, g.sides[1].current
    check("weather: a sandstorm hurts all but Rock, Ground and Steel types by 1/16 each turn",
          pk.max_hp - pk.hp == pk.max_hp // 16 and geo.hp == geo.max_hp)
    turns(g, *[(M1, M0)] * 4)
    check("weather: it lasts five turns", g.weather is None and "The sandstorm subsided." in g.log)
    g = duel([rmon("politoed", 50, ["splash"], ability="drizzle")], [rmon("charmander", 50, ["splash"])])
    check("abilities: Drizzle makes it rain as it comes out", g.weather == "rain")
    g = duel([rmon("kingdra", 50, ["splash"], ability="swift-swim")], [rmon("jolteon", 50, ["splash"])])
    slow = g._speed(g.sides[0].current) < g._speed(g.sides[1].current)
    g.weather, g.weather_turns = "rain", 5
    check("abilities: Swift Swim doubles Speed in the rain", slow and g._speed(g.sides[0].current) > g._speed(g.sides[1].current))
    check("weather: Thunder never misses in the rain; Solar Beam needs no charge in harsh sunlight",
          g._hits(g.sides[0].current, g.sides[1].current, "thunder", bt.moves_data()["thunder"]))
    g = duel([rmon("venusaur", 50, ["solar-beam"])], [rmon("snorlax", 50, ["splash"])])
    g.weather, g.weather_turns = "sun", 5
    turns(g, (M0, M0))
    check("weather: Solar Beam fires at once in harsh sunlight", "Venusaur used Solar Beam!" in " ".join(g.log)
          and g.sides[0].current.charging is None)

    # Abilities
    g = duel([rmon("gengar", 50, ["splash"], ability="levitate")], [rmon("dugtrio", 50, ["earthquake"])])
    turns(g, (M0, M0))
    check("abilities: Levitate - Ground moves miss", g.sides[0].current.hp == g.sides[0].current.max_hp
          and any("Levitate" in l for l in g.log))
    g = duel([rmon("gengar", 50, ["splash"], ability="levitate")], [rmon("excadrill", 50, ["earthquake"], ability="mold-breaker")])
    turns(g, (M0, M0))
    check("abilities: Mold Breaker's Earthquake hits a Levitate Pokemon", g.sides[0].current.hp < g.sides[0].current.max_hp)
    g = duel([rmon("vaporeon", 50, ["splash"], ability="water-absorb")], [rmon("squirtle", 50, ["water-gun"])])
    g.sides[0].current.hp = 50
    turns(g, (M0, M0))
    check("abilities: Water Absorb - Water moves heal it by 1/4 instead", g.sides[0].current.hp == 50 + g.sides[0].current.max_hp // 4)
    g = duel([rmon("gyarados", 50, ["splash"], ability="intimidate")], [rmon("machamp", 50, ["splash"])])
    check("abilities: Intimidate lowers the other Pokemon's Attack as it comes out", g.sides[1].current.stages["attack"] == -1)
    g = duel([rmon("geodude", 30, ["splash"], ability="sturdy")], [rmon("blastoise", 90, ["hydro-pump"])])
    turns(g, (M0, M0))
    check("abilities: Sturdy - at full HP it survives any hit with 1 HP", g.sides[0].current.hp == 1)
    g = duel([rmon("shedinja", 50, ["splash"], ability="wonder-guard")], [rmon("snorlax", 50, ["body-slam", "shadow-ball"])])
    turns(g, (M0, M0))
    blocked = g.sides[0].current.hp == 1
    turns(g, (M0, M1))
    check("abilities: Wonder Guard - only super-effective moves hit it", blocked and g.sides[0].current.fainted)
    huge = dmg(rmon("azumarill", 50, ["tackle"], ability="huge-power"), rmon("snorlax", 50, ["splash"]), "tackle")
    plain = dmg(rmon("azumarill", 50, ["tackle"]), rmon("snorlax", 50, ["splash"]), "tackle")
    check("abilities: Huge Power doubles Attack", huge / plain > 1.8)
    g = duel([rmon("ninjask", 50, ["splash"], ability="speed-boost")], [rmon("snorlax", 50, ["splash"])])
    turns(g, (M0, M0), (M0, M0))
    check("abilities: Speed Boost raises its Speed at the end of every turn", g.sides[0].current.stages["speed"] == 2)
    g = duel([rmon("pikachu", 100, ["splash"], ability="static")], [rmon("snorlax", 30, ["tackle"])], seed=4)
    for _ in range(15):
        turns(g, (M0, M0))
    check("abilities: Static may paralyse a Pokemon that touches it", g.sides[1].current.status == "paralysis")
    g = duel([rmon("pikachu", 100, ["splash"], ability="static")], [rmon("snorlax", 30, ["hyper-voice"])], seed=4)
    for _ in range(15):
        turns(g, (M0, M0))
    check("abilities: ...but not with a move that doesn't touch it", g.sides[1].current.status is None)
    guts = dmg(rmon("machamp", 50, ["facade"], ability="guts", status="burn"), rmon("snorlax", 50, ["splash"]), "facade")
    unguts = dmg(rmon("machamp", 50, ["facade"], ability="guts"), rmon("snorlax", 50, ["splash"]), "facade")
    check("abilities: Guts - 1.5x Attack with a status condition (and a burn doesn't halve it)", guts / unguts > 2.8)

    # Screens, hazards and the other side effects
    phys = dmg(rmon("machamp", 50, ["cross-chop"]), rmon("snorlax", 50, ["splash"]), "cross-chop")
    walled = dmg(rmon("machamp", 50, ["cross-chop"]), rmon("snorlax", 50, ["splash"]), "cross-chop", reflect=5)
    check("Reflect halves physical damage for five turns", abs(walled / phys - 0.5) < 0.05)
    g = duel([rmon("pikachu", 50, ["stealth-rock", "splash"])], [rmon("snorlax", 50, ["splash"]), rmon("charizard", 50, ["splash"])])
    turns(g, (M0, M0), (M1, ("switch", 1)))
    cz = g.sides[1].current
    check("Stealth Rock: Pokemon coming in lose HP by type (Charizard 1/2)", cz.max_hp - cz.hp == cz.max_hp // 2)
    g = duel([rmon("pikachu", 50, ["spikes", "splash"])], [rmon("snorlax", 50, ["splash"]), rmon("pidgeot", 50, ["splash"])])
    turns(g, (M0, M0), (M0, M0), (M1, ("switch", 1)))
    check("Spikes: two layers 1/6; Flying types are above them",
          g.side_fx[1]["spikes"] == 2 and g.sides[1].current.hp == g.sides[1].current.max_hp)
    g = duel([rmon("pikachu", 50, ["taunt"])], [rmon("snorlax", 50, ["rest", "tackle"])])
    turns(g, (M0, M1))
    check("Taunt: only damaging moves can be chosen", g.valid_choices(1)[:1] == [("move", 1)] and ("move", 0) not in g.valid_choices(1))
    g = duel([rmon("pikachu", 50, ["trick-room", "tackle"])], [rmon("snorlax", 50, ["tackle"])])
    turns(g, (M0, M0), (M1, M0))
    last_turn = g.log[g.log.index("Ash's Pikachu twisted the dimensions!") + 1:]
    first = next(l for l in last_turn if " used " in l)
    check("Trick Room: the slower Pokemon moves first for five turns", first.startswith("Gary's Snorlax used"))
    g = duel([rmon("pikachu", 50, ["swords-dance", "baton-pass"]), rmon("machamp", 50, ["tackle"])],
             [rmon("snorlax", 50, ["splash"])])
    turns(g, (M0, M0), (M1, M0))
    mid = g.needs_switch(0)
    g.replace_fainted({0: 1})
    check("Baton Pass: switches out straight away, passing its stat changes",
          mid and g.sides[0].current.name == "machamp" and g.sides[0].current.stages["attack"] == 2)
    g = duel([rmon("ninjask", 50, ["u-turn"]), rmon("snorlax", 50, ["splash"])],
             [rmon("machamp", 50, ["cross-chop"])])
    turns(g, (M0, M0))
    paused = g.needs_switch(0) and not any("Machamp used" in l for l in g.log)
    g.replace_fainted({0: 1})
    check("U-turn: the user switches out before the slower foe moves; the newcomer takes the hit",
          paused and any("Machamp used Cross Chop" in l for l in g.log)
          and g.sides[0].team[1].hp < g.sides[0].team[1].max_hp and g.sides[0].team[0].hp == g.sides[0].team[0].max_hp)
    g = duel([rmon("snorlax", 50, ["splash"]), rmon("pikachu", 50, ["splash"])], [rmon("pidgeot", 50, ["whirlwind"])])
    turns(g, (M0, M0))
    check("Whirlwind: drags out another Pokemon", g.sides[0].current.name == "pikachu")
    g = duel([rmon("pikachu", 50, ["substitute", "splash"])], [rmon("gengar", 50, ["hypnosis"])], seed=3)
    turns(g, (M0, M0), (M1, M0))
    check("Substitute: costs 1/4 HP and blocks status moves", g.sides[0].current.status is None
          and g.sides[0].current.hp == g.sides[0].current.max_hp - g.sides[0].current.max_hp // 4)

    # Moves whose power varies
    heavy = dmg(rmon("machamp", 50, ["low-kick"]), rmon("snorlax", 50, ["splash"]), "low-kick")
    light = dmg(rmon("machamp", 50, ["low-kick"]), rmon("pikachu", 50, ["splash"]), "low-kick")
    check("Low Kick: stronger against heavier Pokemon (Snorlax 120 power, Pikachu 20)",
          bt.moves_data()["low-kick"]["power"] in (None, 0) or heavy > light)
    g = duel([rmon("typhlosion", 50, ["eruption"])], [rmon("snorlax", 50, ["splash"])])
    u, t = g.sides[0].current, g.sides[1].current
    full = g._power(u, t, "eruption", bt.moves_data()["eruption"], 0)
    u.hp = u.max_hp // 2
    check("Eruption: weaker as the user loses HP", full == 150 and g._power(u, t, "eruption", bt.moves_data()["eruption"], 0) in (74, 75))
    g = duel([rmon("snorlax", 50, ["flail"])], [rmon("snorlax", 50, ["splash"])])
    u, t = g.sides[0].current, g.sides[1].current
    weak = g._power(u, t, "flail", bt.moves_data()["flail"], 0)
    u.hp = 1
    check("Flail: 20 power at full HP, 200 when the user is nearly out", weak == 20
          and g._power(u, t, "flail", bt.moves_data()["flail"], 0) == 200)
    burnt = dmg(rmon("snorlax", 50, ["facade"], status="burn"), rmon("snorlax", 50, ["splash"]), "facade")
    calm = dmg(rmon("snorlax", 50, ["facade"]), rmon("snorlax", 50, ["splash"]), "facade")
    check("Facade: double power with a status condition, and a burn doesn't weaken it", burnt / calm > 1.9)
    hexed = dmg(rmon("gengar", 50, ["hex"]), rmon("machamp", 50, ["splash"], status="paralysis"), "hex")
    unhexed = dmg(rmon("gengar", 50, ["hex"]), rmon("machamp", 50, ["splash"]), "hex")
    check("Hex: double power against a Pokemon with a status condition", hexed / unhexed > 1.9)
    g = duel([rmon("weavile", 50, ["knock-off"])], [rmon("snorlax", 50, ["splash"], held="leftovers")])
    turns(g, (M0, M0))
    check("Knock Off: knocks the held item away for the rest of the battle", g.sides[1].current.item is None)

    # Lock-in moves
    g = duel([rmon("dragonite", 50, ["outrage", "splash"])], [rmon("snorlax", 100, ["splash"])], seed=2)
    turns(g, (M0, M0))
    locked = g.forced(0) == ("move", 0)
    for _ in range(3):
        if g.forced(0):
            turns(g, (g.forced(0), M0))
    check("Outrage: 2-3 turns in a row, then the user is confused", locked and g.sides[0].current.confused > 0)

    # Held items
    g = duel([rmon("snorlax", 50, ["splash"], held="leftovers")], [rmon("pikachu", 50, ["splash"])])
    g.sides[0].current.hp = 100
    turns(g, (M0, M0))
    check("Leftovers: restores 1/16 of max HP each turn", g.sides[0].current.hp == 100 + g.sides[0].current.max_hp // 16)
    g = duel([rmon("snorlax", 50, ["splash"], held="sitrus-berry")], [rmon("rattata", 20, ["tackle"])], seed=5)
    sn = g.sides[0].current
    sn.hp = sn.max_hp // 2 + 2
    turns(g, (M0, M0))
    check("Sitrus Berry: eaten at half HP (restores 1/4), then it's gone", sn.item is None and sn.item_used
          and sn.hp > sn.max_hp // 2 and any("Sitrus Berry" in l for l in g.log))
    g = duel([rmon("snorlax", 50, ["splash"], held="lum-berry")], [rmon("gengar", 50, ["will-o-wisp"])], seed=1)
    turns(g, (M0, M0), (M0, M0), (M0, M0))
    check("Lum Berry: cures a status condition once", any("Lum Berry" in l for l in g.log) and g.sides[0].current.item is None)

    # Small details
    counts = {2: 0, 3: 0, 4: 0, 5: 0}
    g = duel([rmon("cloyster", 50, ["icicle-spear"])], [rmon("snorlax", 50, ["splash"])])
    for _ in range(4000):
        counts[g._hit_count(g.sides[0].current, bt.moves_data()["icicle-spear"], "icicle-spear")] += 1
    check("multi-hit moves: 2 or 3 hits 35% each, 4 or 5 hits 15% each (as in the games)",
          all(abs(counts[n] / 4000 - p) < 0.03 for n, p in ((2, .35), (3, .35), (4, .15), (5, .15))))
    g = duel([rmon("cloyster", 50, ["icicle-spear"], ability="skill-link")], [rmon("snorlax", 50, ["splash"])])
    check("Skill Link: always the most hits", g._hit_count(g.sides[0].current, bt.moves_data()["icicle-spear"], "icicle-spear") == 5)
    g = duel([rmon("snorlax", 50, ["tackle"])], [rmon("gengar", 50, ["splash"])])
    g.sides[0].current.pp = [0]
    turns(g, (("move", -1), M0))
    sn = g.sides[0].current
    check("Struggle: the user loses 1/4 of its max HP", sn.max_hp - sn.hp == sn.max_hp // 4)
    g = duel([rmon("venusaur", 50, ["splash"])], [rmon("parasect", 50, ["spore"])])
    turns(g, (M0, M0))
    check("powder moves: Grass types aren't affected (Spore on Venusaur)", g.sides[0].current.status is None)
    g = duel([rmon("lapras", 50, ["splash"], status="freeze")], [rmon("charmander", 50, ["ember"])])
    g.sides[0].current.status = "freeze"
    turns(g, (M0, M0))
    check("a Fire move thaws out a frozen Pokemon", g.sides[0].current.status is None and any("thawed out" in l for l in g.log))

    # Experience: the Exp. Share, EVs, friendship
    g = duel([rmon("pikachu", 30, ["thunderbolt"], pid="a"), rmon("eevee", 30, ["tackle"], pid="b")],
             [rmon("magikarp", 5, ["splash"])], gains=(0,))
    turns(g, (M0, M0))
    fought, rest = g.sides[0].team
    check("Exp. Share: Pokemon that didn't battle get half the experience", rest.gained and abs(rest.gained - fought.gained // 2) <= 1)
    check("EVs: beating a Pokemon gives its EVs (Magikarp: 1 Speed) to the whole team",
          fought.evs_gained == {"speed": 1} and rest.evs_gained == {"speed": 1})
    g = duel([rmon("magikarp", 5, ["splash"], friendship=100)], [rmon("mewtwo", 30, ["psychic"])])
    turns(g, (M0, M0))
    g2 = duel([rmon("magikarp", 5, ["splash"], friendship=100)], [rmon("mewtwo", 80, ["psychic"])])
    turns(g2, (M0, M0))
    check("friendship: fainting lowers it by 1 (by 5 against a Pokemon 30+ levels higher)",
          g.sides[0].current.friendship == 99 and g2.sides[0].current.friendship == 95)

    # Network battles: IVs travel, and only the same rules can battle
    wire = [{"name": "pikachu", "shiny": False, "exp": 0, "ivs": {k: 31 for k in bt.STAT_NAMES}}] * 3
    try:
        proto._team([dict(wire[0], ivs={k: 32 for k in bt.STAT_NAMES})] * 3); bad_ivs = False
    except proto.ProtocolError:
        bad_ivs = True
    _wire_ok = dict(wire[0], ability="static", gender="female", held="leftovers", evs={"speed": 252}, friendship=200)
    _got = proto._team([_wire_ok] * 3)[0]
    _refused = []
    for _bad_extra in ({"ability": "wonder-guard"}, {"held": "fire-stone"}, {"evs": {"speed": 300}},
                       {"evs": {"attack": 252, "speed": 252, "hp": 252}}, {"friendship": 256}, {"gender": "both"}):
        try:
            proto._team([dict(wire[0], **_bad_extra)] * 3)
            _refused.append(False)
        except proto.ProtocolError:
            _refused.append(True)
    check("network battles: abilities, held items, EVs and friendship travel with the team, each checked "
          "(only an ability its species has, an item it can hold, EVs within the games' limits)",
          _got["ability"] == "static" and _got["held"] == "leftovers" and _got["evs"] == {"speed": 252}
          and _got["friendship"] == 200 and all(_refused))
    import battle_net as _bn
    try:
        _bn.BattleSession._same_rules({"engine": bt.ENGINE_VERSION + 1}); other_rules = False
    except proto.ProtocolError:
        other_rules = True
    try:
        proto._team([dict(wire[0], obey=0)] * 3); bad_obey = False
    except proto.ProtocolError:
        bad_obey = True
    check("network battles: IVs and obedience travel with the team (checked), and different battle rules are refused",
          proto._team(wire)[0]["ivs"] == {k: 31 for k in bt.STAT_NAMES} and proto._team([dict(wire[0], obey=30)] * 3)[0]["obey"] == 30
          and bad_ivs and bad_obey and other_rules)

    # Rarer legendaries: the list the poketerm script reads
    tiers = dict(l.split() for l in _P(REPO, "files", "gen_files", "rarity.txt").read_text().splitlines())
    check("rarity: legendaries, mythicals and evolved forms (2nd/3rd) from PokeAPI, every generation; first forms aren't listed",
          tiers.get("mewtwo") == "legendary" and tiers.get("mew") == "mythical" and "rattata" not in tiers
          and tiers.get("raticate") == "stage2" and tiers.get("dragonite") == "stage3"
          and tiers.get("garchomp") == "stage3" and tiers.get("corviknight") == "stage3"     # Gen 4 and 8 too
          and set(tiers) <= ours and set(tiers.values()) == {"legendary", "mythical", "stage2", "stage3"})

    # Looks: level-up stats, type badges, the Hall of Fame
    import battle_ui as _bui, type_badges as _tb, hall_of_fame as _hof
    pika = bt.Fighter({"name": "pikachu", "nature": "Hardy", "exp": bt.exp_for_level(15, bt.growth_rate("pikachu"))})
    said = []
    pika.gain_exp(bt.exp_for_level(17, pika.rate) - pika.exp, said.append)
    check("level up: each new level keeps its stats before and after, for the games' level-up box",
          [u["level"] for u in pika.level_ups] == [16, 17] and "Pikachu grew to Lv. 16!" in said
          and all(u["after"]["hp"] > u["before"]["hp"] for u in pika.level_ups))
    up = pika.level_ups[0]
    box = [ANSI_STRIP.sub("", l) for l in _bui.level_up_box(up)]
    totals = [ANSI_STRIP.sub("", l) for l in _bui.level_up_box(up, totals=True)]
    check("level up: the box shows each stat's gain (MAX. HP +n...), then the new totals",
          f"MAX. HP  +{up['after']['hp'] - up['before']['hp']}" in " ".join(box)
          and f"SPEED    {up['after']['speed']:>4}" in " ".join(totals) and len(box) == len(totals) == 4)
    check("type badges: the type's name on its colour from the games (Fire orange, Water blue)",
          ANSI_STRIP.sub("", _tb.badge("fire")) == " FIRE " and "48;5;208" in _tb.badge("fire")
          and "48;5;69" in _tb.badge("water") and ANSI_STRIP.sub("", _tb.badge("electric", 3)) == " ELE "
          and _tb.width("electric", 3) == 5 and all(t in _tb.COLOURS for t in bt.CHART))
    _hof.FILE = store.APP_DIR / "hall_of_fame.json"
    real_play, played = _hof.play, []
    _hof.play = lambda entry, number: played.append(number)
    try:
        _hof.induct([pika], "Ash")
    finally:
        _hof.play = real_play
    got = _hof.entries()
    check("Hall of Fame: beating the Champion saves the team (name, level, trainer) and plays the ceremony",
          played == [1] and got[-1]["trainer"] == "Ash"
          and got[-1]["team"] == [{"name": "pikachu", "nickname": None, "level": 17, "shiny": False}])

    # Trading achievement rules
    import achievements as ach
    def t(gave, got, peer="a" * 64, day="2026-11-25", gs=False, rs=False):
        return {"gave": {"name": gave, "shiny": gs}, "got": {"name": got, "shiny": rs}, "peer": peer, "date": day}
    check("no trades: no trading achievements", ach.trade_achievements([]) == set())
    one = ach.trade_achievements([t("pikachu", "eevee")])
    check("first trade unlocks 'Nice doing business with you' (and nothing hidden)",
          one == {"Nice doing business with you"})
    four = [t("pikachu", "eevee", day=f"2026-11-{d:02d}") for d in range(1, 5)]
    check("4 trades isn't 5", "Regular at the Trade Centre" not in ach.trade_achievements(four))
    five_days = four + [t("pikachu", "eevee", day="2026-11-05")]
    got5 = ach.trade_achievements(five_days)
    check("5 trades unlocks 'Regular at the Trade Centre'", "Regular at the Trade Centre" in got5)
    check("5 trades on different days isn't 'Busy day'", "Busy day at the Trade Centre" not in got5)
    check("5 trades in one day unlocks 'Busy day at the Trade Centre'",
          "Busy day at the Trade Centre" in ach.trade_achievements([t("pikachu", "eevee")] * 5))
    check("25 and 100 trades unlock 'Swap Shop' and 'Trade Tycoon'",
          {"Swap Shop", "Trade Tycoon"} <= ach.trade_achievements([t("a", "b", day=str(i)) for i in range(100)])
          and "Trade Tycoon" not in ach.trade_achievements([t("a", "b", day=str(i)) for i in range(99)]))
    check("3 different trainers unlocks 'Making friends' (the same one 3 times doesn't)",
          "Making friends" in ach.trade_achievements([t("a", "b", peer=c * 64) for c in "abc"])
          and "Making friends" not in ach.trade_achievements([t("a", "b")] * 3))
    check("receiving a shiny unlocks 'Special Delivery'", "Special Delivery" in ach.trade_achievements([t("a", "b", rs=True)]))
    check("giving a shiny unlocks 'That's very generous!'",
          "That's very generous!" in ach.trade_achievements([t("a", "b", gs=True)]))
    check("receiving a Legendary unlocks 'A Legend Arrives'",
          "A Legend Arrives" in ach.trade_achievements([t("pikachu", "mewtwo")])
          and "A Legend Arrives" not in ach.trade_achievements([t("mewtwo", "pikachu")]))
    check("getting back a Pokemon you traded away unlocks 'Boomerang'",
          "Boomerang" in ach.trade_achievements([t("staryu", "pikachu"), t("squirtle", "staryu")])
          and "Boomerang" not in ach.trade_achievements([t("pikachu", "staryu"), t("staryu", "squirtle")]))
    check("there are exactly 10 trading achievements", len(ach.TRADE_ACHIEVEMENTS) == 10)

    # Keys arriving in one burst (a held-down arrow, or arrow then Enter typed
    # fast) must each be read on their own, in the Pokedex as in trading.
    try:
        got = _key_burst()
    except OSError:
        got = ""
    if got.startswith("UNSUPPORTED"):
        print("SKIP key bursts: this environment has no terminal support (e.g. CPU emulation)")
    else:
        check("a burst of arrow keys and Enter is read key by key (no lost or garbled keys)",
              got == json.dumps(["\x1b[B", "\x1b[B", "\x1b[B", "\r", "\x1b[A", "q"]))
    shutil.rmtree(home, ignore_errors=True)
    return failures


def _key_burst():
    """Send keys in one burst to readchar in a pseudo-terminal; return what it read (JSON)."""
    import pty, select
    pid, fd = pty.fork()
    if pid == 0:
        import readchar
        keys = []
        if not hasattr(readchar, "cbreak"):     # older readchar: read in the same burst
            sys.stdout.write("READY\n"); sys.stdout.flush()
            while len(keys) < 6:
                keys.append(readchar.readkey())
            sys.stdout.write("KEYS " + json.dumps(keys) + "\n"); sys.stdout.flush()
            os._exit(0)
        try:
            with readchar.cbreak():
                sys.stdout.write("READY\n"); sys.stdout.flush()
                while len(keys) < 6:
                    keys.append(readchar.readkey())
        except (OSError, __import__("termios").error) as e:   # e.g. CPU emulation without terminal support
            sys.stdout.write(f"READY\nKEYS UNSUPPORTED {e}\n"); sys.stdout.flush()
            os._exit(0)
        sys.stdout.write("KEYS " + json.dumps(keys) + "\n"); sys.stdout.flush()
        os._exit(0)
    buf, end = b"", time.time() + 10
    while b"READY" not in buf and time.time() < end:
        if select.select([fd], [], [], 0.1)[0]:
            buf += os.read(fd, 100)
    os.write(fd, b"\x1b[B\x1b[B\x1b[B\r\x1bOAq")
    while b"KEYS" not in buf.split(b"READY")[-1] or not buf.endswith(b"\n"):
        if time.time() > end or not select.select([fd], [], [], 0.2)[0]:
            if time.time() > end:
                break
            continue
        try:
            buf += os.read(fd, 1000)
        except OSError:
            break
    try:
        os.kill(pid, 9)         # already exited if it worked; stuck if keys were garbled
    except OSError:
        pass
    os.waitpid(pid, 0)
    return buf.decode(errors="replace").split("KEYS ")[-1].strip() if b"KEYS" in buf else ""


if __name__ == "__main__":
    if sys.argv[1:2] == ["party"]:
        party(sys.argv[2:])
    elif sys.argv[1:2] == ["unit"]:
        sys.exit(1 if unit_tests() else 0)
    else:
        sys.exit(1 if Runner(sys.argv[1]).run_all() else 0)
