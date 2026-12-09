"""Bit-exact fixed-point IIR reference model, mirroring rtl/iir/iir.v."""

from __future__ import annotations

import random

from models.common import q_round, q_sat, signed


def _clog2(n: int) -> int:
    """Verilog `$clog2(n)` == ceil(log2(n)) for n >= 1."""
    return (n - 1).bit_length()


class IIRModel:
    """Bit-exact model of `iir` (rtl/iir/iir.v).

    Constructed with the RTL's elaboration parameters. `coeffs_ff` / `coeffs_fb`
    are the already-unpacked integer coefficient lists (tap g == element g,
    matching the LSB-first `[g*COEFF_WIDTH +: COEFF_WIDTH]` packing), i.e. the
    same values `unpack_bits(int(dut.COEFFS_FF.value), N_FF, COEFF_WIDTH)`
    yields. They are interpreted as signed COEFF_WIDTH-bit values, so raw
    unsigned bit patterns are accepted too.

    Drive it either cycle-accurately with `step()` (one call == one posedge) or
    a whole sequence at a time with `process()`.
    """

    def __init__(
        self,
        n_ff: int | None = None,
        n_fb: int | None = None,
        coeffs_ff: list[int] | None = None,
        coeffs_fb: list[int] | None = None,
        width: int = 16,
        coeff_width: int | None = None,
        lanes: int = 1,
        m: int = 0,
    ):
        coeffs_ff = list(coeffs_ff or [])
        coeffs_fb = list(coeffs_fb or [])
        self.n_ff = len(coeffs_ff) if n_ff is None else n_ff
        self.n_fb = len(coeffs_fb) if n_fb is None else n_fb
        self.width = width
        self.coeff_width = width if coeff_width is None else coeff_width
        self.lanes = lanes
        self.m = m

        # Mirror iir.v's generate-time parameter guards.
        if self.n_ff < 1:
            raise ValueError("iir: N_FF must be >= 1")
        if self.n_fb < 1:
            raise ValueError("iir: N_FB must be >= 1")
        if self.m < 0:
            raise ValueError("iir: M must be >= 0")
        if self.coeff_width < 2:
            raise ValueError("iir: COEFF_WIDTH must be >= 2")
        if self.lanes < 1:
            raise ValueError("iir: LANES must be >= 1")
        if len(coeffs_ff) != self.n_ff:
            raise ValueError(f"coeffs_ff has {len(coeffs_ff)} entries, N_FF={self.n_ff}")
        if len(coeffs_fb) != self.n_fb:
            raise ValueError(f"coeffs_fb has {len(coeffs_fb)} entries, N_FB={self.n_fb}")

        self.coeffs_ff = [signed(c, self.coeff_width) for c in coeffs_ff]
        self.coeffs_fb = [signed(c, self.coeff_width) for c in coeffs_fb]

        # localparams, verbatim from iir.v.
        self.acc_width = self.width + self.coeff_width + _clog2(self.n_ff + self.n_fb)
        self.round_width = self.width + 1 + _clog2(self.n_ff + self.n_fb)
        self.pipe = self.m + 1
        # ACC_WIDTH - ROUND_WIDTH, the fractional bits q_round discards.
        self.discard_bits = self.acc_width - self.round_width

        self.reset()

    # Introspection
    @property
    def latency(self) -> int:
        """Cycles from a group appearing on `data_in` to it appearing on
        `data_out`: PIPE-1 == M (see the module docstring)."""
        return self.pipe - 1

    # State
    def reset(self) -> None:
        """Clear ff_state/fb_state and both pipelines, as `rst` does."""
        self.ff_state = [0] * self.n_ff
        self.fb_state = [0] * self.n_fb
        # pipeline[0] is the newest stage; data_out == pipeline[PIPE-1].
        self.out_pipe = [[0] * self.pipe for _ in range(self.lanes)]
        self.ovf_pos_pipe = [[False] * self.pipe for _ in range(self.lanes)]
        self.ovf_neg_pipe = [[False] * self.pipe for _ in range(self.lanes)]

    # Combinational core
    def quantize(self, acc: int) -> tuple[int, bool, bool]:
        """iir.v's `q_round` -> `q_sat` chain on one lane's accumulator.

        Returns (block_out as a signed WIDTH-bit int, ovf_pos, ovf_neg). The
        flags are the *outer* q_sat's pre-clip comparisons, matching
        ovf_pos_out/ovf_neg_out.
        """
        # q_round #(.IN_WIDTH(ACC_WIDTH), .OUT_WIDTH(ROUND_WIDTH))
        rounded, _, _ = q_round(
            signed(acc, self.acc_width), self.discard_bits, self.round_width
        )
        # q_sat #(.IN_WIDTH(ROUND_WIDTH), .OUT_WIDTH(WIDTH))
        return q_sat(rounded, self.width)

    def combinational(
        self, data_in_lanes: list[int]
    ) -> tuple[list[int], list[bool], list[bool]]:
        """One cycle's combinational block: the unrolled LANES-lane recurrence
        over the *current* ff_state/fb_state. Returns
        (block_out, ovf_pos, ovf_neg), all length LANES, block_out signed.

        Does not advance any state -- `step()` does that.
        """
        if len(data_in_lanes) != self.lanes:
            raise ValueError(f"expected {self.lanes} lanes, got {len(data_in_lanes)}")
        x = [signed(v, self.width) for v in data_in_lanes]

        block_out: list[int] = []
        ovf_pos: list[bool] = []
        ovf_neg: list[bool] = []

        for l in range(self.lanes):
            acc = 0
            for i in range(self.n_ff):
                # if (l - i >= 0) data_in_unpacked[l-i] else ff_state[i-1-l]
                sample = x[l - i] if l - i >= 0 else self.ff_state[i - 1 - l]
                acc = signed(acc + sample * self.coeffs_ff[i], self.acc_width)
            for i in range(self.n_fb):
                # if (l - 1 - i >= 0) block_out[l-1-i] else fb_state[i-l]
                # block_out[l-1-i] is this same cycle's combinational output of
                # a lower lane, already computed above.
                past = block_out[l - 1 - i] if l - 1 - i >= 0 else self.fb_state[i - l]
                acc = signed(acc + past * self.coeffs_fb[i], self.acc_width)

            out, pos, neg = self.quantize(acc)
            block_out.append(out)
            ovf_pos.append(pos)
            ovf_neg.append(neg)

        return block_out, ovf_pos, ovf_neg

    # Cycle-accurate driver
    def step(
        self, data_in_lanes: list[int], en: bool = True, rst: bool = False
    ) -> tuple[list[int], list[bool], list[bool]]:
        """One posedge. Returns (data_out, ovf_pos_out, ovf_neg_out) as seen
        *after* the edge, each a list of LANES entries; data_out is signed.

        Matches the DUT sampled after `RisingEdge(clk)`: `block_out` is
        combinational in this cycle's `data_in`, the edge pushes it into
        out_pipeline stage 0, and `data_out` is out_pipeline[PIPE-1].
        """
        block_out, ovf_pos, ovf_neg = self.combinational(data_in_lanes)

        if rst:
            # iir.v clears ff_state/fb_state on rst; both `pipeline`
            # instances clear too (rst has priority over en in both).
            self.reset()
        elif en:
            ff_next = [
                signed(data_in_lanes[self.lanes - 1 - g], self.width)
                if g < self.lanes
                else self.ff_state[g - self.lanes]
                for g in range(self.n_ff)
            ]
            fb_next = [
                block_out[self.lanes - 1 - g]
                if g < self.lanes
                else self.fb_state[g - self.lanes]
                for g in range(self.n_fb)
            ]
            self.ff_state = ff_next
            self.fb_state = fb_next
            for l in range(self.lanes):
                self.out_pipe[l] = [block_out[l]] + self.out_pipe[l][:-1]
                self.ovf_pos_pipe[l] = [ovf_pos[l]] + self.ovf_pos_pipe[l][:-1]
                self.ovf_neg_pipe[l] = [ovf_neg[l]] + self.ovf_neg_pipe[l][:-1]

        return (
            [self.out_pipe[l][-1] for l in range(self.lanes)],
            [self.ovf_pos_pipe[l][-1] for l in range(self.lanes)],
            [self.ovf_neg_pipe[l][-1] for l in range(self.lanes)],
        )

    # Whole-sequence driver
    def process(self, x: list[int], with_flags: bool = False, reset: bool = True):
        """Feed `x` LANES samples per cycle (element n on lane n % LANES, so
        lane LANES-1 of each group is the newest sample) and return the
        `data_out` stream, one entry per input sample, aligned cycle-for-cycle
        with the DUT.

        The PIPE-stage output delay is **already baked in**: entry n is what
        `data_out` lane n % LANES shows on the cycle that sample n is
        presented, so the first `latency * LANES` entries are the pipeline's
        zero fill. Feed trailing zeros to drain the tail.

        Values are signed WIDTH-bit ints. With `with_flags=True` returns
        (values, ovf_pos, ovf_neg) instead.
        """
        if reset:
            self.reset()

        n = len(x)
        cycles = (n + self.lanes - 1) // self.lanes
        values: list[int] = []
        pos_flags: list[bool] = []
        neg_flags: list[bool] = []

        for c in range(cycles):
            group = [
                x[c * self.lanes + l] if c * self.lanes + l < n else 0
                for l in range(self.lanes)
            ]
            out, pos, neg = self.step(group)
            for l in range(self.lanes):
                if c * self.lanes + l < n:
                    values.append(out[l])
                    pos_flags.append(pos[l])
                    neg_flags.append(neg[l])

        if with_flags:
            return values, pos_flags, neg_flags
        return values

    # Scattered look-ahead (float coefficient transform, NOT the RTL)
    @staticmethod
    def _trim_trailing_small(values: list[float], tol: float = 1e-12) -> list[float]:
        trimmed = list(values)
        while trimmed and abs(trimmed[-1]) <= tol:
            trimmed.pop()
        return trimmed

    @classmethod
    def scattered_lookahead(
        cls, coeff_b: list[float], coeff_a: list[float], lookahead_factor: int
    ) -> tuple[list[float], list[float]]:
        """Scattered look-ahead coefficient transform -- **not** part of the
        RTL and not part of the recurrence above.

        rtl/iir/iir.v deliberately does no look-ahead: when M > 0 its feedback
        loop is shorter than its pipeline, so whoever elaborates it must
        pre-transform the coefficients. This classmethod is that transform, in
        pure floating point, kept separate from the integer model so the split
        stays explicit: transform first, quantize, *then* construct an
        `IIRModel` with the result.

        For H(z) = B(z)/A(z) with the additive convention
        y[n] = sum b_i x[n-i] + sum a_i y[n-i-1]:
            A_L(z) = prod_{k=0..L-1} A(w^k z),  w = exp(j*2*pi/L)
            B_L(z) = B(z) * prod_{k=1..L-1} A(w^k z)
        Returns (b_la, a_la) in the same additive convention.
        """
        if lookahead_factor <= 1:
            return list(coeff_b), list(coeff_a)

        import numpy as np

        b = cls._trim_trailing_small(coeff_b) or [0.0]
        a = cls._trim_trailing_small(coeff_a)

        den = np.array([1.0] + [-v for v in a], dtype=np.complex128)
        num = np.array(b, dtype=np.complex128)

        omega = np.exp(2j * np.pi / lookahead_factor)
        den_la = np.array([1.0 + 0j], dtype=np.complex128)
        num_la = np.array(num, dtype=np.complex128)

        for k in range(lookahead_factor):
            den_k = np.array(
                [den[m] * (omega ** (k * m)) for m in range(len(den))],
                dtype=np.complex128,
            )
            den_la = np.convolve(den_la, den_k)
            if k > 0:
                num_la = np.convolve(num_la, den_k)

        if abs(den_la[0]) < 1e-18:
            raise ValueError("Scattered lookahead produced invalid denominator")

        num_la = num_la / den_la[0]
        den_la = den_la / den_la[0]

        tol = 1e-10
        num_la.real[np.abs(num_la.real) < tol] = 0.0
        num_la.imag[np.abs(num_la.imag) < tol] = 0.0
        den_la.real[np.abs(den_la.real) < tol] = 0.0
        den_la.imag[np.abs(den_la.imag) < tol] = 0.0

        if np.max(np.abs(num_la.imag)) > 1e-7 or np.max(np.abs(den_la.imag)) > 1e-7:
            raise ValueError(
                "Scattered lookahead produced complex coefficients beyond tolerance"
            )

        b_la = cls._trim_trailing_small(num_la.real.tolist()) or [0.0]
        a_la = cls._trim_trailing_small([-v for v in den_la.real.tolist()[1:]])
        return b_la, a_la

    @classmethod
    def effective_coeffs(
        cls,
        coeff_b: list[float],
        coeff_a: list[float],
        n_ff: int,
        n_fb: int,
        pipe: int,
    ) -> tuple[list[float], list[float], int, int]:
        """Pad `coeff_b`/`coeff_a` to (n_ff, n_fb) and, if `pipe` > 1, apply
        `scattered_lookahead`. Returns (b_eff, a_eff, n_ff_eff, n_fb_eff) --
        the coefficients and tap counts iir.v must actually be elaborated
        with for that pipeline depth."""
        def pad(c: list[float], order: int) -> list[float]:
            if len(c) > order:
                raise ValueError("Coefficient list length exceeds configured order")
            return list(c) + [0.0] * (order - len(c))

        b = pad(coeff_b, n_ff)
        a = pad(coeff_a, n_fb)
        if pipe > 1:
            b, a = cls.scattered_lookahead(b, a, pipe)
        return (b or [0.0]), (a or [0.0]), len(b or [0.0]), len(a or [0.0])

    @staticmethod
    def stable_random_coeffs(
        n_ff: int, n_fb: int, seed: int
    ) -> tuple[list[float], list[float]]:
        """Deterministic random float coefficients with bounded feedback gain,
        for elaborating a DUT that is stable but not trivially so.

        Stability proxy: sum(abs(a_i)) < 1 for the additive convention
        y[n] = sum b_i x[n-i] + sum a_i y[n-i-1]. That is sufficient, not
        necessary -- it bounds the loop gain rather than placing the poles --
        which is what makes it safe to apply to a randomly drawn set.
        """
        rng = random.Random(seed)

        target_feedback_l1 = rng.uniform(0.35, 0.75)
        raw_feedback = [rng.uniform(0.05, 1.0) for _ in range(n_fb)]
        raw_sum = sum(raw_feedback)
        coeffs_a = []
        for value in raw_feedback:
            magnitude = target_feedback_l1 * value / raw_sum
            sign = -1.0 if rng.random() < 0.5 else 1.0
            coeffs_a.append(round(sign * magnitude, 6))

        coeffs_b = []
        for i in range(n_ff):
            if i == 0:
                magnitude = rng.uniform(0.08, 0.32)
                sign = -1.0 if rng.random() < 0.5 else 1.0
                coeffs_b.append(round(sign * magnitude, 6))
            else:
                coeffs_b.append(round(rng.uniform(-0.25, 0.25), 6))

        return coeffs_b, coeffs_a
