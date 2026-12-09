// Add-Compare-Select. M cycles of input delay for feed-forward slack (the
// look-ahead absorbed PIPE_ABSORBED of them; we add the rest, but always delay
// valid_in by the full M).
//
// bm_in is the block cost matrix C[s][d] at s*NUM_STATES + d, so the recursion
// is  pm_new[d] = min over s of ( pm_hist[s] + C[s][d] ).
//
// Only the sources reaching d are generated: each destination has
// NI = min(2**SH, NUM_STATES) predecessors -- 2 at SH = CODE_k, the textbook
// radix-2 ACS -- against NUM_STATES if reduced densely.
module viterbi_acsu #(
    parameter integer NUM_STATES    = 4,
    parameter integer STATE_BITS    = 2,
    parameter integer CODE_k        = 1,
    parameter integer BM_WIDTH      = 2,
    parameter integer PM_WIDTH      = 8,
    parameter integer M             = 0,
    parameter integer PIPE_ABSORBED = 0,
    parameter integer SH            = 1   // bits shifted in per block: LANES*CODE_k
) (
    input wire clk,
    input wire rst,

    input wire valid_in,
    input wire [NUM_STATES*NUM_STATES*BM_WIDTH-1:0] bm_in,
    input wire [NUM_STATES*NUM_STATES*CODE_k-1:0]   bits_in,

    output wire [  NUM_STATES*PM_WIDTH-1:0] pm_out,
    output wire [NUM_STATES*STATE_BITS-1:0] prev_state_out,
    output wire [    NUM_STATES*CODE_k-1:0] bits_out,
    output wire                             valid_out
);
  localparam integer PM_BUS_W       = NUM_STATES * PM_WIDTH;
  localparam integer PS_BUS_W       = NUM_STATES * STATE_BITS;
  localparam integer BI_BUS_W       = NUM_STATES * CODE_k;
  localparam integer BM_DATA_W      = NUM_STATES * NUM_STATES * BM_WIDTH;
  localparam integer BI_DATA_W      = NUM_STATES * NUM_STATES * CODE_k;
  localparam [PM_WIDTH-1:0] PM_MAX  = {PM_WIDTH{1'b1}};
  // PM_INIT: state 0 metric = 0, all others = PM_MAX
  localparam [PM_BUS_W-1:0] PM_INIT = {{(PM_BUS_W-PM_WIDTH){1'b1}}, {PM_WIDTH{1'b0}}};

  genvar gs, gi, gl, gn;

  // Predecessors per destination, and the tree over them.
  localparam integer SH_C   = (SH > STATE_BITS) ? STATE_BITS : SH;
  localparam integer LOW    = STATE_BITS - SH_C;   // s bits pinned by d
  localparam integer NI     = 1 << SH_C;
  localparam integer LEVELS = $clog2(NI);
  localparam integer PAD    = 1 << LEVELS;

  // The look-ahead tells us how many stages it swallowed; we owe the rest.
  localparam integer LA_M    = (PIPE_ABSORBED < M) ? PIPE_ABSORBED : M;
  localparam integer RESID_M = M - LA_M;

  wire [BM_DATA_W-1:0] bm_delayed;
  wire [BI_DATA_W-1:0] bi_delayed;
  wire                 acs_en;

  generate
    if (RESID_M == 0) begin : g_payload_direct
      assign bm_delayed = bm_in;
      assign bi_delayed = bits_in;
    end else begin : g_payload_delay
      // Cost and bits shift together so an entry keeps its own info word.
      localparam integer DL_W = BM_DATA_W + BI_DATA_W;
      wire [RESID_M*DL_W-1:0] dl_taps;

      delay_line #(
          .WIDTH(DL_W),
          .DEPTH(RESID_M),
          .LANES(1)
      ) u_dl (
          .clk     (clk),
          .en      (1'b1),        // free-running
          .rst     (rst),
          .data_in ({bm_in, bits_in}),
          .data_out(dl_taps)
      );

      assign bi_delayed = dl_taps[(RESID_M-1)*DL_W              +: BI_DATA_W];
      assign bm_delayed = dl_taps[(RESID_M-1)*DL_W + BI_DATA_W  +: BM_DATA_W];
    end

    if (M == 0) begin : g_valid_direct
      assign acs_en = valid_in;
    end else begin : g_valid_delay
      wire [M-1:0] valid_taps;

      delay_line #(
          .WIDTH(1),
          .DEPTH(M),
          .LANES(1)
      ) u_vdl (
          .clk     (clk),
          .en      (1'b1),        // free-running
          .rst     (rst),
          .data_in (valid_in),
          .data_out(valid_taps)
      );

      assign acs_en = valid_taps[M-1];
    end
  endgenerate

  // Path metrics from the previous step; carries over between blocks.
  reg [PM_BUS_W-1:0] pm_hist;

  wire [PM_WIDTH-1:0] pm_hist_u[0:NUM_STATES-1];
  generate
    for (gs = 0; gs < NUM_STATES; gs = gs + 1) begin : g_unpack_pm
      assign pm_hist_u[gs] = pm_hist[gs*PM_WIDTH +: PM_WIDTH];
    end
  endgenerate

  // Add, then min-by-pm over the NI predecessors of each destination. Ties go
  // to the lower source state; viterbi_mp_merge.v settles the other half of the
  // survivor rule by breaking equal-cost ties on the info-bit word.
  wire [PM_WIDTH-1:0]   tree_pm  [0:NUM_STATES-1][0:LEVELS][0:PAD-1];
  wire [STATE_BITS-1:0] tree_prev[0:NUM_STATES-1][0:LEVELS][0:PAD-1];
  wire [CODE_k-1:0]     tree_bits[0:NUM_STATES-1][0:LEVELS][0:PAD-1];

  generate
    for (gs = 0; gs < NUM_STATES; gs = gs + 1) begin : g_sel_d
      // Leaf gi is gs's gi'th predecessor, ascending so ties still go to the
      // lowest source. INF must be masked, not just added: PM_WIDTH is far
      // wider than the cost width, so pm+INF lands nowhere near PM_MAX.
      for (gi = 0; gi < PAD; gi = gi + 1) begin : g_leaf
        if (gi < NI) begin : g_real
          localparam integer SRC    = ((gs & ((1 << LOW) - 1)) << SH_C) | gi;
          localparam integer MP_IDX = SRC * NUM_STATES + gs;

          wire [PM_WIDTH:0] sum_w =
              pm_hist_u[SRC] + bm_delayed[MP_IDX*BM_WIDTH +: BM_WIDTH];
          wire [PM_WIDTH-1:0] pm_cand;

          q_sat_unsigned #(
              .IN_WIDTH (PM_WIDTH + 1),
              .OUT_WIDTH(PM_WIDTH)
          ) u_sat (
              .data_in (sum_w),
              .data_out(pm_cand),
              .ovf_out ()
          );

          wire mp_inf = &bm_delayed[MP_IDX*BM_WIDTH +: BM_WIDTH];
          assign tree_pm  [gs][0][gi] = mp_inf ? PM_MAX : pm_cand;
          assign tree_prev[gs][0][gi] = SRC[STATE_BITS-1:0];
          assign tree_bits[gs][0][gi] = bi_delayed[MP_IDX*CODE_k +: CODE_k];
        end else begin : g_pad
          assign tree_pm  [gs][0][gi] = PM_MAX;
          assign tree_prev[gs][0][gi] = {STATE_BITS{1'b0}};
          assign tree_bits[gs][0][gi] = {CODE_k{1'b0}};
        end
      end

      // Levels 1..LEVELS: pairwise min-by-pm merge, left (lower index) wins ties.
      for (gl = 1; gl <= LEVELS; gl = gl + 1) begin : g_level
        localparam integer WIDTH_L = PAD >> gl;
        for (gn = 0; gn < WIDTH_L; gn = gn + 1) begin : g_node
          wire pick_right = tree_pm[gs][gl-1][2*gn+1] < tree_pm[gs][gl-1][2*gn];
          assign tree_pm  [gs][gl][gn] = pick_right ? tree_pm  [gs][gl-1][2*gn+1] : tree_pm  [gs][gl-1][2*gn];
          assign tree_prev[gs][gl][gn] = pick_right ? tree_prev[gs][gl-1][2*gn+1] : tree_prev[gs][gl-1][2*gn];
          assign tree_bits[gs][gl][gn] = pick_right ? tree_bits[gs][gl-1][2*gn+1] : tree_bits[gs][gl-1][2*gn];
        end
      end
    end
  endgenerate

  // Pack the combinational outputs
  wire [PM_BUS_W-1:0] acs_pm_comb;
  wire [PS_BUS_W-1:0] acs_prev_comb;
  wire [BI_BUS_W-1:0] acs_bits_comb;

  generate
    for (gs = 0; gs < NUM_STATES; gs = gs + 1) begin : g_pack_out
      assign acs_pm_comb  [gs*PM_WIDTH   +: PM_WIDTH  ] = tree_pm  [gs][LEVELS][0];
      assign acs_prev_comb[gs*STATE_BITS +: STATE_BITS] = tree_prev[gs][LEVELS][0];
      assign acs_bits_comb[gs*CODE_k     +: CODE_k    ] = tree_bits[gs][LEVELS][0];
    end
  endgenerate

  // Re-base the metrics, off the recursion's critical path. Without it every
  // state pins at PM_MAX and the decoder collapses. Only differences matter
  // downstream, so any constant subtracted from all states is free: when every
  // top bit is set, that constant is 2**(PM_WIDTH-1) and subtracting it is just
  // clearing the bit -- a 1-bit AND tree instead of a comparator tree in the
  // loop, and the same decoded bits.
  wire [NUM_STATES-1:0] pm_top;
  generate
    for (gs = 0; gs < NUM_STATES; gs = gs + 1) begin : g_top
      assign pm_top[gs] = acs_pm_comb[gs*PM_WIDTH + PM_WIDTH-1];
    end
  endgenerate

  wire rebase = &pm_top;

  wire [PM_BUS_W-1:0] acs_pm_norm;
  generate
    for (gs = 0; gs < NUM_STATES; gs = gs + 1) begin : g_norm_pm
      assign acs_pm_norm[gs*PM_WIDTH +: PM_WIDTH-1] =
             acs_pm_comb[gs*PM_WIDTH +: PM_WIDTH-1];
      assign acs_pm_norm[gs*PM_WIDTH + PM_WIDTH-1] =
             acs_pm_comb[gs*PM_WIDTH + PM_WIDTH-1] & ~rebase;
    end
  endgenerate

  // Output registers; pm_hist updated on every ACS step.
  reg [PM_BUS_W-1:0] pm_reg;
  reg [PS_BUS_W-1:0] prev_reg;
  reg [BI_BUS_W-1:0] bits_reg;
  reg                valid_out_r;

  always @(posedge clk) begin
    if (rst) begin
      pm_hist     <= PM_INIT;
      pm_reg      <= PM_INIT;
      prev_reg    <= {PS_BUS_W{1'b0}};
      bits_reg    <= {BI_BUS_W{1'b0}};
      valid_out_r <= 1'b0;
    end else begin
      valid_out_r <= acs_en;
      if (acs_en) begin
        pm_hist  <= acs_pm_norm;
        pm_reg   <= acs_pm_norm;
        prev_reg <= acs_prev_comb;
        bits_reg <= acs_bits_comb;
      end
    end
  end

  assign pm_out         = pm_reg;
  assign prev_state_out = prev_reg;
  assign bits_out       = bits_reg;
  assign valid_out      = valid_out_r;

endmodule
