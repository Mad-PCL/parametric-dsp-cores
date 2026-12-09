# LMS pyuvm + pyvsc suite

Run: `make test MODULE=lms` (35 cases: 15 edge configs + 20 seeded random, one slow).
`UVM_SEED=<n>` reproduces a run; `UVM_ITEMS=<n>` scales it.

Port contract: besides `data_in` the DUT has two more inputs, `desired_in` (LANES x WIDTH) and
the runtime step size `mu` (one WIDTH value), declared as `BlockCfg(extra_ins=...)`; they are
driven by `lms_seq.LmsStim` (installed as `TbCfg.extra_fn`), which every kit sequence calls for
each data item. Outputs: `data_out` plus four flag buses (data and error saturation).

Reference: `models/lms.py` (`LMSModel.step`, bit-exact every cycle, incl. the five output buses
and en/rst; `LmsRef` passes `mu` and `desired_in` from the observation). There is no scipy
golden for the adaptive filter; the independent checks are `LmsErrLog` (the error rebuilt from
the output pins), the zero-mu check (weights stay zero, so `data_out` is exactly 0) and the
convergence check on a hidden FIR system (only where stability is guaranteed: WIDTH >= 12,
TAPS <= 8, M <= 3; the others are judged by the scoreboard alone). The internal `weights`
wire is not a port and is not compared.

Tests (one uvm_test each, all run in every case sim): random (desired random / hidden system /
follow / invert x mu small / mid / big / mixed / random), corners (full-scale patterns with
mu max, min, 0), saturate (train to a full-scale target, flip it: output and error flags),
en (duty/burst/stall/gaps), reset (mid-stream), adapt (mu = 0 never moves the weights; system
identification converges), lane (zero weights give no output; impulse in lane 0 and LANES-1).

Configs: `lms_items.EDGE` (TAPS 1..16, LANES 1..16 incl. < = > TAPS, M 0..8, WIDTH 4..24;
LANES = 16 is slow) and `random_cfgs()` (seeded).
