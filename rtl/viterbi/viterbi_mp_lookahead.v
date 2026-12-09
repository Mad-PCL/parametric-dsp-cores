// LANES-symbol min-plus look-ahead: the block cost matrix
//
//   C = C_0 (x) C_1 (x) ... (x) C_{LANES-1}
//
// as a balanced tree of min-plus products, ceil(log2 LANES) deep. Only the
// (source, destination) matrix is kept, so it stays NUM_STATES**2 entries
// whatever LANES is, and one trip round the ACS advances LANES symbols.
//
// C is feed-forward, so M pipelines it: M's useful depth is ceil(log2 LANES),
// and zero at LANES=1.
//
// Packing: entry (s, d) at s*NUM_STATES + d, its LANES*CODE_k info bits at
// bits_out[idx*CODE_k_EFF +: CODE_k_EFF], symbol j at [j*CODE_k +: CODE_k].
module viterbi_mp_lookahead #(
    parameter integer             CODE_K = 3,
    parameter integer             CODE_n = 2,
    parameter integer             CODE_k = 1,
    parameter integer             LANES  = 1,
    parameter integer             M      = 0,
    parameter [CODE_n*CODE_K-1:0] POLY   = 6'b101_111  // g0=111b, g1=101b
) (
    input  wire clk,
    input  wire rst,
    input  wire [LANES*CODE_n-1:0] rx_in,     // LANES symbols, [0] oldest

    output wire [(1<<(CODE_k*(CODE_K-1)))*(1<<(CODE_k*(CODE_K-1)))*($clog2(LANES*CODE_n+2))-1:0] cost_out,
    output wire [(1<<(CODE_k*(CODE_K-1)))*(1<<(CODE_k*(CODE_K-1)))*(LANES*CODE_k)-1:0]           bits_out
);
  localparam integer STATE_BITS  = CODE_k * (CODE_K - 1);
  localparam integer NUM_STATES  = 1 << STATE_BITS;
  localparam integer CODE_k_EFF  = LANES * CODE_k;
  // +2, not +1, so INF = all-ones stays above the largest reachable cost.
  localparam integer MC_WIDTH    = $clog2(LANES * CODE_n + 2);
  localparam integer TREE_LEVELS = $clog2(LANES);        // 0 when LANES == 1

  localparam integer COST_BUS_W = NUM_STATES * NUM_STATES * MC_WIDTH;
  localparam integer BITS_BUS_W = NUM_STATES * NUM_STATES * CODE_k_EFF;
  localparam integer STEP_BITS_W = NUM_STATES * NUM_STATES * CODE_k;

  genvar gj, gl, gn, ge;

  // lvl_*[l][n]: node n of level l; level 0 is the LANES single-symbol matrices.
  wire [COST_BUS_W-1:0] lvl_cost[0:TREE_LEVELS][0:LANES-1];
  wire [BITS_BUS_W-1:0] lvl_bits[0:TREE_LEVELS][0:LANES-1];

  // Level 0: one single-symbol cost matrix per lane.
  generate
    for (gj = 0; gj < LANES; gj = gj + 1) begin : g_step
      wire [STEP_BITS_W-1:0] step_bits;

      viterbi_mp_step #(
          .CODE_K  (CODE_K),
          .CODE_n  (CODE_n),
          .CODE_k  (CODE_k),
          .MC_WIDTH(MC_WIDTH),
          .POLY    (POLY)
      ) u_step (
          .rx_in   (rx_in[gj*CODE_n +: CODE_n]),
          .cost_bus(lvl_cost[0][gj]),
          .bits_bus(step_bits)
      );

      // Widen each entry's step bits into the block word at this lane's offset;
      // every other bit is a literal zero, so viterbi_mp_merge.v's OR
      // concatenates cleanly and opt folds the constants away.
      for (ge = 0; ge < NUM_STATES * NUM_STATES; ge = ge + 1) begin : g_widen
        // Zero-extend then shift; a concatenation would be a zero-width
        // replication at LANES=1.
        wire [CODE_k_EFF-1:0] ext = step_bits[ge*CODE_k +: CODE_k];
        assign lvl_bits[0][gj][ge*CODE_k_EFF +: CODE_k_EFF] = ext << (gj*CODE_k);
      end
    end


    // Pairwise merge. An odd trailing node passes through and is picked up
    // later, preserving symbol order, so non-power-of-two LANES just works.
    for (gl = 1; gl <= TREE_LEVELS; gl = gl + 1) begin : g_level
      localparam integer NODES_PREV = (LANES + (1 << (gl-1)) - 1) >> (gl-1);
      localparam integer NODES_CUR  = (LANES + (1 <<  gl)    - 1) >>  gl;

      // Spread M boundaries over the levels (Bresenham): min(M, TREE_LEVELS)
      // in total, and the caller owes the residual.
      localparam integer BOUND_CUR =
          (M == 0 || TREE_LEVELS == 0) ? 0 : (gl       * M + TREE_LEVELS/2) / TREE_LEVELS;
      localparam integer BOUND_PREV =
          (M == 0 || TREE_LEVELS == 0) ? 0 : ((gl - 1) * M + TREE_LEVELS/2) / TREE_LEVELS;
      localparam integer IS_BOUNDARY = (M > 0) && (BOUND_CUR > BOUND_PREV);

      for (gn = 0; gn < NODES_CUR; gn = gn + 1) begin : g_node
        wire [COST_BUS_W-1:0] merged_cost;
        wire [BITS_BUS_W-1:0] merged_bits;

        if (2*gn + 1 < NODES_PREV) begin : g_merge
          // Left child covers the older symbols. A trailing child can be short
          // of a full half-span when LANES is not a power of two, and the merge
          // needs the true spans to know how far each side reaches.
          localparam integer HALF   = 1 << (gl - 1);
          localparam integer REST_L = LANES - (2*gn)     * HALF;
          localparam integer REST_R = LANES - (2*gn + 1) * HALF;
          localparam integer SPAN_L = (REST_L < HALF) ? REST_L : HALF;
          localparam integer SPAN_R = (REST_R < HALF) ? REST_R : HALF;

          viterbi_mp_merge #(
              .NUM_STATES(NUM_STATES),
              .MC_WIDTH  (MC_WIDTH),
              .BITS_W    (CODE_k_EFF),
              .SH_A      (SPAN_L * CODE_k),
              .SH_B      (SPAN_R * CODE_k)
          ) u_merge (
              .a_cost_in(lvl_cost[gl-1][2*gn  ]),
              .a_bits_in(lvl_bits[gl-1][2*gn  ]),
              .b_cost_in(lvl_cost[gl-1][2*gn+1]),
              .b_bits_in(lvl_bits[gl-1][2*gn+1]),
              .cost_out (merged_cost),
              .bits_out (merged_bits)
          );
        end else begin : g_passthru
          assign merged_cost = lvl_cost[gl-1][2*gn];
          assign merged_bits = lvl_bits[gl-1][2*gn];
        end

        if (IS_BOUNDARY) begin : g_reg
          reg [COST_BUS_W-1:0] cost_r;
          reg [BITS_BUS_W-1:0] bits_r;
          always @(posedge clk) begin
            if (rst) begin
              cost_r <= {COST_BUS_W{1'b0}};
              bits_r <= {BITS_BUS_W{1'b0}};
            end else begin
              cost_r <= merged_cost;
              bits_r <= merged_bits;
            end
          end
          assign lvl_cost[gl][gn] = cost_r;
          assign lvl_bits[gl][gn] = bits_r;
        end else begin : g_comb
          assign lvl_cost[gl][gn] = merged_cost;
          assign lvl_bits[gl][gn] = merged_bits;
        end
      end

      for (gn = NODES_CUR; gn < LANES; gn = gn + 1) begin : g_unused
        assign lvl_cost[gl][gn] = {COST_BUS_W{1'b0}};
        assign lvl_bits[gl][gn] = {BITS_BUS_W{1'b0}};
      end
    end
  endgenerate

  assign cost_out = lvl_cost[TREE_LEVELS][0];
  assign bits_out = lvl_bits[TREE_LEVELS][0];

endmodule
