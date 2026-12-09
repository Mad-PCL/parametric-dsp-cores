# dspgen

Parametric DSP cores in Verilog-2005. A generator writes the Verilog for one parameter
set as a single file. The file works with any synthesis or simulation tool.

Each core has a size parameter, a pipelining parameter `M` and a parallelism parameter
`LANES`. All cores also have a data width `WIDTH`.

| Core | Size | Pipelining (`M`) | Parallelism (`LANES`) |
|---|---|---|---|
| `fir` FIR filter | `TAPS` | output registers | samples per cycle |
| `iir` IIR filter | `N` (filter order) | output registers, with look-ahead | samples per cycle |
| `fft` FFT | `N` (points) | registers after each stage | samples per cycle |
| `lms` LMS adaptive filter | `TAPS` | adaptation delay in cycles | samples per cycle |
| `viterbi` Viterbi decoder | `CODE_K` (constraint length) | registers in the look-ahead tree | symbols per cycle |
| `vq_ts` tree vector quantizer | `VEC_DIM`, `CB_SIZE`, `BRANCH` | registers after each distance calculation | codewords per cycle |

[docs/cores.md](docs/cores.md) gives all parameters, legal values, ports, latency and
limitations of each core.

## Generating Verilog

Requires Python 3.10 or newer.

```bash
python3 scripts/generate.py --list                       # cores, parameters, defaults
python3 scripts/generate.py fir TAPS=32 LANES=4 M=2 -o fir.v
python3 scripts/generate.py fir TAPS=32 --coeffs h.txt   # custom coefficients
python3 scripts/generate.py fft N=64 LANES=4 M=1
```

The output is one Verilog file that contains the core and all its submodules. The file
header describes the ports and the timing. A parameter that is not given gets the
default that `--list` shows. If a parameter value is illegal, the generator gives the
rule and writes no file.

`--coeffs FILE` sets the coefficients. For `fir`, the file contains the taps, as real
values in [-1, 1). For `iir`, the file contains two lines, `b` and `a`, in the scipy
format. Without `--coeffs`, FIR and IIR use placeholder coefficients.

### Benchmark sweeps

```bash
python3 scripts/generate.py fft --sweep -o verilog/fft
```

Each core has three sweeps at `WIDTH=8`. Each sweep changes one parameter (size, `M` or
`LANES`) and keeps the other two constant. `--sweep` writes one file for each sweep point.
It also writes `index.csv`, which gives the parameters and the sweep of each file.

## Tests

Requires [uv](https://docs.astral.sh/uv/), Icarus Verilog 12 and Verilator 5. Yosys is
optional.

```bash
make sync          # Python environment
make test          # all tests except the slow ones
make test-slow     # the slow tests
make lint
```

### What the tests check

Each core has three models: the RTL, a bit-exact Python model and a floating-point
reference model, for example `scipy.signal.lfilter` or `numpy.fft`. The tests simulate
the RTL with random inputs and compare it with the bit-exact model on each clock cycle.
Then they compare the bit-exact model with the reference model, within the rounding
error. They also check that illegal parameter values cause an error.

Details per test: [dv/README.md](dv/README.md).

## License

Apache License 2.0, see [LICENSE](LICENSE).
