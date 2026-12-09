# mac pyuvm + pyvsc suite

Run: `make test MODULE=mac` (31 cases: 11 edge configs + 20 seeded random).
`UVM_SEED=<n>` reproduces a run; `UVM_ITEMS=<n>` scales it.

Port contract: purely combinational, no `clk`/`en`/`rst`. `data_in` (LANES + LENGTH - 1
samples) is the kit's data bus, `weights` (LENGTH x WEIGHT_WIDTH) an extra input bus, `data_out`
LANES sums of WIDTH + WEIGHT_WIDTH + clog2(LENGTH) bits. `BlockCfg(clk=None, en=None, rst=None)`
makes the kit use a virtual 10 ns clock: items are driven on the virtual falling edge and
sampled after the next virtual rising edge. The weights come from `mac_seq.MacStim`
(installed as `TbCfg.extra_fn`).

Reference: `models/common.py` `MACModel.compute` (bit-exact, per item), cross-checked inside
`MacRef` against `numpy.correlate` on exact integers (an independent check of the lane / tap
mapping).

Tests (one uvm_test each, all run in every case sim): random (random / small / extreme
weights), corners (min, max, extreme and zero weights against full-scale data patterns: the
output width), taps (a single full-scale weight walks over the taps).

Configs: `mac_items.EDGE` (LANES 1..16, LENGTH 1..32, WIDTH 2..24, WEIGHT_WIDTH 2..24 incl. < and > WIDTH)
and `random_cfgs()` (seeded).
