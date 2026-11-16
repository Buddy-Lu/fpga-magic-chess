// reed_scan.sv - 8x8 reed switch matrix scanner with per-square debounce.
// One row is driven low at a time, the other seven are driven high. Each switch
// has a series diode (anode on the column side) so closed switches on idle rows
// cannot pull a column low: no ghosting. Columns need pull-ups (set in the xdc).
// occ[row*8 + col] = 1 when the reed on that square is closed.
module reed_scan #(
  parameter int CLK_HZ   = 100_000_000,
  parameter int ROW_HZ   = 8_000,   // row slots per second; whole board = ROW_HZ / 8 scans/s
  parameter int DEBOUNCE = 16       // consecutive scans a square must differ before occ changes
) (
  input  logic        clk,
  input  logic        rst,
  output logic [7:0]  row_n,
  input  logic [7:0]  col_n,
  output logic [63:0] occ
);
  localparam int DIV = CLK_HZ / ROW_HZ;

  logic [$clog2(DIV)-1:0]        div;
  logic [2:0]                    row;
  logic [7:0]                    c1, c2;   // synchroniser
  logic [$clog2(DEBOUNCE+1)-1:0] cnt [64];

  assign row_n = ~(8'd1 << row);

  always_ff @(posedge clk) begin
    c1 <= col_n;
    c2 <= c1;
    if (rst) begin
      div <= '0;
      row <= '0;
      occ <= '0;
      for (int i = 0; i < 64; i++) cnt[i] <= '0;
    end else if (div != DIV - 1) begin
      div <= div + 1'b1;
    end else begin  // end of the row slot: columns have settled, sample them
      div <= '0;
      row <= row + 3'd1;
      for (int c = 0; c < 8; c++) begin
        if (~c2[c] == occ[{row, 3'(c)}]) cnt[{row, 3'(c)}] <= '0;
        else if (cnt[{row, 3'(c)}] == DEBOUNCE - 1) begin
          occ[{row, 3'(c)}] <= ~c2[c];
          cnt[{row, 3'(c)}] <= '0;
        end else cnt[{row, 3'(c)}] <= cnt[{row, 3'(c)}] + 1'b1;
      end
    end
  end
endmodule
