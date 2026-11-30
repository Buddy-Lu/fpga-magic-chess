// match.c - engine configuration A vs B, for the Elo gate of each search feature.
//   match A B first last nodes     plays openings first..last-1, each with both colours
// A, B: comma-separated switches from {qs,tt,killer,nmp,lmr,eval2}, or "base".
// Each move gets `nodes` nodes of iterative deepening. Prints "W D L" from A's side.
#include "engine.c"
#include <stdio.h>
#include <stdlib.h>

// Iterative deepening with a node budget; the last finished iteration's move is played.
static Move think(const Pos *p, U64 budget, int *depth) {
    Move bm = 0; U64 used = 0;
    tt_clear();
    for (int d = 1; d <= 16; d++) {
        Move b; U64 n;
        node_limit = budget - used;
        int s = search(p, d, -INF, INF, &b, &n);
        used += n;
        if (stopped) break;
        bm = b; *depth = d;
        if (s > MATE - 100 || s < -MATE + 100 || used >= budget) break;
    }
    node_limit = ~0ULL;
    return bm;
}

static int bare(const Pos *p) {  // no mating material: K vs K, K+minor vs K
    int n = 0;
    for (int c = 0; c < 2; c++) {
        if (p->bb[c][P] | p->bb[c][R] | p->bb[c][Q]) return 0;
        n += __builtin_popcountll(p->bb[c][N] | p->bb[c][B]);
    }
    return n <= 1;
}

static U64 rng;
static unsigned rnd(void) { rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17; return (unsigned)rng; }

// Opening i: 8 random plies, accepted if a depth-3 search from there is roughly level.
static Pos opening(int i) {
    rng = 0x1234567ULL + 977ULL * (U64)i;
    Cfg save = cfg; cfg = cfg_parse("qs");
    for (;;) {
        Pos p; pos_fen(&p, "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -");
        int ok = 1;
        for (int k = 0; k < 8 && ok; k++) {
            Move mv[256]; int n = legal_moves(&p, mv);
            if (!n) ok = 0;
            else { Pos c; make_move(&p, mv[rnd() % n], &c); p = c; }
        }
        Move b; U64 nodes; Move mv[256];
        if (ok && legal_moves(&p, mv) && abs(search(&p, 3, -INF, INF, &b, &nodes)) < 80) { cfg = save; return p; }
    }
}

// Returns 1 white wins, 0 draw, -1 black wins.
static int game(Pos p, Cfg w, Cfg b, U64 budget) {
    U64 hist[1024]; int nh = 0, fifty = 0;
    hist[nh++] = hash_of(&p);
    for (int ply = 0; ply < 400; ply++) {
        Move mv[256];
        if (!legal_moves(&p, mv)) return in_check(&p) ? (p.side ? 1 : -1) : 0;
        if (bare(&p) || fifty >= 100) return 0;
        int reps = 0;
        for (int i = nh - 3; i >= 0; i -= 2) reps += hist[i] == hist[nh - 1];
        if (reps >= 2) return 0;
        cfg = p.side ? b : w;
        int d; Move m = think(&p, budget, &d);
        int quiet = !is_capture(&p, m) && !(p.bb[p.side][P] >> (m & 63) & 1);
        Pos c; make_move(&p, m, &c); p = c;
        fifty = quiet ? fifty + 1 : 0;
        hist[nh++] = hash_of(&p);
    }
    return 0;
}

static void put_fen(const Pos *p) {
    static const char L[] = "PNBRQKpnbrqk";
    for (int r = 7; r >= 0; r--) {
        int gap = 0;
        for (int f = 0; f < 8; f++) {
            int c = -1;
            for (int i = 0; i < 12; i++) if (p->bb[i / 6][i % 6] >> (r * 8 + f) & 1) c = i;
            if (c < 0) { gap++; continue; }
            if (gap) printf("%d", gap);
            gap = 0; putchar(L[c]);
        }
        if (gap) printf("%d", gap);
        if (r) putchar('/');
    }
    printf(" %c ", p->side ? 'b' : 'w');
    if (!p->castle) putchar('-');
    for (int i = 0; i < 4; i++) if (p->castle >> i & 1) putchar("KQkq"[i]);
    if (p->ep) printf(" %c%c 0 1\n", 'a' + (p->ep & 7), '1' + ((p->ep & 63) >> 3));
    else printf(" - 0 1\n");
}

int main(int argc, char **argv) {
    if (argc == 3 && !strcmp(argv[1], "epd")) {  // the openings as FEN lines, for fastchess
        for (int i = 0; i < atoi(argv[2]); i++) { Pos p = opening(i); put_fen(&p); }
        return 0;
    }
    if (argc == 6 && !strcmp(argv[1], "depth")) {  // match depth CFG first last nodes: depths reached
        cfg = cfg_parse(argv[2]);
        int sum = 0, n = 0; U64 budget = strtoull(argv[5], 0, 10);
        for (int i = atoi(argv[3]); i < atoi(argv[4]); i++, n++) { Pos p = opening(i); int d = 0; cfg = cfg_parse(argv[2]); think(&p, budget, &d); sum += d; }
        printf("%d %d\n", sum, n);
        return 0;
    }
    if (argc != 6) { fprintf(stderr, "usage: match A B first last nodes | match epd n | match depth CFG first last nodes\n"); return 2; }
    Cfg a = cfg_parse(argv[1]), b = cfg_parse(argv[2]);
    int first = atoi(argv[3]), last = atoi(argv[4]); U64 budget = strtoull(argv[5], 0, 10);
    int w = 0, d = 0, l = 0;
    for (int i = first; i < last; i++) {
        Pos p = opening(i);
        int r1 = game(p, a, b, budget), r2 = -game(p, b, a, budget);
        w += (r1 > 0) + (r2 > 0); d += !r1 + !r2; l += (r1 < 0) + (r2 < 0);
    }
    printf("%d %d %d\n", w, d, l);
    return 0;
}
