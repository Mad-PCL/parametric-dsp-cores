"""IIR reference: the bit-exact model stepped once per observed cycle."""
from models.iir import IIRModel


class IirRef:
    def __init__(self, ff, fb, width, cw, lanes, m):
        self.model = IIRModel(n_ff=len(ff), n_fb=len(fb), coeffs_ff=ff, coeffs_fb=fb,
                              width=width, coeff_width=cw, lanes=lanes, m=m)

    def step(self, obs):
        data, pos, neg = self.model.step(list(obs.din), en=bool(obs.en), rst=bool(obs.rst))
        return {"data_out": data, "ovf_pos_out": [int(b) for b in pos],
                "ovf_neg_out": [int(b) for b in neg]}
