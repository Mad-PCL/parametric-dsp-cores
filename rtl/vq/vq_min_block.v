// Combinatorial block to find the minimum SSD and corresponding index within a batch of LANES candidates.
module vq_min_block #(
    parameter integer VEC_DIM = 8,
    parameter integer WIDTH = 16,
    parameter integer LANES = 1,
    parameter integer CB_SIZE = 256,
    parameter integer _SSD_WIDTH = 2 * (WIDTH + 1) + $clog2(VEC_DIM)
) (
    // LSB x[0] ... x[LANES-1] MSB
    input wire signed [LANES*_SSD_WIDTH-1:0] ssd_in,

    input wire [$clog2(CB_SIZE)-1:0] base_index_in,

    output wire [$clog2(CB_SIZE)-1:0] min_index_out,
    output wire signed [_SSD_WIDTH-1:0] min_ssd_out
);
  wire signed [_SSD_WIDTH-1:0] ssd_lane[0:LANES-1];

  genvar lane;
  generate
    for (lane = 0; lane < LANES; lane = lane + 1) begin : g_unpack_ssd
      assign ssd_lane[lane] = ssd_in[lane*_SSD_WIDTH+:_SSD_WIDTH];
    end
  endgenerate

  integer l;
  reg signed [_SSD_WIDTH-1:0] best_ssd;
  reg [$clog2(CB_SIZE)-1:0] best_index;

  always @(*) begin
    best_ssd   = {1'b0, {_SSD_WIDTH-1{1'b1}}};
    best_index = {($clog2(CB_SIZE)){1'b0}};

    for (l = 0; l < LANES; l = l + 1) begin
      if (ssd_lane[l] < best_ssd) begin
        best_ssd   = ssd_lane[l];
        best_index = base_index_in + l;
      end
    end
  end

  assign min_index_out = best_index;
  assign min_ssd_out   = best_ssd;
endmodule
