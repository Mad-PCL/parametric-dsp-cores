"""LMS output log: the error the DUT computed, rebuilt from its pins, per reset segment."""
from pyuvm import ConfigDB, uvm_subscriber


class LmsErrLog(uvm_subscriber):
    """error = q_sat(desired_reg - data_out); desired_reg is the desired_in of the last
    enabled edge (0 after reset). Keeps |error| of every live cycle since the last reset
    and the data_out lanes, for the convergence and zero-mu checks."""

    def build_phase(self):
        cfg = ConfigDB().get(self, "", "CFG")
        self.lo, self.hi = -(1 << (cfg.block.width - 1)), (1 << (cfg.block.width - 1)) - 1
        self.lanes = cfg.block.lanes
        self.clear()
        self.started = False

    def clear(self):
        self.dreg = [0] * self.lanes
        self.err, self.out = [], []

    def write(self, obs):
        if obs.rst:
            self.clear()
            self.started = True
            return
        if not self.started:
            return
        if obs.en:
            self.dreg = list(obs.extra["desired_in"])
            for d, y in zip(self.dreg, obs.out["data_out"]):
                self.err.append(abs(max(self.lo, min(self.hi, d - y))))
            self.out += obs.out["data_out"]
