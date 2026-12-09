// Branch metric unit: Hamming distance between rx and expected coded bits.
module viterbi_bmu #(
    parameter integer CODE_n = 2
) (
    input  wire [CODE_n-1:0]              rx_in,
    input  wire [CODE_n-1:0]              coded_bits_in,
    output wire [$clog2(CODE_n+1)-1:0]   bm_out
);
  localparam integer BM_WIDTH = $clog2(CODE_n + 1);

  wire [CODE_n-1:0] diff = rx_in ^ coded_bits_in;

  // Popcount
  integer i;
  reg [BM_WIDTH-1:0] cnt;
  always @(*) begin
    cnt = {BM_WIDTH{1'b0}};
    for (i = 0; i < CODE_n; i = i + 1)
      cnt = cnt + diff[i];
  end

  assign bm_out = cnt;
endmodule
