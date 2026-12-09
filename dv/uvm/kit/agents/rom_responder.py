"""Asynchronous-ROM responder: every falling edge, answer an address output with data."""
from cocotb.triggers import FallingEdge
from pyuvm import ConfigDB, uvm_component


class RomResponder(uvm_component):
    """cfg.rom = (addr_port, data_port, fn); fn(addr) -> flat int for data_port.

    The data is driven from the address the DUT presents after the previous edge, so it is
    stable for the whole cycle. Skips cycles where the address is still X/Z.
    """

    def build_phase(self):
        self.cfg = ConfigDB().get(self, "", "CFG")

    async def run_phase(self):
        d = self.cfg.dut
        addr_port, data_port, fn = self.cfg.rom
        clk = getattr(d, self.cfg.block.clk)
        while True:
            await FallingEdge(clk)
            val = getattr(d, addr_port).value
            if val.is_resolvable:
                getattr(d, data_port).value = fn(int(val))
