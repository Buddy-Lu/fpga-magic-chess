"""ctypes binding to sw/c/engine.c: chess rules and the software baseline search.

Build the library first (on the board: `make -C ../c libengine.so`).
Squares are 0..63 with a1 = 0, h8 = 63. A move is from | to << 6 | promo << 12.
"""
import ctypes as C
import os

_here = os.path.dirname(os.path.abspath(__file__))
_lib = C.CDLL(os.environ.get("ENGINE_LIB", os.path.join(_here, "..", "c", "libengine.so")))

MATE, INF = 30000, 32000
START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -"


class Pos(C.Structure):
    _fields_ = [("bb", C.c_uint64 * 12), ("side", C.c_uint8), ("castle", C.c_uint8), ("ep", C.c_uint8)]

    def occ(self):
        o = 0
        for b in self.bb:
            o |= b
        return o


_lib.perft.restype = C.c_uint64
_P = C.POINTER(Pos)
_lib.pos_fen.argtypes = [_P, C.c_char_p]
_lib.legal_moves.argtypes = [_P, C.POINTER(C.c_uint16)]
_lib.make_move.argtypes = [_P, C.c_uint16, _P]
_lib.in_check.argtypes = [_P]
_lib.eval.argtypes = [_P]
_lib.perft.argtypes = [_P, C.c_int]
_lib.search.argtypes = [_P, C.c_int, C.c_int, C.c_int, C.POINTER(C.c_uint16), C.POINTER(C.c_uint64)]
_lib.hash_of.argtypes = [_P]
_lib.hash_of.restype = C.c_uint64


class Cfg(C.Structure):
    """Search switches of engine.c (qs, tt, killer, nmp, lmr, eval2); the PL has all of them on."""
    _fields_ = [(n, C.c_int) for n in ("qs", "tt", "killer", "nmp", "lmr", "eval2")]


cfg = Cfg.in_dll(_lib, "cfg")


def fen(s=START_FEN):
    p = Pos()
    if _lib.pos_fen(p, s.encode()):
        raise ValueError("bad FEN: " + s)
    return p


def legal_moves(p):
    buf = (C.c_uint16 * 256)()
    return list(buf[: _lib.legal_moves(p, buf)])


def make(p, m):
    o = Pos()
    _lib.make_move(p, m, o)
    return o


def in_check(p):
    return bool(_lib.in_check(p))


def evaluate(p):
    return _lib.eval(p)


def perft(p, depth):
    return _lib.perft(p, depth)


def search(p, depth, alpha=-INF, beta=INF):
    """Software search, same as the PL (the TT is kept between calls). Returns (score, best move, nodes)."""
    best, nodes = C.c_uint16(), C.c_uint64()
    s = _lib.search(p, depth, alpha, beta, best, nodes)
    return s, best.value, nodes.value


def hash_of(p):
    """Zobrist hash, written to the PL with the position."""
    return _lib.hash_of(p)


def tt_clear():
    _lib.tt_clear()


def uci(m):
    sq = lambda s: "abcdefgh"[s & 7] + str((s >> 3) + 1)
    return sq(m & 63) + sq(m >> 6 & 63) + " nbrq"[m >> 12].strip()
