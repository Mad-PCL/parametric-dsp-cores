#!/usr/bin/env python3
"""Generate plain Verilog-2005 for a dspgen core with fixed parameters.

    generate.py MODULE [PARAM=VALUE ...] [--coeffs FILE] [--poly G0,G1] [--name NAME] [-o FILE]
    generate.py MODULE --sweep [N,M,L] -o DIR
    generate.py --list

The output is one self-contained file: a header summarizing the interface, every RTL
source the core depends on in dependency order, with each helper module renamed
NAME__<module> so the file shares no module name with anything else, then the core's top
module renamed to NAME with every parameter fixed as its default. Parameters are checked
with scripts/params.py first; an illegal set writes nothing and exits 2. The resolved parameters, defaults used and any warnings go to stderr.

Coefficient tables are always supplied, never left at the RTL's all-zero default. Unless
given, they are the ones the benchmark sweeps (scripts/sweeps.py) use, so any sweep point
generates exactly the circuit that was benchmarked (--sweep writes them all). Python 3.10+
standard library only (numpy, if installed, adds an IIR stability check).
"""
import argparse
import csv
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import params  # noqa: E402
import sweeps  # noqa: E402

ROOT = sweeps.ROOT

# Generator parameters per module and their defaults: the sweeps' pinned point.
# IIR takes the base filter order N; the RTL's N_FF/N_FB are the look-ahead tap counts.
GEN_PARAMS = {
    "fir": {"TAPS": 16, "WIDTH": 8, "COEFF_WIDTH": None, "LANES": 1, "M": 0},
    "iir": {"N": 16, "WIDTH": 8, "COEFF_WIDTH": None, "LANES": 1, "M": 0},
    "fft": {"N": 16, "WIDTH": 8, "LANES": 1, "M": 0},
    "lms": {"TAPS": 16, "WIDTH": 8, "LANES": 1, "M": 0},
    "viterbi": {"CODE_K": 3, "CODE_n": 2, "TB_LEN": None, "LANES": 1, "M": 0},
    "vq_ts": {"VEC_DIM": 16, "CB_SIZE": 64, "BRANCH": 8, "WIDTH": 8, "LANES": 1, "M": 0,
              "CB_LATENCY": 0},
}
DERIVED = {"COEFF_WIDTH": "WIDTH", "TB_LEN": "5*CODE_K"}  # defaults that follow another
SIZE_KNOB = {"fir": "TAPS", "iir": "N", "fft": "N", "lms": "TAPS", "viterbi": "CODE_K",
             "vq_ts": "VEC_DIM"}
COMMON = ("Reset: rst is synchronous and active high. Lanes: lane l of a bus is "
          "[l*W +: W], lane 0 the oldest sample.")
INTERFACE = {
    "fir": [COMMON,
            "en = 0 freezes all state. data_in/data_out: LANES samples of WIDTH bits; "
            "ovf_pos_out/ovf_neg_out flag per-lane output saturation.",
            "y[n] = sum h[k]*x[n-k], rounded and saturated to WIDTH; COEFFS are "
            "Q1.(COEFF_WIDTH-1). Latency: M+1 cycles."],
    "iir": [COMMON,
            "en = 0 freezes all state. data_in/data_out: LANES samples of WIDTH bits; "
            "ovf_pos_out/ovf_neg_out flag per-lane output saturation.",
            "y[n] = sum b[i]*x[n-i] + sum a[i]*y[n-1-i] (a = scipy's -a[1:]), rounded and "
            "saturated to WIDTH; coefficients are Q1.(COEFF_WIDTH-1). Scattered look-ahead "
            "by P = max(M+1, LANES) was applied: N_FF/N_FB are the transformed tap counts. "
            "Latency: M+1 cycles."],
    "fft": [COMMON + " No en.",
            "data_in/data_out: LANES complex samples, lane l re at [l*2*WIDTH +: WIDTH], im "
            "just above. Output = fft(x)/N.",
            "Framing (no valid/start input): the first cycle with rst low is idle; frame 0's "
            "x[0..LANES-1] arrive on the next cycle, then frames follow every N/LANES "
            "cycles back to back.",
            "Output is bit-reversed: a frame's first result appears N/LANES-1+log2(N/LANES)*M "
            "cycles after its first input; output cycle c, lane l carries "
            "X[bitrev(c*LANES+l)]. Inputs with |x| <= full scale stay within truncation "
            "error (docs/cores.md)."],
    "lms": [COMMON,
            "en = 0 freezes all state. data_in, desired_in, data_out: LANES samples of WIDTH "
            "bits; mu: run-time step size, Q1.(WIDTH-1). Weights reset to 0.",
            "data_out = w.u (estimate of desired_in), latency 1 cycle; "
            "w[n] = w[n-max(M,1)] + mu*sum e[n-M]*u[n-M] (docs/cores.md)."],
    "viterbi": [COMMON + " No en: valid_in qualifies each cycle; ready_out is always 1.",
                "data_in: LANES received symbols of CODE_n hard bits; data_out: LANES "
                "decoded bits with valid_out. Rate 1/CODE_n, CODE_k = 1.",
                "Latency: M + ceil(TB_LEN/LANES) + 3 accepted cycles. TB_LEN ~ 5*CODE_K or "
                "more for full accuracy (docs/cores.md)."],
    "vq_ts": [COMMON,
              "One search per reset: vec_in must not change during a search; index_out is "
              "valid while index_valid_out is high (until the next rst). Greedy tree descent.",
              "Codebook is external, level-major tree order (docs/cores.md): the core drives "
              "cb_addr_out and reads LANES centroids on cb_data_in CB_LATENCY cycles later; "
              "with CB_LATENCY > 0, cb_en_out must drive the memory's enable.",
              "Latency: LEVELS*(BRANCH/LANES + M + CB_LATENCY) cycles from reset."],
}
VERILOG_KEYWORDS = set("""always and assign begin buf case casex casez cmos deassign default defparam
disable edge else end endcase endfunction endgenerate endmodule endprimitive endspecify
endtable endtask event for force forever fork function generate genvar if initial inout
input integer join localparam macromodule module nand negedge nmos nor not or output
parameter posedge reg release repeat signed specify supply0 supply1 table task time tri
wait while wire xor""".split())


class GenError(ValueError):
    """The request cannot be generated; nothing is written."""


# ---- parameters -------------------------------------------------------------------

def resolve(module, overrides):
    """Generator parameters with defaults filled in; unknown names are errors."""
    if module not in GEN_PARAMS:
        raise GenError(f"unknown module {module!r} (have {', '.join(GEN_PARAMS)})")
    unknown = sorted(set(overrides) - set(GEN_PARAMS[module]))
    if unknown:
        raise GenError(f"{module}: unknown parameter(s) {', '.join(unknown)} "
                       f"(have {', '.join(GEN_PARAMS[module])})")
    g = dict(GEN_PARAMS[module])
    g.update(overrides)
    if "COEFF_WIDTH" in g and g["COEFF_WIDTH"] is None:
        g["COEFF_WIDTH"] = g["WIDTH"]
    if "TB_LEN" in g and g["TB_LEN"] is None:
        g["TB_LEN"] = 5 * g["CODE_K"]
    return g


def clipped(values, width):
    scale = 1 << (width - 1)
    return [v for v in values if round(abs(v) * scale) > scale - 1]


def viterbi_poly(k, n, gens):
    """POLY literal: the given octal generators, or the standard rate-1/2 code for k."""
    if gens is None:
        if n != 2 or k not in sweeps.VITERBI_RATE_HALF_GENERATORS:
            raise GenError(f"viterbi: no standard generators for CODE_K={k} CODE_n={n} "
                           f"(rate 1/2, CODE_K 3..9 are built in); pass --poly")
        return sweeps.viterbi_poly(k, n)
    if len(gens) != n:
        raise GenError(f"viterbi: --poly has {len(gens)} generator(s), CODE_n={n}")
    if any(g >> k or g == 0 for g in gens):
        raise GenError(f"viterbi: each generator must be non-zero and fit CODE_K={k} bits")
    return f"{n * k}'b" + "".join(f"{g:0{k}b}" for g in reversed(gens))


def rtl_params(module, g, coeffs=None, poly=None):
    """RTL parameter name -> Verilog value string for the core's top, plus warnings.
    With the defaults this is exactly what sweeps.py's sweeps pass to chparam."""
    precheck = dict(g)
    if module == "iir":
        precheck.pop("N", None)
        precheck["N_FF"], precheck["N_FB"] = ((len(coeffs[0]), len(coeffs[1])) if coeffs
                                              else (g["N"], g["N"]))
    try:
        params.check(module, precheck)  # before any table is computed from the sizes
    except params.ParamError as exc:
        raise GenError(str(exc)) from exc
    warnings = []
    if module == "fir":
        cw = g["COEFF_WIDTH"]
        if coeffs is None:
            table = sweeps.fir_synth_coeffs(g["TAPS"], cw)
        else:
            if len(coeffs[0]) != g["TAPS"]:
                raise GenError(f"fir: {len(coeffs[0])} coefficients for TAPS={g['TAPS']}")
            if clipped(coeffs[0], cw):
                raise GenError(f"fir: coefficients outside [-1, 1) at COEFF_WIDTH={cw}: "
                               f"{clipped(coeffs[0], cw)}")
            table = sweeps.quantize_coeffs(coeffs[0], cw)
        rp = {"TAPS": g["TAPS"], "M": g["M"], "LANES": g["LANES"], "WIDTH": g["WIDTH"],
              "COEFF_WIDTH": cw, "COEFFS": table}
    elif module == "iir":
        cw = g["COEFF_WIDTH"]
        b, a = sweeps.iir_base_coeffs(g["N"], g["N"]) if coeffs is None else coeffs
        pipe = max(g["M"] + 1, g["LANES"])
        b_la, a_la = sweeps.scattered_lookahead(b, a, pipe)
        errors, more = params.check_iir_taps(b_la, a_la, cw)
        if errors:
            raise GenError(f"iir: look-ahead by P={pipe}: " + "; ".join(errors) + ". This "
                           "core's coefficients lie in [-1, 1): a filter with a feedback "
                           "tap >= 1 (e.g. a low-cutoff biquad) cannot be represented, and "
                           "look-ahead (larger M or LANES) makes the taps larger")
        warnings += more
        rp = {"N_FF": len(b_la), "M": g["M"], "LANES": g["LANES"], "WIDTH": g["WIDTH"],
              "COEFF_WIDTH": cw, "N_FB": len(a_la),
              "COEFFS_FF": sweeps.quantize_coeffs(b_la, cw),
              "COEFFS_FB": sweeps.quantize_coeffs(a_la, cw)}
    elif module == "fft":
        rp = {"N": g["N"], "M": g["M"], "LANES": g["LANES"], "WIDTH": g["WIDTH"]}
        if params.pow2(g["N"]) and g["N"] >= 2 and g["WIDTH"] >= 2:
            rp["TWIDDLES"] = sweeps.fft_twiddles(g["N"], g["WIDTH"])
    elif module == "lms":
        rp = {"TAPS": g["TAPS"], "M": g["M"], "LANES": g["LANES"], "WIDTH": g["WIDTH"]}
    elif module == "viterbi":
        rp = {"CODE_K": g["CODE_K"], "M": g["M"], "LANES": g["LANES"], "TB_LEN": g["TB_LEN"],
              "CODE_n": g["CODE_n"], "CODE_k": 1}
        if g["CODE_K"] >= 2 and g["CODE_n"] >= 1:
            rp["POLY"] = viterbi_poly(g["CODE_K"], g["CODE_n"], poly)
    else:  # vq_ts
        rp = {k: g[k] for k in ("VEC_DIM", "M", "LANES", "WIDTH", "CB_SIZE", "BRANCH",
                                "CB_LATENCY")}
    try:
        warnings = params.check(module, {k: v for k, v in rp.items()
                                         if k not in params.TABLES.get(module, ())}) + warnings
    except params.ParamError as exc:
        raise GenError(str(exc)) from exc
    return {k: str(v) for k, v in rp.items()}, warnings


# ---- Verilog assembly ----------------------------------------------------------------

def sources(file_list):
    f = (ROOT / file_list).resolve()
    return [(f.parent / line.strip()).resolve() for line in f.read_text().splitlines()
            if line.strip() and not line.strip().startswith("#")]


def _code_end(text, i, stop, eof_ok=False):
    """Scan from i over a Verilog expression to the first top-level character in `stop`
    (or an unmatched closing bracket, or the end of text if eof_ok), skipping comments.
    Returns (end, index of the last code character)."""
    depth, last = 0, i - 1
    while i < len(text):
        if text.startswith("//", i):
            i = text.index("\n", i)
            continue
        if text.startswith("/*", i):
            i = text.index("*/", i) + 2
            continue
        c = text[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                return i, last
            depth -= 1
        elif depth == 0 and c in stop:
            return i, last
        if not c.isspace():
            last = i
        i += 1
    if eof_ok:
        return i, last
    raise GenError("unterminated parameter list")


def set_parameters(text, top, values):
    """Rewrite the defaults of `top`'s parameters to `values` (name -> Verilog string)."""
    start = re.search(rf"^\s*module\s+{top}\s*#\s*\(", text, re.M)
    if not start:
        raise GenError(f"no parameterized module {top}")
    end, _ = _code_end(text, start.end(), "")
    header = text[start.end():end]
    for name, value in values.items():
        m = re.search(rf"\bparameter\b[^;=]*?\b{re.escape(name)}\s*=(?!=)", header)
        if not m:
            raise GenError(f"{top} has no parameter {name}")
        _, last = _code_end(header, m.end(), ",", eof_ok=True)
        header = header[:m.end()] + f" {value}" + header[last + 1:]
    return text[:start.end()] + header + text[end:]


def check_name(name, taken):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise GenError(f"--name {name!r} is not a Verilog identifier")
    if name in VERILOG_KEYWORDS or name in taken:
        raise GenError(f"--name {name!r} is a Verilog keyword or a bundled module name")


def git_version():
    try:
        r = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT,
                           capture_output=True, text=True, timeout=5)
        return r.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def emit(module, gparams, rparams, warnings, name, command, choices=()):
    cfg = sweeps.MODULES[module]
    files = sources(cfg.file_list)
    texts = [f.read_text() for f in files]
    names = [re.search(r"^\s*module\s+(\w+)", t, re.M).group(1) for t in texts]
    check_name(name, set(names) - {cfg.top_module})
    helpers = [n for n in names if n != cfg.top_module]
    head = [f"// {name}: dspgen `{module}` core ({cfg.top_module}), plain Verilog-2005.",
            f"// Generated by scripts/generate.py from dspgen {git_version()}:",
            f"//   {command}",
            "// Parameters: " + ", ".join(f"{k}={v}" for k, v in gparams.items()),
            "// Fixed as the top module's defaults below (tables abbreviated here): "
            + ", ".join(f"{k}={v if len(v) <= 24 else v[:21] + '...'}"
                        for k, v in rparams.items()),
            "// They are fixed at generation: to change them, regenerate; do not override them",
            "// when instantiating (the coefficient tables would not resize to match)."]
    head += [f"// {c}" for c in choices]
    head += [f"// WARNING: {w}" for w in warnings]
    head += ["//", "// Interface:"] + [f"//   {line}" for line in INTERFACE[module]]
    head += ["//   Full detail: the top module's header comment below and docs/cores.md.",
             "//",
             f"// Bundled sources (dependency order), helper modules renamed {name}__<module>: "
             + ", ".join(str(f.relative_to(ROOT)) for f in files), ""]
    parts = ["\n".join(head)]
    for f, text, mod in zip(files, texts, names):
        for h in helpers:  # declarations and instantiations; signal names are untouched
            text = re.sub(rf"^(\s*module\s+){h}\b", rf"\g<1>{name}__{h}", text, flags=re.M)
            text = re.sub(rf"^(\s*){h}(\s*(?:#|[A-Za-z_]))", rf"\g<1>{name}__{h}\2", text,
                          flags=re.M)
        rel = f.relative_to(ROOT)
        if mod == cfg.top_module:
            text = set_parameters(text, mod, rparams)
            text = re.sub(rf"^(\s*)module\s+{mod}\b", rf"\g<1>module {name}", text, count=1,
                          flags=re.M)
            parts.append(f"// --- {rel} (top, renamed to {name}) ---\n{text}")
        else:
            parts.append(f"// --- {rel} (as {name}__{mod}) ---\n{text}")
    return "\n".join(parts)


# ---- command line ------------------------------------------------------------------

def read_coeffs(path, module):
    rows = []
    for line in Path(path).read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            rows.append([float(x) for x in re.split(r"[,\s]+", line) if x])
    if module == "fir":
        return [[v for row in rows for v in row]]
    if module == "iir":
        if len(rows) != 2:
            raise GenError("iir --coeffs: two lines expected, b then a (scipy convention)")
        b, a = rows
        if not a or a[0] == 0:
            raise GenError("iir --coeffs: a[0] must be non-zero (scipy convention, usually 1)")
        if len(a) < 2:
            raise GenError("iir --coeffs: a has no feedback taps; that is an FIR, use fir")
        # scipy: a[0] y[n] = sum b x - sum_{i>=1} a[i] y[n-i]; this core adds its feedback.
        return [[v / a[0] for v in b], [-v / a[0] for v in a[1:]]]
    raise GenError(f"{module} takes no --coeffs")


def parse_assignments(items):
    out = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep:
            raise GenError(f"expected PARAM=VALUE, got {item!r}")
        try:
            out[key] = int(value, 0)
        except ValueError:
            raise GenError(f"{key}: {value!r} is not an integer") from None
    return out


def default_name(module, g, coeffs=None):
    name = module + "_" + "_".join(f"{k.lower()}{v}" for k, v in g.items())
    if module == "iir" and coeffs is not None:
        name += f"_b{len(coeffs[0])}_a{len(coeffs[1]) + 1}"
    return name


def generate_one(module, overrides, coeffs=None, poly=None, name=None, command=""):
    """(top name, file text, [(kind, message)]) with kind "warning" or "note"."""
    g = resolve(module, overrides)
    choices, notes = [], []
    if coeffs is not None and module == "fir":
        if "TAPS" in overrides and overrides["TAPS"] != len(coeffs[0]):
            raise GenError(f"fir: TAPS={overrides['TAPS']} but --coeffs has {len(coeffs[0])}")
        g["TAPS"] = len(coeffs[0])
        choices.append("Coefficients from --coeffs.")
    if coeffs is not None and module == "iir":
        if "N" in overrides:
            raise GenError("iir: N is the order of the built-in filter; with --coeffs the "
                           "filter comes from the file, so drop N")
        del g["N"]
        choices.append(f"Base filter from --coeffs: {len(coeffs[0])} b, {len(coeffs[1]) + 1} a "
                       "coefficients (scipy convention).")
    if coeffs is None and module in ("fir", "iir"):
        choices.append("Coefficients: the benchmark sweeps' placeholders (scripts/sweeps.py), "
                       "not a designed filter.")
        notes.append("no --coeffs: using the benchmark sweeps' placeholder coefficients, "
                     "not a designed filter")
    rparams, warnings = rtl_params(module, g, coeffs, poly)
    if module == "iir":
        pipe = max(g["M"] + 1, g["LANES"])
        if pipe > 1:
            nb, na = (len(coeffs[0]), len(coeffs[1])) if coeffs else (g["N"], g["N"])
            notes.append(f"look-ahead P={pipe} (max(M+1, LANES)): {nb} b / {na} feedback taps "
                         f"become N_FF={rparams['N_FF']} / N_FB={rparams['N_FB']}")
    defaults = [k for k in g if k not in overrides and not (module == "fir" and k == "TAPS"
                                                            and coeffs is not None)]
    notes.insert(0, f"{module}: " + " ".join(f"{k}={v}" for k, v in g.items())
                 + (f" (defaults: {', '.join(defaults)})" if defaults else ""))
    name = name or default_name(module, g, coeffs)
    text = emit(module, g, rparams, warnings, name, command, choices)
    return name, text, [("note", n) for n in notes] + [("warning", w) for w in warnings]


def sweep(module, only, out_dir, command):
    cfg = sweeps.MODULES[module]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    index = sweeps.sweep_index(cfg)
    rows, skipped = [], 0
    for combo in sweeps.selected_combos(cfg, only):
        n, m, lanes, width = combo
        overrides = {SIZE_KNOB[module]: n, "M": m, "LANES": lanes}
        if "WIDTH" in GEN_PARAMS[module]:
            overrides["WIDTH"] = width
        name = f"{module}_N{n}_M{m}_L{lanes}" + (f"_W{width}" if "WIDTH" in overrides else "")
        try:
            _, text, _ = generate_one(module, overrides, name=name, command=command)
        except GenError as exc:
            print(f"skip {name}: {exc}", file=sys.stderr)
            skipped += 1
            continue
        (out_dir / f"{name}.v").write_text(text)
        rows.append({"file": f"{name}.v", **resolve(module, overrides),
                     "sweeps": " ".join(index[tuple(combo)])})
    with open(out_dir / "index.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["file", *GEN_PARAMS[module], "sweeps"])
        w.writeheader()
        w.writerows(rows)
    print(f"{module}: wrote {len(rows)} files and index.csv to {out_dir}"
          + (f", skipped {skipped} illegal sweep point(s)" if skipped else ""))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("module", nargs="?", help=", ".join(GEN_PARAMS))
    ap.add_argument("assign", nargs="*", metavar="PARAM=VALUE")
    ap.add_argument("--coeffs", help="fir: real taps in [-1, 1); iir: two lines, b then a "
                    "in scipy's convention (a[0] = 1)")
    ap.add_argument("--poly", help="viterbi: octal generators, e.g. 171,133")
    ap.add_argument("--name", help="top module name (default: module and parameters)")
    ap.add_argument("-o", "--output", help="output file (directory with --sweep)")
    ap.add_argument("--sweep", nargs="?", const="all", metavar="N,M,L",
                    help="write every legal point of the benchmark sweeps")
    ap.add_argument("--list", action="store_true", help="modules, parameters and defaults")
    args = ap.parse_args(argv)
    command = "generate.py " + " ".join(argv if argv is not None else sys.argv[1:])
    try:
        if args.list:
            for mod, ps in GEN_PARAMS.items():
                print(f"{mod:8} " + " ".join(f"{k}={DERIVED.get(k, v) if v is None else v}"
                                             for k, v in ps.items()))
            return 0
        if not args.module:
            ap.error("MODULE is required")
        if args.sweep:
            if not args.output or args.assign or args.coeffs or args.poly or args.name:
                raise GenError("--sweep takes only -o DIR")
            only = None if args.sweep == "all" else args.sweep.split(",")
            sweep(args.module, only, args.output, command)
            return 0
        coeffs = read_coeffs(args.coeffs, args.module) if args.coeffs else None
        poly = [int(x, 8) for x in args.poly.split(",")] if args.poly else None
        if poly and args.module != "viterbi":
            raise GenError("--poly is for viterbi")
        name, text, messages = generate_one(args.module, parse_assignments(args.assign),
                                            coeffs, poly, args.name, command)
        out = Path(args.output or f"{name}.v")
        out.write_text(text)
        for kind, msg in messages:
            print(f"{kind}: {msg}", file=sys.stderr)
        print(f"wrote {out} (top module {name})")
        return 0
    except (GenError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
