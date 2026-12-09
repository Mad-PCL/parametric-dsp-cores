"""FIR reference: the bit-exact model stepped once per observed cycle."""
from models.fir import FIRModel


class FirRef:
    def __init__(self, taps, coeffs, width, cw, lanes, m):
        self.model = FIRModel(taps, coeffs, width, coeff_width=cw, lanes=lanes, m=m)

    def step(self, obs):
        res = self.model.step(list(obs.din), en=bool(obs.en), rst=bool(obs.rst))
        return {"data_out": res["data_out"],
                "ovf_pos_out": [int(b) for b in res["ovf_pos_out"]],
                "ovf_neg_out": [int(b) for b in res["ovf_neg_out"]]}
