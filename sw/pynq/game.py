"""Human vs FPGA on the physical board.

    from chess_hw import ChessHW
    from game import Game
    Game(ChessHW("magic_chess.bit")).play()

The reeds only report which squares are occupied, so a human move is recognised
by comparing the board with the occupancy each legal move would produce.
"""
import time

import engine
from engine import INF, MATE

RED, GREEN, BLUE, ORANGE, DIM_GREEN = 0xFF0000, 0x00FF00, 0x0000FF, 0xFF6000, 0x003000

SETTLE_S = 0.3    # board must be still this long before a move is accepted
ILLEGAL_S = 3.0   # still but matching no legal move for this long -> red warning
POLL_S = 0.02


def _shift(x, d):
    """Move a mate score d plies away from the root (PL counts plies from its own root)."""
    if MATE - 100 < x <= MATE:
        return x - d
    if -MATE <= x < -MATE + 100:
        return x + d
    return x


def root_search(hw, pos, depth, moves, deadline=None):
    """PS handles the root, the PL searches each subtree (depth - 1 plies).

    Returns (score, best, nodes, pl_seconds, {move: score}), or None if the deadline aborted it.
    With the TT, null move and LMR off this gives the same score as engine.search(pos, depth).
    """
    alpha, best, nodes, secs, scores = -INF, 0, 0, 0.0, {}
    for m in moves:
        child = engine.make(pos, m)
        nodes += 1
        r = hw.search(child, depth - 1, -INF, _shift(-alpha, -1), deadline=deadline)  # depth 0 = quiescence
        if r["aborted"]:
            return None
        s = -_shift(r["score"], 1)
        nodes += r["nodes"]
        secs += r["seconds"]
        scores[m] = s
        if s > alpha:
            alpha, best = s, m
    return alpha, best, nodes, secs, scores


def think(hw, pos, max_depth=16, budget_s=5.0, on_depth=None):
    """Iterative deepening at the root; the previous iteration orders the root moves.

    The PL search is aborted at the deadline and the last finished iteration is played.
    on_depth(info) is called after every finished iteration (progress display).
    """
    moves, deadline, info = engine.legal_moves(pos), time.monotonic() + budget_s, None
    for depth in range(1, min(max_depth, 16) + 1):  # PL subtrees are 1..15 plies
        r = root_search(hw, pos, depth, moves, deadline if info else None)
        if r is None:
            break
        score, best, nodes, secs, scores = r
        info = dict(depth=depth, score=score, best=best, nodes=nodes, pl_seconds=secs)
        if on_depth:
            on_depth(info)
        moves.sort(key=lambda m: -scores[m])
        if abs(score) > MATE - 100 or time.monotonic() > deadline:
            break
    return info


def candidates(pos):
    """{occupancy after the move: [moves]}.

    Occupancy alone is ambiguous in two cases: promotions (same squares, different piece)
    and one piece that can capture on several squares (the from-square empties and
    nothing else changes).
    """
    out = {}
    for m in engine.legal_moves(pos):
        out.setdefault(engine.make(pos, m).occ(), []).append(m)
    return out


def pick(moves, touched, base):
    """Choose among moves with the same final occupancy, or None if it is not decided yet.

    base = occupancy before the move, touched = squares seen empty since then.
    A capture onto an occupied square only counts once that square has been seen
    empty (the captured piece was lifted off). Without this rule a piece that is
    merely lifted looks exactly like that piece capturing something.
    Promotions take the queen (generated first).
    """
    moves = [m for m in moves if not base >> (m >> 6 & 63) & 1 or touched >> (m >> 6 & 63) & 1]
    if len({m >> 6 & 63 for m in moves}) != 1:
        return None
    return moves[0]


class Game:
    def __init__(self, hw, human_white=True, max_depth=16, budget_s=5.0, show=None, compare_sw=True):
        self.hw, self.human_white = hw, human_white
        self.max_depth, self.budget_s = max_depth, budget_s
        self.show = show or (lambda state: None)
        self.compare_sw = compare_sw
        self.pos = engine.fen()
        self.moves = []  # game so far in long algebraic notation, for the screen
        self.state = dict(pos=self.pos, last=0, score=0, depth=0, nodes=0, hw_nps=0, sw_nps=0, status="setup",
                          moves=self.moves, flip=not human_white, check=False)
        self._shown = 0.0

    def idle(self):
        time.sleep(POLL_S)

    def _publish(self, **kw):
        self.state.update(pos=self.pos, check=engine.in_check(self.pos), **kw)
        self.show(self.state)
        self._shown = time.monotonic()

    def _wait_board(self, want, colours):
        """Block until the board shows occupancy `want`; wrong squares glow red."""
        while True:
            occ = self.hw.occupancy()
            if occ == want:
                return
            self.hw.leds([RED if (occ ^ want) >> sq & 1 else colours[sq] for sq in range(64)])
            self.idle()

    def _human_move(self):
        cand, base = candidates(self.pos), self.pos.occ()
        legal = engine.legal_moves(self.pos)
        king = (self.pos.bb[self.pos.side * 6 + 5]).bit_length() - 1
        last, since, touched, ask = None, time.monotonic(), 0, []
        while True:
            occ = self.hw.occupancy()
            now = time.monotonic()
            if occ != last:
                last, since = occ, now
            still = now - since
            lifted = base & ~occ
            touched |= lifted
            if occ in cand and still >= SETTLE_S:
                m = pick(cand[occ], touched, base)
                if m is not None:
                    return m
                # A piece is off the board and it could have captured. If nothing happens for a
                # while, ask which piece was taken: the candidates glow orange until the player
                # lifts and replaces the piece on the capture square.
                if still >= ILLEGAL_S:
                    ask, touched = cand[occ], 0
            leds = [0] * 64
            if engine.in_check(self.pos):
                leds[king] = ORANGE
            if ask and occ in cand:
                for m in ask:
                    leds[m >> 6 & 63] = ORANGE
            elif occ | lifted == base and bin(lifted).count("1") == 1:  # one piece in the air: show where it can go
                sq = lifted.bit_length() - 1
                for m in legal:
                    if m & 63 == sq:
                        leds[m >> 6 & 63] = DIM_GREEN
            elif occ != base and still >= ILLEGAL_S:  # not a legal move: blink what differs
                if int(now * 2) & 1:
                    for sq in range(64):
                        if (occ ^ base) >> sq & 1:
                            leds[sq] = RED
            self.hw.leds(leds)
            self.idle()

    def _engine_move(self):
        white = (lambda s: -s) if self.human_white else (lambda s: s)  # engine's score -> white's point of view

        def progress(i):  # the first iterations take milliseconds: do not redraw the screen for each
            if time.monotonic() - self._shown > 0.3:
                self._publish(depth=i["depth"], score=white(i["score"]), nodes=i["nodes"])

        self._publish(status="thinking", depth=0)
        info = think(self.hw, self.pos, self.max_depth, self.budget_s, progress)
        m = info["best"]
        leds = [0] * 64
        leds[m & 63], leds[m >> 6 & 63] = BLUE, GREEN
        self.hw.leds(leds)  # the move goes out before the ARM benchmark below, which can take a second
        self._publish(status="move the engine's piece", last=m, score=white(info["score"]), depth=info["depth"],
                      nodes=info["nodes"], hw_nps=info["nodes"] / info["pl_seconds"] if info["pl_seconds"] else 0)
        if self.compare_sw:  # same position on the ARM core, for the speed-up figure
            t = time.perf_counter()
            _, _, n = engine.search(self.pos, min(info["depth"], 5))
            self._publish(sw_nps=n / max(time.perf_counter() - t, 1e-9))
        after = engine.make(self.pos, m)
        # Wait for the human to carry out the move; anything else that differs is not red here
        # because pieces are in the air while they do it.
        while self.hw.occupancy() != after.occ():
            self.hw.leds(leds)
            self.idle()
        return m

    def play(self):
        """Runs one game. Returns '1-0', '0-1' or '1/2-1/2'."""
        self.hw.clear_tt()
        self._publish(status="set up the pieces")
        self._wait_board(self.pos.occ(), [0] * 64)
        while True:
            if not engine.legal_moves(self.pos):
                # ponytail: only checkmate and stalemate end the game; no threefold / 50-move rule.
                result = "1/2-1/2" if not engine.in_check(self.pos) else ("0-1" if self.pos.side == 0 else "1-0")
                self._publish(status="game over " + result)
                self.hw.leds([ORANGE if engine.in_check(self.pos) else BLUE] * 64)
                return result
            human = (self.pos.side == 0) == self.human_white
            if human:
                self._publish(status="your move")
                m = self._human_move()
            else:
                m = self._engine_move()
            self.moves.append(engine.lan(self.pos, m))
            self.pos = engine.make(self.pos, m)
            self.state["last"] = m  # shown by the next _publish (your move / thinking / game over)
