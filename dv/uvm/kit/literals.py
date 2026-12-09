"""Verilog parameter literals for packed vectors (iverilog -P rejects braces)."""


def packed_literal(values, width):
    """Sized hex literal with element k at [k*width +: width], two's complement."""
    mask = (1 << width) - 1
    val = 0
    for k, v in enumerate(values):
        val |= (v & mask) << (k * width)
    return f"{width * len(values)}'h{val:x}"
