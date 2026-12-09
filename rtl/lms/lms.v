// LMS adaptive filter: data_out = w . u (the estimate of desired_in), error
// e = desired - data_out (saturated), and the weights adapt as
//   w[n] = w[n - max(M,1)] + mu * sum_lanes e[n-M] * u[n-M]   (rounded, saturated)
// M = 0: standard LMS (block LMS over a cycle's LANES samples); M = 1: delayed
// LMS; M >= 2: relaxed look-ahead, i.e. M interleaved weight vectors, each
// updated every M-th cycle. data_out latency is 1 cycle for every M. Weights
// reset to 0.
// Formats: data, desired, weights and mu (run-time input) are Q1.(WIDTH-1); mu's
// real value is mu / 2^(WIDTH-1). Updates below half a weight LSB round to 0.
// See docs/cores.md.
//
// Reference: N. R. Shanbhag and K. K. Parhi, "Relaxed look-ahead pipelined LMS
// adaptive filters and their application to ADPCM coder," IEEE Trans. Circuits
// Syst. II, vol. 40, no. 12, pp. 753-766, Dec. 1993 (D1 = D2 = M, one term).
// The original header cited "A Pipelined LMS Adaptive Filter Architecture",
// Dept. of Electrical Engineering, University of Minnesota (venue not found).
//
// Packing:
// Lane l at [l*WIDTH +: WIDTH], oldest at lane 0, newest at lane LANES-1.
// data_in, desired_in, data_out and all four overflow buses share this order.
module lms #(
    parameter integer TAPS = 2,
    parameter integer M = 0,
    parameter integer LANES = 1,
    parameter integer WIDTH = 16
) (
    input wire clk,
    input wire en,
    input wire rst,
    input wire signed [LANES*WIDTH-1:0] data_in,
    input wire signed [LANES*WIDTH-1:0] desired_in,
    input wire signed [WIDTH-1:0] mu,
    output wire signed [LANES*WIDTH-1:0] data_out,
    output wire [LANES-1:0] ovf_pos_out,  // approx (data_out) saturation, aligned with data_out
    output wire [LANES-1:0] ovf_neg_out,
    output wire [LANES-1:0] error_ovf_pos_out,  // error (desired-approx) saturation, aligned with data_out
    output wire [LANES-1:0] error_ovf_neg_out
);
  // Parameter checks: an illegal value instantiates a module that does not
  // exist, so elaboration fails in every tool; the module name is the message.
  generate
    if (TAPS < 1) begin : g_invalid_taps
      ERROR_lms_TAPS_must_be_ge_1 u_param_error ();
    end

    if (WIDTH < 2) begin : g_invalid_width
      ERROR_lms_WIDTH_must_be_ge_2 u_param_error ();
    end

    if (LANES < 1) begin : g_invalid_lanes
      ERROR_lms_LANES_must_be_ge_1 u_param_error ();
    end

    if (M < 0) begin : g_invalid_m
      ERROR_lms_M_must_be_ge_0 u_param_error ();
    end
  endgenerate

  localparam integer M1 = M;

  // M-1 due to the feedback register in the wud block.
  // WUD output is: w[n] = w[n - max(M2+1, 1)] + mu * e[n - M1]u[n - M1]
  localparam integer M2 = M - 1;

  wire signed [ TAPS*WIDTH-1:0] weights;
  wire signed [LANES*WIDTH-1:0] approx;
  wire signed [LANES*WIDTH-1:0] error;

  // The internal datapath (fir_generic) is newest-at-lane-0, so reverse at the
  // port boundary to expose oldest-at-lane-0. Same scheme as fir.v.
  wire signed [LANES*WIDTH-1:0] data_in_rev;
  wire signed [LANES*WIDTH-1:0] desired_in_rev;
  wire [        LANES-1:0] ovf_pos;
  wire [        LANES-1:0] ovf_neg;
  wire [        LANES-1:0] error_ovf_pos;
  wire [        LANES-1:0] error_ovf_neg;

  genvar g;
  generate
    for (g = 0; g < LANES; g = g + 1) begin : g_in_reverse
      assign data_in_rev[g*WIDTH+:WIDTH]    = data_in[(LANES-1-g)*WIDTH+:WIDTH];
      assign desired_in_rev[g*WIDTH+:WIDTH] = desired_in[(LANES-1-g)*WIDTH+:WIDTH];
    end

    for (g = 0; g < LANES; g = g + 1) begin : g_out_reverse
      assign data_out[g*WIDTH+:WIDTH] = approx[(LANES-1-g)*WIDTH+:WIDTH];
      assign ovf_pos_out[g] = ovf_pos[LANES-1-g];
      assign ovf_neg_out[g] = ovf_neg[LANES-1-g];
      assign error_ovf_pos_out[g] = error_ovf_pos[LANES-1-g];
      assign error_ovf_neg_out[g] = error_ovf_neg[LANES-1-g];
    end
  endgenerate

  wire signed [LANES*WIDTH-1:0] error_pipeline_out;
  pipeline #(
      .WIDTH(LANES * WIDTH),
      .DELAY(M1)
  ) error_pipeline (
      .clk(clk),
      .en(en),
      .rst(rst),
      .data_in(error),
      .data_out(error_pipeline_out)
  );

  wire signed [TAPS*WIDTH-1:0] weights_pipeline_out;
  pipeline #(
      .WIDTH(TAPS * WIDTH),
      .DELAY(M2)
  ) weights_pipeline (
      .clk(clk),
      .en(en),
      .rst(rst),
      .data_in(weights),
      .data_out(weights_pipeline_out)
  );

  wire signed [LANES*WIDTH-1:0] data_in_pipeline_out;
  pipeline #(
      .WIDTH(LANES * WIDTH),
      .DELAY(M1)
  ) data_in_pipeline (
      .clk(clk),
      .en(en),
      .rst(rst),
      .data_in(data_in_rev),
      .data_out(data_in_pipeline_out)
  );

  reg signed [LANES*WIDTH-1:0] desired_reg;

  always @(posedge clk) begin
    if (rst) begin : clear_desired
      desired_reg <= 0;
    end else if (en) begin : load_desired
      desired_reg <= desired_in_rev;
    end
  end

  genvar k;
  generate
    for (k = 0; k < LANES; k = k + 1) begin : g_calculate_error
      wire signed [WIDTH:0] ext_error;

      // Do not remove $signed, verilog will not sign-extend correctly otherwise, even though ext_error is declared signed
      assign ext_error = $signed(desired_reg[k*WIDTH+:WIDTH]) - $signed(approx[k*WIDTH+:WIDTH]);
      q_sat #(
          .IN_WIDTH (WIDTH + 1),
          .OUT_WIDTH(WIDTH)
      ) u_error_sat (
          .data_in (ext_error),
          .data_out(error[k*WIDTH+:WIDTH]),
          .ovf_pos_out(error_ovf_pos[k]),
          .ovf_neg_out(error_ovf_neg[k])
      );
    end
  endgenerate

  fir_generic #(
      .TAPS (TAPS),
      .DELAY(0),
      .LANES(LANES),
      .WIDTH(WIDTH)
  ) f_block (
      .clk(clk),
      .en(en),
      .rst(rst),
      .data_valid_in(1'b1),
      .coeff_valid_in(1'b1),
      .coeff_in(weights_pipeline_out),
      .data_in(data_in_rev),
      .data_out(approx),
      .ovf_pos_out(ovf_pos),
      .ovf_neg_out(ovf_neg)
  );

  lms_wud_block #(
      .TAPS (TAPS),
      .DELAY(0),
      .LANES(LANES),
      .WIDTH(WIDTH)
  ) wud_block (
      .clk(clk),
      .en(en),
      .rst(rst),
      .valid_in(1'b1),
      .weights_in(weights_pipeline_out),
      .error_in(error_pipeline_out),
      .data_in(data_in_pipeline_out),
      .mu(mu),
      .weights_out(weights)
  );
endmodule
