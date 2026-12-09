"""pytest side of the FIR pyuvm suite: seeded coefficients, edge and random configs."""
from pathlib import Path

import pytest
from fir_items import EDGE, case_name, coeff_literal, make_coeffs, random_cfgs
from kit.runner import run_case

import random

HERE = Path(__file__).resolve().parent
SEED = 20260713
HEAVY = {"lanes_eq_taps16"}


def params_for(c):
    rng = random.Random(f"{SEED}:{c['tag']}")
    coeffs = make_coeffs(c["kind"], c["taps"], c["cw"], rng)
    return dict(TAPS=c["taps"], WIDTH=c["width"], COEFF_WIDTH=c["cw"], LANES=c["lanes"],
                M=c["m"], COEFFS=coeff_literal(coeffs, c["cw"]))


def _param(c):
    marks = [pytest.mark.slow] if c["tag"] in HEAVY else []
    return pytest.param(c, id=c["tag"], marks=marks)


@pytest.mark.parametrize("c", [_param(c) for c in EDGE + random_cfgs()])
def test_fir_uvm(c):
    run_case("fir/sources.f", "fir", "fir_tests", name=case_name(c), parameters=params_for(c),
             tb_dir=HERE)
