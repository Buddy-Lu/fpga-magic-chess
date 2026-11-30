CC ?= gcc
CFLAGS ?= -O2 -Wall -Wextra

test: test.c engine.c
	$(CC) $(CFLAGS) test.c -o $@

# Configuration A vs B games (match.sh) and the UCI engine for games against Stockfish.
match: match.c engine.c
	$(CC) $(CFLAGS) match.c -o $@
uci: uci.c engine.c
	$(CC) $(CFLAGS) -static uci.c -o $@

# Shared library loaded by sw/pynq/game.py (build this on the board).
libengine.so: engine.c
	$(CC) $(CFLAGS) -shared -fPIC engine.c -o $@

check: test
	./test

# Regenerate the RTL tables and testbench vectors from the C model.
gen: test
	./test gen ../../rtl/pst_pkg.sv ../../rtl/zob_pkg.sv ../../tb/vectors.svh

clean:
	rm -f test test.exe match match.exe uci uci.exe libengine.so

.PHONY: check gen clean
