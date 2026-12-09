"""pytest side of the IIR pyuvm suite: seeded coefficients, edge and random configs."""
import random
from pathlib import Path

import pytest
from iir_items import EDGE, case_name, make_coeffs, random_cfgs
from kit.literals import packed_literal
from kit.runner import run_case

HERE = Path(__file__).resolve().parent
SEED = 20260714


def params_for(c):
    rng = random.Random(f"{SEED}:{c['tag']}")
    ff, fb = make_coeffs(c["kind"], c["nff"], c["nfb"], c["cw"], rng)
    return dict(N_FF=c["nff"], N_FB=c["nfb"], WIDTH=c["width"], COEFF_WIDTH=c["cw"],
                LANES=c["lanes"], M=c["m"], COEFFS_FF=packed_literal(ff, c["cw"]),
                COEFFS_FB=packed_literal(fb, c["cw"]))


@pytest.mark.parametrize("c", [pytest.param(c, id=c["tag"]) for c in EDGE + random_cfgs()])
def test_iir_uvm(c):
    run_case("iir/sources.f", "iir", "iir_tests", name=case_name(c), parameters=params_for(c),
             tb_dir=HERE)
