// One min-plus (tropical) matrix product:  C[s][d] = min_m ( A[s][m] + B[m][d] )
//
// with the argmin's bit vectors merged -- A covers the older symbols, B the
// newer, so their slices are disjoint and merging is an OR.
//
// Only reachable (s, m, d) triples are generated: fixing (s, d) pins all but
// SH_A+SH_B-STATE_BITS bits of m, leaving NM = 2**max(0, SH_A+SH_B-STATE_BITS)
// candidates -- exactly one, a pure add, until paths can reconverge. The dense
// form is the same silicon but 262144 nodes per merge at CODE_K=7 against 256.
//
// Costs saturate at INF = all-ones, so INF is absorbing and no chain of adds
// wraps two infinities into a small winning cost. Min-plus is associative in
// the cost but not the argmin, so nodes compare {cost, bits} as one number,
// with m ascending: ties go to the lowest m, as a dense scan would.
module viterbi_mp_merge #(
    parameter integer NUM_STATES = 4,
    parameter integer MC_WIDTH   = 3,
    parameter integer BITS_W     = 1,  // CODE_k_EFF: full block bit-word width
    // Bits shifted in by each operand's block: symbols covered * CODE_k.
    parameter integer SH_A       = 1,
    parameter integer SH_B       = 1
) (
    input  wire [NUM_STATES*NUM_STATES*MC_WIDTH-1:0] a_cost_in,
    input  wire [NUM_STATES*NUM_STATES*BITS_W-1:0]   a_bits_in,
    input  wire [NUM_STATES*NUM_STATES*MC_WIDTH-1:0] b_cost_in,
    input  wire [NUM_STATES*NUM_STATES*BITS_W-1:0]   b_bits_in,
    output wire [NUM_STATES*NUM_STATES*MC_WIDTH-1:0] cost_out,
    output wire [NUM_STATES*NUM_STATES*BITS_W-1:0]   bits_out
);
  localparam integer STATE_BITS = $clog2(NUM_STATES);
  // Shifting past STATE_BITS reaches everything, so clamp first.
  localparam integer A_SH  = (SH_A > STATE_BITS) ? STATE_BITS : SH_A;
  localparam integer B_SH  = (SH_B > STATE_BITS) ? STATE_BITS : SH_B;
  localparam integer LOW_A = STATE_BITS - A_SH;   // m bits pinned by s
  localparam integer LOW_B = STATE_BITS - B_SH;   // m bits pinned by d
  localparam integer FREE  = A_SH + B_SH - STATE_BITS;
  localparam integer NM    = (FREE <= 0) ? 1 : (1 << FREE);

  localparam integer SH_C  = SH_A + SH_B;
  localparam integer LOW_C = (SH_C >= STATE_BITS) ? 0 : STATE_BITS - SH_C;

  localparam integer LEVELS = $clog2(NM);         // 0 when NM == 1
  localparam integer PAD    = 1 << LEVELS;
  localparam integer KEY_W  = MC_WIDTH + BITS_W;  // {cost, bits} compare key
  localparam [MC_WIDTH-1:0] INF = {MC_WIDTH{1'b1}};

  genvar gs, gd, gm, gl, gn;

  generate
    for (gs = 0; gs < NUM_STATES; gs = gs + 1) begin : g_src
      for (gd = 0; gd < NUM_STATES; gd = gd + 1) begin : g_dst
        localparam integer OUT_IDX = gs * NUM_STATES + gd;
        localparam integer REACHABLE =
            (SH_C >= STATE_BITS) || ((gd & ((1 << LOW_C) - 1)) == (gs >> SH_C));

        if (!REACHABLE) begin : g_unreachable
          assign cost_out[OUT_IDX*MC_WIDTH +: MC_WIDTH] = INF;
          assign bits_out[OUT_IDX*BITS_W   +: BITS_W  ] = {BITS_W{1'b0}};
        end else begin : g_reach
          // Min-by-{cost,bits} over the NM mid-states, $clog2(NM) deep -- so
          // no tree at all until paths can reconverge and NM leaves 1.
          wire [MC_WIDTH-1:0] node_cost[0:LEVELS][0:PAD-1];
          wire [BITS_W-1:0]   node_bits[0:LEVELS][0:PAD-1];

          for (gm = 0; gm < PAD; gm = gm + 1) begin : g_leaf
            if (gm < NM) begin : g_real
              // The one mid-state consistent with (s, d) and this free index.
              localparam integer MID =
                  (((gd & ((1 << LOW_B) - 1)) << B_SH) | (gm << LOW_A) | (gs >> A_SH))
                  & (NUM_STATES - 1);
              localparam integer A_IDX = gs  * NUM_STATES + MID;
              localparam integer B_IDX = MID * NUM_STATES + gd;

              wire [MC_WIDTH:0] sum_w =
                  a_cost_in[A_IDX*MC_WIDTH +: MC_WIDTH] +
                  b_cost_in[B_IDX*MC_WIDTH +: MC_WIDTH];

              q_sat_unsigned #(
                  .IN_WIDTH (MC_WIDTH + 1),
                  .OUT_WIDTH(MC_WIDTH)
              ) u_sat (
                  .data_in (sum_w),
                  .data_out(node_cost[0][gm]),
                  .ovf_out ()
              );

              // Disjoint bit ranges: a plain OR concatenates the two halves.
              assign node_bits[0][gm] = a_bits_in[A_IDX*BITS_W +: BITS_W] |
                                        b_bits_in[B_IDX*BITS_W +: BITS_W];
            end else begin : g_pad
                  assign node_cost[0][gm] = INF;
              assign node_bits[0][gm] = {BITS_W{1'b0}};
            end
          end

          // Strict `<`, so the left (lower m) child wins an exact key tie.
          for (gl = 1; gl <= LEVELS; gl = gl + 1) begin : g_level
            localparam integer WIDTH_L = PAD >> gl;
            for (gn = 0; gn < WIDTH_L; gn = gn + 1) begin : g_node
              wire [KEY_W-1:0] key_l = {node_cost[gl-1][2*gn  ], node_bits[gl-1][2*gn  ]};
              wire [KEY_W-1:0] key_r = {node_cost[gl-1][2*gn+1], node_bits[gl-1][2*gn+1]};
              wire pick_right = key_r < key_l;
              assign node_cost[gl][gn] = pick_right ? node_cost[gl-1][2*gn+1] : node_cost[gl-1][2*gn];
              assign node_bits[gl][gn] = pick_right ? node_bits[gl-1][2*gn+1] : node_bits[gl-1][2*gn];
            end
          end

          assign cost_out[OUT_IDX*MC_WIDTH +: MC_WIDTH] = node_cost[LEVELS][0];
          assign bits_out[OUT_IDX*BITS_W   +: BITS_W  ] = node_bits[LEVELS][0];
        end
      end
    end
  endgenerate

endmodule
