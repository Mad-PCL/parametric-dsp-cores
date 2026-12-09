"""Block monitor: samples every clock edge and publishes a BlockObs."""
from cocotb.triggers import ReadOnly, Timer
from pyuvm import ConfigDB, uvm_analysis_port, uvm_component

from kit.agents.block_types import BlockObs, clock_edge, read_bus


class BlockMonitor(uvm_component):
    def build_phase(self):
        self.cfg = ConfigDB().get(self, "", "CFG")
        self.ap = uvm_analysis_port("ap", self)

    def _read(self, cycle):
        d, bc = self.cfg.dut, self.cfg.block
        ctl = [getattr(d, n).value for n in (bc.rst, bc.en) if n is not None]
        din = read_bus(getattr(d, bc.data_in), bc.lanes, bc.width, bc.din_signed)
        out = {n: read_bus(getattr(d, n), c, w, s) for n, c, w, s in bc.outs}
        extra = {n: read_bus(getattr(d, n), c, w, s) for n, c, w, s in bc.extra_ins}
        if din is None or not all(v.is_resolvable for v in ctl):
            return None
        if any(v is None for v in extra.values()):
            return None
        rst = int(getattr(d, bc.rst).value) if bc.rst is not None else 0
        en = int(getattr(d, bc.en).value) if bc.en is not None else 1
        return BlockObs(cycle, rst, en, din, out, extra)

    async def run_phase(self):
        d, bc = self.cfg.dut, self.cfg.block
        await clock_edge(d, bc, "fall")
        cycle = 0
        while True:
            if bc.sample == "pre":
                await Timer(1, unit="ns")
            else:
                await clock_edge(d, bc, "rise")
                await ReadOnly()
            obs = self._read(cycle)
            if obs is not None:
                self.ap.write(obs)
                cycle += 1
            if bc.sample == "pre":
                await clock_edge(d, bc, "fall")
