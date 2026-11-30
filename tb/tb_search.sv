// tb_search.sv - perft and search results of rtl/search.sv against the C model.
// Expected values come from tb/vectors.svh (written by `sw/c/test gen` with the same
// feature switches as the parameters below). The TT is cleared once, then kept.
`timescale 1ns / 1ps
module tb_search #(
  parameter bit USE_TT = 1, USE_KILLER = 1, USE_NMP = 1, USE_LMR = 1, USE_EVAL2 = 1
);
  import chess_pkg::*;

  logic clk = 0, rst = 1, start = 0, clear = 0, perft;
  logic [3:0] depth;
  pos_t pos;
  logic [63:0] hash;
  logic busy, done, aborted;
  logic signed [15:0] score;
  move_t best;
  logic [47:0] nodes;
  logic [63:0] leaves;
  int fails = 0;
  longint cycles = 0, s_cycles = 0, s_nodes = 0;

  search #(.USE_TT(USE_TT), .USE_KILLER(USE_KILLER), .USE_NMP(USE_NMP), .USE_LMR(USE_LMR), .USE_EVAL2(USE_EVAL2)) dut (
    .clk, .rst, .start, .clear, .abort(1'b0), .perft, .depth, .alpha_in(-INF), .beta_in(INF),
    .pos_in(pos), .hash_in(hash), .busy, .done, .aborted, .score, .best, .nodes, .leaves);

  always #5 clk = ~clk;
  always @(posedge clk) cycles++;

  task automatic run(input string name, input logic [779:0] p, input logic [63:0] h, input int d, input bit pf,
                     input logic [63:0] exp_leaves, input int exp_score, input logic [14:0] exp_best,
                     input longint exp_nodes);
    longint c0;
    bit ok;
    @(negedge clk);
    pos = p; hash = h; depth = 4'(d); perft = pf; start = 1;
    @(negedge clk);
    start = 0; c0 = cycles;
    wait (done);
    @(negedge clk);
    if (pf) ok = leaves == exp_leaves;
    else begin
      ok = score == 16'(exp_score) && best == exp_best && nodes == 48'(exp_nodes);
      s_cycles += cycles - c0;
      s_nodes  += nodes;
    end
    if (!ok) fails++;
    if (pf) $display("%s %s: leaves %0d (want %0d), %0d cycles", ok ? "PASS" : "FAIL", name, leaves, exp_leaves, cycles - c0);
    else    $display("%s %s: score %0d best %h nodes %0d (want %0d %h %0d), %0d cycles", ok ? "PASS" : "FAIL",
                     name, score, best, nodes, exp_score, exp_best, exp_nodes, cycles - c0);
  endtask

  initial begin
    repeat (4) @(negedge clk);
    rst = 0;
    @(negedge clk);
    clear = 1;
    @(negedge clk);
    clear = 0;
    wait (!busy);
    `include "vectors.svh"
    $display("search runs: %0d nodes in %0d cycles = %0.2f cycles/node", s_nodes, s_cycles, real'(s_cycles) / s_nodes);
    if (fails == 0) $display("ALL PASS"); else $display("%0d FAILED", fails);
    $finish;
  end
endmodule
