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
import time
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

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


def _square(d, sq, flip, fill=None):
    """One board square with its coordinate label; fill overrides the board colour."""
    x, y = _xy(sq, flip)
    dark = (sq + (sq >> 3)) % 2 == 0
    if fill == "hi":
        fill = DARK_HI if dark else LIGHT_HI
    d.rectangle([x, y, x + SQ - 1, y + SQ - 1], fill=fill or (DARK if dark else LIGHT))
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
        return [("Set up the board", None)], "Wrong squares glow red", YELLOW
    return [(s, None)], "", FAINT


def _player_bar(img, d, y, colour, state):
    """Name, level, captured pieces and material lead of one side."""
    pos = state["pos"]
    names = state.get("players", ("White", "Black"))
    human = state.get("humans", (colour == 0, colour == 1))[colour]
    name = names[colour]
    _round(d, X0, y + 2, X0 + 36, y + 38, (220, 220, 220) if colour == 0 else (70, 68, 65), 4)
    _paste(img, colour * 6 + 5, (X0 + 3, y + 5), 30)
    title = "You" if human else "FPGA"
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


def _render(state, hide=()):
    """The game screen as a PIL image; pieces on the `hide` squares are left out (slide background)."""
    flip = bool(state.get("flip"))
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
    for sq, colour in marks.items():
        _square(d, sq, flip, colour)
    for i in range(12):
        b = pos.bb[i]
        while b:
            sq = (b & -b).bit_length() - 1
            if sq not in hide:
                _paste(img, i, _xy(sq, flip))
            b &= b - 1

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

    # Move list: numbered rows, the newest move highlighted.
    moves = state.get("moves", ())
    rows, shown = (len(moves) + 1) // 2, 11
    for n, i in enumerate(range(max(0, rows - shown), rows)):
        y = 372 + n * 30
        d.rectangle([PX + 16, y, PX + PW - 16, y + 29], fill=ROW if n % 2 == 0 else PANEL)
        _text(d, (PX + 30, y + 15), "%d." % (i + 1), _font(16, bold=False), FAINT, "lm")
        for k, x in ((2 * i, PX + 90), (2 * i + 1, PX + 260)):
            if k < len(moves):
                if k == len(moves) - 1:
                    _round(d, x - 8, y + 3, x + _width(moves[k], _font(17)) + 8, y + 26, LINE, 4)
                _text(d, (x, y + 15), moves[k], _font(17), TEXT, "lm")
    return img


def draw(state, hide=()):
    """state: the dict Game publishes (pos, last, score, depth, hw_nps, sw_nps, status; the rest is optional)."""
    return np.asarray(_render(state, hide))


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
    _text(d, (50, H - 30), view.get("hint", "↑ ↓ choose    Enter select    q back"), _font(14, bold=False), FAINT)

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


class HdmiOut:
    """show-callback for Game: Game(hw, show=HdmiOut(hw.ol)).

    out is the magic_chess overlay (video timing is fixed at 720p in the block design), or a pynq
    HDMI output that sets its own timing, e.g. BaseOverlay("base.bit").video.hdmi_out, which shows
    the screen on the stock base overlay.
    """

    STEP_S = 0.02  # pause between slide steps; a slide is 12 steps

    def __init__(self, out):
        from pynq.lib.video import PIXEL_RGB, VideoMode

        mode = VideoMode(W, H, 24)
        self._gpio, self.fb = None, None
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
        frame = self.ch.newframe()
        frame[:] = img if self.order == (0, 1, 2) else img[..., self.order]
        self.ch.writeframe(frame)
        self.fb = frame

    def __call__(self, state):
        self.frame(draw(state))

    def lobby(self, view):
        self.frame(draw_lobby(view))

    def animate(self, before, after, move):
        # ponytail: writes into the frame the VDMA is parked on, which pynq says it owns after writeframe.
        # If the board shows no slide, drop this method: Game then only draws whole frames.
        if self.fb is None:
            return
        for x, y, pix in slide(before, after, move):
            h, w = pix.shape[:2]
            self.fb[y:y + h, x:x + w] = pix if self.order == (0, 1, 2) else pix[..., self.order]
            if hasattr(self.fb, "flush"):
                self.fb.flush()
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
