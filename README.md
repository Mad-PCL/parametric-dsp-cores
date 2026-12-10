# DSP Core Generator

Parametric DSP cores implemented in Verilog-2005. A generator produces a single Verilog file for each parameter 
configuration, compatible with any synthesis or simulation tool.


Each core is defined by a size parameter, a pipelining parameter `M`, a parallelism 
parameter `LANES`, and a data-width parameter `WIDTH`.

The supported cores and their size parameters are:

| Core | Size parameters | Description | 
|---|---|---|
| `fir` | `TAPS` | FIR filter length |
| `iir` | `N` | IIR filter order |
| `fft` | `N` | FFT size (number of points) |
| `lms` | `TAPS` | LMS adaptive filter length |
| `viterbi` | `CODE_K` | Convolutional code constraint length |
| `vq_ts` | `VEC_DIM`, `CB_SIZE`, `BRANCH` | Vector dimension, codebook size, and branching factor of the tree vector quantizer |

[docs/cores.md](docs/cores.md) documents all parameters, their legal values, the ports, latency, and limitations of each core.

## Generating Verilog

Requires Python 3.10 or newer.

```bash
python3 scripts/generate.py --list                       # List cores, parameters, and defaults
python3 scripts/generate.py fir TAPS=32 LANES=4 M=2 -o fir.v
python3 scripts/generate.py fir TAPS=32 --coeffs h.txt   # Use custom coefficients
python3 scripts/generate.py fft N=64 LANES=4 M=1
```

The output is a single Verilog file containing the core and all its submodules. 
The file header documents the ports and timing. Parameters not explicitly specified use the defaults 
shown by `--list`. If a parameter value is invalid, the generator reports the 
applicable constraint and does not generate a file

`--coeffs FILE` specifies the filter coefficients. For `fir`, the file contains the taps as real 
values in the range [-1, 1). For `iir`, the file contains two lines, `b` and `a`, following the SciPy format. 
If `--coeffs` is omitted, FIR and IIR cores use placeholder coefficients.

### Benchmark sweeps

```bash
python3 scripts/generate.py fft --sweep -o verilog/fft
```

Each core has three sweeps at `WIDTH=8`, varying one parameter at a time (size, `M`, or `LANES`) while keeping the other two fixed. 
The `--sweep` option generates one Verilog file for each sweep point, along with an `index.csv` file listing the parameters 
and identifying the sweep associated with each generated file.

## Tests

Testing requires [uv](https://docs.astral.sh/uv/), Icarus Verilog 12, and Verilator 5. Yosys is optional.

```bash
make sync          # Set up the Python environment
make test          # Run all tests except the slow ones
make test-slow     # Run the slow tests
make lint          # Run lint checks
```

### What the tests check

Each core has three models: the RTL, a bit-exact Python model, and a floating-point reference model 
(e.g., `scipy.signal.lfilter` or `numpy.fft`). The tests simulate the RTL with random inputs and compare
its outputs against the bit-exact model on every clock cycle. They then compare the bit-exact model against 
the floating-point reference, accounting for rounding error. Tests also verify that illegal parameter
values are rejected.

Per-test details are documented in [dv/README.md](dv/README.md).

## License

Apache License 2.0, see [LICENSE](LICENSE).
