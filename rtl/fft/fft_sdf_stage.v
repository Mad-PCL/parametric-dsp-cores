// Single-path delay-feedback (SDF) radix-2 FFT stage.
//
// For the first STAGE_DELAY cycles (ctrl=0) input samples are pushed into the
// feedback buffer; for the next STAGE_DELAY cycles (ctrl=1) each incoming
// sample is butterflied against the buffered sample: the sum goes straight
// out, the diff is buffered to be emitted (twiddle-multiplied) in the next
// half-period. fft_butterfly applies the per-stage divide-by-2 scaling.
module fft_sdf_stage #(
    parameter WIDTH = 16,
    parameter FFT_SIZE = 1,
    parameter STAGE_DELAY = 1,
    parameter PIPELINE_REGISTERS = 0
) (
    input wire clk,
    input wire rst,
    input wire ctrl,
    input wire signed [WIDTH-1:0] in_re, in_im,
    input wire signed [WIDTH-1:0] twiddle_re, twiddle_im,
    output wire signed [WIDTH-1:0] out_re, out_im
);
  wire signed [WIDTH-1:0] sum_re, sum_im, diff_re, diff_im;
  wire signed [WIDTH-1:0] buffered_re, buffered_im;

  // Output mux: sum goes directly out, buffered diff comes out later.
  wire signed [WIDTH-1:0] mux2_re = ctrl ? sum_re : buffered_re;
  wire signed [WIDTH-1:0] mux2_im = ctrl ? sum_im : buffered_im;

  // Feedback mux: diff goes to the buffer, else the raw input is buffered.
  wire signed [WIDTH-1:0] mux1_re = ctrl ? diff_re : in_re;
  wire signed [WIDTH-1:0] mux1_im = ctrl ? diff_im : in_im;

  // STAGE_DELAY-deep feedback delay (STAGE_DELAY >= 1 always here):
  // rtl/common/pipeline with en tied high, i.e. a plain shift register.
  pipeline #(.WIDTH(WIDTH), .DELAY(STAGE_DELAY)) buffer_re (
      .clk(clk), .en(1'b1), .rst(rst), .data_in(mux1_re), .data_out(buffered_re)
  );
  pipeline #(.WIDTH(WIDTH), .DELAY(STAGE_DELAY)) buffer_im (
      .clk(clk), .en(1'b1), .rst(rst), .data_in(mux1_im), .data_out(buffered_im)
  );

  fft_butterfly #(.WIDTH(WIDTH)) butterfly (
      .x0_re(buffered_re), .x0_im(buffered_im),
      .x1_re(in_re), .x1_im(in_im),
      .sum_re(sum_re), .sum_im(sum_im),
      .diff_re(diff_re), .diff_im(diff_im)
  );

  wire signed [WIDTH-1:0] twiddle_out_re, twiddle_out_im;
  q_complex_mul #(.X(WIDTH - 1)) twiddle_mul (
      .a_re(mux2_re), .a_im(mux2_im),
      .b_re(twiddle_re), .b_im(twiddle_im),
      .res_re(twiddle_out_re), .res_im(twiddle_out_im)
  );

  // Twiddle-multiply the buffered diff (ctrl=0); pass the sum through (ctrl=1).
  wire signed [WIDTH-1:0] stage_out_re = ctrl ? mux2_re : twiddle_out_re;
  wire signed [WIDTH-1:0] stage_out_im = ctrl ? mux2_im : twiddle_out_im;

  // Optional output pipeline registers (retiming distributes them).
  generate
    if (PIPELINE_REGISTERS == 0) begin : g_no_pipeline
      assign out_re = stage_out_re;
      assign out_im = stage_out_im;
    end else begin : g_pipeline
      reg signed [WIDTH-1:0] pipe_re[0:PIPELINE_REGISTERS-1];
      reg signed [WIDTH-1:0] pipe_im[0:PIPELINE_REGISTERS-1];
      integer j;
      always @(posedge clk) begin
        if (rst) begin
          for (j = 0; j < PIPELINE_REGISTERS; j = j + 1) begin
            pipe_re[j] <= 0;
            pipe_im[j] <= 0;
          end
        end else begin
          pipe_re[0] <= stage_out_re;
          pipe_im[0] <= stage_out_im;
          for (j = 1; j < PIPELINE_REGISTERS; j = j + 1) begin
            pipe_re[j] <= pipe_re[j-1];
            pipe_im[j] <= pipe_im[j-1];
          end
        end
      end
      assign out_re = pipe_re[PIPELINE_REGISTERS-1];
      assign out_im = pipe_im[PIPELINE_REGISTERS-1];
    end
  endgenerate
endmodule
