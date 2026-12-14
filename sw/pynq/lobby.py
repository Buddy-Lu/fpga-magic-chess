"""Lobby: play the FPGA at a chosen level, or watch two levels play each other; every game is kept.

    sudo python3 lobby.py [bitfile]

Keys in the serial / SSH terminal: up / down (or w / s), Enter, q to go back, 1-9 to pick directly.
A USB keyboard and mouse on the PYNQ work too: arrows, Enter, Esc, click an item, wheel, right click
to go back. Moves are typed during a game (e2e4, resign) or made with the mouse / arrows; Esc or a
right click leaves a game. Games are appended to games.jsonl next to the bitfile.
"""
import contextlib
import json
import os
import random
import select
import sys
import time

from chess_hw import ABORT, CTRL
from game import LEVELS, Game, label
from play_keyboard import Keyboard, NoBoard, say

MENU = ["Play on board", "Two players", "Play vs FPGA", "AI vs AI", "Board test", "History & stats", "Quit"]
ALIAS = {"w": "up", "k": "up", "s": "down", "j": "down", "q": "back"}


class Watch(Keyboard):
    """FPGA vs FPGA: both sides are levels, with a pause before each move so it can be followed."""

    delay_s = 1.0

    def _engine_move(self):
        end = time.monotonic() + self.delay_s
        while time.monotonic() < end:
            Game.idle(self)  # Esc / right click leaves
        return super()._engine_move()


def load(path):
    try:
        with open(path) as f:
            return [json.loads(line) for line in f if line.strip()]
    except FileNotFoundError:
        return []


def save(path, record):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(record) + "\n")


def stats(records):
    """Totals, and the human's wins / draws / losses against each level (in LEVELS order)."""
    order = {label(lv): i for i, lv in enumerate(LEVELS)}
    vs = {}
    for r in records:
        if r["mode"] != "vs FPGA":
            continue
        you_white = r["white"] == "You"
        level = r["black"] if you_white else r["white"]
        won = {"1-0": 1, "0-1": -1}.get(r["result"], 0) * (1 if you_white else -1)
        vs.setdefault(level, [0, 0, 0])[1 - won] += 1
    beaten = [lv for lv, (w, _, _) in vs.items() if w]
    nps = [r["hw_nps_avg"] for r in records if r.get("hw_nps_avg")]
    return dict(games=len(records), ai=sum(r["mode"] == "AI vs AI" for r in records),
                nps=sum(nps) / len(nps) if nps else 0,
                best=max(beaten, key=lambda lv: order.get(lv, -1)) if beaten else None,
                vs=dict(sorted(vs.items(), key=lambda kv: order.get(kv[0], 99))))


def key():
    """One key press: 'up', 'down', 'enter', 'back', or the character typed."""
    import termios
    import tty

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        c = os.read(fd, 1)
        if c == b"\x1b":  # arrow keys arrive as ESC [ A / ESC [ B; ESC alone means back
            if not select.select([fd], [], [], 0.05)[0]:
                return "back"
            c = os.read(fd, 2)[-1:]
            return {b"A": "up", b"B": "down"}.get(c, "")
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    if c == b"\x03":
        raise KeyboardInterrupt
    c = c.decode(errors="ignore").lower()
    return {"\r": "enter", "\n": "enter", "\x7f": "back", "\x08": "back"}.get(c, ALIAS.get(c, c))


def _pending():
    return _tty() and bool(select.select([sys.stdin], [], [], 0)[0])


def _tty():
    return os.name == "posix" and sys.stdin.isatty()  # Windows calls NUL a tty


@contextlib.contextmanager
def cbreak():
    """Terminal keys arrive one at a time (not per line) while menus wait for them."""
    if not _tty():
        yield
        return
    import termios
    import tty

    old = termios.tcgetattr(sys.stdin)
    tty.setcbreak(sys.stdin)
    try:
        yield
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)


def wait(inp):
    """Next key name (see key()) from the terminal or the USB keyboard, or a USB mouse event tuple."""
    while True:
        ev = inp.get(0.05) if inp else None
        if ev:
            return ALIAS.get(ev[1], ev[1]) if ev[0] == "key" else ev
        if not inp or _pending():  # without USB input, block on the terminal as before
            return key()


def menu(show, view, crumbs, items, sel=0, inp=None):
    """Index of the chosen item, or None for back. Keys typed while the screen redraws are all applied."""
    with cbreak():
        while True:
            v = dict(view, crumbs=crumbs, items=items, sel=sel)
            show(v)
            say("\n" + " > ".join(crumbs))
            for i, it in enumerate(items):
                say("  %s %d. %s" % (">" if i == sel else " ", i + 1, it))
            while True:
                k = wait(inp)
                if isinstance(k, tuple):  # mouse
                    if k[0] == "click":
                        from hdmi import menu_at

                        i = menu_at(v, k[1], k[2])
                        if i is not None:
                            return i
                    k = {"rclick": "back", "wheel": "up" if k[-1] < 0 else "down"}.get(k[0], "")
                if k == "up":
                    sel = (sel - 1) % len(items)
                elif k == "down":
                    sel = (sel + 1) % len(items)
                elif k == "enter":
                    return sel
                elif k == "back":
                    return None
                elif k.isdigit() and 1 <= int(k) <= len(items):
                    return int(k) - 1
                if not (_pending() or inp and inp.pending()):
                    break


def board_test(hw, show, inp, walk_s=0.12):
    """bringup.py's check inside the lobby: one white LED walks a1..h8, then every square whose reed
    sees a piece glows green (and shows a pawn on the screen) until Esc / right click / Ctrl-C."""
    import engine

    def leave():
        while inp:
            ev = inp.get()
            if not ev:
                return False
            if ev == ("key", "back") or ev[0] == "rclick":
                return True
        return False

    def screen(occ):
        p = engine.Pos()
        p.bb[0] = occ
        show(dict(pos=p, status="board test", flip=False, players=("Board", "Board"), humans=(True, True)))

    screen(0)
    for sq in range(64):
        hw.leds([0x404040 if i == sq else 0 for i in range(64)])
        end = time.monotonic() + walk_s
        while time.monotonic() < end:
            if leave():
                return
            time.sleep(0.02)
    last = None
    while not leave():
        occ = hw.occupancy()
        if occ != last:
            last = occ
            hw.leds([0x004000 if occ >> sq & 1 else 0 for sq in range(64)])
            screen(occ)
        time.sleep(0.02)


def level_items():
    return ["%-9s %s" % (lv["name"], "≈%d Elo" % lv["elo"] if lv["elo"] else "full strength") for lv in LEVELS]


def main():
    from hdmi import HdmiOut
    from usb_input import Input

    bitfile = sys.argv[1] if len(sys.argv) > 1 else "/home/xilinx/magic_chess/magic_chess.bit"
    path = os.path.join(os.path.dirname(os.path.abspath(bitfile)), "games.jsonl")
    hw = NoBoard(bitfile)
    out = HdmiOut(hw.ol)
    inp = Input(out)
    while True:
        records = load(path)
        view = dict(stats=stats(records), recent=records[::-1][:12])
        i = menu(out.lobby, view, ["Lobby"], MENU, inp=inp)
        if i is None:  # back on the top menu stays here; only Quit leaves
            continue
        if MENU[i] == "Quit":
            return
        if MENU[i] == "Board test":
            say("Board test: put pieces on the board, each square glows green. Esc or Ctrl-C to go back.")
            hw.live = True
            try:
                board_test(hw, out, inp)
            except KeyboardInterrupt:
                pass
            finally:
                hw.leds([0] * 64)
                hw.live = False
            continue
        if MENU[i] == "History & stats":
            rows = ["%s  %s vs %s  %s  %s" % (r["date"][5:], r["white"], r["black"], r["result"], r["reason"])
                    for r in records[::-1]] or ["No games yet"]
            menu(out.lobby, view, ["Lobby", "History"], rows, inp=inp)
            continue
        if MENU[i] in ("Play on board", "Play vs FPGA"):
            board = MENU[i] == "Play on board"
            crumb = "Board" if board else "Play"
            c = menu(out.lobby, view, ["Lobby", crumb, "Your colour"], ["White", "Black", "Random"], inp=inp)
            if c is None:
                continue
            lv = menu(out.lobby, view, ["Lobby", crumb, "Level"], level_items(), 2, inp=inp)
            if lv is None:
                continue
            you_white = c == 0 or (c == 2 and random.random() < 0.5)
            players = (None, LEVELS[lv]) if you_white else (LEVELS[lv], None)
            hw.live = board  # reeds + LEDs for a board game, the typed board otherwise
            log = None
            if board:  # every reed change, to find moves that were not picked up
                log = open(os.path.join(os.path.dirname(path), "board.log"), "a")
                log.write("\n=== %s  you (%s) vs %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"),
                                                      "white" if you_white else "black", LEVELS[lv]["name"]))
            g = (Game if board else Keyboard)(hw, white=players[0], black=players[1], show=out, inp=inp, log=log)
            say("You play %s against %s. %s" % (
                "white" if you_white else "black", label(LEVELS[lv]),
                "Set up the pieces on the board; Ctrl-C or Esc stops the game." if board
                else "Type moves like e2e4 or use the mouse, or resign."))
        elif MENU[i] == "Two players":  # two people on the physical board; the FPGA only judges the moves
            hw.live = True
            g = Game(hw, two_players=True, show=out, inp=inp,
                     log=open(os.path.join(os.path.dirname(path), "board.log"), "a"))
            g.log.write("\n=== %s  two players\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
            say("Two players on the board. Set up the pieces; Ctrl-C or Esc stops the game.")
        else:
            w = menu(out.lobby, view, ["Lobby", "AI vs AI", "White"], level_items(), 2, inp=inp)
            if w is None:
                continue
            b = menu(out.lobby, view, ["Lobby", "AI vs AI", label(LEVELS[w]) + " vs", "Black"], level_items(), 3, inp=inp)
            if b is None:
                continue
            g = Watch(hw, white=LEVELS[w], black=LEVELS[b], show=out, inp=inp)
            say("%s vs %s. Ctrl-C or Esc stops the game." % (label(LEVELS[w]), label(LEVELS[b])))
        try:
            result = g.play()
        except KeyboardInterrupt:  # an unfinished game is not recorded
            hw.mmio.write(CTRL, ABORT)  # a PL search may still be running; START is ignored while busy
            g._note("stopped")
            print("\nstopped")
            continue
        finally:
            if hw.live:
                hw.leds([0] * 64)
                hw.live = False
            if g.log:
                g.log.close()
        save(path, g.record)
        print("Game over: %s (%s). Any key or click for the lobby." % (result, g.record["reason"]))
        inp.clear()
        with cbreak():
            wait(inp)


if __name__ == "__main__":
    main()
