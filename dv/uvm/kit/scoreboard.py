"""Cycle-accurate scoreboard: every observed cycle is stepped through a reference and compared."""
import collections

from pyuvm import ConfigDB, uvm_subscriber


class Scoreboard(uvm_subscriber):
    """cfg.ref_factory() returns an object with step(obs) -> {out name: lane list}.

    The reference owns latency, en and reset behaviour. Checking starts at the first
    reset cycle (immediately for a block without rst); X/Z on an output after that is an
    error. An expected value of None means "don't care" (e.g. Mealy outputs under reset).
    """

    HISTORY = 6

    def build_phase(self):
        self.cfg = ConfigDB().get(self, "", "CFG")
        self.ref = self.cfg.ref = self.cfg.ref_factory()
        self.hist = collections.deque(maxlen=self.HISTORY)
        self.checked = 0
        self.started = self.cfg.block.rst is None

    def _fail(self, obs, what):
        hist = "\n  ".join(repr(h) for h in self.hist)
        raise AssertionError(
            f"scoreboard mismatch at cycle {obs.cycle}: {what}\n  this: {obs!r}\n"
            f"  recent inputs:\n  {hist}\n  UVM_SEED={self.cfg.seed}")

    def write(self, obs):
        if not self.started:
            if not obs.rst:
                return
            self.started = True
        exp = self.ref.step(obs)
        for name, got in obs.out.items():
            if exp[name] is None:
                continue
            if got is None:
                self._fail(obs, f"{name} is X/Z")
            if got != exp[name]:
                lane = next(i for i, (g, e) in enumerate(zip(got, exp[name])) if g != e)
                self._fail(obs, f"{name} lane {lane}: expected {exp[name][lane]} "
                                f"got {got[lane]} (expected {exp[name]} got {got})")
        self.hist.append(obs)
        self.checked += 1

    def check_phase(self):
        assert self.checked > 0, "scoreboard checked nothing"
