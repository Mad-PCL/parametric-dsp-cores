"""pytest side of the mac pyuvm suite: edge and random configs."""
from pathlib import Path

import pytest
from kit.runner import run_case
from mac_items import EDGE, case_name, random_cfgs

HERE = Path(__file__).resolve().parent


@pytest.mark.parametrize("c", [pytest.param(c, id=c["tag"]) for c in EDGE + random_cfgs()])
def test_mac_uvm(c):
    run_case("common/mac.v", "mac", "mac_tests", name=case_name(c),
             parameters=dict(LANES=c["lanes"], LENGTH=c["length"], WIDTH=c["width"],
                             WEIGHT_WIDTH=c["ww"]),
             tb_dir=HERE)
