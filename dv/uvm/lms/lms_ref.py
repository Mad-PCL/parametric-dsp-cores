"""LMS reference: the bit-exact model stepped once per observed cycle."""
from models.lms import LMSModel


class LmsRef:
    """mu and desired_in are runtime inputs read from the observation."""

    def __init__(self, taps, width, lanes, m):
        self.model = LMSModel(taps, width=width, lanes=lanes, m=m)

    def step(self, obs):
        res = self.model.step(list(obs.din), list(obs.extra["desired_in"]),
                              mu=obs.extra["mu"][0], en=bool(obs.en), rst=bool(obs.rst))
        out = {"data_out": res["data_out"]}
        for flag in ("ovf_pos_out", "ovf_neg_out", "error_ovf_pos_out", "error_ovf_neg_out"):
            out[flag] = [int(b) for b in res[flag]]
        return out
