"""Model-only viterbi checks (no simulation): the oracle of the pyuvm suite against independent
references, so the DUT cannot agree with a model that is wrong in the same way."""
import math
import random

import pytest
from models.viterbi import ViterbiModel
from viterbi_items import GENERATORS
from viterbi_seq import bsc, textbook_encode

STANDARD = {3: (0o7, 0o5), 4: (0o17, 0o15), 5: (0o35, 0o23), 6: (0o75, 0o53),
            7: (0o171, 0o133)}
D_FREE = {3: 5, 4: 6, 5: 7, 6: 8, 7: 10}


def make_model(k_c, tb, lanes, m=0, n=2):
    gens = GENERATORS[(k_c, n)]
    poly = sum(g << (i * k_c) for i, g in enumerate(gens))
    return ViterbiModel(k_c, n, 1, tb, m, lanes, poly)


def flushed(model, bits):
    return list(bits) + [0] * (model.flush_ticks * model.lanes)


def random_bits(n):
    return [random.randint(0, 1) for _ in range(n)]


def free_distance(gens, k_c):
    """d_free by exhaustive search: the lightest nonzero codeword leaving and re-entering state 0."""
    mask = (1 << (k_c - 1)) - 1

    def branch(state, bit):
        full = (bit << (k_c - 1)) | state
        coded = [bin(full & g).count("1") & 1 for g in gens]
        return (full >> 1) & mask, sum(coded)

    best, frontier = {}, [branch(0, 1)[::-1]]
    while frontier:
        frontier.sort()
        weight, state = frontier.pop(0)
        if state == 0:
            return weight
        if best.get(state, 1 << 30) <= weight:
            continue
        best[state] = weight
        for bit in (0, 1):
            nxt, w = branch(state, bit)
            frontier.append((weight + w, nxt))
    raise AssertionError("trellis never remerges with the all-zero path")


def float_viterbi(step_metrics, model):
    """Textbook MLSE over per-symbol float costs step_metrics[t][state][branch]."""
    ns, nb, inf = model.num_states, 1 << model.code_k, float("inf")
    pm, hist = [0.0] + [inf] * (ns - 1), []
    for step in step_metrics:
        new_pm, prev, label = [inf] * ns, [0] * ns, [0] * ns
        for s in range(ns):
            if pm[s] == inf:
                continue
            for b in range(nb):
                d, _ = model.trellis_step(s, b)
                if pm[s] + step[s][b] < new_pm[d]:
                    new_pm[d], prev[d], label[d] = pm[s] + step[s][b], s, b
        pm = new_pm
        hist.append((prev, label))
    s = min(range(ns), key=lambda i: pm[i])
    bits = [0] * len(hist)
    for t in range(len(hist) - 1, -1, -1):
        bits[t] = hist[t][1][s]
        s = hist[t][0][s]
    return bits


def hard_metrics(model, rx):
    return [[[float(model.branch_metric(sym, model.trellis_step(s, b)[1]))
              for b in range(1 << model.code_k)] for s in range(model.num_states)] for sym in rx]


def soft_metrics(model, soft):
    n = model.code_n
    steps = []
    for t in range(len(soft) // n):
        row = []
        for s in range(model.num_states):
            costs = []
            for b in range(1 << model.code_k):
                exp = model.trellis_step(s, b)[1]
                costs.append(sum((soft[t * n + i] - (1.0 - 2.0 * ((exp >> i) & 1))) ** 2
                                 for i in range(n)))
            row.append(costs)
        steps.append(row)
    return steps


@pytest.mark.parametrize("k_c", sorted(STANDARD))
def test_generators_are_the_standard_code(k_c):
    gens = GENERATORS[(k_c, 2)]
    assert gens == STANDARD[k_c]
    assert free_distance(gens, k_c) == D_FREE[k_c]


@pytest.mark.parametrize("key", sorted(GENERATORS))
def test_model_encoder_is_the_textbook_encoder(key):
    k_c, n = key
    random.seed(808)
    model = make_model(k_c, 8, 1, n=n)
    bits = random_bits(64)
    assert model.encode(bits) == textbook_encode(bits, GENERATORS[key], k_c)


@pytest.mark.parametrize("k_c,lanes", [(3, 1), (3, 2), (3, 3), (3, 4), (3, 5), (3, 6),
                                       (4, 1), (4, 2)])
def test_minplus_matches_enumeration(k_c, lanes):
    """pm, prev_state and bits of the tree-merged ACS equal a per-path enumeration."""
    random.seed(31337)
    model = make_model(k_c, 8, lanes)
    for _ in range(200):
        rx = [random.randrange(1 << model.code_n) for _ in range(lanes)]
        expected = model.acs_step_enumerated(rx)
        assert expected == model.acs_step(rx), f"min-plus ACS diverged at rx={rx}"


@pytest.mark.parametrize("k_c,tb,lanes,m", [
    (3, 12, 1, 0), (3, 12, 2, 2), (3, 15, 4, 4), (3, 20, 1, 0), (3, 20, 2, 2),
    (3, 8, 3, 0), (3, 8, 5, 2), (3, 8, 8, 0), (3, 8, 12, 2), (3, 8, 16, 0),
    (4, 20, 1, 0), (4, 20, 2, 0), (5, 25, 1, 0), (5, 25, 2, 0)])
def test_reference_cross_check(k_c, tb, lanes, m):
    """The model against a float MLSE over BSC and AWGN: clean exactness, no worse than 4x the
    reference BER, hard-decision metric no better than soft."""
    model = make_model(k_c, tb, lanes, m)
    code_n = model.code_n
    blk = tb * lanes
    budget = max(512, 4096 // max(1, model.num_states // 4))
    blocks = max(4, min(16, budget // blk))
    trials = max(1, -(-budget // (blocks * blk)))
    random.seed(20240719 + k_c * 1000 + tb * 10 + lanes)
    dataset = []
    for _ in range(trials):
        b = flushed(model, random_bits(blocks * blk))
        dataset.append((b, model.encode(b)))
    n_bits = sum(len(b) for b, _ in dataset)

    for b, symbols in dataset:
        model.reset()
        assert model.process(symbols) == b, "zero-error decoding must be exact"

    for p in (0.01, 0.03, 0.05):
        model_errs = float_errs = 0
        for b, symbols in dataset:
            rx = bsc(symbols, p, code_n)
            model.reset()
            decoded = model.process(rx)
            assert not model.saturated(), f"BSC p={p}: path metrics pinned at PM_MAX"
            ref = float_viterbi(hard_metrics(model, rx), model)
            model_errs += sum(x != y for x, y in zip(decoded, b))
            float_errs += sum(x != y for x, y in zip(ref, b))
        assert model_errs / n_bits <= p, f"BSC p={p}: no coding gain"
        bound = 4.0 * float_errs / n_bits + 12.0 / n_bits
        assert model_errs / n_bits <= bound, (
            f"BSC p={p}: model BER {model_errs / n_bits:.5f} above {bound:.5f} "
            f"(float MLSE {float_errs / n_bits:.5f})")

    model_errs = soft_errs = hard_errs = awgn_bits = 0
    for ebn0_db in (4.0, 6.0):
        sigma = math.sqrt(1.0 / (2.0 * 10 ** (ebn0_db / 10.0) * 0.5))
        for b, symbols in dataset:
            soft, rx = [], []
            for s in symbols:
                v = 0
                for i in range(code_n):
                    y = 1.0 - 2.0 * ((s >> i) & 1) + random.gauss(0.0, sigma)
                    soft.append(y)
                    if y < 0.0:
                        v |= 1 << i
                rx.append(v)
            model.reset()
            decoded = model.process(rx)
            assert not model.saturated(), f"AWGN {ebn0_db} dB: path metrics saturated"
            model_errs += sum(x != y for x, y in zip(decoded, b))
            soft_errs += sum(x != y for x, y in
                             zip(float_viterbi(soft_metrics(model, soft), model), b))
            hard_errs += sum(x != y for x, y in
                             zip(float_viterbi(hard_metrics(model, rx), model), b))
            awgn_bits += len(b)
    assert soft_errs <= model_errs, "soft-decision reference worse than the hard-decision model"
    bound = 4.0 * (hard_errs / awgn_bits) + 12.0 / awgn_bits
    assert model_errs / awgn_bits <= bound, f"AWGN: model BER above float hard MLSE ({bound:.5f})"
