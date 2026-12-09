"""Shared bit-exact fixed-point primitives + cycle-accurate models for the
leaf RTL building blocks (`rtl/common/*.v`, `rtl/q/*.v`).

This module is the single source of truth for the rounding/saturation
convention used everywhere else in `dv/models/`: `q_sat`/`saturate` mirror
`rtl/q/q_sat.v`, and `q_round` mirrors `rtl/q/q_round.v` (round-half-up while
discarding the low `discard_bits` fractional bits, then saturate via
`q_sat`). `trunc`/`signed` are the general two's-complement helpers used
throughout.
"""


def trunc(value: int, width_bits: int) -> int:
    """Truncate an integer to the given bit width (unsigned)."""
    mask = (1 << width_bits) - 1
    return value & mask


def signed(value: int, width_bits: int) -> int:
    """Interpret an integer as a signed two's-complement value of the given width."""
    v = trunc(value, width_bits)
    if v & (1 << (width_bits - 1)):
        v -= (1 << width_bits)
    return v


def q_sat(value: int, out_width: int) -> tuple[int, bool, bool]:
    """Mirrors rtl/q/q_sat.v: saturate `value` to a signed `out_width`-bit
    range. Returns (clamped value, ovf_pos, ovf_neg) - the flags mirror
    q_sat.v's ovf_pos_out/ovf_neg_out (set strictly above/below the
    representable range, pre-clip)."""
    max_val = (1 << (out_width - 1)) - 1
    min_val = -(1 << (out_width - 1))
    ovf_pos = value > max_val
    ovf_neg = value < min_val
    return max(min_val, min(max_val, value)), ovf_pos, ovf_neg


def saturate(value: int, width_bits: int) -> int:
    """Saturate-only convenience wrapper around q_sat (drops the flags)."""
    return q_sat(value, width_bits)[0]


def q_round(value: int, discard_bits: int, out_width: int) -> tuple[int, bool, bool]:
    """Mirrors rtl/q/q_round.v: round-half-up while discarding the low
    `discard_bits` fractional bits (add a half-LSB, then arithmetic-shift -
    Python's `>>` is already arithmetic/floor for negative ints), then
    saturate to a signed `out_width`-bit range (q_sat). Returns (rounded and
    saturated value, ovf_pos, ovf_neg)."""
    if discard_bits > 0:
        half = 1 << (discard_bits - 1)
        rounded = (value + half) >> discard_bits
    else:
        rounded = value
    return q_sat(rounded, out_width)


class DelayLineModel:
    def __init__(self, depth: int, width: int, lanes: int):
        self.depth = depth
        self.width = width
        self.lanes = lanes
        self.window = [0] * (depth + lanes - 1)

    def step(self, data_in_lanes: list[int], en=True, rst=False) -> list[int]:
        if rst:
            self.window = [0] * len(self.window)
        elif en:
            self.window = data_in_lanes + self.window[:-self.lanes]

        return self.window


class PipelineModel:
    def __init__(self, delay: int, width: int):
        self.delay = delay
        self.width = width
        self.pipeline = [0] * delay

    def step(self, data_in: int, en=True, rst=False) -> int:
        if self.delay <= 0:
            return data_in

        if rst:
            self.pipeline = [0] * self.delay
        elif en:
            self.pipeline = [data_in] + self.pipeline[:-1]

        return self.pipeline[-1]


class MACModel:
    def __init__(self, lanes: int, length: int, width: int):
        self.lanes = lanes
        self.length = length
        self.width = width

    def compute(self, data_in_unpacked: list[int], weights_unpacked: list[int]) -> list[int]:
        results = []
        for g in range(self.lanes):
            acc = 0
            for k in range(self.length):
                product = data_in_unpacked[g + k] * weights_unpacked[k]
                acc += product
            results.append(acc)
        return results
