// chess_axi.sv - AXI4-Lite slave around the searcher, reed scanner and LED driver.
//
//   0x000 ID        R   0x43485331 ("CHS1")
//   0x004 CTRL      RW  [0] start (write 1, self-clearing)  [1] perft  [7:4] depth 1..8
//   0x008 STATUS    R   [0] busy  [1] done
//   0x00C MISC      RW  [0] side to move (1 = black)  [4:1] castle WK WQ BK BQ  [11:5] ep {valid, sq}
//   0x010 ALPHA     RW  signed 16 (reset -32000)       0x014 BETA  RW signed 16 (reset 32000)
//   0x018 SCORE     R   signed, sign-extended          0x01C BEST  R  from[5:0] to[11:6] promo[14:12]
//   0x020 NODES     R   lo, 0x024 hi                   0x028 LEAVES R lo, 0x02C hi (perft result)
//   0x030 OCC       R   lo, 0x034 hi  reed occupancy, bit = row*8 + col
//   0x038 CYCLES    R   lo, 0x03C hi  clocks the last search took (for NPS)
//   0x040-0x09C BB  RW  12 bitboards, lo word then hi word; index = colour*6 + piece (P N B R Q K)
//   0x100-0x1FC LED RW  64 colours 0x00RRGGBB, index = square position along the strip
//
// Writes are whole words (WSTRB is ignored).
module chess_axi
  import chess_pkg::*;
#(
  parameter int CLK_HZ   = 100_000_000,
  parameter int ROW_HZ   = 8_000,
  parameter int DEBOUNCE = 16,
  parameter int LEDS_PER_SQ = 1   // 1 for a 30 LED/m strip, 2 for 60 LED/m (two LEDs under each square)
) (
  input  logic        clk,
  input  logic        rstn,
  input  logic [8:0]  awaddr,
  input  logic        awvalid,
  output logic        awready,
  input  logic [31:0] wdata,
  input  logic        wvalid,
  output logic        wready,
  output logic [1:0]  bresp,
  output logic        bvalid,
  input  logic        bready,
  input  logic [8:0]  araddr,
  input  logic        arvalid,
  output logic        arready,
  output logic [31:0] rdata,
  output logic [1:0]  rresp,
  output logic        rvalid,
  input  logic        rready,
  output logic [7:0]  row_n,
  input  logic [7:0]  col_n,
  output logic        led_din
);
  logic rst;
  always_ff @(posedge clk) rst <= ~rstn;

  // ---- registers ----
  logic [31:0]        bbw [24];
  logic [23:0]        led [64];
  logic [11:0]        misc;
  logic               perft, start;
  logic [3:0]         depth;
  logic signed [15:0] alpha, beta, score;
  move_t              best;
  logic               busy, done;
  logic [47:0]        nodes;
  logic [63:0]        leaves, occ, cycles;
  pos_t               pos;

  initial for (int i = 0; i < 64; i++) led[i] = '0;  // LEDs dark after configuration

  always_comb begin
    pos.ep     = misc[11:5];
    pos.castle = misc[4:1];
    pos.side   = misc[0];
    for (int i = 0; i < 12; i++) pos.bb[i] = {bbw[2*i+1], bbw[2*i]};
  end

  // ---- write channel: take AW and W together ----
  wire wr = awvalid && wvalid && !bvalid;
  assign awready = wr;
  assign wready  = wr;
  assign bresp   = 2'b00;

  always_ff @(posedge clk) begin
    start <= 1'b0;
    if (rst) begin
      bvalid <= 1'b0;
      alpha  <= -INF;
      beta   <= INF;
      depth  <= 4'd1;
      perft  <= 1'b0;
      misc   <= '0;
    end else begin
      if (bready) bvalid <= 1'b0;
      if (wr) begin
        bvalid <= 1'b1;
        if (awaddr[8]) led[awaddr[7:2]] <= wdata[23:0];
        else if (awaddr[7:2] >= 6'h10 && awaddr[7:2] < 6'h28) bbw[awaddr[7:2] - 6'h10] <= wdata;
        else case (awaddr[7:2])
          6'h01: begin
            start <= wdata[0];
            perft <= wdata[1];
            depth <= (wdata[7:4] == 0) ? 4'd1 : (wdata[7:4] > 4'd8) ? 4'd8 : wdata[7:4];
          end
          6'h03: misc  <= wdata[11:0];
          6'h04: alpha <= wdata[15:0];
          6'h05: beta  <= wdata[15:0];
          default: ;
        endcase
      end
    end
  end

  // ---- read channel ----
  wire rd = arvalid && !rvalid;
  assign arready = rd;
  assign rresp   = 2'b00;

  always_ff @(posedge clk) begin
    if (rst) rvalid <= 1'b0;
    else begin
      if (rready) rvalid <= 1'b0;
      if (rd) begin
        rvalid <= 1'b1;
        if (araddr[8]) rdata <= {8'd0, led[araddr[7:2]]};
        else if (araddr[7:2] >= 6'h10 && araddr[7:2] < 6'h28) rdata <= bbw[araddr[7:2] - 6'h10];
        else case (araddr[7:2])
          6'h00: rdata <= 32'h43485331;
          6'h01: rdata <= {24'd0, depth, 2'd0, perft, 1'b0};
          6'h02: rdata <= {30'd0, done, busy};
          6'h03: rdata <= {20'd0, misc};
          6'h04: rdata <= 32'(alpha);
          6'h05: rdata <= 32'(beta);
          6'h06: rdata <= 32'(score);
          6'h07: rdata <= {17'd0, best};
          6'h08: rdata <= nodes[31:0];
          6'h09: rdata <= {16'd0, nodes[47:32]};
          6'h0A: rdata <= leaves[31:0];
          6'h0B: rdata <= leaves[63:32];
          6'h0C: rdata <= occ[31:0];
          6'h0D: rdata <= occ[63:32];
          6'h0E: rdata <= cycles[31:0];
          6'h0F: rdata <= cycles[63:32];
          default: rdata <= '0;
        endcase
      end
    end
  end

  always_ff @(posedge clk) begin
    if (start && !busy) cycles <= '0;
    else if (busy) cycles <= cycles + 64'd1;
  end

  // ---- blocks ----
  search u_search (
    .clk, .rst, .start, .perft, .depth, .alpha_in(alpha), .beta_in(beta), .pos_in(pos),
    .busy, .done, .score, .best, .nodes, .leaves
  );

  reed_scan #(.CLK_HZ(CLK_HZ), .ROW_HZ(ROW_HZ), .DEBOUNCE(DEBOUNCE)) u_reed (
    .clk, .rst, .row_n, .col_n, .occ
  );

  // The strip has 64 * LEDS_PER_SQ LEDs; neighbours under one square share a colour.
  logic [$clog2(64 * LEDS_PER_SQ)-1:0] led_addr;
  ws2812 #(.CLK_HZ(CLK_HZ), .N(64 * LEDS_PER_SQ)) u_led (
    .clk, .rst, .addr(led_addr), .rgb(led[6'(led_addr / LEDS_PER_SQ)]), .dout(led_din)
  );
endmodule
