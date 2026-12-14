# FPGA Magic Chess

A chess engine in FPGA logic on a PYNQ-Z2, playing on a physical board that senses
pieces with an 8x8 reed-switch matrix and shows its moves with 64 WS2812B LEDs.
NTHU FPGA hands-on final project, Group 7.

The ARM core handles the game and the root of the search. Whole subtrees are handed
to the FPGA, which generates moves on 64-bit bitboards, evaluates and runs
alpha-beta on its own stack, so the processor/logic boundary is crossed once per
subtree instead of once per position.

## Status

The PYNQ-Z2 runs the 25 MHz bitstream with the upgraded search (PYNQ v2.5 image), and games have been
played on the physical board.

| Part | State |
|---|---|
| C engine (`sw/c`) | 22 perft counts match the published values (start position to depth 5, Kiwipete to depth 4, three more positions) |
| RTL search (`rtl/search.sv`) | In simulation: 17 perft counts match; 9 alpha-beta runs give the same score, best move and node count as the C engine |
| Reed scanner, LED driver, AXI wrapper | Pass their testbenches (debounce, no ghosting, WS2812B pulse widths inside the datasheet window, register access) |
| Bitstream | With the upgraded search (TT, killers, null move, LMR): builds for xc7z020clg400-1 at 25 MHz (the search's move-generation path is about 28 ns) with the 720p HDMI output fed from its own 50 MHz clock, worst slack +1.73 ns, 45 % of LUTs, in 11 minutes. On the board (`board_check.py`, 2026-12-01): 22 perft counts match the published values (five positions, up to 4,865,609 leaves), and 30 alpha-beta runs (five positions, depth 1 to 6, TT cleared before each) give the same score, best move and node count as the C engine on the ARM core with every feature on |
| Game logic (`sw/pynq/game.py`), lobby (`lobby.py`) | Tested on a PC against a simulated board: 6 human-side games, move recognition, root search equals full search, levels, draw rules, 3 engine vs engine games, saved records and stats, the lobby menu keys, scripted USB mouse / keyboard moves, menu clicks and the promotion picker, dead reeds (forced setup, purple squares, clicked moves, a reed found dead during a game) and the board test. On the board: 7 games from the lobby (against the FPGA on the physical board, FPGA vs FPGA, two players), recorded in `games.jsonl` and `board.log` |
| `chess_hw.py` (MMIO), `bringup.py` | The search path and the reed reads are used in the board games above |
| HDMI screen (`sw/pynq/hdmi.py`) | The earlier yellow status screen was shown correctly on a monitor (a frame took about 0.15 s to draw and 0.5 s to write). The current dark screen with player bars, move list and lobby, and the piece slides, selection marks and mouse pointer, are rendered and checked on a PC only; these write into the displayed frame and are **not yet seen on the board** |
| HDMI output in the block design | `vivado/build.tcl`: clk_wiz (74.25 MHz pixel clock, 100 MHz for the VDMA side), AXI VDMA, video timing controller (fixed 720p), AXI4-Stream to video out with an asynchronous FIFO, Digilent rgb2dvi (`vivado/ip/digilent`, MIT), and a GPIO with the bridge's locked / underflow / overflow flags |
| Physical board | Built; games have been played on it (see above) |

Speed, measured on the board at 25 MHz with every search feature on: the PL searches about 2.3 M nodes/s
(about 11 clocks per node), the same C engine on the ARM core about 0.07 M nodes/s. These figures count search
clocks only. Each `hw.search()` call also costs about 0.3 ms in Python (loading the position and polling).
The earlier 50 MHz bitstream with plain alpha-beta searched 8.4 to 9.3 M nodes/s (about 5.7 clocks per node).

The PS root searches the first move with the full window and every other move with a zero window (PVS),
re-searching only a move that beats it. On the board (`bench_pvs.py`, five positions, TT cleared per run) this
makes iterative deepening to depth 8 1.36 times as fast in total (up to 1.77 times in one position), and within
3 s or 5 s it finishes one or two plies deeper in 8 of 10 cases, never fewer. Depths 1 to 5 take the same time.

`ChessHW` reads and writes the registers through a memoryview of pynq's mapping and skips a register whose
value has not changed. On the PYNQ v2.5 image `mmio.write` takes about 29 us and `mmio.read` about 19 us, the
memoryview about 5 us and 2 us, and the children of one position share most of their bitboards. This cut the
Python cost of one `hw.search()` from about 1.2 ms to 0.3 ms. Measured on the board against the previous
`chess_hw.py`, five positions: a level's move now takes Beginner 0.05 → 0.02 s, Casual 0.11 → 0.04 s,
Club 0.21 → 0.11 s, Strong 0.56 → 0.40 s (and it now always finishes its 5 plies within 1.5 s), Expert
0.97 → 0.70 s, and the analysis behind a human move's label 0.28 → 0.15 s. Search results are unchanged.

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
          lobby.py (levels, FPGA vs FPGA, saved games and stats), pieces/ (cburnett piece images)
          usb_input.py (USB keyboard and mouse on the PYNQ), effects.py (move labels, LED shows)
          board_check.py (on the board: PL perft and alpha-beta against the C engine),
          bench_pvs.py (on the board: root search with and without PVS)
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

# bitstream (about 11 minutes); arguments: bit|synth, clock in MHz (default 25), LEDs per square.
# Vivado 2022.1 crashes (TclStackFree) when the checkout path has non-ASCII characters: build from a plain path.
# Needs the PYNQ-Z2 board files (the PS must match the board, or the PL clock is wrong): either installed in
# Vivado, or boards/TUL/pynq-z2 from github.com/Xilinx/XilinxBoardStore copied to vivado/boards/.
vivado -mode batch -source vivado/build.tcl -tclargs bit 25 1
```

`make gen` in `sw/c` regenerates `rtl/pst_pkg.sv` and `tb/vectors.svh`. The C engine is
the reference: change evaluation or move order there first, regenerate, then make the RTL
match.

## On the board

1. Build the hardware with `manual/manual.pdf`.
2. Copy `vivado/out/magic_chess.bit`, `magic_chess.hwh` and `sw/` to the PYNQ; `make -C sw/c libengine.so`.
3. `python3 sw/pynq/bringup.py` checks the ID register, walks the LEDs and shows the reeds.
4. From `sw/pynq`: `sudo python3 lobby.py`, then **Play on board**: pick your colour and the FPGA's
   level, set up the pieces, and play on the physical board (reeds read the moves, LEDs guide, HDMI shows
   the game). The same menu has the typed-move game (no board needed) and FPGA vs FPGA; see below.
   Without the lobby, as root: `hw = ChessHW("magic_chess.bit"); Game(hw, show=HdmiOut(hw.ol)).play()`,
   or the single typed game `sudo python3 play_keyboard.py [white|black] [max depth]`.

Wiring that turns out mirrored is fixed with the switches at the top of
`sw/pynq/chess_hw.py`, not by resoldering.

## Lobby and levels

`lobby.py` runs in the serial or SSH terminal and shows itself on HDMI: up / down (or w / s), Enter,
q to go back, 1-9 to pick. Every finished game is appended to `games.jsonl` next to the bitstream;
the lobby shows the totals, your wins / draws / losses against each level and the last games.
**Board test** is `bringup.py`'s check inside the lobby: one white LED walks from a1 to h8, then every
square whose reed sees a piece glows green and shows a pawn on the screen, until Esc, a right click or Ctrl-C.

A USB keyboard and mouse plugged into the PYNQ work as well (`usb_input.py`, read from `/dev/input`;
the board has one USB host port, so use a hub or a wireless set with one receiver). Menus: arrows,
Enter, Esc, or click an item, wheel, right click for back. In the screen game, drag a piece, or click it and
then its square, or move the white frame with the arrows and press Enter twice; legal squares show dots (rings on
captures). A promotion opens a Q / R / B / N picker (click it, arrows + Enter, or the letter), also on the
physical board, where the reeds cannot tell which piece was put down. Esc or a right click with nothing
picked up leaves a game. The pointer speed is `SPEED` in `usb_input.py`.

Every move gets a label as on chess.com: Brilliant !!, Great !, Best ★, Good ✓, Inaccuracy ?!, Mistake ?,
Blunder ?? (`effects.py`). The label measures the win chance (from the centipawn score) the move gives away
compared with the best move. Brilliant is a best move that leaves material to be taken; Great is the only
move that holds. The FPGA's moves are judged from its own search. Yours get a short extra search of every
move (`ANALYSE_DEPTH` / `ANALYSE_S` in `game.py`, about 0.8 s). The label pops up as a badge on the
square and goes into the move list and `games.jsonl`. Captures, castling and promotions flash their
squares, a check pulses the king, and the end of a game shows a result card on the board, with confetti
for a win. The LED strip plays along: teal sparkles for a brilliant move, a red flash for a blunder, a
rainbow when you win, red when you lose, blue for a draw.

| Level | Depth | Time | Plays randomly among moves within | Random move |
|---|---|---|---|---|
| Beginner ≈400 | 1 | 0.2 s | 250 cp of the best | 15 % |
| Casual ≈800 | 2 | 0.3 s | 120 cp | 5 % |
| Club ≈1200 | 3 | 0.5 s | 50 cp | – |
| Strong ≈1600 | 5 | 1.5 s | 15 cp | – |
| Expert ≈2000 | 8 | 3 s | – | – |
| Max | 16 | 5 s | – | – |

The Elo numbers are estimates, not measured. They can be calibrated on a PC with `sw/c/uci.c` and fastchess
against Stockfish's `UCI_Elo`. Levels with a random pick search every root move with the full window, so
the scores they choose from are values and not alpha-beta bounds.

Piece images: the cburnett set by Colin M. L. Burnett (CC BY-SA 3.0), from Wikimedia Commons.

## Things to know

- **The VDMA must be stopped before the bitstream is reloaded.** Read data the PS has already fetched
  stays in its HP0 FIFO across a reload, and the next run then shows every picture shifted sideways with
  the colours rotated, more so after each such reload, until the board is rebooted. `HdmiOut` stops the
  VDMA at exit and `ChessHW` stops one left running by a killed process; `ChessHW` prints a warning if
  the FIFO already holds stale words. `HdmiOut.status()` (bridge locked / FIFO flags) does not see this fault.
- **A move was not picked up?** Board games from the lobby append every reed change to `board.log` next
  to `games.jsonl`, as the squares that differ from the position (`-e2 +e4`), with timestamps. The log
  also has the FPGA's expected squares and each accepted move. A square that keeps coming and going
  within milliseconds is a flickering reed. One that never shows up is a dead reed or a magnet off the
  sensor.
- **A dead reed does not stop the game.** The position on the screen is the truth and the reeds are only
  an input. A dead square is not read: the position says what is on it, its LED glows purple while it holds
  a piece, and the screen marks it with a purple corner. A square becomes dead when the setup is forced
  (Enter or `f`, or a click on a red square; a click on a dead square reads it again), when a piece clicked
  on the screen, or moved there with clicks, is still not seen by its reed 5 s later, and when the FPGA's move is
  carried out except for a piece no reed sees, still for 5 s (`DEAD_S` in `game.py`). Moves a dead square
  hides are made with the mouse: click the piece (again to let go), then its target, or lift the piece for
  real and click its target. Every game starts with every reed read again: a square forced dead only
  because a piece was missing is not ignored in the next game, and a reed that is really dead glows red
  in the next setup again. `board.log` notes each dead square (`dead reed e4 (setup forced)`).
- **Captures: lift the captured piece first.** Reeds report only which squares are
  occupied. A piece that is merely lifted looks the same as that piece capturing
  something, so a capture is accepted only after the target square has been seen empty.
  Putting every piece back where it was starts the turn over: a piece of the other side that was
  lifted and put back before (or a reed that misread) does not count as seen empty any more.
- **LEDs during your move.** One piece lifted: its legal squares in dim green. A move half carried
  out (both pieces of a capture in the air, the king castled before the rook, an en passant pawn moved
  before the taken pawn is lifted) shows the rest of the move at once in the colours of the FPGA's
  moves: blue = lift a piece here, green = put a piece here. Putting every piece back is no move and
  the LEDs go dark. Only a board that no legal move can come from blinks red, after 3 s still.
  `board.log` notes each guided state (`half done: e1g1, to do -h1 +f1`).
- **Castle king first.** A rook moved first is a legal rook move on its own and is taken as one
  (the same rule as over the board: touching the rook first means a rook move).
- Promotion on the physical board asks for the piece on screen when a USB keyboard or mouse is plugged
  in, and is always a queen without one.
- The PL search: fail-hard alpha-beta with quiescence (captures; all evasions in check),
  TT move / MVV-LVA captures / killer / quiet move order, 32K-entry TT, null move (R = 2)
  and LMR. Subtrees are 0..15 plies; the PS root adds one (PVS, see Speed above), and `think()`
  aborts the PL at the time budget. There is no repetition detection inside the PL search; at the
  root, a move back to a position the game has already seen scores 0 (a draw) without a search, so
  the side that is ahead avoids a repetition and the side that is behind can aim for one.
- The TT keeps its contents between moves; `Game.play()` clears it at the start (CTRL bit 3).
- A game ends by checkmate, stalemate, resignation, threefold repetition (Zobrist hash, en passant square
  included), the 50-move rule, bare kings or one minor piece, or 400 plies.
- The search stack (32 frames) is LUT RAM; the TT uses block RAM.
- 3.3 V data into a 5 V WS2812B strip is marginal; the manual lists a level shifter as the fix.
- The LED strip is assumed to be 30 LED/m so one LED sits under each 33.3 mm square.
  For a 60 LED/m strip build with `LEDS_PER_SQ` = 2.
- Pin numbers in `vivado/pynq_z2.xdc` are from the PYNQ-Z2 master XDC and have not been
  checked against a board.
