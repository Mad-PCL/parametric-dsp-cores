"""delay_line pyuvm tests; one cocotb entry per uvm test (all run in every case sim)."""
import cocotb
from delay_line_log import DelayLineLog
from delay_line_ref import DelayLineRef
from kit.agents.block_types import BlockCfg
from kit.block_test import BlockTest, run_uvm
from kit.seq_lib import (CORNERS, FULL, SMALL, CornerSeq, EnPatternSeq, ImpulseSeq, RampSeq,
                         RandomSeq, ResetMidSeq, ResetSeq)
from kit.tb_cfg import TbCfg


class DelayLineTest(BlockTest):
    def fill(self):
        p = self.cfg.params
        return p["depth"] + p["lanes"] + 4


class DlRandomTest(DelayLineTest):
    async def stimulus(self):
        c = self.cfg
        await self.run_seq(RandomSeq(c))
        await self.run_seq(RandomSeq(c, c.items // 2, FULL))
        await self.run_seq(RandomSeq(c, c.items // 2, SMALL))
        await self.run_seq(RampSeq(c, self.fill() * 2))


class DlCornerTest(DelayLineTest):
    async def stimulus(self):
        c = self.cfg
        await self.run_seq(CornerSeq(c))
        await self.run_seq(RandomSeq(c, c.items, CORNERS))


class DlImpulseTest(DelayLineTest):
    """An impulse walks through the window one lane group per cycle and falls off the end."""

    async def stimulus(self):
        c, p = self.cfg, self.cfg.params
        hi = (1 << (p["width"] - 1)) - 1
        for lane in sorted({0, p["lanes"] - 1}):
            await self.run_seq(ResetSeq(c))
            await self.run_seq(ImpulseSeq(c, hi, self.fill() + p["depth"], lane))


class DlEnTest(DelayLineTest):
    async def stimulus(self):
        c = self.cfg
        for kind in ("duty", "burst", "stall", "gaps"):
            await self.run_seq(EnPatternSeq(c, kind, c.items))


class DlResetTest(DelayLineTest):
    async def stimulus(self):
        c = self.cfg
        await self.run_seq(RandomSeq(c, self.fill()))
        await self.run_seq(ResetMidSeq(c))
        await self.run_seq(EnPatternSeq(c, "stall", c.items // 2))
        await self.run_seq(ResetMidSeq(c, c.items // 2))
        log = self.env.sub(DelayLineLog)
        assert log.checked > 0


def build_cfg(dut):
    width, depth, lanes = (int(getattr(dut, n).value) for n in ("WIDTH", "DEPTH", "LANES"))
    block = BlockCfg(lanes, width, outs=(("data_out", depth + lanes - 1, width, True),))
    params = dict(width=width, depth=depth, lanes=lanes)
    cfg = TbCfg(dut, block, lambda: DelayLineRef(depth, width, lanes),
                [DelayLineLog], params=params)
    cfg.items = max(40, cfg.items * 4 // (3 + lanes))
    return cfg


def make_test(name, cls):
    @cocotb.test(name=name)
    async def entry(dut):
        await run_uvm(build_cfg(dut), cls)
    return entry


delay_line_random = make_test("delay_line_random", DlRandomTest)
delay_line_corners = make_test("delay_line_corners", DlCornerTest)
delay_line_impulse = make_test("delay_line_impulse", DlImpulseTest)
delay_line_en = make_test("delay_line_en", DlEnTest)
delay_line_reset = make_test("delay_line_reset", DlResetTest)
