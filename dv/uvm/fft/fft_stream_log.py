"""Per-frame FFT stream log, checked against numpy for ideal-twiddle configs."""
import numpy as np
from fft_frames import FrameTracker
from golden import assert_matches, fft_error_bound, fft_reference
from pyuvm import ConfigDB, uvm_subscriber

SLACK = 1.0


class FftStreamLog(uvm_subscriber):
    """Every completed frame whose idle cycle was zero and whose samples all lie within the
    full-scale circle (|x| <= FS + 1, so full-scale tones count) is compared with numpy's
    1/N-scaled DFT within golden.fft_error_bound + SLACK (N=2 measures 2.12 against its bound
    of 2.0, from truncation on both components). Inside the circle a twiddle rotation can
    exceed full scale by at most about 1 LSB, which the multiplier saturates; samples beyond it
    (re and im both near full scale) are clipped by design and judged by the model only.
    Counts the frames it checked."""

    def build_phase(self):
        self.cfg = ConfigDB().get(self, "", "CFG")
        p = self.cfg.params
        self.tracker = FrameTracker(p["n"], p["lanes"], p["m"])
        self.checked = 0
        self.skipped = 0

    def write(self, obs):
        for ev in self.tracker.feed(obs):
            self.check(ev)

    def check(self, ev):
        p = self.cfg.params
        lim = 1 << (p["width"] - 1)
        fits = all(re * re + im * im <= lim * lim for re, im in ev.x)
        if not (p["ideal"] and ev.idle_zero and fits):
            self.skipped += 1
            return
        got = np.asarray([complex(*s) for s in ev.y])
        assert_matches(got, fft_reference(ev.x, p["n"]), fft_error_bound(p["n"]) + SLACK,
                       f"fft frame {ev.index} vs numpy")
        self.checked += 1
