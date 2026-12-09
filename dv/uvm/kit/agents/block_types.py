"""Types of the block agent: port map, sequence item, observation, bus packing."""
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time
from pyuvm import uvm_sequence_item


def pack(values, width):
    mask = (1 << width) - 1
    out = 0
    for i, v in enumerate(values):
        out |= (v & mask) << (i * width)
    return out


def unpack(flat, count, width, signed):
    mask = (1 << width) - 1
    out = []
    for i in range(count):
        v = (flat >> (i * width)) & mask
        if signed and v >> (width - 1):
            v -= 1 << width
        out.append(v)
    return out


def read_bus(handle, count, width, signed):
    """Lane list, or None when any bit is X/Z."""
    val = handle.value
    if not val.is_resolvable:
        return None
    return unpack(int(val), count, width, signed)


class BlockCfg:
    """Port map. outs: (name, count, elem_width, signed) per output bus; outs[0] is the data.

    en / rst / clk may be None (port absent; clk=None runs a virtual 10 ns clock for
    combinational blocks). extra_ins: (name, count, elem_width, signed) input buses besides
    data_in. sample="pre" reads outputs just before the rising edge (Mealy outputs); "post"
    reads them just after it.
    """

    def __init__(self, lanes, width, *, data_in="data_in", outs=None, en="en", rst="rst",
                 clk="clk", reset_cycles=2, din_signed=True, extra_ins=(), sample="post"):
        self.lanes, self.width = lanes, width
        self.data_in, self.en, self.rst, self.clk = data_in, en, rst, clk
        self.outs = outs or (("data_out", lanes, width, True),)
        self.reset_cycles = reset_cycles
        self.din_signed, self.extra_ins, self.sample = din_signed, tuple(extra_ins), sample
        assert sample in ("pre", "post")


VCLK_NS = 10


async def clock_edge(dut, bc, kind):
    """Wait for the next "rise" or "fall" of the block clock (virtual if bc.clk is None)."""
    if bc.clk is not None:
        clk = getattr(dut, bc.clk)
        await (RisingEdge(clk) if kind == "rise" else FallingEdge(clk))
        return
    phase = 0 if kind == "rise" else VCLK_NS // 2
    now = int(get_sim_time("ns"))
    nxt = (now - phase) // VCLK_NS * VCLK_NS + VCLK_NS + phase
    await Timer(nxt - now, unit="ns")


class BlockItem(uvm_sequence_item):
    """One clock cycle of stimulus: data lanes (lane 0 first), en and rst."""

    def __init__(self, name="item", data=None, en=1, rst=0, extra=None):
        super().__init__(name)
        self.data, self.en, self.rst, self.extra = data, en, rst, extra


class BlockObs:
    """One sampled cycle. out[name] is a lane list, or None if the bus held X/Z."""

    def __init__(self, cycle, rst, en, din, out, extra=None):
        self.cycle, self.rst, self.en, self.din, self.out = cycle, rst, en, din, out
        self.extra = extra or {}

    def __repr__(self):
        ext = f" extra={self.extra}" if self.extra else ""
        return f"cyc={self.cycle} rst={self.rst} en={self.en} din={self.din}{ext} out={self.out}"
