"""The core tops are plain Verilog-2005 and reject illegal parameters at elaboration.

An illegal value elaborates a generate branch that instantiates a module that does not
exist (named ERROR_<top>_<rule>), so iverilog, yosys and verilator all fail with the rule
in the message. No simulation; each case is one elaboration.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

TOPS = {
    "fir": "rtl/fir/sources.f",
    "iir": "rtl/iir/sources.f",
    "fft": "rtl/fft/sources.f",
    "lms": "rtl/lms/sources.f",
    "viterbi_decoder": "rtl/viterbi/sources.f",
    "vq_ts": "rtl/vq/sources_vq_ts.f",
}

ILLEGAL = {
    "fir": [{"TAPS": 0}, {"WIDTH": 1}, {"COEFF_WIDTH": 1}, {"LANES": 0}, {"M": -1}],
    "iir": [{"N_FF": 0}, {"N_FB": 0}, {"M": -1}, {"COEFF_WIDTH": 1}, {"LANES": 0}, {"WIDTH": 1}],
    "fft": [{"WIDTH": 1}, {"N": 1}, {"N": 6}, {"LANES": 0}, {"LANES": 3}, {"LANES": 16}, {"M": -1}],
    "lms": [{"TAPS": 0}, {"WIDTH": 1}, {"LANES": 0}, {"M": -1}],
    "viterbi_decoder": [{"CODE_K": 1}, {"CODE_n": 0}, {"CODE_k": 2}, {"TB_LEN": 0}, {"M": -1},
                        {"LANES": 0}],
    "vq_ts": [{"BRANCH": 1}, {"BRANCH": 3}, {"CB_SIZE": 1}, {"CB_SIZE": 8, "BRANCH": 4},
              {"LANES": 0}, {"LANES": 3}, {"VEC_DIM": 0}, {"WIDTH": 1}, {"M": -1},
              {"_TREE_NODES": 5}, {"CB_LATENCY": -1}],
}

CASES = [(top, p) for top, ps in ILLEGAL.items() for p in ps]

# SystemVerilog-only syntax that lenient Verilog-2005 front ends (iverilog 12, verilator)
# accept but stricter ones (e.g. iverilog 11) reject.
SV_ONLY = re.compile(r"\b(localparam|parameter)\s+(reg|logic|bit|int|byte|shortint|longint)\b"
                     r"|'[01xzXZ]\b|\b(logic|typedef|struct|interface|unique|priority)\b"
                     r"|\balways_(ff|comb|latch)\b|\+\+|[-+*/|&^]=(?!=)|\$(error|fatal|warning)\b"
                     r"|\bfor\s*\(\s*genvar\b|\bint\b")


def sv_constructs(text):
    """SystemVerilog-only constructs in Verilog source, comments removed."""
    code = re.sub(r"/\*.*?\*/", "", re.sub(r"//[^\n]*", "", text), flags=re.S)
    return [m.group(0) for m in SV_ONLY.finditer(code)]


def sources(filelist):
    f = ROOT / filelist
    return [str((f.parent / line.strip()).resolve()) for line in f.read_text().splitlines()
            if line.strip() and not line.strip().startswith("#")]


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd=ROOT)


def yosys_int(v):
    """chparam cannot parse "-1"; a 32-bit pattern sets the same integer value."""
    return str(v) if v >= 0 else f"32'h{v & 0xFFFFFFFF:08x}"


def case_id(case):
    top, params = case
    return top + "-" + "-".join(f"{k}{v}" for k, v in params.items())


@pytest.mark.parametrize("top", TOPS)
def test_no_systemverilog_constructs(top):
    for f in sources(TOPS[top]):
        assert not sv_constructs(Path(f).read_text()), f


@pytest.mark.parametrize("top", TOPS)
def test_plain_verilog_2005(top):
    """verilator in Verilog-2005 mode: SystemVerilog constructs ($error, '0, logic, ...) fail."""
    if not shutil.which("verilator"):
        pytest.skip("verilator not installed")
    r = run(["verilator", "--lint-only", "--default-language", "1364-2005", "-Wno-fatal",
             "-Werror-NEWERSTD", "--top-module", top, *sources(TOPS[top])])
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("top", TOPS)
def test_defaults_elaborate(top):
    r = run(["iverilog", "-g2005", "-o", "/dev/null", "-s", top, *sources(TOPS[top])])
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("case", CASES, ids=[case_id(c) for c in CASES])
def test_illegal_parameter_fails_iverilog(case):
    top, params = case
    defines = [f"-P{top}.{k}={v}" for k, v in params.items()]
    r = run(["iverilog", "-g2005", "-o", "/dev/null", *defines, "-s", top, *sources(TOPS[top])])
    assert r.returncode != 0, f"{params} elaborated without error"
    assert "ERROR_" in r.stdout + r.stderr, r.stdout + r.stderr


@pytest.mark.skipif(not shutil.which("yosys"), reason="yosys not installed")
@pytest.mark.parametrize("case", CASES, ids=[case_id(c) for c in CASES])
def test_illegal_parameter_fails_yosys(case):
    top, params = case
    sets = " ".join(f"-set {k} {yosys_int(v)}" for k, v in params.items())
    script = (f"read_verilog_file_list -F {TOPS[top]}; chparam {sets} {top}; "
              f"hierarchy -check -top {top}")
    r = run(["yosys", "-q", "-p", script])
    assert r.returncode != 0, f"{params} elaborated without error"
    assert "ERROR_" in r.stdout + r.stderr, r.stdout + r.stderr
