// tb_search.sv - perft and alpha-beta results of rtl/search.sv against the C model.
// Expected values come from tb/vectors.svh (written by `sw/c/test gen`).
`timescale 1ns / 1ps
module tb_search;
  import chess_pkg::*;

  logic clk = 0, rst = 1, start = 0, perft;
  logic [3:0] depth;
  pos_t pos;
  logic busy, done;
  logic signed [15:0] score;
  move_t best;
  logic [47:0] nodes;
  logic [63:0] leaves;
  int fails = 0;
  longint cycles = 0;

  search dut (.clk, .rst, .start, .perft, .depth, .alpha_in(-INF), .beta_in(INF), .pos_in(pos),
              .busy, .done, .score, .best, .nodes, .leaves);

  always #5 clk = ~clk;
  always @(posedge clk) cycles++;

  task automatic run(input string name, input logic [779:0] p, input int d, input bit pf,
                     input logic [63:0] exp_leaves, input int exp_score, input logic [14:0] exp_best,
                     input longint exp_nodes);
    longint c0;
    bit ok;
    @(negedge clk);
    pos = p; depth = 4'(d); perft = pf; start = 1;
    @(negedge clk);
    start = 0; c0 = cycles;
    wait (done);
    @(negedge clk);
    if (pf) ok = leaves == exp_leaves;
    else    ok = score == 16'(exp_score) && best == exp_best && nodes == 48'(exp_nodes);
    if (!ok) fails++;
    if (pf) $display("%s %s: leaves %0d (want %0d), %0d cycles", ok ? "PASS" : "FAIL", name, leaves, exp_leaves, cycles - c0);
    else    $display("%s %s: score %0d best %h nodes %0d (want %0d %h %0d), %0d cycles", ok ? "PASS" : "FAIL",
                     name, score, best, nodes, exp_score, exp_best, exp_nodes, cycles - c0);
  endtask

  initial begin
    repeat (4) @(negedge clk);
    rst = 0;
    `include "vectors.svh"
    if (fails == 0) $display("ALL PASS"); else $display("%0d FAILED", fails);
    $finish;
  end
endmodule
