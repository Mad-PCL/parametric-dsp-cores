"""IIR configurations and seeded coefficient sets (pytest side)."""
import random

KINDS = ("stable", "marginal", "fir", "single_pole", "hot", "maxmag", "most_neg", "sparse",
         "alt", "zero")

COEF_SEED = 20260714


def q(x, cw):
    lo, hi = -(1 << (cw - 1)), (1 << (cw - 1)) - 1
    return max(lo, min(hi, round(x * (1 << (cw - 1)))))


def fb_l1(fb, cw):
    return sum(abs(c) for c in fb) / (1 << (cw - 1))


def make_coeffs(kind, nff, nfb, cw, rng):
    """(ff, fb) integer coefficient lists, tap g on x[n-g] / y[n-g-1]."""
    lo, hi = -(1 << (cw - 1)), (1 << (cw - 1)) - 1
    zero_ff, zero_fb = [0] * nff, [0] * nfb

    def ff_rand(span=0.5):
        return [q(rng.uniform(-span, span), cw) for _ in range(nff)]

    def fb_l1_target(target):
        raw = [rng.uniform(0.05, 1.0) * rng.choice((-1, 1)) for _ in range(nfb)]
        tot = sum(abs(r) for r in raw)
        return [q(target * r / tot, cw) for r in raw]

    if kind == "stable":
        return ff_rand(), fb_l1_target(rng.uniform(0.3, 0.7))
    if kind == "marginal":
        fb = fb_l1_target(0.05)
        fb[0] = q(0.9, cw)
        return ff_rand(0.3), fb
    if kind == "fir":
        return ff_rand(0.9), zero_fb
    if kind == "single_pole":
        ff = list(zero_ff)
        ff[0] = q(0.5, cw)
        fb = list(zero_fb)
        fb[0] = q(0.9, cw)
        return ff, fb
    if kind == "hot":
        return [q(0.9, cw)] * nff, [q(0.9, cw)] * nfb
    if kind == "maxmag":
        return ([lo if k % 2 == 0 else hi for k in range(nff)],
                [hi if k % 2 == 0 else lo for k in range(nfb)])
    if kind == "most_neg":
        return [lo] * nff, [lo] * nfb
    if kind == "sparse":
        ff, fb = list(zero_ff), list(zero_fb)
        ff[rng.randrange(nff)] = rng.choice([lo, hi, rng.randint(lo, hi)])
        fb[rng.randrange(nfb)] = q(rng.uniform(-0.8, 0.8), cw)
        return ff, fb
    if kind == "alt":
        fb = fb_l1_target(0.6)
        fb = [abs(c) if k % 2 else -abs(c) for k, c in enumerate(fb)]
        return ff_rand(), fb
    if kind == "zero":
        return zero_ff, zero_fb
    raise ValueError(kind)


def cfg(nff, nfb, width, cw, lanes, m, kind, tag=""):
    return dict(nff=nff, nfb=nfb, width=width, cw=cw, lanes=lanes, m=m, kind=kind, tag=tag)


EDGE = [
    cfg(1, 1, 8, 8, 1, 0, "single_pole", "min_taps"),
    cfg(1, 1, 12, 8, 4, 2, "stable", "lanes_gt_taps"),
    cfg(2, 2, 16, 16, 2, 0, "stable", "lanes_eq_taps"),
    cfg(3, 2, 5, 5, 8, 0, "most_neg", "w5"),
    cfg(4, 3, 16, 8, 1, 0, "stable", "cw_lt_w"),
    cfg(3, 3, 8, 20, 2, 3, "marginal", "cw_gt_w"),
    cfg(8, 8, 8, 8, 1, 8, "alt", "m_large"),
    cfg(2, 5, 24, 12, 3, 4, "stable", "w24"),
    cfg(5, 1, 24, 24, 5, 0, "fir", "w24_cw24"),
    cfg(4, 4, 12, 5, 2, 2, "zero", "zero"),
    cfg(3, 3, 16, 16, 4, 1, "hot", "hot"),
    cfg(2, 2, 8, 2, 1, 0, "hot", "cw2"),
    cfg(4, 2, 16, 16, 2, 1, "maxmag", "maxmag"),
    cfg(6, 6, 16, 16, 4, 0, "sparse", "sparse"),
    cfg(8, 8, 8, 8, 8, 0, "stable", "lanes_eq_taps8"),
    cfg(5, 4, 4, 4, 3, 1, "hot", "w4"),
    cfg(10, 9, 8, 8, 2, 0, "stable", "big_taps"),
]


def random_cfgs(n=20, seed=COEF_SEED):
    rng = random.Random(seed)
    return [cfg(rng.randint(1, 8), rng.randint(1, 8), rng.randint(4, 24), rng.randint(2, 24),
                rng.randint(1, 8), rng.randint(0, 6), rng.choice(KINDS), f"r{i}")
            for i in range(n)]


def case_name(c):
    return (f"iir_{c['tag']}_F{c['nff']}_B{c['nfb']}_W{c['width']}_C{c['cw']}_L{c['lanes']}"
            f"_M{c['m']}_{c['kind']}")
