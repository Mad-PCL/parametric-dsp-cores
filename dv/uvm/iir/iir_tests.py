"""IIR pyuvm tests; one cocotb entry per uvm test (all run in every case sim)."""
import cocotb
from iir_items import fb_l1
from iir_ref import IirRef
from iir_seq import ToneSeq
from iir_stream_log import IirStreamLog
from kit.agents.block_types import BlockCfg, unpack
from kit.block_test import BlockTest, run_uvm
from kit.seq_lib import (CORNERS, EXTREME, FULL, SMALL, CornerSeq, EnPatternSeq, ImpulseSeq,
                         RampSeq, RandomSeq, ResetMidSeq, ResetSeq, SaturateSeq, StepSeq)
from kit.tb_cfg import TbCfg
from models.iir import IIRModel


def new_model(p):
    return IIRModel(n_ff=p["nff"], n_fb=p["nfb"], coeffs_ff=p["ff"], coeffs_fb=p["fb"],
                    width=p["width"], coeff_width=p["cw"], lanes=p["lanes"], m=p["m"])


class IirTest(BlockTest):
    def fill(self):
        p = self.cfg.params
        return p["nff"] + p["nfb"] + p["lanes"] + p["m"] + 4


class IirRandomTest(IirTest):
    async def stimulus(self):
        c = self.cfg
        await self.run_seq(RandomSeq(c))
        await self.run_seq(RandomSeq(c, c.items // 2, FULL))
        await self.run_seq(RandomSeq(c, c.items // 2, SMALL))
        await self.run_seq(RampSeq(c, self.fill() * 2))
        await self.run_seq(ToneSeq(c, c.items, 0.25, 11))
        await self.run_seq(ToneSeq(c, c.items // 2, 0.9, 5))


class IirCornerTest(IirTest):
    async def stimulus(self):
        c = self.cfg
        await self.run_seq(CornerSeq(c))
        await self.run_seq(RandomSeq(c, c.items, CORNERS))


class IirSaturateTest(IirTest):
    async def stimulus(self):
        c, p = self.cfg, self.cfg.params
        fill = self.fill() + 16
        model = new_model(p)
        flags = {"pos": False, "neg": False}
        hi, lo = (1 << (p["width"] - 1)) - 1, -(1 << (p["width"] - 1))
        for amp in (hi, lo, hi, lo):
            for _ in range(fill):
                _, pos, neg = model.step([amp] * p["lanes"])
                flags["pos"] |= any(pos)
                flags["neg"] |= any(neg)
        await self.run_seq(SaturateSeq(c, fill))
        await self.run_seq(RandomSeq(c, c.items, EXTREME))
        sat = self.env.sub(IirStreamLog).sat
        for key in ("pos", "neg"):
            assert sat[key] > 0 or not flags[key], f"model predicts {key} saturation, DUT none"


class IirEnTest(IirTest):
    async def stimulus(self):
        c = self.cfg
        for kind in ("duty", "burst", "stall", "gaps"):
            await self.run_seq(EnPatternSeq(c, kind, c.items))


class IirResetTest(IirTest):
    async def stimulus(self):
        c = self.cfg
        await self.run_seq(RandomSeq(c, self.fill()))
        await self.run_seq(ResetMidSeq(c))
        await self.run_seq(EnPatternSeq(c, "stall", c.items // 2))
        await self.run_seq(ResetMidSeq(c, c.items // 2))


class IirImpulseTest(IirTest):
    """First impulse response sample is round_sat(b0*amp); a feedback-free filter drains."""

    async def stimulus(self):
        c, p = self.cfg, self.cfg.params
        model = new_model(p)
        log = self.env.sub(IirStreamLog)
        delay = p["m"] * p["lanes"]
        hi = (1 << (p["width"] - 1)) - 1
        for amp in (hi, -hi - 1, hi // 4 or 1):
            for lane in sorted({0, p["lanes"] - 1}):
                await self.run_seq(ResetSeq(c))
                await self.run_seq(ImpulseSeq(c, amp, self.fill() + p["nff"] + 20, lane))
                t0 = 2 * p["lanes"] + lane
                assert len(log.y) > t0 + delay, "impulse stream not logged"
                exp, pos, neg = model.quantize(p["ff"][0] * amp)
                first = log.y[t0 + delay]
                assert first == exp, f"impulse amp={amp} lane={lane}: first sample {first} != {exp}"
                if not any(p["fb"]):
                    for k in range(p["nff"]):
                        want = model.quantize(p["ff"][k] * amp)[0]
                        assert log.y[t0 + delay + k] == want, f"fir-mode tap {k}"
                    tail = log.y[t0 + delay + p["nff"]:]
                    assert not any(tail), "feedback-free IIR must drain to zero"
        await self.run_seq(ResetSeq(c))
        await self.run_seq(StepSeq(c, hi // 4 or 1, self.fill() * 4 + 40))
        await self.run_seq(ResetSeq(c))
        await self.run_seq(ImpulseSeq(c, hi // 4 or 1, 300, 0))


def build_cfg(dut):
    n_ff, n_fb, width, cw, lanes, m = (int(getattr(dut, n).value) for n in (
        "N_FF", "N_FB", "WIDTH", "COEFF_WIDTH", "LANES", "M"))
    ff = unpack(int(dut.COEFFS_FF.value), n_ff, cw, True)
    fb = unpack(int(dut.COEFFS_FB.value), n_fb, cw, True)
    block = BlockCfg(lanes, width, outs=(("data_out", lanes, width, True),
                                         ("ovf_pos_out", lanes, 1, False),
                                         ("ovf_neg_out", lanes, 1, False)))
    params = dict(nff=n_ff, nfb=n_fb, width=width, cw=cw, lanes=lanes, m=m, ff=ff, fb=fb,
                  contractive=fb_l1(fb, cw) < 1.0)
    cfg = TbCfg(dut, block, lambda: IirRef(ff, fb, width, cw, lanes, m),
                [IirStreamLog], params=params)
    cfg.items = max(40, cfg.items * 4 // (3 + lanes))
    return cfg


def make_test(name, cls):
    @cocotb.test(name=name)
    async def entry(dut):
        await run_uvm(build_cfg(dut), cls)
    return entry


iir_random = make_test("iir_random", IirRandomTest)
iir_corners = make_test("iir_corners", IirCornerTest)
iir_saturate = make_test("iir_saturate", IirSaturateTest)
iir_en = make_test("iir_en", IirEnTest)
iir_reset = make_test("iir_reset", IirResetTest)
iir_impulse = make_test("iir_impulse", IirImpulseTest)
