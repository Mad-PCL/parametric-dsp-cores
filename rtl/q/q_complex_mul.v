// Complex multiply of two Q1.X values, result Q1.X: the full product is
// truncated (floor) by X bits and saturated to X+1 bits. A rotation keeps the
// magnitude but not each component, so a component can exceed full scale
// (e.g. -1 * -1, or (1,1) rotated by 45 degrees); saturating keeps that from
// wrapping to the opposite sign.
module q_complex_mul #(
    parameter integer X = 15
)(
    input signed [X:0] a_re, a_im,
    input signed [X:0] b_re, b_im,
    output signed [X:0] res_re, res_im
);
    wire signed [2*X+1:0] re_full, im_full;

    assign re_full = (a_re * b_re) - (a_im * b_im);
    assign im_full = (a_re * b_im) + (a_im * b_re);

    // full >>> X keeps the sign bit: X+2 bits, then saturate to X+1.
    wire signed [X+1:0] re_sh = re_full[2*X+1:X];
    wire signed [X+1:0] im_sh = im_full[2*X+1:X];
    wire re_hi = (re_sh[X+1] == 1'b0) && (re_sh[X] == 1'b1);
    wire re_lo = (re_sh[X+1] == 1'b1) && (re_sh[X] == 1'b0);
    wire im_hi = (im_sh[X+1] == 1'b0) && (im_sh[X] == 1'b1);
    wire im_lo = (im_sh[X+1] == 1'b1) && (im_sh[X] == 1'b0);

    assign res_re = re_hi ? {1'b0, {X{1'b1}}} : re_lo ? {1'b1, {X{1'b0}}} : re_sh[X:0];
    assign res_im = im_hi ? {1'b0, {X{1'b1}}} : im_lo ? {1'b1, {X{1'b0}}} : im_sh[X:0];
endmodule
