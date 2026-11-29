"""Lobby: play the FPGA at a chosen level, or watch two levels play each other; every game is kept.

    sudo python3 lobby.py [bitfile]

Keys in the serial / SSH terminal: up / down (or w / s), Enter, q to go back, 1-9 to pick directly.
Moves are typed during a game (e2e4, resign). Games are appended to games.jsonl next to the bitfile.
"""
import json
import os
import random
import select
import sys
import time

from chess_hw import ABORT, CTRL
from game import LEVELS, Game, label
from play_keyboard import Keyboard, NoBoard, say

MENU = ["Play on board", "Play vs FPGA", "AI vs AI", "History & stats", "Quit"]


class Watch(Keyboard):
    """FPGA vs FPGA: both sides are levels, with a pause before each move so it can be followed."""

    delay_s = 1.0

    def _engine_move(self):
        time.sleep(self.delay_s)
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
    return {"\r": "enter", "\n": "enter", "w": "up", "k": "up", "s": "down", "j": "down",
            "q": "back", "\x7f": "back", "\x08": "back"}.get(c, c)


def _pending():
    return bool(select.select([sys.stdin], [], [], 0)[0])


def menu(show, view, crumbs, items, sel=0):
    """Index of the chosen item, or None for back. Keys typed while the screen redraws are all applied."""
    while True:
        show(dict(view, crumbs=crumbs, items=items, sel=sel))
        say("\n" + " > ".join(crumbs))
        for i, it in enumerate(items):
            say("  %s %d. %s" % (">" if i == sel else " ", i + 1, it))
        while True:
            k = key()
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
            if not _pending():
                break


def level_items():
    return ["%-9s %s" % (lv["name"], "≈%d Elo" % lv["elo"] if lv["elo"] else "full strength") for lv in LEVELS]


def main():
    from hdmi import HdmiOut

    bitfile = sys.argv[1] if len(sys.argv) > 1 else "/home/xilinx/magic_chess/magic_chess.bit"
    path = os.path.join(os.path.dirname(os.path.abspath(bitfile)), "games.jsonl")
    hw = NoBoard(bitfile)
    out = HdmiOut(hw.ol)
    while True:
        records = load(path)
        view = dict(stats=stats(records), recent=records[::-1][:12])
        i = menu(out.lobby, view, ["Lobby"], MENU)
        if i is None or MENU[i] == "Quit":
            return
        if MENU[i] == "History & stats":
            rows = ["%s  %s vs %s  %s  %s" % (r["date"][5:], r["white"], r["black"], r["result"], r["reason"])
                    for r in records[::-1]] or ["No games yet"]
            menu(out.lobby, view, ["Lobby", "History"], rows)
            continue
        if MENU[i] in ("Play on board", "Play vs FPGA"):
            board = MENU[i] == "Play on board"
            crumb = "Board" if board else "Play"
            c = menu(out.lobby, view, ["Lobby", crumb, "Your colour"], ["White", "Black", "Random"])
            if c is None:
                continue
            lv = menu(out.lobby, view, ["Lobby", crumb, "Level"], level_items(), 2)
            if lv is None:
                continue
            you_white = c == 0 or (c == 2 and random.random() < 0.5)
            players = (None, LEVELS[lv]) if you_white else (LEVELS[lv], None)
            hw.live = board  # reeds + LEDs for a board game, the typed board otherwise
            g = (Game if board else Keyboard)(hw, white=players[0], black=players[1], show=out)
            say("You play %s against %s. %s" % (
                "white" if you_white else "black", label(LEVELS[lv]),
                "Set up the pieces on the board; Ctrl-C stops the game." if board
                else "Type moves like e2e4, or resign."))
        else:
            w = menu(out.lobby, view, ["Lobby", "AI vs AI", "White"], level_items(), 2)
            if w is None:
                continue
            b = menu(out.lobby, view, ["Lobby", "AI vs AI", label(LEVELS[w]) + " vs", "Black"], level_items(), 3)
            if b is None:
                continue
            g = Watch(hw, white=LEVELS[w], black=LEVELS[b], show=out)
            say("%s vs %s. Ctrl-C stops the game." % (label(LEVELS[w]), label(LEVELS[b])))
        try:
            result = g.play()
        except KeyboardInterrupt:  # an unfinished game is not recorded
            hw.mmio.write(CTRL, ABORT)  # a PL search may still be running; START is ignored while busy
            print("\nstopped")
            continue
        finally:
            if hw.live:
                hw.leds([0] * 64)
                hw.live = False
        save(path, g.record)
        print("Game over: %s (%s). Any key for the lobby." % (result, g.record["reason"]))
        key()


if __name__ == "__main__":
    main()
