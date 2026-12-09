"""Independent window check: the window rebuilt from the time-ordered groups seen on data_in."""
from pyuvm import ConfigDB, uvm_subscriber


class DelayLineLog(uvm_subscriber):
    """After every live cycle data_out must equal the enabled groups since the last reset,
    newest group first and lane order inside a group, zero padded (not derived from the model)."""

    def build_phase(self):
        self.cfg = ConfigDB().get(self, "", "CFG")
        self.groups = []
        self.started = False
        self.checked = 0

    def write(self, obs):
        if obs.rst:
            self.groups = []
            self.started = True
            return
        if not self.started:
            return
        if obs.en:
            self.groups.insert(0, list(obs.din))
        size = self.cfg.block.outs[0][1]
        flat = [v for g in self.groups for v in g][:size]
        flat += [0] * (size - len(flat))
        self.groups = self.groups[:size]
        assert obs.out["data_out"] == flat, (
            f"window {obs.out['data_out']} != rebuilt {flat} at cycle {obs.cycle}")
        self.checked += 1
