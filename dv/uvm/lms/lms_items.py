"""LMS configurations (pytest side). The step size mu is a runtime port, not a parameter."""
import random

SEED = 20260716


def cfg(taps, m, lanes, width, tag=""):
    return dict(taps=taps, m=m, lanes=lanes, width=width, tag=tag)


EDGE = [
    cfg(1, 0, 1, 8, "min"),
    cfg(1, 0, 4, 12, "lanes_gt_taps"),
    cfg(2, 1, 2, 16, "lanes_eq_taps"),
    cfg(4, 0, 4, 16, "lanes_eq_taps4"),
    cfg(3, 2, 1, 5, "w5_m2"),
    cfg(8, 1, 1, 4, "w4"),
    cfg(5, 4, 3, 16, "m4"),
    cfg(16, 3, 2, 8, "taps16"),
    cfg(2, 8, 1, 8, "m_large"),
    cfg(6, 0, 5, 24, "w24"),
    cfg(4, 1, 8, 10, "lanes8"),
    cfg(12, 2, 4, 12, "taps12"),
    cfg(1, 1, 1, 16, "m1"),
    cfg(3, 6, 2, 16, "m6"),
    cfg(2, 0, 16, 8, "lanes16"),
]
HEAVY = {"lanes16"}


def random_cfgs(n=20, seed=SEED):
    rng = random.Random(seed)
    return [cfg(rng.randint(1, 12), rng.randint(0, 5), rng.randint(1, 8), rng.randint(4, 24),
                f"r{i}") for i in range(n)]


def case_name(c):
    return f"lms_{c['tag']}_T{c['taps']}_M{c['m']}_L{c['lanes']}_W{c['width']}"
