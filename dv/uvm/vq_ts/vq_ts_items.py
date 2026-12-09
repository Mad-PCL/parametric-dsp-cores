"""vq_ts configurations (pytest side). Trees are built per uvm test inside the sim."""
import random

SEED = 20260720


def cfg(cb, dim, width, branch, lanes, m, tag=""):
    return dict(cb=cb, dim=dim, width=width, branch=branch, lanes=lanes, m=m, tag=tag)


EDGE = [
    cfg(2, 2, 8, 2, 1, 0, "min_tree"),
    cfg(4, 2, 8, 2, 2, 0, "b2_l2"),
    cfg(16, 4, 16, 2, 1, 2, "b2_levels4"),
    cfg(64, 8, 12, 8, 4, 1, "b8_l4"),
    cfg(64, 4, 8, 4, 2, 3, "b4_levels3"),
    cfg(64, 2, 8, 2, 1, 0, "b2_levels6"),
    cfg(16, 4, 16, 4, 4, 0, "lanes_eq_branch"),
    cfg(8, 1, 16, 2, 2, 5, "m5_dim1"),
    cfg(4, 4, 5, 4, 4, 4, "single_batch_w5"),
    cfg(32, 3, 10, 2, 1, 1, "b2_levels5"),
    cfg(256, 8, 16, 16, 8, 2, "b16_l8"),
    cfg(64, 6, 24, 8, 8, 0, "w24_l8"),
    cfg(16, 2, 4, 4, 1, 0, "w4"),
]
HEAVY = set()


def random_cfgs(n=20, seed=SEED):
    rng = random.Random(seed)
    out = []
    for i in range(n):
        branch = rng.choice((2, 2, 4, 8, 16))
        levels = rng.randint(1, {2: 6, 4: 3, 8: 2, 16: 2}[branch])
        lanes = rng.choice([d for d in (1, 2, 4, 8, 16) if d <= branch])
        out.append(cfg(branch ** levels, rng.randint(1, 8), rng.randint(4, 20), branch, lanes,
                       rng.randint(0, 4), f"r{i}"))
    return out


def case_name(c):
    return (f"vq_ts_{c['tag']}_CB{c['cb']}_D{c['dim']}_W{c['width']}_B{c['branch']}"
            f"_L{c['lanes']}_M{c['m']}")
