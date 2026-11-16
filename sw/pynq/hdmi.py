"""HDMI status screen: board, evaluation bar, search depth, hardware vs software NPS.

draw(state) returns a 720x1280x3 uint8 RGB array and runs anywhere PIL is installed.
HdmiOut pushes it through an AXI VDMA write channel on the PYNQ; pass it as Game(show=...).
"""
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, SQ, X0, Y0 = 1280, 720, 80, 40, 40
GLYPHS = "♟♞♝♜♛♚"
LIGHT, DARK, INK, PAPER, HILITE = (240, 217, 181), (181, 136, 99), (0, 0, 0), (255, 251, 235), (255, 214, 0)
CHANNEL_ORDER = (0, 1, 2)  # Digilent rgb2dvi takes R,B,G: use (0, 2, 1) if green and blue are swapped


def _font(size):
    try:
        return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size)
    except OSError:
        return ImageFont.load_default()


_BIG, _MID, _SMALL = _font(60), _font(34), _font(24)


def _nps(x):
    return "%.2f M" % (x / 1e6) if x >= 1e6 else "%.0f k" % (x / 1e3)


def draw(state):
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    pos, last = state["pos"], state["last"]
    marked = {last & 63, last >> 6 & 63} if last else set()
    d.rectangle([X0 - 6, Y0 - 6, X0 + 8 * SQ + 5, Y0 + 8 * SQ + 5], fill=INK)
    for sq in range(64):
        f, r = sq & 7, sq >> 3
        x, y = X0 + f * SQ, Y0 + (7 - r) * SQ
        d.rectangle([x, y, x + SQ - 1, y + SQ - 1], fill=HILITE if sq in marked else (DARK if (f + r) % 2 == 0 else LIGHT))
        for i in range(12):
            if pos.bb[i] >> sq & 1:
                white = i < 6
                d.text((x + SQ // 2, y + SQ // 2), GLYPHS[i % 6], font=_BIG, anchor="mm",
                       fill=(255, 255, 255) if white else INK, stroke_width=2, stroke_fill=INK if white else (255, 255, 255))

    # Evaluation bar (white's point of view), clamped to +-10 pawns.
    bx, frac = 720, 0.5 + max(-1000, min(1000, state["score"])) / 2000
    d.rectangle([bx - 6, Y0 - 6, bx + 45, Y0 + 8 * SQ + 5], fill=INK)
    d.rectangle([bx, Y0, bx + 39, Y0 + 8 * SQ - 1], fill=(40, 40, 40))
    d.rectangle([bx, Y0 + int(8 * SQ * (1 - frac)), bx + 39, Y0 + 8 * SQ - 1], fill=(255, 255, 255))

    tx, y = 810, Y0
    d.text((tx, y), "FPGA MAGIC CHESS", font=_MID, fill=INK)
    y += 60
    rows = [("status", state["status"]), ("depth", str(state["depth"])), ("eval", "%+.2f" % (state["score"] / 100))]
    for k, v in rows:
        d.text((tx, y), k.upper(), font=_SMALL, fill=(90, 90, 90))
        d.text((tx + 110, y), v, font=_SMALL, fill=INK)
        y += 40
    y += 30
    hw, sw = state["hw_nps"], state["sw_nps"]
    top = max(hw, sw, 1)
    for name, v, colour in (("PL  (FPGA)", hw, (255, 80, 60)), ("ARM (C)", sw, (60, 120, 255))):
        d.text((tx, y), "%s  %s nodes/s" % (name, _nps(v)), font=_SMALL, fill=INK)
        d.rectangle([tx, y + 36, tx + 420, y + 76], fill=INK)
        d.rectangle([tx + 4, y + 40, tx + 4 + int(412 * v / top), y + 72], fill=colour)
        y += 100
    if hw and sw:
        d.text((tx, y), "x%.1f" % (hw / sw), font=_BIG, fill=INK)
    return np.asarray(img)


class HdmiOut:
    """show-callback for Game. vdma is the overlay's AXI VDMA (e.g. overlay.axi_vdma_0)."""

    def __init__(self, vdma):
        from pynq.lib.video import VideoMode

        self.ch = vdma.writechannel
        self.ch.mode = VideoMode(W, H, 24)
        self.ch.start()

    def __call__(self, state):
        frame = self.ch.newframe()
        frame[:] = draw(state)[..., CHANNEL_ORDER]
        self.ch.writeframe(frame)
