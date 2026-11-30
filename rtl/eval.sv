// eval.sv - evaluation, same as eval() in sw/c/engine.c, two pipeline stages.
// Material + piece-square tables; with USE_EVAL2 also passed / doubled / isolated pawns,
// bishop pair, rooks on (half-)open files and a king table blended by game phase.
// score (side to move's point of view) is valid two clocks after pos; a new
// position can be fed every clock.
module eval
  import chess_pkg::*;
  import pst_pkg::*;
#(
  parameter bit USE_EVAL2 = 1
) (
  input  logic               clk,
  input  pos_t               pos,
  output logic signed [15:0] score
);
  function automatic logic [6:0] popc(input bb_t b);
    logic [6:0] n;
    n = '0;
    for (int i = 0; i < 64; i++) n += 7'(b[i]);
    return n;
  endfunction
  function automatic bb_t nfill(input bb_t b);
    b |= b << 8; b |= b << 16; return b | b << 32;
  endfunction
  function automatic bb_t sfill(input bb_t b);
    b |= b >> 8; b |= b >> 16; return b | b >> 32;
  endfunction
  function automatic bb_t sides(input bb_t b);
    return ((b << 1) & ~FA) | ((b >> 1) & ~FH);
  endfunction

  logic signed [15:0] rank_sum [8], t2;
  logic [4:0]         ph;
  logic [5:0]         wk, bk;
  logic               side_q;

  always_ff @(posedge clk) begin
    bb_t wp, bp, wf, bf, wpass, bpass, open;
    logic [6:0] p;
    wp    = pos.bb[P];
    bp    = pos.bb[6 + P];
    wf    = sfill(nfill(wp));
    bf    = sfill(nfill(bp));
    wpass = wp & ~(sfill(bp >> 8) | sides(sfill(bp >> 8)));
    bpass = bp & ~(nfill(wp << 8) | sides(nfill(wp << 8)));
    open  = ~(wf | bf);
    for (int r = 0; r < 8; r++) begin
      logic signed [15:0] s;
      s = '0;
      for (int f = 0; f < 8; f++) begin
        for (int pc = 0; pc < 6; pc++) begin
          if (pos.bb[pc][r*8+f])     s += VAL[pc][r*8+f];
          if (pos.bb[6 + pc][r*8+f]) s -= VAL[pc][(r*8+f) ^ 56];
        end
        if (USE_EVAL2 && wpass[r*8+f]) s += PASSED[r];
        if (USE_EVAL2 && bpass[r*8+f]) s -= PASSED[7 - r];
      end
      rank_sum[r] <= s;
    end
    t2 <= DOUBLED * (16'(popc(wp & nfill(wp << 8))) - 16'(popc(bp & sfill(bp >> 8))))
        + ISOLATED * (16'(popc(wp & ~sides(wf))) - 16'(popc(bp & ~sides(bf))))
        + BISHOP_PAIR * (16'(popc(pos.bb[B]) >= 2) - 16'(popc(pos.bb[6 + B]) >= 2))
        + ROOK_OPEN * (16'(popc(pos.bb[R] & open)) - 16'(popc(pos.bb[6 + R] & open)))
        + ROOK_HALF * (16'(popc(pos.bb[R] & ~wf & bf)) - 16'(popc(pos.bb[6 + R] & ~bf & wf)));
    p  = popc(pos.bb[N] | pos.bb[B] | pos.bb[6 + N] | pos.bb[6 + B])
       + 7'd2 * popc(pos.bb[R] | pos.bb[6 + R]) + 7'd4 * popc(pos.bb[Q] | pos.bb[6 + Q]);
    ph <= (p > 7'd16) ? 5'd16 : 5'(p);
    wk <= lsb(pos.bb[K]) ^ 6'd56;
    bk <= lsb(pos.bb[6 + K]);
    side_q <= pos.side;
  end

  always_ff @(posedge clk) begin
    logic signed [15:0] t;
    t = '0;
    for (int r = 0; r < 8; r++) t += rank_sum[r];
    if (USE_EVAL2) t += t2 + KD[ph][wk] - KD[ph][bk];
    score <= side_q ? -t : t;
  end
endmodule
