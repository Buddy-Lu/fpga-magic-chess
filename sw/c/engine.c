// engine.c - software chess engine.
// Used three ways: ARM baseline for the NPS comparison, golden model for the RTL
// testbenches, and rules library for the PYNQ game loop (via ctypes).
// Move order, evaluation and search are kept identical to rtl/search.sv so that
// score, best move and node count can be compared bit for bit.
#include <stdint.h>
#include <string.h>

typedef uint64_t U64;
enum { P, N, B, R, Q, K };

// Squares: a1 = 0, h1 = 7, a8 = 56. castle bits: 0 WK, 1 WQ, 2 BK, 3 BQ.
// ep: 0 = none, else 0x40 | square behind the pawn that just double-pushed.
typedef struct { U64 bb[2][6]; uint8_t side, castle, ep; } Pos;
// Move: from[5:0], to[11:6], promo[14:12] (0 = none, else piece N..Q).
typedef uint16_t Move;

#define MATE 30000
#define INF  32000
#define FA 0x0101010101010101ULL
#define FH 0x8080808080808080ULL

// Simplified Evaluation Function (T. Michniewski). Written rank 8 first, as on a diagram.
static const int16_t MAT[6] = { 100, 320, 330, 500, 900, 0 };
static const int8_t PST[6][64] = {
 {  0,  0,  0,  0,  0,  0,  0,  0,  50, 50, 50, 50, 50, 50, 50, 50,
   10, 10, 20, 30, 30, 20, 10, 10,   5,  5, 10, 25, 25, 10,  5,  5,
    0,  0,  0, 20, 20,  0,  0,  0,   5, -5,-10,  0,  0,-10, -5,  5,
    5, 10, 10,-20,-20, 10, 10,  5,   0,  0,  0,  0,  0,  0,  0,  0 },
 {-50,-40,-30,-30,-30,-30,-40,-50, -40,-20,  0,  0,  0,  0,-20,-40,
  -30,  0, 10, 15, 15, 10,  0,-30, -30,  5, 15, 20, 20, 15,  5,-30,
  -30,  0, 15, 20, 20, 15,  0,-30, -30,  5, 10, 15, 15, 10,  5,-30,
  -40,-20,  0,  5,  5,  0,-20,-40, -50,-40,-30,-30,-30,-30,-40,-50 },
 {-20,-10,-10,-10,-10,-10,-10,-20, -10,  0,  0,  0,  0,  0,  0,-10,
  -10,  0,  5, 10, 10,  5,  0,-10, -10,  5,  5, 10, 10,  5,  5,-10,
  -10,  0, 10, 10, 10, 10,  0,-10, -10, 10, 10, 10, 10, 10, 10,-10,
  -10,  5,  0,  0,  0,  0,  5,-10, -20,-10,-10,-10,-10,-10,-10,-20 },
 {  0,  0,  0,  0,  0,  0,  0,  0,   5, 10, 10, 10, 10, 10, 10,  5,
   -5,  0,  0,  0,  0,  0,  0, -5,  -5,  0,  0,  0,  0,  0,  0, -5,
   -5,  0,  0,  0,  0,  0,  0, -5,  -5,  0,  0,  0,  0,  0,  0, -5,
   -5,  0,  0,  0,  0,  0,  0, -5,   0,  0,  0,  5,  5,  0,  0,  0 },
 {-20,-10,-10, -5, -5,-10,-10,-20, -10,  0,  0,  0,  0,  0,  0,-10,
  -10,  0,  5,  5,  5,  5,  0,-10,  -5,  0,  5,  5,  5,  5,  0, -5,
    0,  0,  5,  5,  5,  5,  0, -5, -10,  5,  5,  5,  5,  5,  0,-10,
  -10,  0,  5,  0,  0,  0,  0,-10, -20,-10,-10, -5, -5,-10,-10,-20 },
 {-30,-40,-40,-50,-50,-40,-40,-30, -30,-40,-40,-50,-50,-40,-40,-30,
  -30,-40,-40,-50,-50,-40,-40,-30, -30,-40,-40,-50,-50,-40,-40,-30,
  -20,-30,-30,-40,-40,-30,-30,-20, -10,-20,-20,-20,-20,-20,-20,-10,
   20, 20,  0,  0,  0,  0, 20, 20,  20, 30, 10,  0,  0, 10, 30, 20 },
};
// Value of a white piece on sq; a black piece on sq is worth -val(pc, sq ^ 56).
int val(int pc, int sq) { return MAT[pc] + PST[pc][sq ^ 56]; }

static U64 knight(U64 b) {
    U64 h1 = ((b >> 1) & ~FH) | ((b << 1) & ~FA);
    U64 h2 = ((b >> 2) & ~(FH | FH >> 1)) | ((b << 2) & ~(FA | FA << 1));
    return (h1 << 16) | (h1 >> 16) | (h2 << 8) | (h2 >> 8);
}
static U64 king(U64 b) {
    U64 a = ((b << 1) & ~FA) | ((b >> 1) & ~FH);
    b |= a;
    return a | (b << 8) | (b >> 8);
}
// Directions 0..3 orthogonal (N S E W), 4..7 diagonal.
static const int DF[8] = { 0, 0, 1, -1, 1, -1, 1, -1 }, DR[8] = { 1, -1, 0, 0, 1, 1, -1, -1 };
static U64 ray(int sq, U64 occ, int d0, int d1) {
    U64 a = 0;
    for (int d = d0; d < d1; d++)
        for (int f = sq & 7, r = sq >> 3;;) {
            f += DF[d]; r += DR[d];
            if (f < 0 || f > 7 || r < 0 || r > 7) break;
            U64 b = 1ULL << (r * 8 + f);
            a |= b;
            if (occ & b) break;
        }
    return a;
}
static U64 occ_of(const Pos *p, int c) {
    return p->bb[c][P] | p->bb[c][N] | p->bb[c][B] | p->bb[c][R] | p->bb[c][Q] | p->bb[c][K];
}
static int attacked(const Pos *p, int sq, int by) {
    U64 b = 1ULL << sq, occ = occ_of(p, 0) | occ_of(p, 1);
    const U64 *a = p->bb[by];
    U64 pawn = by ? (((b << 9) & ~FA) | ((b << 7) & ~FH)) : (((b >> 9) & ~FH) | ((b >> 7) & ~FA));
    return (pawn & a[P]) || (knight(b) & a[N]) || (king(b) & a[K])
        || (ray(sq, occ, 4, 8) & (a[B] | a[Q])) || (ray(sq, occ, 0, 4) & (a[R] | a[Q]));
}
int in_check(const Pos *p) { return attacked(p, __builtin_ctzll(p->bb[p->side][K]), p->side ^ 1); }

// Pseudo-legal target squares of the side-to-move piece on sq.
static U64 targets(const Pos *p, int sq) {
    int us = p->side, them = us ^ 1;
    U64 own = occ_of(p, us), opp = occ_of(p, them), all = own | opp, b = 1ULL << sq;
    if (p->bb[us][P] & b) {
        U64 e = opp | (p->ep ? 1ULL << (p->ep & 63) : 0);
        if (!us) {
            U64 one = (b << 8) & ~all;
            return one | (((one & 0xFF0000ULL) << 8) & ~all) | ((((b << 9) & ~FA) | ((b << 7) & ~FH)) & e);
        }
        U64 one = (b >> 8) & ~all;
        return one | (((one & 0xFF0000000000ULL) >> 8) & ~all) | ((((b >> 7) & ~FA) | ((b >> 9) & ~FH)) & e);
    }
    if (p->bb[us][N] & b) return knight(b) & ~own;
    if (p->bb[us][B] & b) return ray(sq, all, 4, 8) & ~own;
    if (p->bb[us][R] & b) return ray(sq, all, 0, 4) & ~own;
    if (p->bb[us][Q] & b) return ray(sq, all, 0, 8) & ~own;
    U64 t = king(b) & ~own;
    int o = us * 56, rights = p->castle >> (us * 2);
    if ((rights & 1) && !(all & (0x60ULL << o)) && !attacked(p, o + 4, them) && !attacked(p, o + 5, them))
        t |= 0x40ULL << o;
    if ((rights & 2) && !(all & (0x0EULL << o)) && !attacked(p, o + 4, them) && !attacked(p, o + 3, them))
        t |= 0x04ULL << o;
    return t;
}

void make_move(const Pos *p, Move m, Pos *o) {
    static const uint8_t CLR[64] = { [0] = 2, [4] = 3, [7] = 1, [56] = 8, [60] = 12, [63] = 4 };
    int us = p->side, them = us ^ 1, from = m & 63, to = (m >> 6) & 63, pr = m >> 12, pc = 0;
    U64 fb = 1ULL << from, tb = 1ULL << to;
    *o = *p;
    while (!(p->bb[us][pc] & fb)) pc++;
    for (int i = 0; i < 6; i++) o->bb[them][i] &= ~tb;
    o->bb[us][pc] &= ~fb;
    o->bb[us][pr ? pr : pc] |= tb;
    o->ep = 0;
    if (pc == P) {
        if (p->ep == (0x40 | to)) o->bb[them][P] &= ~(us ? tb << 8 : tb >> 8);
        if ((from ^ to) == 16) o->ep = 0x40 | ((from + to) >> 1);
    }
    if (pc == K && to - from == 2) o->bb[us][R] ^= (tb << 1) | (tb >> 1);
    if (pc == K && from - to == 2) o->bb[us][R] ^= (tb >> 2) | (tb << 1);
    o->castle &= ~(CLR[from] | CLR[to]);
    o->side = them;
}

// Order: from-square ascending, to-square ascending, promotions Q R B N. Same as the RTL.
static int gen_pseudo(const Pos *p, Move *mv) {
    int n = 0, us = p->side;
    for (U64 f = occ_of(p, us); f; f &= f - 1) {
        int from = __builtin_ctzll(f), pawn = (p->bb[us][P] >> from) & 1;
        for (U64 t = targets(p, from); t; t &= t - 1) {
            int to = __builtin_ctzll(t);
            if (pawn && (to >= 56 || to < 8))
                for (int pr = Q; pr >= N; pr--) mv[n++] = from | to << 6 | pr << 12;
            else
                mv[n++] = from | to << 6;
        }
    }
    return n;
}
static int legal_after(const Pos *c) {  // c = position after the move; mover's king must be safe
    return !attacked(c, __builtin_ctzll(c->bb[c->side ^ 1][K]), c->side);
}
int legal_moves(const Pos *p, Move *out) {
    Move mv[256]; Pos c; int n = gen_pseudo(p, mv), k = 0;
    for (int i = 0; i < n; i++) { make_move(p, mv[i], &c); if (legal_after(&c)) out[k++] = mv[i]; }
    return k;
}

U64 perft(const Pos *p, int depth) {
    Move mv[256]; Pos c; U64 cnt = 0; int n = gen_pseudo(p, mv);
    for (int i = 0; i < n; i++) {
        make_move(p, mv[i], &c);
        if (legal_after(&c)) cnt += depth == 1 ? 1 : perft(&c, depth - 1);
    }
    return cnt;
}

int eval(const Pos *p) {  // from the side to move's point of view
    int s = 0;
    for (int pc = 0; pc < 6; pc++) {
        for (U64 b = p->bb[0][pc]; b; b &= b - 1) s += val(pc, __builtin_ctzll(b));
        for (U64 b = p->bb[1][pc]; b; b &= b - 1) s -= val(pc, __builtin_ctzll(b) ^ 56);
    }
    return p->side ? -s : s;
}

// ponytail: plain fixed-depth fail-hard alpha-beta. No quiescence, move ordering or
// transposition table, so play has a horizon effect; add them (in both C and RTL) if
// strength matters more than the 1:1 hardware comparison.
static int ab(const Pos *p, int depth, int ply, int alpha, int beta, Move *best, U64 *nodes) {
    Move mv[256]; Pos c; int n = gen_pseudo(p, mv), legal = 0;
    for (int i = 0; i < n; i++) {
        make_move(p, mv[i], &c);
        if (!legal_after(&c)) continue;
        legal = 1; ++*nodes;
        int s = depth == 1 ? -eval(&c) : -ab(&c, depth - 1, ply + 1, -beta, -alpha, 0, nodes);
        if (s > alpha) {
            alpha = s;
            if (best) *best = mv[i];
            if (s >= beta) return s;
        }
    }
    if (!legal) return in_check(p) ? -MATE + ply : 0;
    return alpha;
}
// depth >= 1. nodes = number of legal moves made. *best is left 0 when there is no legal move.
int search(const Pos *p, int depth, int alpha, int beta, Move *best, U64 *nodes) {
    *best = 0; *nodes = 0;
    return ab(p, depth, 0, alpha, beta, best, nodes);
}

// FEN: board, side, castling, en passant. Move counters are ignored.
int pos_fen(Pos *p, const char *s) {
    static const char L[] = "PNBRQKpnbrqk";
    memset(p, 0, sizeof *p);
    for (int r = 7, f = 0; *s && *s != ' '; s++) {
        const char *q = strchr(L, *s);
        if (*s == '/') { r--; f = 0; }
        else if (*s >= '1' && *s <= '8') f += *s - '0';
        else if (q && r >= 0 && f < 8) { int i = q - L; p->bb[i / 6][i % 6] |= 1ULL << (r * 8 + f++); }
        else return -1;
    }
    if (*s++ != ' ' || (*s != 'w' && *s != 'b')) return -1;
    p->side = *s++ == 'b';
    if (*s == ' ') s++;
    for (; *s && *s != ' '; s++) {
        const char *q = strchr("KQkq", *s);
        if (q) p->castle |= 1 << (q - "KQkq");
    }
    if (*s == ' ') s++;
    if (s[0] >= 'a' && s[0] <= 'h' && s[1] >= '1' && s[1] <= '8') p->ep = 0x40 | ((s[1] - '1') * 8 + s[0] - 'a');
    return (p->bb[0][K] && p->bb[1][K]) ? 0 : -1;
}
