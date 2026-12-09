"""FFT-specific stimulus: frame-aligned sequences (idle zero cycle, then N/LANES cycles per frame)."""
import math
import random

from kit.seq_lib import BlockSeq


class FrameSeq(BlockSeq):
    """Whole frames back to back. kind: random | impulse | dc | nyquist | tone | full | zero | ramp.

    Amplitudes stay within half scale except kind full. idle=True first
    sends the zero cycle that follows a reset; drain=True ends with the zero cycles that
    push the last frame out of the pipeline.
    """

    def __init__(self, cfg, kind, frames=2, idle=True, pos=0, bin_=1, drain=False, name=None):
        super().__init__(name or f"frames_{kind}", cfg)
        self.kind, self.frames, self.idle, self.pos, self.bin = kind, frames, idle, pos, bin_
        self.n = cfg.params["n"]
        self.cplx = self.lanes // 2
        cycles = self.n // self.cplx
        self.drain = cycles - 1 + (cycles.bit_length() - 1) * cfg.params["m"] if drain else 0

    def sample(self, k):
        half = ((1 << (self.width - 1)) - 1) // 2
        full = (1 << (self.width - 1)) - 1
        n = self.n
        if self.kind == "random":
            return (random.randint(-half, half), random.randint(-half, half))
        if self.kind == "full":
            return (random.choice((full, -full - 1, random.randint(-full, full))),
                    random.choice((full, -full - 1, random.randint(-full, full))))
        if self.kind == "impulse":
            return (half if k == self.pos % n else 0, 0)
        if self.kind == "dc":
            return (half, 0)
        if self.kind == "nyquist":
            return (half if k % 2 == 0 else -half, 0)
        if self.kind == "tone":
            ph = 2 * math.pi * self.bin * k / n
            return (round(half * math.cos(ph)), round(half * math.sin(ph)))
        if self.kind == "ramp":
            return (-half + (k * (2 * half)) // max(1, n - 1), half - (k * half) // n)
        return (0, 0)

    def pack(self, samples):
        return [v for pair in samples for v in pair]

    async def body(self):
        if self.idle:
            await self.send([0] * self.lanes)
        for _ in range(self.frames):
            frame = [self.sample(k) for k in range(self.n)]
            for c in range(self.n // self.cplx):
                await self.send(self.pack(frame[c * self.cplx:(c + 1) * self.cplx]))
        for _ in range(self.drain):
            await self.send([0] * self.lanes)
