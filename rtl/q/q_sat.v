module q_sat #(
    parameter integer IN_WIDTH  = 17,
    parameter integer OUT_WIDTH = 16
) (
    input wire signed [IN_WIDTH-1:0] data_in,
    output wire signed [OUT_WIDTH-1:0] data_out,
    output wire ovf_pos_out,
    output wire ovf_neg_out
);
  localparam [OUT_WIDTH-1:0] MIN_VAL = {1'b1, {(OUT_WIDTH - 1) {1'b0}}};
  localparam [OUT_WIDTH-1:0] MAX_VAL = {1'b0, {(OUT_WIDTH - 1) {1'b1}}};

  // If data_in > MAX_VAL -> POS_SAT
  // If data_in < MIN_VAL -> NEG_SAT
  assign ovf_pos_out = (data_in > $signed({{IN_WIDTH - OUT_WIDTH{1'b0}}, MAX_VAL}));
  assign ovf_neg_out = (data_in < $signed({{IN_WIDTH - OUT_WIDTH{1'b1}}, MIN_VAL}));

  // Saturate if overflow detected
  assign data_out = ovf_pos_out ? MAX_VAL : ovf_neg_out ? MIN_VAL : data_in[OUT_WIDTH-1:0];
endmodule
