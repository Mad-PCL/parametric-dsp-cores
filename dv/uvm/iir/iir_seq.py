"""IIR-specific stimulus."""
import math

from kit.seq_lib import BlockSeq


class ToneSeq(BlockSeq):
    """Time-ordered sine of amp (full-scale fraction), so the IIR sees a narrowband input."""

    def __init__(self, cfg, count, amp=0.25, period=11, name="tone"):
        super().__init__(name, cfg)
        self.count, self.amp, self.period = count, amp, period

    async def body(self):
        peak = ((1 << (self.width - 1)) - 1) * self.amp
        for s in range(self.count):
            await self.send([round(peak * math.sin(2 * math.pi * (s * self.lanes + i)
                                                   / self.period))
                             for i in range(self.lanes)])
