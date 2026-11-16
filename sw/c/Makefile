CC ?= gcc
CFLAGS ?= -O2 -Wall -Wextra

test: test.c engine.c
	$(CC) $(CFLAGS) test.c -o $@

# Shared library loaded by sw/pynq/game.py (build this on the board).
libengine.so: engine.c
	$(CC) $(CFLAGS) -shared -fPIC engine.c -o $@

check: test
	./test

# Regenerate the RTL evaluation tables and testbench vectors from the C model.
gen: test
	./test gen ../../rtl/pst_pkg.sv ../../tb/vectors.svh

clean:
	rm -f test test.exe libengine.so

.PHONY: check gen clean
