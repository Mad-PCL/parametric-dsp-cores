module q_round #(
    parameter integer IN_WIDTH  = 16,
    parameter integer OUT_WIDTH = 8
) (
    input  wire signed [ IN_WIDTH-1:0] data_in,
    output wire signed [OUT_WIDTH-1:0] data_out
);
  localparam integer DISCARD_BITS = IN_WIDTH - OUT_WIDTH;

  // The rounding constant is 0.5 in the *discarded* range.
  // The shifted 1 must be IN_WIDTH-wide: an unsized literal is only 32 bits, so
  // `1 << (DISCARD_BITS-1)` silently yields 0 once DISCARD_BITS >= 33 (i.e.
  // COEFF_WIDTH >= 33 upstream), degrading round-half-up to plain truncation.
  // DISCARD_BITS == 0 means nothing is discarded, so no rounding constant.
  localparam signed [IN_WIDTH-1:0] HALF = (DISCARD_BITS > 0)
      ? ({{(IN_WIDTH-1){1'b0}}, 1'b1} << (DISCARD_BITS - 1))
      : {IN_WIDTH{1'b0}};

  // Extra bit for overflow protection
  wire signed [ IN_WIDTH:0] adjusted;
  wire signed [OUT_WIDTH:0] rounded;

  assign adjusted = data_in + HALF;
  assign rounded  = adjusted >>> DISCARD_BITS;

  // Saturate
  q_sat #(
      .IN_WIDTH (OUT_WIDTH + 1),
      .OUT_WIDTH(OUT_WIDTH)
  ) u_sat (
      .data_in (rounded),
      .data_out(data_out)
  );
endmodule
