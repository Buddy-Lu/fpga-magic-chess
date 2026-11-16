// magic_chess.v - plain-Verilog top so Vivado can use it as a block-design module
// reference (SystemVerilog tops are not allowed there). The s_axi_* names let IP
// integrator infer the AXI4-Lite interface, clock and reset.
module magic_chess #(
  parameter CLK_HZ   = 100000000,
  parameter ROW_HZ   = 8000,
  parameter DEBOUNCE = 16,
  parameter LEDS_PER_SQ = 1
) (
  input  wire        s_axi_aclk,
  input  wire        s_axi_aresetn,
  input  wire [8:0]  s_axi_awaddr,
  input  wire [2:0]  s_axi_awprot,
  input  wire        s_axi_awvalid,
  output wire        s_axi_awready,
  input  wire [31:0] s_axi_wdata,
  input  wire [3:0]  s_axi_wstrb,
  input  wire        s_axi_wvalid,
  output wire        s_axi_wready,
  output wire [1:0]  s_axi_bresp,
  output wire        s_axi_bvalid,
  input  wire        s_axi_bready,
  input  wire [8:0]  s_axi_araddr,
  input  wire [2:0]  s_axi_arprot,
  input  wire        s_axi_arvalid,
  output wire        s_axi_arready,
  output wire [31:0] s_axi_rdata,
  output wire [1:0]  s_axi_rresp,
  output wire        s_axi_rvalid,
  input  wire        s_axi_rready,
  output wire [7:0]  row_n,    // reed matrix rows, one driven low at a time
  input  wire [7:0]  col_n,    // reed matrix columns, pulled up, low = piece present
  output wire        led_din   // WS2812B data
);
  chess_axi #(.CLK_HZ(CLK_HZ), .ROW_HZ(ROW_HZ), .DEBOUNCE(DEBOUNCE), .LEDS_PER_SQ(LEDS_PER_SQ)) u (
    .clk(s_axi_aclk), .rstn(s_axi_aresetn),
    .awaddr(s_axi_awaddr), .awvalid(s_axi_awvalid), .awready(s_axi_awready),
    .wdata(s_axi_wdata), .wvalid(s_axi_wvalid), .wready(s_axi_wready),
    .bresp(s_axi_bresp), .bvalid(s_axi_bvalid), .bready(s_axi_bready),
    .araddr(s_axi_araddr), .arvalid(s_axi_arvalid), .arready(s_axi_arready),
    .rdata(s_axi_rdata), .rresp(s_axi_rresp), .rvalid(s_axi_rvalid), .rready(s_axi_rready),
    .row_n(row_n), .col_n(col_n), .led_din(led_din)
  );
endmodule
