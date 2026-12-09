# FFT pyuvm + pyvsc suite

Run: `make test MODULE=fft` (36 cases: 16 edge configs + 20 seeded random, one slow).
`UVM_SEED=<n>` reproduces a run; `UVM_ITEMS=<n>` scales it.

Port contract: no `en`; `data_in` / `data_out` are LANES complex samples, mapped to the kit as
2*LANES elements of WIDTH bits (re at even, im at odd index = the packed layout). The outputs
are Mealy (combinational in `data_in`), so the monitor samples just before the rising edge
(`BlockCfg(sample="pre")`); outputs under reset are "don't care" (the reference returns None).

Reference: `models/fft.py` (`FFTModel.step`, bit-exact every cycle; `FftRef` only converts the
lane layout) plus `golden.fft_reference` (numpy, 1/N-scaled DFT) per completed frame:
`FrameTracker` knows that the first live cycle after a reset is the idle cycle (counter at -1),
that frame f then takes N/LANES cycles and that its bit-reversed outputs start
N/LANES - 1 + log2(N/LANES)*M cycles after its first input cycle. Frames are compared for
ideal-twiddle configs when the idle cycle was zero and every sample lies within the
full-scale circle (|x| <= FS + 1, so full-scale tones count); tolerance is
`golden.fft_error_bound(N)` + 1 LSB (N=2 measures 2.12 against its analytic 2.0). Inside the
circle a twiddle rotation exceeds full scale by at most ~1 LSB and the multiplier saturates it;
samples beyond the circle clip by design and only the model judges them.

Tests (one uvm_test each, all run in every case sim): random (frames, ramp, unaligned random),
impulse (at 0, 1, N/2, N-1), tone (DC, Nyquist, bins 1, 3, N-1, zero frame), back_to_back
(frames without gaps), full_scale (saturating twiddle products; corners clip), reset (random resets, then
aligned frames must be exact again).

Configs: `fft_items.EDGE` (N 2..128, LANES = 1 / < N / = N, M 0..5, WIDTH 4/5/8/10/12/16/24,
ideal, perturbed and random twiddles; N=128 is slow) and `random_cfgs()` (seeded). Twiddle
tables are generated on the pytest side.
