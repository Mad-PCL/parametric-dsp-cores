"""pytest side of the pyuvm suite for rtl/common/pipeline.v."""
from pathlib import Path

import pytest
from kit.runner import run_case

HERE = Path(__file__).resolve().parent


@pytest.mark.parametrize("width", [8, 16, 32])
@pytest.mark.parametrize("delay", [0, 1, 3, 4, 8])
def test_pipeline_uvm(delay, width):
    run_case("common/pipeline.v", "pipeline", "pipeline_tests",
             name=f"pipeline_D{delay}_W{width}", parameters=dict(DELAY=delay, WIDTH=width),
             tb_dir=HERE)
