"""vq_ts pyuvm tests; one cocotb entry per generic vq uvm test (all run in every case sim)."""
import os
import random

import cocotb
from kit.agents.block_types import BlockCfg
from kit.agents.rom_responder import RomResponder
from kit.block_test import run_uvm
from kit.tb_cfg import TbCfg
from kit.vq_codebook import make_codebook, nearest
from kit.vq_scan import ScanLog
from kit.vq_tests import (VqChurnTest, VqClusteredTest, VqEnTest, VqExactTest,
                          VqExtremeTest, VqRandomTest, VqResetTest, VqTest, VqTieTest)
from vq_ts_ref import TsCore, VqTsRef, make_tree


class VqSeparatedTest(VqTest):
    """Evenly spaced leaves: every centroid is its subtree midpoint, so the greedy descent is a
    binary search and must reach the numpy nearest leaf (exact copies: that very leaf)."""

    CODEBOOK = "separated"

    async def stimulus(self):
        core, p = self.cfg.core, self.cfg.params
        span = (1 << p["width"]) // p["cb"]
        rng = random.Random(f"{self.cfg.seed}:separated")
        if span < 8:
            return
        for target in sorted({0, p["cb"] // 2, p["cb"] - 1}):
            idx = await self.scan_checked(core.row(target))
            assert idx[0] == target, f"exact copy of leaf {target} reached leaf {idx[0]}"
        for _ in range(max(6, self.cfg.items // 10)):
            target = rng.randrange(p["cb"])
            query = list(core.leaves[target])
            query[0] += rng.randint(-(span // 4), span // 4)
            idx = await self.scan_checked(query)
            tied, dist = nearest(query, core.leaves)
            assert idx[0] in tied, (f"descent reached leaf {idx[0]} (distance {dist[idx[0]]}), "
                                    f"nearest is {tied[0]} at {dist[tied[0]]}")


def build_cfg(dut, kind):
    cb, dim, width, branch, lanes, m = (int(getattr(dut, n).value) for n in (
        "CB_SIZE", "VEC_DIM", "WIDTH", "BRANCH", "LANES", "M"))
    idx_w = (cb - 1).bit_length()
    nodes = branch * (cb - 1) // (branch - 1)
    rng = random.Random(f"{os.environ['UVM_SEED']}:vq_ts:{kind}")
    leaves = make_codebook(kind, cb, dim, width, rng)
    p = dict(cb=cb, dim=dim, width=width, branch=branch, lanes=lanes, m=m)
    tree = make_tree(p, leaves)
    block = BlockCfg(dim, width, data_in="vec_in",
                     outs=(("index_out", 1, idx_w, False), ("index_valid_out", 1, 1, False),
                           ("cb_addr_out", 1, (nodes - 1).bit_length(), False)))
    core = TsCore(p, leaves, tree)
    cfg = TbCfg(dut, block, lambda: VqTsRef(p, tree), [ScanLog], params=p,
                components=[RomResponder])
    cfg.core = core
    cfg.rom = ("cb_addr_out", "cb_data_in", core.rom)
    return cfg


def make_test(name, cls):
    @cocotb.test(name=name)
    async def entry(dut):
        await run_uvm(build_cfg(dut, cls.CODEBOOK), cls)
    return entry


vq_ts_random = make_test("vq_ts_random", VqRandomTest)
vq_ts_exact = make_test("vq_ts_exact", VqExactTest)
vq_ts_tie = make_test("vq_ts_tie", VqTieTest)
vq_ts_extreme = make_test("vq_ts_extreme", VqExtremeTest)
vq_ts_clustered = make_test("vq_ts_clustered", VqClusteredTest)
vq_ts_en = make_test("vq_ts_en", VqEnTest)
vq_ts_reset = make_test("vq_ts_reset", VqResetTest)
vq_ts_churn = make_test("vq_ts_churn", VqChurnTest)
vq_ts_separated = make_test("vq_ts_separated", VqSeparatedTest)
