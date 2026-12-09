"""mac stimulus: the weight source installed as TbCfg.extra_fn."""
import random


class MacStim:
    """Called for every data item: the weights bus. mode: random | min | max | extreme |
    zero | onehot (a single full-scale tap that walks) | small."""

    def __init__(self, length, ww):
        self.length, self.ww = length, ww
        self.lo, self.hi = -(1 << (ww - 1)), (1 << (ww - 1)) - 1
        self.mode, self.tap = "random", 0

    def set(self, mode):
        self.mode = mode

    def weights(self):
        n, mode = self.length, self.mode
        if mode == "min":
            return [self.lo] * n
        if mode == "max":
            return [self.hi] * n
        if mode == "extreme":
            return [random.choice((self.lo, self.hi)) for _ in range(n)]
        if mode == "zero":
            return [0] * n
        if mode == "onehot":
            w = [0] * n
            w[self.tap % n] = self.hi
            self.tap += 1
            return w
        if mode == "small":
            return [random.randint(max(self.lo, -4), min(self.hi, 4)) for _ in range(n)]
        return [random.randint(self.lo, self.hi) for _ in range(n)]

    def __call__(self, data):
        return {"weights": self.weights()}
