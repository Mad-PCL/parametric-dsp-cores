# delay_line pyuvm + pyvsc suite

Run: `make test MODULE=delay_line` (31 cases: 11 edge configs + 20 seeded random).
`UVM_SEED=<n>` reproduces a run; `UVM_ITEMS=<n>` scales it.

Port contract: `data_in` is LANES samples, `data_out` is the DEPTH + LANES - 1 sample window
(newest sample at the lowest index), `en`, `rst`, `clk` as FIR.

Reference: `models/common.py` `DelayLineModel` (bit-exact every cycle). Second, independent
check: `DelayLineLog` rebuilds the window from the enabled input groups since the last reset
(newest group first, lane order inside a group, zero padded).

Tests (one uvm_test each, all run in every case sim): random (mixed / full / small / ramp),
corners, impulse (lane 0 and LANES-1, must walk through and fall off), en (duty / burst / stall /
gaps), reset (mid-stream, 1..4 cycles, en random).

Configs: `delay_line_items.EDGE` (DEPTH 1..64, LANES 1..16 incl. = DEPTH and > DEPTH, WIDTH 2..24) and
`random_cfgs()` (seeded).
