"""Viterbi pyuvm tests; one cocotb entry per uvm test (all run in every case sim)."""
import random

import cocotb
from kit.agents.block_types import BlockCfg
from kit.block_test import BlockTest, run_uvm
from kit.seq_lib import ResetSeq
from kit.tb_cfg import TbCfg
from models.viterbi import ViterbiModel
from viterbi_log import ViterbiLog
from viterbi_ref import ViterbiRef
from viterbi_seq import (GarbageSeq, StreamSeq, bsc, one_error_per_window, textbook_encode)


class VitTest(BlockTest):
    def p(self):
        return self.cfg.params

    def ticks(self, windows=4):
        return windows * self.p()["tb"]

    def groups(self, ticks):
        """Random info groups for `ticks` ticks plus the zero tail that makes the pad real."""
        p = self.p()
        n = ticks * p["lanes"]
        return [random.randrange(1 << p["k"]) for _ in range(n)] + [0] * (p["tb_steps"] * p["lanes"])

    def encode(self, bits):
        p = self.p()
        if p["k"] == 1:
            return textbook_encode(bits, p["gens"], p["K"])
        return self.cfg.model.encode(bits)

    async def send_stream(self, symbols, pattern="dense"):
        p = self.p()
        await self.run_seq(StreamSeq(self.cfg, symbols, pattern, pad=p["tb_steps"],
                                     drain=p["m"] + 3))

    def expect_decoded(self, bits, what):
        log = self.env.sub(ViterbiLog)
        if self.p()["exact"]:
            assert log.decoded[:len(bits)] == bits and len(log.decoded) >= len(bits), (
                f"{what}: decoded {log.decoded[:24]}... != sent {bits[:24]}...")


class VitCleanTest(VitTest):
    async def stimulus(self):
        c, p = self.cfg, self.p()
        log = self.env.sub(ViterbiLog)
        bits = self.groups(self.ticks())
        await self.send_stream(self.encode(bits))
        self.expect_decoded(bits, "clean stream")
        model = ViterbiModel(p["K"], p["n"], p["k"], p["tb"], p["m"], p["lanes"], p["poly"])
        assert log.first_out - log.first_in + 1 == model.output_latency, (
            f"first valid_out after {log.first_out - log.first_in + 1} cycles, "
            f"expected {model.output_latency}")
        assert log.runs() == 1, "valid_out must be continuous for a dense input"
        await self.run_seq(ResetSeq(c))
        zeros = [0] * (self.ticks(2) * p["lanes"] + p["tb_steps"] * p["lanes"])
        await self.send_stream(self.encode(zeros))
        self.expect_decoded(zeros, "all-zero stream")


class VitErrorTest(VitTest):
    async def stimulus(self):
        c, p = self.cfg, self.p()
        window = p["tb"] * p["lanes"]
        bits = self.groups(self.ticks(5))
        clean = self.encode(bits)
        await self.send_stream(one_error_per_window(clean, window, p["n"]))
        if p["corrects1"]:
            self.expect_decoded(bits, "one error per window")
        for prob in (0.03, 0.1, 0.2):
            await self.run_seq(ResetSeq(c))
            await self.send_stream(bsc(self.encode(self.groups(self.ticks(3))), prob, p["n"]))


class VitGapTest(VitTest):
    """Idle cycles freeze the engine: a gapped stream decodes like the dense one."""

    async def stimulus(self):
        c = self.cfg
        bits = self.groups(self.ticks(3))
        symbols = self.encode(bits)
        for pattern in ("duty", "burst", "stall", "dense"):
            await self.run_seq(ResetSeq(c))
            await self.send_stream(symbols, pattern)
            self.expect_decoded(bits, f"{pattern} stream")


class VitResetTest(VitTest):
    """Reset mid-stream, then a fresh clean stream must decode exactly again."""

    async def stimulus(self):
        c, p = self.cfg, self.p()
        for i, cut in enumerate((1, max(1, p["tb"] // 2), p["tb"] + p["tb_steps"] + p["m"])):
            half = self.encode(self.groups(cut))
            await self.run_seq(ResetSeq(c))
            await self.run_seq(StreamSeq(c, half[:cut * p["lanes"]], "dense"))
            await self.run_seq(ResetSeq(c, random.randint(1, 3), en=i % 2))
            bits = self.groups(self.ticks(3))
            await self.send_stream(self.encode(bits))
            self.expect_decoded(bits, f"after reset at tick {cut}")


class VitGarbageTest(VitTest):
    """Symbols that are no codeword: heavy ties, large metrics; only the model judges."""

    async def stimulus(self):
        c, p = self.cfg, self.p()
        for kind in ("uniform", "ones", "zeros", "alt", "uniform"):
            await self.run_seq(GarbageSeq(c, self.ticks(6), kind))
        await self.run_seq(ResetSeq(c))
        await self.run_seq(StreamSeq(c, [random.randrange(1 << p["n"])
                                         for _ in range(self.ticks(2) * p["lanes"])],
                                     "duty", drain=p["m"] + 3))


class VitLongNoiseTest(VitTest):
    """One unbroken noisy stream, long enough for the path metrics to cross the
    re-base threshold 2**(PM_WIDTH-1) several times (skipped where that is over LONG_TICKS)."""

    LONG_TICKS = 4096

    async def stimulus(self):
        p = self.p()
        ticks = (8 << self.cfg.model.pm_width) // p["lanes"]
        if p["K"] > 5 or ticks > self.LONG_TICKS:
            return
        await self.run_seq(ResetSeq(self.cfg))
        await self.send_stream(bsc(self.encode(self.groups(ticks)), 0.2, p["n"]))


def build_cfg(dut):
    names = ("CODE_K", "CODE_n", "CODE_k", "TB_LEN", "M", "LANES", "POLY")
    k_c, n, k, tb, m, lanes, poly = (int(getattr(dut, x).value) for x in names)
    gens = [(poly >> (i * k_c)) & ((1 << k_c) - 1) for i in range(n)]
    block = BlockCfg(lanes, n, en="valid_in", din_signed=False,
                     outs=(("data_out", lanes, k, False), ("valid_out", 1, 1, False),
                           ("ready_out", 1, 1, False)))
    tb_steps = -(-tb // (lanes * k)) + 1
    params = dict(K=k_c, n=n, k=k, tb=tb, m=m, lanes=lanes, poly=poly, gens=gens,
                  tb_steps=tb_steps, exact=k == 1,
                  corrects1=k == 1 and n >= 2 and tb >= 5 * k_c - 3)
    cfg = TbCfg(dut, block, lambda: ViterbiRef(k_c, n, k, tb, m, lanes, poly),
                [ViterbiLog], params=params)
    cfg.model = ViterbiModel(k_c, n, k, tb, m, lanes, poly)
    return cfg


def make_test(name, cls):
    @cocotb.test(name=name)
    async def entry(dut):
        await run_uvm(build_cfg(dut), cls)
    return entry


viterbi_clean = make_test("viterbi_clean", VitCleanTest)
viterbi_errors = make_test("viterbi_errors", VitErrorTest)
viterbi_gaps = make_test("viterbi_gaps", VitGapTest)
viterbi_reset = make_test("viterbi_reset", VitResetTest)
viterbi_garbage = make_test("viterbi_garbage", VitGarbageTest)
viterbi_long_noise = make_test("viterbi_long_noise", VitLongNoiseTest)
