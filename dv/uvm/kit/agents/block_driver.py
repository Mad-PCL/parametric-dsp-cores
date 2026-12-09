"""Block driver: reset for reset_cycles, then one item per falling edge."""
from pyuvm import ConfigDB, uvm_driver

from kit.agents.block_types import clock_edge, pack


class BlockDriver(uvm_driver):
    def build_phase(self):
        self.cfg = ConfigDB().get(self, "", "CFG")
        self.dut = self.cfg.dut
        self.bc = self.cfg.block

    def _drive(self, data, en, rst, extra=None):
        """extra=None zeroes every extra bus; a dict sets only the named ones."""
        d, bc = self.dut, self.bc
        getattr(d, bc.data_in).value = pack(data, bc.width)
        if bc.en is not None:
            getattr(d, bc.en).value = en
        if bc.rst is not None:
            getattr(d, bc.rst).value = rst
        for name, count, width, _ in bc.extra_ins:
            vals = [0] * count if extra is None else extra.get(name)
            if vals is not None:
                getattr(d, name).value = pack(vals, width)

    async def run_phase(self):
        bc = self.bc
        self._drive([0] * bc.lanes, 1, 0)
        await clock_edge(self.dut, bc, "fall")
        if bc.rst is not None:
            for _ in range(bc.reset_cycles):
                self._drive([0] * bc.lanes, 1, 1)
                await clock_edge(self.dut, bc, "fall")
        while True:
            item = await self.seq_item_port.get_next_item()
            self._drive(item.data, item.en, item.rst, item.extra or {})
            await clock_edge(self.dut, bc, "fall")
            self.seq_item_port.item_done()
