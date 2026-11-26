# FPGA Magic Chess

A chess engine in FPGA logic on a PYNQ-Z2, playing on a physical board that senses
pieces with an 8x8 reed-switch matrix and shows its moves with 64 WS2812B LEDs.
NTHU FPGA hands-on final project, Group 7.

The ARM core handles the game and the root of the search. Whole subtrees are handed
to the FPGA, which generates moves on 64-bit bitboards, evaluates and runs
alpha-beta on its own stack, so the processor/logic boundary is crossed once per
subtree instead of once per position.

## Status

The PYNQ-Z2 runs the bitstream (PYNQ v2.5 image); the physical board is not built yet.

| Part | State |
|---|---|
| C engine (`sw/c`) | 22 perft counts match the published values (start position to depth 5, Kiwipete to depth 4, three more positions) |
| RTL search (`rtl/search.sv`) | In simulation: 17 perft counts match; 9 alpha-beta runs give the same score, best move and node count as the C engine |
| Reed scanner, LED driver, AXI wrapper | Pass their testbenches (debounce, no ghosting, WS2812B pulse widths inside the datasheet window, register access) |
| Bitstream | Builds for xc7z020clg400-1 at 50 MHz with the 720p HDMI output, worst slack +1.9 ns, 32 % of LUTs. Loaded on a PYNQ-Z2: 7 perft counts and 9 alpha-beta runs (start position, Kiwipete) give the same result as the C engine on the ARM core |
| Game logic (`sw/pynq/game.py`) | Tested on a PC against a simulated board (6 full games, move recognition, root search equals full search) |
| `chess_hw.py` (MMIO), `bringup.py` | `chess_hw.py` search path runs on the board. Reed and LED access and `bringup.py` are **not run** (nothing is wired to the pins yet) |
| HDMI screen (`sw/pynq/hdmi.py`) | `test_game.py` renders every state of two simulated games, on a PC and on the board (Pillow 5.1). On the board a frame takes about 0.15 s to draw. Shown correctly on a monitor through the stock base overlay and through our own VDMA chain, across repeated runs (writing a frame takes about 0.5 s) |
| HDMI output in the block design | `vivado/build.tcl`: clk_wiz (74.25 MHz pixel clock, 100 MHz for the VDMA side), AXI VDMA, video timing controller (fixed 720p), AXI4-Stream to video out with an asynchronous FIFO, Digilent rgb2dvi (`vivado/ip/digilent`, MIT), and a GPIO with the bridge's locked / underflow / overflow flags |
| Physical board | Not built. All dimensions in the manual are assumptions |

Speed: in simulation perft takes 3 clocks per leaf and alpha-beta about 5.7 clocks per node.
Measured on the board at 50 MHz (depth 1 to 5, start position and Kiwipete): the PL searches 8.4 to 9.3 M nodes/s,
the same C engine on the ARM core 0.13 to 0.35 M nodes/s. The PL figure counts search clocks only, not the register
writes that load a position.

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
sw/pynq/  engine.py (ctypes), chess_hw.py, game.py, hdmi.py, bringup.py, test_game.py,
          play_keyboard.py (a game against the PL with typed moves, for before the board is built)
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

# bitstream (about 20 minutes); arguments: bit|synth, clock in MHz, LEDs per square.
# Vivado 2022.1 crashes (TclStackFree) when the checkout path has non-ASCII characters: build from a plain path.
# Needs the PYNQ-Z2 board files in Vivado (the PS must match the board, or the PL clock is wrong).
vivado -mode batch -source vivado/build.tcl -tclargs bit 50 1
```

`make gen` in `sw/c` regenerates `rtl/pst_pkg.sv` and `tb/vectors.svh`. The C engine is
the reference: change evaluation or move order there first, regenerate, then make the RTL
match.

## On the board

1. Build the hardware with `manual/manual.pdf`.
2. Copy `vivado/out/magic_chess.bit`, `magic_chess.hwh` and `sw/` to the PYNQ; `make -C sw/c libengine.so`.
3. `python3 sw/pynq/bringup.py` checks the ID register, walks the LEDs and shows the reeds.
4. From `sw/pynq`, as root: `hw = ChessHW("magic_chess.bit"); Game(hw, show=HdmiOut(hw.ol)).play()`
   (`HdmiOut` is in `hdmi.py`; leave `show` out to play without a screen).
   Without the physical board: `sudo python3 play_keyboard.py [white|black] [max depth]`.

Wiring that turns out mirrored is fixed with the switches at the top of
`sw/pynq/chess_hw.py`, not by resoldering.

## Things to know

- **The VDMA must be stopped before the bitstream is reloaded.** Read data the PS has already fetched
  stays in its HP0 FIFO across a reload, and the next run then shows every picture shifted sideways with
  the colours rotated, more so after each such reload, until the board is rebooted. `HdmiOut` stops the
  VDMA at exit and `ChessHW` stops one left running by a killed process; `ChessHW` prints a warning if
  the FIFO already holds stale words. `HdmiOut.status()` (bridge locked / FIFO flags) does not see this fault.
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
