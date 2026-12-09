"""Fixed-point and bus-packing helpers shared by dv/ (test_models.py)."""


def max_fixedpoint(width_bits: int) -> int:
    return (1 << (width_bits - 1)) - 1


def min_fixedpoint(width_bits: int) -> int:
    return -(1 << (width_bits - 1))


def saturate(value: int, width_bits: int) -> int:
    max_val = max_fixedpoint(width_bits)
    min_val = min_fixedpoint(width_bits)
    return max(min_val, min(max_val, value))


def signed(value: int, width_bits: int) -> int:
    """Reinterpret an int as a width_bits two's-complement signed value."""
    value &= (1 << width_bits) - 1
    if value & (1 << (width_bits - 1)):
        value -= (1 << width_bits)
    return value


def pack_bits(values: list[int], width_bits: int) -> int:
    mask = (1 << width_bits) - 1

    packed = 0
    for i, val in enumerate(values):
        packed |= (val & mask) << (i * width_bits)
    return packed


def unpack_bits(packed: int, count: int, width_bits: int) -> list[int]:
    return [signed(int(packed) >> (i * width_bits), width_bits) for i in range(count)]


def float_to_fixedpoint(x: float, width_bits: int) -> int:
    scale = 1 << (width_bits - 1)
    return saturate(int(round(x * scale)), width_bits)
