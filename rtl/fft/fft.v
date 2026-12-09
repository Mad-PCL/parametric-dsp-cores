// Radix-2 MDF (multi-path delay-feedback) streaming FFT.
//
// log2(N/LANES) serial SDF stages (fft_sdf_stage,
// each with a delay_buffer feedback path) followed by log2(LANES) parallel
// "merge" butterflies for LANES>1. A free-running counter drives the per-stage
// ctrl signal; each stage divides by 2, so the block is scaled by 1/N overall.
// Inputs with complex magnitude <= full scale (e.g. full-scale tones) stay
// within truncation error; twiddle products saturate, so samples beyond that
// circle (re and im both near full scale) clip rather than wrap.
//
// Streaming I/O: LANES complex samples enter per cycle over N/LANES cycles and
// the transform streams out the same way (in the MDF's natural, bit-reversed
// order). data_in/data_out pack lane l as re at [l*2*WIDTH +: WIDTH], im just
// above it. TWIDDLES is the W_N^k table (k=0..N/2-1, re then im, WIDTH-bit
// Q1.(WIDTH-1) each) - the per-stage ROMs are sliced from it.
//
// Framing: there is no `en` or frame-start input. A free-running counter is all
// ones after reset, so the first cycle with rst low is idle and x[0..LANES-1]
// of the first frame must arrive on the next one. Frames follow every N/LANES
// cycles, back to back; a frame can only start on such a boundary (feed zeros
// for whole frames to pause).
// Output: a frame's first result appears N/LANES - 1 + log2(N/LANES)*M cycles
// after its first input cycle; on the c-th output cycle (from 0), lane l carries
// bin X[bitrev(c*LANES + l)] (log2(N)-bit reversal). With M = 0 data_out is
// combinational in data_in; with LANES = N the whole FFT is combinational and M
// has no effect.
// TWIDDLES default to all zero: supply them (scripts/generate.py does).
module fft #(
    parameter integer WIDTH = 16,
    parameter integer N     = 8,    // FFT points, power of two, N >= 2
    parameter integer LANES = 1,    // parallel paths, power of two, LANES <= N
    parameter integer M     = 0,    // per-stage output pipeline registers
    parameter signed [WIDTH*N-1:0] TWIDDLES = {(WIDTH*N){1'b0}}
) (
    input wire clk,
    input wire rst,
    input wire signed [2*WIDTH*LANES-1:0] data_in,
    output wire signed [2*WIDTH*LANES-1:0] data_out
);
  localparam integer TOTAL_STAGES = $clog2(N);
  localparam integer MDF_STAGES = $clog2(N / (LANES > 0 ? LANES : 1));  // clamped so the guards fire
  localparam integer MERGE_STAGES = $clog2(LANES);
  localparam integer HALF_N = N / 2;

  // Parameter checks: an illegal value instantiates a module that does not
  // exist, so elaboration fails in every tool; the module name is the message.
  generate
    if (WIDTH < 2) begin : g_invalid_width
      ERROR_fft_WIDTH_must_be_ge_2 u_param_error ();
    end

    if (N < 2 || (N & (N - 1)) != 0) begin : g_invalid_n
      ERROR_fft_N_must_be_a_power_of_two_and_ge_2 u_param_error ();
    end

    if (LANES < 1 || (LANES & (LANES - 1)) != 0) begin : g_invalid_lanes_pow2
      ERROR_fft_LANES_must_be_a_power_of_two_and_ge_1 u_param_error ();
    end

    if (LANES > N) begin : g_invalid_lanes_range
      ERROR_fft_LANES_must_be_le_N u_param_error ();
    end

    if (M < 0) begin : g_invalid_m
      ERROR_fft_M_must_be_ge_0 u_param_error ();
    end
  endgenerate

  // Global counter for the SDF stages (N/LANES cycles per transform). Needs at
  // least one bit even when MDF_STAGES==0 (the fully-parallel case).
  localparam integer COUNTER_BITS = (MDF_STAGES > 0) ? MDF_STAGES : 1;
  reg [COUNTER_BITS-1:0] counter;
  always @(posedge clk) begin
    if (rst) counter <= {COUNTER_BITS{1'b1}};  // -1, so first increment yields 0
    else counter <= counter + 1'b1;
  end

  // Inter-stage signals.
  wire signed [WIDTH-1:0] stage_re[0:TOTAL_STAGES][0:LANES-1];
  wire signed [WIDTH-1:0] stage_im[0:TOTAL_STAGES][0:LANES-1];

  genvar l, s, k;

  // Unpack input samples into stage 0.
  generate
    for (l = 0; l < LANES; l = l + 1) begin : g_unpack_in
      assign stage_re[0][l] = data_in[l*2*WIDTH +: WIDTH];
      assign stage_im[0][l] = data_in[l*2*WIDTH + WIDTH +: WIDTH];
    end
  endgenerate

  // Unpack the W_N^k twiddle table.
  wire signed [WIDTH-1:0] tw_re[0:HALF_N-1];
  wire signed [WIDTH-1:0] tw_im[0:HALF_N-1];
  generate
    for (k = 0; k < HALF_N; k = k + 1) begin : g_unpack_tw
      assign tw_re[k] = TWIDDLES[k*2*WIDTH +: WIDTH];
      assign tw_im[k] = TWIDDLES[k*2*WIDTH + WIDTH +: WIDTH];
    end
  endgenerate

  // Per-stage twiddle ROMs, sliced from the table. MDF stage s holds
  // W_N^((k*2^s) mod N/2) at index k; merge stage s holds
  // W_N^((idx1*2^(MDF_STAGES+s)) mod N/2) at index idx1.
  localparam integer MDF_ROM_STAGES = (MDF_STAGES > 0) ? MDF_STAGES : 1;
  localparam integer MERGE_ROM_STAGES = (MERGE_STAGES > 0) ? MERGE_STAGES : 1;
  wire signed [WIDTH-1:0] mdf_twiddle_rom_re[0:MDF_ROM_STAGES-1][0:HALF_N-1];
  wire signed [WIDTH-1:0] mdf_twiddle_rom_im[0:MDF_ROM_STAGES-1][0:HALF_N-1];
  wire signed [WIDTH-1:0] par_twiddle_rom_re[0:MERGE_ROM_STAGES-1][0:LANES-1];
  wire signed [WIDTH-1:0] par_twiddle_rom_im[0:MERGE_ROM_STAGES-1][0:LANES-1];

  generate
    for (s = 0; s < MDF_STAGES; s = s + 1) begin : g_mdf_rom
      localparam integer STAGE_ROM_SIZE = N >> (s + 1);
      for (k = 0; k < STAGE_ROM_SIZE; k = k + 1) begin : g_entry
        localparam integer EXP = (k * (1 << s)) % HALF_N;
        assign mdf_twiddle_rom_re[s][k] = tw_re[EXP];
        assign mdf_twiddle_rom_im[s][k] = tw_im[EXP];
      end
    end
    for (s = 0; s < MERGE_STAGES; s = s + 1) begin : g_par_rom
      for (k = 0; k < LANES; k = k + 1) begin : g_entry
        localparam integer EXP = (k * (1 << (MDF_STAGES + s))) % HALF_N;
        assign par_twiddle_rom_re[s][k] = tw_re[EXP];
        assign par_twiddle_rom_im[s][k] = tw_im[EXP];
      end
    end
  endgenerate

  // Serial SDF stages.
  generate
    for (s = 0; s < MDF_STAGES; s = s + 1) begin : g_mdf_stage
      localparam integer STAGE_DELAY = (N >> (s + 1)) / LANES;
      localparam integer CTRL_DELAY = s * (M > 0 ? M : 0);  // compensate per-stage pipelining
      localparam integer STAGE_ROM_SIZE = N >> (s + 1);

      wire [COUNTER_BITS-1:0] adj_counter = counter - CTRL_DELAY;
      wire ctrl = adj_counter[COUNTER_BITS-s-1];

      // IDX_WIDTH, not $clog2(STAGE_ROM_SIZE): the last MDF stage at LANES == 1
      // has STAGE_ROM_SIZE == 1, and $clog2(1) == 0 would declare a wire with a
      // negative range ([-1:0]). LANES == 1 is in the benchmark sweeps, so this is on
      // the common path, not a corner case.
      localparam integer IDX_WIDTH = (STAGE_ROM_SIZE > 1) ? $clog2(STAGE_ROM_SIZE) : 1;

      for (l = 0; l < LANES; l = l + 1) begin : g_lane
        wire [IDX_WIDTH-1:0] twiddle_idx;
        if (STAGE_DELAY == 1) begin : g_single_twiddle
          assign twiddle_idx = l % STAGE_ROM_SIZE;
        end else begin : g_multi_twiddle
          wire [$clog2(STAGE_DELAY)-1:0] counter_bits = adj_counter[$clog2(STAGE_DELAY)-1:0];
          assign twiddle_idx = (l + LANES * counter_bits) % STAGE_ROM_SIZE;
        end

        wire signed [WIDTH-1:0] tw_re_s = mdf_twiddle_rom_re[s][twiddle_idx];
        wire signed [WIDTH-1:0] tw_im_s = mdf_twiddle_rom_im[s][twiddle_idx];

        fft_sdf_stage #(
            .WIDTH(WIDTH),
            .FFT_SIZE(N),
            .STAGE_DELAY(STAGE_DELAY),
            .PIPELINE_REGISTERS(M > 0 ? M : 0)  // clamped so the M guard fires
        ) u_stage (
            .clk(clk),
            .rst(rst),
            .ctrl(ctrl),
            .twiddle_re(tw_re_s),
            .twiddle_im(tw_im_s),
            .in_re(stage_re[s][l]),
            .in_im(stage_im[s][l]),
            .out_re(stage_re[s+1][l]),
            .out_im(stage_im[s+1][l])
        );
      end
    end
  endgenerate

  // Parallel merge stages (LANES > 1).
  generate
    for (s = 0; s < MERGE_STAGES; s = s + 1) begin : g_par_stage
      localparam integer STAGE_NUM = MDF_STAGES + s;
      localparam integer BF_DIST = LANES >> (s + 1);

      for (k = 0; k < LANES / 2; k = k + 1) begin : g_butterfly
        localparam integer IDX0 = (k / BF_DIST) * 2 * BF_DIST + (k % BF_DIST);
        localparam integer IDX1 = IDX0 + BF_DIST;

        wire signed [WIDTH-1:0] tw_re_s = par_twiddle_rom_re[s][IDX1];
        wire signed [WIDTH-1:0] tw_im_s = par_twiddle_rom_im[s][IDX1];

        wire signed [WIDTH-1:0] sum_re, sum_im, diff_re, diff_im;
        wire signed [WIDTH-1:0] diff_tw_re, diff_tw_im;

        fft_butterfly #(.WIDTH(WIDTH)) bf (
            .x0_re(stage_re[STAGE_NUM][IDX0]),
            .x0_im(stage_im[STAGE_NUM][IDX0]),
            .x1_re(stage_re[STAGE_NUM][IDX1]),
            .x1_im(stage_im[STAGE_NUM][IDX1]),
            .sum_re(sum_re), .sum_im(sum_im),
            .diff_re(diff_re), .diff_im(diff_im)
        );

        q_complex_mul #(.X(WIDTH - 1)) tw_mul (
            .a_re(diff_re), .a_im(diff_im),
            .b_re(tw_re_s), .b_im(tw_im_s),
            .res_re(diff_tw_re), .res_im(diff_tw_im)
        );

        assign stage_re[STAGE_NUM+1][IDX0] = sum_re;
        assign stage_im[STAGE_NUM+1][IDX0] = sum_im;
        assign stage_re[STAGE_NUM+1][IDX1] = diff_tw_re;
        assign stage_im[STAGE_NUM+1][IDX1] = diff_tw_im;
      end
    end
  endgenerate

  // Pack outputs.
  generate
    for (l = 0; l < LANES; l = l + 1) begin : g_pack_out
      assign data_out[l*2*WIDTH +: WIDTH] = stage_re[TOTAL_STAGES][l];
      assign data_out[l*2*WIDTH + WIDTH +: WIDTH] = stage_im[TOTAL_STAGES][l];
    end
  endgenerate
endmodule
