"""Cross-checks of the bit-exact models against scipy/numpy. The models mirror
the RTL structurally, so a misunderstanding baked into both would pass the
simulation suites; these close that from the other side. No simulator, ~2 s."""

import numpy as np
import pytest
from scipy import signal

from common import float_to_fixedpoint, pack_bits, unpack_bits
from golden import (FIR_ERROR_BOUND, assert_matches, fft_error_bound,
                    fft_reference, fir_reference, iir_error_bound,
                    iir_reference)
from models.fft import FFTModel, ideal_twiddles
from models.fir import FIRModel
from models.iir import IIRModel

NUM_SAMPLES = 400


def fir_moving_average_coeffs(n_taps: int, coeff_width: int) -> str:
    """Build a single sized-hex Verilog literal for a normalized
    moving-average filter (each tap = 1/N) so the accumulator never
    saturates, e.g. "64'h2000200020002000" for N=4, COEFF_WIDTH=16. Element k
    of COEFFS is tap k, LSB-first, matching fir.v's
    [k*COEFF_WIDTH +: COEFF_WIDTH] packing. NOTE: iverilog's -P command-line
    defparam override rejects the brace/concatenation literal form
    ("{16'hXXXX,...}") with "invalid digit in hex value" - a single flat
    sized literal is required instead.
    """
    mask = (1 << coeff_width) - 1
    hex_digits = (coeff_width + 3) // 4
    tap = float_to_fixedpoint(1.0 / n_taps, coeff_width) & mask
    digits = f"{tap:0{hex_digits}x}" * n_taps
    return f"{coeff_width * n_taps}'h{digits}"


def iir_pack_literal(values: list[int], width: int) -> str:
    """Single flat sized-hex Verilog literal for a coefficient vector,
    element g at [g*width +: width] (LSB-first), matching iir.v's
    COEFFS_FF/COEFFS_FB packing. As with fir_moving_average_coeffs, a flat
    sized literal is required (not a "{...}" concatenation) because
    iverilog's -P defparam override rejects braces.
    """
    hex_digits = (width + 3) // 4
    packed = pack_bits(values, width)
    return f"{width * len(values)}'h{packed:0{hex_digits * len(values)}x}"


def iir_effective_coeff_params(order: int, m: int, width: int) -> dict:
    """Build the N_FF/N_FB/COEFFS_FF/COEFFS_FB parameters for iir given a
    *base* filter order (`order`, used symmetrically for both the
    feedforward and feedback side - this is the N_PARAM knob) and
    user-facing pipeline parameter `m` (iir.v's internal pipeline depth is
    PIPE = m+1; the +1 is the mandatory minimum single stage).

    iir.v does not itself perform the scattered-lookahead transform (see its
    header comment) - when PIPE>1 (m>0) it must be given already-transformed
    ("effective") coefficients and correspondingly larger orders. This pads
    the base coeffs to `order`, applies IIRModel.scattered_lookahead when
    PIPE>1 (via IIRModel.effective_coeffs) to get the effective
    coeffs/orders, then quantizes to COEFF_WIDTH=width and packs LSB-first
    (element g at [g*COEFF_WIDTH +: COEFF_WIDTH]) - the same bit layout
    iir.v unpacks.

    A deterministic stable random base filter (sum(abs(a)) < 1) is used so
    the sweep exercises non-trivial feedback without needing to hand-tune
    coefficients per order.
    """
    coeff_b_base, coeff_a_base = IIRModel.stable_random_coeffs(
        n_ff=order, n_fb=order, seed=order)

    coeff_b_eff, coeff_a_eff, ff_order_eff, fb_order_eff = IIRModel.effective_coeffs(
        coeff_b_base, coeff_a_base, order, order, m + 1)

    coeff_b_q = [float_to_fixedpoint(c, width) for c in coeff_b_eff]
    coeff_a_q = [float_to_fixedpoint(c, width) for c in coeff_a_eff]

    return {
        "N_FF": str(ff_order_eff),
        "N_FB": str(fb_order_eff),
        "COEFFS_FF": iir_pack_literal(coeff_b_q, width),
        "COEFFS_FB": iir_pack_literal(coeff_a_q, width),
    }


def iir_fir_mode_params(n_ff: int, width: int) -> dict:
    """N_FF/N_FB/COEFFS_FF/COEFFS_FB with feedback fully disabled
    (COEFFS_FB all-zero, N_FB pinned at the RTL's minimum of 1), isolating
    COEFFS_FF: normalized moving-average feedforward taps (same convention
    as fir_moving_average_coeffs) that never saturate."""
    coeffs_ff = [float_to_fixedpoint(1.0 / n_ff, width)] * n_ff
    return {
        "N_FF": str(n_ff),
        "N_FB": "1",
        "COEFFS_FF": iir_pack_literal(coeffs_ff, width),
        "COEFFS_FB": iir_pack_literal([0], width),
    }


def unpack_literal(literal: str, count: int, width: int) -> list[int]:
    """Unpack a `<size>'h<hex>` Verilog parameter literal into its elements."""
    return unpack_bits(int(literal.split("'h")[1], 16), count, width)


def random_samples(width: int, count: int, seed: int, scale: int = 1) -> list[int]:
    rng = np.random.default_rng(seed)
    amplitude = (1 << (width - 1)) // scale
    return rng.integers(-amplitude, amplitude, count).tolist()


# FIR

@pytest.mark.parametrize("taps,lanes,m,width,coeff_width", [
    (4, 1, 0, 16, 16),
    (8, 2, 1, 16, 16),
    (3, 4, 2, 12, 16),
    (16, 8, 3, 16, 16),
    (5, 2, 0, 16, 8),
])
def test_fir_model_matches_scipy(taps, lanes, m, width, coeff_width):
    """FIRModel must equal scipy's lfilter to within a single round-to-nearest.
    fir.v accumulates at full precision and quantizes once, so the bound is 0.5
    LSB exactly -- no slack. Uses the moving-average coefficients above."""
    coeffs = unpack_literal(fir_moving_average_coeffs(taps, coeff_width),
                            taps, coeff_width)
    model = FIRModel(taps, coeffs, width, coeff_width=coeff_width,
                     lanes=lanes, m=m)

    x = random_samples(width, NUM_SAMPLES, seed=taps)
    y, ovf_pos, ovf_neg = model.process(x, with_ovf=True)
    assert not any(ovf_pos) and not any(ovf_neg), \
        "moving-average coefficients must not saturate; the bound assumes they don't"

    worst = assert_matches(y, fir_reference(x, coeffs, coeff_width),
                           FIR_ERROR_BOUND, "fir")
    assert worst > 0, "identical to scipy at every sample -- suspiciously exact"


def test_fir_model_impulse_response_is_the_coefficients():
    """The impulse response must reproduce the coefficient table, which pins tap
    ordering independently of any convolution."""
    taps, width, coeff_width = 8, 16, 16
    coeffs = unpack_literal(fir_moving_average_coeffs(taps, coeff_width),
                            taps, coeff_width)
    model = FIRModel(taps, coeffs, width, coeff_width=coeff_width)

    amplitude = (1 << (width - 1)) - 1
    y = model.process([amplitude] + [0] * (2 * taps))

    expected = np.asarray(coeffs) * amplitude / (1 << (coeff_width - 1))
    assert_matches(y[:taps], expected, FIR_ERROR_BOUND, "fir impulse response")
    assert all(v == 0 for v in y[taps:]), "response must be exactly FIR"


# IIR

@pytest.mark.parametrize("order,lanes,m,width", [
    (2, 1, 0, 16),
    (3, 2, 0, 16),
    (2, 4, 0, 12),
    (3, 1, 1, 16),
    (2, 2, 3, 16),
    (4, 8, 2, 16),
])
def test_iir_model_matches_scipy(order, lanes, m, width):
    """IIRModel must track scipy to within the loop's own amplification of one
    0.5 LSB rounding. Quarter-scale input so it never saturates: the bound
    describes rounding, not clipping."""
    params = iir_effective_coeff_params(order, m, width)
    n_ff, n_fb = int(params["N_FF"]), int(params["N_FB"])
    coeffs_ff = unpack_literal(params["COEFFS_FF"], n_ff, width)
    coeffs_fb = unpack_literal(params["COEFFS_FB"], n_fb, width)

    model = IIRModel(n_ff=n_ff, n_fb=n_fb, coeffs_ff=coeffs_ff,
                     coeffs_fb=coeffs_fb, width=width, coeff_width=width,
                     lanes=lanes, m=m)

    x = random_samples(width, NUM_SAMPLES, seed=order * 10 + m, scale=4)
    y, ovf_pos, ovf_neg = model.process(x, with_flags=True)
    assert not any(ovf_pos) and not any(ovf_neg), \
        "quarter-scale input must not saturate; the bound assumes it doesn't"

    # process() bakes in the M-cycle output delay: entry n is what data_out
    # shows on the cycle sample n is presented.
    latency = model.latency * lanes
    reference = iir_reference(x, coeffs_ff, coeffs_fb, width)

    bound = iir_error_bound(coeffs_fb, width, NUM_SAMPLES)
    worst = assert_matches(y[latency:], reference[:len(y) - latency], bound, "iir")
    assert worst > 0, "identical to scipy at every sample -- suspiciously exact"


@pytest.mark.parametrize("n_ff,lanes,width", [(4, 1, 16), (8, 2, 16), (4, 4, 12)])
def test_iir_fir_mode_matches_scipy(n_ff, lanes, width):
    """With COEFFS_FB all-zero the IIR degenerates to a FIR, so the tighter
    single-rounding bound applies -- checks the feedforward path in isolation."""
    params = iir_fir_mode_params(n_ff, width)
    coeffs_ff = unpack_literal(params["COEFFS_FF"], n_ff, width)

    model = IIRModel(n_ff=n_ff, n_fb=1, coeffs_ff=coeffs_ff, coeffs_fb=[0],
                     width=width, coeff_width=width, lanes=lanes, m=0)

    x = random_samples(width, NUM_SAMPLES, seed=n_ff)
    y = model.process(x)
    assert_matches(y, fir_reference(x, coeffs_ff, width),
                   FIR_ERROR_BOUND, "iir in FIR mode")


@pytest.mark.parametrize("order", [2, 3, 4])
@pytest.mark.parametrize("pipe", [2, 3, 4, 5])
def test_scattered_lookahead_preserves_transfer_function(order, pipe):
    """The look-ahead transform must not change the filter. Checked two ways: the
    frequency response is unchanged to machine precision, and the first PIPE-1
    feedback taps really are zeroed so the loop can be pipelined that deep."""
    b, a = IIRModel.stable_random_coeffs(order, order, seed=order)
    b_la, a_la, _, _ = IIRModel.effective_coeffs(list(b), list(a), order,
                                                 order, pipe)

    def response(num, den):
        return signal.freqz(num, np.concatenate(([1.0], -np.asarray(den))),
                            worN=512)[1]

    deviation = np.abs(response(b_la, a_la) - response(b, a)).max()
    assert deviation < 1e-9, (
        f"look-ahead by {pipe} changed the transfer function by {deviation:.3e} "
        f"(order={order})"
    )
    assert all(v == 0.0 for v in a_la[:pipe - 1]), (
        f"look-ahead by {pipe} left feedback taps {a_la[:pipe - 1]} nonzero -- "
        f"the loop is not broken open far enough to pipeline PIPE={pipe} deep"
    )


# FFT

@pytest.mark.parametrize("n,lanes,m,width", [
    (8, 1, 0, 16),
    (16, 2, 1, 16),
    (32, 4, 2, 16),
    (64, 8, 0, 12),
    (16, 1, 3, 16),
    (128, 4, 1, 16),
])
def test_fft_model_matches_numpy(n, lanes, m, width):
    """FFTModel must match numpy.fft.fft(x)/N within the per-stage truncation
    budget, covering streaming latency, bit-reversed order and 1/N scaling."""
    tw_re, tw_im = ideal_twiddles(n, width)
    model = FFTModel(n, lanes, m, width, tw_re, tw_im)

    amplitude = (1 << (width - 1)) // 2
    rng = np.random.default_rng(n + lanes)
    frame = [(int(re), int(im)) for re, im in
             rng.integers(-amplitude, amplitude, (n, 2))]

    spectrum = np.asarray([complex(re, im) for re, im in model.process(frame)])
    assert_matches(spectrum, fft_reference(frame, n), fft_error_bound(n), "fft")


@pytest.mark.parametrize("n,lanes,m,width", [(16, 1, 0, 16), (32, 4, 1, 16)])
@pytest.mark.parametrize("bin_index", [1, 3])
def test_fft_model_resolves_a_single_tone(n, lanes, m, width, bin_index):
    """A pure tone must land in its own bin and nowhere else -- catches a wrong
    twiddle sign or a mis-ordered output that a magnitude check can mask."""
    tw_re, tw_im = ideal_twiddles(n, width)
    model = FFTModel(n, lanes, m, width, tw_re, tw_im)

    amplitude = (1 << (width - 1)) // 2
    phase = 2 * np.pi * bin_index * np.arange(n) / n
    frame = [(int(round(amplitude * np.cos(p))), int(round(amplitude * np.sin(p))))
             for p in phase]

    spectrum = np.asarray([complex(re, im) for re, im in model.process(frame)])
    assert_matches(spectrum, fft_reference(frame, n), fft_error_bound(n), "fft tone")

    magnitudes = np.abs(spectrum)
    peak = int(np.argmax(magnitudes))
    assert peak == bin_index, f"tone at bin {bin_index} peaked at bin {peak}"
    others = np.delete(magnitudes, bin_index)
    assert others.max() < magnitudes[bin_index] / 100, (
        f"leakage {others.max():.1f} into other bins is more than 1% of the "
        f"tone's {magnitudes[bin_index]:.1f}"
    )


@pytest.mark.parametrize("n,lanes,m,width", [
    (8, 1, 0, 8), (16, 1, 0, 8), (16, 1, 16, 8), (16, 4, 0, 8), (16, 16, 0, 8),
    (32, 1, 0, 8), (64, 1, 0, 8), (64, 4, 1, 16),
])
def test_fft_model_full_scale_matches_numpy(n, lanes, m, width):
    """Full-scale frames inside the full-scale circle must stay within the
    truncation budget. A twiddle rotation can push a component just past full
    scale (e.g. a rounded full-scale tone at N >= 32); the multiplier saturates
    there, and wrapping instead flips the sign of whole bins."""
    tw_re, tw_im = ideal_twiddles(n, width)
    fs = (1 << (width - 1)) - 1
    rng = np.random.default_rng(1000 + n + lanes + m)
    frames = []
    for _ in range(6):
        pts = rng.integers(-fs, fs + 1, (8 * n, 2))
        pts = pts[(pts ** 2).sum(axis=1) <= fs * fs][:n]
        frames.append([(int(re), int(im)) for re, im in pts])
    for k in range(n):
        for offset in (0.0, 0.3, np.pi / 4):
            phase = 2 * np.pi * k * np.arange(n) / n + offset
            frames.append([(int(round(fs * np.cos(p))), int(round(fs * np.sin(p)))) for p in phase])
    frames += [[(fs if (i // p) % 2 == 0 else -fs, 0) for i in range(n)] for p in (1, 2, max(1, n // 4))]
    for frame in frames:
        model = FFTModel(n, lanes, m, width, tw_re, tw_im)
        spectrum = np.asarray([complex(re, im) for re, im in model.process(frame)])
        assert_matches(spectrum, fft_reference(frame, n), fft_error_bound(n), "fft full scale")
