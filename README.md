# FPGA Magic Chess

A chess engine in FPGA logic on a PYNQ-Z2, playing on a physical board that senses
pieces with an 8x8 reed-switch matrix and shows its moves with 64 WS2812B LEDs.
NTHU FPGA hands-on final project, Group 7.

The ARM core handles the game and the root of the search. Whole subtrees are handed
to the FPGA, which generates moves on 64-bit bitboards, evaluates and runs
alpha-beta on its own stack, so the processor/logic boundary is crossed once per
subtree instead of once per position.

## Status

No hardware has arrived yet. What exists is checked as far as it can be without it.

| Part | State |
|---|---|
| C engine (`sw/c`) | 22 perft counts match the published values (start position to depth 5, Kiwipete to depth 4, three more positions) |
| RTL search (`rtl/search.sv`) | In simulation: 17 perft counts match; 9 alpha-beta runs give the same score, best move and node count as the C engine |
| Reed scanner, LED driver, AXI wrapper | Pass their testbenches (debounce, no ghosting, WS2812B pulse widths inside the datasheet window, register access) |
| Bitstream | Builds for xc7z020clg400-1 at 50 MHz, worst slack +2.3 ns, 28 % of LUTs. **Never loaded on a board** |
| Game logic (`sw/pynq/game.py`) | Tested on a PC against a simulated board (6 full games, move recognition, root search equals full search) |
| `chess_hw.py` (MMIO), `bringup.py`, `hdmi.py` | Written against the register map, **not run** |
| HDMI output in the block design | **Not done.** `vivado/build.tcl` has only the PS and the chess block. It still needs an AXI VDMA + video timing + rgb2dvi chain (Digilent IP from the PYNQ repository) |
| Physical board | Not built. All dimensions in the manual are assumptions |

Speed, from simulation: perft takes 3 clocks per leaf and alpha-beta about 5.7 clocks
per node, which at 50 MHz would be roughly 16 M leaves/s and 9 M nodes/s. The ARM
baseline has not been measured, so there is no speed-up figure yet.

## Layout

```
rtl/      chess_pkg.sv   bitboard rules as combinational functions (attacks, targets, make, hash)
          eval.sv        material, piece-square tables, pawn structure, rooks, king by phase; 2 stages
          search.sv      perft / alpha-beta + quiescence state machine: TT in BRAM, killers,
                         null move, LMR, 32-frame stack in LUT RAM
          reed_scan.sv   8x8 matrix scanner with debounce
          ws2812.sv      LED strip driver
          chess_axi.sv   AXI4-Lite wrapper (register map at the top of the file)
          magic_chess.v  Verilog top for the block design
          pst_pkg.sv     generated from the C tables
          zob_pkg.sv     Zobrist keys, generated from the C engine
tb/       testbenches, run.ps1, vectors.svh (generated from the C engine)
sw/c/     engine.c (baseline + golden model + rules library), test.c
          match.c, match.sh  configuration A vs B games for the Elo of each feature
          uci.c          UCI front end (games against Stockfish with fastchess)
sw/pynq/  engine.py (ctypes), chess_hw.py, game.py, hdmi.py, bringup.py, test_game.py
vivado/   build.tcl, pynq_z2.xdc, out/ (bitstream + hwh; reports are written here by the build)
manual/   hardware build manual (manual.pdf, LaTeX source)
```

## Running the checks

```sh
# C engine (gcc)
cd sw/c && make check

# RTL, needs Vivado's xvlog/xelab/xsim on PATH (about 3 minutes)
pwsh tb/run.ps1

# game logic without hardware
cd sw/c && gcc -O2 -shared -fPIC engine.c -o libengine.so
cd ../pynq && python test_game.py

# bitstream (about 10 minutes); arguments: bit|synth, clock in MHz, LEDs per square
vivado -mode batch -source vivado/build.tcl -tclargs bit 50 1
```

`make gen` in `sw/c` regenerates `rtl/pst_pkg.sv` and `tb/vectors.svh`. The C engine is
the reference: change evaluation or move order there first, regenerate, then make the RTL
match.

## On the board

1. Build the hardware with `manual/manual.pdf`.
2. Copy `vivado/out/magic_chess.bit`, `magic_chess.hwh` and `sw/` to the PYNQ; `make -C sw/c libengine.so`.
3. `python3 sw/pynq/bringup.py` checks the ID register, walks the LEDs and shows the reeds.
4. `Game(ChessHW("magic_chess.bit")).play()` from `sw/pynq`.

Wiring that turns out mirrored is fixed with the switches at the top of
`sw/pynq/chess_hw.py`, not by resoldering.

## Things to know

- **Captures: lift the captured piece first.** Reeds report only which squares are
  occupied. A piece that is merely lifted looks the same as that piece capturing
  something, so a capture is accepted only after the target square has been seen empty.
- Promotion is always to a queen on the physical board.
- The PL search: fail-hard alpha-beta with quiescence (captures; all evasions in check),
  TT move / MVV-LVA captures / killer / quiet move order, 32K-entry TT, null move (R = 2)
  and LMR. Subtrees are 0..15 plies; the PS root adds one, and `think()` aborts the PL at
  the time budget. There is no repetition detection inside the search.
- The TT keeps its contents between moves; `Game.play()` clears it at the start (CTRL bit 3).
- Only checkmate and stalemate end a game; there is no threefold or 50-move rule.
- The search stack (32 frames) is LUT RAM; the TT uses block RAM.
- 3.3 V data into a 5 V WS2812B strip is marginal; the manual lists a level shifter as the fix.
- The LED strip is assumed to be 30 LED/m so one LED sits under each 33.3 mm square.
  For a 60 LED/m strip build with `LEDS_PER_SQ` = 2.
- Pin numbers in `vivado/pynq_z2.xdc` are from the PYNQ-Z2 master XDC and have not been
  checked against a board.
