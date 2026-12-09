"""Base test for block cores and the cocotb-side entry that runs one pyuvm test."""
import random

from cocotb.clock import Clock
from pyuvm import ConfigDB, uvm_root, uvm_test

from kit.agents.block_types import clock_edge
from kit.block_env import BlockEnv


class BlockTest(uvm_test):
    """Subclass and implement stimulus(); self.cfg and self.env.sqr are available."""

    env_cls = BlockEnv

    def build_phase(self):
        self.cfg = ConfigDB().get(self, "", "CFG")
        self.env = self.env_cls("env", self)

    async def stimulus(self):
        raise NotImplementedError

    async def run_phase(self):
        self.raise_objection()
        await self.stimulus()
        for _ in range(4):
            await clock_edge(self.cfg.dut, self.cfg.block, "fall")
        self.drop_objection()

    def report_phase(self):
        self.logger.info("checked %d cycles", self.env.sb.checked)

    async def run_seq(self, seq):
        await seq.start(self.env.sqr)


async def run_uvm(cfg, test_cls):
    """Start the clock, seed the RNG per (seed, test) and run one uvm test."""
    import cocotb
    random.seed(f"{cfg.seed}:{test_cls.__name__}")
    if cfg.block.clk is not None:
        cocotb.start_soon(Clock(getattr(cfg.dut, cfg.block.clk), 10, unit="ns").start())
    ConfigDB().set(None, "*", "CFG", cfg)
    await uvm_root().run_test(test_cls, keep_set={ConfigDB})
