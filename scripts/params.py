"""Parameter rules for the cores: what each RTL top accepts, plus the release policy.

`check(module, params)` returns warnings and raises ParamError listing every error. The
RTL rejects the same illegal values at elaboration (see the ERROR_* guards in each top and
dv/test_rtl_params.py); checking here first gives a readable message before any tool
runs. Module names are sweeps.py's: fir, iir, fft, lms, viterbi, vq_ts.
"""


class ParamError(ValueError):
    """One or more parameters are illegal; str() lists them all."""


def pow2(x):
    return x >= 1 and x & (x - 1) == 0


def clog2(x):
    return (x - 1).bit_length()


DEFAULTS = {
    "fir": dict(TAPS=2, WIDTH=16, COEFF_WIDTH=None, LANES=1, M=0),
    "iir": dict(N_FF=2, N_FB=2, M=0, LANES=1, WIDTH=16, COEFF_WIDTH=None),
    "fft": dict(WIDTH=16, N=8, LANES=1, M=0),
    "lms": dict(TAPS=2, M=0, LANES=1, WIDTH=16),
    "viterbi": dict(CODE_K=3, CODE_n=2, CODE_k=1, TB_LEN=20, M=0, LANES=1),
    "vq_ts": dict(CB_SIZE=256, VEC_DIM=16, WIDTH=16, BRANCH=2, LANES=1, M=0, CB_LATENCY=0),
}
# Table parameters the generator fills in; accepted here but not range-checked.
TABLES = {"fir": {"COEFFS"}, "iir": {"COEFFS_FF", "COEFFS_FB"}, "fft": {"TWIDDLES"},
          "viterbi": {"POLY"}}


def _fir(p, err, warn):
    if p["TAPS"] < 1:
        err.append("TAPS must be >= 1")
    if p["WIDTH"] < 2:
        err.append("WIDTH must be >= 2")
    if p["COEFF_WIDTH"] < 2:
        err.append("COEFF_WIDTH must be >= 2")
    if p["LANES"] < 1:
        err.append("LANES must be >= 1")
    if p["M"] < 0:
        err.append("M must be >= 0")


def _iir(p, err, warn):
    for k in ("N_FF", "N_FB", "LANES"):
        if p[k] < 1:
            err.append(f"{k} must be >= 1")
    for k in ("WIDTH", "COEFF_WIDTH"):
        if p[k] < 2:
            err.append(f"{k} must be >= 2")
    if p["M"] < 0:
        err.append("M must be >= 0")


def _fft(p, err, warn):
    if p["WIDTH"] < 2:
        err.append("WIDTH must be >= 2")
    if p["N"] < 2 or not pow2(p["N"]):
        err.append("N must be a power of two and >= 2")
    if not pow2(p["LANES"]):
        err.append("LANES must be a power of two and >= 1")
    elif p["LANES"] > p["N"]:
        err.append("LANES must be <= N")
    if p["M"] < 0:
        err.append("M must be >= 0")


def _lms(p, err, warn):
    if p["TAPS"] < 1:
        err.append("TAPS must be >= 1")
    if p["WIDTH"] < 2:
        err.append("WIDTH must be >= 2")
    if p["LANES"] < 1:
        err.append("LANES must be >= 1")
    if p["M"] < 0:
        err.append("M must be >= 0")


def _viterbi(p, err, warn):
    if p["CODE_K"] < 2:
        err.append("CODE_K must be >= 2")
    if p["CODE_n"] < 1:
        err.append("CODE_n must be >= 1")
    if p["CODE_k"] != 1:
        err.append("CODE_k must be 1 (CODE_k > 1 encodes a degenerate code)")
    if p["TB_LEN"] < 1:
        err.append("TB_LEN must be >= 1")
    if p["M"] < 0:
        err.append("M must be >= 0")
    if p["LANES"] < 1:
        err.append("LANES must be >= 1")
    if not err and p["TB_LEN"] < 5 * p["CODE_K"]:
        warn.append(f"TB_LEN={p['TB_LEN']} is below the usual 5*CODE_K={5 * p['CODE_K']}: "
                    "decoding is legal but loses accuracy on noisy input")


def _vq_ts(p, err, warn):
    if p["BRANCH"] < 2 or not pow2(p["BRANCH"]):
        err.append("BRANCH must be a power of two and >= 2")
    if p["CB_SIZE"] < p["BRANCH"] or not pow2(p["CB_SIZE"]):
        err.append("CB_SIZE must be a power of two and >= BRANCH")
    elif pow2(p["BRANCH"]) and p["BRANCH"] >= 2 and clog2(p["CB_SIZE"]) % clog2(p["BRANCH"]):
        err.append("CB_SIZE must be an exact power of BRANCH")
    if p["LANES"] < 1 or p["BRANCH"] % max(p["LANES"], 1):
        err.append("LANES must be >= 1 and divide BRANCH")
    if p["VEC_DIM"] < 1:
        err.append("VEC_DIM must be >= 1")
    if p["WIDTH"] < 2:
        err.append("WIDTH must be >= 2")
    if p["M"] < 0:
        err.append("M must be >= 0")
    if p["CB_LATENCY"] < 0:
        err.append("CB_LATENCY must be >= 0")


RULES = {"fir": _fir, "iir": _iir, "fft": _fft, "lms": _lms, "viterbi": _viterbi,
         "vq_ts": _vq_ts}


def check(module, params):
    """Warnings for `params` (RTL parameter name -> value) of `module`; ParamError if any
    parameter is unknown, not an integer, or illegal. Missing parameters take the RTL
    default."""
    if module not in RULES:
        raise ParamError(f"unknown module {module!r} (have {', '.join(RULES)})")
    tables = TABLES.get(module, set())
    unknown = sorted(set(params) - set(DEFAULTS[module]) - tables)
    if unknown:
        raise ParamError(f"{module}: unknown parameter(s) {', '.join(unknown)}")
    p = dict(DEFAULTS[module])
    p.update({k: v for k, v in params.items() if k not in tables})
    if "COEFF_WIDTH" in p and p["COEFF_WIDTH"] is None:
        p["COEFF_WIDTH"] = p["WIDTH"]
    bad = [k for k, v in p.items() if not isinstance(v, int) or isinstance(v, bool)]
    if bad:
        raise ParamError(f"{module}: {', '.join(bad)} must be integers")
    err, warn = [], []
    RULES[module](p, err, warn)
    if err:
        raise ParamError(f"{module}: " + "; ".join(err))
    return warn


def check_iir_taps(b, a, coeff_width):
    """Errors for look-ahead taps (floats, real value) whose rounded magnitude exceeds
    (2^(coeff_width-1) - 1) / 2^(coeff_width-1), the limit sweeps.py's quantize_coeffs
    clamps to, plus a warning when the rounded feedback is not
    stable. Returns (errors, warnings)."""
    scale = 1 << (coeff_width - 1)
    clipped = [v for v in list(b) + list(a) if round(abs(v) * scale) > scale - 1]
    errors = []
    if clipped:
        errors.append(f"{len(clipped)} tap(s) outside [-1, 1) at COEFF_WIDTH={coeff_width} "
                      f"(largest {max(map(abs, clipped)):.3f}); the filter would be clamped")
    warnings = []
    a_q = [round(v * scale) / scale for v in a]
    if any(a_q):
        import numpy as np  # only needed for the pole check
        radius = max(abs(np.roots([1.0] + [-x for x in a_q])))
        if radius >= 1:
            warnings.append(f"rounded feedback has a pole at radius {radius:.3f} >= 1: unstable")
    return errors, warnings
