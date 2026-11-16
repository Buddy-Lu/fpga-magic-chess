// tb_ws2812.sv - measures every pulse of two frames against the WS2812B datasheet
// windows and decodes the stream back into colours.
//   T0H 400 ns, T1H 800 ns, T0L 850 ns, T1L 450 ns, each +-150 ns; reset > 280 us.
`timescale 1ns / 1ps
module tb_ws2812;
  localparam int N = 64;

  logic clk = 0, rst = 1, dout;
  logic [5:0] addr;
  logic [23:0] mem [N], got [N];
  int fails = 0, bad_timing = 0;

  ws2812 #(.CLK_HZ(100_000_000), .N(N)) dut (.clk, .rst, .addr, .rgb(mem[addr]), .dout);
  always #5 clk = ~clk;

  function automatic bit near(input realtime t, input real ns);
    return t > ns - 150.0 && t < ns + 150.0;
  endfunction

  // Receive one frame the way a strip does: decode by high time, latch after the gap.
  task automatic frame(output realtime gap);
    realtime t_rise, t_fall, hi, lo;
    logic [23:0] grb;
    t_fall = $realtime;
    @(posedge dout);
    gap = $realtime - t_fall;
    for (int i = 0; i < N; i++) begin
      for (int b = 23; b >= 0; b--) begin
        t_rise = $realtime;
        @(negedge dout);
        hi = $realtime - t_rise;
        grb[b] = hi > 600.0;
        if (!near(hi, grb[b] ? 800.0 : 400.0)) bad_timing++;
        if (!(i == N - 1 && b == 0)) begin     // last bit is followed by the gap, not a rise
          @(posedge dout);
          lo = $realtime - t_rise - hi;
          if (!near(lo, grb[b] ? 450.0 : 850.0)) bad_timing++;
        end
      end
      got[i] = {grb[15:8], grb[23:16], grb[7:0]};  // back to RGB
    end
  endtask

  task automatic check(input string name);
    realtime gap;
    int wrong = 0;
    bit ok;
    bad_timing = 0;
    frame(gap);
    for (int i = 0; i < N; i++) if (got[i] !== mem[i]) wrong++;
    ok = wrong == 0 && bad_timing == 0 && gap > 280_000.0;
    if (!ok) fails++;
    $display("%s %s: %0d wrong colours, %0d pulses out of window, gap %.1f us",
             ok ? "PASS" : "FAIL", name, wrong, bad_timing, gap / 1000.0);
  endtask

  initial begin
    for (int i = 0; i < N; i++) mem[i] = 24'(i * 24'h040301 + 24'hA5005A);
    mem[0] = 24'hFF0000; mem[1] = 24'h00FF00; mem[2] = 24'h0000FF; mem[N-1] = 24'h000000;
    repeat (4) @(posedge clk);
    rst = 0;
    check("frame 1");
    for (int i = 0; i < N; i++) mem[i] = ~mem[i];
    @(negedge dout);                           // let the frame in flight (mixed data) finish
    wait (dut.gap);
    check("frame 2 after colour change");
    if (fails == 0) $display("ALL PASS"); else $display("%0d FAILED", fails);
    $finish;
  end
endmodule
