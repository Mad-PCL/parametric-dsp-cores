"""Decoded-stream log of the Viterbi decoder, per reset segment."""
from pyuvm import ConfigDB, uvm_subscriber


class ViterbiLog(uvm_subscriber):
    """decoded: every info group the DUT emitted since the last reset, oldest first.
    first_in / first_out: cycle numbers of the first accepted tick and first valid_out.
    out_cycles: cycles with valid_out."""

    def build_phase(self):
        self.cfg = ConfigDB().get(self, "", "CFG")
        self.clear()
        self.started = False

    def clear(self):
        self.decoded, self.out_cycles = [], []
        self.first_in = self.first_out = None
        self.ticks = 0

    def write(self, obs):
        if obs.rst:
            self.clear()
            self.started = True
            return
        if not self.started:
            return
        if obs.en:
            self.ticks += 1
            if self.first_in is None:
                self.first_in = obs.cycle
        if obs.out["valid_out"][0]:
            self.decoded += obs.out["data_out"]
            self.out_cycles.append(obs.cycle)
            if self.first_out is None:
                self.first_out = obs.cycle

    def runs(self):
        """Number of contiguous valid_out runs."""
        c = self.out_cycles
        return sum(1 for i, v in enumerate(c) if i == 0 or v != c[i - 1] + 1)
