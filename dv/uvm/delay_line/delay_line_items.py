"""delay_line configurations (pytest side)."""
import random

SEED = 20260721


def cfg(width, depth, lanes, tag=""):
    return dict(width=width, depth=depth, lanes=lanes, tag=tag)


EDGE = [
    cfg(8, 1, 1, "min"),
    cfg(16, 2, 1, "serial"),
    cfg(4, 1, 4, "lanes_gt_depth"),
    cfg(16, 8, 2, "depth8"),
    cfg(16, 3, 3, "lanes_eq_depth"),
    cfg(12, 16, 4, "depth16"),
    cfg(24, 5, 8, "w24"),
    cfg(2, 4, 16, "w2_lanes16"),
    cfg(8, 33, 1, "depth33"),
    cfg(16, 64, 2, "depth64"),
    cfg(32, 8, 2, "w32"),
]


def random_cfgs(n=20, seed=SEED):
    rng = random.Random(seed)
    return [cfg(rng.randint(2, 24), rng.randint(1, 32), rng.randint(1, 8), f"r{i}")
            for i in range(n)]


def case_name(c):
    return f"delay_line_{c['tag']}_W{c['width']}_D{c['depth']}_L{c['lanes']}"
