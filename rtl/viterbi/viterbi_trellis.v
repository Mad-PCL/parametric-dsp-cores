// Convolutional encoder trellis step (combinational).
// enc_reg = {bits_in, state_in}; next_state = enc_reg >> CODE_k.
// coded_bits[i] = XOR reduce of enc_reg masked by POLY[i].
// Default: rate-1/2 K=3, g0=0b111, g1=0b101.
module viterbi_trellis #(
    parameter integer             CODE_K = 3,
    parameter integer             CODE_n = 2,
    parameter integer             CODE_k = 1,
    parameter [CODE_n*CODE_K-1:0] POLY   = 6'b101_111  // g0=111b, g1=101b
) (
    input  wire [CODE_k*(CODE_K-1)-1:0] state_in,
    input  wire [CODE_k-1:0]            bits_in,
    output wire [CODE_k*(CODE_K-1)-1:0] next_state_out,
    output wire [CODE_n-1:0]            coded_bits_out
);
  localparam integer STATE_BITS = CODE_k * (CODE_K - 1);
  localparam integer REG_W      = CODE_k * CODE_K;

  // Shift register: MSB = newest input, LSB = oldest state bit
  wire [REG_W-1:0] enc_reg = {bits_in, state_in};

  // Drop oldest CODE_k bits
  assign next_state_out = enc_reg[REG_W-1 : CODE_k];

  // Generator polynomial outputs
  genvar gi;
  generate
    for (gi = 0; gi < CODE_n; gi = gi + 1) begin : g_poly
      assign coded_bits_out[gi] = ^(enc_reg & POLY[gi*CODE_K +: CODE_K]);
    end
  endgenerate

endmodule
