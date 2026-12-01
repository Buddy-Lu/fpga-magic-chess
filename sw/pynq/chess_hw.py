"""Driver for the magic_chess PL block (register map in rtl/chess_axi.sv).

ChessHW talks to the real overlay on the PYNQ-Z2. SimHW has the same methods but
runs on any PC: the software engine stands in for the PL and the "board" is a
variable, so game.py can be exercised without hardware.
"""
import time

import engine

ID, CTRL, STATUS, MISC, ALPHA, BETA, SCORE, BEST = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C
NODES, LEAVES, OCC, CYCLES, BB, HASH, LED = 0x20, 0x28, 0x30, 0x38, 0x40, 0xA0, 0x100
START, PERFT, ABORT, CLEAR = 1, 2, 4, 8  # CTRL bits

# ---- board wiring knobs: change these instead of resoldering ----
REED_FLIP_ROWS = False   # True if matrix row 0 ended up on rank 8
REED_FLIP_COLS = False   # True if matrix column 0 ended up on file h
LED_SERPENTINE = True    # strips zig-zag: rank 1 runs a->h, rank 2 runs h->a, ...
LED_FLIP_ROWS = False    # True if the strip starts at rank 8
LED_FLIP_COLS = False    # True if the strip starts at file h
FCLK_MHZ = 25            # PL clock the bitstream was built for (second argument of vivado/build.tcl)
LED_MAX = 64            # brightness cap per channel (0..255): 64 LEDs at full white draw ~3.8 A


def led_index(sq):
    """Square (a1 = 0) -> position along the LED strip."""
    r, f = sq >> 3, sq & 7
    if LED_FLIP_ROWS:
        r = 7 - r
    if LED_FLIP_COLS:
        f = 7 - f
    if LED_SERPENTINE and r & 1:
        f = 7 - f
    return r * 8 + f


def cap(c):
    """0xRRGGBB dimmed so no channel exceeds LED_MAX, all three by the same factor so the hue stays
    (clipping each channel turned orange 0xFF6000 into yellow 0x404000)."""
    r, g, b = c >> 16 & 0xFF, c >> 8 & 0xFF, c & 0xFF
    top = max(r, g, b)
    if top > LED_MAX:
        r, g, b = (v * LED_MAX // top for v in (r, g, b))
    return r << 16 | g << 8 | b


def reed_to_squares(raw):
    """Raw scanner bitmap (bit = row*8 + col) -> occupancy bitboard by square."""
    if not (REED_FLIP_ROWS or REED_FLIP_COLS):
        return raw
    out = 0
    for i in range(64):
        if raw >> i & 1:
            r, c = i >> 3, i & 7
            out |= 1 << ((7 - r if REED_FLIP_ROWS else r) * 8 + (7 - c if REED_FLIP_COLS else c))
    return out


def _s16(x):
    x &= 0xFFFF
    return x - 0x10000 if x & 0x8000 else x


def _quiesce_video(bitfile):
    """Stop a VDMA that an earlier run left reading, before the PL is reloaded.

    Read data the PS has already fetched for the PL stays in the PS's HP0 FIFO across a
    reload. The next VDMA then takes it as the start of its frame, and every picture is
    shifted by that many bytes (with the colours rotated) until the board is rebooted.
    """
    import os

    from pynq import MMIO, PL

    ip = PL.ip_dict.get("axi_vdma_0")
    if ip and os.path.basename(PL.bitfile_name or "") == os.path.basename(bitfile):
        vdma = MMIO(ip["phys_addr"], 0x100)
        vdma.write(0x00, vdma.read(0x00) & ~1)  # run/stop = 0, then wait for "halted"
        end = time.time() + 1
        while not vdma.read(0x04) & 1 and time.time() < end:
            pass
        time.sleep(0.05)
    stale = MMIO(0xF8008000, 0x100).read(0x0C)  # AFI0 read data FIFO level
    if stale:
        print("WARNING: %d stale words in the PS HP0 read FIFO: the HDMI picture will be shifted. "
              "Reboot the board to clear them." % stale)


class ChessHW:
    def __init__(self, bitfile="magic_chess.bit"):
        from pynq import MMIO, Clocks, Overlay

        _quiesce_video(bitfile)
        self.ol = Overlay(bitfile)
        d = self.ol.ip_dict  # pynq 2.5 lists a module-reference block under its AXI interface name
        ip = d.get("chess") or d["chess/s_axi"]
        self.mmio = MMIO(ip["phys_addr"], ip["addr_range"])
        # The reed, LED and video timing in the PL all assume the clock the bitstream was built for.
        # pynq only programs the dividers from the .hwh; if the board's PLL differs from the one
        # Vivado assumed, the clock comes out wrong (31.25 instead of 50 MHz on the first build).
        if abs(Clocks.fclk0_mhz - FCLK_MHZ) > 0.5:
            Clocks.fclk0_mhz = FCLK_MHZ
        self.clk_hz = Clocks.fclk0_mhz * 1e6
        if self.mmio.read(ID) != 0x43485331:
            raise RuntimeError("magic_chess ID register mismatch: wrong bitstream?")

    def _r64(self, a):
        return self.mmio.read(a) | self.mmio.read(a + 4) << 32

    def search(self, pos, depth, alpha=-engine.INF, beta=engine.INF, perft=False, deadline=None):
        """Run one PL subtree search (depth 0..15, 0 = quiescence only). Returns a dict of results.

        Past `deadline` (time.monotonic()) the search is aborted and aborted=True is returned.
        """
        w = self.mmio.write
        for i, b in enumerate(pos.bb):
            w(BB + 8 * i, b & 0xFFFFFFFF)
            w(BB + 8 * i + 4, b >> 32)
        h = engine.hash_of(pos)
        w(HASH, h & 0xFFFFFFFF)
        w(HASH + 4, h >> 32)
        w(MISC, pos.side | pos.castle << 1 | pos.ep << 5)
        w(ALPHA, alpha & 0xFFFF)
        w(BETA, beta & 0xFFFF)
        w(CTRL, START | perft * PERFT | depth << 4)
        while not self.mmio.read(STATUS) & 2:
            if deadline is not None and time.monotonic() > deadline:
                w(CTRL, ABORT)
        cycles = self._r64(CYCLES)
        return dict(score=_s16(self.mmio.read(SCORE)), best=self.mmio.read(BEST), nodes=self._r64(NODES),
                    leaves=self._r64(LEAVES), seconds=cycles / self.clk_hz,
                    aborted=bool(self.mmio.read(STATUS) & 4))

    def clear_tt(self):
        self.mmio.write(CTRL, CLEAR)
        while self.mmio.read(STATUS) & 1:
            pass

    def occupancy(self):
        return reed_to_squares(self._r64(OCC))

    def leds(self, colours):
        """colours: 64 values 0xRRGGBB indexed by square."""
        for sq, c in enumerate(colours):
            self.mmio.write(LED + 4 * led_index(sq), cap(c))


class SimHW:
    """Stand-in for ChessHW. Set .board to the occupancy the reeds would report."""

    def __init__(self):
        self.board = 0
        self.colours = [0] * 64

    def search(self, pos, depth, alpha=-engine.INF, beta=engine.INF, perft=False, deadline=None):
        t = time.perf_counter()
        if perft:
            return dict(score=0, best=0, nodes=0, leaves=engine.perft(pos, depth), seconds=time.perf_counter() - t,
                        aborted=False)
        if deadline is not None and time.monotonic() > deadline:  # ponytail: checked only between searches
            return dict(score=0, best=0, nodes=0, leaves=0, seconds=0.0, aborted=True)
        s, best, nodes = engine.search(pos, depth, alpha, beta)
        return dict(score=s, best=best, nodes=nodes, leaves=0, seconds=time.perf_counter() - t, aborted=False)

    def clear_tt(self):
        engine.tt_clear()

    def occupancy(self):
        return self.board

    def leds(self, colours):
        self.colours = list(colours)
