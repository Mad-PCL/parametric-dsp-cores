"""Block sequence library: value profiles, pyvsc randomizers, the base sequence and the
generic sequences."""
import vsc
from pyuvm import uvm_sequence

from kit.agents.block_types import BlockItem


MIXED = dict(zero=1, max=2, min=2, one=1, m1=1, small=2, full=10)
CORNERS = dict(zero=1, max=1, min=1, one=1, m1=1)
FULL = dict(full=1)
SMALL = dict(small=1)
EXTREME = dict(max=1, min=1)
QUARTER = dict(quarter=1)


def value_bins(width):
    lo, hi = -(1 << (width - 1)), (1 << (width - 1)) - 1
    return {
        "zero": 0, "max": hi, "min": lo, "one": 1, "m1": -1,
        "small": vsc.rng(max(lo, -4), min(hi, 4)), "full": vsc.rng(lo, hi),
        "quarter": vsc.rng(lo // 4, hi // 4),
    }


@vsc.randobj
class LaneRand:
    """One cycle of stimulus: per-lane data, en, rst."""

    def __init__(self, lanes):
        self.val = vsc.rand_list_t(vsc.int32_t(), sz=lanes)
        self.en = vsc.rand_bit_t(1)
        self.rst = vsc.rand_bit_t(1)


@vsc.randobj
class RunRand:
    """Burst / stall run lengths."""

    def __init__(self):
        self.on_len = vsc.rand_uint8_t()
        self.off_len = vsc.rand_uint8_t()
        self.long_off = vsc.rand_uint8_t()
        self.rst_len = vsc.rand_uint8_t()
        self.gap = vsc.rand_uint8_t()

    @vsc.constraint
    def c(self):
        vsc.dist(self.on_len, [vsc.weight(vsc.rng(1, 3), 3), vsc.weight(vsc.rng(4, 12), 5),
                               vsc.weight(vsc.rng(13, 40), 2)])
        vsc.dist(self.off_len, [vsc.weight(1, 3), vsc.weight(vsc.rng(2, 3), 3),
                                vsc.weight(vsc.rng(4, 7), 3), vsc.weight(vsc.rng(8, 20), 2)])
        self.long_off in vsc.rangelist(vsc.rng(24, 48))
        vsc.dist(self.rst_len, [vsc.weight(1, 5), vsc.weight(vsc.rng(2, 4), 3)])
        self.gap in vsc.rangelist(vsc.rng(0, 30))


def _bit(var, p_one):
    if p_one >= 100:
        var == 1
    elif p_one <= 0:
        var == 0
    else:
        vsc.dist(var, [vsc.weight(1, p_one), vsc.weight(0, 100 - p_one)])


class BlockSeq(uvm_sequence):
    def __init__(self, name, cfg):
        super().__init__(name)
        self.cfg = cfg
        self.lanes, self.width = cfg.block.lanes, cfg.block.width
        self.rnd = LaneRand(self.lanes)
        self.runs = RunRand()

    async def send(self, data, en=1, rst=0, extra=None):
        if extra is None and self.cfg.extra_fn is not None:
            extra = self.cfg.extra_fn(list(data))
        item = BlockItem("item", list(data), en, rst, extra)
        await self.start_item(item)
        await self.finish_item(item)

    def draw(self, profile=MIXED, p_en=100, p_rst=0):
        bins = value_bins(self.width)
        weights = [vsc.weight(bins[k], w) for k, w in profile.items() if w]
        with self.rnd.randomize_with() as it:
            with vsc.foreach(it.val, idx=True) as i:
                vsc.dist(it.val[i], weights)
            _bit(it.en, p_en)
            _bit(it.rst, p_rst)
        return list(self.rnd.val), int(self.rnd.en), int(self.rnd.rst)

    def roll(self):
        self.runs.randomize()
        return self.runs

    async def rand(self, profile=MIXED, p_en=100, p_rst=0, en=None):
        data, e, r = self.draw(profile, p_en, p_rst)
        await self.send(data, e if en is None else en, r)


class RandomSeq(BlockSeq):
    def __init__(self, cfg, count=None, profile=MIXED, p_en=100, name="random"):
        super().__init__(name, cfg)
        self.count, self.profile, self.p_en = count or cfg.items, profile, p_en

    async def body(self):
        for _ in range(self.count):
            await self.rand(self.profile, self.p_en)


class CornerSeq(BlockSeq):
    """Deterministic full-scale patterns across lanes and time, then corner-weighted random."""

    def __init__(self, cfg, reps=2, name="corners"):
        super().__init__(name, cfg)
        self.reps = reps

    async def body(self):
        lo, hi = -(1 << (self.width - 1)), (1 << (self.width - 1)) - 1
        n = self.lanes
        pats = [[hi] * n, [lo] * n, [0] * n, [1] * n, [-1] * n,
                [hi if i % 2 == 0 else lo for i in range(n)],
                [lo if i % 2 == 0 else hi for i in range(n)],
                [hi if i == n - 1 else lo for i in range(n)],
                [lo if i == 0 else hi for i in range(n)]]
        for _ in range(self.reps):
            for p in pats:
                await self.send(p)
                await self.send(p)
        for _ in range(self.reps * 8):
            await self.rand(CORNERS)


class SaturateSeq(BlockSeq):
    """Hold full-scale of one sign long enough to fill the window, then the other, then flip."""

    def __init__(self, cfg, fill, name="saturate"):
        super().__init__(name, cfg)
        self.fill = fill

    async def body(self):
        lo, hi = -(1 << (self.width - 1)), (1 << (self.width - 1)) - 1
        for amp in (hi, lo, hi, lo):
            for _ in range(self.fill):
                await self.send([amp] * self.lanes)
        for _ in range(self.fill):
            for amp in (hi, lo):
                await self.send([amp if (i + (amp == lo)) % 2 == 0 else -amp - 1
                                 for i in range(self.lanes)])
        for _ in range(self.fill):
            await self.rand(EXTREME)


class ImpulseSeq(BlockSeq):
    def __init__(self, cfg, amp, fill, lane=0, name="impulse"):
        super().__init__(name, cfg)
        self.amp, self.fill, self.lane = amp, fill, lane

    async def body(self):
        z = [0] * self.lanes
        for _ in range(2):
            await self.send(z)
        imp = list(z)
        imp[self.lane] = self.amp
        await self.send(imp)
        for _ in range(self.fill):
            await self.send(z)


class StepSeq(BlockSeq):
    def __init__(self, cfg, amp, fill, name="step"):
        super().__init__(name, cfg)
        self.amp, self.fill = amp, fill

    async def body(self):
        for _ in range(2):
            await self.send([0] * self.lanes)
        for _ in range(self.fill):
            await self.send([self.amp] * self.lanes)


class EnPatternSeq(BlockSeq):
    """kind: always | duty | burst | stall | gaps (idle gaps between short data bursts)."""

    def __init__(self, cfg, kind, count=None, p_en=50, profile=MIXED, name=None):
        super().__init__(name or f"en_{kind}", cfg)
        self.kind, self.count, self.p_en, self.profile = kind, count or cfg.items, p_en, profile

    async def body(self):
        done = 0
        while done < self.count:
            if self.kind == "always":
                await self.rand(self.profile, 100)
                done += 1
            elif self.kind == "duty":
                await self.rand(self.profile, self.p_en)
                done += 1
            else:
                runs = self.roll()
                on, off = runs.on_len, runs.off_len
                if self.kind == "stall":
                    off = runs.long_off
                if self.kind == "gaps":
                    on = max(1, on // 4)
                for _ in range(on):
                    await self.rand(self.profile, en=1)
                for _ in range(off):
                    await self.rand(self.profile, en=0)
                done += on + off


class ResetSeq(BlockSeq):
    def __init__(self, cfg, cycles=1, name="reset", en=1):
        super().__init__(name, cfg)
        self.cycles, self.en = cycles, en

    async def body(self):
        for _ in range(self.cycles):
            await self.send([0] * self.lanes, self.en, 1)


class ResetMidSeq(BlockSeq):
    """Random traffic with resets (1..4 cycles, en random) dropped in at random points."""

    def __init__(self, cfg, count=None, name="reset_mid"):
        super().__init__(name, cfg)
        self.count = count or cfg.items

    async def body(self):
        done = 0
        while done < self.count:
            runs = self.roll()
            gap, rlen = runs.gap, runs.rst_len
            for _ in range(gap):
                await self.rand(MIXED, 85)
            for _ in range(rlen):
                data, en, _ = self.draw(MIXED, 50)
                await self.send(data, en, 1)
            done += gap + rlen


class RampSeq(BlockSeq):
    """Strictly increasing time-ordered samples, so a lane/tap off-by-one cannot cancel."""

    def __init__(self, cfg, fill, name="ramp"):
        super().__init__(name, cfg)
        self.fill = fill

    async def body(self):
        lo = -(1 << (self.width - 1))
        span = 1 << self.width
        for s in range(self.fill):
            await self.send([lo + (((s * self.lanes + i) * 10 + 3) % span)
                             for i in range(self.lanes)])
