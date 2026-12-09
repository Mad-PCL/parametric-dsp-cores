"""FFT reference: the bit-exact model stepped once per observed (pre-edge) cycle."""
from models.fft import FFTModel, ideal_twiddles


class FftRef:
    """The model is Mealy: step() returns the outputs for this cycle's inputs before the edge.
    Outputs under reset are not checked (the DUT shows its pre-reset state)."""

    def __init__(self, n, lanes, m, width, twiddles):
        self.model = FFTModel(n, lanes, m, width, twiddles[0::2], twiddles[1::2])

    def step(self, obs):
        if obs.rst:
            self.model.step(None)
            return {"data_out": None}
        pairs = list(zip(obs.din[0::2], obs.din[1::2]))
        return {"data_out": [v for pair in self.model.step(pairs) for v in pair]}


def is_ideal(n, width, twiddles):
    re, im = ideal_twiddles(n, width)
    return twiddles == [v for pair in zip(re, im) for v in pair]
