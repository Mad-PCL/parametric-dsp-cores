"""Generic vq uvm tests. The core descriptor `cfg.core` (one per vq flavour) provides:

  latency            enabled cycles from reset to index_valid_out
  queries(rng)       name -> query (see kit.vq_codebook.query_kinds) incl. row-derived ones
  exact_rows()       row indices whose copy should be found, covering every lane position
  check(query, idx)  golden (scipy / structural) check of the DUT's final index list
  lowest(query)      index list under the lowest-index-wins tie rule
  row(i)             the query that is a copy of row i
"""
import random

from kit.block_test import BlockTest
from kit.seq_lib import MIXED, RandomSeq, ResetMidSeq, ResetSeq
from kit.vq_scan import ScanLog
from kit.vq_seq import ScanSeq


class VqTest(BlockTest):
    CODEBOOK = "random"

    async def scan(self, query, pattern="always"):
        """Reset, hold `query` for a whole scan, return the DUT's final index list."""
        c, core = self.cfg, self.cfg.core
        await self.run_seq(ResetSeq(c))
        await self.run_seq(ScanSeq(c, query, core.latency, pattern))
        idx = self.env.sub(ScanLog).tracker.indices
        assert idx is not None, "index_valid_out never asserted within the analytic latency"
        return idx

    async def scan_checked(self, query, pattern="always"):
        idx = await self.scan(query, pattern)
        self.cfg.core.check(query, idx)
        return idx


class VqRandomTest(VqTest):
    async def stimulus(self):
        core = self.cfg.core
        rng = random.Random(f"{self.cfg.seed}:random")
        kinds = core.queries(rng)
        for name in ("random", "zero", "max", "min", "near_mid", "far_mid"):
            await self.scan_checked(kinds[name])
        for _ in range(max(3, self.cfg.items // 25)):
            await self.scan_checked(core.queries(rng)["random"])


class VqExactTest(VqTest):
    """A copy of a codebook row is found, in every lane position and batch."""

    async def stimulus(self):
        core = self.cfg.core
        for row in core.exact_rows():
            query = core.row(row)
            idx = await self.scan_checked(query)
            want = core.lowest(query)
            assert idx == want, f"exact copy of row {row}: found {idx}, expected {want}"


class VqTieTest(VqTest):
    """Duplicated rows: the lowest index wins every tie."""

    CODEBOOK = "dup"

    async def stimulus(self):
        core = self.cfg.core
        for row in core.exact_rows():
            query = core.row(row)
            idx = await self.scan_checked(query)
            want = core.lowest(query)
            assert idx == want, f"tie on row {row}: found {idx}, lowest {want}"


class VqExtremeTest(VqTest):
    """Full-scale rows and queries: the SSD accumulator must neither overflow nor wrap."""

    CODEBOOK = "extreme"

    async def stimulus(self):
        rng = random.Random(f"{self.cfg.seed}:extreme")
        kinds = self.cfg.core.queries(rng)
        for name in ("max", "min", "far_mid", "zero", "exact_mid", "near_mid", "random"):
            await self.scan_checked(kinds[name])


class VqClusteredTest(VqTest):
    """Rows within a few LSB of each other: many near-ties."""

    CODEBOOK = "clustered"

    async def stimulus(self):
        rng = random.Random(f"{self.cfg.seed}:clustered")
        core = self.cfg.core
        for name in ("near_mid", "exact_first", "exact_last", "random"):
            await self.scan_checked(core.queries(rng)[name])
        for _ in range(3):
            await self.scan_checked(core.queries(rng)["random"])


class VqEnTest(VqTest):
    """en low mid-scan freezes the FSM: no row may be skipped or repeated."""

    async def stimulus(self):
        rng = random.Random(f"{self.cfg.seed}:en")
        core = self.cfg.core
        for pattern in ("freeze", "duty", "burst", "stall"):
            await self.scan_checked(core.queries(rng)["random"], pattern)
        await self.scan_checked(core.queries(rng)["exact_mid"], "freeze")


class VqResetTest(VqTest):
    CODEBOOK = "ramp"

    async def stimulus(self):
        c, core = self.cfg, self.cfg.core
        rng = random.Random(f"{self.cfg.seed}:reset")
        for frac in (0.25, 0.5, 0.9):
            await self.run_seq(ResetSeq(c))
            await self.run_seq(ScanSeq(c, core.queries(rng)["random"],
                                       max(1, int(core.latency * frac)), slack=0))
            await self.scan_checked(core.queries(rng)["random"])
        await self.run_seq(ResetSeq(c, 3))
        await self.scan_checked(core.queries(rng)["exact_last"])


class VqChurnTest(VqTest):
    """The query changes every cycle: no meaningful result, the model judges every cycle."""

    async def stimulus(self):
        c = self.cfg
        await self.run_seq(RandomSeq(c, c.items, MIXED, 80))
        await self.run_seq(ResetMidSeq(c, c.items // 2))
        await self.run_seq(ResetSeq(c))
        await self.run_seq(RandomSeq(c, c.items, MIXED, 100))


TESTS = (VqRandomTest, VqExactTest, VqTieTest, VqExtremeTest, VqClusteredTest, VqEnTest,
         VqResetTest, VqChurnTest)
