// Generic IIR filter, direct form I (separate input and output histories).
//
//   y[n] = sum_i b[i]*x[n-i] + sum_i a[i]*y[n-1-i]
//
// b = COEFFS_FF (N_FF taps), a = COEFFS_FB (N_FB taps). The feedback is ADDED
// (scipy's a[1:] negated). N_FF/N_FB are tap counts, not filter order.
// Coefficients are Q1.(COEFF_WIDTH-1), real value c / 2^(COEFF_WIDTH-1), so they
// lie in [-1, 1): a filter with any |a[i]| >= 1 (e.g. a low-cutoff biquad)
// cannot be expressed. Products and sums are exact; the low COEFF_WIDTH-1 bits
// are then rounded off (half up) and the result saturated to WIDTH bits, and
// that saturated value is the y fed back.
//
// COEFFS_FF/COEFFS_FB default to all zero: supply them, or the output is 0 and
// synthesis removes the datapath.
//
// Latency: M+1 cycles from a block on data_in to its result on data_out. The
// M+1 registers sit after the recursion, so the feedback loop (multiply, sum,
// round, saturate) is one cycle for every M, and with LANES > 1 lane l also
// uses lanes < l of the same block combinationally. Scattered look-ahead
// coefficients (feedback taps non-zero only every P-th position, P >= LANES)
// remove that chain and, with retiming, let the M registers shorten the loop;
// this block does not compute them (scripts/generate.py and the benchmark
// sweeps do, with P = max(M+1, LANES)). Untransformed coefficients are exact at
// any M. See docs/cores.md.
//
// Packing (LSB-first): data_in/data_out lane l at [l*WIDTH +: WIDTH], oldest
// sample at lane 0; COEFFS_FF tap g (b[g], on x[n-g]) and COEFFS_FB tap g
// (a[g], on y[n-g-1]) at [g*COEFF_WIDTH +: COEFF_WIDTH]. ovf_pos_out/ovf_neg_out
// lane l flag saturation of data_out lane l, delayed to match it.
module iir #(
    parameter integer N_FF = 2,
    parameter integer N_FB = 2,
    parameter integer M = 0,
    parameter integer LANES = 1,
    parameter integer WIDTH = 16,
    parameter integer COEFF_WIDTH = WIDTH,
    parameter signed [COEFF_WIDTH*N_FF-1:0] COEFFS_FF = {
        COEFF_WIDTH*N_FF{1'b0}
    },
    parameter signed [COEFF_WIDTH*N_FB-1:0] COEFFS_FB = {
        COEFF_WIDTH*N_FB{1'b0}
    }
) (
    input wire clk,
    input wire en,
    input wire rst,
    input wire signed [LANES*WIDTH-1:0] data_in,
    output wire signed [LANES*WIDTH-1:0] data_out,
    output wire [LANES-1:0] ovf_pos_out,
    output wire [LANES-1:0] ovf_neg_out
);
  localparam integer ACC_WIDTH = WIDTH + COEFF_WIDTH + $clog2(N_FF + N_FB);
  localparam integer ROUND_WIDTH = WIDTH + 1 + $clog2(N_FF + N_FB);
  // The +1 is always there: the recursive datapath is never combinational.
  localparam integer PIPE = M + 1;

  // Parameter checks: an illegal value instantiates a module that does not
  // exist, so elaboration fails in every tool; the module name is the message.
  generate
    if (N_FF < 1) begin : g_invalid_feedforward_order
      ERROR_iir_N_FF_must_be_ge_1 u_param_error ();
    end

    if (N_FB < 1) begin : g_invalid_feedback_order
      ERROR_iir_N_FB_must_be_ge_1 u_param_error ();
    end

    if (M < 0) begin : g_invalid_m
      ERROR_iir_M_must_be_ge_0 u_param_error ();
    end

    if (COEFF_WIDTH < 2) begin : g_invalid_coeff_width
      ERROR_iir_COEFF_WIDTH_must_be_ge_2 u_param_error ();
    end

    if (LANES < 1) begin : g_invalid_lanes
      ERROR_iir_LANES_must_be_ge_1 u_param_error ();
    end

    if (WIDTH < 2) begin : g_invalid_width
      ERROR_iir_WIDTH_must_be_ge_2 u_param_error ();
    end
  endgenerate

  wire signed [COEFF_WIDTH-1:0] ff_coeffs_unpacked[0:N_FF-1];
  wire signed [COEFF_WIDTH-1:0] fb_coeffs_unpacked[0:N_FB-1];
  wire signed [WIDTH-1:0] data_in_unpacked[0:LANES-1];

  reg signed [WIDTH-1:0] ff_state[0:N_FF-1];
  reg signed [WIDTH-1:0] fb_state[0:N_FB-1];

  wire signed [WIDTH-1:0] ff_state_next[0:N_FF-1];
  wire signed [WIDTH-1:0] fb_state_next[0:N_FB-1];

  wire signed [ACC_WIDTH-1:0] acc[0:LANES-1];
  wire signed [ROUND_WIDTH-1:0] rounded[0:LANES-1];
  wire signed [WIDTH-1:0] block_out[0:LANES-1];
  wire ovf_pos[0:LANES-1];
  wire ovf_neg[0:LANES-1];

  wire signed [LANES*WIDTH-1:0] block_out_packed;
  wire [LANES-1:0] ovf_pos_packed;
  wire [LANES-1:0] ovf_neg_packed;

  genvar g;
  generate
    for (g = 0; g < N_FF; g = g + 1) begin : g_unpack_ff_coeffs
      assign ff_coeffs_unpacked[g] = COEFFS_FF[(g+1)*COEFF_WIDTH-1:g*COEFF_WIDTH];
    end

    for (g = 0; g < N_FB; g = g + 1) begin : g_unpack_fb_coeffs
      assign fb_coeffs_unpacked[g] = COEFFS_FB[(g+1)*COEFF_WIDTH-1:g*COEFF_WIDTH];
    end

    for (g = 0; g < LANES; g = g + 1) begin : g_unpack_data
      assign data_in_unpacked[g] = data_in[(g+1)*WIDTH-1:g*WIDTH];

    end

    for (g = 0; g < LANES; g = g + 1) begin : g_pack_data
      assign block_out_packed[(g+1)*WIDTH-1:g*WIDTH] = block_out[g];
    end

    for (g = 0; g < LANES; g = g + 1) begin : g_pack_ovf
      assign ovf_pos_packed[g] = ovf_pos[g];
      assign ovf_neg_packed[g] = ovf_neg[g];
    end
  endgenerate

  pipeline #(
      .DELAY(PIPE),
      .WIDTH(LANES * WIDTH)
  ) u_pipeline (
      .clk(clk),
      .en (en),
      .rst(rst),
      .data_in (block_out_packed),
      .data_out(data_out)
  );

  pipeline #(
      .DELAY(PIPE),
      .WIDTH(2 * LANES)
  ) u_ovf_pipeline (
      .clk(clk),
      .en (en),
      .rst(rst),
      .data_in ({ovf_neg_packed, ovf_pos_packed}),
      .data_out({ovf_neg_out, ovf_pos_out})
  );

  generate
    for (g = 0; g < N_FF; g = g + 1) begin : g_ff_state_next
      if (LANES - 1 - g >= 0) begin : g_from_input
        assign ff_state_next[g] = data_in_unpacked[LANES-1-g];
      end else begin : g_from_state
        assign ff_state_next[g] = ff_state[g-LANES];
      end
    end

    for (g = 0; g < N_FB; g = g + 1) begin : g_fb_state_next
      if (LANES - 1 - g >= 0) begin : g_from_output
        assign fb_state_next[g] = block_out[LANES-1-g];
      end else begin : g_from_state
        assign fb_state_next[g] = fb_state[g-LANES];
      end
    end
  endgenerate

  genvar l;
  generate
    for (l = 0; l < LANES; l = l + 1) begin : g_lane
      integer i;
      reg signed [ACC_WIDTH-1:0] acc_work;

      always @(*) begin
        acc_work = 0;
        for (i = 0; i < N_FF; i = i + 1) begin
          if (l - i >= 0) begin
            acc_work = acc_work + (data_in_unpacked[l-i] * ff_coeffs_unpacked[i]);
          end else begin
            acc_work = acc_work + (ff_state[i-1-l] * ff_coeffs_unpacked[i]);
          end
        end
        for (i = 0; i < N_FB; i = i + 1) begin
          if (l - 1 - i >= 0) begin
            acc_work = acc_work + (block_out[l-1-i] * fb_coeffs_unpacked[i]);
          end else begin
            acc_work = acc_work + (fb_state[i-l] * fb_coeffs_unpacked[i]);
          end
        end
      end

      assign acc[l] = acc_work;

      q_round #(
          .IN_WIDTH (ACC_WIDTH),
          .OUT_WIDTH(ROUND_WIDTH)
      ) u_q_round (
          .data_in (acc[l]),
          .data_out(rounded[l])
      );

      q_sat #(
          .IN_WIDTH (ROUND_WIDTH),
          .OUT_WIDTH(WIDTH)
      ) u_q_sat (
          .data_in    (rounded[l]),
          .data_out   (block_out[l]),
          .ovf_pos_out(ovf_pos[l]),
          .ovf_neg_out(ovf_neg[l])
      );
    end
  endgenerate

  integer i;

  always @(posedge clk) begin
    if (rst) begin : g_filter_reset
      // Clear state
      for (i = 0; i < N_FF; i = i + 1) begin
        ff_state[i] <= 0;
      end
      for (i = 0; i < N_FB; i = i + 1) begin
        fb_state[i] <= 0;
      end
    end else if (en) begin : g_filter_processing
      // Update state
      for (i = 0; i < N_FF; i = i + 1) begin
        ff_state[i] <= ff_state_next[i];
      end
      for (i = 0; i < N_FB; i = i + 1) begin
        fb_state[i] <= fb_state_next[i];
      end
    end
  end
endmodule
