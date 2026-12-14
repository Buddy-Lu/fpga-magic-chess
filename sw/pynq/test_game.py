"""Self-check for the game logic without hardware (SimHW stands in for the board).

    ENGINE_LIB=path/to/engine.dll python test_game.py
"""
import os
import random

import engine
import game
from chess_hw import SimHW, led_index

KIWI = "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq -"
hw = SimHW()

# 1. PS root + PL subtrees gives the same score as one full search, mate scores included.
#    Exact only without the TT, null move and LMR (those make the score depend on search order).
POSITIONS = [("start", engine.START_FEN, (1, 2, 3, 4)), ("kiwipete", KIWI, (1, 2, 3)),
             ("mate in 1", "6k1/5ppp/8/8/8/8/8/R3K3 w Q -", (2, 3)),
             ("mate in 2", "7k/8/8/8/8/8/R7/1R4K1 w - -", (3, 4)),
             ("being mated", "6k1/8/8/8/8/r7/1r6/7K w - -", (2, 3, 4))]
full = engine.Cfg.from_buffer_copy(engine.cfg)
engine.cfg.tt = engine.cfg.nmp = engine.cfg.lmr = 0
for name, f, depths in POSITIONS:
    p = engine.fen(f)
    for d in depths:
        want, _, _ = engine.search(p, d)
        got, best, _, _, _ = game.root_search(hw, p, d, engine.legal_moves(p))
        assert got == want, (name, d, got, want)
        assert best in engine.legal_moves(p)
print("PASS root_search == full search")

# With every feature on (as in the PL): legal best move, mates still found.
engine.cfg.tt, engine.cfg.nmp, engine.cfg.lmr = full.tt, full.nmp, full.lmr
engine.tt_clear()
for name, f, depths in POSITIONS:
    p = engine.fen(f)
    for d in depths:
        got, best, _, _, _ = game.root_search(hw, p, d, engine.legal_moves(p))
        assert best in engine.legal_moves(p), (name, d)
        if name.startswith("mate"):
            assert got == engine.MATE - (1 if name == "mate in 1" else 3), (name, d, got)
        if name == "being mated" and d >= 3:
            assert got < -engine.MATE + 100, (name, d, got)
info = game.think(hw, engine.fen(KIWI), budget_s=0.5)
assert info["best"] in engine.legal_moves(engine.fen(KIWI)) and info["depth"] >= 3, info
print("PASS full-feature root search, think() depth", info["depth"])

# A root move back to a position already seen in the game scores 0 and is not searched.
# Ahead (white a queen up): the repeating move is avoided. Behind (black): it is taken.
for f, ahead in (("4k3/8/8/8/8/8/8/Q3K3 w - -", True), ("4k3/8/8/8/8/8/8/Q3K3 b - -", False)):
    p = engine.fen(f)
    rep = next(m for m in engine.legal_moves(p) if engine.uci(m) in ("a1a2", "e8d8"))
    seen = {engine.hash_of(engine.make(p, rep)): 1}
    for exact in (False, True):
        got, best, _, _, scores = game.root_search(hw, p, 3, engine.legal_moves(p), exact=exact, reps=seen)
        assert scores[rep] == 0, (f, exact, scores[rep])
        assert (best != rep and got > 0) if ahead else (best == rep and got == 0), (f, exact, engine.uci(best), got)
    info = game.think(hw, p, 3, 30.0, reps=seen)
    assert (info["best"] != rep) if ahead else (info["best"] == rep), (f, engine.uci(info["best"]))
print("PASS repetition at the root")

# 2. Moves are recognised from occupancy; captures also need the lifted (captured) square.
def detect(f, uci, lift_target=True):
    p = engine.fen(f)
    m = next(m for m in engine.legal_moves(p) if engine.uci(m) == uci)
    touched = 1 << (m & 63) | (1 << (m >> 6 & 63) if lift_target else 0)
    got = game.pick(game.candidates(p)[engine.make(p, m).occ()], touched & p.occ(), p.occ())
    return got and engine.uci(got)

assert detect(engine.START_FEN, "e2e4") == "e2e4"
assert detect(KIWI, "e1g1") == "e1g1"                                      # castling moves two pieces
assert detect(KIWI, "e5f7") == "e5f7"                                      # knight can capture on d7, f7 or g6
assert detect(KIWI, "e5f7", lift_target=False) is None                     # ...so without the lift it is ambiguous
assert detect("4k3/8/8/3pP3/8/8/8/4K3 w - d6", "e5d6") == "e5d6"           # en passant
assert detect("4k3/P7/8/8/8/8/8/4K3 w - -", "a7a8n") == "a7a8q"            # promotion defaults to queen
print("PASS move detection")

# 3. LED mapping: serpentine strip covers every index once.
assert sorted(led_index(s) for s in range(64)) == list(range(64))
assert led_index(0) == 0 and led_index(8) == 15 and led_index(15) == 8
import chess_hw

assert chess_hw.LED_MAX == 64
assert chess_hw.cap(0xFF6000) == 0x401800 and chess_hw.cap(0xFF0000) == 0x400000  # orange stays orange
assert chess_hw.cap(0x003000) == 0x003000 and chess_hw.cap(0) == 0                # dim colours unchanged
assert chess_hw.cap(0xFFFFFF) == 0x404040
print("PASS led mapping")

# 3b. Move notation for the screen.
def lan(f, uci):
    p = engine.fen(f)
    return engine.lan(p, next(m for m in engine.legal_moves(p) if engine.uci(m) == uci))

assert lan(engine.START_FEN, "g1f3") == "Ng1-f3" and lan(KIWI, "e1g1") == "O-O" and lan(KIWI, "e1c1") == "O-O-O"
assert lan(KIWI, "e5f7") == "Ne5xf7" and lan("4k3/8/8/3pP3/8/8/8/4K3 w - d6", "e5d6") == "e5xd6"
assert lan("4k3/P7/8/8/8/8/8/4K3 w - -", "a7a8q") == "a7-a8=Q+" and lan("6k1/5ppp/8/8/8/8/8/R3K3 w Q -", "a1a8") == "Ra1-a8#"
print("PASS move notation")

# 4. Whole games: a robot plays random legal moves on the simulated board.
game.SETTLE_S = 0
game.FX_STEP_S, game.ANALYSE_DEPTH, game.ANALYSE_S = 0, 2, 0.02  # LED shows and move labels, fast


class Stop(Exception):
    pass


class Robot(game.Game):
    plies, todo = 0, (None, 0)

    def _human_move(self):
        m = super()._human_move()
        assert m & 0xFFF == self.todo[1] & 0xFFF, (engine.uci(m), engine.uci(self.todo[1]))
        return m

    def idle(self):
        st = self.state["status"]
        if st == "set up the pieces":
            self.hw.board = self.pos.occ()
        elif st == "your move":
            if self.todo[0] is not self.pos:  # new turn: lift the mover and whatever it captures
                if self.plies >= 60:
                    raise Stop
                self.plies += 1
                m = random.choice(engine.legal_moves(self.pos))
                self.todo = (self.pos, m)
                self.hw.board = self.pos.occ() & ~(1 << (m & 63)) & ~(1 << (m >> 6 & 63))
            else:                             # then put the mover down
                self.hw.board = engine.make(self.pos, self.todo[1]).occ()
        elif st.startswith("move the engine"):
            m = self.state["last"]
            assert m in engine.legal_moves(self.pos)
            assert self.hw.colours[m & 63] == game.BLUE and self.hw.colours[m >> 6 & 63] == game.GREEN
            self.hw.board = engine.make(self.pos, m).occ()


# The first two games (one per colour) also render every published state as an HDMI frame.
frames = []
try:
    import hdmi

    def show(state):
        frames.append(hdmi.draw(state))
        assert frames[-1].shape == (hdmi.H, hdmi.W, 3) and frames[-1].dtype == "uint8"
except ImportError:  # no PIL on this machine
    show = None

random.seed(1)
results = []
for i in range(6):
    g = Robot(SimHW(), human_white=i % 2 == 0, max_depth=3, budget_s=0.5, compare_sw=i < 2, show=show if i < 2 else None)
    try:
        results.append(g.play())
    except Stop:
        results.append("unfinished")
    assert g.hw.board == g.pos.occ()
print("PASS 6 games:", results)

# 4b. Board log: every reed change against the position, the FPGA's expected squares, the moves.
import io

assert game.diff(engine.fen().occ(), engine.fen().occ()) == ""
assert game.diff(engine.fen().occ() & ~(1 << 12) | 1 << 28, engine.fen().occ()) == "-e2 +e4"
random.seed(2)
buf = io.StringIO()
g = Robot(SimHW(), human_white=True, max_depth=2, budget_s=0.2, compare_sw=False, log=buf)
try:
    g.play()
except Stop:
    pass
text = buf.getvalue()
assert "setup   = position" in text and "move 1: " in text and "FPGA plays " in text, text[:500]
assert any(line.split()[1] == "you" and line.split()[2][0] in "+-" for line in text.splitlines()), text[:500]
assert all(float(line.split()[0]) >= 0 for line in text.splitlines())
print("PASS board log (%d lines)" % len(text.splitlines()))


# 4c. Carrying out the FPGA's move: a board that stays wrong blinks the wrong squares red.
class DeadReed(game.Game):  # the reed under the FPGA's destination square never sees the piece
    seen = set()

    def idle(self):
        if self.state["status"] == "set up the pieces":
            self.hw.board = self.pos.occ()
        elif self.state["status"].startswith("move the engine"):
            m = self.state["last"]
            self.hw.board = engine.make(self.pos, m).occ() & ~(1 << (m >> 6 & 63))
            self.seen.update(sq for sq, c in enumerate(self.hw.colours) if c == game.RED)
            if len(self.seen) and time.monotonic() > self.until:
                raise Stop


import time

game.ILLEGAL_S, buf = 0.05, io.StringIO()
g = DeadReed(SimHW(), white=game.LEVELS[0], black=None, compare_sw=False, log=buf)
g.until = time.monotonic() + 1.5
try:
    g.play()
except Stop:
    pass
game.ILLEGAL_S = 3.0
m = g.state["last"]
assert g.seen == {m >> 6 & 63}, (g.seen, engine.uci(m))
assert "board does not match the FPGA's move" in buf.getvalue() and "wrong squares: -" + engine._sq(m >> 6 & 63) in buf.getvalue()
print("PASS FPGA move: a dead reed blinks red")


# 4d. A piece held in the air long enough to raise the capture question: yellow on the captures,
#     green still on the empty squares it can go to.
class Held(game.Game):
    def idle(self):
        self.hw.board = self.pos.occ() & ~(1 << 36)  # the e5 knight is lifted and held
        if time.monotonic() > self.until:
            raise Stop


game.ILLEGAL_S = 0.05
g = Held(SimHW(), white=None, black=game.LEVELS[0], compare_sw=False)
g.pos, g.until = engine.fen(KIWI), time.monotonic() + 0.5
g._publish(status="your move")
try:
    g._human_move()
except Stop:
    pass
game.ILLEGAL_S = 3.0
col = {engine._sq(sq): c for sq, c in enumerate(g.hw.colours) if c}
assert {s for s, c in col.items() if c == game.ORANGE} == {"d7", "f7", "g6"}, col  # captures
assert {s for s, c in col.items() if c == game.DIM_GREEN} == {"c4", "d3", "g4", "c6"}, col  # empty squares
print("PASS held piece: green hints stay under the capture question")


# 4d2. A move half carried out: the rest of it in the FPGA's colours (blue = lift here, green = put
#      a piece here), at once and never red. Only a board that no legal move can come from blinks red.
class Frozen(game.Game):  # the board stays as given; every colour each square shows is collected
    def idle(self):
        self.hw.board = self.fixed
        for sq, c in enumerate(self.hw.colours):
            if c:
                self.seen.setdefault(engine._sq(sq), set()).add(c)
        if time.monotonic() > self.until:
            raise Stop


def half_move(f, lift, put=(), secs=0.4):
    p = engine.fen(f)
    occ = p.occ()
    for s in lift:
        occ &= ~(1 << game_sq(s))
    for s in put:
        occ |= 1 << game_sq(s)
    g = Frozen(SimHW(), white=None, black=None, two_players=True, compare_sw=False)
    g.pos, g.fixed, g.seen, g.until = p, occ, {}, time.monotonic() + secs
    g._publish(status="your move")
    try:
        g._human_move()
    except Stop:
        pass
    return g.seen


def game_sq(s):
    return "abcdefgh".index(s[0]) + 8 * (int(s[1]) - 1)


game.ILLEGAL_S = 0.05
B, G = game.BLUE, game.GREEN
# Capture with both pieces in the air (Ne5xf7: the f7 pawn and the e5 knight are lifted): put it on f7.
assert half_move(KIWI, ["e5", "f7"]) == {"f7": {G}}, half_move(KIWI, ["e5", "f7"])
# Castling, king first: then the rook, h1 -> f1 (a1 -> d1 on the queen side).
assert half_move(KIWI, ["e1"], ["g1"]) == {"h1": {B}, "f1": {G}}, half_move(KIWI, ["e1"], ["g1"])
assert half_move(KIWI, ["e1"], ["c1"]) == {"a1": {B}, "d1": {G}}, half_move(KIWI, ["e1"], ["c1"])
# En passant, pawn first: then take the d5 pawn off.
EP = "4k3/8/8/3pP3/8/8/8/4K3 w - d6"
assert half_move(EP, ["e5"], ["d6"]) == {"d5": {B}}, half_move(EP, ["e5"], ["d6"])
# Two pieces that no legal move lifts together (a2 and a8): red, as before (red is on every other
# half second, so watch for more than one second).
assert {s for s, cs in half_move(KIWI, ["a2", "a8"], secs=1.2).items() if game.RED in cs} == {"a2", "a8"}
game.ILLEGAL_S = 3.0


class Steps(game.Game):  # the board goes through (occupancy, seconds) steps; colours of the last step
    def idle(self):
        now = time.monotonic()
        if now >= self.t_end:
            if not self.steps:
                raise Stop
            self.fixed, secs = self.steps.pop(0)
            self.t_start, self.t_end, self.seen = now, now + secs, set()
        self.hw.board = self.fixed
        if now - self.t_start > 0.1:  # the LEDs of the step before are still on in its first loop
            self.seen |= {engine._sq(sq) for sq, c in enumerate(self.hw.colours) if c}


def put_back(f, lift, put):  # half a move, held 0.5 s, then every piece back where it was
    p = engine.fen(f)
    occ = p.occ()
    for s in lift:
        occ &= ~(1 << game_sq(s))
    for s in put:
        occ |= 1 << game_sq(s)
    g = Steps(SimHW(), white=None, black=None, two_players=True, compare_sw=False)
    g.pos, g.steps, g.t_end = p, [(occ, 0.5), (p.occ(), 0.6)], 0
    g.hw.board = p.occ()
    g._publish(status="your move")
    try:
        return g._human_move(), g.seen
    except Stop:
        return None, g.seen


# Putting the pieces back is no move, and the LEDs go dark again.
assert put_back(KIWI, ["e5", "f7"], []) == (None, set())
assert put_back(KIWI, ["e1"], ["g1"]) == (None, set())


def played(f, steps):  # steps: (lifted squares, squares put down, seconds); the move taken, or None
    p = engine.fen(f)
    seq = []
    for lift, put, secs in steps:
        occ = p.occ()
        for s in lift:
            occ &= ~(1 << game_sq(s))
        for s in put:
            occ |= 1 << game_sq(s)
        seq.append((occ, secs))
    g = Steps(SimHW(), white=None, black=None, two_players=True, compare_sw=False)
    g.pos, g.steps, g.t_end = p, seq, 0
    g.hw.board = p.occ()
    g._publish(status="your move")
    try:
        return engine.uci(g._human_move())
    except Stop:
        return None


# Once every piece is back where it was, the turn starts over: the f7 pawn seen empty before does not
# make a merely lifted e5 knight a capture on f7 (taken back, a touched pawn, a reed that misread).
HOLD = ([], [], 0.3), (["e5"], [], 0.8)  # back on the start position, then only the knight in the air
assert played(KIWI, [(["e5", "f7"], [], 0.4), *HOLD]) is None
assert played(KIWI, [(["f7"], [], 0.4), *HOLD]) is None
assert played(KIWI, [(["f7"], [], 0.03), *HOLD]) is None
# Still a capture: the pawn lifted and put back while the knight is in the air (as the capture question
# asks), and the plain way, pawn off first and the knight put on f7.
assert played(KIWI, [(["e5"], [], 0.2), (["e5", "f7"], [], 0.2), (["e5"], [], 0.8)]) == "e5f7"
assert played(KIWI, [(["f7"], [], 0.2), (["e5", "f7"], [], 0.2), (["e5"], [], 0.8)]) == "e5f7"
print("PASS half-carried-out moves: blue / green, no red")


# 4e. Two players on the board: both sides are moved by hand, every move is labelled, a mate ends it.
class TwoHands(game.Game):
    script, todo = "f2f3 e7e5 g2g4 d8h4".split(), None

    def idle(self):
        st = self.state["status"]
        if st == "set up the pieces":
            self.hw.board = self.pos.occ()
        elif st == "your move":
            if self.todo is None or self.todo[0] is not self.pos:  # lift the mover, then put it down
                m = next(x for x in engine.legal_moves(self.pos) if engine.uci(x) == self.script[len(self.uci)])
                self.todo = (self.pos, m)
                self.hw.board = self.pos.occ() & ~(1 << (m & 63))
            else:
                self.hw.board = engine.make(self.pos, self.todo[1]).occ()


class FxScreen:  # records the effects asked for
    def __init__(self):
        self.fx = []

    def __call__(self, state):
        pass

    def effect(self, name, state, tick=lambda: None, squares=()):
        self.fx.append(name)


screen2 = FxScreen()
g = TwoHands(SimHW(), two_players=True, show=screen2, compare_sw=False)
assert g.state["humans"] == (True, True) and g.state["players"] == ("White", "Black") and not g.state["flip"]
assert g.play() == "0-1" and g.uci == g.script and len(g.labels) == 4 and g.record["mode"] == "two players"
assert (g.record["white"], g.record["black"], g.record["reason"]) == ("White", "Black", "checkmate")
assert screen2.fx[-1] == "confetti"  # someone at the board won
import lobby

assert lobby.stats([g.record])["vs"] == {} and "Two players" in lobby.MENU
if show:
    f = hdmi.draw(dict(g.state))
    assert f.shape == (hdmi.H, hdmi.W, 3)
print("PASS two players on the board (fool's mate)")
if show:
    assert len(frames) > 100 and (frames[0] != frames[-1]).any()
    for s, want in ((0, "+0.00"), (-35, "-0.35"), (29999, "+M1"), (29997, "+M2"), (-29998, "-M1")):
        assert hdmi._eval_text(s) == want, (s, hdmi._eval_text(s))
    print("PASS %d HDMI frames" % len(frames))

# 5. Standard algebraic notation for the move list.
EP = "4k3/8/8/3pP3/8/8/8/4K3 w - d6"


def san(f, u):
    p = engine.fen(f)
    return engine.san(p, next(m for m in engine.legal_moves(p) if engine.uci(m) == u))


assert san(engine.START_FEN, "g1f3") == "Nf3" and san(engine.START_FEN, "e2e4") == "e4"
assert san(KIWI, "e1g1") == "O-O" and san(KIWI, "e1c1") == "O-O-O" and san(KIWI, "e5f7") == "Nxf7"
assert san("4k3/8/8/8/8/5N2/8/1N2K3 w - -", "b1d2") == "Nbd2"           # file tells the knights apart
assert san("4k3/8/8/8/8/R7/8/R3K3 w - -", "a1a2") == "R1a2"             # same file: the rank does
assert san("4k3/8/8/3p4/4P3/8/8/4K3 w - -", "e4d5") == "exd5" and san(EP, "e5d6") == "exd6"
assert san("6k1/P4ppp/8/8/8/8/8/4K3 w - -", "a7a8q") == "a8=Q#"
print("PASS SAN")

# 6. Levels: exact root scores, legal picks, weaker levels vary, noise 0 plays the best move.
engine.tt_clear()
p, legal = engine.fen(KIWI), engine.legal_moves(engine.fen(KIWI))
for lv in game.LEVELS[:4]:
    info = game.think(hw, p, lv["depth"], 30.0, exact=lv["noise"] > 0)
    assert info["scores"][info["best"]] == max(info["scores"].values()), lv["name"]
    picks = {game.choose(info, lv, legal, random.Random(s)) for s in range(30)}
    assert picks <= set(legal), lv["name"]
    if lv["name"] == "Beginner":
        assert len(picks) >= 3, picks
info = game.think(hw, p, 3, 30.0)
assert game.choose(info, game.LEVELS[4], legal) == info["best"]
assert game.label(game.LEVELS[2]) == "Club ≈1200" and game.label(game.LEVELS[-1]) == "Max" and game.label(None) == "You"
print("PASS levels")

# 7. Draw rules.
assert game.insufficient(engine.fen("4k3/8/8/8/8/8/8/4KN2 w - -"))
assert not game.insufficient(engine.fen("4k3/8/8/8/8/8/4P3/4K3 w - -"))
assert not game.insufficient(engine.fen("4k3/8/8/8/8/8/8/2B1KN2 w - -"))
g = game.Game(SimHW(), white=game.LEVELS[0], black=game.LEVELS[0])
for u in "g1f3 g8f6 f3g1 f6g8 g1f3 g8f6 f3g1".split():
    assert g._over() is None, u
    g._apply(next(m for m in engine.legal_moves(g.pos) if engine.uci(m) == u))
g._apply(next(m for m in engine.legal_moves(g.pos) if engine.uci(m) == "f6g8"))
assert g._over() == ("1/2-1/2", "repetition"), g._over()
assert g.moves[:2] == ["Nf3", "Nf6"] and g.halfmove == 8
g.reps.clear()
g.halfmove = 100
assert g._over() == ("1/2-1/2", "50-move rule")
print("PASS draw rules")

# 8. Engine vs engine games finish and leave a record (as lobby.py saves it).
import tempfile

import lobby
from play_keyboard import Keyboard

class Screen:  # stands in for HdmiOut: frames and slides are computed, not shown
    def __init__(self):
        self.frames = self.slides = 0
        self.fx = []

    def __call__(self, state):
        self.frames += 1

    def effect(self, name, state, tick=lambda: None, squares=()):
        self.fx.append(name)
        if show and name != "confetti":  # the effect's frames, from real game states
            for _ in hdmi.effect_steps(name, state, squares):
                tick()

    def animate(self, before, after, move):
        assert before["pos"].occ() != after["pos"].occ() and after["status"] == "moved"
        if show:
            assert sum(1 for _ in hdmi.slide(before, after, move)) >= 12
        self.slides += 1


records = []
for i, (w, b) in enumerate(((0, 1), (1, 0), (2, 2))):
    screen = Screen()
    g = Keyboard(SimHW(), white=game.LEVELS[w], black=game.LEVELS[b], compare_sw=False, rng=random.Random(i),
                 show=screen)
    r = g.play()
    assert screen.slides == len(g.uci) and screen.frames > len(g.uci)
    rec = g.record
    assert r == rec["result"] and rec["reason"] and rec["mode"] == "AI vs AI" and rec["plies"] == len(rec["moves"]) > 0
    assert rec["white"] == game.label(game.LEVELS[w]) and rec["hw_nps_avg"] > 0
    assert len(rec["labels"]) == rec["plies"] and set(rec["labels"]) - {None} <= set(game.effects.LABELS)
    assert screen.fx.count("pop") == sum(1 for x in rec["labels"] if x)
    assert (screen.fx[-1] == "confetti") == (rec["reason"] == "checkmate"), (screen.fx[-3:], rec["reason"])
    records.append(rec)
print("PASS AI vs AI:", [(r["result"], r["reason"], r["plies"]) for r in records])

# 9. Lobby records and stats.
path = os.path.join(tempfile.mkdtemp(), "games.jsonl")
mine = [dict(records[0], mode="vs FPGA", white="You", black="Club ≈1200", result="1-0"),
        dict(records[0], mode="vs FPGA", white="Casual ≈800", black="You", result="1-0"),
        dict(records[0], mode="vs FPGA", white="Beginner ≈400", black="You", result="0-1"),
        dict(records[0], mode="vs FPGA", white="You", black="Club ≈1200", result="1/2-1/2")]
for rec in mine + records:
    lobby.save(path, rec)
loaded = lobby.load(path)
assert loaded == mine + records and lobby.load(path + ".none") == []
st = lobby.stats(loaded)
assert st["games"] == 7 and st["ai"] == 3 and st["best"] == "Club ≈1200", st
assert st["vs"] == {"Beginner ≈400": [1, 0, 0], "Casual ≈800": [0, 0, 1], "Club ≈1200": [1, 1, 0]}, st["vs"]
assert list(st["vs"]) == ["Beginner ≈400", "Casual ≈800", "Club ≈1200"]  # strongest last


def keys(*ks):  # menu() with scripted key presses instead of the terminal
    it = iter(ks)
    lobby.key, lobby._pending, shown = lambda: next(it), lambda: False, []
    return shown


shown = keys("down", "down", "up", "enter")
assert lobby.menu(shown.append, {}, ["Lobby"], lobby.MENU) == 1 and [v["sel"] for v in shown] == [0, 1, 2, 1]
keys("up", "enter")
assert lobby.menu(lambda v: None, {}, ["Lobby"], lobby.MENU) == len(lobby.MENU) - 1  # wraps around
keys("x", "3")
assert lobby.menu(lambda v: None, {}, ["Lobby"], lobby.MENU) == 2
keys("back")
assert lobby.menu(lambda v: None, {}, ["Lobby"], lobby.MENU) is None

# "Play on board": the lobby's NoBoard reads the reeds and drives the LEDs only while live.
import chess_hw
import play_keyboard


class FakeRegs:  # stands in for ChessHW._mv, the memoryview of the register map (word index)
    def __init__(self):
        self.writes = []

    def __len__(self):
        return 128

    def __getitem__(self, i):
        return 5 if i == chess_hw.OCC >> 2 else 0

    def __setitem__(self, i, v):
        self.writes.append(i)


nb = object.__new__(play_keyboard.NoBoard)  # no overlay on a PC
nb._mv, nb.board = FakeRegs(), 7
nb._shadow = [None] * len(nb._mv)
nb.leds([1] * 64)
assert nb.occupancy() == 7 and not nb._mv.writes
nb.live = True
nb.leds([1] * 64)
assert nb.occupancy() == 5 and len(nb._mv.writes) == 64
nb.leds([1] * 63 + [2])  # only a changed colour is written again
assert len(nb._mv.writes) == 65
print("PASS lobby stats and menu")

if show:
    # 10. Slides: the rectangles turn the old frame into the new one on every square the move touches.
    cases = ((engine.START_FEN, "g1f3", False), (KIWI, "e1g1", False), (KIWI, "e1c1", True), (EP, "e5d6", True),
             ("4k3/8/8/8/8/8/8/B3K3 w - -", "a1h8", False))
    for f, u, flip in cases:
        p = engine.fen(f)
        m = next(m for m in engine.legal_moves(p) if engine.uci(m) == u)
        a = engine.make(p, m)
        before = dict(pos=p, last=0, status="your move", moves=[], flip=flip)
        after = dict(pos=a, last=m, status="thinking", moves=[], flip=flip)
        img = hdmi.draw(before).copy()
        for x, y, pix in hdmi.slide(before, after, m):
            h, w = pix.shape[:2]
            assert w <= 2 * hdmi.SQ and h <= 2 * hdmi.SQ, (u, w, h)
            img[y:y + h, x:x + w] = pix
        full = hdmi.draw(after)
        touched = {m & 63, m >> 6 & 63} | ({0, 3, 2, 7, 5} if u in ("e1g1", "e1c1") else set()) | ({35} if f == EP else set())
        for sq in touched:
            x, y = hdmi._xy(sq, flip)
            assert (img[y:y + hdmi.SQ, x:x + hdmi.SQ] == full[y:y + hdmi.SQ, x:x + hdmi.SQ]).all(), (u, sq)
    frame = hdmi.draw_lobby(dict(crumbs=["Lobby"], items=lobby.MENU, sel=1, stats=st, recent=loaded))
    assert frame.shape == (hdmi.H, hdmi.W, 3) and frame.dtype == "uint8"
    frame = hdmi.draw(dict(after, status="game over 1/2-1/2", reason="repetition", players=("Club ≈1200", "Max"),
                           humans=(False, False)))
    print("PASS slides and lobby frame")

# 11. USB keyboard and mouse: raw events become queued events and a pointer that stays on screen.
import usb_input

u = usb_input.Input(start=False)
for t, c, v in ((2, 0, -5000), (2, 1, 30), (1, 0x110, 1), (1, 0x110, 0), (1, 0x111, 1), (1, 103, 1), (1, 103, 2),
                (1, 103, 0), (1, 49, 1), (1, 1, 1), (2, 8, 1), (1, 999, 1)):
    u.feed(t, c, v)
assert (u.x, u.y) == (0, 360 + 30 * usb_input.SPEED)
got = [u.get() for _ in range(9)]
assert got == [("click", 0, 405), ("release", 0, 405), ("rclick", 0, 405), ("key", "up"), ("key", "up"), ("key", "n"), ("key", "back"),
               ("wheel", -1), None], got
assert usb_input.EVENT.size in (16, 24)
# The PYNQ's /proc/bus/input/devices for a Logitech G502: the mouse has only an event handler.
PROC = """I: Bus=0003 Vendor=046d Product=c08b Version=0111
N: Name="Logitech G502 HERO Gaming Mouse"
H: Handlers=event0
B: EV=17
B: REL=143

I: Bus=0003 Vendor=046d Product=c08b Version=0111
N: Name="Logitech G502 HERO Gaming Mouse Keyboard"
H: Handlers=kbd event1
B: EV=120013

I: Bus=0000 Vendor=0000 Product=0000 Version=0000
N: Name="some sensor"
H: Handlers=event4
B: EV=9
"""
import builtins

_open = builtins.open
builtins.open = lambda p, *a, **k: io.StringIO(PROC) if p == "/proc/bus/input/devices" else _open(p, *a, **k)
try:
    assert usb_input.devices() == ["/dev/input/event0", "/dev/input/event1"], usb_input.devices()
finally:
    builtins.open = _open
print("PASS usb events")


class FakeInp:  # scripted USB events, each arriving on its own (get without a timeout finds nothing queued)
    def __init__(self, *events):
        self.events = list(events)

    def get(self, timeout=0):
        return self.events.pop(0) if self.events and timeout else None

    def connected(self):
        return True

    def pending(self):
        return bool(self.events)

    def clear(self):
        pass


if show:
    # 12. Screen game: click / arrow keys make moves, the promotion picker, Esc leaves.
    for flip in (False, True):
        for sq in range(64):
            x, y = hdmi._xy(sq, flip)
            assert hdmi.square_at(x + 5, y + 70, flip) == sq
    assert hdmi.square_at(0, 0, False) is None and hdmi.promo_at(*hdmi._promo_box(3)[:2]) == 3

    def at(kind, sq):
        x, y = hdmi._xy(sq, False)
        return (kind, x + 38, y + 38)

    def tap(*squares):  # button down and up on each square
        return [at(k, sq) for sq in squares for k in ("click", "release")]

    def drag(a, b):
        return [at("click", a), at("release", b)]

    class Ui(Screen):  # also checks that update()'s patches give the same picture as a full redraw
        def __init__(self):
            Screen.__init__(self)
            self.img, self.state, self.updates, self.carried = None, None, 0, []

        def carry(self, piece):
            self.carried.append(piece)

        def __call__(self, state):
            Screen.__call__(self, state)
            self.img, self.state = hdmi.draw(state).copy(), dict(state)

        def update(self, state):
            for x, y, pix in hdmi.ui_patches(self.state, state):
                self.img[y:y + pix.shape[0], x:x + pix.shape[1]] = pix
            self.state = dict(state)
            self.updates += 1
            full = hdmi.draw(state)
            b = slice(hdmi.Y0, hdmi.Y0 + 8 * hdmi.SQ), slice(hdmi.X0, hdmi.X0 + 8 * hdmi.SQ)
            assert (self.img[b] == full[b]).all()

    def human(fen, *events, flip=False):
        ui = Ui()
        g = Keyboard(SimHW(), white=None if not flip else game.LEVELS[0], black=game.LEVELS[0] if not flip else None,
                     show=ui, inp=FakeInp(*events))
        g.pos = engine.fen(fen)
        g._publish(status="your move")
        return engine.uci(g._human_move()), g, ui

    e2, e4 = 12, 28
    # pick up e2, put it back, click empty e4, pick up e2 again, click off the board (kept), e4
    m, g, ui = human(engine.START_FEN, *tap(e2, e2, e4, e2) + [("click", 1000, 10), ("release", 1000, 10)] + tap(e4))
    assert m == "e2e4" and g.state["sel"] is None and g.state["lift"] is None and ui.carried[-1] is None
    # drag e2 to e4; a drop on an illegal square puts the piece back, still picked up
    m, g, ui = human(engine.START_FEN, *drag(e2, e4))
    assert m == "e2e4" and ui.carried == [0, None, None] and g.state["lift"] is None, ui.carried
    g._apply(next(x for x in engine.legal_moves(g.pos) if engine.uci(x) == m))
    assert ui.slides == 0  # dropped in place: no slide
    m, g, ui = human(engine.START_FEN, *drag(e2, 36) + tap(e4))
    g._apply(next(x for x in engine.legal_moves(g.pos) if engine.uci(x) == m))
    assert m == "e2e4" and ui.slides == 1  # clicked: slides
    m, _, _ = human(engine.START_FEN, *drag(e2, 36) + drag(e2, e2) + tap(6) + drag(6, 21))  # drop back on itself: let go
    assert m == "g1f3"
    # first arrow shows the frame on e2
    m, _, _ = human(engine.START_FEN, ("key", "up"), ("key", "enter"), ("key", "up"), ("key", "up"), ("key", "enter"))
    assert m == "e2e4"
    m, _, _ = human("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq -", ("key", "up"), ("key", "enter"),
                    ("key", "up"), ("key", "up"), ("key", "enter"), flip=True)  # black at the bottom: up is towards rank 1
    assert m == "e7e5"
    m, _, _ = human("4k3/8/8/8/8/5N2/8/4K1N1 w - -", ("key", "down"), ("key", "up"), ("key", "right"), ("key", "enter"),
                    ("key", "back"), ("key", "enter"), *tap(38))  # Esc drops the f3 knight, Enter picks it up again
    assert m == "f3g5", m
    PR = "4k3/P7/8/8/8/8/8/4K3 w - -"
    a7, a8 = 48, 56
    for start, events, want in ((tap(a7, a8), [("key", "n")], "a7a8n"),
                                (drag(a7, a8), [("key", "right"), ("key", "enter")], "a7a8r"),
                                (tap(a7, a8), [("click",) + hdmi._promo_box(2)[:2]], "a7a8b"),
                                (tap(a7, a8), [("key", "back")] + drag(a7, a8) + [("key", "enter")], "a7a8q")):
        m, g, ui = human(PR, *start + events)
        assert m == want and not g.state.get("promo"), (m, want)
    try:
        human(engine.START_FEN, *tap(e2) + [("rclick", 0, 0), ("key", "back")])
        raise AssertionError("Esc should leave the game")
    except KeyboardInterrupt:
        pass
    print("PASS mouse and keyboard moves, promotion picker")

    # 13. Physical board: the reeds see a promotion, the picker asks which piece.
    class Promo(game.Game):
        def idle(self):
            self.hw.board = engine.make(self.pos, self.todo).occ()

    for events, want in (((("key", "n"),), "a7a8n"), ((), "a7a8q")):
        g = Promo(SimHW(), white=None, black=game.LEVELS[0], show=Ui(), inp=FakeInp(*events) if events else None)
        g.pos = engine.fen(PR)
        g._publish(status="your move")
        g.todo = next(m for m in engine.legal_moves(g.pos) if engine.uci(m) == "a7a8q")
        g.hw.board = g.pos.occ()
        assert engine.uci(g._human_move()) == want

    # 14. Lobby: click an item, wheel, right click.
    v = dict(items=lobby.MENU, sel=0)
    x, y = 60, 382 + 2 * 42 + 10
    assert hdmi.menu_at(v, x, y) == 2 and hdmi.menu_at(v, 10, y) is None and hdmi.menu_at(v, x, 382 + 40) is None
    keys()
    assert lobby.menu(lambda v: None, {}, ["Lobby"], lobby.MENU, inp=FakeInp(("click", x, y))) == 2
    assert lobby.menu(lambda v: None, {}, ["Lobby"], lobby.MENU, inp=FakeInp(("wheel", 1), ("key", "enter"))) == 1
    assert lobby.menu(lambda v: None, {}, ["Lobby"], lobby.MENU, inp=FakeInp(("key", "s"), ("key", "s"), ("key", "w"),
                                                                             ("key", "enter"))) == 1
    assert lobby.menu(lambda v: None, {}, ["Lobby"], lobby.MENU, inp=FakeInp(("rclick", 0, 0))) is None

    # 15. Pointer: drawn over the frame, and what was under it comes back when it moves.
    import threading

    import numpy as np

    out = object.__new__(hdmi.HdmiOut)
    out.lock, out.order, out.ptr, out.carried, out._drawn, out.state = threading.RLock(), (0, 1, 2), None, None, [], None
    out.clean = hdmi.draw_lobby({}).copy()
    out.fb = out.clean.copy()
    out.pointer(100, 100)
    assert (out.fb[100, 100] == 0).all() and (out.fb[102, 101] == 255).all()
    out.pointer(hdmi.W - 3, hdmi.H - 2)  # clipped at the corner
    assert (out.fb[:200, :200] == out.clean[:200, :200]).all() and (out.fb[hdmi.H - 2, hdmi.W - 3] == 0).all()
    out.pointer(100, 100)
    out.patch(90, 90, np.full((20, 20, 3), 7, np.uint8))  # a patch under the pointer keeps the pointer on top
    assert (out.fb[102, 101] == 255).all() and (out.clean[102, 101] == 7).all()
    out.pointer(300, 300)
    assert (out.fb[90:110, 90:110] == 7).all()
    box = slice(300 - 38, 300 + 38), slice(300 - 38, 300 - 1)  # left half of the carried piece, clear of the arrow
    out.carry(4)  # a white queen follows the pointer
    assert (out.fb[box] != out.clean[box]).any()
    out.pointer(5, 5)  # partly off screen
    assert (out.fb[box] == out.clean[box]).all()
    out.patch(0, 0, np.full((20, 20, 3), 9, np.uint8))  # blended once, not again on every patch
    once = out.fb[:60, :60].copy()
    out.patch(0, 0, np.full((20, 20, 3), 9, np.uint8))
    assert (out.fb[:60, :60] == once).all()
    out.carry(None)
    assert (out.fb[30:60, :60] == out.clean[30:60, :60]).all()
    print("PASS physical promotion, lobby mouse, pointer, dragged piece")

# 16. Move labels, events and LED shows.
import effects


def lab(f, u, own, others=0, exact=True):  # label of move u scored `own` while every other move scores `others`
    p = engine.fen(f)
    legal = engine.legal_moves(p)
    m = next(x for x in legal if engine.uci(x) == u)
    return effects.classify(p, m, {x: (own if x == m else others) for x in legal}, exact)


QSAC = "6k1/5p1p/6p1/8/8/8/5PPP/3Q2K1 w - -"  # Qh5 can be taken by the g6 pawn
assert lab(QSAC, "d1h5", 10) == "brilliant" and lab(QSAC, "d1h5", -600) == "blunder"
assert lab(QSAC, "d1h5", -1200, -1200 - 1) == "best"  # a "sacrifice" while lost is not brilliant
assert not effects.sacrifice(engine.fen("4k3/8/8/3p4/4P3/8/8/4K3 w - -"),
                             next(x for x in engine.legal_moves(engine.fen("4k3/8/8/3p4/4P3/8/8/4K3 w - -"))
                                  if engine.uci(x) == "e4d5"))  # a plain pawn trade
S = engine.START_FEN
assert lab(S, "e2e4", 0, -400) == "great" and lab(S, "e2e4", 0, -400, exact=False) == "best"
assert [lab(S, "e2e4", s) for s in (0, -20, -40, -100, -300)] == ["best", "good", "inaccuracy", "mistake", "blunder"]
assert lab(S, "e2e4", engine.MATE - 3, 0) == "great" and lab(S, "e2e4", -engine.MATE + 2) == "blunder"
p = engine.fen("7k/8/8/8/8/8/1r6/K7 w - -")  # Kxb2 is the only legal move
assert len(engine.legal_moves(p)) == 1 and lab("7k/8/8/8/8/8/1r6/K7 w - -", "a1b2", 0) is None
for f, u, want in ((KIWI, "e1g1", {"castle"}), (KIWI, "e5f7", {"capture"}), (EP, "e5d6", {"capture"}),
                   ("4k3/P7/8/8/8/8/8/4K3 w - -", "a7a8q", {"promotion", "check"}), (S, "e2e4", set())):
    p = engine.fen(f)
    m = next(x for x in engine.legal_moves(p) if engine.uci(x) == u)
    assert effects.events(p, m, engine.make(p, m)) == want, (u, effects.events(p, m, engine.make(p, m)))
for kind in list(effects.LABELS) + ["flash", "check", "win", "loss", "draw"]:
    frames = list(effects.led_frames(kind, [12, 28]))
    assert len(frames) >= 2 and frames[-1] == [0] * 64, kind
    assert all(len(f) == 64 and all(0 <= c <= 0xFFFFFF for c in f) for f in frames), kind
    assert any(any(f) for f in frames), kind
print("PASS move labels, events, LED shows")

if show:
    # 17. Badges, end card, square effects and confetti on the screen.
    p = engine.fen(QSAC)
    m = next(x for x in engine.legal_moves(p) if engine.uci(x) == "d1h5")
    st = dict(pos=engine.make(p, m), last=m, status="moved", moves=["Qh5"], labels=["brilliant"], badge="brilliant",
              flip=False)
    full = hdmi.draw(st)
    x, y = hdmi._xy(m >> 6 & 63, False)
    assert (full[y + 15, x + hdmi.SQ - 15] == effects.LABELS["brilliant"][1]).all()
    for name, sqs in (("pop", [m >> 6 & 63]), ("flash", [m & 63, m >> 6 & 63]), ("check", [62])):
        steps = list(hdmi.effect_steps(name, st, sqs))
        assert len(steps) >= 3, name
        for x, y, pix in steps[-1]:
            assert (pix == full[y:y + hdmi.SQ, x:x + hdmi.SQ]).all(), name
    for status, reason, humans in (("game over 1-0", "checkmate", (True, False)), ("game over 0-1", "checkmate", (True, False)),
                                   ("game over 1/2-1/2", "stalemate", (True, False)),
                                   ("game over 1-0", "resignation", (False, False)), ("game over 1/2-1/2", "repetition", (True, False))):
        f = hdmi.draw(dict(st, status=status, reason=reason, humans=humans))
        assert f.shape == (hdmi.H, hdmi.W, 3) and (f != full).any()
    steps = list(hdmi.confetti(seed=3))
    assert sum(len(r) for r in steps) > 100
    assert all(hdmi.X0 <= x0 < x1 <= hdmi.X0 + 8 * hdmi.SQ and hdmi.Y0 <= y0 < y1 <= hdmi.Y0 + 8 * hdmi.SQ
               for r in steps for x0, y0, x1, y1, _ in r)
    out.STEP_S, ticks = 0, []
    out.clean = full.copy()
    out.fb = full.copy()
    out.pointer(400, 300)
    out.effect("confetti", st, lambda: ticks.append(1))
    out.pointer(5, 5)
    out.carry(None)
    out.pointer(1000, 700)
    assert len(ticks) == 71 and (out.fb[:600, :900] == out.clean[:600, :900]).all()
    out.effect("pop", st, lambda: ticks.append(1), [m >> 6 & 63])
    assert (out.clean[hdmi.Y0:hdmi.Y0 + 8 * hdmi.SQ] == full[hdmi.Y0:hdmi.Y0 + 8 * hdmi.SQ]).all()
    print("PASS badges, end card, effects, confetti")

if show:
    # 18. Dead reeds: the screen is the truth. Purple = a piece the screen has and no reed sees.
    class Q(FakeInp):  # every get() hands out the next event (Game.idle polls without a timeout)
        def get(self, timeout=0):
            return self.events.pop(0) if self.events else None

    class Board(game.Game):  # the reeds read hw.board; the dead ones never see a piece
        reeds_dead, polls, stop_after, snap = 0, 0, None, None

        def idle(self):
            self.hw.board &= ~self.reeds_dead
            super().idle()
            self.polls += 1
            if self.stop_after and self.polls >= self.stop_after:
                self.snap = list(self.hw.colours)
                raise Stop

    def board(dead_reeds, known=0, events=(), fen=engine.START_FEN, white=None, black=game.LEVELS[0]):
        hw = SimHW()
        g = Board(hw, white=white, black=black, show=Ui(), inp=Q(*events), compare_sw=False, log=io.StringIO())
        g.dead = known  # squares found dead earlier in this game
        g.reeds_dead, g.pos = dead_reeds, engine.fen(fen)
        hw.board = g.pos.occ() & ~dead_reeds
        g._publish(status="your move", dead=g._dead_list())
        return g

    c7, e2, e4, e5, d2, d4 = 50, 12, 28, 36, 11, 27
    start = engine.fen().occ()

    # Setup: c7 never reads. Enter forces the start: c7 is dead and purple, the only purple LED.
    g = board(1 << c7, events=[("key", "enter")])
    g._publish(status="set up the pieces")
    g._wait_board(start, [0] * 64)
    assert g.dead == 1 << c7 and g.state["dead"] == (c7,)
    g._leds([0] * 64)
    assert [sq for sq, c in enumerate(g.hw.colours) if c == game.PURPLE] == [c7]
    assert "dead reed c7 (setup forced)" in g.log.getvalue()
    # The next game on the same hw (the lobby keeps one for its whole run) starts with no dead square:
    # c7 is read again, no purple on the screen or the LEDs.
    g2 = Board(g.hw, white=None, black=game.LEVELS[0], show=Ui(), inp=Q(), compare_sw=False, log=io.StringIO())
    assert g2.dead == 0 and g2.state["dead"] == (), (g2.dead, g2.state["dead"])
    g2.hw.board = start
    g2._wait_board(start, [0] * 64)
    g2._leds([0] * 64)
    assert game.PURPLE not in g2.hw.colours
    assert not g2._seen(start & ~(1 << c7)) >> c7 & 1
    # ... or a click on the red square (e7); a click on a dead square (c7, which reads fine now) reads it again.
    g = board(1 << 52, known=1 << c7, events=[at("click", c7), at("click", 52)])
    g._wait_board(start, [0] * 64)
    assert g.dead == 1 << 52 and "reed c7 read again" in g.log.getvalue(), g.log.getvalue()
    # A screen frame with dead squares: a purple corner, and update() patches it like a full redraw.
    ui = Ui()
    ui(dict(g.state, pos=engine.fen(), status="your move", dead=()))
    ui.update(dict(ui.state, dead=(c7, e4)))
    x, y = hdmi._xy(c7, False)
    assert (ui.img[y + hdmi.SQ - 3, x + 3] == hdmi.PURPLE).all()

    # From a dead square: click the piece (it stays purple, its targets green), click again lets go,
    # then the piece and where it goes make the move.
    g = board(1 << e2, known=1 << e2, events=[at("click", e2)])
    g.stop_after = 6
    try:
        g._human_move()
    except Stop:
        pass
    assert g.state["sel"] == e2 and set(g.state["targets"]) == {20, e4}
    assert g.snap[e2] == game.PURPLE and g.snap[e4] == g.snap[20] == game.DIM_GREEN
    g = board(1 << e2, known=1 << e2, events=[at("click", e2), at("click", e2), at("click", e2), at("click", e4)])
    assert engine.uci(g._human_move()) == "e2e4" and g.state["sel"] is None
    # ... or moved by hand: e2 is not read, so a piece turning up on e4 is the only change. Not purple after.
    g = board(1 << e2, known=1 << e2)
    g.hw.board |= 1 << e4
    g.reeds_dead = 0
    g.hw.board &= ~(1 << e2)
    assert engine.uci(g._human_move()) == "e2e4"
    g._apply(next(x for x in engine.legal_moves(g.pos) if engine.uci(x) == "e2e4"))
    g._leds([0] * 64)
    assert game.PURPLE not in g.hw.colours

    # Onto a dead square: lift the d2 pawn for real (its reed sees that), then click d4.
    g = board(1 << d4, known=1 << d4, events=[None, None, at("click", d4)])
    g.hw.board &= ~(1 << d2)
    assert engine.uci(g._human_move()) == "d2d4"
    # Lifting alone is no move (it would look the same): the green hints show, nothing is played.
    g = board(1 << d4, known=1 << d4)
    g.hw.board &= ~(1 << d2)
    g.stop_after = 30
    try:
        g._human_move()
        raise AssertionError("a lifted pawn must not move onto the dead d4 by itself")
    except Stop:
        pass
    assert g.snap[d4] == game.DIM_GREEN

    # A dead reed nobody knew about: the e2 pawn is clicked, its reed does not see it, DEAD_S later
    # e2 is dead (purple) and the turn goes on with the pawn still picked up; then e4 finishes it.
    game.DEAD_S = 0.2
    g = board(1 << e2, events=[at("click", e2)] + [None] * 30 + [at("click", e4)])
    assert engine.uci(g._human_move()) == "e2e4" and g.dead == 1 << e2
    assert "dead reed e2 (clicked; its reed never saw the piece)" in g.log.getvalue()
    # The FPGA's move onto a square whose reed is dead: blinks red, then DEAD_S still -> taken, dead.
    g = board(0, fen="rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq -", white=None, black=game.LEVELS[2])

    class Fpga(Board):
        def idle(self):
            st = self.state
            if st["status"].startswith("move the engine"):
                m = st["last"]
                self.hw.board = engine.make(self.pos, m).occ() & ~(1 << (m >> 6 & 63))
            Board.idle(self)

    g.__class__ = Fpga
    m = g._engine_move()
    assert g.dead == 1 << (m >> 6 & 63), (engine.uci(m), g.dead)
    # Next to it, a piece the FPGA moves FROM a dead square: only the readable squares are compared.
    g = board(0, fen="rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq -", white=None, black=game.LEVELS[2])
    g.__class__ = Fpga
    g.dead = 0xFF << 48  # every black pawn's reed is dead

    def fpga_idle(self):
        st = self.state
        if st["status"].startswith("move the engine"):
            self.hw.board = engine.make(self.pos, st["last"]).occ() & ~self.dead
        Board.idle(self)

    g.idle = fpga_idle.__get__(g)
    m = g._engine_move()
    assert m in engine.legal_moves(g.pos)
    game.DEAD_S = 5.0

    # Board test in the lobby: the walk, then a green LED and a pawn on the screen per occupied square.
    hw = SimHW()
    hw.board = 1 << c7 | 1 << e4
    shown = []
    lobby.board_test(hw, shown.append, Q(*[None] * 5 + [("key", "back")]), walk_s=0)
    assert shown[-1]["status"] == "board test" and shown[-1]["pos"].bb[0] == hw.board
    assert [sq for sq, c in enumerate(hw.colours) if c] == [e4, c7]
    hdmi.draw(shown[-1])
    print("PASS dead reeds: forced setup, purple, clicked moves, found while playing; board test")
print("ALL PASS")
