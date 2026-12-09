"""Scan bookkeeping shared by the vq collectors: one scan = one reset segment with one query."""
from pyuvm import uvm_subscriber


class Scan:
    """query, final index list (None unless index_valid_out was seen), whether the query held
    for the whole scan, and how many enabled / disabled live cycles it took."""

    def __init__(self, query, indices, stable, en_off, valid_cycle):
        self.query, self.indices, self.stable = query, indices, stable
        self.en_off, self.valid_cycle = en_off, valid_cycle


class ScanTracker:
    """feed(obs) returns the finished Scan when a reset closes a segment that completed
    (index_valid_out seen), else None; flush() closes the open segment the same way."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.query = None
        self.stable = True
        self.indices = None
        self.en_off = 0
        self.valid_cycle = None
        self.live = 0

    def finish(self):
        scan = None
        if self.query is not None and self.indices is not None:
            scan = Scan(self.query, self.indices, self.stable, self.en_off, self.valid_cycle)
        self.clear()
        return scan

    def feed(self, obs):
        if obs.rst:
            return self.finish()
        if self.query is None:
            self.query = list(obs.din)
        elif self.indices is None and obs.din != self.query:
            self.stable = False
        self.live += 1
        if not obs.en and self.indices is None:
            self.en_off += 1
        if obs.out["index_valid_out"][0] and self.indices is None:
            self.indices = list(obs.out["index_out"])
            self.valid_cycle = self.live
        return None

    def flush(self):
        return self.finish()


class ScanLog(uvm_subscriber):
    """Subscriber that exposes the open scan (`tracker`) to the tests."""

    def build_phase(self):
        self.tracker = ScanTracker()

    def write(self, obs):
        self.tracker.feed(obs)
