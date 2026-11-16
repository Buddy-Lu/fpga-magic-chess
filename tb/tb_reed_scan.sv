// tb_reed_scan.sv - reed matrix scanner against a model of the diode matrix.
`timescale 1ns / 1ps
module tb_reed_scan;
  localparam int DIV = 20, DEB = 4;            // fast scan for simulation
  localparam int SCAN = DIV * 8;               // clocks per full board scan

  logic clk = 0, rst = 1;
  logic [7:0] row_n, col_n;
  logic [63:0] occ, board = '0;
  int fails = 0;

  reed_scan #(.CLK_HZ(DIV * 1000), .ROW_HZ(1000), .DEBOUNCE(DEB)) dut (.*);
  always #5 clk = ~clk;

  // Matrix with one diode per switch: a column is low only if a closed switch
  // sits on a row that is driven low.
  always_comb
    for (int c = 0; c < 8; c++) begin
      col_n[c] = 1'b1;
      for (int r = 0; r < 8; r++) if (!row_n[r] && board[r*8+c]) col_n[c] = 1'b0;
    end

  // Exactly one row low at any time, otherwise the diodes cannot prevent ghosting.
  always @(posedge clk) if (!rst && $countones(~row_n) != 1) begin
    $display("FAIL more than one row driven low: %b", row_n);
    fails++;
  end

  task automatic check(input string name, input logic [63:0] want);
    bit ok = occ === want;
    if (!ok) fails++;
    $display("%s %s: occ %h (want %h)", ok ? "PASS" : "FAIL", name, occ, want);
  endtask
  task automatic scans(input int n);
    repeat (n * SCAN) @(posedge clk);
  endtask

  initial begin
    repeat (4) @(posedge clk);
    rst = 0;
    scans(DEB + 2);
    check("empty board", 64'h0);

    board = 64'hFFFF_0000_0000_FFFF;           // starting position
    scans(DEB + 2);
    check("start position", 64'hFFFF_0000_0000_FFFF);

    board = 64'h0;                             // three corners of a rectangle: a1, h1, a8
    board[0] = 1; board[7] = 1; board[56] = 1;
    scans(DEB + 2);
    check("no ghost on h8", 64'h0100_0000_0000_0081);

    board[27] = 1;                             // d4 closes for less than the debounce time
    scans(DEB - 2);
    board[27] = 0;
    scans(DEB + 2);
    check("short glitch ignored", 64'h0100_0000_0000_0081);

    repeat (6) begin                           // contact bounce, then stable
      board[27] = ~board[27];
      scans(1);
    end
    board[27] = 1;
    scans(DEB + 2);
    check("bounce then closed", 64'h0100_0000_0800_0081);

    board[0] = 0;                              // piece lifted
    scans(DEB + 2);
    check("piece lifted", 64'h0100_0000_0800_0080);

    if (fails == 0) $display("ALL PASS"); else $display("%0d FAILED", fails);
    $finish;
  end
endmodule
