"""mac pyuvm tests; one cocotb entry per uvm test (all run in every case sim)."""
import cocotb
from kit.agents.block_types import BlockCfg
from kit.block_test import BlockTest, run_uvm
from kit.seq_lib import CORNERS, FULL, SMALL, CornerSeq, RampSeq, RandomSeq, SaturateSeq
from kit.tb_cfg import TbCfg
from mac_ref import MacRef
from mac_seq import MacStim


class MacTest(BlockTest):
    def stim(self, mode):
        self.cfg.stim.set(mode)


class MacRandomTest(MacTest):
    async def stimulus(self):
        c = self.cfg
        for mode in ("random", "small", "extreme"):
            self.stim(mode)
            await self.run_seq(RandomSeq(c))
        self.stim("random")
        await self.run_seq(RandomSeq(c, c.items, FULL))
        await self.run_seq(RandomSeq(c, c.items, SMALL))


class MacCornerTest(MacTest):
    """Full-scale data times full-scale weights, all sign combinations: the output width."""

    async def stimulus(self):
        c, p = self.cfg, self.cfg.params
        for mode in ("min", "max", "extreme", "zero"):
            self.stim(mode)
            await self.run_seq(CornerSeq(c, reps=1))
            await self.run_seq(SaturateSeq(c, p["length"] + 2))
        self.stim("extreme")
        await self.run_seq(RandomSeq(c, c.items, CORNERS))


class MacTapTest(MacTest):
    """A single full-scale weight walks over the taps: output lane g shows data[g + tap]."""

    async def stimulus(self):
        c, p = self.cfg, self.cfg.params
        self.stim("onehot")
        await self.run_seq(RampSeq(c, 2 * p["length"] + 2))
        await self.run_seq(RandomSeq(c, c.items))


def build_cfg(dut):
    lanes, length, width, ww = (int(getattr(dut, n).value) for n in (
        "LANES", "LENGTH", "WIDTH", "WEIGHT_WIDTH"))
    out_w = width + ww + (length - 1).bit_length()
    block = BlockCfg(lanes + length - 1, width, en=None, rst=None, clk=None,
                     extra_ins=(("weights", length, ww, True),),
                     outs=(("data_out", lanes, out_w, True),))
    params = dict(lanes=lanes, length=length, width=width, ww=ww)
    stim = MacStim(length, ww)
    cfg = TbCfg(dut, block, lambda: MacRef(lanes, length, width), [], params=params,
                extra_fn=stim)
    cfg.stim = stim
    cfg.items = max(40, cfg.items * 4 // (3 + lanes))
    return cfg


def make_test(name, cls):
    @cocotb.test(name=name)
    async def entry(dut):
        await run_uvm(build_cfg(dut), cls)
    return entry


mac_random = make_test("mac_random", MacRandomTest)
mac_corners = make_test("mac_corners", MacCornerTest)
mac_taps = make_test("mac_taps", MacTapTest)
