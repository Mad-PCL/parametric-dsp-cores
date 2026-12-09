"""pytest side of the LMS pyuvm suite: edge and random configs."""
from pathlib import Path

import pytest
from kit.runner import run_case
from lms_items import EDGE, HEAVY, case_name, random_cfgs

HERE = Path(__file__).resolve().parent


def _param(c):
    marks = [pytest.mark.slow] if c["tag"] in HEAVY else []
    return pytest.param(c, id=c["tag"], marks=marks)


@pytest.mark.parametrize("c", [_param(c) for c in EDGE + random_cfgs()])
def test_lms_uvm(c):
    run_case("lms/sources.f", "lms", "lms_tests", name=case_name(c),
             parameters=dict(TAPS=c["taps"], M=c["m"], LANES=c["lanes"], WIDTH=c["width"]),
             tb_dir=HERE)
