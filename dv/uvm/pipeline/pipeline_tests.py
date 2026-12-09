"""pyuvm tests for rtl/common/pipeline.v: the kit's smallest regression."""
import cocotb
from kit.agents.block_types import BlockCfg
from kit.block_test import BlockTest, run_uvm
from kit.seq_lib import CornerSeq, EnPatternSeq, RandomSeq, ResetMidSeq
from kit.tb_cfg import TbCfg
from pipeline_ref import PipeRef


class PipeTest(BlockTest):
    async def stimulus(self):
        c = self.cfg
        await self.run_seq(RandomSeq(c))
        await self.run_seq(CornerSeq(c))
        await self.run_seq(EnPatternSeq(c, "burst"))
        await self.run_seq(EnPatternSeq(c, "stall", count=c.items // 2))
        await self.run_seq(ResetMidSeq(c, count=c.items // 2))


@cocotb.test()
async def pipeline_uvm(dut):
    delay, width = int(dut.DELAY.value), int(dut.WIDTH.value)
    cfg = TbCfg(dut, BlockCfg(1, width), lambda: PipeRef(delay), [],
                params=dict(DELAY=delay, WIDTH=width))
    await run_uvm(cfg, PipeTest)
