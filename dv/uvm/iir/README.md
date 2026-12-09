# IIR pyuvm + pyvsc suite

Run: `make test MODULE=iir` (37 cases: 17 edge configs + 20 seeded random, none slow).
`UVM_SEED=<n>` reproduces a run; `UVM_ITEMS=<n>` scales it.

Reference: `models/iir.py` (`IIRModel`, bit-exact, every cycle, incl. flags and en/rst) plus
`golden.iir_reference` / `golden.iir_error_bound` (scipy, loop-amplified 0.5 LSB, per reset
segment, only up to the first saturation flag and only for sum|a| < 1). The model is a plain
recurrence: `M` is output delay only, so no scattered look-ahead is applied (`IirRef` is a thin
step adapter).

Tests (one uvm_test each, all run in every case sim): random (mixed/full/small/ramp/tones),
corners, saturate (model predicts which flags must fire), en (duty/burst/stall/gaps), reset
(mid-stream, 1..4 cycles, en random), impulse (first response sample == round_sat(b0*amp);
feedback-free filters must drain to exactly zero; then a step and a quarter-scale impulse with
a 300-cycle zero tail for limit cycles in the feedback rounding).

Configs: `iir_items.EDGE` (N_FF/N_FB = 1, LANES >, =, < taps, M = 0/1/2/3/8, WIDTH 4/5/12/24,
COEFF_WIDTH 2/<,> WIDTH, 10 and 9 taps) and `random_cfgs()` (seeded). Coefficients are seeded on
the pytest side: stable (sum|a| 0.3..0.7), marginal (a0 = 0.9), fir (no feedback), single_pole,
hot (0.9 everywhere, saturates), maxmag, most_neg, sparse, alt (alternating signs), zero.
