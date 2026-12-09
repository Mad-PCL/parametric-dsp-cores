// Survivor memory by register exchange: every state keeps its own decoded-word
// history and copies its winning predecessor's,
//
//   hist[d] <= (hist[prev[d]] << CODE_k) | bits[d]
//
// A traceback would be a loop (state -> memory read -> state) whose read is a
// DEPTH-wide mux, so its iteration bound grows with TB_LEN and NUM_STATES and M
// cannot pipeline it. Here the only logic between registers is an NI:1 mux --
// two-way at LANES=1 -- since d's predecessors are fixed at elaboration and the
// winner is the low SH_C bits of prev[d].
//
// Depth is counted in SYMBOLS: one step carries CODE_k of them, so TB_STEPS
// steps cover TB_LEN symbols whatever LANES is. Counting steps instead would
// scale the histories and their mux with LANES -- 256 bits per state at
// TB_LEN=16, LANES=16, for 16x the depth anyone asked for.
module viterbi_regexch #(
    parameter integer NUM_STATES = 4,
    parameter integer STATE_BITS = 2,
    parameter integer CODE_k     = 1,   // CODE_k_EFF: words are one macro-step
    parameter integer PM_WIDTH   = 8,
    parameter integer TB_LEN     = 20,  // survivor depth, in info symbols
    parameter integer SH         = 1    // bits shifted in per block: LANES*CODE_k
) (
    input  wire clk,
    input  wire rst,

    input  wire valid_in,
    input  wire [NUM_STATES*STATE_BITS-1:0] prev_state_in,
    input  wire [NUM_STATES*CODE_k-1:0]     bits_in,
    input  wire [NUM_STATES*PM_WIDTH-1:0]   pm_in,

    output reg  [CODE_k-1:0] data_out,
    output reg               valid_out,
    output wire              ready_out
);
  // CODE_k is CODE_k_EFF = LANES*code_k, so one step already carries that many
  // symbols; keep just enough steps to cover TB_LEN of them.
  // +1: the word emitted at step t entered at t-(TB_STEPS-1), so it is
  // (TB_STEPS-1)*CODE_k symbols of future context the depth has to buy.
  localparam integer TB_STEPS = ((TB_LEN + CODE_k - 1) / CODE_k) + 1;
  localparam integer HIST_W   = TB_STEPS * CODE_k;
  localparam integer SH_C    = (SH > STATE_BITS) ? STATE_BITS : SH;
  localparam integer LOW     = STATE_BITS - SH_C;
  localparam integer NI      = 1 << SH_C;
  localparam integer CNT_W   = $clog2(TB_STEPS + 1);
  localparam [PM_WIDTH-1:0] PM_MAX = {PM_WIDTH{1'b1}};

  genvar gs, gi, gl, gn;

  // Best-metric state, lowest wins a tie.
  localparam integer SEL_LEVELS = $clog2(NUM_STATES);
  localparam integer SEL_PAD    = 1 << SEL_LEVELS;

  wire [PM_WIDTH-1:0]   sel_pm   [0:SEL_LEVELS][0:SEL_PAD-1];
  wire [STATE_BITS-1:0] sel_state[0:SEL_LEVELS][0:SEL_PAD-1];

  generate
    for (gi = 0; gi < SEL_PAD; gi = gi + 1) begin : g_sel_leaf
      if (gi < NUM_STATES) begin : g_real
        assign sel_pm   [0][gi] = pm_in[gi*PM_WIDTH +: PM_WIDTH];
        assign sel_state[0][gi] = gi[STATE_BITS-1:0];
      end else begin : g_pad
        assign sel_pm   [0][gi] = PM_MAX;
        assign sel_state[0][gi] = {STATE_BITS{1'b0}};
      end
    end
    for (gl = 1; gl <= SEL_LEVELS; gl = gl + 1) begin : g_sel_level
      localparam integer W = SEL_PAD >> gl;
      for (gn = 0; gn < W; gn = gn + 1) begin : g_sel_node
        wire pick_right = sel_pm[gl-1][2*gn+1] < sel_pm[gl-1][2*gn];
        assign sel_pm   [gl][gn] = pick_right ? sel_pm   [gl-1][2*gn+1] : sel_pm   [gl-1][2*gn];
        assign sel_state[gl][gn] = pick_right ? sel_state[gl-1][2*gn+1] : sel_state[gl-1][2*gn];
      end
    end
  endgenerate

  wire [STATE_BITS-1:0] best_state = sel_state[SEL_LEVELS][0];

  // Newest word in the low CODE_k bits.
  reg [HIST_W-1:0] hist[0:NUM_STATES-1];

  // Predecessor select: an NI:1 mux with no comparators, since the winning i
  // is just the low SH_C bits of prev[d].
  wire [HIST_W-1:0] hist_sel[0:NUM_STATES-1];

  generate
    for (gs = 0; gs < NUM_STATES; gs = gs + 1) begin : g_pred
      wire [SH_C-1:0] pick = prev_state_in[gs*STATE_BITS +: SH_C];
      wire [HIST_W-1:0] cand[0:NI-1];
      for (gi = 0; gi < NI; gi = gi + 1) begin : g_cand
        localparam integer SRC = ((gs & ((1 << LOW) - 1)) << SH_C) | gi;
        assign cand[gi] = hist[SRC];
      end
      assign hist_sel[gs] = cand[pick];
    end
  endgenerate

  // The oldest word is only real once TB_LEN steps have been shifted.
  reg [CNT_W-1:0] fill;
  wire            filled = (fill == TB_STEPS[CNT_W-1:0]);

  assign ready_out = 1'b1;

  integer si;
  always @(posedge clk) begin
    if (rst) begin
      for (si = 0; si < NUM_STATES; si = si + 1)
        hist[si] <= {HIST_W{1'b0}};
      fill      <= {CNT_W{1'b0}};
      valid_out <= 1'b0;
      data_out  <= {CODE_k{1'b0}};
    end else begin
      valid_out <= 1'b0;

      if (valid_in) begin
        for (si = 0; si < NUM_STATES; si = si + 1)
          hist[si] <= (hist_sel[si] << CODE_k) |
                      bits_in[si*CODE_k +: CODE_k];

        if (!filled) fill <= fill + 1'b1;

        // Oldest word of the best state's survivor path. best_state indexes this
        // tick's metrics, so read hist_sel (its path), not the pre-shift hist.
        if (filled) begin
          data_out  <= hist_sel[best_state][HIST_W-1 -: CODE_k];
          valid_out <= 1'b1;
        end
      end
    end
  end

endmodule
