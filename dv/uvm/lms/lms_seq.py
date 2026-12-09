"""LMS-specific stimulus: the desired/mu source and an explicit-extras sequence."""
import random

from kit.seq_lib import BlockSeq

MU_FRAC = dict(zero=0.0, small=0.06, mid=0.25, big=0.9, neg=-0.25)


class LmsStim:
    """Callable used as TbCfg.extra_fn: the desired_in lanes and mu for each data item.

    mode: random | sysid (hidden FIR system on the time-ordered input) | follow | invert |
    zero | const. mu_mode: zero | small | mid | big | neg | max | min | random | mixed.
    """

    def __init__(self, width, taps):
        self.width = width
        self.lo, self.hi = -(1 << (width - 1)), (1 << (width - 1)) - 1
        scale = 1 << (width - 1)
        coefs = (0.5, -0.25, 0.125, -0.0625)[:max(1, min(taps, 4))]
        self.h = [self.clip(round(c * scale)) for c in coefs]
        self.hist = [0] * len(self.h)
        self.mode, self.mu_mode, self.const = "random", "small", 0

    def set(self, mode=None, mu=None, const=None):
        self.mode = mode or self.mode
        self.mu_mode = mu or self.mu_mode
        self.const = self.const if const is None else const

    def clip(self, v):
        return max(self.lo, min(self.hi, v))

    def mu(self):
        m = self.mu_mode
        if m == "mixed":
            m = random.choice(("zero", "small", "mid", "big", "neg", "max", "min", "random"))
        if m == "max":
            return self.hi
        if m == "min":
            return self.lo
        if m == "random":
            return random.randint(self.lo, self.hi)
        return self.clip(round(MU_FRAC[m] * (1 << (self.width - 1))))

    def desired(self, x):
        self.hist = [x] + self.hist[:-1]
        if self.mode == "sysid":
            return self.clip(sum(c * v for c, v in zip(self.h, self.hist)) >> (self.width - 1))
        if self.mode == "follow":
            return x
        if self.mode == "invert":
            return self.clip(-x)
        if self.mode == "const":
            return self.const
        if self.mode == "zero":
            return 0
        return random.choice((self.lo, self.hi, 0, random.randint(self.lo, self.hi)))

    def __call__(self, data):
        return {"desired_in": [self.desired(x) for x in data], "mu": [self.mu()]}


class ConstSeq(BlockSeq):
    """The same data, desired and mu for count cycles."""

    def __init__(self, cfg, data, desired, mu, count, name="const"):
        super().__init__(name, cfg)
        self.data, self.desired, self.mu, self.count = data, desired, mu, count

    async def body(self):
        for _ in range(self.count):
            await self.send([self.data] * self.lanes,
                            extra={"desired_in": [self.desired] * self.lanes, "mu": [self.mu]})
