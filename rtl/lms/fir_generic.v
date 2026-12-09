/*
  FIR filter with variable coefficients.

  y[n] = h[n]^T u[n] (dot product of impulse response and input vector)
*/
module fir_generic #(
    parameter integer TAPS  = 2,  // Number of filter taps
    parameter integer LANES = 1,  // Number of parallel lanes
    parameter integer DELAY = 0,  // Pipeline delay cycles
    parameter integer WIDTH = 16  // Bit width of coefficients and data
) (
    input wire clk,  // Clock signal
    input wire en,  // Enable signal for the FIR block
    input wire rst,  // Reset signal (synchronous)
    input wire data_valid_in,  // Indicates when the input data is valid
    input wire coeff_valid_in,  // Indicates when the input coefficients are valid for load
    input wire signed [WIDTH*TAPS-1:0] coeff_in,  // LSB h[0] h[1] h[2] ... MSB
    input wire signed [LANES*WIDTH-1:0] data_in,  // LSB u[0] u[-1] u[-2] ... MSB
    output wire signed [LANES*WIDTH-1:0] data_out,  // LSB y[0] y[-1] y[-2] ... MSB
    output wire data_valid_out,  // Indicates when the output data is valid
    output wire [LANES-1:0] ovf_pos_out,  // Indicates if positive overflow occurred
    output wire [LANES-1:0] ovf_neg_out  // Indicates if negative overflow occurred
);
  localparam integer WINDOW = TAPS + LANES - 1;
  localparam integer MAC_RESULT_FULL_WIDTH = 2 * WIDTH + $clog2(TAPS);
  localparam integer MAC_RESULT_ROUNDED_WIDTH = WIDTH + 1 + $clog2(TAPS);
  localparam integer VALID_DELAY = DELAY + 1;  // +1 cycle for delay line input

  genvar g;

  // Valid signal
  pipeline #(
      .DELAY(VALID_DELAY),
      .WIDTH(1)
  ) u_valid_pipeline (
      .clk(clk),
      .en(en),
      .rst(rst),
      .data_in(data_valid_in),
      .data_out(data_valid_out)
  );

  // FIR Window
  wire signed [WINDOW*WIDTH-1:0] window;
  delay_line #(
      .WIDTH(WIDTH),
      .DEPTH(TAPS),
      .LANES(LANES)
  ) u_delay_line (
      .clk(clk),
      .en(en & data_valid_in),  // Only shift in new data when data_valid_in is high
      .rst(rst),
      .data_in(data_in),
      .data_out(window)
  );

  // Coefficient loading
  reg signed [WIDTH*TAPS-1:0] coeff_reg;
  always @(posedge clk) begin
    if (rst) begin : clear_coeff
      coeff_reg <= 0;
    end else if (en & coeff_valid_in) begin : load_coeff
      coeff_reg <= coeff_in;
    end
  end

  // MAC between coeffs and window
  wire signed [MAC_RESULT_FULL_WIDTH*LANES-1:0] mac_result;
  mac #(
      .LANES (LANES),
      .LENGTH(TAPS),
      .WIDTH (WIDTH)
  ) u_mac (
      .data_in (window),
      .weights (coeff_reg),
      .data_out(mac_result)
  );

  wire [LANES-1:0] ovf_pos_packed;
  wire [LANES-1:0] ovf_neg_packed;
  wire signed [LANES*WIDTH-1:0] mac_result_packed;
  generate
    for (g = 0; g < LANES; g = g + 1) begin : g_trunc_sat
      // Unpack
      wire signed [MAC_RESULT_FULL_WIDTH-1:0] mac_result_full;
      assign mac_result_full = mac_result[g*MAC_RESULT_FULL_WIDTH+:MAC_RESULT_FULL_WIDTH];

      // Round
      wire signed [MAC_RESULT_ROUNDED_WIDTH-1:0] mac_result_trunc;
      q_round #(
          .IN_WIDTH (MAC_RESULT_FULL_WIDTH),
          .OUT_WIDTH(MAC_RESULT_ROUNDED_WIDTH)
      ) u_q_round (
          .data_in (mac_result_full),
          .data_out(mac_result_trunc)
      );

      // Saturate
      wire signed [WIDTH-1:0] mac_result_sat;
      wire ovf_pos;
      wire ovf_neg;
      q_sat #(
          .IN_WIDTH (MAC_RESULT_ROUNDED_WIDTH),
          .OUT_WIDTH(WIDTH)
      ) u_q_sat (
          .data_in(mac_result_trunc),
          .data_out(mac_result_sat),
          .ovf_pos_out(ovf_pos),
          .ovf_neg_out(ovf_neg)
      );

      // Pack
      assign mac_result_packed[g*WIDTH+:WIDTH] = mac_result_sat;
      assign ovf_pos_packed[g] = ovf_pos;
      assign ovf_neg_packed[g] = ovf_neg;
    end
  endgenerate

  // Output pipeline
  pipeline #(
      .DELAY(DELAY),
      .WIDTH(LANES * WIDTH)
  ) u_data_pipeline (
      .clk(clk),
      .en(en),
      .rst(rst),
      .data_in(mac_result_packed),
      .data_out(data_out)
  );

  pipeline #(
      .DELAY(DELAY),
      .WIDTH(LANES)
  ) u_ovf_pos_pipeline (
      .clk(clk),
      .en(en),
      .rst(rst),
      .data_in(ovf_pos_packed),
      .data_out(ovf_pos_out)
  );

  pipeline #(
      .DELAY(DELAY),
      .WIDTH(LANES)
  ) u_ovf_neg_pipeline (
      .clk(clk),
      .en(en),
      .rst(rst),
      .data_in(ovf_neg_packed),
      .data_out(ovf_neg_out)
  );
endmodule
