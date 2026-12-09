"""Bit-exact fixed-point LMS model, mirroring rtl/lms/lms.v,
rtl/lms/lms_wud_block.v and rtl/lms/fir_generic.v.

Derived by reading the RTL structurally (leaves included: rtl/common/{delay_line,
mac,pipeline}.v and rtl/q/{q_round,q_sat}.v). It therefore mirrors the RTL: it
checks cycle-exact behaviour (alignment, en/rst, widths), not that the structure
implements LMS. The update rule it encodes was checked separately against an
equation-level relaxed look-ahead LMS (docs/cores.md).

`rtl/lms/fir_generic.v` is the *variable-coefficient* FIR used only as the
`lms` datapath; it is a different module from `rtl/fir/fir.v` (whose model is
`models.fir.FIRModel`). `round_sat`/`round_sat_ovf` below are its rounding and
saturation, the same convention as `FIRModel.quantize`.

Structure (rtl/lms/lms.v)
------------------------
    data_out = approx  <- fir_generic(TAPS, DELAY=0, LANES, WIDTH)
                            .data_in  = data_in                (raw, undelayed)
                            .coeff_in = weights_pipeline_out
    error    = q_sat(desired_reg - approx, WIDTH)              (desired_reg = 1 reg)
    weights  <- lms_wud_block(TAPS, DELAY=0, LANES, WIDTH)
                            .data_in    = data_in_pipeline_out (DELAY=M1=M)
                            .error_in   = error_pipeline_out   (DELAY=M1=M)
                            .weights_in = weights_pipeline_out (DELAY=M2=M-1)

Widths, straight off the RTL
----------------------------
  fir_generic:  MAC_RESULT_FULL_WIDTH    = 2*WIDTH + clog2(TAPS)
                MAC_RESULT_ROUNDED_WIDTH = WIDTH + 1 + clog2(TAPS)
                => q_round discards WIDTH-1 bits, then q_sat to WIDTH.
                   (== round_sat_ovf(acc, WIDTH, WIDTH); the intermediate
                   saturation to ROUNDED_WIDTH is a no-op relative to the
                   final one because ROUNDED_WIDTH >= WIDTH.)
  error:        ext_error is WIDTH+1 bits, q_sat to WIDTH. No rounding.
  wud block:    mac is *transposed* - mac #(.LANES(TAPS), .LENGTH(LANES)), so
                    w_update[k] = sum_lane window[k+lane] * error_in[lane]
                and w_update is 2*WIDTH+clog2(LANES) bits.
                w_update_scaled  = mu * w_update            3*WIDTH+clog2(LANES)
                q_round IN=3*WIDTH+clog2(LANES) OUT=WIDTH+2+clog2(LANES)
                    => discards 2*(WIDTH-1) bits, independent of LANES.
                sum  = trunc + weights_reg[k]               WIDTH+3+clog2(LANES)
                q_sat(sum) to WIDTH                          -> weights[k]
None of the `mac`/`sum` wire widths can actually wrap for signed WIDTH-bit
inputs (the clog2 headroom is exactly sized), so no truncation is modeled
there; every clip in the design is an explicit q_sat.

The feedback delay (the part that is easy to get wrong)
-------------------------------------------------------
The only feedback loop is `weights` -> weights_pipeline (DELAY=M2) ->
{fir_generic.coeff_reg, lms_wud_block.weights_reg} -> `weights`. Both consumer
registers are fed from the same wire with the same rst/en, so they always hold
the same value and are modeled as one M2+1 deep chain:

    weight vector used this cycle == `weights` computed FEEDBACK_DELAY cycles ago
    FEEDBACK_DELAY = max(M2, 0) + 1 = max(M, 1)

i.e. w[n] = w[n - max(M,1)] + round_sat(mu * e[n-M] * u[n-M]).

`max(M, 1)`, not `M`: with M=0 the RTL elaborates weights_pipeline with
DELAY = M2 = -1, and rtl/common/pipeline.v's `if (DELAY > 0)` guard turns any
DELAY <= 0 into a bare wire. So M=0 and M=1 produce *identical* hardware in the
feedback path (one register, the wud block's weights_reg), and the loop can
never be shorter than one cycle: the algorithmic feedback delay is max(M,1),
while data_in/error are delayed by exactly M1 = M.

Cycle model
-----------
`step()` follows the cocotb convention used across dv/uvm: apply the
stimulus, clock one edge, read the outputs - so one call == one edge, and the
returned values are what a testbench sees after that edge.

Call `step()` number `c` therefore straddles two Verilog "cycles" (a cycle
being the settled interval between two edges):

  - its arguments `data_in`/`desired_in`/`mu` are the stimulus applied
    *during* cycle c, i.e. what edge c's registers capture;
  - its return values `data_out`/`error`/`weights` are combinational wires as
    they settle *after* edge c, i.e. their during-cycle-(c+1) values.

Every register in the design obeys one rule, which is exactly what
`DelayLineModel.step`/`PipelineModel.step` implement: fed the during-cycle-c
value of its input wire, `step()` returns its during-cycle-(c+1) output, with
`rst`/`en` applied. Getting the model right is therefore only a matter of
handing each sub-block the *during-cycle-c* value of its input:

  - `data_in` is already a cycle-c value, so it feeds the FIR delay line and
    the data_in_pipeline directly.
  - `error` and `weights` are computed here as cycle-(c+1) values, so wherever
    they feed a register (the error/weights pipelines) the *previous* call's
    copy is used - `_error_prev` / `_weights_prev`.
  - `data_in_pipeline_out` and `weights_pipeline_out` feed registers (the wud
    delay line, and coeff_reg/weights_reg), which need their cycle-c value:
    that is the previous call's `step()` return, cached as `_dip_prev` /
    `_wp_prev`. When the pipeline degenerates to a bare wire (DELAY <= 0,
    see rtl/common/pipeline.v's `if (DELAY > 0)` guard) there is no register
    at all and the cycle-c value is simply the driver's cycle-c value:
    `data_in` and `_weights_prev` respectively.
  - `error_pipeline_out` is the one that feeds *combinational* logic (the wud
    mac, whose result `weights` is a cycle-(c+1) value), so there the
    pipeline's cycle-(c+1) output - the value `step()` returns - is used
    directly, and with M1 = 0 it is this very call's `error`.

Getting this wrong is invisible while `en` is tied high (an off-by-one in the
pipeline feed cancels against an off-by-one in the read) and only shows up
when `en` deasserts, which is why the model is stepped with random en/rst
gaps in the cocotb suite.
"""

from models.common import (DelayLineModel, MACModel, PipelineModel, q_round,
                           q_sat, saturate, signed)


def _clog2(n: int) -> int:
    """Verilog $clog2: ceil(log2(n)), with $clog2(0) == $clog2(1) == 0."""
    return 0 if n <= 1 else (n - 1).bit_length()


def round_sat_ovf(value: int, coeff_width: int, width: int) -> tuple[int, bool, bool]:
    """fir_generic's q_round -> q_sat quantization chain for one MAC
    accumulator: round-half-up while discarding the low `coeff_width - 1`
    bits, then saturate to a signed `width`-bit range. Returns (value,
    ovf_pos, ovf_neg). The intermediate ROUNDED_WIDTH saturation is a no-op
    relative to the final `width` one, so a single q_round call suffices (see
    the module docstring's widths section).
    """
    return q_round(value, coeff_width - 1, width)


def round_sat(value: int, coeff_width: int, width: int) -> int:
    """Value-only convenience wrapper around `round_sat_ovf`."""
    return round_sat_ovf(value, coeff_width, width)[0]


class LMSModel:
    """Bit-exact, cycle-accurate model of rtl/lms/lms.v.

    Constructed with the elaboration parameters of the DUT plus the step size:

        LMSModel(taps, width=16, lanes=1, m=0, mu=0)

    `mu` is really a runtime port, not a parameter; it is kept here as the
    default step size (the testbenches hold it constant) and can still be
    overridden per cycle via `step(..., mu=...)`.

    Lane packing matches the RTL: index `l` of a lane list is bus slice
    `[l*WIDTH +: WIDTH]`, and **lane 0 is the oldest** sample. lms.v reverses
    at its ports (g_in_reverse / g_out_reverse) because the internal datapath
    is newest-at-lane-0; `step` mirrors that reversal at its own boundary.

    Two drive styles (see dv/models/__init__.py):

      - `step(data_in, desired_in, mu=None, en=True, rst=False)` - one call ==
        one clock edge. `data_in`/`desired_in` are LANES-length lists of signed
        WIDTH-bit ints. Returns a dict with `data_out`, `error`,
        `ovf_pos_out`, `ovf_neg_out`, `error_ovf_pos_out`, `error_ovf_neg_out`
        (each LANES-length) and `weights` (TAPS-length, the `weights` wire -
        i.e. `dut.weights`), all as read after that edge.
      - `process(x, d, mu=None)` - whole-sequence: `x`/`d` are plain
        time-ordered sample lists (oldest first, no lane interleaving).
        Returns a dict with time-ordered `data_out`/`error` lists of the same
        length, the final `weights`, and the per-cycle `weights_history`.
    """

    def __init__(self, taps: int, width: int = 16, lanes: int = 1, m: int = 0,
                 mu: int = 0):
        # Mirrors lms.v's generate-time parameter guards.
        if taps < 1:
            raise ValueError("lms: TAPS must be >= 1")
        if width < 2:
            raise ValueError("lms: WIDTH must be >= 2")
        if lanes < 1:
            raise ValueError("lms: LANES must be >= 1")
        if m < 0:
            raise ValueError("lms: M must be >= 0")

        self.taps = taps
        self.width = width
        self.lanes = lanes
        self.m = m
        self.mu = signed(mu, width)

        # localparams, verbatim from lms.v
        self.m1 = m
        self.m2 = m - 1

        # wud block widths
        self.clog2_lanes = _clog2(lanes)
        self.w_update_width = 2 * width + self.clog2_lanes
        self.scaled_width = 3 * width + self.clog2_lanes
        self.scaled_trunc_width = width + 2 + self.clog2_lanes
        self.update_discard_bits = self.scaled_width - self.scaled_trunc_width

        self.reset()

    # State
    def reset(self) -> None:
        """Put the model in the post-reset state (all registers zero)."""
        taps, lanes, width = self.taps, self.lanes, self.width

        # fir_generic f_block (DELAY=0, data_valid_in=coeff_valid_in=1'b1).
        self._fir_dl = DelayLineModel(depth=taps, width=width, lanes=lanes)
        self._fir_mac = MACModel(lanes=lanes, length=taps, width=width)

        # lms_wud_block (DELAY=0, valid_in=1'b1). Transposed mac: LANES and
        # LENGTH swapped, TAPS outputs over a LANES-deep reduction.
        self._wud_dl = DelayLineModel(depth=taps, width=width, lanes=lanes)
        self._wud_mac = MACModel(lanes=taps, length=lanes, width=width)

        # Top-level pipelines (lms.v).
        self._data_in_pipeline = PipelineModel(delay=self.m1, width=lanes * width)
        self._error_pipeline = PipelineModel(delay=self.m1, width=lanes * width)
        self._weights_pipeline = PipelineModel(delay=self.m2, width=taps * width)

        # Plain registers, modeled as one-deep pipelines (same rst/en
        # semantics): lms.v's desired_reg, and the pair
        # {fir_generic.coeff_reg, lms_wud_block.weights_reg} - both fed from
        # weights_pipeline_out with the same rst/en, hence always equal.
        self._desired_reg = PipelineModel(delay=1, width=lanes * width)
        self._weights_reg = PipelineModel(delay=1, width=taps * width)

        # Cycle-c copies of values this model produces as cycle-(c+1) values
        # (see the module docstring).
        self._weights_prev = [0] * taps
        self._error_prev = [0] * lanes
        self._dip_prev = [0] * lanes
        self._wp_prev = [0] * taps
        self._wud_prev = None

    @property
    def feedback_delay(self) -> int:
        """Cycles between a `weights` vector being computed and being used,
        both by the FIR (as coefficients) and by the next weight update:
        max(M2, 0) + 1 == max(M, 1). See the module docstring for why M=0
        does not give a zero-cycle loop."""
        return max(self.m2, 0) + 1

    @property
    def latency(self) -> int:
        """Edges from applying `data_in` to `data_out` reflecting it: 1, the
        fir_generic delay_line register (its output pipeline has DELAY=0).
        Independent of M - M only reshapes the adaptation loop."""
        return 1

    # Combinational datapath
    def _approx(self, window: list[int], coeffs: list[int]):
        """fir_generic's mac -> q_round -> q_sat chain, per lane."""
        values, ovf_pos, ovf_neg = [], [], []
        for acc in self._fir_mac.compute(window, coeffs):
            # q_round discards MAC_RESULT_FULL - MAC_RESULT_ROUNDED == WIDTH-1
            # bits, then q_sat to WIDTH.
            val, op, on = round_sat_ovf(acc, self.width, self.width)
            values.append(val)
            ovf_pos.append(op)
            ovf_neg.append(on)
        return values, ovf_pos, ovf_neg

    def _update_weights(self, window: list[int], error_in: list[int],
                        weights_reg: list[int], mu: int) -> list[int]:
        """lms_wud_block's scale -> q_round -> add -> q_sat chain, per tap."""
        out = []
        for k, w_update in enumerate(self._wud_mac.compute(window, error_in)):
            scaled_trunc, _, _ = q_round(
                mu * w_update, self.update_discard_bits, self.scaled_trunc_width)
            out.append(saturate(scaled_trunc + weights_reg[k], self.width))
        return out

    # Cycle-accurate
    def step(self, data_in: list[int], desired_in: list[int], mu: int | None = None,
             en: bool = True, rst: bool = False) -> dict:
        """One clock edge. See the class docstring for the argument shapes and
        the module docstring for the pre-edge/post-edge reasoning."""
        if len(data_in) != self.lanes:
            raise ValueError(f"lms: expected {self.lanes} data_in lanes, got {len(data_in)}")
        if len(desired_in) != self.lanes:
            raise ValueError(f"lms: expected {self.lanes} desired_in lanes, got {len(desired_in)}")

        width, lanes, taps = self.width, self.lanes, self.taps
        mu = self.mu if mu is None else signed(mu, width)
        # mu feeds `weights` combinationally: redo the previous call's cycle-c
        # weights with this cycle's mu (identical while mu is held constant).
        if self._wud_prev is not None:
            self._weights_prev = self._update_weights(*self._wud_prev, mu)
        # Ports are oldest-at-lane-0; the datapath below is newest-at-lane-0.
        # Reverse here and again on the way out, matching lms.v's g_in_reverse
        # / g_out_reverse.
        data_in = [signed(v, width) for v in reversed(data_in)]
        desired_in = [signed(v, width) for v in reversed(desired_in)]

        # Cycle-c values of the wires that feed registers
        # data_in_pipeline_out -> the wud delay_line; weights_pipeline_out ->
        # coeff_reg/weights_reg. DELAY <= 0 means a bare wire, so the driver's
        # own cycle-c value is used.
        dip_c = data_in if self.m1 <= 0 else self._dip_prev
        wp_c = self._weights_prev if self.m2 <= 0 else self._wp_prev

        # Registers: cycle-c in, cycle-(c+1) out
        weights_reg = _unpack(
            self._weights_reg.step(_pack(wp_c, width), en=en, rst=rst), taps, width)
        desired_reg = _unpack(
            self._desired_reg.step(_pack(desired_in, width), en=en, rst=rst),
            lanes, width)
        fir_window = self._fir_dl.step(data_in, en=en, rst=rst)
        wud_window = self._wud_dl.step(dip_c, en=en, rst=rst)

        # Fir_generic: approx = data_out
        approx, ovf_pos_out, ovf_neg_out = self._approx(fir_window, weights_reg)

        # Error = q_sat(desired_reg - approx)
        error, error_ovf_pos_out, error_ovf_neg_out = [], [], []
        for lane in range(lanes):
            val, op, on = q_sat(desired_reg[lane] - approx[lane], width)
            error.append(val)
            error_ovf_pos_out.append(op)
            error_ovf_neg_out.append(on)

        # Lms_wud_block
        # error_pipeline_out feeds combinational logic, so the wud mac needs
        # its cycle-(c+1) value: the pipeline's own output this edge (fed with
        # the cycle-c error), or plain `error` when it is a bare wire.
        if self.m1 <= 0:
            error_in = error
        else:
            error_in = _unpack(
                self._error_pipeline.step(_pack(self._error_prev, width),
                                          en=en, rst=rst),
                lanes, width)
        weights = self._update_weights(wud_window, error_in, weights_reg, mu)
        self._wud_prev = (wud_window, error_in, weights_reg)

        # Advance the remaining pipelines / cycle-c caches
        self._dip_prev = _unpack(
            self._data_in_pipeline.step(_pack(data_in, width), en=en, rst=rst),
            lanes, width)
        if self.m2 > 0:
            self._wp_prev = _unpack(
                self._weights_pipeline.step(_pack(self._weights_prev, width),
                                            en=en, rst=rst),
                taps, width)
        self._error_prev = error
        self._weights_prev = weights

        # `weights` is tap-indexed, not lane-indexed, so it is not reversed.
        return {
            "data_out": approx[::-1],
            "error": error[::-1],
            "weights": weights,
            "ovf_pos_out": ovf_pos_out[::-1],
            "ovf_neg_out": ovf_neg_out[::-1],
            "error_ovf_pos_out": error_ovf_pos_out[::-1],
            "error_ovf_neg_out": error_ovf_neg_out[::-1],
        }

    # Whole-sequence
    def process(self, x: list[int], d: list[int], mu: int | None = None) -> dict:
        """Run time-ordered sample sequences through the model.

        `x` (input) and `d` (desired) are oldest-first lists of signed
        WIDTH-bit ints; they are grouped LANES-at-a-time with the oldest
        sample of each group at lane 0 (the RTL's packing) and fed one group
        per cycle. The model is reset first, so x[n]=d[n]=0 for n < 0.

        Returns {"data_out", "error", "weights", "weights_history"}, where
        data_out/error are time-ordered and the same length as `x`. No latency
        is removed: data_out[n] is the filter output observed for sample n
        (which, per `latency`, already reflects x[n]).
        """
        if len(d) != len(x):
            raise ValueError("lms: x and d must be the same length")
        lanes = self.lanes
        n_pad = (-len(x)) % lanes
        xs = list(x) + [0] * n_pad
        ds = list(d) + [0] * n_pad

        self.reset()
        y = [0] * len(xs)
        e = [0] * len(xs)
        weights_history = []

        for c in range(len(xs) // lanes):
            # oldest (first in time) at lane 0
            xg = xs[c * lanes:(c + 1) * lanes]
            dg = ds[c * lanes:(c + 1) * lanes]
            res = self.step(xg, dg, mu=mu)
            weights_history.append(res["weights"])
            for lane in range(lanes):
                n = c * lanes + lane
                y[n] = res["data_out"][lane]
                e[n] = res["error"][lane]

        return {
            "data_out": y[:len(x)],
            "error": e[:len(x)],
            "weights": weights_history[-1] if weights_history else [0] * self.taps,
            "weights_history": weights_history,
        }


def _pack(values: list[int], width_bits: int) -> int:
    mask = (1 << width_bits) - 1
    packed = 0
    for i, val in enumerate(values):
        packed |= (val & mask) << (i * width_bits)
    return packed


def _unpack(packed: int, count: int, width_bits: int) -> list[int]:
    return [signed(packed >> (i * width_bits), width_bits) for i in range(count)]


# Re-exported for callers that used the free helpers from this module before
# LMSModel existed (kept working, implemented in models.fir).
__all__ = ["LMSModel", "round_sat", "round_sat_ovf"]
