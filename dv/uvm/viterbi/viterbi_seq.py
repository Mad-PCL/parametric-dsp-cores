"""Viterbi stimulus: independent encoder, channel noise and tick streams with valid patterns."""
import random

import vsc
from kit.seq_lib import BlockSeq


def parity(x):
    return bin(x).count("1") & 1


def textbook_encode(bits, gens, code_K):
    """Rate-1/n encoder from the standard definition: (K-1)-bit register, newest input at
    the top, output i = parity(register & generator i). Not derived from the RTL or model."""
    reg, mask, out = 0, (1 << (code_K - 1)) - 1, []
    for bit in bits:
        full = (bit << (code_K - 1)) | reg
        out.append(sum(parity(full & g) << i for i, g in enumerate(gens)))
        reg = (full >> 1) & mask
    return out


def bsc(symbols, p, code_n):
    """Flip each coded bit with probability p."""
    rx = []
    for s in symbols:
        for i in range(code_n):
            if random.random() < p:
                s ^= 1 << i
        rx.append(s)
    return rx


@vsc.randobj
class ErrRand:
    """Where the single error of a window lands: symbol offset and coded bit."""

    def __init__(self):
        self.pos = vsc.rand_uint16_t()
        self.bit = vsc.rand_uint8_t()


def one_error_per_window(symbols, window, code_n):
    """Flip one coded bit inside the middle half of each full window of symbols, so two
    errors are never closer than half a window."""
    rnd = ErrRand()
    out = list(symbols)
    lo, hi = window // 4, window - window // 4 - 1
    for w in range(len(out) // window):
        with rnd.randomize_with() as it:
            it.pos in vsc.rangelist(vsc.rng(lo, hi))
            it.bit < code_n
        out[w * window + int(rnd.pos)] ^= 1 << int(rnd.bit)
    return out


class StreamSeq(BlockSeq):
    """Symbols LANES at a time (valid_in = 1), idle cycles per pattern (valid_in = 0, random
    data), then pad ticks of zero symbols and idle drain cycles so the tail leaves the pipe.

    pattern: dense | duty | burst | stall.
    """

    def __init__(self, cfg, symbols, pattern="dense", pad=0, drain=0, name=None):
        super().__init__(name or f"stream_{pattern}", cfg)
        self.symbols, self.pattern, self.pad, self.drain = symbols, pattern, pad, drain
        self.nsym = 1 << cfg.params["n"]

    async def idle(self, count):
        for _ in range(count):
            await self.send([random.randrange(self.nsym) for _ in range(self.lanes)], en=0)

    async def body(self):
        groups = [self.symbols[i:i + self.lanes]
                  for i in range(0, len(self.symbols) - self.lanes + 1, self.lanes)]
        groups += [[0] * self.lanes] * self.pad
        burst_left = 0
        for g in groups:
            if self.pattern == "duty":
                await self.idle(random.choice((0, 0, 1, 2)))
            elif self.pattern in ("burst", "stall"):
                if burst_left == 0:
                    runs = self.roll()
                    await self.idle(runs.off_len if self.pattern == "burst" else runs.long_off)
                    burst_left = max(1, runs.on_len)
                burst_left -= 1
            await self.send(g, en=1)
        await self.idle(self.drain)


class GarbageSeq(BlockSeq):
    """Ticks of symbols unrelated to any codeword. kind: uniform | ones | zeros | alt."""

    def __init__(self, cfg, ticks, kind="uniform", name=None):
        super().__init__(name or f"garbage_{kind}", cfg)
        self.ticks, self.kind = ticks, kind
        self.nsym = 1 << cfg.params["n"]

    def symbol(self, t):
        if self.kind == "ones":
            return self.nsym - 1
        if self.kind == "zeros":
            return 0
        if self.kind == "alt":
            return (self.nsym - 1) if t % 2 else 0
        return random.randrange(self.nsym)

    async def body(self):
        for t in range(self.ticks):
            await self.send([self.symbol(t * self.lanes + i) for i in range(self.lanes)], en=1)
