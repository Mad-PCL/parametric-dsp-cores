"""Independent float references on numpy/scipy, deliberately not derived from
rtl/ or dv/models/, so a mistake shared by the RTL and its mirror still shows
up. Each carries the analytic bound its comparison should use, in output LSBs."""

import math

import numpy as np
from scipy import signal

# A single round-to-nearest of an otherwise exact accumulator.
FIR_ERROR_BOUND = 0.5


def coeffs_to_float(coeffs: list[int], coeff_width: int) -> np.ndarray:
    """Q1.(COEFF_WIDTH-1) integer coefficients as real numbers."""
    return np.asarray(coeffs, dtype=float) / (1 << (coeff_width - 1))


def fir_reference(x: list[int], coeffs: list[int], coeff_width: int) -> np.ndarray:
    """scipy's FIR of the time-ordered stream `x`, in output LSBs."""
    return signal.lfilter(coeffs_to_float(coeffs, coeff_width), [1.0],
                          np.asarray(x, dtype=float))


def iir_reference(x: list[int], coeffs_ff: list[int], coeffs_fb: list[int],
                  coeff_width: int) -> np.ndarray:
    """scipy's IIR of `x`, in output LSBs. iir.v's convention is additive feedback,
    so scipy's denominator is [1, -a_0, -a_1, ...]."""
    b = coeffs_to_float(coeffs_ff, coeff_width)
    a = coeffs_to_float(coeffs_fb, coeff_width)
    return signal.lfilter(b, np.concatenate(([1.0], -a)), np.asarray(x, dtype=float))


def iir_error_bound(coeffs_fb: list[int], coeff_width: int,
                    num_samples: int) -> float:
    """0.5 LSB of output rounding amplified by the feedback loop 1/A(z), measured
    over `num_samples` of the loop's impulse response."""
    a = coeffs_to_float(coeffs_fb, coeff_width)
    loop = signal.lfilter([1.0], np.concatenate(([1.0], -a)),
                          signal.unit_impulse(num_samples))
    return 0.5 * float(np.abs(loop).sum())


def fft_reference(frame: list[tuple[int, int]], n: int) -> np.ndarray:
    """numpy's 1/N-scaled DFT of `frame`, in output LSBs. fft.v shifts right once
    per butterfly stage, so it computes fft(x)/N rather than the raw transform."""
    x = np.asarray([complex(re, im) for re, im in frame])
    return np.fft.fft(x) / n


def fft_error_bound(n: int) -> float:
    """One truncated bit per butterfly stage plus twiddle rounding. Unit-modulus
    twiddles neither amplify nor cancel, so 2*log2(N) is a ceiling with ~3x
    headroom over measured -- far tighter than any structural bug."""
    return 2.0 * math.log2(n)


def assert_matches(observed, reference, bound: float, label: str) -> float:
    """Assert every sample is within `bound` LSB of `reference`. Returns the worst
    deviation seen, for logging."""
    observed = np.asarray(observed)
    reference = np.asarray(reference)
    assert observed.shape == reference.shape, (
        f"{label}: compared {observed.shape} samples against "
        f"{reference.shape} reference samples"
    )
    deviation = np.abs(observed - reference)
    worst = int(np.argmax(deviation))
    assert deviation[worst] <= bound, (
        f"{label}: sample {worst} is {deviation[worst]:.3f} LSB from the "
        f"scipy/numpy reference ({observed[worst]} vs {reference[worst]:.3f}), "
        f"above the analytic bound of {bound:.3f} LSB"
    )
    return float(deviation[worst])
