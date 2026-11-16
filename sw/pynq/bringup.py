"""First power-on check for the board (manual step 11). Run on the PYNQ-Z2:

    python3 bringup.py [magic_chess.bit]

1. checks the ID register, 2. walks one white LED a1..h8, 3. shows live reed occupancy
(occupied squares glow green) until Ctrl-C.
"""
import sys
import time

from chess_hw import ID, ChessHW

hw = ChessHW(sys.argv[1] if len(sys.argv) > 1 else "magic_chess.bit")
print("ID:", hw.mmio.read(ID).to_bytes(4, "big").decode(), "(want CHS1)")

print("LED walk: a1 -> h1, a2 -> h2, ... If the order is wrong, edit the LED_ switches in chess_hw.py")
for sq in range(64):
    hw.leds([0x404040 if i == sq else 0 for i in range(64)])
    time.sleep(0.12)

print("Reed test: put a piece on every square. Ctrl-C to stop.")
last = None
try:
    while True:
        occ = hw.occupancy()
        if occ != last:
            last = occ
            hw.leds([0x004000 if occ >> sq & 1 else 0 for sq in range(64)])
            print("\n".join(" ".join("#" if occ >> (r * 8 + f) & 1 else "." for f in range(8)) + "  %d" % (r + 1)
                            for r in range(7, -1, -1)))
            print("a b c d e f g h\n")
        time.sleep(0.02)
except KeyboardInterrupt:
    hw.leds([0] * 64)
