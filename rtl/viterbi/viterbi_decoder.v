// Viterbi decoder (hard-decision).
//
// LANES symbols per ACS step, via the min-plus block cost matrix that
// viterbi_mp_lookahead.v builds -- area linear in LANES, ACS recursion depth
// log2(NUM_STATES).
module viterbi_decoder #(
    parameter integer CODE_K = 3,  // constraint length
    parameter integer CODE_n = 2,  // coded bits per symbol
    parameter integer CODE_k = 1,  // info bits per symbol
    // Generator i at [i*CODE_K +: CODE_K]. Override alongside CODE_K/CODE_n --
    // the default is the K=3 code (g0=111b, g1=101b) and Verilog would silently
    // resize it.
    parameter [CODE_n*CODE_K-1:0] POLY = 6'b101_111,
    parameter integer TB_LEN = 20, // survivor depth, in info symbols
    parameter integer M      = 0,  // pipeline depth; adds M cycles of latency
    parameter integer LANES  = 1   // look-ahead radix (symbols per ACS step)
) (
    input wire clk,
    input wire rst,

    input  wire                    valid_in,
    input  wire [LANES*CODE_n-1:0] data_in,  // [i*CODE_n +: CODE_n] = symbol i, [0] oldest

    output wire [LANES*CODE_k-1:0] data_out, // [i*CODE_k +: CODE_k] = info bits i, [0] oldest
    output wire                    valid_out,
    output wire                    ready_out
);
  // Parameter checks: an illegal value instantiates a module that does not
  // exist, so elaboration fails in every tool; the module name is the message.
  generate
    if (CODE_K < 2) begin : g_invalid_code_k_constraint
      ERROR_viterbi_decoder_CODE_K_must_be_ge_2 u_param_error ();
    end

    if (CODE_n < 1) begin : g_invalid_code_n
      ERROR_viterbi_decoder_CODE_n_must_be_ge_1 u_param_error ();
    end

    // CODE_k > 1 encodes a degenerate code (POLY slices miss the input bits).
    if (CODE_k != 1) begin : g_invalid_code_k
      ERROR_viterbi_decoder_CODE_k_must_be_1 u_param_error ();
    end

    if (TB_LEN < 1) begin : g_invalid_tb_len
      ERROR_viterbi_decoder_TB_LEN_must_be_ge_1 u_param_error ();
    end

    if (M < 0) begin : g_invalid_m
      ERROR_viterbi_decoder_M_must_be_ge_0 u_param_error ();
    end

    if (LANES < 1) begin : g_invalid_lanes
      ERROR_viterbi_decoder_LANES_must_be_ge_1 u_param_error ();
    end
  endgenerate

  localparam integer STATE_BITS   = CODE_k * (CODE_K - 1);
  localparam integer NUM_STATES   = 1 << STATE_BITS;
  localparam integer CODE_k_EFF   = LANES * CODE_k;
  // MC_WIDTH is wider than PM_WIDTH's basis only to fit the INF sentinel.
  localparam integer BM_WIDTH     = $clog2(LANES * CODE_n + 1);
  localparam integer PM_WIDTH     = BM_WIDTH + $clog2(TB_LEN) + 2;
  localparam integer MC_WIDTH     = $clog2(LANES * CODE_n + 2);
  // Stages the merge tree can absorb; viterbi_acsu adds the rest.
  localparam integer TREE_LEVELS   = $clog2(LANES);
  localparam integer PIPE_ABSORBED = (M < TREE_LEVELS) ? M : TREE_LEVELS;

  localparam integer ACS_BM_BUS_W = NUM_STATES * NUM_STATES * MC_WIDTH;
  localparam integer ACS_BI_BUS_W = NUM_STATES * NUM_STATES * CODE_k_EFF;

  // Block cost matrix, entry (s,d) at s*NUM_STATES + d.
  wire [ACS_BM_BUS_W-1:0] acs_bm_in;
  wire [ACS_BI_BUS_W-1:0] acs_bi_in;

  viterbi_mp_lookahead #(
      .CODE_K(CODE_K),
      .CODE_n(CODE_n),
      .CODE_k(CODE_k),
      .LANES (LANES),
      .M     (M),
      .POLY  (POLY)
  ) u_mp_lookahead (
      .clk     (clk),
      .rst     (rst),
      .rx_in   (data_in),
      .cost_out(acs_bm_in),
      .bits_out(acs_bi_in)
  );

  // The survivor stage never stalls: accept input whenever it is valid.
  wire survivor_ready;
  wire driver_ready = survivor_ready;
  wire gated_valid  = valid_in && driver_ready;

  wire [NUM_STATES*PM_WIDTH-1:0]   pm_packed;
  wire [NUM_STATES*STATE_BITS-1:0] prev_state_packed;
  wire [NUM_STATES*CODE_k_EFF-1:0] bits_packed;
  wire acs_valid_out;

  viterbi_acsu #(
      .NUM_STATES   (NUM_STATES),
      .STATE_BITS   (STATE_BITS),
      .CODE_k       (CODE_k_EFF),
      .BM_WIDTH     (MC_WIDTH),
      .PM_WIDTH     (PM_WIDTH),
      .M            (M),
      .PIPE_ABSORBED(PIPE_ABSORBED),
      .SH           (CODE_k_EFF)
  ) u_acs (
      .clk           (clk),
      .rst           (rst),
      .valid_in      (gated_valid),
      .bm_in         (acs_bm_in),
      .bits_in       (acs_bi_in),
      .pm_out        (pm_packed),
      .prev_state_out(prev_state_packed),
      .bits_out      (bits_packed),
      .valid_out     (acs_valid_out)
  );

  viterbi_regexch #(
      .NUM_STATES(NUM_STATES),
      .STATE_BITS(STATE_BITS),
      .CODE_k    (CODE_k_EFF),
      .PM_WIDTH  (PM_WIDTH),
      .TB_LEN    (TB_LEN),
      .SH        (CODE_k_EFF)
  ) u_survivor (
      .clk          (clk),
      .rst          (rst),
      .valid_in     (acs_valid_out),
      .prev_state_in(prev_state_packed),
      .bits_in      (bits_packed),
      .pm_in        (pm_packed),
      .data_out     (data_out),
      .valid_out    (valid_out),
      .ready_out    (survivor_ready)
  );

  assign ready_out = driver_ready;

endmodule
