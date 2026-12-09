# Viterbi pyuvm + pyvsc suite

Run: `make test MODULE=viterbi` (39 cases: 19 edge configs + 20 seeded random, one slow).
`UVM_SEED=<n>` reproduces a run; `UVM_ITEMS` has no
effect (stream lengths follow `TB_LEN`).

Port contract: `valid_in` plays the role of `en` (`BlockCfg(en="valid_in")`), `data_in` is LANES
unsigned CODE_n-bit symbols (`din_signed=False`), outputs `data_out` (LANES x CODE_k bits),
`valid_out`, `ready_out` are all checked every cycle.

Reference: `models/viterbi.py` is a tick-level model (ACS step, survivor tick), so `ViterbiRef`
adds the cycle behaviour the RTL has: a valid_in at edge t runs the ACS at edge t+M, the survivor
stage runs one edge later and registers `data_out`/`valid_out`; reset clears both stage
registers and the M-deep delay; `ready_out` is constant 1. Independent checks (no golden
module exists for the decoder): a textbook rate-1/n encoder written from the definition
(`viterbi_seq.textbook_encode`) so a swapped or reversed polynomial cannot round-trip, and
exact decoding of clean and single-error-per-window streams. Clean decoding is asserted exact
for every config (CODE_k > 1 encodes a degenerate code and is rejected at elaboration); the
single-error case additionally needs CODE_n >= 2 and TB_LEN >= 5*CODE_K - 3.
The first valid_out is also checked against `ViterbiModel.output_latency`.

Tests (one uvm_test each, all run in every case sim): clean (random bits, all-zero bits;
latency; continuous valid_out), errors (one random bit error per window, then BSC p =
0.03 / 0.1 / 0.2), gaps (duty / burst / stall valid patterns decode like the dense stream),
reset (reset after 1, TB/2 and a full window of ticks, en alternating off/on during the reset, then a clean stream is exact again),
garbage (uniform, all-ones, all-zeros, alternating symbols: ties and large metrics, judged by the
model only), long_noise (one BSC p = 0.2 stream of 8 * 2**PM_WIDTH / LANES ticks, so the path
metrics cross the re-base threshold several times; skipped for CODE_K > 5 or over 4096 ticks).

`test_viterbi_model.py` is a pure-python check of the oracle (no simulation): the rate-1/2 tables
are the standard codes with the known d_free, `ViterbiModel.encode` equals the textbook encoder,
the min-plus ACS equals the per-path enumeration (pm, prev state and bits, LANES <= 6) and the
model decodes within 4x the BER of an independent float MLSE over a BSC and AWGN (K 3..5, LANES
up to 16).

Configs: `viterbi_items.EDGE` (K 3..7, n 1..3, k 1, TB_LEN 1..40, M 0..4, LANES 1..16 incl.
odd) and `random_cfgs()` (seeded); K = 7 is slow. LANES is capped per K (the model's min-plus
merge is O(states^3)). Generator tables are standard sets (rate 1/2 K3..K7, rate 1/3 K3..K5).
