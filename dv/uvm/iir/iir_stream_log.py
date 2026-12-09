"""Time-ordered IIR stream log, checked against scipy at every reset and at the end."""
from golden import assert_matches, iir_error_bound, iir_reference
from pyuvm import ConfigDB, uvm_subscriber


class IirStreamLog(uvm_subscriber):
    """Enabled cycles since the last reset as flat time-ordered streams (lane 0 oldest).

    Output position p holds y[p - M*LANES]. At check time the samples before the first
    saturation flag are compared with scipy's float IIR within the loop-amplified rounding
    bound; skipped for an expansive feedback set (sum |a| >= 1), where scipy diverges.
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
        if not prm["contractive"]:
            return
        delay = prm["m"] * prm["lanes"]
        obs_y, flag = self.y[delay:], self.flag[delay:]
        first = next((i for i, f in enumerate(flag) if f), len(flag))
        if first == 0:
            return
        ref = iir_reference(self.x, prm["ff"], prm["fb"], prm["cw"])[:first]
        bound = iir_error_bound(prm["fb"], prm["cw"], len(ref))
        assert_matches(obs_y[:first], ref, bound, "iir vs scipy")

    def check_phase(self):
        self.check()
