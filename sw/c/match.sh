#!/bin/sh
# match.sh A B openings nodes [jobs] - runs match.exe in parallel slices, prints W D L and Elo of A.
# Each opening is played twice (colours swapped), so games = 2 * openings.
A=$1 B=$2 N=$3 NODES=$4 J=${5:-20}
cd "$(dirname "$0")"
EXE=./match.exe; [ -x "$EXE" ] || EXE=./match
tmp=$(mktemp -d)
i=0
while [ $i -lt $J ]; do
    $EXE "$A" "$B" $((N * i / J)) $((N * (i + 1) / J)) "$NODES" > "$tmp/$i" &
    i=$((i + 1))
done
wait
cat "$tmp"/* | awk -v a="$A" -v b="$B" '
    { w += $1; d += $2; l += $3 }
    END {
        n = w + d + l; s = (w + d / 2) / n
        var = (w * (1 - s) ^ 2 + d * (0.5 - s) ^ 2 + l * s ^ 2) / n
        lo = s - 1.96 * sqrt(var / n); hi = s + 1.96 * sqrt(var / n)
        elo = (s <= 0 || s >= 1) ? (s <= 0 ? -999 : 999) : -400 * log(1 / s - 1) / log(10)
        e_lo = (lo <= 0) ? -999 : -400 * log(1 / lo - 1) / log(10)
        e_hi = (hi >= 1) ? 999 : -400 * log(1 / hi - 1) / log(10)
        printf "%s vs %s: +%d =%d -%d (%d games)  Elo %+.0f  [%+.0f, %+.0f]\n", a, b, w, d, l, n, elo, e_lo, e_hi
    }'
rm -rf "$tmp"
