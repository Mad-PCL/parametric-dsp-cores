"""vq_ts with a synchronous codebook (CB_LATENCY > 0).

A small config (CB_SIZE=16, BRANCH=4 -> 2 levels, VEC_DIM=4, WIDTH=8, LANES=2, M=1)
runs random queries against a codebook memory modelled as a CB_LATENCY-deep register
chain enabled by cb_en_out. Indices must match a greedy-descent reference with and
without en gaps, the query must take LEVELS*(BRANCH/LANES + M + CB_LATENCY) cycles,
and a latency mismatch between core and memory must give wrong indices. The dv/uvm
vq_ts suite covers CB_LATENCY=0 bit-exactly. Seconds, no cocotb.
"""
import random
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CB, BRANCH, DIM, W, LANES, M = 16, 4, 4, 8, 2, 1
LEVELS, NODES = 2, BRANCH * (CB - 1) // (BRANCH - 1)
QUERIES = 40

TB = f"""`timescale 1ns/1ps
module tb;
  parameter integer CORE_R = 0, MEM_R = 0, GAPS = 0;
  reg clk = 0, rst = 1, en = 1;
  reg [{DIM * W - 1}:0] vec;
  reg [{DIM * W - 1}:0] cent [0:{NODES + LANES - 1}];
  reg [{DIM * W - 1}:0] q [0:{QUERIES - 1}];
  wire [3:0] idx; wire valid, cb_en; wire [{LANES * DIM * W - 1}:0] cb_data, word;
  wire [{(NODES - 1).bit_length() - 1}:0] addr;
  integer k, cyc, f, seed;
  vq_ts #(.CB_SIZE({CB}), .VEC_DIM({DIM}), .WIDTH({W}), .BRANCH({BRANCH}), .LANES({LANES}),
          .M({M}), .CB_LATENCY(CORE_R))
    dut(.clk(clk), .rst(rst), .en(en), .vec_in(vec), .index_out(idx), .index_valid_out(valid),
        .cb_data_in(cb_data), .cb_addr_out(addr), .cb_en_out(cb_en));
  genvar l;
  generate
    for (l = 0; l < {LANES}; l = l + 1) begin : g_word
      assign word[l*{DIM * W} +: {DIM * W}] = cent[addr + l];
    end
    if (MEM_R == 0) begin : g_async
      assign cb_data = word;
    end else begin : g_sync
      reg [{LANES * DIM * W - 1}:0] mem [0:MEM_R-1];
      integer i;
      always @(posedge clk) if (cb_en) begin
        mem[0] <= word;
        for (i = 1; i < MEM_R; i = i + 1) mem[i] <= mem[i-1];
      end
      assign cb_data = mem[MEM_R-1];
    end
  endgenerate
  always #5 clk = ~clk;
  initial begin
    $readmemh("cent.hex", cent); $readmemh("q.hex", q); f = $fopen("out.txt", "w"); seed = 7;
    for (k = 0; k < {QUERIES}; k = k + 1) begin
      rst = 1; en = 1; vec = q[k]; @(posedge clk); @(posedge clk); #1 rst = 0; cyc = 0;
      while (!valid) begin
        if (GAPS != 0) en = ($random(seed) % 3) != 0;
        @(posedge clk); #1 cyc = cyc + 1;
        if (cyc > 500) begin $display("HANG"); $finish; end
      end
      $fdisplay(f, "%0d %0d", idx, cyc);
    end
    $fclose(f); $finish;
  end
endmodule
"""


def pack(vec):
    return sum((v & ((1 << W) - 1)) << (d * W) for d, v in enumerate(vec))


def greedy(cent, query):
    path, base = 0, 0
    for level in range(LEVELS):
        cands = [base + path * BRANCH + j for j in range(BRANCH)]
        dist = [sum((a - b) ** 2 for a, b in zip(cent[c], query)) for c in cands]
        path = path * BRANCH + dist.index(min(dist))  # lowest index wins ties
        base += BRANCH ** (level + 1)
    return path


@pytest.fixture(scope="module")
def bench(tmp_path_factory):
    d = tmp_path_factory.mktemp("vq_ts_cb_latency")
    rng = random.Random(11)
    cent = [[rng.randint(-128, 127) for _ in range(DIM)] for _ in range(NODES)]
    queries = [[rng.randint(-128, 127) for _ in range(DIM)] for _ in range(QUERIES)]
    (d / "cent.hex").write_text("\n".join(f"{pack(c):08x}" for c in cent + [[0] * DIM] * LANES))
    (d / "q.hex").write_text("\n".join(f"{pack(q):08x}" for q in queries))
    (d / "tb.v").write_text(TB)
    f = ROOT / "rtl/vq/sources_vq_ts.f"
    srcs = [str((f.parent / s.strip()).resolve()) for s in f.read_text().splitlines() if s.strip()]

    def run(core_r, mem_r, gaps):
        subprocess.run(["iverilog", "-g2005", f"-Ptb.CORE_R={core_r}", f"-Ptb.MEM_R={mem_r}",
                        f"-Ptb.GAPS={gaps}", "-o", "tb.vvp", "-s", "tb", "tb.v", *srcs],
                       cwd=d, check=True, capture_output=True)
        out = subprocess.run(["vvp", "-n", "tb.vvp"], cwd=d, capture_output=True, text=True)
        assert "HANG" not in out.stdout
        rows = [tuple(map(int, line.split())) for line in (d / "out.txt").read_text().split("\n") if line]
        return [r[0] for r in rows], [r[1] for r in rows]

    return run, [greedy(cent, q) for q in queries]


@pytest.mark.parametrize("latency", [0, 1, 2])
@pytest.mark.parametrize("gaps", [0, 1])
def test_matching_latency_gives_greedy_indices(bench, latency, gaps):
    run, expected = bench
    indices, cycles = run(latency, latency, gaps)
    assert indices == expected
    if not gaps:
        assert set(cycles) == {LEVELS * (BRANCH // LANES + M + latency)}


def test_latency_mismatch_gives_wrong_indices(bench):
    run, expected = bench
    for core_r, mem_r in ((0, 1), (1, 0), (1, 2)):
        indices, _ = run(core_r, mem_r, 0)
        assert indices != expected, (core_r, mem_r)
