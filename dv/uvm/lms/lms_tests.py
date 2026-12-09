"""LMS pyuvm tests; one cocotb entry per uvm test (all run in every case sim)."""
import cocotb
from kit.agents.block_types import BlockCfg
from kit.block_test import BlockTest, run_uvm
from kit.seq_lib import (CORNERS, EXTREME, FULL, QUARTER, SMALL, CornerSeq, EnPatternSeq,
                         ImpulseSeq, RandomSeq, ResetMidSeq, ResetSeq, SaturateSeq)
from kit.tb_cfg import TbCfg
from lms_err_log import LmsErrLog
from lms_ref import LmsRef
from lms_seq import ConstSeq, LmsStim


class LmsTest(BlockTest):
    def fill(self):
        p = self.cfg.params
        return p["taps"] + p["lanes"] + p["m"] + 24

    def stim(self, mode=None, mu=None, const=None):
        self.cfg.stim.set(mode, mu, const)


class LmsRandomTest(LmsTest):
    async def stimulus(self):
        c = self.cfg
        for mode, mu in (("random", "small"), ("sysid", "mid"), ("random", "mixed"),
                         ("follow", "big"), ("invert", "mid"), ("random", "random")):
            self.stim(mode, mu)
            await self.run_seq(RandomSeq(c, c.items // 2))
        self.stim("sysid", "small")
        await self.run_seq(RandomSeq(c, c.items // 2, SMALL))
        await self.run_seq(RandomSeq(c, c.items // 2, FULL))


class LmsCornerTest(LmsTest):
    async def stimulus(self):
        c = self.cfg
        for mu in ("max", "min", "zero", "mid"):
            self.stim("random", mu)
            await self.run_seq(CornerSeq(c, reps=1))
        self.stim("follow", "mixed")
        await self.run_seq(RandomSeq(c, c.items, CORNERS))


class LmsSaturateTest(LmsTest):
    """Train to a full-scale target (output flags), then flip the target (error flags)."""

    async def stimulus(self):
        c, p = self.cfg, self.cfg.params
        hi, lo = (1 << (p["width"] - 1)) - 1, -(1 << (p["width"] - 1))
        big = int(0.9 * (1 << (p["width"] - 1)))
        for x, d_train, d_flip in ((hi, hi, lo), (hi, lo, hi), (lo, hi, lo)):
            await self.run_seq(ResetSeq(c))
            await self.run_seq(ConstSeq(c, x, d_train, big, self.fill()))
            await self.run_seq(ConstSeq(c, 0, d_flip, big, 4))
            await self.run_seq(ConstSeq(c, x, d_flip, big, 4))
        self.stim("follow", "big")
        await self.run_seq(SaturateSeq(c, self.fill()))
        self.stim("invert", "max")
        await self.run_seq(RandomSeq(c, c.items, EXTREME))


class LmsEnTest(LmsTest):
    async def stimulus(self):
        c = self.cfg
        self.stim("sysid", "mid")
        for kind in ("duty", "burst", "stall", "gaps"):
            await self.run_seq(EnPatternSeq(c, kind, c.items))


class LmsResetTest(LmsTest):
    async def stimulus(self):
        c = self.cfg
        self.stim("sysid", "mid")
        await self.run_seq(RandomSeq(c, self.fill()))
        await self.run_seq(ResetMidSeq(c))
        self.stim("random", "mixed")
        await self.run_seq(EnPatternSeq(c, "stall", c.items // 2))
        await self.run_seq(ResetMidSeq(c, c.items // 2))


class LmsAdaptTest(LmsTest):
    """mu = 0 never moves the weights off zero; a hidden system is identified otherwise."""

    async def stimulus(self):
        c, p = self.cfg, self.cfg.params
        log = self.env.sub(LmsErrLog)
        self.stim("sysid", "zero")
        await self.run_seq(ResetSeq(c))
        await self.run_seq(RandomSeq(c, c.items, SMALL))
        assert log.out and not any(log.out), "data_out must stay zero while mu is 0"
        self.stim("sysid", "mid")
        await self.run_seq(ResetSeq(c))
        await self.run_seq(RandomSeq(c, 4 * c.items, QUARTER))
        if p["convergent"]:
            fifth = len(log.err) // 5
            front, back = sum(log.err[:fifth]) / fifth, sum(log.err[-fifth:]) / fifth
            assert back < front, f"no convergence: mean |error| {front:.2f} -> {back:.2f}"


class LmsLaneTest(LmsTest):
    """With zero weights an impulse gives no output; adaptation reaches every lane later."""

    async def stimulus(self):
        c, p = self.cfg, self.cfg.params
        log = self.env.sub(LmsErrLog)
        hi = (1 << (p["width"] - 1)) - 1
        half = 1 << (p["width"] - 2)
        self.stim("follow", "mid")
        for lane in sorted({0, p["lanes"] - 1}):
            await self.run_seq(ResetSeq(c))
            await self.run_seq(ImpulseSeq(c, hi, self.fill(), lane))
            assert not any(log.out[:3 * p["lanes"]]), "weights are zero: no output yet"
        await self.run_seq(ResetSeq(c))
        await self.run_seq(ConstSeq(c, half, half, half, self.fill()))


def build_cfg(dut):
    taps, width, lanes, m = (int(getattr(dut, n).value) for n in ("TAPS", "WIDTH", "LANES", "M"))
    flags = ("ovf_pos_out", "ovf_neg_out", "error_ovf_pos_out", "error_ovf_neg_out")
    block = BlockCfg(lanes, width,
                     extra_ins=(("desired_in", lanes, width, True), ("mu", 1, width, True)),
                     outs=(("data_out", lanes, width, True),) +
                     tuple((f, lanes, 1, False) for f in flags))
    params = dict(taps=taps, width=width, lanes=lanes, m=m,
                  convergent=width >= 12 and taps <= 8 and m <= 3)
    stim = LmsStim(width, taps)
    cfg = TbCfg(dut, block, lambda: LmsRef(taps, width, lanes, m), [LmsErrLog],
                params=params, extra_fn=stim)
    cfg.stim = stim
    cfg.items = max(40, cfg.items * 4 // (3 + lanes))
    return cfg


def make_test(name, cls):
    @cocotb.test(name=name)
    async def entry(dut):
        await run_uvm(build_cfg(dut), cls)
    return entry


lms_random = make_test("lms_random", LmsRandomTest)
lms_corners = make_test("lms_corners", LmsCornerTest)
lms_saturate = make_test("lms_saturate", LmsSaturateTest)
lms_en = make_test("lms_en", LmsEnTest)
lms_reset = make_test("lms_reset", LmsResetTest)
lms_adapt = make_test("lms_adapt", LmsAdaptTest)
lms_lane = make_test("lms_lane", LmsLaneTest)
