module lms_wud_block #(
    parameter integer TAPS  = 2,
    parameter integer DELAY = 0,
    parameter integer WIDTH = 16,
    parameter integer LANES = 1
) (
    input wire clk,
    input wire en,
    input wire rst,
    input wire valid_in,
    input wire signed [TAPS*WIDTH-1:0] weights_in,  // w[0] w[1] w[2] ...
    input wire signed [LANES*WIDTH-1:0] error_in,  // e[0] e[-1] e[-2] ...
    input wire signed [LANES*WIDTH-1:0] data_in,  // u[0] u[-1] u[-2] ...
    input wire signed [WIDTH-1:0] mu,
    output wire signed [TAPS*WIDTH-1:0] weights_out,  // w[0] w[1] w[2] ...
    output wire valid_out
);
  localparam integer WINDOW = TAPS + LANES - 1;
  localparam integer VALID_DELAY = DELAY + 1;

  genvar k;

  reg signed [WIDTH*TAPS-1:0] weights_reg;
  always @(posedge clk) begin
    if (rst) begin : clear_weights
      weights_reg <= 0;
    end else if (en) begin : load_weights
      weights_reg <= weights_in;
    end
  end

  wire signed [WINDOW*WIDTH-1:0] window;
  delay_line #(
      .WIDTH(WIDTH),
      .LANES(LANES),
      .DEPTH(TAPS)
  ) u_delay_line (
      .clk(clk),
      .en(en & valid_in),
      .rst(rst),
      .data_in(data_in),
      .data_out(window)
  );

  wire signed [WIDTH-1:0] weights_in_unpacked[0:TAPS-1];
  generate
    for (k = 0; k < TAPS; k = k + 1) begin : g_unpack_weights_in
      assign weights_in_unpacked[k] = weights_reg[k*WIDTH+:WIDTH];
    end
  endgenerate

  // Here LENGTH and LANES are swapped compared to the usual MAC, because we
  // want TAPS outputs (aka transposed MAC):
  // Normally: y[lane] = sum[tap](w[tap]x[tap+lane])
  // Here:     w_update[tap] = sum[lane](error[lane] * window[tap+lane])
  wire signed [(2*WIDTH+$clog2(LANES))*TAPS-1:0] w_update;
  mac #(
      .WIDTH (WIDTH),
      .LANES (TAPS),
      .LENGTH(LANES)
  ) u_mac (
      .data_in (window),
      .weights (error_in),
      .data_out(w_update)
  );

  wire signed [(2*WIDTH+$clog2(LANES))-1:0] w_update_unpacked[0:TAPS-1];
  generate
    for (k = 0; k < TAPS; k = k + 1) begin : g_unpack_w_update
      assign w_update_unpacked[k] = w_update[k*(2*WIDTH+$clog2(LANES))+:2*WIDTH+$clog2(LANES)];
    end
  endgenerate

  // Scale by mu, truncate apply update and saturate.
  wire signed [TAPS*WIDTH-1:0] weights_out_pipeline_in;
  generate
    for (k = 0; k < TAPS; k = k + 1) begin : g_scale_trunc_sat
      wire signed [3*WIDTH+$clog2(LANES)-1:0] w_update_scaled;
      assign w_update_scaled = mu * w_update_unpacked[k];

      wire signed [WIDTH+2+$clog2(LANES)-1:0] w_update_scaled_trunc;
      q_round #(
          .IN_WIDTH (3 * WIDTH + $clog2(LANES)),
          .OUT_WIDTH(WIDTH + 2 + $clog2(LANES))
      ) u_q_round (
          .data_in (w_update_scaled),
          .data_out(w_update_scaled_trunc)
      );

      // +1 bit for potential overflow
      wire signed [WIDTH+3+$clog2(LANES)-1:0] sum;
      assign sum = w_update_scaled_trunc + weights_in_unpacked[k];

      // Saturate the output to fit within WIDTH bits
      wire signed [WIDTH-1:0] w_update_scaled_trunc_sat;
      q_sat #(
          .IN_WIDTH (WIDTH + 3 + $clog2(LANES)),
          .OUT_WIDTH(WIDTH)
      ) u_q_sat (
          .data_in (sum),
          .data_out(w_update_scaled_trunc_sat)
      );

      assign weights_out_pipeline_in[k*WIDTH+:WIDTH] = w_update_scaled_trunc_sat;
    end
  endgenerate

  pipeline #(
      .DELAY(DELAY),
      .WIDTH(TAPS * WIDTH)
  ) u_pipeline (
      .clk(clk),
      .en(en),
      .rst(rst),
      .data_in(weights_out_pipeline_in),
      .data_out(weights_out)
  );

  pipeline #(
      .DELAY(VALID_DELAY),
      .WIDTH(1)
  ) u_valid_pipeline (
      .clk(clk),
      .en(en),
      .rst(rst),
      .data_in(valid_in),
      .data_out(valid_out)
  );
endmodule
