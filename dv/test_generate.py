"""scripts/generate.py: plain-Verilog output that is the same circuit the sweeps benchmark."""
import re
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import generate  # noqa: E402
import sweeps  # noqa: E402
from test_rtl_params import sv_constructs  # noqa: E402


def sweep_points(module):
    cfg = replace(sweeps.MODULES[module], name=module)
    return [c for c in sweeps.selected_combos(cfg) if not sweeps.illegal_reason(cfg, c)]


def gen_overrides(module, combo):
    n, m, lanes, width = combo
    o = {generate.SIZE_KNOB[module]: n, "M": m, "LANES": lanes}
    if "WIDTH" in generate.GEN_PARAMS[module]:
        o["WIDTH"] = width
    return o


def sweep_chparams(module, combo):
    return dict(kv.split("=", 1) for kv in sweeps.build_chparams(*combo, sweeps.MODULES[module]).split(";"))


@pytest.mark.parametrize("width", range(2, 25))
def test_pack_literal_round_trips(width):
    values = [-(1 << (width - 1)), (1 << (width - 1)) - 1, 0, -1, 1, 3]
    lit = sweeps.pack_literal(values, width)
    bits, digits = lit.split("'h")
    assert int(bits) == width * len(values) and len(digits) == (int(bits) + 3) // 4
    packed = int(digits, 16)
    mask = (1 << width) - 1
    got = [(packed >> (i * width)) & mask for i in range(len(values))]
    assert got == [v & mask for v in values]


@pytest.mark.parametrize("module", generate.GEN_PARAMS)
def test_sweep_points_get_the_sweep_parameters(module):
    """With defaults, every legal sweep point gets exactly sweeps.py's chparam values (the
    generator also pins CODE_n/CODE_k, which the sweep leaves at their RTL defaults)."""
    for combo in sweep_points(module):
        got, _ = generate.rtl_params(module, generate.resolve(module, gen_overrides(module, combo)))
        want = sweep_chparams(module, combo)
        assert {k: got[k] for k in want} == want, combo
        assert {k: v for k, v in got.items() if k not in want} in (
            {}, {"CODE_n": "2", "CODE_k": "1"}, {"CB_LATENCY": "0"})


SAME_CIRCUIT = [("fir", (4, 1, 2, 8)), ("fir", (16, 0, 4, 8)), ("iir", (4, 2, 1, 8)),
                pytest.param("iir", (16, 0, 4, 8), marks=pytest.mark.slow),  # ~7 min
                ("fft", (16, 1, 2, 8)), ("fft", (8, 0, 1, 8)), ("lms", (4, 1, 2, 8)),
                ("viterbi", (3, 1, 4, 8)), ("viterbi", (4, 0, 1, 8)), ("vq_ts", (4, 1, 2, 8))]
PREP = "hierarchy -top {t}; proc; flatten; opt_clean; rename {t} {n}; design -stash {n}"


def equivalent(module, combo, generated, tmp_path):
    """yosys formal equivalence of a generated file (top `dut`) and the original sources
    with sweeps.py's parameter values for `combo`, i.e. that sweep point's circuit."""
    cfg = sweeps.MODULES[module]
    f = tmp_path / "dut.v"
    f.write_text(generated)
    sets = " ".join(f"-set {k} {v}" for k, v in sweep_chparams(module, combo).items())
    script = "; ".join([
        f"read_verilog_file_list -F {cfg.file_list}", f"chparam {sets} {cfg.top_module}",
        PREP.format(t=cfg.top_module, n="gold"), f"read_verilog {f}", PREP.format(t="dut", n="gate"),
        "design -copy-from gold -as gold gold", "design -copy-from gate -as gate gate",
        "equiv_make gold gate equiv", "hierarchy -top equiv", "equiv_simple -seq 2",
        "equiv_induct -seq 2", "equiv_status -assert"])
    r = subprocess.run(["yosys", "-q", "-p", script], cwd=ROOT, capture_output=True, text=True,
                       timeout=1800)
    return r.returncode == 0


NEEDS_YOSYS = pytest.mark.skipif(not shutil.which("yosys"), reason="yosys not installed")


@NEEDS_YOSYS
@pytest.mark.parametrize("module,combo", SAME_CIRCUIT)
def test_generated_file_is_the_benchmarked_circuit(module, combo, tmp_path):
    """Gate counts differ by a few cells between the two (yosys lowering depends on read
    order and names), so this is a formal equivalence check instead."""
    _, text, _ = generate.generate_one(module, gen_overrides(module, combo), name="dut")
    assert equivalent(module, combo, text, tmp_path)


@NEEDS_YOSYS
def test_equivalence_check_detects_a_different_circuit(tmp_path):
    combo = (4, 1, 2, 8)
    _, text, _ = generate.generate_one("fir", gen_overrides("fir", combo), coeffs=[[0.5, -0.25, 0.125, 0.0625]],
                                       name="dut")
    assert not equivalent("fir", combo, text, tmp_path)


@pytest.mark.parametrize("module", generate.GEN_PARAMS)
def test_output_is_plain_verilog(module, tmp_path):
    _, text, _ = generate.generate_one(module, {}, name="dut")
    assert not re.search(r"MUT_|\$error|\$finish", text)
    assert not sv_constructs(text)
    f = tmp_path / "dut.v"
    f.write_text(text)
    r = subprocess.run(["iverilog", "-g2005", "-o", "/dev/null", "-s", "dut", str(f)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    if shutil.which("verilator"):
        r = subprocess.run(["verilator", "--lint-only", "--default-language", "1364-2005",
                            "-Wno-fatal", "-Werror-NEWERSTD", "--top-module", "dut", str(f)],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr


def test_two_generated_files_read_together(tmp_path):
    files = []
    for name, overrides in (("fir_a", {"TAPS": 4}), ("fir_b", {"TAPS": 8, "LANES": 2})):
        files.append(tmp_path / f"{name}.v")
        files[-1].write_text(generate.generate_one("fir", overrides, name=name)[1])
    top = tmp_path / "top.v"
    top.write_text("module top(input clk, input rst, input en, input [7:0] a, input [15:0] b,"
                   " output [7:0] ya, output [15:0] yb);\n"
                   "  fir_a ua(.clk(clk), .rst(rst), .en(en), .data_in(a), .data_out(ya));\n"
                   "  fir_b ub(.clk(clk), .rst(rst), .en(en), .data_in(b), .data_out(yb));\n"
                   "endmodule\n")
    r = subprocess.run(["iverilog", "-g2005", "-o", "/dev/null", "-s", "top", *map(str, files),
                        str(top)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def cli(tmp_path, *args):
    return subprocess.run([sys.executable, str(ROOT / "scripts/generate.py"), *args],
                          cwd=tmp_path, capture_output=True, text=True)


def test_cli_rejects_illegal_parameters_and_writes_nothing(tmp_path):
    for args, msg in ((["fft", "N=12"], "power of two"), (["viterbi", "CODE_K=5", "CODE_n=3"], "--poly"),
                      (["fir", "TAPZ=3"], "unknown parameter"), (["vq_ts", "LANES=3"], "divide BRANCH"),
                      (["iir", "N=16", "M=16"], None)):
        r = cli(tmp_path, *args)
        if msg is None:  # the sweep's base filter fits every look-ahead factor it uses
            assert r.returncode == 0, r.stderr
            continue
        assert r.returncode == 2 and msg in r.stderr, (args, r.stderr)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["iir_n16_width8_coeff_width8_lanes1_m16.v"]


def test_cli_coefficient_files_and_poly(tmp_path):
    (tmp_path / "fir.txt").write_text("# moving average\n0.25, 0.25\n0.25 0.25\n")
    r = cli(tmp_path, "fir", "--coeffs", "fir.txt", "--name", "avg4", "-o", "avg4.v")
    assert r.returncode == 0, r.stderr
    assert "COEFFS = 32'h20202020" in (tmp_path / "avg4.v").read_text()
    r = cli(tmp_path, "fir", "TAPS=8", "--coeffs", "fir.txt")
    assert r.returncode == 2 and "TAPS=8" in r.stderr
    # iir --coeffs is scipy's (b, a); the core adds its feedback, so a_rtl = -a[1:]
    (tmp_path / "iir.txt").write_text("0.2 0.4 0.2\n1 -0.5 0.3\n")
    r = cli(tmp_path, "iir", "--coeffs", "iir.txt", "-o", "iir.v")
    assert r.returncode == 0, r.stderr
    text = (tmp_path / "iir.v").read_text()
    assert "COEFFS_FB = 16'hda40" in text  # [+0.5, -0.3] at 8 bits: 0x40, 0xda
    assert "N=" not in text.split("Parameters:")[1].split("\n")[0]
    (tmp_path / "bw.txt").write_text("0.0675 0.135 0.0675\n1 -1.143 0.4128\n")  # butter(2, 0.2)
    r = cli(tmp_path, "iir", "--coeffs", "bw.txt")
    assert r.returncode == 2 and "outside [-1, 1)" in r.stderr and "cannot be represented" in r.stderr
    r = cli(tmp_path, "iir", "N=4", "--coeffs", "iir.txt")
    assert r.returncode == 2 and "drop N" in r.stderr
    r = cli(tmp_path, "viterbi", "CODE_K=5", "CODE_n=3", "TB_LEN=25", "--poly", "25,33,37", "-o", "v.v")
    assert r.returncode == 0, r.stderr
    assert "POLY = 15'b111111101110101" in (tmp_path / "v.v").read_text()
    r = cli(tmp_path, "viterbi", "CODE_K=7", "TB_LEN=16", "-o", "w.v")
    assert r.returncode == 0 and "5*CODE_K" in r.stderr
    assert "WARNING: TB_LEN=16" in (tmp_path / "w.v").read_text()


def test_cli_sweep_writes_every_legal_point(tmp_path):
    r = cli(tmp_path, "fft", "--sweep", "-o", "fft")
    assert r.returncode == 0, r.stderr
    written = sorted(p.name for p in (tmp_path / "fft").glob("*.v"))
    assert len(written) == len(sweep_points("fft"))
    assert (tmp_path / "fft" / "index.csv").read_text().count("\n") == len(written) + 1


def test_cli_reports_defaults_and_placeholders(tmp_path):
    r = cli(tmp_path, "fir", "TAPS=32")
    assert r.returncode == 0
    assert "fir: TAPS=32 WIDTH=8" in r.stderr and "defaults: WIDTH, COEFF_WIDTH, LANES, M" in r.stderr
    assert "placeholder coefficients" in r.stderr
    r = cli(tmp_path, "iir", "N=2", "M=3")
    assert "look-ahead P=4" in r.stderr and "N_FF=" in r.stderr


def test_helper_modules_do_not_collide_with_user_modules(tmp_path):
    f = tmp_path / "myfir.v"
    f.write_text(generate.generate_one("fir", {"TAPS": 4}, name="myfir")[1])
    assert not re.search(r"^\s*module\s+(pipeline|mac|delay_line|q_sat|q_round)\b", f.read_text(), re.M)
    user = tmp_path / "user.v"
    user.write_text("module pipeline(input clk, input [3:0] d, output reg [3:0] q);\n"
                    "  always @(posedge clk) q <= d;\nendmodule\n"
                    "module mac(input a, output b); assign b = a; endmodule\n"
                    "module top(input clk, input rst, input en, input [7:0] x, output [7:0] y,\n"
                    "           input [3:0] d, output [3:0] q, input a, output b);\n"
                    "  pipeline p(.clk(clk), .d(d), .q(q));\n  mac m(.a(a), .b(b));\n"
                    "  myfir u(.clk(clk), .rst(rst), .en(en), .data_in(x), .data_out(y));\nendmodule\n")
    r = subprocess.run(["iverilog", "-g2005", "-o", "/dev/null", "-s", "top", str(user), str(f)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
