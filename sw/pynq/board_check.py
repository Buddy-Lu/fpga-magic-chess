"""Board check: PL perft vs published counts, PL alpha-beta vs the C engine (same config), speed."""
import sys, time
sys.path.insert(0, "/home/xilinx/magic_chess/sw/pynq")
import engine
from chess_hw import ChessHW

POS = [
    ("start", "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -", [20, 400, 8902, 197281, 4865609]),
    ("kiwipete", "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq -", [48, 2039, 97862, 4085603]),
    ("pos3", "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - -", [14, 191, 2812, 43238, 674624]),
    ("pos4", "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq -", [6, 264, 9467, 422333]),
    ("pos5", "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ -", [44, 1486, 62379, 2103487]),
]
MAXD = int(sys.argv[1]) if len(sys.argv) > 1 else 6

hw = ChessHW("/home/xilinx/magic_chess/magic_chess.bit")
print("clock %.2f MHz, cfg %s" % (hw.clk_hz / 1e6, [getattr(engine.cfg, n) for n in ("qs", "tt", "killer", "nmp", "lmr", "eval2")]))
bad = 0
print("\n== perft (PL vs published)")
for name, f, counts in POS:
    p = engine.fen(f)
    for d, want in enumerate(counts, 1):
        r = hw.search(p, d, perft=True)
        ok = r["leaves"] == want
        bad += not ok
        print("%-9s d%d %9d %s  %.3f s" % (name, d, r["leaves"], "ok" if ok else "MISMATCH want %d" % want, r["seconds"]))
print("\n== alpha-beta (PL vs C, TT cleared before each)")
tot_n = tot_s = 0
for name, f, _ in POS:
    p = engine.fen(f)
    for d in range(1, MAXD + 1):
        hw.clear_tt(); engine.tt_clear()
        t0 = time.time(); r = hw.search(p, d); wall = time.time() - t0
        t0 = time.time(); s, b, n = engine.search(p, d); cs = time.time() - t0
        ok = (r["score"], r["best"] & 0x7FFF, r["nodes"]) == (s, b, n)
        bad += not ok
        tot_n += r["nodes"]; tot_s += r["seconds"]
        print("%-9s d%d PL %6d %-6s %8d nodes %.4f s (wall %.4f)  C %6d %-6s %8d  %.2f s  %s" % (
            name, d, r["score"], engine.uci(r["best"] & 0x7FFF), r["nodes"], r["seconds"], wall,
            s, engine.uci(b), n, cs, "ok" if ok else "MISMATCH"))
print("\nPL alpha-beta: %.2f M nodes/s over %d nodes" % (tot_n / tot_s / 1e6, tot_n))
print("RESULT: %d mismatches" % bad)
