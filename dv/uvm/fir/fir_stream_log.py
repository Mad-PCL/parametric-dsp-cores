"""Time-ordered FIR stream log, checked against scipy at every reset and at the end."""
from golden import FIR_ERROR_BOUND, assert_matches, fir_reference
from pyuvm import ConfigDB, uvm_subscriber


class FirStreamLog(uvm_subscriber):
    """Enabled cycles since the last reset as flat time-ordered streams (lane 0 oldest).

    Output position p holds y[p - M*LANES]. At check time every non-saturated sample is
    compared with scipy's float FIR within FIR_ERROR_BOUND.
    """

    def build_phase(self):
        self.cfg = ConfigDB().get(self, "", "CFG")
        self.clear()
        self.started = False
        self.sat = {"pos": 0, "neg": 0}

    def clear(self):
        self.x, self.y, self.flag = [], [], []

    def write(self, obs):
        if obs.rst:
            self.check()
            self.clear()
            self.started = True
            return
        if not self.started:
            return
        for p, n in zip(obs.out["ovf_pos_out"], obs.out["ovf_neg_out"]):
            self.sat["pos"] += p
            self.sat["neg"] += n
        if obs.en:
            self.x += obs.din
            self.y += obs.out["data_out"]
            self.flag += [p or n for p, n in zip(obs.out["ovf_pos_out"], obs.out["ovf_neg_out"])]

    def check(self):
        prm = self.cfg.params
        delay = prm["m"] * prm["lanes"]
        obs_y, flag = self.y[delay:], self.flag[delay:]
        if not obs_y:
            return
        ref = fir_reference(self.x, prm["coeffs"], prm["cw"])[:len(obs_y)]
        kept = [i for i, f in enumerate(flag) if not f]
        if kept:
            assert_matches([obs_y[i] for i in kept], [ref[i] for i in kept],
                           FIR_ERROR_BOUND, "fir vs scipy")

    def check_phase(self):
        self.check()
