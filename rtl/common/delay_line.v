// Delay line which implements sliding window
// Samples are shifted in with the most recent sample at the lowest index.
module delay_line #(
    parameter integer WIDTH = 16,
    parameter integer DEPTH = 2,
    parameter integer LANES = 1
) (
    input wire clk,
    input wire en,
    input wire rst,
    input wire signed [LANES*WIDTH-1:0] data_in,
    output wire signed [(DEPTH+LANES-1)*WIDTH-1:0] data_out
);
  localparam integer SHIFT_REG_COUNT = DEPTH + LANES - 1;

  wire signed [WIDTH-1:0] data_in_unpacked[0:LANES-1];
  reg signed [WIDTH-1:0] shift_reg[0:SHIFT_REG_COUNT-1];

  genvar k;

  generate
    for (k = 0; k < LANES; k = k + 1) begin : g_unpack_data_in
      assign data_in_unpacked[k] = data_in[k*WIDTH+:WIDTH];
    end
  endgenerate

  integer i;
  always @(posedge clk) begin
    if (rst) begin : reset
      for (i = 0; i < SHIFT_REG_COUNT; i = i + 1) begin
        shift_reg[i] <= 0;
      end
    end else if (en) begin : shift
      for (i = SHIFT_REG_COUNT - 1; i >= LANES; i = i - 1) begin
        shift_reg[i] <= shift_reg[i-LANES];
      end

      for (i = LANES - 1; i >= 0; i = i - 1) begin
        shift_reg[i] <= data_in_unpacked[i];
      end
    end
  end

  generate
    for (k = 0; k < SHIFT_REG_COUNT; k = k + 1) begin : g_pack_data_out
      assign data_out[k*WIDTH+:WIDTH] = shift_reg[k];
    end
  endgenerate
endmodule
