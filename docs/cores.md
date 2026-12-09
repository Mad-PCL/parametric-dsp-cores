# The cores

This file describes the six cores: FIR, IIR, FFT, LMS, Viterbi decoder and tree-structured
vector quantizer. For each core it gives the parameters, the ports, the behaviour and the
latency. The "Default" column gives the value that `scripts/generate.py` uses when a
parameter is not given.

## Size, pipelining and parallelism

Each core has three main parameters. All cores also have a data width `WIDTH`.

- **Size** sets the size of the function, for example the number of taps or points.
- **Pipelining, `M`**, adds registers. More registers give a higher clock rate and more
  latency. The position of the registers is different for each core.
- **Parallelism, `LANES`**, sets the number of samples per clock cycle. Throughput and
  area both increase with `LANES`.

| Core | Size | `M` adds | `LANES` |
|---|---|---|---|
| `fir` | `TAPS` | output registers | samples per cycle |
| `iir` | `N` (filter order) | output registers, with look-ahead | samples per cycle |
| `fft` | `N` (points) | registers after each stage | complex samples per cycle |
| `lms` | `TAPS` | adaptation delay in cycles | samples per cycle |
| `viterbi` | `CODE_K` (constraint length) | registers in the look-ahead tree | symbols per cycle |
| `vq_ts` | `VEC_DIM`, `CB_SIZE`, `BRANCH` | registers after each distance calculation | codewords per cycle |

## Common conventions

- **Clock and reset.** All cores use one clock, `clk`. The reset `rst` is synchronous
  and active high.
- **Enable.** When `en` is 0, all registers hold their values. `fft` and `viterbi` have
  no `en` input.
- **Bus packing.** On a bus with `LANES` values, lane `l` is at bits `[l*W +: W]`.
  Lane 0 holds the oldest sample of the block.
- **Numbers.** Samples are signed two's complement. Coefficients are fractions in the
  format Q1.(COEFF_WIDTH-1): an integer `c` has the value `c / 2^(COEFF_WIDTH-1)`, in
  the range [-1, 1). Results are rounded half up and saturated to `WIDTH` bits. The
  outputs `ovf_pos_out` and `ovf_neg_out` show the saturation of each lane.
- **Coefficient tables.** Coefficients are compile-time parameters. Their default value
  in the RTL is all zeros. `generate.py` always sets them. If the RTL is used without
  the generator, the coefficients must be set. With zero coefficients the output is 0,
  and synthesis removes the core.
- **Illegal parameters.** An illegal parameter value causes an elaboration error. The
  RTL then instantiates a module that does not exist. The name of that module gives the
  rule, for example `ERROR_fft_N_must_be_a_power_of_two_and_ge_2`. This is tested with
  iverilog, verilator and yosys. `generate.py` checks the same rules
  (`scripts/params.py`) before it writes a file.

## FIR filter (`fir`)

**Size** `TAPS` | **Pipelining** `M` output registers | **Parallelism** `LANES` samples per cycle

The filter calculates `y[n] = sum_k h[k] * x[n-k]`. It is a direct-form filter with
one multiply-accumulate per lane.

| Parameter | Meaning | Legal | Default |
|---|---|---|---|
| `TAPS` | number of taps | >= 1 | 16 |
| `WIDTH` | sample width | >= 2 | 8 |
| `COEFF_WIDTH` | coefficient width | >= 2 | `WIDTH` |
| `LANES` | samples per cycle | >= 1 | 1 |
| `M` | output registers | >= 0 | 0 |
| `COEFFS` | taps, `h[k]` at `[k*COEFF_WIDTH +: COEFF_WIDTH]` | | from `--coeffs`, else placeholders |

Ports: `clk`, `rst`, `en`, `data_in` and `data_out` (`LANES` x `WIDTH`), `ovf_pos_out`,
`ovf_neg_out`.

Latency: `M+1` cycles. The output has the same fraction bits as the input.

## IIR filter (`iir`)

**Size** `N` (filter order) | **Pipelining** `M` output registers, with look-ahead | **Parallelism** `LANES` samples per cycle

The filter is direct form I and calculates
`y[n] = sum_i b[i]*x[n-i] + sum_i a[i]*y[n-1-i]`. The feedback is added. For this
reason the scipy coefficients `(b, a)` give `a_rtl = -a[1:]`. `generate.py --coeffs`
takes the scipy format and does this conversion.

| Parameter | Meaning | Legal | Default |
|---|---|---|---|
| `N` (generator) | order of the built-in filter: N feed-forward and N feedback taps | >= 1 | 16 |
| `WIDTH` | sample width | >= 2 | 8 |
| `COEFF_WIDTH` | coefficient width | >= 2 | `WIDTH` |
| `LANES` | samples per cycle | >= 1 | 1 |
| `M` | output registers | >= 0 | 0 |
| `N_FF`, `N_FB`, `COEFFS_FF`, `COEFFS_FB` (RTL) | tap counts and taps after look-ahead | >= 1 | set by the generator |

`N` is not used with `--coeffs`.

Ports: the same as `fir`.

Latency: `M+1` cycles.

The output registers are after the feedback loop. The generator applies scattered
look-ahead with `P = max(M+1, LANES)`. The look-ahead keeps the same transfer function,
but the feedback uses only `y[n-P], y[n-2P], ...`. A synthesis tool can then move the
registers into the feedback loop (retiming), and no lane waits for the other lanes of
its block. The look-ahead increases the tap counts `N_FF` and `N_FB`. The generator
shows the new tap counts.

Limitations:

- Coefficients must be in [-1, 1). Thus a filter with a feedback tap of 1 or more, for
  example a biquad with a low cutoff, is not possible. The look-ahead makes the taps
  larger.
- The generator stops if a tap is out of range. It gives a warning if the rounded
  feedback is unstable.
- With a small `COEFF_WIDTH`, small taps round to zero.

## FFT (`fft`)

**Size** `N` (points) | **Pipelining** `M` registers per stage | **Parallelism** `LANES` complex samples per cycle

Streaming radix-2 FFT (multi-path delay feedback, decimation in frequency). The output
is `fft(x) / N` in bit-reversed order. Each of the `log2(N)` stages divides by 2.

| Parameter | Meaning | Legal | Default |
|---|---|---|---|
| `N` | points | power of two, >= 2 | 16 |
| `WIDTH` | width of the real part and of the imaginary part | >= 2 | 8 |
| `LANES` | complex samples per cycle | power of two, <= `N` | 1 |
| `M` | registers after each of the `log2(N/LANES)` serial stages | >= 0 | 0 |
| `TWIDDLES` | `W_N^k` table | | calculated by the generator |

Ports: `clk`, `rst`, `data_in` and `data_out` (`LANES` complex samples). The real part
of lane `l` is at `[l*2*WIDTH +: WIDTH]`, and the imaginary part is the next `WIDTH`
bits. There is no `en`, no valid signal and no frame-start signal.

- **Framing.** The first cycle with `rst` low is an idle cycle. The first samples of
  frame 0, `x[0..LANES-1]`, must come in the next cycle. A new frame starts every
  `N/LANES` cycles, with no gaps. A frame that starts one cycle too early or too late
  gives the FFT of a shifted frame.
- **Output.** The first result of a frame comes `N/LANES - 1 + log2(N/LANES)*M` cycles
  after its first input. In output cycle `c` (counted from 0), lane `l` holds bin
  `X[bitrev(c*LANES + l)]`, where `bitrev` reverses `log2(N)` bits.
- When `M = 0`, `data_out` is a combinational function of `data_in`.
- **Range.** If the complex magnitude of each input sample is at most full scale (for
  example a full-scale tone), the error is only the truncation error. Samples with real
  and imaginary parts both near full scale can exceed full scale after a rotation. The
  core then clips them, with an error of a few percent.

## LMS adaptive filter (`lms`)

**Size** `TAPS` | **Pipelining** `M` cycles of adaptation delay | **Parallelism** `LANES` samples per cycle

    data_out[n] = w[n] . u[n]                  (the estimate of desired_in)
    e[n]        = desired[n] - data_out[n]     (saturated)
    w[n]        = w[n - max(M,1)] + mu * sum_lanes e[n-M] * u[n-M]

`u[n]` contains the last `TAPS` inputs. The weights reset to 0.

| Parameter | Meaning | Legal | Default |
|---|---|---|---|
| `TAPS` | filter length | >= 1 | 16 |
| `WIDTH` | width of samples, weights and `mu` | >= 2 | 8 |
| `LANES` | samples per cycle; the weights update once per cycle from all lanes (block LMS) | >= 1 | 1 |
| `M` | adaptation delay | >= 0 | 0 |

With `M = 0` the core is standard LMS. With `M = 1` it is delayed LMS. With `M >= 2`
it is relaxed look-ahead LMS (Shanbhag and Parhi, IEEE Trans. Circuits Syst. II, 1993).
This form has `M` interleaved weight vectors. Each vector updates every `M` cycles, so
adaptation is approximately `M` times slower for the same `mu`.

Ports: `clk`, `rst`, `en`, `data_in`, `desired_in` and `data_out` (`LANES` x `WIDTH`);
`mu`, the step size, set at run time, format Q1.(WIDTH-1); `ovf_pos_out` and
`ovf_neg_out` (output saturation); `error_ovf_pos_out` and `error_ovf_neg_out` (error
saturation).

Latency: 1 cycle, for all values of `M`.

Limitation: an update smaller than half a weight LSB rounds to 0. With a small `mu`,
adaptation can stop. A larger `WIDTH` prevents this.

## Viterbi decoder (`viterbi`, top module `viterbi_decoder`)

**Size** `CODE_K` (constraint length) | **Pipelining** `M` registers in the look-ahead tree | **Parallelism** `LANES` symbols per cycle

Hard-decision decoder for a convolutional code of rate `1/CODE_n`. A look-ahead decodes
`LANES` symbols per cycle. The survivor memory uses register exchange.

| Parameter | Meaning | Legal | Default |
|---|---|---|---|
| `CODE_K` | constraint length | >= 2 | 3 |
| `CODE_n` | coded bits per symbol | >= 1 | 2 |
| `TB_LEN` | survivor depth in symbols | >= 1 | `5*CODE_K` |
| `LANES` | symbols per cycle | >= 1 | 1 |
| `M` | registers in the look-ahead tree, useful up to `ceil(log2 LANES)` | >= 0 | 0 |
| `POLY` | generator polynomials, generator `i` at `[i*CODE_K +: CODE_K]` | | standard rate-1/2 code for `CODE_K` 3 to 9, else `--poly` |

`CODE_k`, the number of information bits per symbol, must be 1. A `TB_LEN` less than
`5*CODE_K` is legal, but the generator gives a warning: decoding of noisy input is
less accurate.

Ports: `clk`, `rst`, `valid_in`, `data_in` (`LANES` symbols of `CODE_n` hard bits,
symbol `i` at `[i*CODE_n +: CODE_n]`), `data_out` (`LANES` decoded bits), `valid_out`
and `ready_out` (always 1). There is no `en`. `valid_in` marks the valid input cycles.

Latency: `M + ceil(TB_LEN/LANES) + 3` valid input cycles.

## Tree-structured vector quantizer (`vq_ts`)

**Size** `VEC_DIM`, `CB_SIZE`, `BRANCH` | **Pipelining** `M` registers after each distance calculation | **Parallelism** `LANES` codewords per cycle

The codewords are the leaves of a tree in which each node has `BRANCH` children. The
core searches the tree from the root down. At each level it compares the input vector
with the `BRANCH` children of the current node, and selects the nearest child (squared
Euclidean distance; on a tie, the lower index). Thus a search needs `BRANCH * LEVELS`
distance calculations instead of `CB_SIZE`. The result is not always the nearest
codeword.

| Parameter | Meaning | Legal | Default |
|---|---|---|---|
| `VEC_DIM` | elements per vector | >= 1 | 16 |
| `WIDTH` | element width | >= 2 | 8 |
| `CB_SIZE` | number of codewords (leaves) | a power of `BRANCH` | 64 |
| `BRANCH` | children per node | power of two, >= 2 | 8 |
| `LANES` | codewords compared per cycle | must divide `BRANCH` | 1 |
| `M` | registers after each distance calculation | >= 0 | 0 |
| `CB_LATENCY` | read latency of the codebook memory | >= 0 | 0 |

Ports: `clk`, `rst`, `en`, `vec_in` (`VEC_DIM` x `WIDTH`, element `d` at
`[d*WIDTH +: WIDTH]`), `index_out` (leaf index), `index_valid_out`, `cb_addr_out`,
`cb_data_in` (`LANES` centroids, lane `l` at `[l*VEC_DIM*WIDTH +: VEC_DIM*WIDTH]`) and
`cb_en_out`.

- **Codebook.** The codebook is in an external memory, ordered level by level. Level
  `l` has `BRANCH^(l+1)` centroids; level 0 holds the children of the root. The
  children of node `p` in level `l` are entries `p*BRANCH` to `p*BRANCH + BRANCH - 1`
  of level `l+1`. The leaf index is the position in the last level. The core reads
  `LANES` consecutive centroids, starting at address `cb_addr_out`. The data must come
  `CB_LATENCY` cycles after the address: 0 for an asynchronous ROM, 1 for a memory with
  a registered output, for example a BRAM. If `CB_LATENCY` is more than 0, `cb_en_out`
  (the same as `en`) must drive the enable of the memory.
- **One search per reset.** `vec_in` must not change during a search. `index_out` is
  valid while `index_valid_out` is high, until the next `rst`. There is no start input.
- **Latency.** `LEVELS * (BRANCH/LANES + M + CB_LATENCY)` cycles from reset, where
  `CB_SIZE = BRANCH^LEVELS`.
