module mac #(
    parameter integer LANES  = 1,
    parameter integer LENGTH = 4,
    parameter integer WIDTH  = 16,
    parameter integer WEIGHT_WIDTH = WIDTH
) (
    input wire signed [WIDTH*(LANES + LENGTH - 1)-1:0] data_in,
    input wire signed [WEIGHT_WIDTH*LENGTH-1:0] weights,
    output wire signed [(WIDTH+WEIGHT_WIDTH+$clog2(LENGTH))*LANES-1:0] data_out
);
  localparam integer WINDOW = LENGTH + LANES - 1;

  genvar k, g;

  wire signed [WIDTH-1:0] data_in_unpacked[0:WINDOW-1];
  generate
    for (k = 0; k < WINDOW; k = k + 1) begin : g_unpack_data_in
      assign data_in_unpacked[k] = data_in[k*WIDTH+:WIDTH];
    end
  endgenerate

  wire signed [WEIGHT_WIDTH-1:0] weights_unpacked[0:LENGTH-1];
  generate
    for (k = 0; k < LENGTH; k = k + 1) begin : g_unpack_weights
      assign weights_unpacked[k] = weights[k*WEIGHT_WIDTH+:WEIGHT_WIDTH];
    end
  endgenerate

  wire signed [WIDTH+WEIGHT_WIDTH-1:0] products[0:LANES-1][0:LENGTH-1];
  generate
    for (g = 0; g < LANES; g = g + 1) begin : g_compute_products_outer
      for (k = 0; k < LENGTH; k = k + 1) begin : g_compute_products_inner
        assign products[g][k] = data_in_unpacked[g+k] * weights_unpacked[k];
      end
    end
  endgenerate

  wire signed [WIDTH+WEIGHT_WIDTH+$clog2(LENGTH)-1:0] sums[0:LANES-1][0:LENGTH-1];
  generate
    for (g = 0; g < LANES; g = g + 1) begin : g_compute_sums_outer
      for (k = 0; k < LENGTH; k = k + 1) begin : g_compute_sums_inner
        if (k == 0) begin : g_initial
          assign sums[g][k] = products[g][k];
        end else begin : g_sums
          assign sums[g][k] = sums[g][k-1] + products[g][k];
        end
      end
    end
  endgenerate

  wire signed [WIDTH+WEIGHT_WIDTH+$clog2(LENGTH)-1:0] data_out_unpacked[0:LANES-1];
  generate
    for (k = 0; k < LANES; k = k + 1) begin : g_data_out
      assign data_out_unpacked[k] = sums[k][LENGTH-1];
    end
  endgenerate

  generate
    for (k = 0; k < LANES; k = k + 1) begin : g_pack_data_out
      assign data_out[k*(WIDTH+WEIGHT_WIDTH+$clog2(LENGTH))+:WIDTH+WEIGHT_WIDTH+$clog2(LENGTH)] = data_out_unpacked[k];
    end
  endgenerate
endmodule
