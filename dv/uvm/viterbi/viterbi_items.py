"""Viterbi configurations and generator polynomials (pytest side)."""
import random

SEED = 20260717

# Generators in octal, keyed by (CODE_K, CODE_n); generator 0 first. Standard
# maximum-free-distance sets; the n=1 entries are plain "1...1" taps.
GENERATORS = {
    (3, 1): (0o7,), (4, 1): (0o13,), (5, 1): (0o31,),
    (3, 2): (0o7, 0o5), (4, 2): (0o17, 0o15), (5, 2): (0o35, 0o23), (6, 2): (0o75, 0o53),
    (7, 2): (0o171, 0o133),
    (3, 3): (0o7, 0o7, 0o5), (4, 3): (0o13, 0o15, 0o17), (5, 3): (0o25, 0o33, 0o37),
}

# Lanes the Python model can follow in reasonable time: the min-plus merge is
# O(NUM_STATES**3) per tree node per tick.
MAX_LANES = {3: 16, 4: 4, 5: 2, 6: 1, 7: 1}


def cfg(k_c, n, k, tb, m, lanes, tag=""):
    return dict(K=k_c, n=n, k=k, tb=tb, m=m, lanes=lanes, tag=tag)


EDGE = [
    cfg(3, 2, 1, 12, 0, 1, "base"),
    cfg(3, 2, 1, 1, 0, 1, "tb1"),
    cfg(3, 2, 1, 12, 4, 1, "m4_serial"),
    cfg(3, 2, 1, 8, 2, 2, "l2_m2"),
    cfg(3, 2, 1, 8, 0, 3, "l3_odd"),
    cfg(3, 2, 1, 8, 2, 5, "l5_odd_m2"),
    cfg(3, 2, 1, 8, 3, 8, "l8_m3"),
    cfg(3, 2, 1, 8, 2, 12, "l12_m2"),
    cfg(3, 2, 1, 16, 4, 16, "l16_m4"),
    cfg(3, 1, 1, 12, 0, 1, "n1"),
    cfg(3, 3, 1, 15, 1, 2, "n3"),
    cfg(4, 2, 1, 20, 0, 2, "k4"),
    cfg(5, 2, 1, 25, 2, 2, "k5"),
    cfg(6, 2, 1, 30, 0, 1, "k6"),
    cfg(7, 2, 1, 35, 0, 1, "k7"),
    cfg(4, 3, 1, 20, 3, 4, "k4_n3_l4_m3"),
    cfg(3, 2, 1, 12, 1, 6, "l6_m1"),
    cfg(3, 2, 1, 40, 0, 1, "tb40"),
    cfg(5, 3, 1, 1, 0, 1, "k5_n3_tb1"),  # tiny TB_LEN with K=5: path metrics saturate right after reset
]
HEAVY = {"k7"}


def random_cfgs(n=20, seed=SEED):
    rng = random.Random(seed)
    out = []
    for i in range(n):
        k_c = rng.choice((3, 3, 3, 4, 4, 5))
        nn = rng.choice((1, 2, 2, 2, 3))
        lanes = rng.randint(1, min(8, MAX_LANES[k_c]))
        out.append(cfg(k_c, nn, 1, rng.randint(1, 40), rng.randint(0, 5), lanes, f"r{i}"))
    return out


def generators(c):
    return GENERATORS[(c["K"], c["n"])]


def tb_steps(c):
    return -(-c["tb"] // (c["lanes"] * c["k"])) + 1


def case_name(c):
    return (f"viterbi_{c['tag']}_K{c['K']}_n{c['n']}_k{c['k']}_TB{c['tb']}_M{c['m']}"
            f"_L{c['lanes']}")
