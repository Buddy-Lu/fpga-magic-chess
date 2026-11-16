"""HDMI status screen: board, evaluation bar, what to do next, hardware vs software NPS, move list.

draw(state) returns a 720x1280x3 uint8 RGB array and runs anywhere PIL is installed. Text alignment,
outlines and frames are done by hand because PYNQ v2.5 ships Pillow 5.1, which has none of them.
HdmiOut pushes it to the screen on the PYNQ: Game(hw, show=HdmiOut(hw.ol)).

    python hdmi.py preview.png      renders a sample frame on a PC (needs the engine library)

Everything that does not change between frames (board, frames, labels, piece images) is
drawn once and cached, so a frame costs one image copy plus the pieces and a few texts.
"""
import atexit
import math
import os
from functools import lru_cache

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

W, H, SQ, X0, Y0 = 1280, 720, 80, 40, 40
BX = 716           # evaluation bar, 36 px wide
PX, PW = 792, 448  # right-hand panel
GLYPHS = "♟♞♝♜♛♚"
# Same palette as the project site.
PAPER, INK, YELLOW, PINK, GREEN, BLUE = (255, 244, 224), (17, 17, 17), (255, 214, 0), (255, 92, 138), (0, 230, 118), (61, 90, 254)
LIGHT, DARK, GREY, WHITE = (240, 217, 181), (181, 136, 99), (110, 100, 90), (255, 255, 255)
# Bytes of one pixel in the VDMA frame buffer, lowest first. rgb2dvi takes the 24-bit word as
# {R, B, G}, so memory order is G, B, R. If two colours are swapped on the screen, permute this.
CHANNEL_ORDER = (1, 2, 0)
MATE = 30000               # engine.MATE (not imported: draw() must work without the C library)


@lru_cache(None)
def _font(size, mono=False):
    name = "DejaVuSansMono-Bold.ttf" if mono else "DejaVuSans-Bold.ttf"
    try:
        return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/" + name, size)
    except OSError:  # not a Debian/Ubuntu image: matplotlib ships the same fonts
        import matplotlib

        return ImageFont.truetype(os.path.join(matplotlib.get_data_path(), "fonts", "ttf", name), size)


def _width(s, font):
    return font.getlength(s) if hasattr(font, "getlength") else font.getsize(s)[0]


def _text(d, xy, s, font, fill, anchor="la"):
    """d.text with Pillow 8's anchors: l/m/r, then a (ascender) / m (middle) / d (descender)."""
    asc, desc = font.getmetrics()
    x = xy[0] - {"l": 0, "m": _width(s, font) / 2, "r": _width(s, font)}[anchor[0]]
    y = xy[1] - {"a": 0, "m": (asc + desc) / 2, "d": asc + desc}[anchor[1]]
    d.text((int(round(x)), int(round(y))), s, font=font, fill=fill)


def _box(d, x0, y0, x1, y1, fill, border):
    d.rectangle([x0, y0, x1, y1], fill=INK)
    d.rectangle([x0 + border, y0 + border, x1 - border, y1 - border], fill=fill)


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
    """One board square with its coordinate label; fill overrides the wood colour."""
    x, y = _xy(sq, flip)
    dark = (sq + (sq >> 3)) % 2 == 0
    d.rectangle([x, y, x + SQ - 1, y + SQ - 1], fill=fill or (DARK if dark else LIGHT))
    ink = (WHITE if fill == BLUE else INK) if fill else (LIGHT if dark else DARK)
    if x == X0:
        d.text((x + 5, y + 3), str((sq >> 3) + 1), font=_font(15), fill=ink)
    if y == Y0 + 7 * SQ:
        _text(d, (x + SQ - 5, y + SQ - 3), "abcdefgh"[sq & 7], _font(15), ink, "rd")


@lru_cache(None)
def _sprites():
    """Per piece type (outline mask, body mask), SQ x SQ. All six stand on one baseline."""
    raw = []
    for g in GLYPHS:
        im = Image.new("L", (2 * SQ, 2 * SQ), 0)
        ImageDraw.Draw(im).text((SQ // 2, SQ // 4), g, font=_font(62), fill=255)
        raw.append(im)
    tops, bottoms = zip(*[(im.getbbox()[1], im.getbbox()[3]) for im in raw])
    dy = (SQ - (max(bottoms) - min(tops))) // 2 - min(tops)
    out = []
    for im in raw:
        x0, _, x1, _ = im.getbbox()
        body = Image.new("L", (SQ, SQ), 0)
        body.paste(im, ((SQ - (x1 - x0)) // 2 - x0, dy))
        edge = body
        for ox in range(-2, 3):  # 2 px outline: the body smeared over a disc
            for oy in range(-2, 3):
                if 0 < ox * ox + oy * oy <= 5:
                    edge = ImageChops.lighter(edge, ImageChops.offset(body, ox, oy))
        out.append((edge, body))
    return out


def _card(d, x, y, w, h, fill, shadow=0):
    if shadow:
        d.rectangle([x + shadow, y + shadow, x + w + shadow, y + h + shadow], fill=INK)
    _box(d, x, y, x + w, y + h, fill, 4)


TILE_Y, SPEED_Y, MOVES_Y = 226, 330, 500
TILES = [(PX + i * 154, name) for i, name in enumerate(("DEPTH", "EVAL", "NODES"))]
SPEED = [(SPEED_Y + 32, "PL · FPGA", "hw_nps", PINK), (SPEED_Y + 94, "ARM · C", "sw_nps", BLUE)]


@lru_cache(None)
def _base(flip):
    """Everything that is the same in every frame."""
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    _card(d, X0 - 6, Y0 - 6, 8 * SQ + 11, 8 * SQ + 11, INK, 8)
    for sq in range(64):
        _square(d, sq, flip)
    d.rectangle([BX - 4, Y0 - 4, BX + 39, Y0 + 8 * SQ + 3], fill=INK)
    d.text((PX, 34), "FPGA MAGIC CHESS", font=_font(22), fill=INK)
    for x, name in TILES:
        _card(d, x, TILE_Y, 140, 80, WHITE)
        d.text((x + 12, TILE_Y + 10), name, font=_font(15), fill=GREY)
    d.text((PX, SPEED_Y), "SEARCH SPEED, NODES / SECOND", font=_font(15), fill=GREY)
    for y, name, _, _ in SPEED:
        d.text((PX, y), name, font=_font(20), fill=INK)
        d.rectangle([PX, y + 28, PX + PW, y + 54], fill=INK)
    d.text((PX, MOVES_Y), "MOVES", font=_font(15), fill=GREY)
    return img


def _status(state):
    """(headline segments [(text, chip colour or None)], hint, card colour) for game.py's status strings."""
    s, pos, last = state["status"], state["pos"], state.get("last", 0)
    side = "Black" if pos.side else "White"
    if s == "your move":
        return [("YOUR MOVE", None)], ("%s is in check" if state.get("check") else "%s to play") % side, YELLOW
    if s == "thinking":
        d = state.get("depth", 0)
        return [("THINKING", None)], "depth %d searched, going deeper" % d if d else "FPGA is searching", WHITE
    if s.startswith("move the engine"):
        to = last >> 6 & 63  # chips use the colours the LEDs show on the board
        capture = any(b >> to & 1 for b in pos.bb)
        hint = "Take the piece on %s off first" % _name(to) if capture else "Blue = pick up, green = put down"
        return [("MOVE ", None), (_name(last & 63), BLUE), (" → ", None), (_name(to), GREEN)], hint, WHITE
    if s.startswith("game over"):
        r = s.split()[-1]
        return ([("STALEMATE" if r == "1/2-1/2" else "CHECKMATE", None)],
                {"1-0": "1-0, White wins", "0-1": "0-1, Black wins"}.get(r, "Draw"), PINK)
    if s.startswith("set"):
        return [("SET UP THE BOARD", None)], "Wrong squares glow red", YELLOW
    return [(s.upper(), None)], "", WHITE


def draw(state):
    """state: the dict Game publishes (pos, last, score, depth, hw_nps, sw_nps, status; the rest is optional)."""
    flip = bool(state.get("flip"))
    img = _base(flip).copy()
    d = ImageDraw.Draw(img)
    pos, last, score = state["pos"], state.get("last", 0), state.get("score", 0)

    # Board: last move in yellow, or blue -> green like the LEDs while the engine's move is waiting.
    marks = {}
    if last:
        pending = state["status"].startswith("move the engine")
        marks = {last & 63: BLUE if pending else YELLOW, last >> 6 & 63: GREEN if pending else YELLOW}
    if state.get("check"):
        marks[pos.bb[pos.side * 6 + 5].bit_length() - 1] = PINK
    for sq, colour in marks.items():
        _square(d, sq, flip, colour)
    for i in range(12):
        edge, body = _sprites()[i % 6]
        b = pos.bb[i]
        while b:
            xy = _xy((b & -b).bit_length() - 1, flip)
            img.paste(INK if i < 6 else WHITE, xy, edge)
            img.paste(WHITE if i < 6 else INK, xy, body)
            b &= b - 1

    # Evaluation bar: white's share grows from white's side of the board; squashed so +-1 pawn is visible.
    cut = int(8 * SQ / (1 + math.exp(-score / 250)))
    d.rectangle([BX, Y0, BX + 35, Y0 + 8 * SQ - 1], fill=(40, 40, 40))
    if cut:  # 0 when white is being mated
        d.rectangle([BX, Y0, BX + 35, Y0 + cut - 1] if flip else [BX, Y0 + 8 * SQ - cut, BX + 35, Y0 + 8 * SQ - 1], fill=WHITE)
    d.rectangle([BX - 4, Y0 + 4 * SQ - 2, BX + 39, Y0 + 4 * SQ + 1], fill=PINK)

    # What the player should do now.
    segs, hint, colour = _status(state)
    text = "".join(t for t, _ in segs)
    font = next(f for f in (_font(46), _font(38), _font(32), _font(26)) if _width(text, f) <= PW - 40 or f.size == 26)
    _card(d, PX, 72, PW - 6, 128, colour, 6)
    x = PX + 20
    for t, chip in segs:
        w = _width(t, font)
        if chip:
            _box(d, x - 8, 88, x + w + 8, 144, chip, 3)
        _text(d, (x, 116), t, font, WHITE if chip == BLUE else INK, "lm")
        x += w
    _text(d, (PX + 20, 172), hint, _font(20), INK, "lm")

    for (x, _), v in zip(TILES, (str(state.get("depth") or "–"), _eval_text(score), _si(state.get("nodes", 0)))):
        _text(d, (x + 12, TILE_Y + 52), v, _font(28, True), INK, "lm")

    hw, sw = state.get("hw_nps", 0), state.get("sw_nps", 0)
    for y, _, key, colour in SPEED:
        v = state.get(key, 0)
        _text(d, (PX + PW, y), _si(v), _font(20, True), INK, "ra")
        if v:
            d.rectangle([PX + 4, y + 32, PX + 4 + int((PW - 8) * v / max(hw, sw)), y + 50], fill=colour)
    if hw and sw:
        t = "×%.1f" % (hw / sw)
        w = _width(t, _font(22, True))
        _box(d, PX + PW - w - 16, SPEED_Y - 10, PX + PW, SPEED_Y + 24, YELLOW, 3)
        _text(d, (PX + PW - 8, SPEED_Y + 7), t, _font(22, True), INK, "rm")

    # Last five full moves, newest highlighted.
    moves = state.get("moves", ())
    rows = (len(moves) + 1) // 2
    for n, i in enumerate(range(max(0, rows - 5), rows)):
        y = MOVES_Y + 44 + n * 30
        _text(d, (PX, y), "%d." % (i + 1), _font(20, True), GREY, "lm")
        for k, x in ((2 * i, PX + 70), (2 * i + 1, PX + 250)):
            if k < len(moves):
                if k == len(moves) - 1:
                    d.rectangle([x - 6, y - 14, x + _width(moves[k], _font(20, True)) + 6, y + 13], fill=YELLOW)
                _text(d, (x, y), moves[k], _font(20, True), INK, "lm")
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

    def __init__(self, out):
        from pynq.lib.video import PIXEL_RGB, VideoMode

        mode = VideoMode(W, H, 24)
        self._gpio = None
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

    def __call__(self, state):
        img = draw(state)
        frame = self.ch.newframe()
        frame[:] = img if self.order == (0, 1, 2) else img[..., self.order]
        self.ch.writeframe(frame)


if __name__ == "__main__":
    import sys

    import engine

    p, moves = engine.fen(), []
    for u in "e2e4 e7e5 g1f3 b8c6 f1c4 g8f6 f3g5 d7d5 e4d5 f6d5 g5f7".split():
        m = next(m for m in engine.legal_moves(p) if engine.uci(m) == u)
        moves.append(engine.lan(p, m))
        p = engine.make(p, m)
    m = next(m for m in engine.legal_moves(p) if engine.uci(m) == "e8f7")
    Image.fromarray(draw(dict(pos=p, last=m, score=-140, depth=6, nodes=3.4e6, hw_nps=9.1e6, sw_nps=1.2e6,
                              status="move the engine's piece", moves=moves, flip=False,
                              check=engine.in_check(p)))).save(sys.argv[1] if len(sys.argv) > 1 else "preview.png")
