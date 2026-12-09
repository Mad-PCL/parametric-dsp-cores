"""FIR pyuvm tests; one cocotb entry per uvm test (all run in every case sim)."""
import cocotb
from fir_ref import FirRef
from fir_stream_log import FirStreamLog
from kit.agents.block_types import BlockCfg, unpack
from kit.block_test import BlockTest, run_uvm
from kit.seq_lib import (CORNERS, EXTREME, FULL, SMALL, CornerSeq, EnPatternSeq,
                         ImpulseSeq, RampSeq, RandomSeq, ResetMidSeq, ResetSeq, SaturateSeq)
from kit.tb_cfg import TbCfg
from models.fir import FIRModel


class FirTest(BlockTest):
    def fill(self):
        p = self.cfg.params
        return p["taps"] + p["lanes"] + p["m"] + 4


class FirRandomTest(FirTest):
    async def stimulus(self):
        c = self.cfg
        await self.run_seq(RandomSeq(c))
        await self.run_seq(RandomSeq(c, c.items // 2, FULL))
        await self.run_seq(RandomSeq(c, c.items // 2, SMALL))
        await self.run_seq(RampSeq(c, self.fill() * 2))


class FirCornerTest(FirTest):
    async def stimulus(self):
        c = self.cfg
        await self.run_seq(CornerSeq(c))
        await self.run_seq(RandomSeq(c, c.items, CORNERS))


class FirSaturateTest(FirTest):
    async def stimulus(self):
        c, p = self.cfg, self.cfg.params
        model = FIRModel(p["taps"], p["coeffs"], p["width"], coeff_width=p["cw"],
                         lanes=p["lanes"], m=p["m"])
        want = {"pos": False, "neg": False}
        for amp, key in (((1 << (p["width"] - 1)) - 1, "pos"), (-(1 << (p["width"] - 1)), "neg")):
            model.reset()
            for _ in range(self.fill()):
                res = model.step([amp] * p["lanes"])
                want[key] |= any(res[f"ovf_{key}_out"])
        await self.run_seq(SaturateSeq(c, self.fill()))
        await self.run_seq(RandomSeq(c, c.items, EXTREME))
        sat = self.env.sub(FirStreamLog).sat
        for key in ("pos", "neg"):
            assert sat[key] > 0 or not want[key], f"model predicts {key} saturation, DUT showed none"


class FirEnTest(FirTest):
    async def stimulus(self):
        c = self.cfg
        for kind in ("duty", "burst", "stall", "gaps"):
            await self.run_seq(EnPatternSeq(c, kind, c.items))


class FirResetTest(FirTest):
    async def stimulus(self):
        c = self.cfg
        await self.run_seq(RandomSeq(c, self.fill()))
        await self.run_seq(ResetMidSeq(c))
        await self.run_seq(EnPatternSeq(c, "stall", c.items // 2))
        await self.run_seq(ResetMidSeq(c, c.items // 2))


class FirImpulseTest(FirTest):
    """Impulse response must equal round_sat(h[k]*amp) on the time-ordered stream."""

    async def stimulus(self):
        c, p = self.cfg, self.cfg.params
        model = FIRModel(p["taps"], p["coeffs"], p["width"], coeff_width=p["cw"],
                         lanes=p["lanes"], m=p["m"])
        hi = (1 << (p["width"] - 1)) - 1
        log = self.env.sub(FirStreamLog)
        for amp in (hi, -hi - 1, 1):
            for lane in sorted({0, p["lanes"] - 1}):
                await self.run_seq(ResetSeq(c))
                await self.run_seq(ImpulseSeq(c, amp, self.fill() + p["taps"], lane))
                t0 = 2 * p["lanes"] + lane
                assert len(log.y) > t0, "impulse stream not logged"
                for pos, got in enumerate(log.y):
                    k = pos - p["m"] * p["lanes"] - t0
                    exp = model.quantize(model.coeffs[k] * amp)[0] if 0 <= k < p["taps"] else 0
                    assert got == exp, f"impulse amp={amp} lane={lane} pos={pos}: {got} != {exp}"


def build_cfg(dut):
    taps, width, cw, lanes, m = (int(getattr(dut, n).value)
                                 for n in ("TAPS", "WIDTH", "COEFF_WIDTH", "LANES", "M"))
    coeffs = unpack(int(dut.COEFFS.value), taps, cw, True)
    block = BlockCfg(lanes, width, outs=(("data_out", lanes, width, True),
                                         ("ovf_pos_out", lanes, 1, False),
                                         ("ovf_neg_out", lanes, 1, False)))
    params = dict(taps=taps, width=width, cw=cw, lanes=lanes, m=m, coeffs=coeffs)
    cfg = TbCfg(dut, block, lambda: FirRef(taps, coeffs, width, cw, lanes, m),
                [FirStreamLog], params=params)
    cfg.items = max(40, cfg.items * 4 // (3 + lanes))
    return cfg


def make_test(name, cls):
    @cocotb.test(name=name)
    async def entry(dut):
        await run_uvm(build_cfg(dut), cls)
    return entry


fir_random = make_test("fir_random", FirRandomTest)
fir_corners = make_test("fir_corners", FirCornerTest)
fir_saturate = make_test("fir_saturate", FirSaturateTest)
fir_en = make_test("fir_en", FirEnTest)
fir_reset = make_test("fir_reset", FirResetTest)
fir_impulse = make_test("fir_impulse", FirImpulseTest)
