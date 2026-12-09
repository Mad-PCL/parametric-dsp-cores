"""pytest side of the FFT pyuvm suite: seeded twiddle tables, edge and random configs."""
import random
from pathlib import Path

import pytest
from fft_items import EDGE, HEAVY, SEED, case_name, make_twiddles, random_cfgs
from kit.literals import packed_literal
from kit.runner import run_case

HERE = Path(__file__).resolve().parent


def params_for(c):
    rng = random.Random(f"{SEED}:{c['tag']}")
    tw = make_twiddles(c["kind"], c["n"], c["width"], rng)
    return dict(N=c["n"], WIDTH=c["width"], LANES=c["lanes"], M=c["m"],
                TWIDDLES=packed_literal(tw, c["width"]))


def _param(c):
    marks = [pytest.mark.slow] if c["tag"] in HEAVY else []
    return pytest.param(c, id=c["tag"], marks=marks)


@pytest.mark.parametrize("c", [_param(c) for c in EDGE + random_cfgs()])
def test_fft_uvm(c):
    run_case("fft/sources.f", "fft", "fft_tests", name=case_name(c), parameters=params_for(c),
             tb_dir=HERE)
