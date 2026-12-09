"""Frame bookkeeping of the streaming FFT: which cycles of a reset segment carry which frame."""
from models.fft import bit_reverse


class FrameEvent:
    """One completed frame: n complex inputs, n spectrum bins in natural order."""

    def __init__(self, index, x, y, idle_zero):
        self.index, self.x, self.y, self.idle_zero = index, x, y, idle_zero


class FrameTracker:
    """Feed every observation; feed() returns the frames completed by it.

    The first live cycle after a reset (counter at -1) is the idle cycle; frame f then
    occupies the next N/LANES cycles, and its first output sample leaves
    N/LANES - 1 + MDF_STAGES*M cycles after its first input cycle.
    """

    def __init__(self, n, lanes, m):
        self.n, self.lanes, self.m = n, lanes, m
        self.cycles = n // lanes
        self.bits = n.bit_length() - 1
        self.latency = self.cycles - 1 + (self.cycles.bit_length() - 1) * m
        self.clear()

    def clear(self):
        self.t = 0
        self.idle_zero = True
        self.ins, self.outs = [], []
        self.done = 0

    def feed(self, obs):
        if obs.rst:
            self.clear()
            return []
        if self.t == 0:
            self.idle_zero = not any(obs.din)
        else:
            self.ins += list(zip(obs.din[0::2], obs.din[1::2]))
            self.outs += list(zip(obs.out["data_out"][0::2], obs.out["data_out"][1::2]))
        self.t += 1
        ready = []
        while True:
            f = self.done
            end = ((f * self.cycles) + self.latency + self.cycles) * self.lanes
            if len(self.outs) < end:
                return ready
            first = (self.latency + f * self.cycles) * self.lanes
            window = self.outs[first:first + self.n]
            y = [window[bit_reverse(k, self.bits)] for k in range(self.n)]
            x = self.ins[f * self.n:(f + 1) * self.n]
            ready.append(FrameEvent(f, x, y, self.idle_zero))
            self.done += 1

