// test.c - self-check, RTL vector generator and benchmark for engine.c.
//   test               run perft + search self-checks, exit non-zero on failure
//   test gen PST ZOB VEC [cfg [n [nodes]]]  write rtl/pst_pkg.sv, rtl/zob_pkg.sv, tb/vectors.svh
//   test bench [d]     time perft and alpha-beta at depth d (default 5), print NPS
#include "engine.c"
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#define START "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -"
#define KIWI  "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq -"
#define POS3  "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - -"
#define POS4  "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq -"
#define POS5  "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ -"

// Published perft results (chessprogramming.org/Perft_Results). sim = depth used in RTL simulation.
static const struct { const char *name, *fen; int n, sim; U64 want[5]; } PERFT[] = {
    { "startpos", START, 5, 4, { 20, 400, 8902, 197281, 4865609 } },
    { "kiwipete", KIWI,  4, 3, { 48, 2039, 97862, 4085603 } },
    { "pos3",     POS3,  5, 4, { 14, 191, 2812, 43238, 674624 } },
    { "pos4",     POS4,  4, 3, { 6, 264, 9467, 422333 } },
    { "pos5",     POS5,  4, 3, { 44, 1486, 62379, 2103487 } },
};
static const struct { const char *name, *fen; int depth; } SEARCH[] = {
    { "startpos", START, 4 }, { "kiwipete", KIWI, 3 }, { "pos3", POS3, 4 }, { "pos4", POS4, 3 },
    { "pos5", POS5, 3 }, { "kiwipete_d1", KIWI, 1 },
    { "mate_in_1", "6k1/5ppp/8/8/8/8/8/R3K3 w Q -", 2 },
    { "stalemate", "7k/5Q2/6K1/8/8/8/8/8 b - -", 2 },
    { "checkmated", "R5k1/5ppp/8/8/8/8/8/4K3 b - -", 3 },
};
#define LEN(a) (int)(sizeof(a) / sizeof *(a))

static Pos fen(const char *s) {
    Pos p;
    if (pos_fen(&p, s)) { fprintf(stderr, "bad FEN: %s\n", s); exit(2); }
    return p;
}

// Incremental hash equals the hash computed from scratch on every node of a perft tree.
static int hash_walk(const Pos *p, U64 h, int depth) {
    Move mv[256]; Pos c; int n = gen_pseudo(p, mv), bad = 0;
    for (int i = 0; i < n; i++) {
        make_move(p, mv[i], &c);
        if (!legal_after(&c)) continue;
        U64 hc = hash_after(p, &c, mv[i], h);
        if (hc != hash_of(&c)) bad++;
        else if (depth > 1) bad += hash_walk(&c, hc, depth - 1);
    }
    return bad;
}

static int self_test(void) {
    int fail = 0;
    for (int i = 0; i < LEN(PERFT); i++) {
        Pos p = fen(PERFT[i].fen);
        for (int d = 1; d <= PERFT[i].n; d++) {
            U64 got = perft(&p, d);
            int ok = got == PERFT[i].want[d - 1];
            printf("%s perft %-9s d%d = %llu%s\n", ok ? "PASS" : "FAIL", PERFT[i].name, d,
                   (unsigned long long)got, ok ? "" : "  <-- mismatch");
            fail += !ok;
        }
    }
    // Search sanity: finds the back-rank mate, scores stalemate 0 and a mated root -MATE.
    Move best; U64 nodes; Pos p;
    p = fen(SEARCH[6].fen);
    int s = search(&p, 2, -INF, INF, &best, &nodes), ok = s == MATE - 1 && best == (0 | 56 << 6);
    printf("%s search mate_in_1 score %d best %04x\n", ok ? "PASS" : "FAIL", s, best); fail += !ok;
    p = fen(SEARCH[7].fen);
    s = search(&p, 2, -INF, INF, &best, &nodes); ok = s == 0 && best == 0;
    printf("%s search stalemate score %d\n", ok ? "PASS" : "FAIL", s); fail += !ok;
    p = fen(SEARCH[8].fen);
    s = search(&p, 3, -INF, INF, &best, &nodes); ok = s == -MATE;
    printf("%s search checkmated score %d\n", ok ? "PASS" : "FAIL", s); fail += !ok;
    for (int i = 0; i < LEN(PERFT); i++) {
        p = fen(PERFT[i].fen); int bad = hash_walk(&p, hash_of(&p), 3);
        printf("%s incremental hash %s d3\n", bad ? "FAIL" : "PASS", PERFT[i].name); fail += bad != 0;
    }
    // Move order: the staged order is a permutation of the generation order.
    for (int i = 0; i < LEN(PERFT); i++) {
        p = fen(PERFT[i].fen);
        Move a[256], b[256]; int na = gen_pseudo(&p, a), nb = gen_caps(&p, b);
        for (int k = 0; k < na; k++) if (!is_capture(&p, a[k])) b[nb++] = a[k];
        int same = na == nb;
        for (int k = 0; k < na && same; k++) {
            int found = 0;
            for (int j = 0; j < nb; j++) found += a[k] == b[j];
            same = found == 1;
        }
        printf("%s staged move order %s\n", same ? "PASS" : "FAIL", PERFT[i].name); fail += !same;
    }
    // legal_moves agrees with perft depth 1.
    Move mv[256]; p = fen(KIWI); ok = legal_moves(&p, mv) == 48;
    printf("%s legal_moves kiwipete\n", ok ? "PASS" : "FAIL"); fail += !ok;
    printf(fail ? "\n%d FAILED\n" : "\nALL PASS\n", fail);
    return fail != 0;
}

static void put_pos(FILE *f, const Pos *p) {
    fprintf(f, "780'h%03x", p->ep << 5 | p->castle << 1 | p->side);
    for (int i = 11; i >= 0; i--) fprintf(f, "_%016llx", (unsigned long long)p->bb[i / 6][i % 6]);
    fprintf(f, ", 64'h%016llx", (unsigned long long)hash_of(p));
}
static void put_keys(FILE *f, const char *name, const U64 *k, int n) {
    fprintf(f, "  localparam logic [63:0] %s [%d] = '{", name, n);
    for (int i = 0; i < n; i++) fprintf(f, "%s64'h%016llx", i ? (i % 4 ? ", " : ",\n    ") : "\n    ", (unsigned long long)k[i]);
    fprintf(f, "};\n");
}

static U64 rng = 88172645463325252ULL;
static unsigned rnd(void) { rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17; return (unsigned)rng; }
// One search vector: the deepest search (up to dmax) that stays under `budget` nodes.
// The probe searches run on a copy of the TT so that C and RTL see the same TT history.
static Tte tt_save[1 << TT_BITS];
static void scratch_search(const Pos *p, int depth, Move *best, U64 *nodes) {
    U64 st[6];
    memcpy(tt_save, tt, sizeof tt); memcpy(st, stat, sizeof st);
    search(p, depth, -INF, INF, best, nodes);
    memcpy(tt, tt_save, sizeof tt); memcpy(stat, st, sizeof st);
}
static void put_search(FILE *f, const char *name, const Pos *p, int depth, U64 budget) {
    Move best; U64 nodes;
    if (!depth)
        for (depth = 1; depth < 15; depth++) {
            scratch_search(p, depth + 1, &best, &nodes);
            if (nodes > budget) break;
        }
    int s = search(p, depth, -INF, INF, &best, &nodes);
    fprintf(f, "run(\"search %s d%d\", ", name, depth); put_pos(f, p);
    fprintf(f, ", %d, 0, 64'd0, %d, 15'h%04x, %llu);\n", depth, s, best, (unsigned long long)nodes);
}

static int gen(const char *pkg, const char *zob, const char *vec, int npos, U64 budget) {
    FILE *f = fopen(pkg, "w");
    if (!f) { perror(pkg); return 1; }
    fprintf(f, "// Generated by `sw/c/test gen` from engine.c - do not edit.\n"
               "// VAL[piece][square] = material + piece-square value of a white piece.\n"
               "package pst_pkg;\n  localparam logic signed [11:0] VAL [6][64] = '{\n");
    for (int pc = 0; pc < 6; pc++) {
        fprintf(f, "    '{");
        for (int sq = 0; sq < 64; sq++) fprintf(f, "%s%d", sq ? ", " : "", val(pc, sq));
        fprintf(f, "}%s\n", pc < 5 ? "," : "");
    }
    fprintf(f, "  };\n  // eval2 terms. KD[phase][sq] = phase-blended king value minus the VAL king value,\n"
               "  // sq indexed like PST (white king: square ^ 56, black king: square).\n"
               "  localparam logic signed [15:0] PASSED [8] = '{");
    for (int r = 0; r < 8; r++) fprintf(f, "%s%d", r ? ", " : "", PASSED[r]);
    fprintf(f, "};\n  localparam logic signed [15:0] DOUBLED = %d, ISOLATED = %d, BISHOP_PAIR = %d, ROOK_OPEN = %d, ROOK_HALF = %d;\n",
            DOUBLED, ISOLATED, BISHOP_PAIR, ROOK_OPEN, ROOK_HALF);
    fprintf(f, "  localparam logic signed [15:0] KD [17][64] = '{\n");
    for (int ph = 0; ph <= 16; ph++) {
        fprintf(f, "    '{");
        for (int sq = 0; sq < 64; sq++)
            fprintf(f, "%s%d", sq ? ", " : "", ((PST[K][sq] * ph + KEG[sq] * (16 - ph)) >> 4) - PST[K][sq]);
        fprintf(f, "}%s\n", ph < 16 ? "," : "");
    }
    fprintf(f, "  };\nendpackage\n");
    fclose(f);

    zinit();
    if (!(f = fopen(zob, "w"))) { perror(zob); return 1; }
    fprintf(f, "// Generated by `sw/c/test gen` from engine.c - do not edit.\n"
               "// Zobrist keys: piece on square = rotl(ZP[colour*6 + piece], sq) ^ ZS[sq].\n"
               "package zob_pkg;\n");
    put_keys(f, "ZP", ZP, 12); put_keys(f, "ZS", ZS, 64); put_keys(f, "ZC", ZC, 16); put_keys(f, "ZE", ZE, 8);
    fprintf(f, "  localparam logic [63:0] ZSIDE = 64'h%016llx;\nendpackage\n", (unsigned long long)ZSIDE);
    fclose(f);

    if (!(f = fopen(vec, "w"))) { perror(vec); return 1; }
    fprintf(f, "// Generated by `sw/c/test gen` from engine.c - do not edit.\n"
               "// Configuration: qs %d tt %d killer %d nmp %d lmr %d eval2 %d. The TT is cleared once\n"
               "// before the first run and kept between runs, so their order matters.\n"
               "// run(name, pos, hash, depth, perft, leaves, score, best, nodes)\n",
            cfg.qs, cfg.tt, cfg.killer, cfg.nmp, cfg.lmr, cfg.eval2);
    tt_clear();
    for (int i = 0; i < LEN(PERFT); i++) {
        Pos p = fen(PERFT[i].fen);
        for (int d = 1; d <= PERFT[i].sim; d++) {
            fprintf(f, "run(\"perft %s d%d\", ", PERFT[i].name, d); put_pos(f, &p);
            fprintf(f, ", %d, 1, 64'd%llu, 0, 15'h0, 0);\n", d, (unsigned long long)PERFT[i].want[d - 1]);
        }
    }
    for (int i = 0; i < LEN(SEARCH); i++) {
        Pos p = fen(SEARCH[i].fen);
        put_search(f, SEARCH[i].name, &p, SEARCH[i].depth, 0);
    }
    // Positions from self-play games (random first plies, then depth-3 moves), one every 5 plies;
    // the last npos/8 get a 10x node budget so that deep-search features (null move, LMR) run.
    for (int g = 0, k = 0, total = npos + npos / 8; k < total; g++) {
        Pos p = fen(START);
        for (int ply = 0; ply < 160 && k < total; ply++) {
            Move mv[256], m, b; U64 nodes; int n = legal_moves(&p, mv);
            if (!n) break;
            if (ply >= 6 && ply % 5 == 0) {
                char name[32]; snprintf(name, sizeof name, "game%d_ply%d", g, ply);
                put_search(f, name, &p, 0, k < npos ? budget : 10 * budget); k++;
            }
            if (ply < 6) m = mv[rnd() % n];
            else { scratch_search(&p, 3, &b, &nodes); m = b; }
            Pos c; make_move(&p, m, &c); p = c;
        }
    }
    fprintf(f, "// Coverage: %llu TT cutoffs, %llu TT moves, %llu null-move cutoffs, %llu killers, "
               "%llu LMR reductions, %llu LMR re-searches\n",
            (unsigned long long)stat[0], (unsigned long long)stat[1], (unsigned long long)stat[2],
            (unsigned long long)stat[3], (unsigned long long)stat[4], (unsigned long long)stat[5]);
    fclose(f);
    return 0;
}

static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }
static void bench(int d) {
    Pos p = fen(KIWI); Move best; U64 nodes;
    double t = now(); U64 n = perft(&p, d - 1); t = now() - t;
    printf("perft  kiwipete d%d: %llu leaves, %.3f s, %.0f leaves/s\n", d - 1, (unsigned long long)n, t, n / t);
    t = now(); int s = search(&p, d, -INF, INF, &best, &nodes); t = now() - t;
    printf("search kiwipete d%d: score %d best %04x, %llu nodes, %.3f s, %.0f nodes/s\n",
           d, s, best, (unsigned long long)nodes, t, nodes / t);
}

int main(int argc, char **argv) {
    // test gen PST ZOB VEC [cfg [positions [node budget]]]
    if (argc >= 5 && !strcmp(argv[1], "gen")) {
        if (argc > 5) cfg = cfg_parse(argv[5]);
        return gen(argv[2], argv[3], argv[4], argc > 6 ? atoi(argv[6]) : 90, argc > 7 ? strtoull(argv[7], 0, 10) : 4000);
    }
    if (argc >= 2 && !strcmp(argv[1], "bench")) { bench(argc > 2 ? atoi(argv[2]) : 5); return 0; }
    return self_test();
}
