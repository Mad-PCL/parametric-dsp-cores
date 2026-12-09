"""FFT pyuvm tests; one cocotb entry per uvm test (all run in every case sim)."""
import cocotb
from fft_ref import FftRef, is_ideal
from fft_seq import FrameSeq
from fft_stream_log import FftStreamLog
from kit.agents.block_types import BlockCfg, unpack
from kit.block_test import BlockTest, run_uvm
from kit.seq_lib import (CORNERS, FULL, MIXED, SMALL, CornerSeq, RandomSeq, ResetMidSeq,
                         ResetSeq, SaturateSeq)
from kit.tb_cfg import TbCfg


class FftTest(BlockTest):
    def frames(self):
        p = self.cfg.params
        return max(2, min(4, self.cfg.items // (p["n"] // p["lanes"]) // 2))

    def cycles(self):
        p = self.cfg.params
        return p["n"] // p["lanes"] + p["m"] * 6 + 4

    def checked(self):
        log = self.env.sub(FftStreamLog)
        if self.cfg.params["ideal"]:
            assert log.checked > 0, "no frame was compared with numpy"
        return log


class FftRandomTest(FftTest):
    async def stimulus(self):
        c = self.cfg
        await self.run_seq(FrameSeq(c, "random", self.frames()))
        await self.run_seq(FrameSeq(c, "ramp", 2, idle=False))
        await self.run_seq(RandomSeq(c, c.items, MIXED))
        await self.run_seq(RandomSeq(c, c.items // 2, SMALL))
        await self.run_seq(ResetSeq(c))
        await self.run_seq(FrameSeq(c, "random", self.frames(), drain=True))
        self.checked()


class FftImpulseTest(FftTest):
    """An impulse at position k transforms to a unit-modulus line (flat magnitude)."""

    async def stimulus(self):
        c, n = self.cfg, self.cfg.params["n"]
        for pos in sorted({0, 1 % n, n // 2, n - 1}):
            await self.run_seq(ResetSeq(c))
            await self.run_seq(FrameSeq(c, "impulse", 2, pos=pos, drain=True))
        self.checked()


class FftToneTest(FftTest):
    """DC, Nyquist and single-tone frames land in one bin (checked by numpy per frame)."""

    async def stimulus(self):
        c, n = self.cfg, self.cfg.params["n"]
        await self.run_seq(ResetSeq(c))
        await self.run_seq(FrameSeq(c, "dc", 2))
        await self.run_seq(FrameSeq(c, "nyquist", 2, idle=False))
        for b in sorted({1 % n, 3 % n, n - 1}):
            await self.run_seq(FrameSeq(c, "tone", 2, idle=False, bin_=b))
        await self.run_seq(FrameSeq(c, "zero", 1, idle=False, drain=True))
        self.checked()


class FftBackToBackTest(FftTest):
    """Many frames with no gap: the feedback buffers hold one frame while the next enters."""

    async def stimulus(self):
        c = self.cfg
        await self.run_seq(ResetSeq(c))
        await self.run_seq(FrameSeq(c, "random", self.frames() + 2))
        await self.run_seq(FrameSeq(c, "tone", 2, idle=False, bin_=1 % self.cfg.params["n"]))
        await self.run_seq(FrameSeq(c, "random", 2, idle=False, drain=True))
        self.checked()


class FftFullScaleTest(FftTest):
    """Full-scale data. Frames inside the full-scale circle are also judged against numpy;
    corner samples (re and im both near full scale) clip in the twiddle multiplier by design."""

    async def stimulus(self):
        c = self.cfg
        await self.run_seq(CornerSeq(c))
        await self.run_seq(SaturateSeq(c, self.cycles()))
        await self.run_seq(FrameSeq(c, "full", self.frames()))
        await self.run_seq(RandomSeq(c, c.items, CORNERS))
        await self.run_seq(RandomSeq(c, c.items // 2, FULL))


class FftResetTest(FftTest):
    """Resets at random points (1..4 cycles), then aligned frames must be exact again."""

    async def stimulus(self):
        c = self.cfg
        await self.run_seq(FrameSeq(c, "random", 1))
        await self.run_seq(ResetMidSeq(c))
        await self.run_seq(ResetSeq(c))
        await self.run_seq(FrameSeq(c, "random", self.frames()))
        await self.run_seq(ResetMidSeq(c, c.items // 2))
        await self.run_seq(ResetSeq(c, 3))
        await self.run_seq(FrameSeq(c, "tone", 2, bin_=1 % self.cfg.params["n"], drain=True))
        self.checked()


def build_cfg(dut):
    n, width, lanes, m = (int(getattr(dut, k).value) for k in ("N", "WIDTH", "LANES", "M"))
    tw = unpack(int(dut.TWIDDLES.value), n, width, True)
    block = BlockCfg(2 * lanes, width, en=None, sample="pre",
                     outs=(("data_out", 2 * lanes, width, True),))
    params = dict(n=n, width=width, lanes=lanes, m=m, tw=tw, ideal=is_ideal(n, width, tw))
    cfg = TbCfg(dut, block, lambda: FftRef(n, lanes, m, width, tw),
                [FftStreamLog], params=params)
    cfg.items = max(40, cfg.items * 4 // (3 + lanes))
    return cfg


def make_test(name, cls):
    @cocotb.test(name=name)
    async def entry(dut):
        await run_uvm(build_cfg(dut), cls)
    return entry


fft_random = make_test("fft_random", FftRandomTest)
fft_impulse = make_test("fft_impulse", FftImpulseTest)
fft_tone = make_test("fft_tone", FftToneTest)
fft_back_to_back = make_test("fft_back_to_back", FftBackToBackTest)
fft_full_scale = make_test("fft_full_scale", FftFullScaleTest)
fft_reset = make_test("fft_reset", FftResetTest)
