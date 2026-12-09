# vq_ts pyuvm + pyvsc suite

Run: `make test MODULE=vq_ts` (33 cases: 13 edge configs + 20 seeded random).
`UVM_SEED=<n>` reproduces a run; `UVM_ITEMS=<n>` scales the
churn test.

Port contract: `vec_in` is the query; outputs `index_out` (leaf index), `index_valid_out`, `cb_addr_out` (flat tree node address). `cb_data_in` (LANES centroids) is the ROM data over the flat level-major tree. The codebook is an asynchronous ROM driven by the testbench:
`kit.agents.rom_responder.RomResponder` answers the address output with the rows at that
address at every falling edge, so the data is stable for the whole cycle. The codebook is
generated inside the sim from `UVM_SEED` and the test's codebook kind (random, dup, extreme,
clustered, ramp); the pytest side only chooses the parameters.

Reference: `models/vq.py` `VQTreeModel.step` (bit-exact every cycle); the tree is `VQTreeModel.build_tree(leaves, BRANCH)` on the generated leaves. The independent check per completed scan is the structural `VQTreeModel.greedy_descent` (it shares the SSD arithmetic with the model, but not the FSM); `numpy` nearest-neighbour is not valid here because a greedy descent need not reach the nearest leaf, so a leaf copy is only required to follow the descent.

Tests (the generic ones live in `kit/vq_tests.py`, all run in every case sim): random (named and
random queries), exact (a copy of rows in every lane position of the first and last batch and
the middle), tie (duplicated rows: the lowest index wins), extreme (full-scale rows and queries,
SSD accumulator), clustered (near ties), en (freeze / duty / burst / stall inside a scan; no row
skipped or repeated), reset (restart after 25 / 50 / 90 % of a scan, then a full scan), churn
(the query changes every cycle with random en and resets; only the cycle-exact model judges it),
and the vq_ts-only separated (evenly spaced leaves: the descent is a binary search and must reach
the numpy nearest leaf; skipped when the leaf spacing is below 8 LSB).

Configs: `vq_ts_items.EDGE` (BRANCH 2..16, LEVELS 1..6, LANES 1..8 incl. = BRANCH, VEC_DIM 1..8, WIDTH 4..24, M 0..5) and `random_cfgs()` (seeded). CB_SIZE is always BRANCH**LEVELS.
