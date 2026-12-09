"""Bit-exact Python models of the synthesizable RTL in `rtl/`.

Each DSP block gets one class here, named `<Block>Model`, that reproduces its
Verilog counterpart **exactly** (integer-for-integer). These are the oracles
the pyuvm suites in `dv/uvm/` compare the DUT against.

The model contract
------------------
Construct with the same parameters the RTL is elaborated with (`WIDTH`,
`LANES`, `M`, the block's size knob, plus any coefficient/twiddle table), then
drive it one of two ways:

- `step(...)`  - cycle-accurate: one call == one clock edge, for blocks whose
  streaming/pipelined behaviour matters (`FFTModel`, `LMSModel`, and the leaf
  models in `models.common`). Accepts the reset/enable state for that cycle.
- `process(...)` - whole-sequence: takes an input list, returns the output
  list, latency already accounted for. Convenient where the block is a plain
  sample-in/sample-out filter.

A block may offer both. All arithmetic goes through `models.common`'s
`q_round`/`q_sat`/`signed`/`trunc`, which mirror `rtl/q/*.v` - that keeps the
rounding and saturation convention in exactly one place, so a change to the
RTL's quantization is a one-line change here.

Fixed-point convention: Q1.(WIDTH-1) signed integers, i.e. values in
[-1, 1 - 2^-(WIDTH-1)]. `dv/common.py` holds the float<->fixed and bus
packing/unpacking helpers (`float_to_fixedpoint`, `pack_bits`, ...).

Reference cross-checks
----------------------
Where a floating-point golden model exists, each model is also checked against
it (`numpy.fft` for FFT, `numpy.convolve` for FIR, `scipy.signal.lfilter` for
IIR, ...) to catch the case where model and RTL agree because both are wrong.
That comparison is approximate by nature - it holds to a quantization-noise
tolerance, not bit-exactly.
"""

from .common import *
