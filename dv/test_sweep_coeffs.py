"""The iir benchmark sweep's coefficients implement a working filter at every sweep point.

scripts/sweeps.py turns one float base filter per N into scattered look-ahead taps and
rounds them to COEFF_WIDTH bits. Look-ahead does not change the filter, so every point
must stay close to its base filter after rounding: no tap clipped to the coefficient
range, frequency response within RESP_TOL of the base, and an impulse response (bit-exact
model of rtl/iir/iir.v) that neither saturates nor fails to decay.
"""
import sys
from pathlib import Path

import numpy as np
import pytest

from models.iir import IIRModel

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sweeps  # noqa: E402

WIDTH = sweeps.DEFAULT_WIDTH
RESP_TOL = 0.05
IMPULSE = 32
TICKS = 400

GRID = sorted({(n, m, lanes) for _, (_, space) in sweeps.design_spaces(sweeps.MODULES["iir"]).items()
               for (n, m, lanes, _) in space})


def unpack(literal, count, width):
    value = int(literal.split("'h")[1], 16)
    mask, sign = (1 << width) - 1, 1 << (width - 1)
    return [((value >> (i * width)) & mask) - (2 * sign if (value >> (i * width)) & sign else 0)
            for i in range(count)]


def response(b, a, z1):
    """H for y[n] = sum b[i] x[n-i] + sum a[i] y[n-i-1]."""
    return np.polyval(list(b)[::-1], z1) / (1 - z1 * np.polyval(list(a)[::-1], z1))


@pytest.mark.parametrize("n,m,lanes", GRID, ids=[f"N{n}_M{m}_L{lanes}" for n, m, lanes in GRID])
def test_iir_sweep_point_is_its_base_filter(n, m, lanes):
    pipe = max(m + 1, lanes)
    scale = 1 << (WIDTH - 1)
    b, a = sweeps.iir_base_coeffs(n, n)
    b_la, a_la = sweeps.scattered_lookahead(b, a, pipe)
    params = sweeps.iir_synth_params(n, pipe, WIDTH)
    b_q = unpack(params["COEFFS_FF"], int(params["N_FF"]), WIDTH)
    a_q = unpack(params["COEFFS_FB"], int(params["N_FB"]), WIDTH)

    clipped = [v for v in list(b_la) + list(a_la) if abs(v) * scale > scale - 0.5]
    assert not clipped, f"look-ahead taps outside Q1.{WIDTH - 1}, clamped: {clipped}"

    z1 = np.exp(-1j * np.linspace(0, np.pi, 2048))
    h_base = response(b, a, z1)
    h_q = response([v / scale for v in b_q], [v / scale for v in a_q], z1)
    err = np.max(np.abs(h_q - h_base)) / np.max(np.abs(h_base))
    assert err < RESP_TOL, f"rounded response deviates {100 * err:.1f}% of peak from the base filter"

    model = IIRModel(n_ff=len(b_q), n_fb=len(a_q), coeffs_ff=b_q, coeffs_fb=a_q,
                     width=WIDTH, coeff_width=WIDTH, lanes=lanes, m=m)
    y = np.array(model.process([IMPULSE] + [0] * (TICKS * lanes - 1)))
    limit = (1 << (WIDTH - 1)) - 1
    assert np.max(np.abs(y)) < limit, "impulse response saturates"
    assert np.max(np.abs(y[-50 * lanes:])) <= 1, "impulse response does not decay"
