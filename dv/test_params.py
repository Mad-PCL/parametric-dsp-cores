"""scripts/params.py: the Python parameter rules agree with the RTL guards and with the sweeps."""
import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import params  # noqa: E402
import sweeps  # noqa: E402
from test_rtl_params import ILLEGAL  # noqa: E402

TOP_TO_MODULE = {"fir": "fir", "iir": "iir", "fft": "fft", "lms": "lms",
                 "viterbi_decoder": "viterbi", "vq_ts": "vq_ts"}
CASES = [(TOP_TO_MODULE[top], p) for top, ps in ILLEGAL.items() if top in TOP_TO_MODULE for p in ps
         if not p.keys() & {"_TREE_NODES"}]


@pytest.mark.parametrize("module", params.RULES)
def test_rtl_defaults_are_legal(module):
    params.check(module, {})


@pytest.mark.parametrize("module,values", CASES,
                         ids=[f"{m}-" + "-".join(f"{k}{v}" for k, v in p.items()) for m, p in CASES])
def test_rejects_what_the_rtl_rejects(module, values):
    with pytest.raises(params.ParamError):
        params.check(module, values)


def test_unknown_and_non_integer_parameters_are_errors():
    with pytest.raises(params.ParamError, match="unknown parameter"):
        params.check("fir", {"TAPZ": 4})
    with pytest.raises(params.ParamError, match="integers"):
        params.check("fir", {"TAPS": "4"})
    with pytest.raises(params.ParamError, match="unknown module"):
        params.check("vq_xx", {})


def test_viterbi_policy():
    with pytest.raises(params.ParamError, match="degenerate code"):
        params.check("viterbi", {"CODE_k": 2})
    assert params.check("viterbi", {"CODE_K": 7, "TB_LEN": 35}) == []
    assert any("5*CODE_K" in w for w in params.check("viterbi", {"CODE_K": 7, "TB_LEN": 16}))


# Sweep points the grids contain but the cores do not support; sweeps.py lists and skips them.
EXPECTED_ILLEGAL = {
    "fft": {("N", 1), ("N", 6), ("N", 10), ("N", 12), ("N", 14),
            ("L", 6), ("L", 10), ("L", 12), ("L", 14)},
    "vq_ts": {("L", 6), ("L", 10), ("L", 12), ("L", 14), ("L", 16)},
}


@pytest.mark.parametrize("module", params.RULES)
def test_sweep_grid_illegal_points_are_the_known_ones(module):
    cfg = replace(sweeps.MODULES[module], name=module)  # main() sets name the same way
    illegal = set()
    for sweep, (_, space) in sweeps.design_spaces(cfg).items():
        for combo in space:
            if sweeps.illegal_reason(cfg, tuple(combo)):
                n, m, lanes, _ = combo
                illegal.add(("N", n) if sweep == "N_sweep" else ("L", lanes) if sweep == "L_sweep"
                            else ("M", m))
    assert illegal == EXPECTED_ILLEGAL.get(module, set())


def test_iir_taps_check():
    b, a = sweeps.iir_base_coeffs(16, 16)
    for pipe in (1, 8, 17):
        bl, al = sweeps.scattered_lookahead(b, a, pipe)
        assert params.check_iir_taps(bl, al, 8) == ([], [])
    sharp = [0.9 * x / sweeps.IIR_FEEDBACK_SUM for x in a]  # the pre-fix base filter
    errors, _ = params.check_iir_taps(*sweeps.scattered_lookahead(b, sharp, 8), 8)
    assert errors and "outside [-1, 1)" in errors[0]
    _, warnings = params.check_iir_taps([1.0], [1.2], 8)
    assert warnings and "unstable" in warnings[0]
