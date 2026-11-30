"""Human vs FPGA on the screen only: the PL searches, HDMI shows the game.

    sudo python3 play_keyboard.py [white|black] [max depth]

Moves are typed as from-square to-square (e2e4, e1g1 to castle, e7e8n to underpromote), or made
with a USB mouse / keyboard on the PYNQ (usb_input.py).
"""
import os
import select
import sys

import engine
import game
from chess_hw import ChessHW
from game import Game


def say(s):
    """print, with characters the terminal cannot show (the ≈ of the level names) replaced."""
    enc = sys.stdout.encoding or "ascii"
    print(s.replace("≈", "~").encode(enc, "replace").decode(enc))


class NoBoard(ChessHW):
    """The real PL search, but the reed matrix and LEDs are not used: the board is a variable.
    With live = True it is the plain ChessHW again (a game on the physical board)."""

    board = 0
    live = False

    def occupancy(self):
        return super().occupancy() if self.live else self.board

    def leds(self, colours):
        if self.live:
            super().leds(colours)


class Keyboard(Game):
    _again = False  # the button went down on the piece that was already picked up

    def _wait_board(self, want, colours):  # no pieces to set up
        self.hw.board = want

    def _publish(self, **kw):
        # "move the engine's piece" is for the physical board; here the move is made at once and slides in.
        if kw.get("status", self.state["status"]).startswith("move the engine"):
            self.state.update(pos=self.pos, **kw)
            return
        super()._publish(**kw)

    def idle(self):  # the engine's move is "carried out" at once
        if self.state["status"].startswith("move the engine"):
            self.hw.board = engine.make(self.pos, self.state["last"]).occ()

    def _human_move(self):
        """A move typed in the terminal, or with the USB mouse (drag the piece, or click it and then
        where it goes) or keyboard (arrows move the white frame, Enter picks up / puts down, Esc drops
        the piece)."""
        legal = engine.legal_moves(self.pos)
        if self.inp is None:
            while True:
                try:
                    s = input("your move: ")
                except EOFError:
                    s = None
                m = self._typed(s, legal)
                if m:
                    return m
        term = os.name == "posix" and sys.stdin.isatty()
        if term:
            print("your move: ", end="", flush=True)
        self.inp.clear()  # clicks made while the FPGA was thinking
        while True:
            if term and select.select([sys.stdin], [], [], 0)[0]:
                m = self._typed(sys.stdin.readline() or None, legal)
                if m:
                    self._drop()
                    return m
                print("your move: ", end="", flush=True)
            ev = self.inp.get(0.05)
            before = [self.state.get(k) for k in ("sel", "targets", "cur", "lift")]
            while ev:  # everything queued, then one redraw
                m = self._handle(ev, legal)
                if m:
                    self._drop()
                    return m
                ev = self.inp.get()
            if before != [self.state.get(k) for k in ("sel", "targets", "cur", "lift")]:
                self._ui()

    def _typed(self, s, legal):
        """The legal move typed as s (None at the end of input), else None."""
        s = "quit" if s is None else s.strip().lower()
        if s == "quit":
            raise SystemExit
        if s == "resign":
            raise game.Resign
        by = {engine.uci(m): m for m in legal}
        m = by.get(s) or by.get(s + "q")
        if not m:
            print("not legal here. Legal:", " ".join(sorted(by)))
        return m

    def _handle(self, ev, legal):
        """One USB event; the move once one is made. Only self.state changes, the caller redraws."""
        st = self.state
        if ev[0] in ("click", "release"):
            from hdmi import square_at

            st["cur"] = None  # the keyboard frame goes away while the mouse is used
            sq = square_at(ev[1], ev[2], st["flip"])
            if ev[0] == "release":  # end of a drag: drop on a legal square, else the piece goes back
                lift, st["lift"] = st.get("lift"), None
                if lift is None:
                    return None
                self._carry(None)
                if sq in st.get("targets", ()):
                    m = self._select(sq, legal)
                    st["dropped"] = bool(m)  # already where the player put it: no slide
                    return m
                if sq == lift and self._again:  # pressed and released on the picked-up piece: let go
                    st.update(sel=None, targets=())
                return None
            if sq is None:
                return None
            self._again = sq == st.get("sel")
            m = None if self._again else self._select(sq, legal)
            if m is None and st.get("sel") == sq:  # holding a piece: it follows the pointer until release
                st["lift"] = sq
                self._carry(next(i for i in range(12) if self.pos.bb[i] >> sq & 1))
            return m
        k = ev[1] if ev[0] == "key" else "back" if ev[0] == "rclick" else None
        if k in ("up", "down", "left", "right"):
            cur = st.get("cur")
            if cur is None:  # first arrow: the frame appears on the picked-up piece, or on the e-pawn
                cur = st.get("sel")
                st["cur"] = (12 if self.pos.side == 0 else 52) if cur is None else cur
            else:
                df, dr = {"left": (-1, 0), "right": (1, 0), "up": (0, 1), "down": (0, -1)}[k]
                if st["flip"]:
                    df, dr = -df, -dr
                st["cur"] = min(max((cur >> 3) + dr, 0), 7) * 8 + min(max((cur & 7) + df, 0), 7)
        elif k == "enter" and st.get("cur") is not None:
            return self._select(st["cur"], legal)
        elif k == "back":
            if st.get("sel") is None:
                raise KeyboardInterrupt  # Esc with nothing picked up leaves the game
            self._drop()
        return None

    def _drop(self):
        """Nothing picked up or dragged any more."""
        self.state.update(sel=None, targets=(), lift=None)
        self._carry(None)

    def _carry(self, piece):
        if hasattr(self.show, "carry"):
            self.show.carry(piece)

    def _select(self, sq, legal):
        """Square sq clicked: pick up a piece, put the picked-up one down, or let go. A move or None."""
        st = self.state
        sel = st.get("sel")
        to = [m for m in legal if m & 63 == sel and m >> 6 & 63 == sq] if sel is not None else []
        if to:
            m = to[0] if len(to) == 1 else self._promote(sorted(to, key=lambda m: -(m >> 12)))
            st.update(sel=None, targets=())
            return m  # None if the promotion picker was left with Esc
        dests = sorted({m >> 6 & 63 for m in legal if m & 63 == sq})
        if dests and sq != sel:
            st.update(sel=sq, targets=tuple(dests))
        else:
            st.update(sel=None, targets=())
        return None

    def _engine_move(self):
        m = super()._engine_move()
        s = self.state
        say("%s plays %s   depth %d, eval %+.2f for white, PL %.1f M nodes/s, ARM %.2f M nodes/s" % (
            game.label(self.players[self.pos.side]), engine.san(self.pos, m), s["depth"], s["score"] / 100,
            s["hw_nps"] / 1e6, s["sw_nps"] / 1e6))
        return m


if __name__ == "__main__":
    from hdmi import HdmiOut
    from usb_input import Input

    white = not (len(sys.argv) > 1 and sys.argv[1].startswith("b"))
    depth = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    hw = NoBoard("/home/xilinx/magic_chess/magic_chess.bit" if len(sys.argv) < 4 else sys.argv[3])
    print("You play %s. Type moves like e2e4 or use the mouse; resign, or quit to stop." % ("white" if white else "black"))
    out = HdmiOut(hw.ol)
    result = Keyboard(hw, human_white=white, max_depth=depth, show=out, inp=Input(out)).play()
    print("Game over:", result)
    input("Enter to switch the screen off ")
