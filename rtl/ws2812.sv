// ws2812.sv - WS2812B strip driver. Refreshes all N LEDs continuously:
// reset gap, then N x 24 bits (G R B, MSB first), repeat.
// The colour of LED `addr` must be on `rgb` (0xRRGGBB) combinationally.
// Timings are parameters because strips differ between batches; tune them here
// if the LEDs flicker or show wrong colours.
module ws2812 #(
  parameter int CLK_HZ   = 100_000_000,
  parameter int N        = 64,
  parameter int T0H_NS   = 300,  // 280 ns at 25 MHz: WS2812B V5 wants 220-380 ns, and the level shifter stretches the pulse
  parameter int T1H_NS   = 800,
  parameter int TBIT_NS  = 1250,
  parameter int RESET_US = 300
) (
  input  logic                 clk,
  input  logic                 rst,
  output logic [$clog2(N)-1:0] addr,
  input  logic [23:0]          rgb,
  output logic                 dout
);
  localparam int T0H  = int'(64'(T0H_NS)  * CLK_HZ / 1_000_000_000);
  localparam int T1H  = int'(64'(T1H_NS)  * CLK_HZ / 1_000_000_000);
  localparam int TBIT = int'(64'(TBIT_NS) * CLK_HZ / 1_000_000_000);
  localparam int TRST = int'(64'(RESET_US) * CLK_HZ / 1_000_000);

  logic [$clog2(TRST)-1:0] cnt;
  logic [$clog2(N)-1:0]    led;
  logic [4:0]              bitn;
  logic [23:0]             sh;
  logic                    gap;

  wire [23:0] grb = {rgb[15:8], rgb[23:16], rgb[7:0]};
  assign addr = gap ? '0 : led + 1'b1;  // LED to load next

  always_ff @(posedge clk) begin
    if (rst) begin
      gap  <= 1'b1;
      cnt  <= '0;
      dout <= 1'b0;
    end else if (gap) begin
      dout <= 1'b0;
      cnt  <= cnt + 1'b1;
      if (cnt == TRST - 1) begin
        gap  <= 1'b0;
        cnt  <= '0;
        led  <= '0;
        bitn <= 5'd23;
        sh   <= grb;
      end
    end else begin
      dout <= cnt < (sh[23] ? T1H : T0H);
      cnt  <= cnt + 1'b1;
      if (cnt == TBIT - 1) begin
        cnt  <= '0;
        bitn <= bitn - 5'd1;
        sh   <= sh << 1;
        if (bitn == 0) begin
          bitn <= 5'd23;
          sh   <= grb;
          led  <= led + 1'b1;
          if (led == N - 1) gap <= 1'b1;
        end
      end
    end
  end
endmodule
