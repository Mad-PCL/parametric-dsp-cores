"""Bit-exact model of the streaming radix-2 MDF FFT, rtl/fft/fft.v.

Datapath mirrored, cycle for cycle
----------------------------------
`fft.v` is `MDF_STAGES = log2(N/LANES)` serial SDF stages (`fft_sdf_stage.v`:
`pipeline` feedback buffer + `fft_butterfly` + `q_complex_mul`, plus `M`
output pipeline registers) followed by `MERGE_STAGES = log2(LANES)` purely
combinational parallel merge butterflies. A free-running counter drives every
stage's `ctrl`. `step()` reproduces that exactly (integer for integer), which
is what the cocotb suite compares the DUT against bit for bit.

Scaling and ordering
--------------------
Every one of the `log2(N)` butterfly stages arithmetic-shifts its sum/diff
right by one (`fft_butterfly.v` takes `[WIDTH:1]` of the WIDTH+1-bit sum), so
the block computes the **1/N-scaled** DFT:

    y[k] == (1/N) * sum_n x[n] * exp(-j*2*pi*k*n/N)

i.e. `numpy.fft.fft(x) / N`, in Q1.(WIDTH-1). This is a decimation-in-frequency
(DIF) MDF: the input frame is consumed in natural order and the transform
leaves in **bit-reversed** order. `process()` is the convenience wrapper that
feeds a whole frame, absorbs the streaming latency, and un-bit-reverses, so it
returns the spectrum in natural order.

Streaming latency (verified against this model for N<=32, LANES<=8, M<=3):

    latency_cycles = N/LANES - 1 + MDF_STAGES*M

counted from the cycle carrying x[0] to the cycle carrying the first output
sample. The frame must be presented starting on the cycle where the internal
counter is 0, which is one cycle after reset is released.
"""

import math

from models.common import signed


# Fixed-point primitives, matching fft_butterfly.v / q_complex_mul.v
def _bf(x0_re, x0_im, x1_re, x1_im, W):
    """fft_butterfly.v: add/sub in WIDTH+1 bits, then take [WIDTH:1] (>>1)."""
    return (signed((x0_re + x1_re) >> 1, W), signed((x0_im + x1_im) >> 1, W),
            signed((x0_re - x1_re) >> 1, W), signed((x0_im - x1_im) >> 1, W))


def _cmul(a_re, a_im, b_re, b_im, W):
    """q_complex_mul.v with X = WIDTH-1: full product, floor by X bits, saturate to W bits."""
    X = W - 1
    lo, hi = -(1 << X), (1 << X) - 1
    return (max(lo, min(hi, (a_re * b_re - a_im * b_im) >> X)),
            max(lo, min(hi, (a_re * b_im + a_im * b_re) >> X)))


def bit_reverse(index: int, bits: int) -> int:
    """Reverse the low `bits` bits of `index` (an involution)."""
    out = 0
    for _ in range(bits):
        out = (out << 1) | (index & 1)
        index >>= 1
    return out


def ideal_twiddles(N: int, WIDTH: int) -> tuple[list[int], list[int]]:
    """The W_N^k = exp(-j*2*pi*k/N) table (k = 0..N/2-1) quantized to
    Q1.(WIDTH-1); the `dv/uvm` fft suite and `scripts/sweeps.py` pack this
    table into the RTL's TWIDDLES parameter, so a model built with these
    matches a DUT elaborated the default way."""
    lo, hi = -(1 << (WIDTH - 1)), (1 << (WIDTH - 1)) - 1
    scale = 1 << (WIDTH - 1)

    def q(x):
        return max(lo, min(hi, int(round(x * scale))))

    re, im = [], []
    for k in range(N // 2):
        angle = -2.0 * math.pi * k / N
        re.append(q(math.cos(angle)))
        im.append(q(math.sin(angle)))
    return re, im


class _SDFStage:
    """Mirrors one fft_sdf_stage instance (single lane)."""

    def __init__(self, depth, m, W):
        self.D, self.M, self.W = depth, m, W
        self.buf_re = [0] * depth  # buf[0]=newest, buf[D-1]=oldest (=output)
        self.buf_im = [0] * depth
        self.pipe_re = [0] * m
        self.pipe_im = [0] * m
        self._upd = None

    def comb(self, in_re, in_im, ctrl, tw_re, tw_im):
        buffered_re, buffered_im = self.buf_re[self.D - 1], self.buf_im[self.D - 1]
        sum_re, sum_im, diff_re, diff_im = _bf(buffered_re, buffered_im, in_re, in_im, self.W)
        mux2_re, mux2_im = (sum_re, sum_im) if ctrl else (buffered_re, buffered_im)
        mux1_re, mux1_im = (diff_re, diff_im) if ctrl else (in_re, in_im)
        if ctrl:
            spre_re, spre_im = mux2_re, mux2_im
        else:
            spre_re, spre_im = _cmul(mux2_re, mux2_im, tw_re, tw_im, self.W)
        out_re, out_im = (spre_re, spre_im) if self.M == 0 else (self.pipe_re[self.M - 1], self.pipe_im[self.M - 1])
        self._upd = (mux1_re, mux1_im, spre_re, spre_im)
        return out_re, out_im

    def commit(self, reset):
        if reset:
            self.buf_re = [0] * self.D
            self.buf_im = [0] * self.D
            self.pipe_re = [0] * self.M
            self.pipe_im = [0] * self.M
            return
        mux1_re, mux1_im, spre_re, spre_im = self._upd
        self.buf_re = [mux1_re] + self.buf_re[:self.D - 1]
        self.buf_im = [mux1_im] + self.buf_im[:self.D - 1]
        if self.M > 0:
            self.pipe_re = [spre_re] + self.pipe_re[:self.M - 1]
            self.pipe_im = [spre_im] + self.pipe_im[:self.M - 1]


class FFTModel:
    """Bit-exact model of `fft` (rtl/fft/fft.v).

    Construct with the RTL elaboration parameters::

        FFTModel(N, LANES, M, WIDTH, twiddle_re, twiddle_im)

    where `twiddle_re`/`twiddle_im` are the N/2-entry Q1.(WIDTH-1) W_N^k table
    unpacked from the TWIDDLES parameter (`ideal_twiddles()` builds the default
    one). Drive it either way:

    - `step(cycle_in)` - cycle-accurate; one call is one clock edge, taking
      LANES complex `(re, im)` samples and returning LANES outputs. Pass `None`
      for a reset cycle.
    - `process(frame)` - whole-frame; N complex samples in, the N-point
      spectrum out in natural order, `numpy.fft.fft(frame)/N` up to fixed-point
      rounding. Resets the model first.
    """

    def __init__(self, N, LANES, M, W, tw_re, tw_im):
        self.N, self.LANES, self.M, self.W = N, LANES, M, W
        self.tw_re, self.tw_im = tw_re, tw_im
        self.HALF_N = N // 2
        self.TOTAL_STAGES = int(math.log2(N))
        self.MDF = int(math.log2(N // LANES))       # MDF_STAGES
        self.MERGE = int(math.log2(LANES))          # MERGE_STAGES
        self.CB = max(self.MDF, 1)                  # COUNTER_BITS
        self.CYCLES_PER_FRAME = N // LANES
        self.counter = (1 << self.CB) - 1
        # Per-stage twiddle ROMs, sliced exactly like fft.v's g_mdf_rom/g_par_rom.
        self.mdf_rom = [[tw_re[(k << s) % self.HALF_N] for k in range(N >> (s + 1))] for s in range(self.MDF)]
        self.mdf_rom_i = [[tw_im[(k << s) % self.HALF_N] for k in range(N >> (s + 1))] for s in range(self.MDF)]
        self.par_rom = [[tw_re[(i << (self.MDF + s)) % self.HALF_N] for i in range(LANES)] for s in range(self.MERGE)]
        self.par_rom_i = [[tw_im[(i << (self.MDF + s)) % self.HALF_N] for i in range(LANES)] for s in range(self.MERGE)]
        # SDF stage objects: [stage][lane]
        self.stages = [[_SDFStage((N >> (s + 1)) // LANES, M, W) for _ in range(LANES)] for s in range(self.MDF)]

    @property
    def latency_cycles(self):
        """Cycles from the frame's first input cycle to its first output cycle."""
        return self.CYCLES_PER_FRAME - 1 + self.MDF * self.M

    def reset(self):
        """One reset cycle (rst=1): clears every buffer/pipeline register and
        reloads the counter with all-ones, like fft.v's synchronous reset."""
        for row in self.stages:
            for st in row:
                st.comb(0, 0, 0, 0, 0)
                st.commit(True)
        self.counter = (1 << self.CB) - 1
        return [(0, 0)] * self.LANES

    def step(self, cycle_in):
        """One clock cycle. `cycle_in` is a list of LANES `(re, im)` Q1.(W-1)
        tuples, or None for a reset cycle. Returns this cycle's LANES outputs.

        fft.v is Mealy-style (data_out depends combinationally on data_in and
        the pre-edge register state), so the returned value is what data_out
        shows *before* the edge this call commits."""
        if cycle_in is None:
            return self.reset()

        LANES, W = self.LANES, self.W
        counter = self.counter

        # stage 0 = inputs
        cur_re = [c[0] for c in cycle_in]
        cur_im = [c[1] for c in cycle_in]

        # serial MDF stages
        for s in range(self.MDF):
            stage_delay = (self.N >> (s + 1)) // LANES
            rom_size = self.N >> (s + 1)
            # fft.v: adj_counter = counter - s*M (truncated to COUNTER_BITS),
            #        ctrl = adj_counter[COUNTER_BITS-s-1]
            adj = (counter - s * self.M) & ((1 << self.CB) - 1)
            ctrl = (adj >> (self.CB - s - 1)) & 1
            if stage_delay == 1:
                # g_single_twiddle: twiddle_idx = l % STAGE_ROM_SIZE
                idxs = [l % rom_size for l in range(LANES)]
            else:
                # g_multi_twiddle: counter_bits = adj_counter[$clog2(STAGE_DELAY)-1:0],
                # twiddle_idx = (l + LANES*counter_bits) % STAGE_ROM_SIZE.
                # STAGE_DELAY is always a power of two here, so
                # $clog2(STAGE_DELAY) == (STAGE_DELAY-1).bit_length().
                nbits = (stage_delay - 1).bit_length()
                cbits = adj & ((1 << nbits) - 1)
                idxs = [(l + LANES * cbits) % rom_size for l in range(LANES)]
            nxt_re, nxt_im = [0] * LANES, [0] * LANES
            for l in range(LANES):
                idx = idxs[l]
                nxt_re[l], nxt_im[l] = self.stages[s][l].comb(
                    cur_re[l], cur_im[l], ctrl, self.mdf_rom[s][idx], self.mdf_rom_i[s][idx])
            cur_re, cur_im = nxt_re, nxt_im

        # parallel merge stages (combinational)
        for s in range(self.MERGE):
            bf_dist = LANES >> (s + 1)
            out_re, out_im = list(cur_re), list(cur_im)
            for k in range(LANES // 2):
                idx0 = (k // bf_dist) * 2 * bf_dist + (k % bf_dist)
                idx1 = idx0 + bf_dist
                sr, si, dr, di = _bf(cur_re[idx0], cur_im[idx0], cur_re[idx1], cur_im[idx1], W)
                tr, ti = _cmul(dr, di, self.par_rom[s][idx1], self.par_rom_i[s][idx1], W)
                out_re[idx0], out_im[idx0] = sr, si
                out_re[idx1], out_im[idx1] = tr, ti
            cur_re, cur_im = out_re, out_im

        # commit registered state
        for row in self.stages:
            for st in row:
                st.commit(False)
        self.counter = (counter + 1) & ((1 << self.CB) - 1)

        return list(zip(cur_re, cur_im))

    def process(self, frame):
        """Transform one N-point frame.

        `frame`: N complex samples as `(re, im)` Q1.(WIDTH-1) integer tuples
        (a list of N ints is also accepted and treated as purely real).
        Returns N `(re, im)` tuples: the 1/N-scaled spectrum in **natural**
        (non-bit-reversed) order, so `out[k]` approximates
        `numpy.fft.fft(x)[k] / N`.

        Resets the model, releases reset, then streams the frame LANES samples
        per cycle in natural order, pads with zeros through the pipeline, and
        picks the N output samples starting `latency_cycles` after the frame's
        first cycle. Because the design is DIF the output leaves the pipeline
        bit-reversed; the final gather undoes that.
        """
        N, LANES = self.N, self.LANES
        if len(frame) != N:
            raise ValueError(f"frame must hold exactly N={N} samples, got {len(frame)}")
        samples = [s if isinstance(s, tuple) else (s, 0) for s in frame]

        self.reset()
        # The frame must start on the cycle where the counter reads 0; reset
        # loads it with all-ones, so one idle cycle first lines the phase up.
        self.step([(0, 0)] * LANES)

        stream = [[samples[c * LANES + l] for l in range(LANES)]
                  for c in range(self.CYCLES_PER_FRAME)]
        # Flush: latency_cycles of zeros are enough to push the whole frame out.
        stream += [[(0, 0)] * LANES for _ in range(self.latency_cycles + 1)]

        out = []
        for cyc in stream:
            out.extend(self.step(cyc))

        first = self.latency_cycles * LANES
        bit_reversed = out[first:first + N]
        bits = self.TOTAL_STAGES
        return [bit_reversed[bit_reverse(k, bits)] for k in range(N)]
