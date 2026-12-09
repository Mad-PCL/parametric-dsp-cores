"""mac configurations (pytest side)."""
import random

SEED = 20260722


def cfg(lanes, length, width, ww, tag=""):
    return dict(lanes=lanes, length=length, width=width, ww=ww, tag=tag)


EDGE = [
    cfg(1, 1, 8, 8, "min"),
    cfg(1, 4, 16, 16, "dot4"),
    cfg(4, 4, 16, 16, "lanes_eq_length"),
    cfg(8, 1, 8, 8, "length1"),
    cfg(2, 8, 16, 8, "ww_lt_w"),
    cfg(3, 5, 8, 20, "ww_gt_w"),
    cfg(16, 16, 4, 4, "w4"),
    cfg(1, 32, 12, 12, "length32"),
    cfg(5, 7, 24, 24, "w24"),
    cfg(4, 3, 2, 2, "w2"),
    cfg(2, 8, 32, 32, "w32"),
]


def random_cfgs(n=20, seed=SEED):
    rng = random.Random(seed)
    return [cfg(rng.randint(1, 8), rng.randint(1, 16), rng.randint(2, 24), rng.randint(2, 24),
                f"r{i}") for i in range(n)]


def case_name(c):
    return f"mac_{c['tag']}_L{c['lanes']}_N{c['length']}_W{c['width']}_C{c['ww']}"
