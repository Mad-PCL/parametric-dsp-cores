"""pytest side of the Viterbi pyuvm suite: edge and random configs."""
from pathlib import Path

import pytest
from kit.literals import packed_literal
from kit.runner import run_case
from viterbi_items import EDGE, HEAVY, case_name, generators, random_cfgs

HERE = Path(__file__).resolve().parent


def params_for(c):
    return dict(CODE_K=c["K"], CODE_n=c["n"], CODE_k=c["k"], TB_LEN=c["tb"], M=c["m"],
                LANES=c["lanes"], POLY=packed_literal(generators(c), c["K"]))


def _param(c):
    marks = [pytest.mark.slow] if c["tag"] in HEAVY else []
    return pytest.param(c, id=c["tag"], marks=marks)


@pytest.mark.parametrize("c", [_param(c) for c in EDGE + random_cfgs()])
def test_viterbi_uvm(c):
    run_case("viterbi/sources.f", "viterbi_decoder", "viterbi_tests", name=case_name(c),
             parameters=params_for(c), tb_dir=HERE)
