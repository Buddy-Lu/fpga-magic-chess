"""Move labels (brilliant ... blunder) and the light shows on the board's LED strip.

classify() judges a move from think()'s root scores, the way chess.com does: by how much win chance
it gives away compared with the best move. LABELS has no engine dependency so hdmi.py can use it
without the C library; the functions that need the rules import engine themselves.
"""
import colorsys
import math
import random

MATE = 30000  # engine.MATE
LABELS = {  # name: (symbol, RGB)
    "brilliant": ("!!", (27, 172, 166)),
    "great": ("!", (92, 139, 176)),
    "best": ("★", (129, 182, 76)),
    "good": ("✓", (119, 145, 93)),
    "inaccuracy": ("?!", (247, 199, 72)),
    "mistake": ("?", (232, 138, 58)),
    "blunder": ("??", (202, 52, 49)),
}
VALUE = (1, 3, 3, 5, 9, 0)  # P N B R Q K


def wp(cp):
    """Win chance (0..1) of a score in centipawns for the side it belongs to; mates are 0 or 1."""
    if cp > MATE - 100:
        return 1.0
    if cp < -MATE + 100:
        return 0.0
    return 1 / (1 + 10 ** (-cp / 400))


def _piece(p, sq):
    """(colour, kind) on sq, or None."""
    for i in range(12):
        if p.bb[i] >> sq & 1:
            return divmod(i, 6)
    return None


def sacrifice(p, m):
    """After m, can the opponent win at least 2 pawns' worth of material from the mover by taking a
    piece the mover cannot win back (a cheaper attacker, or no recapture)?"""
    import engine

    us, a, b = p.side, m & 63, m >> 6 & 63
    got = _piece(p, b)
    taken = VALUE[got[1]] if got else (1 if _piece(p, a)[1] == 0 and (a ^ b) & 7 else 0)  # e.p. takes a pawn
    after = engine.make(p, m)
    for c in engine.legal_moves(after):
        t = c >> 6 & 63
        victim = _piece(after, t)
        if not victim or victim[0] != us or VALUE[victim[1]] - taken < 2:
            continue
        if VALUE[_piece(after, c & 63)[1]] < VALUE[victim[1]]:
            return True
        if not any(r >> 6 & 63 == t for r in engine.legal_moves(engine.make(after, c))):
            return True
    return False


def classify(p, m, scores, exact=True):
    """Label of move m in p, or None for a forced move. scores: {move: score for the mover} from
    think(); with exact=False only the best move's score is a value (the others are bounds), so
    "great" (the only good move) cannot be told."""
    if len(scores) < 2 or m not in scores:
        return None
    best = max(scores.values())
    loss = wp(best) - wp(scores[m])
    if loss <= 0.01:
        if wp(scores[m]) >= 0.35 and sacrifice(p, m):
            return "brilliant"
        rest = sorted(scores.values())[-2]
        if exact and scores[m] == best and wp(best) - wp(rest) >= 0.2 and not _piece(p, m >> 6 & 63):
            return "great"  # the only move that holds, and not just a recapture
        return "best"
    return "good" if loss <= 0.05 else "inaccuracy" if loss <= 0.1 else "mistake" if loss <= 0.2 else "blunder"


def events(p, m, after):
    """What m does besides moving: capture, castle, promotion, check."""
    import engine

    a, b = m & 63, m >> 6 & 63
    kind = _piece(p, a)[1]
    ev = set()
    if p.occ() >> b & 1 or (kind == 0 and (a ^ b) & 7):
        ev.add("capture")
    if kind == 5 and abs(b - a) == 2:
        ev.add("castle")
    if m >> 12:
        ev.add("promotion")
    if engine.in_check(after):
        ev.add("check")
    return ev


def _rgb(c, k=1.0):
    r, g, b = (int(max(0.0, min(1.0, k)) * v) for v in c)
    return r << 16 | g << 8 | b


def led_frames(kind, squares=(), seed=0):
    """64-colour frames (about 30 per second) for a label, "flash" / "check" on squares, or the end
    of a game ("win", "loss", "draw"). The last frame is dark."""
    rng = random.Random(seed)
    if kind == "brilliant":  # teal sparkle over the whole board
        glow = [0.0] * 64
        for _ in range(36):
            glow = [g * 0.75 for g in glow]
            for sq in rng.sample(range(64), 6):
                glow[sq] = 1.0
            yield [_rgb(LABELS["brilliant"][1], g) for g in glow]
    elif kind == "blunder":  # the whole board flashes red three times
        for t in range(24):
            yield [_rgb((255, 0, 0), 1.0 if t % 8 < 4 else 0.0)] * 64
    elif kind in LABELS or kind in ("flash", "check"):  # pulses on the squares
        colour = LABELS[kind][1] if kind in LABELS else (255, 255, 255) if kind == "flash" else (255, 0, 0)
        n = 12 if kind == "flash" else 24
        for t in range(n):
            k = (1 - t / n) if kind == "flash" else math.sin(math.pi * t / 8) ** 2
            yield [_rgb(colour, k) if sq in squares else 0 for sq in range(64)]
    elif kind == "win":  # rainbow wave
        for t in range(90):
            yield [_rgb([int(255 * v) for v in colorsys.hsv_to_rgb((((sq & 7) + (sq >> 3)) / 14 - t / 30) % 1, 1, 1)])
                   for sq in range(64)]
    elif kind == "loss":  # red curtain falling rank by rank, then fading
        for t in range(60):
            yield [_rgb((255, 0, 0), (1 if 7 - (sq >> 3) <= t // 3 else 0) * min(1, (60 - t) / 20)) for sq in range(64)]
    elif kind == "draw":  # slow blue breathing
        for t in range(60):
            yield [_rgb((40, 80, 255), math.sin(math.pi * t / 30) ** 2)] * 64
    yield [0] * 64
