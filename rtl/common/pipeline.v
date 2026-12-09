module pipeline #(
    parameter integer DELAY = 0,
    parameter integer WIDTH = 16
) (
    input wire clk,
    input wire en,
    input wire rst,
    input wire signed [WIDTH-1:0] data_in,
    output wire signed [WIDTH-1:0] data_out
);
  generate
    if (DELAY > 0) begin : g_delay
      reg signed [WIDTH-1:0] pipeline[0:DELAY-1];

      integer i;
      always @(posedge clk) begin
        if (rst) begin : clear_pipeline
          for (i = 0; i < DELAY; i = i + 1) begin
            pipeline[i] <= 0;
          end
        end else if (en) begin : advance_pipeline
          for (i = DELAY - 1; i > 0; i = i - 1) begin
            pipeline[i] <= pipeline[i-1];
          end
          pipeline[0] <= data_in;
        end
      end

      assign data_out = pipeline[DELAY-1];
    end else begin : g_no_delay
      assign data_out = data_in;
    end
  endgenerate
endmodule
