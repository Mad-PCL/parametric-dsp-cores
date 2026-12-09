"""Bit-exact fixed-point FIR model, mirroring rtl/fir/fir.v."""

from models.common import DelayLineModel, PipelineModel, q_round, q_sat, signed


def _clog2(n: int) -> int:
    """Verilog $clog2: ceil(log2(n)), with $clog2(0) == $clog2(1) == 0."""
    return 0 if n <= 1 else (n - 1).bit_length()


class FIRModel:
    """Bit-exact model of rtl/fir/fir.v."""

    def __init__(self, taps: int, coeffs: list[int], width: int,
                 coeff_width: int | None = None, lanes: int = 1, m: int = 0):
        if taps < 1:
            raise ValueError("fir: TAPS must be >= 1")
        if width < 2:
            raise ValueError("fir: WIDTH must be >= 2")
        if coeff_width is None:
            coeff_width = width
        if coeff_width < 2:
            raise ValueError("fir: COEFF_WIDTH must be >= 2")
        if lanes < 1:
            raise ValueError("fir: LANES must be >= 1")
        if m < 0:
            raise ValueError("fir: M must be >= 0")
        if len(coeffs) != taps:
            raise ValueError(
                f"fir: expected {taps} coefficients, got {len(coeffs)}")

        self.taps = taps
        self.width = width
        self.coeff_width = coeff_width
        self.lanes = lanes
        self.m = m
        self.coeffs = [signed(c, coeff_width) for c in coeffs]

        # localparams
        self.window_len = taps + lanes - 1
        self.product_width = width + coeff_width
        self.acc_width = width + coeff_width + _clog2(taps)
        self.round_width = width + 1 + _clog2(taps)
        self.discard_bits = self.acc_width - self.round_width  # == coeff_width - 1

        self.reset()

    def reset(self) -> None:
        self._delay_line = DelayLineModel(
            depth=self.taps, width=self.width, lanes=self.lanes)
        self._data_pipeline = PipelineModel(
            delay=self.m, width=self.lanes * self.width)
        self._ovf_pipeline = PipelineModel(delay=self.m, width=2 * self.lanes)
        # Pre-edge combinational result, latched by the DELAY=M pipeline;
        # see step().
        self._prev_data = 0
        self._prev_ovf = 0

    @property
    def latency(self) -> int:
        """Analytic pipeline latency in cycles (fir.v: the DELAY=M pipeline)."""
        return self.m

    def _mac(self, window: list[int]) -> list[int]:
        out = []
        for g in range(self.lanes):
            acc = 0
            for k in range(self.taps):
                product = signed(
                    window[g + k] * self.coeffs[k], self.product_width)
                acc = signed(acc + product, self.acc_width)
            out.append(acc)
        return out

    def quantize(self, acc: int) -> tuple[int, bool, bool]:
        """fir.v's q_round -> q_sat chain for one lane's accumulator.

        Returns (value, ovf_pos, ovf_neg); the flags come from the *second*
        stage (q_sat to WIDTH), matching ovf_pos_out/ovf_neg_out.
        """
        rounded, _, _ = q_round(acc, self.discard_bits, self.round_width)
        return q_sat(rounded, self.width)

    def step(self, data_in: list[int], en: bool = True, rst: bool = False) -> dict:
        """One clock edge; `data_in` is LANES-long with lane 0 **oldest**."""
        if len(data_in) != self.lanes:
            raise ValueError(
                f"fir: expected {self.lanes} lanes, got {len(data_in)}")

        # fir.v's g_in_reverse: ports oldest-first, delay_line newest-first.
        window = self._delay_line.step(
            [signed(v, self.width) for v in reversed(data_in)], en=en, rst=rst)

        values, ovf_pos, ovf_neg = [], [], []
        for acc in self._mac(window):
            val, op, on = self.quantize(acc)
            values.append(val)
            ovf_pos.append(op)
            ovf_neg.append(on)

        # fir.v's g_out_reverse: back to oldest-first; flags reordered too.
        values.reverse()
        ovf_pos.reverse()
        ovf_neg.reverse()

        # M >= 1: pipeline latches the pre-edge result (delay line captures
        # data_in the same edge), so output is result[n-M]. M == 0: no
        # register (pipeline.v's g_no_delay is a plain assign), immediate.
        data_packed = _pack(values, self.width)
        ovf_raw = (_pack_bools(ovf_neg) << self.lanes) | _pack_bools(ovf_pos)

        if self.m == 0:
            out_packed, ovf_packed = data_packed, ovf_raw
        else:
            out_packed = self._data_pipeline.step(
                self._prev_data, en=en, rst=rst)
            ovf_packed = self._ovf_pipeline.step(
                self._prev_ovf, en=en, rst=rst)

        self._prev_data, self._prev_ovf = data_packed, ovf_raw

        return {
            "data_out": _unpack(out_packed, self.lanes, self.width),
            "ovf_pos_out": [bool((ovf_packed >> i) & 1) for i in range(self.lanes)],
            "ovf_neg_out": [bool((ovf_packed >> (self.lanes + i)) & 1)
                            for i in range(self.lanes)],
        }

    def process(self, x: list[int], with_ovf: bool = False):
        """Run a time-ordered sample sequence through the model."""
        lanes, m = self.lanes, self.m
        n_pad = (-len(x)) % lanes
        padded = list(x) + [0] * n_pad
        total_steps = len(padded) // lanes

        self.reset()
        y = [0] * len(padded)
        pos = [False] * len(padded)
        neg = [False] * len(padded)

        for step in range(total_steps + m):
            if step < total_steps:
                group = padded[step * lanes:(step + 1) * lanes]
            else:
                group = [0] * lanes
            res = self.step(group)

            capture_step = step - m
            if capture_step >= 0:
                for lane in range(lanes):
                    n = capture_step * lanes + lane
                    y[n] = res["data_out"][lane]
                    pos[n] = res["ovf_pos_out"][lane]
                    neg[n] = res["ovf_neg_out"][lane]

        y, pos, neg = y[:len(x)], pos[:len(x)], neg[:len(x)]
        return (y, pos, neg) if with_ovf else y


def _pack(values: list[int], width_bits: int) -> int:
    mask = (1 << width_bits) - 1
    packed = 0
    for i, val in enumerate(values):
        packed |= (val & mask) << (i * width_bits)
    return packed


def _unpack(packed: int, count: int, width_bits: int) -> list[int]:
    return [signed(packed >> (i * width_bits), width_bits) for i in range(count)]


def _pack_bools(values: list[bool]) -> int:
    packed = 0
    for i, val in enumerate(values):
        packed |= (1 if val else 0) << i
    return packed
