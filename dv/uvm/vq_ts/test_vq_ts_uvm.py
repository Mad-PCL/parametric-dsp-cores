"""pytest side of the vq_ts pyuvm suite: edge and random configs."""
from pathlib import Path

import pytest
from kit.runner import run_case
from vq_ts_items import EDGE, HEAVY, case_name, random_cfgs

HERE = Path(__file__).resolve().parent


def _param(c):
    marks = [pytest.mark.slow] if c["tag"] in HEAVY else []
    return pytest.param(c, id=c["tag"], marks=marks)


@pytest.mark.parametrize("c", [_param(c) for c in EDGE + random_cfgs()])
def test_vq_ts_uvm(c):
    run_case("vq/sources_vq_ts.f", "vq_ts", "vq_ts_tests", name=case_name(c),
             parameters=dict(CB_SIZE=c["cb"], VEC_DIM=c["dim"], WIDTH=c["width"],
                             BRANCH=c["branch"], LANES=c["lanes"], M=c["m"]),
             tb_dir=HERE)
