// tb_axi.sv - whole PL block through its AXI4-Lite port, the way the PS drives it.
`timescale 1ns / 1ps
module tb_axi;
  logic clk = 0, rstn = 0;
  logic [8:0] awaddr = 0, araddr = 0;
  logic [31:0] wdata = 0, rdata;
  logic awvalid = 0, awready, wvalid = 0, wready, bvalid, bready = 0;
  logic arvalid = 0, arready, rvalid, rready = 0;
  logic [1:0] bresp, rresp;
  logic [7:0] row_n, col_n;
  logic led_din;
  logic [63:0] board = 64'hFFFF_0000_0000_FFFF;
  int fails = 0;

  magic_chess #(.CLK_HZ(100_000_000), .ROW_HZ(1_000_000), .DEBOUNCE(4), .LEDS_PER_SQ(2)) dut (
    .s_axi_aclk(clk), .s_axi_aresetn(rstn),
    .s_axi_awaddr(awaddr), .s_axi_awprot(3'b0), .s_axi_awvalid(awvalid), .s_axi_awready(awready),
    .s_axi_wdata(wdata), .s_axi_wstrb(4'hF), .s_axi_wvalid(wvalid), .s_axi_wready(wready),
    .s_axi_bresp(bresp), .s_axi_bvalid(bvalid), .s_axi_bready(bready),
    .s_axi_araddr(araddr), .s_axi_arprot(3'b0), .s_axi_arvalid(arvalid), .s_axi_arready(arready),
    .s_axi_rdata(rdata), .s_axi_rresp(rresp), .s_axi_rvalid(rvalid), .s_axi_rready(rready),
    .row_n(row_n), .col_n(col_n), .led_din(led_din)
  );
  always #5 clk = ~clk;

  always_comb
    for (int c = 0; c < 8; c++) begin
      col_n[c] = 1'b1;
      for (int r = 0; r < 8; r++) if (!row_n[r] && board[r*8+c]) col_n[c] = 1'b0;
    end

  task automatic wr(input logic [8:0] a, input logic [31:0] d);
    @(negedge clk);
    awaddr = a; wdata = d; awvalid = 1; wvalid = 1; bready = 1;
    wait (awready && wready);
    @(negedge clk);
    awvalid = 0; wvalid = 0;
    wait (bvalid);
    @(negedge clk);
    bready = 0;
  endtask
  task automatic rd(input logic [8:0] a, output logic [31:0] d);
    @(negedge clk);
    araddr = a; arvalid = 1; rready = 1;
    wait (arready);
    @(negedge clk);
    arvalid = 0;
    wait (rvalid);
    d = rdata;
    @(negedge clk);
    rready = 0;
  endtask
  task automatic expect_reg(input string name, input logic [8:0] a, input logic [31:0] want);
    logic [31:0] d;
    rd(a, d);
    if (d !== want) fails++;
    $display("%s %s: %h (want %h)", d === want ? "PASS" : "FAIL", name, d, want);
  endtask

  // Starting position, bitboard index = colour*6 + piece.
  localparam logic [63:0] START [12] = '{
    64'h000000000000FF00, 64'h42, 64'h24, 64'h81, 64'h08, 64'h10,
    64'h00FF000000000000, 64'h42 << 56, 64'h24 << 56, 64'h81 << 56, 64'h08 << 56, 64'h10 << 56 };

  logic [31:0] d;
  initial begin
    repeat (4) @(negedge clk);
    rstn = 1;
    repeat (4) @(negedge clk);

    expect_reg("ID", 9'h000, 32'h43485331);

    for (int i = 0; i < 12; i++) begin
      wr(9'h040 + 9'(i * 8), START[i][31:0]);
      wr(9'h044 + 9'(i * 8), START[i][63:32]);
    end
    wr(9'h00C, 32'h01E);                        // white to move, all castling rights
    expect_reg("BB readback (black king hi)", 9'h09C, 32'h10000000);
    wr(9'h0A0, 32'h1f755829);                   // hash_of(start position)
    wr(9'h0A4, 32'he65aebae);
    expect_reg("HASH readback hi", 9'h0A4, 32'he65aebae);

    wr(9'h004, 32'h08);                         // clear the TT: busy for 32K clocks
    rd(9'h008, d);
    if (!d[0]) fails++;
    $display("%s TT clear busy", d[0] ? "PASS" : "FAIL");
    do rd(9'h008, d); while (d[0]);

    wr(9'h004, 32'hC1);                         // alpha-beta, depth 12: long enough to abort
    repeat (3000) @(negedge clk);
    expect_reg("busy before abort", 9'h008, 32'h1);
    wr(9'h004, 32'h04);                         // abort
    expect_reg("aborted + done", 9'h008, 32'h6);

    wr(9'h004, 32'h33);                         // perft, depth 3, start
    do rd(9'h008, d); while (!d[1]);
    expect_reg("perft 3 leaves lo", 9'h028, 32'd8902);
    expect_reg("perft 3 leaves hi", 9'h02C, 32'd0);
    rd(9'h038, d);
    if (d == 0) fails++;
    $display("%s cycle counter: %0d clocks", d != 0 ? "PASS" : "FAIL", d);

    wr(9'h004, 32'h21);                         // alpha-beta, depth 2, start
    do rd(9'h008, d); while (!d[1]);
    rd(9'h01C, d);
    // any legal first move: from rank 1-2, to rank 3-4
    if (!(d[5:0] < 16 && d[11:6] >= 16 && d[11:6] < 32)) fails++;
    $display("%s search best move %h", (d[5:0] < 16 && d[11:6] >= 16 && d[11:6] < 32) ? "PASS" : "FAIL", d);

    expect_reg("occupancy lo", 9'h030, 32'h0000FFFF);
    expect_reg("occupancy hi", 9'h034, 32'hFFFF0000);

    wr(9'h100, 32'h00123456);
    wr(9'h1FC, 32'h00ABCDEF);
    expect_reg("LED 0 readback", 9'h100, 32'h00123456);
    expect_reg("LED 63 readback", 9'h1FC, 32'h00ABCDEF);

    // LEDS_PER_SQ = 2: strip LEDs 0 and 1 show square 0, LED 2 shows square 1 (sent as G R B).
    wr(9'h104, 32'h00C0FFEE);
    wait (dut.u.u_led.gap);
    wait (!dut.u.u_led.gap);
    for (int i = 0; i < 3; i++) begin
      logic [23:0] grb, want;
      realtime t;
      for (int b = 23; b >= 0; b--) begin
        @(posedge led_din); t = $realtime;
        @(negedge led_din); grb[b] = ($realtime - t) > 600.0;
      end
      want = i < 2 ? 24'h341256 : 24'hFFC0EE;
      if (grb !== want) fails++;
      $display("%s strip LED %0d: GRB %h (want %h)", grb === want ? "PASS" : "FAIL", i, grb, want);
    end

    if (fails == 0) $display("ALL PASS"); else $display("%0d FAILED", fails);
    $finish;
  end
endmodule
