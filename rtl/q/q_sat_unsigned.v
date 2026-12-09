module q_sat_unsigned #(
    parameter integer IN_WIDTH  = 17,
    parameter integer OUT_WIDTH = 16
) (
    input  wire [IN_WIDTH-1:0]  data_in,
    output wire [OUT_WIDTH-1:0] data_out,
    output wire                 ovf_out
);
    localparam [OUT_WIDTH-1:0] MAX_VAL = {OUT_WIDTH{1'b1}};

    assign ovf_out  = |data_in[IN_WIDTH-1:OUT_WIDTH];
    assign data_out = ovf_out ? MAX_VAL : data_in[OUT_WIDTH-1:0];

endmodule
