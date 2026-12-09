// Generic FIR filter.
//
// Packing:
// Lane l at [l*WIDTH +: WIDTH], oldest at lane 0, newest at lane LANES-1
//
// Coefficients:
// COEFFS tap k (h[k], applied to x[n-k]) at [k*COEFF_WIDTH +: COEFF_WIDTH].
//
// COEFFS are Q1.(COEFF_WIDTH-1), real value h / 2^(COEFF_WIDTH-1). They default
// to all zero: supply them, or the output is 0 and synthesis removes the datapath.
//
// Latency: M+1 cycles from a block on data_in to its result on data_out.
//
// Note:
// The accumulator is rounded and saturated to the output width.
// Normalize coefficients appropriately, e.g sum_k h[k] = 1.0 and apply any DC
// gains at the output if necessary.
module fir #(
    parameter integer TAPS = 2,
    parameter integer WIDTH = 16,
    parameter integer COEFF_WIDTH = WIDTH,
    parameter signed [COEFF_WIDTH*TAPS-1:0] COEFFS = {COEFF_WIDTH*TAPS{1'b0}},
    parameter integer LANES = 1,
    parameter integer M = 0
) (
    input wire clk,
    input wire rst,
    input wire en,
    input wire signed [WIDTH*LANES-1:0] data_in,
    output wire signed [WIDTH*LANES-1:0] data_out,
    output wire [LANES-1:0] ovf_pos_out,
    output wire [LANES-1:0] ovf_neg_out
);
  localparam integer WINDOW = TAPS + LANES - 1;
  localparam integer ACC_WIDTH = WIDTH + COEFF_WIDTH + $clog2(TAPS);   // mac accumulator
  localparam integer ROUND_WIDTH = WIDTH + 1 + $clog2(TAPS);           // after discarding COEFF_WIDTH-1 frac bits

  genvar g;

  // Parameter checks: an illegal value instantiates a module that does not
  // exist, so elaboration fails in every tool; the module name is the message.
  generate
    if (TAPS < 1) begin : g_invalid_n
      ERROR_fir_TAPS_must_be_ge_1 u_param_error ();
    end

    if (WIDTH < 2) begin : g_invalid_width
      ERROR_fir_WIDTH_must_be_ge_2 u_param_error ();
    end

    if (COEFF_WIDTH < 2) begin : g_invalid_coeff_width
      ERROR_fir_COEFF_WIDTH_must_be_ge_2 u_param_error ();
    end

    if (LANES < 1) begin : g_invalid_lanes
      ERROR_fir_LANES_must_be_ge_1 u_param_error ();
    end

    if (M < 0) begin : g_invalid_m
      ERROR_fir_M_must_be_ge_0 u_param_error ();
    end
  endgenerate

  // IO (reverse so that oldest is first, newest is last):
  // data_in[l] = window_in[LANES-1-l]
  // data_out[l] = window_out[LANES-1-l]
  // Equations:
  // window_in[l] = x[n - l]
  // window_out[l] = y[n - l]
  // y[n] = sum_k h[k] x[n - k]
  // y[n - l] = sum_k h[k] x[n - l - k]
  // window_out[l] = sum_k h[k] window_in[l + k]

  // Boundary reversal: ports are oldest-first, delay_line wants newest-first.
  wire signed [WIDTH*LANES-1:0] dl_data_in;
  generate
    for (g = 0; g < LANES; g = g + 1) begin : g_in_reverse
      assign dl_data_in[g*WIDTH+:WIDTH] = data_in[(LANES-1-g)*WIDTH+:WIDTH];
    end
  endgenerate

  // Sliding window of the last TAPS+LANES-1 samples (window[0] = newest).
  wire signed [WINDOW*WIDTH-1:0] window;
  delay_line #(
      .WIDTH(WIDTH),
      .DEPTH(TAPS),
      .LANES(LANES)
  ) u_delay_line (
      .clk(clk),
      .en (en),
      .rst(rst),
      .data_in (dl_data_in),
      .data_out(window)
  );

  // Per-lane MAC: lane g = sum_k h[k] * window[g+k] = y[n-g].
  wire signed [ACC_WIDTH*LANES-1:0] mac_result;
  mac #(
      .LANES (LANES),
      .LENGTH(TAPS),
      .WIDTH (WIDTH),
      .WEIGHT_WIDTH(COEFF_WIDTH)
  ) u_mac (
      .data_in (window),
      .weights (COEFFS),
      .data_out(mac_result)
  );

  wire signed [WIDTH*LANES-1:0] result;
  wire [LANES-1:0] ovf_pos;
  wire [LANES-1:0] ovf_neg;
  generate
    for (g = 0; g < LANES; g = g + 1) begin : g_quantize
      wire signed [ACC_WIDTH-1:0]   acc;
      wire signed [ROUND_WIDTH-1:0] rounded;

      assign acc = mac_result[g*ACC_WIDTH+:ACC_WIDTH];

      q_round #(
          .IN_WIDTH (ACC_WIDTH),
          .OUT_WIDTH(ROUND_WIDTH)
      ) u_q_round (
          .data_in (acc),
          .data_out(rounded)
      );

      q_sat #(
          .IN_WIDTH (ROUND_WIDTH),
          .OUT_WIDTH(WIDTH)
      ) u_q_sat (
          .data_in    (rounded),
          .data_out   (result[g*WIDTH+:WIDTH]),
          .ovf_pos_out(ovf_pos[g]),
          .ovf_neg_out(ovf_neg[g])
      );
    end
  endgenerate

  // Reverse back to oldest-first for the ports. The overflow flags are per-lane
  // too, so they must be reordered identically or they would report against the
  // wrong output lane.
  wire signed [WIDTH*LANES-1:0] result_rev;
  wire [LANES-1:0] ovf_pos_rev;
  wire [LANES-1:0] ovf_neg_rev;
  generate
    for (g = 0; g < LANES; g = g + 1) begin : g_out_reverse
      assign result_rev[g*WIDTH+:WIDTH] = result[(LANES-1-g)*WIDTH+:WIDTH];
      assign ovf_pos_rev[g] = ovf_pos[LANES-1-g];
      assign ovf_neg_rev[g] = ovf_neg[LANES-1-g];
    end
  endgenerate

  pipeline #(
      .DELAY(M),
      .WIDTH(LANES * WIDTH)
  ) u_pipeline (
      .clk(clk),
      .en (en),
      .rst(rst),
      .data_in (result_rev),
      .data_out(data_out)
  );

  pipeline #(
      .DELAY(M),
      .WIDTH(2 * LANES)
  ) u_ovf_pipeline (
      .clk(clk),
      .en (en),
      .rst(rst),
      .data_in ({ovf_neg_rev, ovf_pos_rev}),
      .data_out({ovf_neg_out, ovf_pos_out})
  );
endmodule
