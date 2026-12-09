"""pytest side of the delay_line pyuvm suite: edge and random configs."""
from pathlib import Path

import pytest
from delay_line_items import EDGE, case_name, random_cfgs
from kit.runner import run_case

HERE = Path(__file__).resolve().parent


@pytest.mark.parametrize("c", [pytest.param(c, id=c["tag"]) for c in EDGE + random_cfgs()])
def test_delay_line_uvm(c):
    run_case("common/delay_line.v", "delay_line", "delay_line_tests", name=case_name(c),
             parameters=dict(WIDTH=c["width"], DEPTH=c["depth"], LANES=c["lanes"]),
             tb_dir=HERE)
