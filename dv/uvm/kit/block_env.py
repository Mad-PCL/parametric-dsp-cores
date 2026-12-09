"""Block env: sequencer, driver, monitor, scoreboard and the configured subscribers."""
from pyuvm import ConfigDB, uvm_env, uvm_sequencer

from kit.agents.block_driver import BlockDriver
from kit.agents.block_monitor import BlockMonitor
from kit.scoreboard import Scoreboard


class BlockEnv(uvm_env):
    def build_phase(self):
        cfg = ConfigDB().get(self, "", "CFG")
        self.sqr = uvm_sequencer("sqr", self)
        self.drv = BlockDriver("drv", self)
        self.mon = BlockMonitor("mon", self)
        self.sb = Scoreboard("sb", self)
        self.subs = [cls(f"sub{i}", self) for i, cls in enumerate(cfg.subscribers)]
        self.comps = [cls(f"comp{i}", self) for i, cls in enumerate(cfg.components)]

    def sub(self, cls):
        return next(s for s in self.subs if isinstance(s, cls))

    def comp(self, cls):
        return next(c for c in self.comps if isinstance(c, cls))

    def connect_phase(self):
        self.drv.seq_item_port.connect(self.sqr.seq_item_export)
        for sub in [self.sb] + self.subs:
            self.mon.ap.connect(sub.analysis_export)
