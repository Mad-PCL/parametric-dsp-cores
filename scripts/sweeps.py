"""The benchmark sweeps of the cores: which parameter points are swept, and the
coefficient, twiddle and generator-polynomial tables each point uses.

scripts/generate.py --sweep writes the Verilog of every legal point. `python3
scripts/sweeps.py --list` prints each core's name, top module and source list.
"""
import argparse
import cmath
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import params  # noqa: E402  (scripts/params.py, also when sweeps.py is imported)

ROOT = Path(__file__).resolve().parent.parent


def pack_literal(values, width):
    """Sized hex Verilog literal of signed ints as `width`-bit fields, element 0 in the
    low bits (`[i*width +: width]`). Packs with shifts, so any width works; joining
    per-value hex strings only lines up when width is a multiple of 4."""
    mask = (1 << width) - 1
    packed = 0
    for i, v in enumerate(values):
        packed |= (v & mask) << (i * width)
    bits = width * len(values)
    return f"{bits}'h{packed:0{(bits + 3) // 4}x}"


def fir_synth_coeffs(n_taps, width):
    scale = 1 << (width - 1)
    taps = []
    for i in range(n_taps):
        # Spread magnitudes across ~0.3..0.9 full-scale so each tap is a
        # distinct value. Plain rounding: forcing low bits on only inflated the
        # constant multipliers (their cost grows with the set bits).
        frac = 0.3 + 0.6 * ((i + 1) / (n_taps + 1))
        val = min(int(round(frac * scale)), scale - 1)
        taps.append(val)
    return pack_literal(taps, width)


def quantize_coeffs(values, coeff_width):
    """Sized-hex Verilog literal for a table of floats in [-1, 1).

    Round to nearest. Exact zeros survive quantization -- lookahead zeroes
    every feedback tap that is not a multiple of PIPE, and those zeros are
    what shorten the recursive loop. Magnitudes >= 1 are clamped to the
    largest representable value (the filter then differs from `values`).
    """
    scale = 1 << (coeff_width - 1)
    taps = []
    for v in values:
        magnitude = int(round(abs(v) * scale))
        magnitude = min(magnitude, scale - 1)
        taps.append(-magnitude if v < 0 else magnitude)
    return pack_literal(taps, coeff_width)


# Total feedback sum|a| of the iir sweep's base filter. One base filter per N
# serves every look-ahead factor, so M/L sweep points are the same filter up
# to rounding. 0.34 is about the largest that keeps every look-ahead tap of the
# N=16, PIPE<=17 points inside Q1.(COEFF_WIDTH-1) (larger sums clip there) and
# leaves the 8-bit rounded response within a few % of the base filter;
# dv/test_sweep_coeffs.py checks this for every sweep point.
IIR_FEEDBACK_SUM = 0.34


def iir_base_coeffs(n_ff, n_fb, decay=0.9):
    """Float base filter for the iir sweep, before any lookahead transform.

    Feedforward is a dense alternating-sign ramp (as in fir_synth_coeffs). The
    feedback decays geometrically to sum|a| = IIR_FEEDBACK_SUM < 1, keeping
    every pole inside the unit circle. Look-ahead does not change the filter,
    but its taps are products of the feedback taps and grow with PIPE, so the
    feedback must be mild enough for them to fit the coefficient range.
    """
    b = [(0.2 + 0.6 * (i + 1) / (n_ff + 1)) * (1 if i % 2 == 0 else -1)
         for i in range(n_ff)]
    norm = sum(decay ** (i + 1) for i in range(n_fb))
    a = [IIR_FEEDBACK_SUM * ((-decay) ** (i + 1)) / norm for i in range(n_fb)]
    return b, a


def _poly_mul(p, q):
    out = [0j] * (len(p) + len(q) - 1)
    for i, pi in enumerate(p):
        for j, qj in enumerate(q):
            out[i + j] += pi * qj
    return out


def scattered_lookahead(coeff_b, coeff_a, factor):
    """Scattered look-ahead transform -- numpy-free port of
    dv/models/iir.IIRModel.scattered_lookahead (sweeps.py does not import from
    dv/, same as fft_twiddles).

    For H(z) = B(z)/A(z) with y[n] = sum b_i x[n-i] + sum a_i y[n-i-1]:
        A_L(z) = prod_{k=0..L-1} A(w^k z),  w = exp(j*2*pi/L)
        B_L(z) = B(z) * prod_{k=1..L-1} A(w^k z)
    A_L is a polynomial in z^-L, so only every L-th feedback tap is non-zero --
    that is what leaves iir.v an L-cycle recursive loop.
    """
    if factor <= 1:
        return list(coeff_b), list(coeff_a)

    den = [1.0 + 0j] + [-v + 0j for v in coeff_a]
    den_la = [1.0 + 0j]
    num_la = [v + 0j for v in coeff_b]

    for k in range(factor):
        omega_k = cmath.exp(2j * cmath.pi * k / factor)
        den_k = [den[m] * (omega_k ** m) for m in range(len(den))]
        den_la = _poly_mul(den_la, den_k)
        if k > 0:
            num_la = _poly_mul(num_la, den_k)

    num_la = [v / den_la[0] for v in num_la]
    den_la = [v / den_la[0] for v in den_la]

    tol = 1e-10
    if max(abs(v.imag) for v in num_la + den_la) > 1e-7:
        raise ValueError("scattered lookahead produced complex coefficients")

    def clean(v):
        return 0.0 if abs(v.real) < tol else v.real

    b_la = [clean(v) for v in num_la]
    a_la = [-clean(v) for v in den_la[1:]]
    return b_la, a_la


def iir_synth_params(n, pipe, coeff_width):
    """N_FF/N_FB/COEFFS_FF/COEFFS_FB for one iir sweep point.

    iir.v does no lookahead itself (see its header comment), so for PIPE = M+1
    the coefficients arrive pre-transformed and the tap counts pre-enlarged:
    N_FF_eff = N_FF + (PIPE-1)*N_FB, N_FB_eff = PIPE*N_FB. That area growth is
    what the M sweep trades against critical path.
    """
    b, a = iir_base_coeffs(n, n)
    b, a = scattered_lookahead(b, a, pipe)
    return {
        "N_FF": str(len(b)),
        "N_FB": str(len(a)),
        "COEFFS_FF": quantize_coeffs(b, coeff_width),
        "COEFFS_FB": quantize_coeffs(a, coeff_width),
    }



# Standard rate-1/2 (CODE_n=2, CODE_k=1) generator polynomials, in the usual
# OCTAL notation, indexed by constraint length. These are the textbook
# maximum-free-distance codes (Proakis Table 8.2-1 / the CCSDS-NASA K=7 pair):
#
#   K=3 (7,5)  K=4 (17,15)  K=5 (35,23)  K=6 (75,53)
#   K=7 (171,133)  K=8 (371,247)  K=9 (753,561)
#
# Bit-order convention, which is what makes the octal digits mean anything:
# viterbi_trellis.v forms enc_reg = {bits_in, state_in} (REG_W = CODE_k*CODE_K
# bits, MSB = the NEWEST input bit, LSB = the oldest state bit) and computes
# coded_bits[i] = ^(enc_reg & POLY[i*CODE_K +: CODE_K]). So generator bit
# CODE_K-1 (the octal literal's most significant bit) taps the current input
# and bit 0 taps the oldest register stage -- the standard "leftmost bit is the
# current input" reading of 171/133. Generator 0 is the LOW CODE_K bits of the
# emitted literal, so the binary string is assembled MSB-first, i.e. reversed.
VITERBI_RATE_HALF_GENERATORS = {
    3: (0o7, 0o5),
    4: (0o17, 0o15),
    5: (0o35, 0o23),
    6: (0o75, 0o53),
    7: (0o171, 0o133),
    8: (0o371, 0o247),
    9: (0o753, 0o561),
}


def viterbi_poly(code_k_constraint=3, code_n=2):
    """Sized-binary Verilog literal for viterbi_decoder's POLY parameter:
    generator i at [i*CODE_K +: CODE_K], generator 0 in the low bits.

    The literal is exactly CODE_n*CODE_K bits wide, so it resizes with CODE_K
    and never relies on the RTL default (which only describes K=3 and would be
    silently truncated/zero-extended for any other geometry -- see the warning
    in viterbi_decoder.v's header).
    """
    if code_n != 2:
        raise ValueError(
            f"viterbi_poly: only rate-1/n=1/2 generators are tabulated, got CODE_n={code_n}")
    taps = VITERBI_RATE_HALF_GENERATORS.get(code_k_constraint)
    if taps is None:
        raise ValueError(
            f"viterbi_poly: no generator defined for CODE_K={code_k_constraint} "
            f"(have {sorted(VITERBI_RATE_HALF_GENERATORS)})")
    for g in taps:
        assert g >> code_k_constraint == 0, (
            f"generator {g:#o} does not fit in CODE_K={code_k_constraint} bits")
    bits = "".join(f"{g:0{code_k_constraint}b}" for g in reversed(taps))
    return f"{code_n * code_k_constraint}'b{bits}"


def fft_twiddles(n, width):
    """Sized-hex Verilog literal for fft's TWIDDLES parameter: port of
    dv/models/fft.ideal_twiddles, packed (kept numpy-free here since sweeps.py
    doesn't otherwise depend on numpy). N/2 complex twiddles
    W_N^k = exp(-j*2*pi*k/N), quantized to Q1.(width-1) and packed
    [re0, im0, re1, im1, ...] LSB-first, matching fft.v's documented packing
    (twiddle k's re at [k*2*WIDTH +: WIDTH], im just above it). Without this,
    fft's default TWIDDLES is all-zero and the twiddle multipliers get pruned
    by opt, under-counting area.
    """
    def float_to_q(x, w):
        frac_bits = w - 1
        scale = 1 << frac_bits
        val = int(round(x * scale))
        min_val = -(1 << frac_bits)
        max_val = (1 << frac_bits) - 1
        return max(min_val, min(max_val, val))

    values = []
    for k in range(n // 2):
        angle = -2.0 * math.pi * k / n
        values.append(float_to_q(math.cos(angle), width))
        values.append(float_to_q(math.sin(angle), width))
    return pack_literal(values, width)


@dataclass
class ModuleConfig:
    file_list: str
    top_module: str
    n_param: str  # chparam name of the size knob swept as "N" below
    has_width: bool = True
    # extra parameter name->value pairs beyond {n_param, M, LANES, [WIDTH]},
    # e.g. coefficient/twiddle tables or coupled params (iir's N_FB).
    extra_params: Callable[[int, int, int, int], dict] = field(
        default=lambda N, M, L, WIDTH: {})
    # Upper bound on LANES for this module's L sweep, or None for no bound.
    max_lanes: int | None = None
    # Values the N sweep walks, or None for the shared DEFAULT_N_VALUES. Only
    # for modules whose size knob is not a "how many of these" count: viterbi's
    # is a constraint length, where the shared {1,2,4,...,64} is meaningless
    # (NUM_STATES = 2**(CODE_K-1)).
    n_values: list[int] | None = None
    # The N value the M and L sweeps pin, or None for the shared DEFAULT_N_PIN.
    # Same reason: those sweeps hold the size knob fixed, and 16 is not a
    # constraint length anyone would build.
    n_pin: int | None = None
    # M sweep overrides, for blocks where M has nothing to cut at LANES=1.
    m_values: list[int] | None = None
    l_pin: int | None = None
    # The MODULES key; callers set it with dataclasses.replace.
    name: str = ""


MODULES = {
    "lms": ModuleConfig(
        file_list="./rtl/lms/sources.f",
        top_module="lms", n_param="TAPS"),
    "vq_ts": ModuleConfig(
        file_list="./rtl/vq/sources_vq_ts.f",
        top_module="vq_ts", n_param="VEC_DIM",
        # CB_SIZE=64 fixed, VEC_DIM swept. CB_SIZE
        # must be an exact power of BRANCH and LANES must divide BRANCH, which
        # leaves BRANCH in {2,4,8}; 8 admits the most L points, {1,2,4,8}.
        extra_params=lambda N, M, L, WIDTH: {"CB_SIZE": "64", "BRANCH": "8"}),
    "viterbi": ModuleConfig(
        file_list="./rtl/viterbi/sources.f",
        # CODE_K is the size knob (NUM_STATES = 2**(CODE_k*(CODE_K-1))); TB_LEN
        # follows it (5*CODE_K, below) rather than being swept.
        top_module="viterbi_decoder", n_param="CODE_K", has_width=False,
        # 4..256 states. CODE_K is a constraint length, so the shared
        # DEFAULT_N_VALUES ladder does not apply. K=7 (171,133) is the de facto
        # standard code (GSM, IS-95, 802.11a/g, DVB, CCSDS); K=9 is CDMA2000
        # and deep space, and is the top of what this block is worth building.
        n_values=[3, 4, 5, 6, 7, 8, 9],
        # M and L sweep the K=3 code.
        n_pin=3,
        # M pipelines the merge tree, which has ceil(log2 LANES) levels (none at
        # LANES=1). Pin LANES=16 (4 levels) and sweep what the tree can absorb.
        l_pin=16,
        m_values=[0, 1, 2, 3, 4],
        # Min-plus look-ahead is linear in LANES. Only reachable (s,m,d) triples
        # are generated: a dense merge would be NUM_STATES**3 nodes, 262144 at
        # CODE_K=7 against 256 here.
        max_lanes=16,
        # POLY must track CODE_K or Verilog silently resizes the K=3 default.
        # TB_LEN = 5*CODE_K, the usual survivor depth, so every point is the decoder
        # one would build for that code (a fixed depth would under-size the survivor
        # memory of the large codes and weaken their decoding).
        extra_params=lambda N, M, L, WIDTH: {
            "POLY": viterbi_poly(N),
            "TB_LEN": str(5 * N),
        }),
    "fir": ModuleConfig(
        file_list="./rtl/fir/sources.f",
        top_module="fir", n_param="TAPS",
        extra_params=lambda N, M, L, WIDTH: {
            "COEFF_WIDTH": str(WIDTH),
            "COEFFS": fir_synth_coeffs(N, WIDTH),
        }),
    "iir": ModuleConfig(
        file_list="./rtl/iir/sources.f",
        top_module="iir", n_param="N_FF",
        # Applies scattered lookahead and overrides N_FF/N_FB; without it M sits
        # outside the recursion and the M sweep measures a flat critical path.
        # PIPE = max(M+1, LANES) keeps feedback taps off the lanes' combinational
        # chain, which couples M to LANES along the L sweep. See docs/cores.md.
        extra_params=lambda N, M, L, WIDTH: {
            "COEFF_WIDTH": str(WIDTH),
            **iir_synth_params(N, max(M + 1, L), WIDTH),
        }),
    "fft": ModuleConfig(
        file_list="./rtl/fft/sources.f",
        top_module="fft", n_param="N",
        extra_params=lambda N, M, L, WIDTH: {
            "TWIDDLES": fft_twiddles(N, WIDTH),
        }),
}


def build_chparams(N, M, L, WIDTH, cfg: ModuleConfig) -> str:
    params = {cfg.n_param: str(N), "M": str(M), "LANES": str(L)}
    if cfg.has_width:
        params["WIDTH"] = str(WIDTH)
    params.update(cfg.extra_params(N, M, L, WIDTH))
    # ";"-between-pairs / "="-within-pair: coefficient/twiddle literals are
    # sized-hex ("64'h2000...") and contain "'" but never ";" or "=".
    for k, v in params.items():
        assert ";" not in v and "=" not in v, f"CHPARAMS-unsafe value for {k}: {v!r}"
    return ";".join(f"{k}={v}" for k, v in params.items())


def sweep_index(cfg: ModuleConfig):
    """Every combo of every sweep of the module -> the sweep parameters it belongs to."""
    index = {}
    for param, space in design_spaces(cfg).values():
        for combo in space:
            index.setdefault(tuple(combo), []).append(param)
    return index


def illegal_reason(cfg: ModuleConfig, combo):
    """Why params.py rejects this combo's parameters, or None (also for modules it has no
    rules for)."""
    if cfg.name not in params.RULES:
        return None
    values = {}
    for kv in build_chparams(*combo, cfg).split(";"):
        key, value = kv.split("=", 1)
        if key not in params.TABLES.get(cfg.name, ()):
            values[key] = int(value)
    try:
        params.check(cfg.name, values)
    except params.ParamError as exc:
        return str(exc)
    return None


def selected_combos(cfg: ModuleConfig, only=None):
    """Combos of the selected sweeps, in sweep order, each once."""
    combos = {}
    for _, space in selected_sweeps(cfg, only).values():
        for combo in space:
            combos.setdefault(tuple(combo), None)
    return list(combos)


DEFAULT_N_VALUES = [1, 2, 4, 6, 8, 10, 12, 14, 16, 32, 64]  # , 128, 256
DEFAULT_N_PIN = 16      # N held fixed by the M and L sweeps
DEFAULT_M_VALUES = [0, 1, 2, 4, 6, 8, 10, 12, 14, 16]
DEFAULT_L_VALUES = [1, 2, 4, 6, 8, 10, 12, 14, 16]
DEFAULT_WIDTH = 8


def design_spaces(cfg: ModuleConfig):
    """sweep dir name -> (plot parameter, design space) for one module.

    Shared across every module except where cfg bounds it (max_lanes) or
    overrides the N column (n_values for the N sweep, n_pin for the value the
    M and L sweeps hold N at).
    """
    n_values = cfg.n_values if cfg.n_values is not None else DEFAULT_N_VALUES
    n_pin = cfg.n_pin if cfg.n_pin is not None else DEFAULT_N_PIN
    m_values = cfg.m_values if cfg.m_values is not None else DEFAULT_M_VALUES
    l_pin = cfg.l_pin if cfg.l_pin is not None else 1
    w = DEFAULT_WIDTH

    design_space_N = [(n, 0, 1, w) for n in n_values]
    design_space_M = [(n_pin, m, l_pin, w) for m in m_values]
    design_space_L = [(n_pin, 0, l, w) for l in DEFAULT_L_VALUES]

    if cfg.max_lanes is not None:
        design_space_L = [c for c in design_space_L if c[2] <= cfg.max_lanes]

    return {
        "N_sweep": ("N", design_space_N),
        "M_sweep": ("M", design_space_M),
        "L_sweep": ("L", design_space_L),
    }


def selected_sweeps(cfg: ModuleConfig, only=None):
    """design_spaces(cfg) restricted to the sweeps named in `only` ("N"/"M"/"L").

    Generating a single sweep is the common case when only that one is needed.
    """
    spaces = design_spaces(cfg)
    if not only:
        return spaces
    keep = {f"{p.upper()}_sweep" for p in only}
    unknown = keep - set(spaces)
    if unknown:
        raise SystemExit(f"unknown sweep(s): {sorted(unknown)}")
    return {k: v for k, v in spaces.items() if k in keep}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Benchmark sweep definitions of the cores.")
    ap.add_argument("--list", action="store_true",
                    help="print name, top module and file list of every core")
    args = ap.parse_args(argv)
    if args.list:
        for name, cfg in MODULES.items():
            print(f"{name}\t{cfg.top_module}\t{cfg.file_list}")
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
