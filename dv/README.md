# Tests

`make test` runs all tests except the slow tests. `make test-slow` runs the slow tests.
If yosys is not installed, the tests that use it are skipped.

| Tests | What they check |
|---|---|
| `uvm/` | Each core is simulated in iverilog with random inputs and compared with its bit-exact Python model on each clock cycle. Where a reference model exists (numpy or scipy), the output is also compared with it. See [uvm/README.md](uvm/README.md). |
| `test_models.py` | The bit-exact models are compared with numpy and scipy. This finds an error that is in both a model and its RTL. |
| `test_rtl_params.py` | Illegal parameter values cause an elaboration error in iverilog and yosys. The sources are Verilog-2005 (checked with verilator). |
| `test_params.py` | The parameter rules in `scripts/params.py` are the same as the rules in the RTL. |
| `test_generate.py` | The generator gives each sweep point the correct parameters. Its output is Verilog-2005, and two generated files can be used in one design. Each generated file is formally equivalent to the original sources (checked with yosys). |
| `test_sweep_coeffs.py` | The IIR sweep coefficients give a stable filter, close to the intended filter, at each sweep point. |
| `test_vq_ts_cb_latency.py` | `vq_ts` works with a codebook memory that has a read latency of one or more cycles. |

`models/` contains the bit-exact models. `golden.py` contains the numpy and scipy
reference models.
