# dv/uvm: simulation tests of the cores

These tests simulate each core in iverilog through cocotb. They use pyuvm for the test
structure and pyvsc for random inputs. On each clock cycle, the RTL output is compared
with the bit-exact model in `dv/models/`. Where a reference model exists in
`dv/golden.py` (numpy or scipy), the output is also compared with it.

- `kit/` contains the shared parts: the block agent (driver and monitor), the
  scoreboard, the sequences and the runner (`kit/runner.py`).
- Each core and each shared submodule has one directory: `fir`, `iir`, `fft`, `lms`,
  `viterbi`, `vq_ts`, `pipeline`, `mac` and `delay_line`. The README in each directory
  gives its configurations and tests.
- Each UVM component (driver, monitor, scoreboard, env, base test, reference) has its
  own file. Small types, sequences and tests are grouped per agent or core
  (`<agent>_types.py`, `kit/seq_lib.py`, `<core>_seq.py`, `<core>_tests.py`).

Commands:

    make test MODULE=<core>        # one suite, without the slow tests
    make test                      # all suites, the model tests and the generator tests
    make test-slow                 # the slow tests

Environment variables:

- `UVM_SEED=<n>` repeats a run. A failing test prints its seed.
- `UVM_ITEMS=<n>` sets the amount of random input.
- `UVM_SUBSET=ci` runs only the edge configurations of each core.
- `DSPGEN_RTL_DIR` selects a different RTL directory.

Note for new tests: pyuvm's `run_test` clears the ConfigDB unless it is called with
`keep_set={ConfigDB}`.
