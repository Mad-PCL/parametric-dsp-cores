// Combinatorial Sum of Squared Differences for LANES codebook vectors.
module vq_ssd_block #(
    parameter integer VEC_DIM = 8,
    parameter integer WIDTH   = 16,
    parameter integer LANES   = 1,
    parameter integer _SSD_WIDTH = 2 * (WIDTH + 1) + $clog2(VEC_DIM)
) (
    // Query vector: LSB x[0] ... x[VEC_DIM-1] MSB
    input wire signed [VEC_DIM*WIDTH-1:0] data_in,
    // Codebook vectors: LSB vec[0] ... vec[LANES-1] MSB, each LSB x[0] ... x[VEC_DIM-1] MSB
    input wire signed [LANES*VEC_DIM*WIDTH-1:0] cb_data_in,
    // SSD per lane: LSB x[0] ... x[LANES-1] MSB
    output wire [LANES*_SSD_WIDTH-1:0] ssd_out
);
  genvar lane, dim;

  wire signed [WIDTH-1:0] data_unpacked[0:VEC_DIM-1];
  wire signed [WIDTH-1:0] cb_unpacked  [0:LANES-1][0:VEC_DIM-1];

  generate
    for (dim = 0; dim < VEC_DIM; dim = dim + 1) begin : g_unpack_data
      assign data_unpacked[dim] = data_in[dim*WIDTH+:WIDTH];
    end

    for (lane = 0; lane < LANES; lane = lane + 1) begin : g_unpack_cb
      for (dim = 0; dim < VEC_DIM; dim = dim + 1) begin : g_unpack_cb_elem
        assign cb_unpacked[lane][dim] = cb_data_in[(lane*VEC_DIM+dim)*WIDTH+:WIDTH];
      end
    end
  endgenerate

  wire [_SSD_WIDTH-1:0] lane_acc[0:LANES-1][0:VEC_DIM];

  generate
    for (lane = 0; lane < LANES; lane = lane + 1) begin : g_lanes
      assign lane_acc[lane][0] = {_SSD_WIDTH{1'b0}};

      for (dim = 0; dim < VEC_DIM; dim = dim + 1) begin : g_dims
        wire signed [WIDTH:0] diff;
        assign diff = data_unpacked[dim] - cb_unpacked[lane][dim];

        wire signed [2*(WIDTH+1)-1:0] sq;
        assign sq = diff * diff;

        assign lane_acc[lane][dim+1] = sq + lane_acc[lane][dim];
      end

      assign ssd_out[lane*_SSD_WIDTH+:_SSD_WIDTH] = lane_acc[lane][VEC_DIM];
    end
  endgenerate
endmodule
