"""Presence puts dv/uvm on sys.path so suites can import the kit.

UVM_SUBSET=ci keeps each core's edge configs and drops the seeded random ones (a quick run)."""
import os
import re


def pytest_collection_modifyitems(config, items):
    if os.environ.get("UVM_SUBSET") != "ci":
        return
    keep, drop = [], []
    for item in items:
        spec = getattr(item, "callspec", None)
        cfg = spec.params.get("c") if spec else None
        tag = cfg.get("tag", "") if isinstance(cfg, dict) else ""
        (drop if re.fullmatch(r"r\d+", tag) else keep).append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = keep
