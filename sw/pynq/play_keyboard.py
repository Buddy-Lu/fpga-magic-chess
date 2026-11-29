"""Human vs FPGA before the physical board exists: moves are typed, the PL searches, HDMI shows the game.

    sudo python3 play_keyboard.py [white|black] [max depth]

Moves are typed as from-square to-square (e2e4, e1g1 to castle, e7e8n to underpromote).
"""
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
        legal = {engine.uci(m): m for m in engine.legal_moves(self.pos)}
        while True:
            try:
                s = input("your move: ").strip().lower()
            except EOFError:
                s = "quit"
            if s == "quit":
                raise SystemExit
            if s == "resign":
                raise game.Resign
            m = legal.get(s) or legal.get(s + "q")
            if m:
                return m
            print("not legal here. Legal:", " ".join(sorted(legal)))

    def _engine_move(self):
        m = super()._engine_move()
        s = self.state
        say("%s plays %s   depth %d, eval %+.2f for white, PL %.1f M nodes/s, ARM %.2f M nodes/s" % (
            game.label(self.players[self.pos.side]), engine.san(self.pos, m), s["depth"], s["score"] / 100,
            s["hw_nps"] / 1e6, s["sw_nps"] / 1e6))
        return m


if __name__ == "__main__":
    from hdmi import HdmiOut

    white = not (len(sys.argv) > 1 and sys.argv[1].startswith("b"))
    depth = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    hw = NoBoard("/home/xilinx/magic_chess/magic_chess.bit" if len(sys.argv) < 4 else sys.argv[3])
    print("You play %s. Type moves like e2e4; resign, or quit to stop." % ("white" if white else "black"))
    result = Keyboard(hw, human_white=white, max_depth=depth, show=HdmiOut(hw.ol)).play()
    print("Game over:", result)
    input("Enter to switch the screen off ")
