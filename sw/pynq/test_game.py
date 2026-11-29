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

    def __call__(self, state):
        self.frames += 1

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


class FakeMMIO:
    def __init__(self):
        self.writes = []

    def read(self, a):
        return 5 if a == chess_hw.OCC else 0

    def write(self, a, v):
        self.writes.append(a)


nb = object.__new__(play_keyboard.NoBoard)  # no overlay on a PC
nb.mmio, nb.board = FakeMMIO(), 7
nb.leds([1] * 64)
assert nb.occupancy() == 7 and not nb.mmio.writes
nb.live = True
nb.leds([1] * 64)
assert nb.occupancy() == 5 and len(nb.mmio.writes) == 64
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
print("ALL PASS")
