"""FIR configurations and seeded coefficient sets (pytest side)."""
import random

KINDS = ("mavg", "mixed", "maxmag", "most_neg", "sparse", "asym", "zero", "single", "small",
         "full09")

COEF_SEED = 20260713


def coeff_literal(coeffs, cw):
    mask = (1 << cw) - 1
    val = 0
    for k, c in enumerate(coeffs):
        val |= (c & mask) << (k * cw)
    return f"{cw * len(coeffs)}'h{val:x}"


def make_coeffs(kind, taps, cw, rng):
    lo, hi = -(1 << (cw - 1)), (1 << (cw - 1)) - 1
    if kind == "mavg":
        return [max(lo, min(hi, round((1 << (cw - 1)) / taps)))] * taps
    if kind == "mixed":
        return [rng.randint(lo, hi) for _ in range(taps)]
    if kind == "maxmag":
        return [lo if k % 2 == 0 else hi for k in range(taps)]
    if kind == "most_neg":
        return [lo] * taps
    if kind == "sparse":
        c = [0] * taps
        for k in rng.sample(range(taps), min(taps, 2)):
            c[k] = rng.choice([lo, hi, rng.randint(lo, hi)])
        return c
    if kind == "asym":
        return [max(lo, min(hi, (k + 1) * hi // (taps + 1))) for k in range(taps)]
    if kind == "zero":
        return [0] * taps
    if kind == "single":
        c = [0] * taps
        c[rng.randrange(taps)] = rng.choice([hi, lo, rng.randint(lo, hi) or 1])
        return c
    if kind == "small":
        return [rng.randint(max(lo, -3), min(hi, 3)) for _ in range(taps)]
    if kind == "full09":
        return [max(lo, min(hi, round(0.9 * (1 << (cw - 1)))))] * taps
    raise ValueError(kind)


def cfg(taps, width, cw, lanes, m, kind, tag=""):
    return dict(taps=taps, width=width, cw=cw, lanes=lanes, m=m, kind=kind, tag=tag)


EDGE = [
    cfg(1, 8, 8, 1, 0, "mixed", "t1"),
    cfg(1, 12, 8, 4, 2, "maxmag", "lanes_gt_taps"),
    cfg(4, 16, 16, 4, 1, "mixed", "lanes_eq_taps"),
    cfg(3, 5, 5, 8, 0, "most_neg", "w5"),
    cfg(8, 16, 8, 1, 0, "mixed", "cw_lt_w"),
    cfg(5, 8, 20, 2, 3, "maxmag", "cw_gt_w"),
    cfg(16, 8, 8, 1, 8, "sparse", "m_large"),
    cfg(2, 24, 12, 3, 16, "asym", "w24_m16"),
    cfg(6, 24, 24, 5, 0, "mixed", "w24"),
    cfg(7, 12, 5, 2, 2, "zero", "zero"),
    cfg(4, 16, 16, 2, 1, "mavg", "mavg"),
    cfg(2, 8, 2, 1, 0, "mixed", "cw2"),
    cfg(8, 16, 16, 4, 1, "single", "single"),
    cfg(4, 16, 16, 2, 0, "full09", "sat"),
    cfg(16, 8, 8, 16, 0, "mixed", "lanes_eq_taps16"),
    cfg(5, 4, 4, 3, 1, "small", "w4"),
]


def random_cfgs(n=20, seed=COEF_SEED):
    rng = random.Random(seed)
    out = []
    for i in range(n):
        out.append(cfg(rng.randint(1, 16), rng.randint(4, 24), rng.randint(2, 24),
                       rng.randint(1, 8), rng.randint(0, 6), rng.choice(KINDS), f"r{i}"))
    return out


def case_name(c):
    return (f"fir_{c['tag']}_N{c['taps']}_W{c['width']}_C{c['cw']}_L{c['lanes']}"
            f"_M{c['m']}_{c['kind']}")
