# FIR pyuvm + pyvsc suite

Run: `make test MODULE=fir` (36 cases: 16 edge configs + 20 seeded random, one slow).
`UVM_SEED=<n>` reproduces a run; `UVM_ITEMS=<n>` scales it.

Reference: `models/fir.py` (bit-exact, every cycle, incl. flags and en/rst) plus
`golden.fir_reference` (scipy, within 0.5 LSB on non-saturated samples, per reset segment).

Tests (one uvm_test each, all run in every case sim): random (mixed/full/small/ramp), corners,
saturate (model predicts which flags must fire), en (duty/burst/stall/gaps), reset (mid-stream,
1..4 cycles, en random), impulse (response == round_sat(h[k]*amp) on the time-ordered stream).

Configs: `fir_items.EDGE` (TAPS=1, LANES>TAPS, LANES=TAPS, M=0, M=8 and 16, COEFF_WIDTH<,> WIDTH,
WIDTH 4/5/12/24, COEFF_WIDTH=2) and `random_cfgs()` (seeded). Coefficients are generated on the
pytest side from a seeded rng: mavg, mixed, maxmag (alternating most-negative/max), most_neg,
sparse, asym, zero, single, small, full09.
