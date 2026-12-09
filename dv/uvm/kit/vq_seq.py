"""Vector-quantizer stimulus: hold one query for a whole scan under an en pattern."""
import random

from kit.seq_lib import BlockSeq


class ScanSeq(BlockSeq):
    """The same query every cycle until `need` enabled cycles (+ slack) have been sent.

    pattern: always | freeze (a few idle runs inside the scan) | duty (en 50%) |
    burst | stall (RunRand run lengths).
    """

    def __init__(self, cfg, query, need, pattern="always", slack=3, name=None):
        super().__init__(name or f"scan_{pattern}", cfg)
        self.query, self.need, self.pattern, self.slack = list(query), need, pattern, slack

    async def idle(self, count):
        for _ in range(count):
            await self.send(self.query, en=0)

    async def body(self):
        sent = 0
        goal = self.need + self.slack
        while sent < goal:
            if self.pattern == "freeze" and random.random() < 0.15:
                await self.idle(random.randint(1, 8))
            elif self.pattern == "duty" and random.random() < 0.5:
                await self.idle(1)
            elif self.pattern in ("burst", "stall") and sent % 4 == 0:
                runs = self.roll()
                await self.idle(runs.off_len if self.pattern == "burst" else runs.long_off)
            await self.send(self.query, en=1)
            sent += 1
