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
// Pieces of colour by that attack sq.
static U64 attackers_to(const Pos *p, int sq, int by) {
    U64 b = 1ULL << sq, occ = occ_of(p, 0) | occ_of(p, 1);
    const U64 *a = p->bb[by];
    U64 pawn = by ? (((b << 9) & ~FA) | ((b << 7) & ~FH)) : (((b >> 9) & ~FH) | ((b >> 7) & ~FA));
    return (pawn & a[P]) | (knight(b) & a[N]) | (king(b) & a[K])
         | (ray(sq, occ, 4, 8) & (a[B] | a[Q])) | (ray(sq, occ, 0, 4) & (a[R] | a[Q]));
}
static int attacked(const Pos *p, int sq, int by) { return attackers_to(p, sq, by) != 0; }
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

// ---- search configuration ----
// Runtime switches so that old and new versions can play each other (sw/c/match.c).
// The RTL implements the default configuration; `test gen` writes vectors with it.
// qs = quiescence search + staged move order (all other switches need it).
typedef struct { int qs, tt, killer, nmp, lmr, eval2; } Cfg;
Cfg cfg = { 1, 1, 1, 1, 1, 1 };
// "qs,tt,killer,nmp,lmr,eval2" (any subset; "base" = none).
Cfg cfg_parse(const char *s) {
    Cfg c = { !!strstr(s, "qs"), !!strstr(s, "tt"), !!strstr(s, "killer"),
              !!strstr(s, "nmp"), !!strstr(s, "lmr"), !!strstr(s, "eval2") };
    return c;
}

// ---- evaluation terms added by cfg.eval2 (all bitboard logic, parallel in rtl/eval.sv) ----
// King table for the endgame (same source as PST), blended with the middlegame one by phase.
static const int8_t KEG[64] = {
  -50,-40,-30,-20,-20,-30,-40,-50, -30,-20,-10,  0,  0,-10,-20,-30,
  -30,-10, 20, 30, 30, 20,-10,-30, -30,-10, 30, 40, 40, 30,-10,-30,
  -30,-10, 30, 40, 40, 30,-10,-30, -30,-10, 20, 30, 30, 20,-10,-30,
  -30,-30,  0,  0,  0,  0,-30,-30, -50,-30,-30,-30,-30,-30,-30,-50 };
static const int16_t PASSED[8] = { 0, 5, 10, 20, 35, 60, 100, 0 };  // by rank from the pawn's side
enum { DOUBLED = -12, ISOLATED = -12, BISHOP_PAIR = 30, ROOK_OPEN = 20, ROOK_HALF = 10 };
static U64 nfill(U64 b) { b |= b << 8; b |= b << 16; return b | b << 32; }
static U64 sfill(U64 b) { b |= b >> 8; b |= b >> 16; return b | b >> 32; }
static U64 sides(U64 b) { return ((b << 1) & ~FA) | ((b >> 1) & ~FH); }
static int pc(U64 b) { return __builtin_popcountll(b); }
// Game phase 0 (bare kings) .. 16+ (opening): minors 1, rooks 2, queens 4, capped at 16.
static int phase(const Pos *p) {
    U64 mi = p->bb[0][N] | p->bb[0][B] | p->bb[1][N] | p->bb[1][B];
    int ph = pc(mi) + 2 * pc(p->bb[0][R] | p->bb[1][R]) + 4 * pc(p->bb[0][Q] | p->bb[1][Q]);
    return ph > 16 ? 16 : ph;
}
// White's extra score (black's terms subtracted); sq ^ 56 flips a square to white's view.
static int eval2(const Pos *p) {
    U64 wp = p->bb[0][P], bp = p->bb[1][P], wf = sfill(nfill(wp)), bf = sfill(nfill(bp));
    U64 wpass = wp & ~(sfill(bp >> 8) | sides(sfill(bp >> 8)));
    U64 bpass = bp & ~(nfill(wp << 8) | sides(nfill(wp << 8)));
    int s = 0, ph = phase(p);
    for (U64 b = wpass; b; b &= b - 1) s += PASSED[__builtin_ctzll(b) >> 3];
    for (U64 b = bpass; b; b &= b - 1) s -= PASSED[7 - (__builtin_ctzll(b) >> 3)];
    s += DOUBLED * (pc(wp & nfill(wp << 8)) - pc(bp & sfill(bp >> 8)));
    s += ISOLATED * (pc(wp & ~sides(wf)) - pc(bp & ~sides(bf)));
    s += BISHOP_PAIR * ((pc(p->bb[0][B]) >= 2) - (pc(p->bb[1][B]) >= 2));
    s += ROOK_OPEN * (pc(p->bb[0][R] & ~(wf | bf)) - pc(p->bb[1][R] & ~(wf | bf)));
    s += ROOK_HALF * (pc(p->bb[0][R] & ~wf & bf) - pc(p->bb[1][R] & ~bf & wf));
    int wk = __builtin_ctzll(p->bb[0][K]) ^ 56, bk = __builtin_ctzll(p->bb[1][K]);
    // replace the middlegame king value by the phase blend (arithmetic shift = floor)
    s += ((PST[K][wk] * ph + KEG[wk] * (16 - ph)) >> 4) - PST[K][wk];
    s -= ((PST[K][bk] * ph + KEG[bk] * (16 - ph)) >> 4) - PST[K][bk];
    return s;
}

int eval(const Pos *p) {  // from the side to move's point of view
    int s = 0;
    for (int pc = 0; pc < 6; pc++) {
        for (U64 b = p->bb[0][pc]; b; b &= b - 1) s += val(pc, __builtin_ctzll(b));
        for (U64 b = p->bb[1][pc]; b; b &= b - 1) s -= val(pc, __builtin_ctzll(b) ^ 56);
    }
    if (cfg.eval2) s += eval2(p);
    return p->side ? -s : s;
}

U64 node_limit = ~0ULL;  // the search stops (and returns garbage) once this many nodes are made
int (*should_stop)(void);  // optional, polled every 1024 nodes (time control in uci.c)
static U64 next_poll;
static int out_of_budget(U64 nodes) {
    if (nodes >= node_limit) return 1;
    if (!should_stop || nodes < next_poll) return 0;
    next_poll = nodes + 1024;
    return should_stop();
}
int stopped;
// Feature counters for test coverage: TT cutoffs, TT moves tried, null cutoffs, killers tried, LMR, LMR re-searches.
U64 stat[6];

// ---- Zobrist hashing ----
// ponytail: key(piece, sq) = rotl(ZP[piece], sq) ^ ZS[sq] keeps the RTL key ROMs tiny;
// a full 768-entry table would be stronger if collisions ever show up.
U64 ZP[12], ZS[64], ZC[16], ZE[8], ZSIDE;
static U64 splitmix(U64 *s) {
    U64 z = (*s += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}
static void zinit(void) {
    static int done;
    if (done) return;
    U64 s = 2026;
    for (int i = 0; i < 12; i++) ZP[i] = splitmix(&s);
    for (int i = 0; i < 64; i++) ZS[i] = splitmix(&s);
    for (int i = 0; i < 16; i++) ZC[i] = splitmix(&s);
    for (int i = 0; i < 8; i++) ZE[i] = splitmix(&s);
    ZSIDE = splitmix(&s);
    done = 1;
}
static U64 rotl(U64 x, int r) { return r ? x << r | x >> (64 - r) : x; }
static U64 zkey(int pc12, int sq) { return rotl(ZP[pc12], sq) ^ ZS[sq]; }
U64 hash_of(const Pos *p) {
    zinit();
    U64 h = ZC[p->castle] ^ (p->ep ? ZE[p->ep & 7] : 0) ^ (p->side ? ZSIDE : 0);
    for (int i = 0; i < 12; i++)
        for (U64 b = p->bb[i / 6][i % 6]; b; b &= b - 1) h ^= zkey(i, __builtin_ctzll(b));
    return h;
}
// Hash of c = make_move(p, m), updated from h = hash_of(p).
static U64 hash_after(const Pos *p, const Pos *c, Move m, U64 h) {
    int us = p->side, them = us ^ 1, from = m & 63, to = (m >> 6) & 63, pr = m >> 12, pc = 0;
    while (!(p->bb[us][pc] >> from & 1)) pc++;
    h ^= ZSIDE ^ ZC[p->castle] ^ ZC[c->castle] ^ (p->ep ? ZE[p->ep & 7] : 0) ^ (c->ep ? ZE[c->ep & 7] : 0);
    h ^= zkey(us * 6 + pc, from) ^ zkey(us * 6 + (pr ? pr : pc), to);
    for (int i = 0; i < 6; i++) if (p->bb[them][i] >> to & 1) h ^= zkey(them * 6 + i, to);
    if (pc == P && p->ep == (0x40 | to)) h ^= zkey(them * 6 + P, us ? to + 8 : to - 8);
    if (pc == K && to - from == 2) h ^= zkey(us * 6 + R, to + 1) ^ zkey(us * 6 + R, to - 1);
    if (pc == K && from - to == 2) h ^= zkey(us * 6 + R, to - 2) ^ zkey(us * 6 + R, to + 1);
    return h;
}

// ---- transposition table: 32K entries, always replace (one BRAM entry each in the RTL) ----
#define TT_BITS 15
enum { T_NONE, T_EXACT, T_LOWER, T_UPPER };
typedef struct { uint32_t check; Move move; int16_t score; uint8_t depth, flag; } Tte;
static Tte tt[1 << TT_BITS];
void tt_clear(void) { memset(tt, 0, sizeof tt); }
// Mate scores are stored relative to the node, not to the search root.
static int to_tt(int s, int ply) { return s > MATE - 64 ? s + ply : s < -MATE + 64 ? s - ply : s; }
static int from_tt(int s, int ply) { return s > MATE - 64 ? s - ply : s < -MATE + 64 ? s + ply : s; }

// ---- staged move order (identical in rtl/search.sv) ----
// 1 TT move, 2 captures: victim Q R B N P (en passant counts as a pawn on the ep square),
// victim squares ascending, attackers P N B R Q K, each ascending, promotions Q R B N;
// 3 killer, 4 quiet moves in generation order. A move tried earlier is skipped later.
static int is_promo(const Pos *p, int from, int to) { return (p->bb[p->side][P] >> from & 1) && (to >= 56 || to < 8); }
static int is_capture(const Pos *p, Move m) {
    int to = (m >> 6) & 63;
    return (occ_of(p, p->side ^ 1) >> to & 1) || ((p->bb[p->side][P] >> (m & 63) & 1) && p->ep == (0x40 | to));
}
static int pseudo_ok(const Pos *p, Move m) {
    int from = m & 63, to = (m >> 6) & 63, pr = m >> 12;
    if (!(occ_of(p, p->side) >> from & 1) || !(targets(p, from) >> to & 1)) return 0;
    return is_promo(p, from, to) ? pr >= N && pr <= Q : pr == 0;
}
static int gen_caps(const Pos *p, Move *mv) {
    int n = 0, us = p->side, them = us ^ 1;
    for (int v = Q; v >= P; v--) {
        U64 vic = p->bb[them][v] | (v == P && p->ep ? 1ULL << (p->ep & 63) : 0);
        for (; vic; vic &= vic - 1) {
            int sq = __builtin_ctzll(vic);
            U64 att = attackers_to(p, sq, us);
            if (!(occ_of(p, them) >> sq & 1)) att &= p->bb[us][P];  // ep square: only pawns capture there
            for (int a = P; a <= K; a++)
                for (U64 f = att & p->bb[us][a]; f; f &= f - 1) {
                    int from = __builtin_ctzll(f);
                    if (is_promo(p, from, sq))
                        for (int pr = Q; pr >= N; pr--) mv[n++] = from | sq << 6 | pr << 12;
                    else
                        mv[n++] = from | sq << 6;
                }
        }
    }
    return n;
}

static int has_pieces(const Pos *p) { const U64 *a = p->bb[p->side]; return (a[N] | a[B] | a[R] | a[Q]) != 0; }
static Move killer[32];

// Old baseline: plain fixed-depth alpha-beta in generation order (cfg.qs = 0).
static int ab0(const Pos *p, int depth, int ply, int alpha, int beta, Move *best, U64 *nodes) {
    if (out_of_budget(*nodes)) { stopped = 1; return 0; }
    Move mv[256]; Pos c; int n = gen_pseudo(p, mv), legal = 0;
    for (int i = 0; i < n; i++) {
        make_move(p, mv[i], &c);
        if (!legal_after(&c)) continue;
        legal = 1; ++*nodes;
        int s = depth == 1 ? -eval(&c) : -ab0(&c, depth - 1, ply + 1, -beta, -alpha, 0, nodes);
        if (s > alpha) {
            alpha = s;
            if (best) *best = mv[i];
            if (s >= beta) return s;
        }
    }
    if (!legal) return in_check(p) ? -MATE + ply : 0;
    return alpha;
}

#define MAXPLY 32  // stack frames in the RTL
// Quiescence: stand pat + captures. In check there is no stand pat: all evasions are
// searched (captures, then quiet moves), so a mate at the horizon is seen.
static int qs(const Pos *p, int ply, int alpha, int beta, U64 *nodes) {
    int stand = eval(p), chk = in_check(p), legal = 0;
    if (ply >= MAXPLY - 1) return stand;
    if (!chk) {
        if (stand >= beta) return stand;
        if (stand > alpha) alpha = stand;
    }
    Move mv[256], tmp[256]; Pos c; int n = gen_caps(p, mv);
    if (chk)
        for (int i = 0, m = gen_pseudo(p, tmp); i < m; i++) if (!is_capture(p, tmp[i])) mv[n++] = tmp[i];
    for (int i = 0; i < n; i++) {
        make_move(p, mv[i], &c);
        if (!legal_after(&c)) continue;
        ++*nodes; legal = 1;
        int s = -qs(&c, ply + 1, -beta, -alpha, nodes);
        if (s > alpha) {
            alpha = s;
            if (s >= beta) return s;
        }
    }
    return chk && !legal ? -MATE + ply : alpha;
}

enum { PH_TT, PH_CAP, PH_KILL, PH_QUIET };
static int ab(const Pos *p, U64 h, int depth, int ply, int alpha, int beta, int nullok, Move *best, U64 *nodes) {
    if (depth <= 0) return qs(p, ply, alpha, beta, nodes);
    if (out_of_budget(*nodes)) { stopped = 1; return 0; }
    int chk = in_check(p), alpha0 = alpha;
    Move ttm = 0, k = 0, bm = 0;
    Tte *e = &tt[h & ((1 << TT_BITS) - 1)];
    if (cfg.tt && e->flag && e->check == (uint32_t)(h >> 32)) {
        ttm = e->move;
        if (ply > 0 && e->depth >= depth) {
            int s = from_tt(e->score, ply);
            if (e->flag == T_EXACT || (e->flag == T_LOWER && s >= beta) || (e->flag == T_UPPER && s <= alpha)) { stat[0]++; return s; }
        }
    }
    if (cfg.nmp && nullok && depth >= 3 && ply > 0 && !chk && has_pieces(p)) {
        Pos c = *p;
        c.side ^= 1; c.ep = 0;
        int s = -ab(&c, h ^ ZSIDE ^ (p->ep ? ZE[p->ep & 7] : 0), depth - 3, ply + 1, -beta, -beta + 1, 0, 0, nodes);
        if (stopped) return 0;
        if (s >= beta) { stat[2]++; return beta; }
    }
    Move mv[256], tmp[256]; uint8_t ph[256]; int n = 0;
    if (ttm && pseudo_ok(p, ttm)) { ph[n] = PH_TT; mv[n++] = ttm; stat[1]++; } else ttm = 0;
    for (int i = 0, m = gen_caps(p, tmp); i < m; i++)
        if (tmp[i] != ttm) { ph[n] = PH_CAP; mv[n++] = tmp[i]; }
    if (cfg.killer) {
        k = killer[ply];
        if (k && k != ttm && pseudo_ok(p, k) && !is_capture(p, k)) { ph[n] = PH_KILL; mv[n++] = k; stat[3]++; } else k = 0;
    }
    for (int i = 0, m = gen_pseudo(p, tmp); i < m; i++)
        if (!is_capture(p, tmp[i]) && tmp[i] != ttm && tmp[i] != k) { ph[n] = PH_QUIET; mv[n++] = tmp[i]; }

    Pos c; int legal = 0, quiets = 0, ret;
    for (int i = 0; i < n; i++) {
        make_move(p, mv[i], &c);
        if (!legal_after(&c)) continue;
        legal = 1; ++*nodes;
        U64 hc = hash_after(p, &c, mv[i], h);
        int s;
        if (ph[i] == PH_QUIET && cfg.lmr && depth >= 3 && !chk && quiets >= 3) {
            s = -ab(&c, hc, depth - 2, ply + 1, -beta, -alpha, 1, 0, nodes); stat[4]++;
            if (s > alpha && !stopped) { s = -ab(&c, hc, depth - 1, ply + 1, -beta, -alpha, 1, 0, nodes); stat[5]++; }
        } else
            s = -ab(&c, hc, depth - 1, ply + 1, -beta, -alpha, 1, 0, nodes);
        if (stopped) return 0;
        if (ph[i] == PH_QUIET) quiets++;
        if (s > alpha) {
            alpha = s; bm = mv[i];
            if (best) *best = mv[i];
            if (s >= beta) {
                if (!is_capture(p, mv[i])) killer[ply] = mv[i];
                break;
            }
        }
    }
    ret = legal ? alpha : chk ? -MATE + ply : 0;
    if (cfg.tt) {
        e->check = (uint32_t)(h >> 32);
        e->move  = bm ? bm : ttm;
        e->score = (int16_t)to_tt(ret, ply);
        e->depth = (uint8_t)depth;
        e->flag  = ret <= alpha0 ? T_UPPER : ret >= beta ? T_LOWER : T_EXACT;
    }
    return ret;
}
// depth >= 1. nodes = number of legal moves made. *best is left 0 when there is no legal move.
// The TT is kept between calls (clear it with tt_clear); killers are cleared on every call.
int search(const Pos *p, int depth, int alpha, int beta, Move *best, U64 *nodes) {
    *best = 0; *nodes = 0; stopped = 0; next_poll = 0;
    memset(killer, 0, sizeof killer);
    if (!cfg.qs) return ab0(p, depth, 0, alpha, beta, best, nodes);
    return ab(p, hash_of(p), depth, 0, alpha, beta, 1, best, nodes);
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
