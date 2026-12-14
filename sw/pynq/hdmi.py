"""HDMI screen: board with player bars and evaluation bar, move list, engine card; the lobby; piece slides.

draw(state) returns a 720x1280x3 uint8 RGB array and runs anywhere PIL is installed. Text alignment,
outlines and frames are done by hand because PYNQ v2.5 ships Pillow 5.1, which has none of them.
HdmiOut pushes frames to the screen on the PYNQ: Game(hw, show=HdmiOut(hw.ol)).

    python hdmi.py preview.png [lobby.png]     renders sample frames on a PC (needs the engine library)

Writing a whole frame to the VDMA takes about 0.5 s on the board, so a piece slide only rewrites the
squares the piece passes over (slide() yields those rectangles, HdmiOut.animate writes them).
Pieces: the cburnett set (Colin M. L. Burnett, CC BY-SA 3.0), pieces/*.png, 76 px.
"""
import atexit
import math
import os
import random
import time
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from effects import LABELS

W, H, SQ = 1280, 720, 76
X0, Y0 = 72, 56            # board, 608 px; player bars above and below it
BX, BW = 44, 18            # evaluation bar left of the board
PX, PW = 712, 544          # right-hand panel
HERE = os.path.dirname(os.path.abspath(__file__))

BG, PANEL, ROW, ROW2, LINE = (48, 46, 43), (38, 36, 33), (43, 41, 38), (33, 31, 29), (60, 58, 55)
TEXT, DIM, FAINT = (255, 255, 255), (195, 194, 193), (139, 137, 135)
LIGHT, DARK = (235, 236, 208), (115, 149, 82)
LIGHT_HI, DARK_HI = (245, 246, 130), (185, 202, 67)    # last move
CHECK = (235, 97, 80)
ACCENT = (129, 182, 76)                                 # green buttons
YELLOW, PINK = (247, 199, 72), (235, 97, 80)
# The engine's pending move uses the colours of the LEDs on the board: pick up blue, put down green.
BLUE, GREEN = (61, 90, 254), (0, 200, 110)
PURPLE = (214, 40, 170)    # a dead reed: game.PURPLE on the LEDs
INK = (17, 17, 17)
# Bytes of one pixel in the VDMA frame buffer, lowest first. rgb2dvi takes the 24-bit word as
# {R, B, G}, so memory order is G, B, R. If two colours are swapped on the screen, permute this.
CHANNEL_ORDER = (1, 2, 0)
MATE = 30000               # engine.MATE (not imported: draw() must work without the C library)
VALUE = (1, 3, 3, 5, 9, 0)
START = (8, 2, 2, 2, 1, 1)


@lru_cache(None)
def _font(size, mono=False, bold=True):
    name = "DejaVuSansMono-Bold.ttf" if mono else "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for d in (os.environ.get("FONT_DIR", ""), "/usr/share/fonts/truetype/dejavu/"):
        if d and os.path.exists(os.path.join(d, name)):
            return ImageFont.truetype(os.path.join(d, name), size)
    import matplotlib  # not a Debian/Ubuntu image: matplotlib ships the same fonts

    return ImageFont.truetype(os.path.join(matplotlib.get_data_path(), "fonts", "ttf", name), size)


def _width(s, font):
    return font.getlength(s) if hasattr(font, "getlength") else font.getsize(s)[0]


def _text(d, xy, s, font, fill, anchor="la"):
    """d.text with Pillow 8's anchors: l/m/r, then a (ascender) / m (middle) / d (descender)."""
    asc, desc = font.getmetrics()
    x = xy[0] - {"l": 0, "m": _width(s, font) / 2, "r": _width(s, font)}[anchor[0]]
    y = xy[1] - {"a": 0, "m": (asc + desc) / 2, "d": asc + desc}[anchor[1]]
    d.text((int(round(x)), int(round(y))), s, font=font, fill=fill)


def _round(d, x0, y0, x1, y1, fill, r=6):
    """Rounded rectangle (Pillow 5.1 has no rounded_rectangle)."""
    d.rectangle([x0 + r, y0, x1 - r, y1], fill=fill)
    d.rectangle([x0, y0 + r, x1, y1 - r], fill=fill)
    for cx, cy in ((x0, y0), (x1 - 2 * r, y0), (x0, y1 - 2 * r), (x1 - 2 * r, y1 - 2 * r)):
        d.ellipse([cx, cy, cx + 2 * r, cy + 2 * r], fill=fill)


def _name(sq):
    return "abcdefgh"[sq & 7] + str((sq >> 3) + 1)


def _si(x):
    return "–" if not x else "%.2f M" % (x / 1e6) if x >= 1e6 else "%.0f k" % (x / 1e3) if x >= 1e3 else "%d" % x


def _eval_text(cp):
    if abs(cp) > MATE - 100:  # mate score = MATE - plies to mate
        return "%sM%d" % ("+" if cp > 0 else "-", (MATE - abs(cp) + 1) // 2)
    return "%+.2f" % (cp / 100)


def _xy(sq, flip):
    f, r = sq & 7, sq >> 3
    return X0 + (7 - f if flip else f) * SQ, Y0 + (r if flip else 7 - r) * SQ


def square_at(x, y, flip):
    """Board square under screen pixel (x, y), or None."""
    c, r = (x - X0) // SQ, (y - Y0) // SQ
    if not (0 <= c < 8 and 0 <= r < 8):
        return None
    return (r if flip else 7 - r) * 8 + (7 - c if flip else c)


PROMO = (4, 3, 2, 1)  # the promotion picker's pieces (move's promo field = piece index): Q R B N


def _promo_box(i):
    """Screen rectangle of choice i of the promotion picker, centred on the board."""
    x, y = X0 + (2 + i) * SQ, Y0 + 4 * SQ - SQ // 2
    return x, y, x + SQ, y + SQ


def promo_at(x, y):
    """Index into PROMO of the picker tile under (x, y), or None."""
    for i in range(4):
        x0, y0, x1, y1 = _promo_box(i)
        if x0 <= x < x1 and y0 <= y < y1:
            return i
    return None


def menu_at(view, x, y):
    """Index of the lobby menu item under (x, y), or None (same layout as draw_lobby)."""
    items, sel = view.get("items", []), view.get("sel", 0)
    first = max(0, min(sel - 4, len(items) - 7))
    n = (y - 382) // 42
    if 50 <= x <= 370 and 0 <= n < 7 and (y - 382) % 42 <= 36 and first + n < len(items):
        return first + n
    return None


def _colour(sq, fill=None):
    dark = (sq + (sq >> 3)) % 2 == 0
    if fill == "hi":
        return DARK_HI if dark else LIGHT_HI
    return fill or (DARK if dark else LIGHT)


def _square(d, sq, flip, fill=None):
    """One board square with its coordinate label; fill overrides the board colour."""
    x, y = _xy(sq, flip)
    dark = (sq + (sq >> 3)) % 2 == 0
    d.rectangle([x, y, x + SQ - 1, y + SQ - 1], fill=_colour(sq, fill))
    ink = (TEXT if fill in (BLUE, CHECK) else INK) if fill else (LIGHT if dark else DARK)
    if x == X0:
        d.text((x + 4, y + 2), str((sq >> 3) + 1), font=_font(14), fill=ink)
    if y == Y0 + 7 * SQ:
        _text(d, (x + SQ - 4, y + SQ - 2), "abcdefgh"[sq & 7], _font(14), ink, "rd")


@lru_cache(None)
def _sprites(size=SQ):
    """12 RGBA piece images (white P N B R Q K, then black), size x size."""
    out = []
    for colour in "wb":
        for p in "pnbrqk":
            im = Image.open(os.path.join(HERE, "pieces", colour + p + ".png")).convert("RGBA")
            out.append(im if im.size == (size, size) else im.resize((size, size), Image.LANCZOS))
    return out


def _paste(img, i, xy, size=SQ):
    s = _sprites(size)[i]
    img.paste(s, (int(xy[0]), int(xy[1])), s)


def _badge(d, cx, cy, lab, r=13):
    """chess.com-style label badge: a circle in the label's colour with its symbol."""
    sym, colour = LABELS[lab]
    d.ellipse([cx - r - 1, cy - r - 1, cx + r + 1, cy + r + 1], fill=TEXT)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=colour)
    if r >= 8:
        _text(d, (cx, cy + 1), sym, _font(r + 1), TEXT, "mm")


def _end_card(img, d, state):
    """Result card over the middle of the board, the board dimmed a little behind it."""
    result, reason = state["status"].split()[-1], state.get("reason", "")
    title = {"checkmate": "Checkmate", "stalemate": "Stalemate", "resignation": "Resigned"}.get(reason, "Draw")
    if result == "1/2-1/2":
        sub, colour = ("by " + reason if title == "Draw" else "Draw"), DIM
    else:
        side, humans = (0 if result == "1-0" else 1), state.get("humans", (False, False))
        if not any(humans) or all(humans):  # AI vs AI, or two players on the board
            sub, colour = ("White", "Black")[side] + " wins", ACCENT
        else:
            sub, colour = ("You win!", ACCENT) if humans[side] else ("FPGA wins", PINK)
    box = (X0, Y0, X0 + 8 * SQ, Y0 + 8 * SQ)
    img.paste(Image.blend(img.crop(box), Image.new("RGB", (8 * SQ, 8 * SQ)), 0.3), box[:2])
    x0, y0, x1, y1 = X0 + SQ, Y0 + 4 * SQ - 64, X0 + 7 * SQ, Y0 + 4 * SQ + 64
    _round(d, x0, y0, x1, y1, PANEL, 10)
    d.rectangle([x0 + 10, y0, x1 - 10, y0 + 5], fill=colour)
    _text(d, ((x0 + x1) // 2, y0 + 52), title, _font(44), TEXT, "mm")
    _text(d, ((x0 + x1) // 2, y0 + 98), sub, _font(22), colour, "mm")


def _counts(pos):
    return [bin(b).count("1") for b in pos.bb]


def _status(state):
    """(headline segments [(text, chip colour or None)], hint, accent colour) for game.py's status strings."""
    s, pos, last = state["status"], state["pos"], state.get("last", 0)
    side = "Black" if pos.side else "White"
    names = state.get("players", ("White", "Black"))
    if s == "your move":
        return [("Your move", None)], ("%s is in check" if state.get("check") else "%s to play") % side, ACCENT
    if s == "thinking":
        d = state.get("depth", 0)
        who = names[pos.side] if state.get("humans", (0, 0)) == (False, False) else "FPGA"
        return [("%s is thinking" % who.split(" ≈")[0], None)], "depth %d searched, going deeper" % d if d else "searching in the PL", YELLOW
    if s.startswith("move the engine"):
        to = last >> 6 & 63
        capture = any(b >> to & 1 for b in pos.bb)
        hint = "Take the piece on %s off first" % _name(to) if capture else "Blue = pick up, green = put down"
        return [("Move ", None), (_name(last & 63), BLUE), (" → ", None), (_name(to), GREEN)], hint, BLUE
    if s.startswith("game over"):
        r = s.split()[-1]
        why = state.get("reason", "")
        head = {"1-0": "White wins", "0-1": "Black wins"}.get(r, "Draw")
        return [(head, None)], "%s · %s" % (r.replace("1/2", "½"), why) if why else r, PINK
    if s.startswith("set"):
        return [("Set up the board", None)], "Red = wrong. Click it or press Enter to skip", YELLOW
    if s == "board test":
        n = bin(pos.occ()).count("1")
        return [("Board test", None)], "%d piece%s seen · Esc or right click: back" % (n, "" if n == 1 else "s"), ACCENT
    return [(s, None)], "", FAINT


def _player_bar(img, d, y, colour, state):
    """Name, level, captured pieces and material lead of one side."""
    pos = state["pos"]
    names = state.get("players", ("White", "Black"))
    human = state.get("humans", (colour == 0, colour == 1))[colour]
    name = names[colour]
    _round(d, X0, y + 2, X0 + 36, y + 38, (220, 220, 220) if colour == 0 else (70, 68, 65), 4)
    _paste(img, colour * 6 + 5, (X0 + 3, y + 5), 30)
    title = ("White", "Black")[colour] if all(state.get("humans", ())) else "You" if human else "FPGA"
    level = "" if human else name if name not in ("FPGA",) else ""
    _text(d, (X0 + 46, y + 4), title, _font(17), TEXT)
    if level:
        _text(d, (X0 + 46 + _width(title, _font(17)) + 8, y + 6), "(%s)" % level, _font(15, bold=False), DIM)
    # pieces this side has taken, small, then +N if it is ahead in material
    c = _counts(pos)
    x = X0 + 46
    for t in range(5):
        for _ in range(max(0, START[t] - c[(1 - colour) * 6 + t])):
            _paste(img, (1 - colour) * 6 + t, (x, y + 22), 18)
            x += 11
        if START[t] - c[(1 - colour) * 6 + t] > 0:
            x += 6
    lead = sum(VALUE[t] * (c[colour * 6 + t] - c[(1 - colour) * 6 + t]) for t in range(5))
    if lead > 0:
        _text(d, (x + 4, y + 23), "+%d" % lead, _font(13), DIM)
    st = state["status"]
    if pos.side == colour and (st == "thinking" or st == "your move"):
        d.ellipse([X0 + 8 * SQ - 12, y + 14, X0 + 8 * SQ - 2, y + 24], fill=ACCENT if st == "your move" else YELLOW)
        _text(d, (X0 + 8 * SQ - 20, y + 19), "to move" if st == "your move" else "thinking…", _font(14, bold=False), DIM, "rm")


@lru_cache(None)
def _base(flip):
    """Everything that is the same in every frame."""
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    for sq in range(64):
        _square(d, sq, flip)
    _round(d, PX, 8, PX + PW, H - 8, PANEL, 8)
    _text(d, (PX + 20, 18), "FPGA MAGIC CHESS", _font(15), FAINT)
    _text(d, (PX + 20, 190), "ENGINE", _font(13), FAINT)
    _text(d, (PX + 20, 352), "MOVES", _font(13), FAINT)
    return img


def _render(state, hide=(), board_only=False):
    """The game screen as a PIL image; pieces on the `hide` squares are left out (slide background).

    Optional marks: sel (picked-up square), targets (where it can go), cur (keyboard cursor square),
    promo ((colour, chosen index) while the promotion picker is open), lift (square whose piece is
    being dragged: left out, HdmiOut draws it under the pointer). board_only skips everything
    outside the board, for redrawing a few squares."""
    flip = bool(state.get("flip"))
    if state.get("lift") is not None:
        hide = set(hide) | {state["lift"]}
    img = _base(flip).copy()
    d = ImageDraw.Draw(img)
    pos, last, score = state["pos"], state.get("last", 0), state.get("score", 0)

    # Board: last move highlighted, or blue -> green like the LEDs while the engine's move is waiting.
    marks = {}
    if last:
        pending = state["status"].startswith("move the engine")
        marks = {last & 63: BLUE if pending else "hi", last >> 6 & 63: GREEN if pending else "hi"}
    if state.get("check"):
        marks[pos.bb[pos.side * 6 + 5].bit_length() - 1] = CHECK
    if state.get("sel") is not None:
        marks[state["sel"]] = "hi"
    for sq, colour in marks.items():
        _square(d, sq, flip, colour)
    occ = pos.occ()
    for sq in state.get("targets", ()):  # a dot on an empty square, a ring around a piece that can be taken
        x, y = _xy(sq, flip)
        c = _colour(sq, marks.get(sq))
        dot = tuple(v * 4 // 5 for v in c)
        if occ >> sq & 1:
            d.ellipse([x, y, x + SQ - 1, y + SQ - 1], fill=dot)
            d.ellipse([x + 7, y + 7, x + SQ - 8, y + SQ - 8], fill=c)
        else:
            d.ellipse([x + SQ // 2 - 12, y + SQ // 2 - 12, x + SQ // 2 + 12, y + SQ // 2 + 12], fill=dot)
    for i in range(12):
        b = pos.bb[i]
        while b:
            sq = (b & -b).bit_length() - 1
            if sq not in hide:
                _paste(img, i, _xy(sq, flip))
            b &= b - 1
    for sq in state.get("dead", ()):  # reed not read: a purple corner, like the LED
        x, y = _xy(sq, flip)
        d.polygon([(x, y + SQ - 1), (x + 22, y + SQ - 1), (x, y + SQ - 23)], fill=PURPLE)
    if state.get("badge") and last:  # label of the last move, in the corner of its square
        x, y = _xy(last >> 6 & 63, flip)
        _badge(d, x + SQ - 15, y + 15, state["badge"])
    if state.get("cur") is not None:  # 4 px frame (Pillow 5.1 has no outline width)
        x, y = _xy(state["cur"], flip)
        for r in ([x, y, x + SQ - 1, y + 3], [x, y + SQ - 4, x + SQ - 1, y + SQ - 1],
                  [x, y, x + 3, y + SQ - 1], [x + SQ - 4, y, x + SQ - 1, y + SQ - 1]):
            d.rectangle(r, fill=TEXT)
    if state.get("promo"):
        colour, chosen = state["promo"]
        box = (X0, Y0, X0 + 8 * SQ, Y0 + 8 * SQ)
        img.paste(Image.blend(img.crop(box), Image.new("RGB", (8 * SQ, 8 * SQ)), 0.5), box[:2])
        x0, y0, _, _ = _promo_box(0)
        _round(d, x0 - 16, y0 - 48, x0 + 4 * SQ + 16, y0 + SQ + 44, PANEL, 8)
        _text(d, (X0 + 4 * SQ, y0 - 26), "Promote to", _font(18), TEXT, "mm")
        for i, kind in enumerate(PROMO):
            x, y, x1, y1 = _promo_box(i)
            _round(d, x + 3, y, x1 - 3, y1 - 1, ACCENT if i == chosen else LIGHT, 6)
            _paste(img, colour * 6 + kind, (x, y))
            _text(d, ((x + x1) // 2, y1 + 20), "QRBN"[i], _font(15), TEXT if i == chosen else FAINT, "mm")
    if state["status"].startswith("game over"):
        _end_card(img, d, state)
    if board_only:
        return img

    # Player bars: the side at the bottom of the board is the one the board is turned towards.
    _player_bar(img, d, 8, 0 if flip else 1, state)
    _player_bar(img, d, Y0 + 8 * SQ + 6, 1 if flip else 0, state)

    # Evaluation bar: white's share grows from white's side of the board; squashed so +-1 pawn is visible.
    cut = int(8 * SQ / (1 + math.exp(-score / 250)))
    d.rectangle([BX, Y0, BX + BW - 1, Y0 + 8 * SQ - 1], fill=(64, 61, 57))
    if cut:  # 0 when white is being mated
        d.rectangle([BX, Y0, BX + BW - 1, Y0 + cut - 1] if flip else [BX, Y0 + 8 * SQ - cut, BX + BW - 1, Y0 + 8 * SQ - 1], fill=TEXT)
    t = _eval_text(score).lstrip("+")
    white_end = (score >= 0) != flip  # the number sits at the end of the leading side
    _text(d, (BX + BW // 2, Y0 + 8 * SQ - 10 if white_end else Y0 + 10), t.replace("0.", ".") if len(t) > 4 else t,
          _font(9), INK if score >= 0 else TEXT, "mm")

    # What happens now.
    segs, hint, accent = _status(state)
    _round(d, PX + 16, 46, PX + PW - 16, 170, ROW, 6)
    d.rectangle([PX + 16, 52, PX + 21, 164], fill=accent)
    text = "".join(t for t, _ in segs)
    font = next(f for f in (_font(38), _font(32), _font(26)) if _width(text, f) <= PW - 80 or f.size == 26)
    x = PX + 40
    for t, chip in segs:
        w = _width(t, font)
        if chip:
            _round(d, x - 8, 70, x + w + 8, 128, chip, 6)
        _text(d, (x, 99), t, font, TEXT, "lm")
        x += w
    _text(d, (PX + 40, 148), hint, _font(18, bold=False), DIM, "lm")

    # Engine card: depth / eval / nodes, then PL vs ARM speed.
    for i, (name, v) in enumerate((("Depth", str(state.get("depth") or "–")), ("Eval", _eval_text(score)),
                                   ("Nodes", _si(state.get("nodes", 0))))):
        x = PX + 16 + i * 172
        _round(d, x, 210, x + 164, 270, ROW, 6)
        _text(d, (x + 12, 224), name, _font(13, bold=False), FAINT, "lm")
        _text(d, (x + 12, 250), v, _font(22, True), TEXT, "lm")
    hw, sw = state.get("hw_nps", 0), state.get("sw_nps", 0)
    for j, (name, v, colour) in enumerate((("PL · FPGA", hw, ACCENT), ("ARM · C", sw, (120, 118, 115)))):
        y = 284 + j * 28
        _text(d, (PX + 20, y + 9), name, _font(14), DIM, "lm")
        d.rectangle([PX + 120, y + 2, PX + PW - 120, y + 16], fill=ROW2)
        if v:
            d.rectangle([PX + 120, y + 2, PX + 120 + int((PW - 240) * v / max(hw, sw)), y + 16], fill=colour)
        _text(d, (PX + PW - 20, y + 9), _si(v) + "/s" if v else "–", _font(14, True), TEXT, "rm")
    if hw and sw and hw > sw:
        _text(d, (PX + PW - 20, 190), "×%.0f faster in the PL" % (hw / sw), _font(13), ACCENT, "ra")

    # Move list: numbered rows, the newest move highlighted, annotation marks (!!, ?, ...) in colour.
    moves, labels = state.get("moves", ()), state.get("labels", ())
    rows, shown = (len(moves) + 1) // 2, 11
    for n, i in enumerate(range(max(0, rows - shown), rows)):
        y = 372 + n * 30
        d.rectangle([PX + 16, y, PX + PW - 16, y + 29], fill=ROW if n % 2 == 0 else PANEL)
        _text(d, (PX + 30, y + 15), "%d." % (i + 1), _font(16, bold=False), FAINT, "lm")
        for k, x in ((2 * i, PX + 90), (2 * i + 1, PX + 260)):
            if k < len(moves):
                w = _width(moves[k], _font(17))
                lab = labels[k] if k < len(labels) and labels[k] not in ("best", "good") else None
                mark = LABELS[lab][0] if lab else ""
                if k == len(moves) - 1:
                    _round(d, x - 8, y + 3, x + w + (_width(mark, _font(17)) + 2 if mark else 0) + 8, y + 26, LINE, 4)
                _text(d, (x, y + 15), moves[k], _font(17), TEXT, "lm")
                if mark:
                    _text(d, (x + w + 2, y + 15), mark, _font(17), LABELS[lab][1], "lm")
    return img


def draw(state, hide=()):
    """state: the dict Game publishes (pos, last, score, depth, hw_nps, sw_nps, status; the rest is optional)."""
    return np.asarray(_render(state, hide))


def _marks(state, sq):
    return (sq == state.get("sel"), sq in state.get("targets", ()), sq == state.get("cur"), sq == state.get("lift"),
            sq in state.get("dead", ()))


def ui_patches(old, new):
    """Rectangles (x, y, pixels) that turn the frame of `old` into `new` when they differ only in
    sel / targets / cur / promo: the changed squares, or the whole board for the promotion picker."""
    flip = bool(new.get("flip"))
    if old.get("promo") != new.get("promo"):
        return [(X0, Y0, np.asarray(_render(new, board_only=True).crop((X0, Y0, X0 + 8 * SQ, Y0 + 8 * SQ))))]
    dirty = [sq for sq in range(64) if _marks(old, sq) != _marks(new, sq)]
    if not dirty:
        return []
    img = _render(new, board_only=True)
    return [(x, y, np.asarray(img.crop((x, y, x + SQ, y + SQ)))) for x, y in (_xy(sq, flip) for sq in dirty)]


def effect_steps(name, state, squares):
    """Lists of (x, y, pixels), one per step, of a square effect; after the last step each square
    looks as draw(state) has it.
      pop    the badge of state["badge"] grows in on squares[0] (brilliant / blunder tint the square first)
      flash  the squares light up white and fade (capture, castling, promotion)
      check  the squares pulse (the king in check)"""
    flip = bool(state.get("flip"))
    white = Image.new("RGB", (SQ, SQ), TEXT)

    def crop(img, sq):
        x, y = _xy(sq, flip)
        return img.crop((x, y, x + SQ, y + SQ))

    def at(sq, tile):
        x, y = _xy(sq, flip)
        return x, y, np.asarray(tile)

    final = _render(state, board_only=True)
    tiles = {sq: crop(final, sq) for sq in squares}
    if name == "pop" and state.get("badge"):
        sq, lab = squares[0], state["badge"]
        bg = crop(_render(dict(state, badge=None), board_only=True), sq)
        if lab in ("brilliant", "blunder"):
            tint = Image.blend(bg, Image.new("RGB", (SQ, SQ), LABELS[lab][1]), 0.45)
            for t in (tint, bg, tint, bg):
                yield [at(sq, t)]
        for r in (4, 8, 12, 16, 15, 14):
            t = bg.copy()
            _badge(ImageDraw.Draw(t), SQ - 15, 15, lab, r)
            yield [at(sq, t)]
    elif name in ("flash", "check"):
        for k in ((0.7, 0.5, 0.3, 0.15) if name == "flash" else (0.5, 0, 0.5, 0, 0.5)):
            yield [at(sq, Image.blend(tiles[sq], white, k)) for sq in squares]
    yield [at(sq, tiles[sq]) for sq in squares]


def confetti(steps=70, n=48, seed=0):
    """Rectangles (x0, y0, x1, y1, RGB) of confetti falling over the board, one list per step."""
    rng = random.Random(seed)
    colours = [c for _, c in LABELS.values()] + [TEXT, YELLOW]
    bits = [[X0 + rng.random() * 8 * SQ, Y0 - rng.random() * 6 * SQ, rng.uniform(-1.5, 1.5), rng.uniform(6, 12),
             rng.choice(colours), rng.choice(((10, 5), (5, 10), (7, 7)))] for _ in range(n)]
    for _ in range(steps):
        rects = []
        for b in bits:
            b[0] += b[2]
            b[1] += b[3]
            x, y, (w, h) = int(b[0]), int(b[1]), b[5]
            x0, y0, x1, y1 = max(x, X0), max(y, Y0), min(x + w, X0 + 8 * SQ), min(y + h, Y0 + 8 * SQ)
            if x0 < x1 and y0 < y1:
                rects.append((x0, y0, x1, y1, b[4]))
        yield rects


def slide(before, after, move, steps=12):
    """Rectangles (x, y, pixels) that slide the moved piece(s) of `move` over the frame of `before`
    until the board looks like `after`; each is at most about 2 x 2 squares."""
    flip = bool(after.get("flip"))
    pos = before["pos"]
    a, b = move & 63, move >> 6 & 63
    pc = next(i for i in range(6) if pos.bb[pos.side * 6 + i] >> a & 1)
    movers = [(pos.side * 6 + pc, a, b)]
    if pc == 5 and abs(b - a) == 2:  # castling: the rook moves too
        movers.append((pos.side * 6 + 3, a + 3 if b > a else a - 4, a + 1 if b > a else a - 1))
    extra = []
    if pc == 0 and (a ^ b) & 7 and not pos.occ() >> b & 1:  # en passant: the taken pawn is beside b
        extra.append(b - 8 if pos.side == 0 else b + 8)
    bg = _render(after, hide={t for _, _, t in movers})
    prev = [_xy(f, flip) for _, f, _ in movers]
    for k in range(1, steps + 1):
        t = k / steps
        e = t * t * (3 - 2 * t)  # ease in and out
        cur = []
        for _, f, to in movers:
            (fx, fy), (tx, ty) = _xy(f, flip), _xy(to, flip)
            cur.append((round(fx + (tx - fx) * e), round(fy + (ty - fy) * e)))
        for j in range(len(movers)):
            x0, y0 = min(prev[j][0], cur[j][0]), min(prev[j][1], cur[j][1])
            x1, y1 = max(prev[j][0], cur[j][0]) + SQ, max(prev[j][1], cur[j][1]) + SQ
            tile = bg.crop((x0, y0, x1, y1))
            for (i, _, _), (px, py) in zip(movers, cur):  # every mover that overlaps this rectangle
                if px < x1 and px + SQ > x0 and py < y1 and py + SQ > y0:
                    _paste(tile, i, (px - x0, py - y0))
            yield x0, y0, np.asarray(tile)
        prev = cur
    for sq in extra:
        x, y = _xy(sq, flip)
        yield x, y, np.asarray(bg.crop((x, y, x + SQ, y + SQ)))


def draw_lobby(view):
    """view: crumbs [str], items [str], sel int, hint str, stats {games, ai, nps, best, vs}, recent [record]."""
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    # Left column (x 50..370): title, a small board in the start position, the menu.
    _text(d, (50, 40), "FPGA MAGIC CHESS", _font(28), TEXT)
    _text(d, (51, 80), "Chess engine in FPGA logic", _font(15, bold=False), FAINT)
    sq, bx, by = 28, 98, 110
    for s in range(64):
        f, r = s & 7, s >> 3
        x, y = bx + f * sq, by + (7 - r) * sq
        d.rectangle([x, y, x + sq - 1, y + sq - 1], fill=DARK if (f + r) % 2 == 0 else LIGHT)
    back = (3, 1, 2, 4, 5, 2, 1, 3)
    for f in range(8):
        for colour, rank, kind in ((0, 0, back[f]), (0, 1, 0), (1, 7, back[f]), (1, 6, 0)):
            _paste(img, colour * 6 + kind, (bx + f * sq, by + (7 - rank) * sq), sq)
    _text(d, (50, 356), "  ›  ".join(view.get("crumbs", [])), _font(15), FAINT)
    items, sel = view.get("items", []), view.get("sel", 0)
    first = max(0, min(sel - 4, len(items) - 7))
    for n, i in enumerate(range(first, min(len(items), first + 7))):
        y = 382 + n * 42
        on = i == sel
        _round(d, 50, y, 370, y + 36, ACCENT if on else ROW, 6)
        _text(d, (68, y + 18), "%d" % (i + 1), _font(14), TEXT if on else FAINT, "lm")
        _text(d, (92, y + 18), items[i], _font(18), TEXT, "lm")
    _text(d, (50, H - 30), view.get("hint", "↑ ↓ choose    Enter or click select    Esc back"), _font(14, bold=False), FAINT)

    # Right panel (x 400..1250): stats and recent games.
    st, L, R = view.get("stats", {}), 430, W - 60
    _round(d, 400, 30, W - 30, H - 30, PANEL, 8)
    _text(d, (L, 52), "YOUR RECORD", _font(13), FAINT)
    for i, (name, v) in enumerate((("Games", str(st.get("games", 0))), ("AI vs AI", str(st.get("ai", 0))),
                                   ("Best win", st.get("best") or "–"), ("PL speed", _si(st.get("nps", 0)) + "/s"))):
        x = L + i * 198
        _round(d, x, 74, x + 186, 140, ROW, 6)
        _text(d, (x + 14, 92), name, _font(13, bold=False), FAINT, "lm")
        _text(d, (x + 14, 120), v, _font(22 if len(v) < 12 else 18), TEXT, "lm")
    _text(d, (L, 160), "AGAINST EACH LEVEL", _font(13), FAINT)
    rows = st.get("vs", {})
    if not rows:
        _text(d, (L, 194), "No games against the FPGA yet.", _font(16, bold=False), DIM, "lm")
    for n, (name, (w, dr, l)) in enumerate(rows.items()):
        y = 180 + n * 30
        d.rectangle([L, y, R, y + 28], fill=ROW if n % 2 == 0 else PANEL)
        _text(d, (L + 12, y + 14), name, _font(16), TEXT, "lm")
        for k, (v, colour) in enumerate(((w, ACCENT), (dr, DIM), (l, PINK))):
            _text(d, (L + 300 + k * 90, y + 14), "%d %s" % (v, "WDL"[k]), _font(16, True), colour, "lm")
        total = w + dr + l
        if total:  # score bar: wins plus half the draws
            cut = L + 600 + int(180 * (w + dr / 2) / total)
            d.rectangle([L + 600, y + 9, cut, y + 19], fill=ACCENT)
            d.rectangle([cut, y + 9, L + 780, y + 19], fill=ROW2)
    y0 = 200 + max(len(rows), 1) * 30 + 10
    _text(d, (L, y0), "RECENT GAMES", _font(13), FAINT)
    recent = view.get("recent", [])
    if not recent:
        _text(d, (L, y0 + 34), "Nothing played yet.", _font(16, bold=False), DIM, "lm")
    for n, r in enumerate(recent[: (H - 60 - y0 - 20) // 30]):
        y = y0 + 20 + n * 30
        d.rectangle([L, y, R, y + 28], fill=ROW if n % 2 == 0 else PANEL)
        _text(d, (L + 12, y + 14), r["date"][5:], _font(14, True), FAINT, "lm")
        _text(d, (L + 130, y + 14), "%s  vs  %s" % (r["white"], r["black"]), _font(15), TEXT, "lm")
        _text(d, (L + 470, y + 14), r["result"].replace("1/2-1/2", "½-½"), _font(15, True), TEXT, "lm")
        _text(d, (L + 540, y + 14), "%s · %d moves" % (r["reason"], (r["plies"] + 1) // 2), _font(14, bold=False), DIM, "lm")
    return np.asarray(img)


def _vdma_channel(ol):
    """Output channel of the overlay's axi_vdma_0."""
    try:
        return ol.axi_vdma_0.writechannel
    except AttributeError:  # pynq 2.5: the driver insists on a capture channel too, which this design lacks
        from pynq import DefaultIP
        from pynq.lib.video.dma import AxiVDMA

        ip = DefaultIP(ol.ip_dict["axi_vdma_0"])
        ip.framecount = 4  # c_num_fstores in vivado/build.tcl
        return AxiVDMA.MM2SChannel(ip, ip.mm2s_introut)


_ARROW = """
X
XX
X.X
X..X
X...X
X....X
X.....X
X......X
X.......X
X........X
X.....XXXXX
X..X..X
X.X X..X
XX  X..X
X    X..X
     X..X
      XX"""
# Mouse pointer: 0 clear, 1 black outline, 2 white fill.
ARROW = np.array([[" X.".index(c) for c in row.ljust(11)] for row in _ARROW.strip("\n").split("\n")], np.uint8)


class HdmiOut:
    """show-callback for Game: Game(hw, show=HdmiOut(hw.ol)).

    out is the magic_chess overlay (video timing is fixed at 720p in the block design), or a pynq
    HDMI output that sets its own timing, e.g. BaseOverlay("base.bit").video.hdmi_out, which shows
    the screen on the stock base overlay.

    Small changes (piece slides, selection marks, the mouse pointer) are written into the frame on
    the screen; `clean` keeps that frame without the pointer so the pointer can be moved.
    """

    STEP_S = 0.02  # pause between slide steps; a slide is 12 steps

    def __init__(self, out):
        import threading

        from pynq.lib.video import PIXEL_RGB, VideoMode

        mode = VideoMode(W, H, 24)
        self._gpio, self.fb, self.clean, self.state = None, None, None, None
        self.lock = threading.RLock()  # the input thread moves the pointer
        self.ptr, self.carried, self._drawn = None, None, []
        if hasattr(out, "ip_dict"):
            self.ch, self.order = _vdma_channel(out), CHANNEL_ORDER
            if "video_status" in out.ip_dict:
                from pynq import MMIO

                self._gpio = MMIO(out.ip_dict["video_status"]["phys_addr"], 0x200)
                self._gpio.write(0x128, 1)  # let the GPIO latch input changes
            self.ch.mode = mode
        else:  # pynq converts the colour space itself
            self.ch, self.order = out, (0, 1, 2)
            out.configure(mode, PIXEL_RGB)
        self.ch.start()
        atexit.register(self.close)

    def close(self):
        """Stop the output. Must happen before the bitstream is reloaded (see chess_hw._quiesce_video);
        registered with atexit so a normal exit, quit or Ctrl-C does it."""
        with self.lock:
            self.fb = None
            if self.ch is not None:
                ch, self.ch = self.ch, None
                ch.stop()  # waits until the VDMA has halted

    def status(self):
        """(locked, disturbed) from the stream-to-video bridge, or None if the bitstream has no status port.

        locked: frames are aligned with the video timing right now. disturbed: lock or a FIFO flag
        changed since the previous call, i.e. the picture glitched in between.
        """
        if self._gpio is None:
            return None
        changed = bool(self._gpio.read(0x120) & 1)
        if changed:
            self._gpio.write(0x120, 1)  # write 1 to clear
        return bool(self._gpio.read(0) & 1), changed

    def frame(self, img):
        img = np.array(img if self.order == (0, 1, 2) else img[..., self.order])
        with self.lock:
            if self.ch is None:
                return
            frame = self.ch.newframe()
            frame[:] = img
            self.clean = img
            self._drawn = []
            self._stamp(frame)
            self.ch.writeframe(frame)
            self.fb = frame

    def __call__(self, state):
        self.frame(draw(state))
        self.state = dict(state)

    def lobby(self, view):
        self.frame(draw_lobby(view))
        self.state = None

    def update(self, state):
        """Redraw only what changed in sel / targets / cur / promo / lift since the last game frame."""
        if self.state is None or self.state.get("pos") is not state.get("pos"):
            return self(state)
        for x, y, pix in ui_patches(self.state, state):
            self.patch(x, y, pix)
        self.state = dict(state)

    # ponytail: patch() and pointer() write into the frame the VDMA is parked on, which pynq says it
    # owns after writeframe. If slides, marks or the pointer never show on the board, that is why:
    # drop animate and update (Game then draws whole frames) and the pointer.
    def patch(self, x, y, pix):
        """Write RGB pixels at (x, y) into the frame on the screen."""
        pix = pix if self.order == (0, 1, 2) else pix[..., self.order]
        h, w = pix.shape[:2]
        with self.lock:
            if self.fb is None:
                return
            self.clean[y:y + h, x:x + w] = pix
            self._unstamp()  # the pointer may overlap the patch
            self.fb[y:y + h, x:x + w] = pix
            self._stamp(self.fb)
            self._flush()

    def pointer(self, x, y):
        """Move the mouse pointer (called by usb_input's thread)."""
        with self.lock:
            self.ptr = (x, y)
            if self.fb is None:
                return
            self._unstamp()
            self._stamp(self.fb)
            self._flush()

    def carry(self, piece):
        """Piece (0-11, as in pos.bb) to draw under the pointer while it is dragged, or None."""
        with self.lock:
            if piece is None:
                self.carried = None
            else:
                s = np.asarray(_sprites()[piece], np.float32)
                self.carried = s[..., :3][..., list(self.order)], s[..., 3:] / 255
            if self.fb is not None:
                self._unstamp()
                self._stamp(self.fb)
                self._flush()

    def _clip(self, buf, x, y, h, w):
        """(part of buf, matching slices of an h x w image) for an image at (x, y), clipped to the
        screen and remembered so _unstamp can put back what was there; (None, None) if off screen."""
        x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, W), min(y + h, H)
        if x0 >= x1 or y0 >= y1:
            return None, None
        self._drawn.append((x0, y0, x1, y1))
        return buf[y0:y1, x0:x1], (slice(y0 - y, y1 - y), slice(x0 - x, x1 - x))

    def _stamp(self, buf):
        """Draw the carried piece and the pointer over buf."""
        if self.ptr is None:
            return
        x, y = self.ptr
        if self.carried is not None:
            rgb, a = self.carried
            region, s = self._clip(buf, x - SQ // 2, y - SQ // 2, SQ, SQ)
            if region is not None:
                region[:] = (region * (1 - a[s]) + rgb[s] * a[s]).astype(np.uint8)
        region, s = self._clip(buf, x, y, *ARROW.shape)
        if region is not None:
            region[ARROW[s] == 1] = 0
            region[ARROW[s] == 2] = 255

    def _unstamp(self):
        """Put back what the pointer and carried piece covered."""
        for x0, y0, x1, y1 in self._drawn:
            self.fb[y0:y1, x0:x1] = self.clean[y0:y1, x0:x1]
        self._drawn = []

    def _flush(self):
        if hasattr(self.fb, "flush"):
            self.fb.flush()

    def animate(self, before, after, move):
        if self.fb is None:
            return
        for x, y, pix in slide(before, after, move):
            self.patch(x, y, pix)
            time.sleep(self.STEP_S)

    def effect(self, name, state, tick=lambda: None, squares=()):
        """Play effect_steps(name) on squares, or "confetti" over the board; tick() runs every step
        (Game drives the LED show with it)."""
        if name != "confetti":
            for patches in effect_steps(name, state, squares):
                for x, y, pix in patches:
                    self.patch(x, y, pix)
                tick()
                time.sleep(self.STEP_S)
            return
        # Confetti is drawn on the screen only and put back from `clean`, like the pointer.
        prev = []
        for rects in list(confetti(seed=len(state.get("moves", ())))) + [[]]:
            with self.lock:
                if self.fb is None:
                    return
                for x0, y0, x1, y1, _ in prev:
                    self.fb[y0:y1, x0:x1] = self.clean[y0:y1, x0:x1]
                self._unstamp()
                for x0, y0, x1, y1, c in rects:
                    self.fb[y0:y1, x0:x1] = [c[i] for i in self.order]
                self._stamp(self.fb)
                self._flush()
            prev = rects
            tick()
            time.sleep(self.STEP_S)


if __name__ == "__main__":
    import sys

    import engine

    p, moves = engine.fen(), []
    for u in "e2e4 e7e5 g1f3 b8c6 f1c4 g8f6 f3g5 d7d5 e4d5 f6d5 g5f7".split():
        m = next(m for m in engine.legal_moves(p) if engine.uci(m) == u)
        moves.append(engine.san(p, m))
        p = engine.make(p, m)
    m = next(m for m in engine.legal_moves(p) if engine.uci(m) == "e8f7")
    Image.fromarray(draw(dict(pos=p, last=m, score=-140, depth=6, nodes=3.4e6, hw_nps=4.6e6, sw_nps=0.3e6,
                              status="move the engine's piece", moves=moves, flip=False, check=engine.in_check(p),
                              players=("You", "Club ≈1200"), humans=(True, False)))).save(
        sys.argv[1] if len(sys.argv) > 1 else "preview.png")
    if len(sys.argv) > 2:
        recent = [dict(date="2026-11-27 14:02", white="You", black="Club ≈1200", result="1-0", reason="checkmate", plies=57),
                  dict(date="2026-11-27 13:40", white="Strong ≈1600", black="Expert ≈2000", result="1/2-1/2",
                       reason="repetition", plies=88)]
        st = dict(games=12, ai=3, nps=4.4e6, best="Club ≈1200", vs={"Casual ≈800": [3, 0, 1], "Club ≈1200": [2, 1, 2]})
        Image.fromarray(draw_lobby(dict(crumbs=["Lobby"], items=["Play vs FPGA", "AI vs AI", "History & stats", "Quit"],
                                        sel=0, stats=st, recent=recent))).save(sys.argv[2])
