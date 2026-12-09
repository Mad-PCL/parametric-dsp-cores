module fft_butterfly #(
    parameter WIDTH = 16
)(
    input wire signed [WIDTH - 1:0] x0_re, x0_im,
    input wire signed [WIDTH - 1:0] x1_re, x1_im,
    output wire signed [WIDTH - 1:0] sum_re, sum_im,
    output wire signed [WIDTH - 1:0] diff_re, diff_im
);
    // Perform additions/subtractions in one extra bit to avoid overflow,
    // then scale by 2 (right-shift by 1) as standard for fixed-point FFT
    // so each stage applies a divide-by-2 to keep values in range.
    wire signed [WIDTH:0] sum_re_full  = x0_re + x1_re;
    wire signed [WIDTH:0] sum_im_full  = x0_im + x1_im;
    wire signed [WIDTH:0] diff_re_full = x0_re - x1_re;
    wire signed [WIDTH:0] diff_im_full = x0_im - x1_im;

    // Arithmetic right-shift by 1: take bits [WIDTH:1]
    assign sum_re  = sum_re_full[WIDTH:1];
    assign sum_im  = sum_im_full[WIDTH:1];
    assign diff_re = diff_re_full[WIDTH:1];
    assign diff_im = diff_im_full[WIDTH:1];
endmodule
