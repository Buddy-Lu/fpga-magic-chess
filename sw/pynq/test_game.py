"""Self-check for the game logic without hardware (SimHW stands in for the board).

    ENGINE_LIB=path/to/engine.dll python test_game.py
"""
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
print("ALL PASS")
