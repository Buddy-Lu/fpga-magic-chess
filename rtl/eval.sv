// eval.sv - material + piece-square evaluation, two-stage adder tree.
// score (side to move's point of view) is valid two clocks after pos; a new
// position can be fed every clock.
module eval
  import chess_pkg::*;
  import pst_pkg::*;
(
  input  logic               clk,
  input  pos_t               pos,
  output logic signed [15:0] score
);
  logic signed [15:0] rank_sum [8];
  logic               side_q;

  always_ff @(posedge clk) begin
    for (int r = 0; r < 8; r++) begin
      logic signed [15:0] s;
      s = '0;
      for (int f = 0; f < 8; f++)
        for (int pc = 0; pc < 6; pc++) begin
          if (pos.bb[pc][r*8+f])     s += VAL[pc][r*8+f];
          if (pos.bb[6 + pc][r*8+f]) s -= VAL[pc][(r*8+f) ^ 56];
        end
      rank_sum[r] <= s;
    end
    side_q <= pos.side;
  end

  always_ff @(posedge clk) begin
    logic signed [15:0] t;
    t = '0;
    for (int r = 0; r < 8; r++) t += rank_sum[r];
    score <= side_q ? -t : t;
  end
endmodule
