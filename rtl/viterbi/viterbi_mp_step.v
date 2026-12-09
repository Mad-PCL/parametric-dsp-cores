// Single-symbol min-plus cost matrix: C[s][d] is the branch metric of s -> d
// for rx_in, or INF (all-ones) if that transition is illegal. bits_bus carries
// each finite entry's CODE_k info bits.
//
// Legality is settled at elaboration -- viterbi_trellis.v gives
// d = (b << (STATE_BITS - CODE_k)) | (s >> CODE_k), so b is unique per (s, d)
// and only the 2**CODE_k legal entries per source get a trellis+BMU.
//
// Packing: entry (s, d) at s*NUM_STATES + d. The caller sizes MC_WIDTH for the
// whole block so every merge level shares one INF.
module viterbi_mp_step #(
    parameter integer             CODE_K   = 3,
    parameter integer             CODE_n   = 2,
    parameter integer             CODE_k   = 1,
    parameter integer             MC_WIDTH = 3,  // block-wide cost width
    parameter [CODE_n*CODE_K-1:0] POLY     = 6'b101_111  // g0=111b, g1=101b
) (
    input  wire [CODE_n-1:0]                                        rx_in,
    output wire [(1<<(CODE_k*(CODE_K-1)))*(1<<(CODE_k*(CODE_K-1)))*MC_WIDTH-1:0] cost_bus,
    output wire [(1<<(CODE_k*(CODE_K-1)))*(1<<(CODE_k*(CODE_K-1)))*CODE_k-1:0]   bits_bus
);
  localparam integer STATE_BITS = CODE_k * (CODE_K - 1);
  localparam integer NUM_STATES = 1 << STATE_BITS;
  localparam integer LOW_BITS   = STATE_BITS - CODE_k;   // 0 when CODE_K == 2
  localparam integer LOW_MASK   = (1 << LOW_BITS) - 1;
  // One wider than the largest real cost, so INF is never a finite metric.
  localparam [MC_WIDTH-1:0] INF = {MC_WIDTH{1'b1}};

  genvar gs, gd;
  generate
    for (gs = 0; gs < NUM_STATES; gs = gs + 1) begin : g_src
      for (gd = 0; gd < NUM_STATES; gd = gd + 1) begin : g_dst
        localparam integer IDX   = gs * NUM_STATES + gd;
        localparam integer LEGAL = ((gd & LOW_MASK) == (gs >> CODE_k));
        localparam integer B     = gd >> LOW_BITS;

        if (LEGAL) begin : g_legal
          wire [CODE_n-1:0]     coded_bits;
          wire [STATE_BITS-1:0] ns_unused;
          wire [$clog2(CODE_n+1)-1:0] step_bm;

          viterbi_trellis #(
              .CODE_K(CODE_K),
              .CODE_n(CODE_n),
              .CODE_k(CODE_k),
              .POLY  (POLY)
          ) u_trellis (
              .state_in      (gs[STATE_BITS-1:0]),
              .bits_in       (B[CODE_k-1:0]),
              .next_state_out(ns_unused),
              .coded_bits_out(coded_bits)
          );

          viterbi_bmu #(
              .CODE_n(CODE_n)
          ) u_bmu (
              .rx_in        (rx_in),
              .coded_bits_in(coded_bits),
              .bm_out       (step_bm)
          );

          // Implicit zero-extend: an explicit one would be a zero-width
          // replication at LANES=1, CODE_n=2.
          assign cost_bus[IDX*MC_WIDTH +: MC_WIDTH] = step_bm;
          assign bits_bus[IDX*CODE_k   +: CODE_k  ] = B[CODE_k-1:0];
        end else begin : g_inf
          assign cost_bus[IDX*MC_WIDTH +: MC_WIDTH] = INF;
          assign bits_bus[IDX*CODE_k   +: CODE_k  ] = {CODE_k{1'b0}};
        end
      end
    end
  endgenerate

endmodule
