"""pytest-side glue: build a DUT under icarus and run a pyuvm cocotb module on it."""
import multiprocessing as mp
import os
import random
import re
import shutil
import signal
import xml.etree.ElementTree as ET
from pathlib import Path

DV = Path(__file__).resolve().parents[2]
UVM = DV / "uvm"


def parse_filelist(path):
    """Return (sources, incdirs) as absolute paths; entries are relative to the .f file."""
    path = Path(path)
    srcs, incs = [], []
    for line in path.read_text().splitlines():
        line = line.split("//")[0].split("#")[0].strip()
        if not line:
            continue
        if line.startswith("+incdir+"):
            incs.append(str((path.parent / line[8:]).resolve()))
        elif line.startswith("-I"):
            incs.append(str((path.parent / line[2:]).resolve()))
        elif line[0] not in "+-":
            srcs.append(str((path.parent / line).resolve()))
    return srcs, incs


def _child(kwargs, conn):
    os.setsid()
    # cocotb_test lets os.environ override extra_env (make exports UVM_SEED empty when unset)
    os.environ.update(kwargs["extra_env"])
    import cocotb_test.simulator as sim
    try:
        conn.send(("ok", str(sim.run(**kwargs))))
    except BaseException as e:  # noqa: BLE001 - SystemExit from a failed sim must be caught too
        conn.send(("fail", f"{type(e).__name__}: {e}"))


def run_child(kwargs, timeout):
    """Run cocotb_test in a spawned child (own process group, killed on hang)."""
    ctx = mp.get_context("spawn")
    rx, tx = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_child, args=(kwargs, tx))
    proc.start()
    status = None
    for _ in range(timeout):
        if rx.poll(1):
            status = rx.recv()
            break
        if not proc.is_alive():
            if rx.poll(0):
                status = rx.recv()
                break
            return "fail", f"child exited with code {proc.exitcode} without a result"
    if status is None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.join()
        return "hang", f"no result after {timeout}s"
    proc.join(10)
    if proc.is_alive():
        os.killpg(proc.pid, signal.SIGKILL)
    return status


def failures(sim_dir):
    """'<test>: <message>' for each failed/errored cocotb case in the newest results.xml."""
    out = []
    try:
        newest = max(Path(sim_dir).glob("*results.xml"), key=lambda f: f.stat().st_mtime)
        for tc in ET.parse(newest).iter("testcase"):
            for tag in ("failure", "error"):
                f = tc.find(tag)
                if f is not None:
                    msg = f.get("error_msg") or f.get("message") or (f.text or "").strip()
                    out.append(f"{tc.get('name')}: {msg}")
    except (OSError, ValueError, ET.ParseError):
        pass
    return out


def rtl_dir():
    return Path(os.environ.get("DSPGEN_RTL_DIR") or DV.parent / "rtl")


def sim_root():
    return Path(os.environ.get("UVM_SIM_ROOT") or DV / "sim_build")


def case_dir(name):
    return sim_root() / ("uvm_" + re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-"))


def run_case(filelist, toplevel, tb_module, *, name, parameters, tb_dir, extra_env=None,
             timeout=900):
    """Compile rtl/<filelist> (a .f list or a single .v) with `parameters` into a fresh case dir and run `tb_module`.

    Raises AssertionError (with the failing cocotb cases and the seed) on failure or hang.
    """
    if filelist.endswith(".f"):
        srcs, incs = parse_filelist(rtl_dir() / filelist)
    else:
        srcs, incs = [str(rtl_dir() / filelist)], []
    sim_dir = case_dir(name)
    shutil.rmtree(sim_dir, ignore_errors=True)
    sim_dir.mkdir(parents=True)
    ts = sim_dir / "timescale.v"
    ts.write_text("`timescale 1ns/1ps\n")
    seed = int(os.environ.get("UVM_SEED") or random.SystemRandom().randrange(1 << 31))
    env = {"UVM_SEED": str(seed), **(extra_env or {})}
    if os.environ.get("UVM_ITEMS"):
        env["UVM_ITEMS"] = os.environ["UVM_ITEMS"]
    kwargs = dict(simulator="icarus", verilog_sources=[str(ts)] + srcs, includes=incs,
                  toplevel=toplevel, toplevel_lang="verilog", module=tb_module,
                  python_search=[str(DV), str(UVM), str(tb_dir)],
                  parameters={k: str(v) for k, v in parameters.items()},
                  compile_args=["-g2012"],
                  sim_build=str(sim_dir), work_dir=str(sim_dir),
                  extra_env=env)
    print(f"UVM_SEED={seed} case={name}", flush=True)
    status, info = run_child(kwargs, timeout)
    hint = f"reproduce with UVM_SEED={seed} (case {name})"
    if status != "ok":
        raise AssertionError(f"{status}: {info}\n" + "\n".join(failures(sim_dir)) + f"\n{hint}")
    ran = [tc.get("name") for tc in ET.parse(info).iter("testcase")
           if tc.find("skipped") is None]
    assert ran, "no cocotb test ran"
    return seed, ran
