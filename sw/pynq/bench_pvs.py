"""Root search before (open window) vs after (zero window, PVS) on the PL. Same bitstream, TT cleared per run."""
import sys, time
sys.path.insert(0, "/home/xilinx/magic_chess/sw/pynq")
import engine, game
from engine import INF
from chess_hw import ChessHW

def old_root_search(hw, pos, depth, moves, deadline=None, exact=False):  # game.py before the change
    alpha, best, nodes, secs, scores = -INF, 0, 0, 0.0, {}
    for m in moves:
        child = engine.make(pos, m)
        nodes += 1
        beta = INF if exact else game._shift(-alpha, -1)
        r = hw.search(child, depth - 1, -INF, beta, deadline=deadline)
        if r["aborted"]:
            return None
        s = -game._shift(r["score"], 1)
        nodes += r["nodes"]; secs += r["seconds"]; scores[m] = s
        if s > alpha:
            alpha, best = s, m
    return alpha, best, nodes, secs, scores

new_root_search = game.root_search
POS = [
    ("start", "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -"),
    ("kiwipete", "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq -"),
    ("italian", "r2q1rk1/ppp2ppp/2np1n2/2b1p1B1/2B1P1b1/2NP1N2/PPP2PPP/R2Q1RK1 w - -"),
    ("qgd", "r1bq1rk1/pp2bppp/2n1pn2/3p4/2PP4/2N1PN2/PP3PPP/R2QKB1R w KQ -"),
    ("endgame", "8/5pk1/6p1/3R4/1r5P/6P1/5PK1/8 w - -"),
]
MAXD, CAP = int(sys.argv[1]), float(sys.argv[2])
hw = ChessHW("/home/xilinx/magic_chess/magic_chess.bit")

def run(fn, pos, max_depth, budget):
    game.root_search = fn
    hw.clear_tt()
    rows, t0 = [], time.monotonic()
    def cb(i):
        rows.append((i["depth"], time.monotonic() - t0, i["nodes"], i["score"], i["best"]))
    game.think(hw, pos, max_depth, budget, on_depth=cb)
    return rows

print("== fixed depth: wall seconds for the whole iterative deepening up to each depth")
tot = {}
for name, f in POS:
    p = engine.fen(f)
    a, b = run(old_root_search, p, MAXD, CAP), run(new_root_search, p, MAXD, CAP)
    for (d, ta, na, sa, ba), (_, tb, nb, sb, bb) in zip(a, b):
        same = "same" if (sa, ba) == (sb, bb) else "DIFF old %d %s / new %d %s" % (sa, engine.uci(ba), sb, engine.uci(bb))
        print("%-8s d%-2d old %7.3f s %9d n   new %7.3f s %9d n   x%.2f  %s" % (name, d, ta, na, tb, nb, ta / tb, same))
        tot.setdefault(d, [0, 0, 0])
        tot[d][0] += ta; tot[d][1] += tb; tot[d][2] += 1
print("-- totals over positions that reached the depth")
for d in sorted(tot):
    ta, tb, n = tot[d]
    print("d%-2d  old %7.2f s  new %7.2f s  x%.2f  (%d positions)" % (d, ta, tb, ta / tb, n))

print("\n== fixed time: depth finished within the budget")
for budget in (1.0, 3.0, 5.0):
    for name, f in POS:
        p = engine.fen(f)
        a, b = run(old_root_search, p, 16, budget), run(new_root_search, p, 16, budget)
        print("%.0f s %-8s old depth %2d (%s)   new depth %2d (%s)" % (budget, name, a[-1][0], engine.uci(a[-1][4]), b[-1][0], engine.uci(b[-1][4])))
game.root_search = new_root_search
