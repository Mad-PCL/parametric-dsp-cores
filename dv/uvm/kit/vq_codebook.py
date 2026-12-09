"""Seeded codebooks and queries for the vector quantizers (values are signed WIDTH-bit)."""
import numpy as np

CODEBOOK_KINDS = ("random", "extreme", "clustered", "dup", "ramp", "separated")


def bounds(width):
    return -(1 << (width - 1)), (1 << (width - 1)) - 1


def clip(v, width):
    lo, hi = bounds(width)
    return max(lo, min(hi, v))


def make_codebook(kind, rows, dim, width, rng):
    """rows x dim integer table. dup repeats each of a few vectors several times (ties); separated puts
    the rows on an evenly spaced ramp along element 0."""
    lo, hi = bounds(width)
    if kind == "random":
        return [[rng.randint(lo, hi) for _ in range(dim)] for _ in range(rows)]
    if kind == "extreme":
        return [[hi if (r + d) % 2 == 0 else lo for d in range(dim)] if r % 3 else
                [rng.choice((lo, hi)) for _ in range(dim)] for r in range(rows)]
    if kind == "clustered":
        centers = [[rng.randint(lo, hi) for _ in range(dim)] for _ in range(max(1, rows // 4))]
        return [[clip(c + rng.randint(-3, 3), width) for c in centers[r // 4 % len(centers)]]
                for r in range(rows)]
    if kind == "dup":
        base = [[rng.randint(lo, hi) for _ in range(dim)] for _ in range(max(1, rows // 3))]
        return [list(base[r % len(base)]) for r in range(rows)]
    if kind == "ramp":
        return [[clip(lo + (r * (hi - lo)) // max(1, rows - 1) + d, width) for d in range(dim)]
                for r in range(rows)]
    if kind == "separated":
        span = (1 << width) // rows
        return [[lo + span // 2 + r * span] + [0] * (dim - 1) for r in range(rows)]
    raise ValueError(kind)


def nearest(query, table):
    """(all indices at minimum squared distance, distances) via numpy, exact in float64."""
    q = np.asarray(query, dtype=np.int64)
    t = np.asarray(table, dtype=np.int64)
    d = ((t - q) ** 2).sum(axis=1)
    return [int(i) for i in np.flatnonzero(d == d.min())], d


def query_kinds(table, width, rng):
    """name -> query for the standard query kinds against `table` (rows x dim)."""
    lo, hi = bounds(width)
    dim = len(table[0])
    last = len(table) - 1
    mid = last // 2
    return {
        "random": [rng.randint(lo, hi) for _ in range(dim)],
        "zero": [0] * dim,
        "max": [hi] * dim,
        "min": [lo] * dim,
        "exact_first": list(table[0]),
        "exact_mid": list(table[mid]),
        "exact_last": list(table[last]),
        "near_mid": [clip(v + rng.choice((-1, 1)), width) for v in table[mid]],
        "far_mid": [hi if v < 0 else lo for v in table[mid]],
    }


