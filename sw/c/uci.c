// uci.c - minimal UCI front end for engine.c, so the engine can play Stockfish under fastchess.
// Same search as the PL; the only addition is a clock that stops it (should_stop).
#include "engine.c"
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static double t0, limit;
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }
static int time_up(void) { return now() - t0 > limit; }

static void to_uci(Move m, char *o) {
    sprintf(o, "%c%c%c%c", 'a' + (m & 7), '1' + ((m >> 3) & 7), 'a' + ((m >> 6) & 7), '1' + ((m >> 9) & 7));
    if (m >> 12) { o[4] = " nbrq"[m >> 12]; o[5] = 0; }
}
static int play(Pos *p, const char *s) {
    Move mv[256]; char u[8]; int n = legal_moves(p, mv);
    for (int i = 0; i < n; i++) {
        to_uci(mv[i], u);
        if (!strncmp(u, s, strlen(u)) && (s[strlen(u)] == 0 || s[strlen(u)] == ' ' || s[strlen(u)] == '\n')) {
            Pos c; make_move(p, mv[i], &c); *p = c; return 1;
        }
    }
    return 0;
}

int main(void) {
    char line[16384]; Pos p;
    setvbuf(stdout, NULL, _IONBF, 0);
    pos_fen(&p, "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -");
    should_stop = time_up;
    while (fgets(line, sizeof line, stdin)) {
        if (!strncmp(line, "uci", 3) && (line[3] == '\n' || line[3] == '\r')) printf("id name FPGAMagicChess\nid author group7\nuciok\n");
        else if (!strncmp(line, "isready", 7)) printf("readyok\n");
        else if (!strncmp(line, "ucinewgame", 10)) tt_clear();
        else if (!strncmp(line, "position", 8)) {
            char *s = strstr(line, "fen ");
            if (s) pos_fen(&p, s + 4);
            else pos_fen(&p, "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -");
            if ((s = strstr(line, " moves "))) {
                for (s += 7; *s && *s != '\n'; ) {
                    play(&p, s);
                    while (*s && *s != ' ' && *s != '\n') s++;
                    while (*s == ' ') s++;
                }
            }
        } else if (!strncmp(line, "go", 2)) {
            double mine = 0, inc = 0, mt = 0; char *s;
            if ((s = strstr(line, p.side ? "btime " : "wtime "))) mine = atof(s + 6) / 1000;
            if ((s = strstr(line, p.side ? "binc " : "winc "))) inc = atof(s + 5) / 1000;
            if ((s = strstr(line, "movetime "))) mt = atof(s + 9) / 1000;
            limit = mt ? mt * 0.9 : mine / 25 + inc * 0.8;
            if (!mt && limit > mine * 0.4) limit = mine * 0.4;
            t0 = now();
            Move bm = 0; Move mv[256];
            if (legal_moves(&p, mv)) bm = mv[0];
            for (int d = 1; d <= 16; d++) {
                Move b; U64 n;
                int sc = search(&p, d, -INF, INF, &b, &n);
                if (stopped) break;
                if (b) bm = b;
                printf("info depth %d score cp %d nodes %llu time %d\n", d, sc, (unsigned long long)n, (int)((now() - t0) * 1000));
                if (sc > MATE - 100 || sc < -MATE + 100 || now() - t0 > limit * 0.5) break;
            }
            char u[8]; to_uci(bm, u);
            printf("bestmove %s\n", u);
        } else if (!strncmp(line, "quit", 4)) break;
    }
    return 0;
}
