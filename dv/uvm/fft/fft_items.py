"""FFT configurations and seeded twiddle tables (pytest side)."""
import random

from models.fft import ideal_twiddles

KINDS = ("ideal", "ideal", "ideal", "perturbed", "random")

SEED = 20260715


def make_twiddles(kind, n, width, rng):
    """Interleaved [re0, im0, re1, im1, ...] of the N/2 twiddles."""
    lo, hi = -(1 << (width - 1)), (1 << (width - 1)) - 1
    re, im = ideal_twiddles(n, width)
    out = []
    for r, i in zip(re, im):
        if kind == "perturbed":
            r, i = (max(lo, min(hi, v + rng.choice((-1, 0, 1)))) for v in (r, i))
        elif kind == "random":
            r, i = rng.randint(lo, hi), rng.randint(lo, hi)
        out += [r, i]
    return out


def cfg(n, lanes, m, width, kind, tag=""):
    return dict(n=n, lanes=lanes, m=m, width=width, kind=kind, tag=tag)


EDGE = [
    cfg(2, 1, 0, 8, "ideal", "n2"),
    cfg(2, 2, 0, 8, "ideal", "n2_lanes_eq_n"),
    cfg(4, 1, 2, 16, "ideal", "n4_m2"),
    cfg(4, 4, 0, 12, "ideal", "n4_lanes_eq_n"),
    cfg(8, 2, 1, 16, "ideal", "n8_m1"),
    cfg(8, 8, 3, 16, "ideal", "n8_parallel_m3"),
    cfg(16, 4, 2, 4, "ideal", "w4"),
    cfg(16, 1, 0, 24, "ideal", "w24"),
    cfg(32, 2, 3, 16, "ideal", "n32_m3"),
    cfg(32, 8, 4, 12, "ideal", "n32_l8_m4"),
    cfg(64, 1, 0, 8, "ideal", "n64_serial"),
    cfg(64, 4, 2, 16, "random", "n64_random_tw"),
    cfg(64, 16, 1, 5, "ideal", "n64_l16_w5"),
    cfg(16, 16, 4, 16, "perturbed", "n16_parallel"),
    cfg(8, 1, 5, 10, "ideal", "m_large"),
    cfg(128, 4, 2, 16, "ideal", "n128"),
]
HEAVY = {"n128"}


def random_cfgs(n=20, seed=SEED):
    rng = random.Random(seed)
    out = []
    for i in range(n):
        size = 1 << rng.randint(1, 6)
        lanes = 1 << rng.randint(0, min(4, size.bit_length() - 1))
        out.append(cfg(size, lanes, rng.randint(0, 5), rng.randint(4, 20), rng.choice(KINDS),
                       f"r{i}"))
    return out


def case_name(c):
    return f"fft_{c['tag']}_N{c['n']}_L{c['lanes']}_M{c['m']}_W{c['width']}_{c['kind']}"
