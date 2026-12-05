"""Human vs FPGA on the physical board.

    from chess_hw import ChessHW
    from game import Game
    Game(ChessHW("magic_chess.bit")).play()

The reeds only report which squares are occupied, so a human move is recognised
by comparing the board with the occupancy each legal move would produce.
"""
import random
import time
from collections import Counter

import effects
import engine
from engine import INF, MATE

RED, GREEN, BLUE, ORANGE, DIM_GREEN = 0xFF0000, 0x00FF00, 0x0000FF, 0xFF6000, 0x003000

SETTLE_S = 0.3    # board must be still this long before a move is accepted
ILLEGAL_S = 3.0   # still but matching no legal move for this long -> red warning
POLL_S = 0.02
MAX_PLIES = 400   # safety net for engine vs engine games
ANALYSE_DEPTH, ANALYSE_S = 4, 0.8  # search that labels a human's move (brilliant ... blunder)
FX_STEP_S = 0.033                  # one step of an LED show when the screen does not pace it

# Playing strength: search depth and time, then a random pick among the moves within `noise`
# centipawns of the best one, and now and then (`blunder`) any legal move.
# ponytail: the Elo labels are estimates; calibrate with sw/c/uci.c + fastchess against Stockfish's UCI_Elo.
LEVELS = [
    dict(name="Beginner", elo=400, depth=1, budget_s=0.2, noise=250, blunder=0.15),
    dict(name="Casual", elo=800, depth=2, budget_s=0.3, noise=120, blunder=0.05),
    dict(name="Club", elo=1200, depth=3, budget_s=0.5, noise=50, blunder=0.0),
    dict(name="Strong", elo=1600, depth=5, budget_s=1.5, noise=15, blunder=0.0),
    dict(name="Expert", elo=2000, depth=8, budget_s=3.0, noise=0, blunder=0.0),
    dict(name="Max", elo=0, depth=16, budget_s=5.0, noise=0, blunder=0.0),
]


def label(level):
    """'You' for a human, else 'Club ≈1200' / 'Max'."""
    if level is None:
        return "You"
    return level["name"] + (" ≈%d" % level["elo"] if level["elo"] else "")


class Resign(Exception):
    """Raised by a human move source to resign."""


def insufficient(p):
    """Neither side can mate: no pawns, rooks or queens, at most one knight or bishop on the board."""
    if any(p.bb[i] | p.bb[i + 6] for i in (0, 3, 4)):
        return False
    return bin(p.bb[1] | p.bb[2] | p.bb[7] | p.bb[8]).count("1") <= 1


def choose(info, level, legal, rng=random):
    """The move a level plays from think()'s result."""
    if level["blunder"] and rng.random() < level["blunder"]:
        return rng.choice(legal)
    best, scores = info["best"], info["scores"]
    top = scores[best]
    if not level["noise"] or top > MATE - 100:  # a mate is always played
        return best
    ok = [m for m in legal if scores.get(m, -INF) >= top - level["noise"]]
    return rng.choices(ok, [1 + scores[m] - top + level["noise"] for m in ok])[0]  # nearer the best = likelier


def _shift(x, d):
    """Move a mate score d plies away from the root (PL counts plies from its own root)."""
    if MATE - 100 < x <= MATE:
        return x - d
    if -MATE <= x < -MATE + 100:
        return x + d
    return x


def root_search(hw, pos, depth, moves, deadline=None, exact=False, reps=None):
    """PS handles the root, the PL searches each subtree (depth - 1 plies).

    Returns (score, best, nodes, pl_seconds, {move: score}), or None if the deadline aborted it.
    With the TT, null move and LMR off this gives the same score as engine.search(pos, depth).
    exact: search every move with the full window, so every score is a value and not just a bound.

    Without exact, every move after the first is searched with a zero window around alpha (PVS):
    it only has to show that it is no better. Only a move that is better gets a second, full search.
    A move that is no better scores alpha, as it did with the open window before.

    reps: {Zobrist hash: times seen} of the game so far. A move back to a position that has
    already been on the board scores 0 (a draw) without a search, as engines usually do: a side
    that is ahead then does not walk into a repetition, and one that is behind can aim for it.
    The PL search itself does not see the game history.
    """
    alpha, best, nodes, secs, scores = -INF, 0, 0, 0.0, {}
    first = True

    def child_search(child, lo, hi):
        nonlocal nodes, secs
        r = hw.search(child, depth - 1, lo, hi, deadline=deadline)  # depth 0 = quiescence
        nodes += r["nodes"]
        secs += r["seconds"]
        return None if r["aborted"] else -_shift(r["score"], 1)

    for m in moves:
        child = engine.make(pos, m)
        nodes += 1
        if reps and reps.get(engine.hash_of(child)):
            s = 0
        elif exact:
            s = child_search(child, -INF, INF)
        else:
            beta = _shift(-alpha, -1)
            s = None if first else child_search(child, beta - 1, beta)
            if first or (s is not None and s > alpha):  # first searched move, or it beat the zero window
                s = child_search(child, -INF, beta)
            first = False
        if s is None:
            return None
        scores[m] = s
        if s > alpha:
            alpha, best = s, m
    return alpha, best, nodes, secs, scores


def think(hw, pos, max_depth=16, budget_s=5.0, on_depth=None, exact=False, reps=None):
    """Iterative deepening at the root; the previous iteration orders the root moves.

    The PL search is aborted at the deadline and the last finished iteration is played.
    on_depth(info) is called after every finished iteration (progress display).
    reps: the game's position counts, see root_search.
    """
    moves, deadline, info = engine.legal_moves(pos), time.monotonic() + budget_s, None
    for depth in range(1, min(max_depth, 16) + 1):  # PL subtrees are 1..15 plies
        r = root_search(hw, pos, depth, moves, deadline if info else None, exact, reps)
        if r is None:
            break
        score, best, nodes, secs, scores = r
        info = dict(depth=depth, score=score, best=best, nodes=nodes, pl_seconds=secs, scores=scores)
        if on_depth:
            on_depth(info)
        moves.sort(key=lambda m: -scores[m])
        if abs(score) > MATE - 100 or time.monotonic() > deadline:
            break
    return info


def diff(occ, ref):
    """Squares where occupancy occ differs from ref: '+e4' occupied only in occ, '-e2' only in ref."""
    return " ".join(("+" if occ >> sq & 1 else "-") + engine._sq(sq) for sq in range(64) if (occ ^ ref) >> sq & 1)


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
    """white / black: None for a human, else one of LEVELS. two_players: both sides are people on the
    board (white and black stay None). Without any of these, the old interface: a human (white if
    human_white) against the full engine limited by max_depth and budget_s."""

    def __init__(self, hw, human_white=True, max_depth=16, budget_s=5.0, show=None, compare_sw=True,
                 white=None, black=None, rng=None, inp=None, log=None, two_players=False):
        if white is None and black is None and not two_players:
            full = dict(name="FPGA", elo=0, depth=max_depth, budget_s=budget_s, noise=0, blunder=0.0)
            white, black = (None, full) if human_white else (full, None)
        self.hw, self.players = hw, (white, black)
        self.human_white = white is None
        self.show = show or (lambda state: None)
        self.inp = inp  # usb_input.Input: USB keyboard and mouse, or None
        self.log, self._logged, self._t0 = log, None, time.monotonic()  # board log (text file) or None
        self.compare_sw = compare_sw
        self.rng = rng or random.Random()
        self.pos = engine.fen()
        self.moves = []  # game so far in standard algebraic notation, for the screen
        self.labels = []  # effects.LABELS name (or None) of every move
        self._info = None  # (position, think() result, exact) of the engine's last search
        self.uci = []
        self.reps, self.halfmove = Counter([engine.hash_of(self.pos)]), 0
        self.nps, self.max_depth_seen = [], 0
        self.record = None
        self.state = dict(pos=self.pos, last=0, score=0, depth=0, nodes=0, hw_nps=0, sw_nps=0, status="setup",
                          moves=self.moves, labels=self.labels, badge=None,
                          flip=black is None and white is not None, check=False,
                          players=("White", "Black") if two_players else (label(white), label(black)),
                          humans=(white is None, black is None))
        self._shown = 0.0

    def idle(self):
        """Wait a moment. Esc or a right click on the USB keyboard / mouse leaves the game, like Ctrl-C."""
        while self.inp:
            ev = self.inp.get()
            if not ev:
                break
            if ev == ("key", "back") or ev[0] == "rclick":
                raise KeyboardInterrupt
        time.sleep(POLL_S)

    def _publish(self, **kw):
        self.state.update(pos=self.pos, check=engine.in_check(self.pos), **kw)
        self.show(self.state)
        self._shown = time.monotonic()

    def _ui(self, **kw):
        """Selection, keyboard cursor or promotion picker changed: redraw just that if the screen can."""
        self.state.update(kw)
        getattr(self.show, "update", self.show)(self.state)

    def _promote(self, moves):
        """The player's choice among the promotions of one pawn move (queen first), or None for Esc /
        right click. Without a USB keyboard or mouse it is the queen, as before."""
        if not (self.inp and self.inp.connected()):
            return moves[0]
        by = {m >> 12: m for m in moves}
        order = (4, 3, 2, 1)  # Q R B N, as hdmi.PROMO shows them
        chosen = 0
        self.inp.clear()
        while True:
            self._ui(promo=(self.pos.side, chosen))
            ev = None
            while not ev:
                ev = self.inp.get(0.05)
            pick = None
            if ev[0] == "key":
                k = ev[1]
                if k in ("left", "up", "right", "down"):
                    chosen = (chosen + (1 if k in ("right", "down") else -1)) % 4
                elif k == "enter":
                    pick = chosen
                elif len(k) == 1 and k in "qrbn":
                    pick = "qrbn".index(k)
                elif k == "back":
                    break
            elif ev[0] == "click":
                from hdmi import promo_at

                pick = promo_at(ev[1], ev[2])
            elif ev[0] == "rclick":
                break
            if pick is not None:
                self._ui(promo=None)
                return by[order[pick]]
        self._ui(promo=None)
        return None

    def _occ(self, phase):
        """Read the reeds. With a board log, every change is written with how the board differs from
        the position (+e4 = a piece the position does not have there, -e2 = a missing piece), so a
        flickering or dead reed shows up as a square that keeps coming and going or never appears."""
        occ = self.hw.occupancy()
        if self.log and occ != self._logged:
            self._logged = occ
            self._note("%-7s %s" % (phase, diff(occ, self.pos.occ()) or "= position"))
        return occ

    def _note(self, text):
        if self.log:
            self.log.write("%8.3f  %s\n" % (time.monotonic() - self._t0, text))
            self.log.flush()

    def _wait_board(self, want, colours):
        """Block until the board shows occupancy `want`; wrong squares glow red."""
        while True:
            occ = self._occ("setup")
            if occ == want:
                return
            self.hw.leds([RED if (occ ^ want) >> sq & 1 else colours[sq] for sq in range(64)])
            self.idle()

    def _human_move(self):
        cand, base = candidates(self.pos), self.pos.occ()
        legal = engine.legal_moves(self.pos)
        # Every square a move changes or passes through: from, to (also for a capture, whose victim
        # is lifted first), the rook of a castling move, the pawn taken en passant.
        final = {m: engine.make(self.pos, m).occ() for m in legal}
        span = {m: base ^ final[m] | 1 << (m & 63) | 1 << (m >> 6 & 63) for m in legal}
        king = (self.pos.bb[self.pos.side * 6 + 5]).bit_length() - 1
        last, since, touched, ask, warned, guided = None, time.monotonic(), 0, [], None, None
        while True:
            occ = self._occ("you")
            now = time.monotonic()
            if occ != last:
                last, since = occ, now
            still = now - since
            lifted = base & ~occ
            # Every piece back where it was: the turn starts over. Without this a piece of the other
            # side lifted and put back (a capture taken back, a touched piece, a reed that misread)
            # would stay "seen empty", and merely lifting a piece that can take it would count as
            # that capture after SETTLE_S.
            touched = touched | lifted if occ != base else 0
            if occ in cand and still >= SETTLE_S:
                m = pick(cand[occ], touched, base)
                if m is not None:
                    # The reeds cannot tell a queen from a knight: ask on screen for a promotion.
                    promos = sorted((x for x in cand[occ] if x & 0xFFF == m & 0xFFF), key=lambda x: -(x >> 12))
                    return (self._promote(promos) or m) if len(promos) > 1 else m
                # A piece is off the board and it could have captured. If nothing happens for a
                # while, ask which piece was taken: the candidates glow orange until the player
                # lifts and replaces the piece on the capture square.
                if still >= ILLEGAL_S:
                    if not ask:
                        self._note("capture unclear: lift and put back the piece on the orange square")
                    ask, touched = cand[occ], 0
            leds = [0] * 64
            if engine.in_check(self.pos):
                leds[king] = ORANGE
            one_up = occ | lifted == base and bin(lifted).count("1") == 1
            if one_up:  # one piece in the air: show where it can go
                sq = lifted.bit_length() - 1
                for m in legal:
                    if m & 63 == sq:
                        leds[m >> 6 & 63] = DIM_GREEN
            # A move half carried out (both pieces of a capture in the air, the king castled before
            # the rook, an en passant pawn moved before the taken one is lifted): show the rest of it
            # at once in the colours of the FPGA's moves, blue = lift a piece here, green = put one here.
            # A board that is already a whole legal move is left to the code above.
            rest = []
            if not one_up and occ != base and occ not in cand:
                rest = [m for m in legal if not (occ ^ base) & ~span[m]]
            if ask and occ in cand:  # the capture question goes over the green hints, which stay on the rest
                for m in ask:
                    leds[m >> 6 & 63] = ORANGE
            elif rest:
                for m in rest:
                    todo = (occ ^ final[m]) & span[m]
                    for sq in range(64):
                        if todo >> sq & 1:
                            leds[sq] = GREEN if final[m] >> sq & 1 else BLUE
                if guided != occ:
                    guided = occ
                    self._note("half done: %s, to do %s" % (" ".join(engine.uci(m) for m in rest),
                                                            diff(final[rest[0]], occ)))
            elif not one_up and occ != base and still >= ILLEGAL_S:  # not a legal move: blink what differs
                if warned != occ:
                    warned = occ
                    self._note("no legal move matches this board for %.1f s (blinking red)" % still)
                if int(now * 2) & 1:
                    for sq in range(64):
                        if (occ ^ base) >> sq & 1:
                            leds[sq] = RED
            self.hw.leds(leds)
            self.idle()

    def _engine_move(self):
        level = self.players[self.pos.side]
        white = (lambda s: s) if self.pos.side == 0 else (lambda s: -s)  # mover's score -> white's point of view

        def progress(i):  # the first iterations take milliseconds: do not redraw the screen for each
            if time.monotonic() - self._shown > 0.3:
                self._publish(depth=i["depth"], score=white(i["score"]), nodes=i["nodes"])

        self._publish(status="thinking", depth=0)
        info = think(self.hw, self.pos, level["depth"], level["budget_s"], progress, exact=level["noise"] > 0,
                     reps=self.reps)
        m = choose(info, level, engine.legal_moves(self.pos), self.rng)
        self._info = (self.pos, info, level["noise"] > 0)  # labels the move without another search
        hw_nps = info["nodes"] / info["pl_seconds"] if info["pl_seconds"] else 0
        if hw_nps:
            self.nps.append(hw_nps)
        self.max_depth_seen = max(self.max_depth_seen, info["depth"])
        leds = [0] * 64
        leds[m & 63], leds[m >> 6 & 63] = BLUE, GREEN
        self.hw.leds(leds)  # the move goes out before the ARM benchmark below, which can take a second
        self._publish(status="move the engine's piece", last=m, score=white(info["scores"].get(m, info["score"])),
                      depth=info["depth"], nodes=info["nodes"], hw_nps=hw_nps)
        if self.compare_sw:  # same position on the ARM core, for the speed-up figure
            t = time.perf_counter()
            _, _, n = engine.search(self.pos, min(info["depth"], 5))
            self._publish(sw_nps=n / max(time.perf_counter() - t, 1e-9))
        after = engine.make(self.pos, m)
        self._note("FPGA plays %s; the board must become: %s" % (engine.uci(m), diff(after.occ(), self.pos.occ())))
        # Wait for the human to carry out the move. While pieces are in the air the board differs
        # anyway, so only a board that stays still and wrong for ILLEGAL_S blinks the squares that do
        # not match red: a piece missing or extra there, or a reed that does not see its piece.
        last, since, warned = None, time.monotonic(), None
        while True:
            occ = self._occ("fpga")
            if occ == after.occ():
                return m
            now = time.monotonic()
            if occ != last:
                last, since = occ, now
            shown = leds
            if now - since >= ILLEGAL_S:
                if warned != occ:
                    warned = occ
                    self._note("board does not match the FPGA's move for %.1f s, wrong squares: %s (blinking red)"
                               % (now - since, diff(occ, after.occ())))
                if int(now * 2) & 1:
                    shown = [RED if (occ ^ after.occ()) >> sq & 1 else c for sq, c in enumerate(leds)]
            self.hw.leds(shown)
            self.idle()

    def _over(self):
        """(result, reason) if the game has ended in self.pos, else None."""
        if not engine.legal_moves(self.pos):
            if engine.in_check(self.pos):
                return ("0-1" if self.pos.side == 0 else "1-0"), "checkmate"
            return "1/2-1/2", "stalemate"
        if self.reps[engine.hash_of(self.pos)] >= 3:
            return "1/2-1/2", "repetition"
        if self.halfmove >= 100:
            return "1/2-1/2", "50-move rule"
        if insufficient(self.pos):
            return "1/2-1/2", "insufficient material"
        if len(self.uci) >= MAX_PLIES:
            return "1/2-1/2", "move limit"
        return None

    def _apply(self, m):
        p = self.pos
        reset = p.bb[p.side * 6] >> (m & 63) & 1 or p.occ() >> (m >> 6 & 63) & 1  # pawn move or capture
        self.halfmove = 0 if reset else self.halfmove + 1
        self.moves.append(engine.san(p, m))
        self.uci.append(engine.uci(m))
        self._note("move %d: %s" % (len(self.uci), engine.uci(m)))
        self.pos = engine.make(p, m)
        self.reps[engine.hash_of(self.pos)] += 1
        self.state.update(last=m, badge=None)  # shown by the next _publish (your move / thinking / game over)
        if hasattr(self.show, "animate") and not self.state.pop("dropped", False):  # slide, unless dragged there
            done = dict(self.state, status="moved")  # last move in the normal highlight, not the LED colours
            self.show.animate(dict(done, pos=p), dict(done, pos=self.pos, check=engine.in_check(self.pos)), m)
        lab = self._judge(p, m)
        self.labels.append(lab)
        self._effects(p, m, lab)

    def _judge(self, p, m):
        """effects.LABELS name of move m in p: from the engine's own search for its moves, else from
        a short search of every move (about ANALYSE_S seconds)."""
        if self._info and self._info[0] is p:
            _, info, exact = self._info
        else:
            # _apply has already counted the position after m: judge p with the counts from before it.
            before = self.reps - Counter({engine.hash_of(self.pos): 1})
            info, exact = think(self.hw, p, ANALYSE_DEPTH, ANALYSE_S, exact=True, reps=before), True
        return effects.classify(p, m, info["scores"], exact) if info else None

    def _effects(self, p, m, lab):
        """Capture / castle / promotion flash, the label's badge popping up, a check pulse: on the
        screen and the LEDs together. The game-over show is in play()."""
        a, b = m & 63, m >> 6 & 63
        ev = effects.events(p, m, self.pos)
        moved = dict(self.state, pos=self.pos, check=engine.in_check(self.pos), status="moved")
        if ev & {"capture", "castle", "promotion"}:
            self._show_fx("flash", dict(moved, badge=None), [a, b], effects.led_frames("flash", [a, b]))
        self.state["badge"] = lab
        if lab:
            self._show_fx("pop", dict(moved, badge=lab), [b], effects.led_frames(lab, [b]))
        if "check" in ev and engine.legal_moves(self.pos):  # a mate gets the game-over show instead
            king = self.pos.bb[self.pos.side * 6 + 5].bit_length() - 1
            self._show_fx("check", dict(moved, badge=lab), [king], effects.led_frames("check", [king]))

    def _show_fx(self, name, state, squares, leds):
        """Screen effect `name` (if the screen has effects) with the LED frames beside it."""

        def tick():
            c = next(leds, None)
            if c is not None:
                self.hw.leds(c)

        fx = getattr(self.show, "effect", None)
        if fx and name:
            fx(name, state, tick, squares)
        if getattr(self.hw, "live", True):  # the LED frames the screen effect did not use up (NoBoard off: none)
            for c in leds:
                self.hw.leds(c)
                time.sleep(FX_STEP_S)

    def play(self):
        """Runs one game. Returns '1-0', '0-1' or '1/2-1/2'; self.record has the whole game."""
        t0 = time.monotonic()
        self.hw.clear_tt()
        self._publish(status="set up the pieces")
        self._wait_board(self.pos.occ(), [0] * 64)
        while True:
            over = self._over()
            if not over and self.players[self.pos.side] is None:
                self._publish(status="your move")
                try:
                    self._apply(self._human_move())
                    continue
                except Resign:
                    over = ("0-1" if self.pos.side == 0 else "1-0"), "resignation"
            elif not over:
                self._apply(self._engine_move())
                continue
            result, reason = over
            self._note("game over %s (%s)" % (result, reason))
            self._publish(status="game over " + result, reason=reason)
            w, b = self.players
            if result == "1/2-1/2":
                show, leds = None, "draw"
            else:  # a human who lost gets no confetti
                winner = self.players[0 if result == "1-0" else 1]
                lost = winner is not None and None in self.players
                show, leds = (None, "loss") if lost else ("confetti", "win")
            self._show_fx(show, self.state, [], effects.led_frames(leds, seed=len(self.uci)))
            self.hw.leds([ORANGE if engine.in_check(self.pos) else BLUE] * 64)
            self.record = dict(
                date=time.strftime("%Y-%m-%d %H:%M"),
                mode="AI vs AI" if w and b else "two players" if not (w or b) else "vs FPGA",
                white=self.state["players"][0], black=self.state["players"][1], result=result, reason=reason, moves=self.uci, labels=self.labels,
                plies=len(self.uci),
                seconds=round(time.monotonic() - t0, 1), depth_max=self.max_depth_seen,
                hw_nps_avg=round(sum(self.nps) / len(self.nps)) if self.nps else 0, hw_nps_max=round(max(self.nps, default=0)))
            return result
