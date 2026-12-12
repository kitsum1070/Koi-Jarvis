"""A small QR code encoder for the phone address shown in the console.

Only what Voice Clip needs: byte mode, error correction level M and versions
1 to 6 (up to 106 bytes, enough for an address with its access token). The
layout follows ISO/IEC 18004. ``console_lines`` draws a code with block
characters for a dark console, two modules per character row.
"""

from __future__ import annotations

from typing import List, Optional, Sequence

#: Highest version supported. Version 7 and up also need version information
#: blocks, which this encoder does not draw.
MAX_VERSION = 6
# Level M: error correction codewords per block and number of blocks, by version.
_ECC_PER_BLOCK = (0, 10, 16, 26, 18, 24, 16)
_NUM_BLOCKS = (0, 1, 1, 1, 2, 2, 4)
_FORMAT_BITS_M = 0  # the two format bits for level M

Matrix = List[List[bool]]


# ---- Reed-Solomon over GF(256), polynomial 0x11D ----


def _gf_multiply(x: int, y: int) -> int:
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree: int) -> List[int]:
    """Generator polynomial coefficients, highest power first, leading 1 omitted."""
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_multiply(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_multiply(root, 0x02)
    return result


def rs_remainder(data: Sequence[int], degree: int) -> List[int]:
    """The ``degree`` error correction codewords for ``data``."""
    divisor = _rs_divisor(degree)
    result = [0] * degree
    for byte in data:
        factor = byte ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _gf_multiply(coef, factor)
    return result


# ---- sizes ----


def _size(version: int) -> int:
    return version * 4 + 17


def _raw_codewords(version: int) -> int:
    """Codewords that fit in the data area (leftover remainder bits dropped)."""
    modules = (16 * version + 128) * version + 64
    if version >= 2:
        num_align = version // 7 + 2
        modules -= (25 * num_align - 10) * num_align - 55
    return modules // 8


def _data_codewords(version: int) -> int:
    return _raw_codewords(version) - _ECC_PER_BLOCK[version] * _NUM_BLOCKS[version]


def format_bits(mask: int) -> int:
    """The 15 format bits for level M and ``mask``, BCH coded and masked."""
    data = _FORMAT_BITS_M << 3 | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return (data << 10 | rem) ^ 0x5412


# ---- codewords ----


def _data_bytes(payload: bytes, version: int) -> List[int]:
    """Mode, count, payload, terminator and pad codewords (ISO 7.4.9, 7.4.10)."""
    capacity = _data_codewords(version) * 8
    bits: List[int] = []

    def put(value: int, length: int) -> None:
        bits.extend((value >> i) & 1 for i in reversed(range(length)))

    put(0b0100, 4)  # byte mode
    put(len(payload), 8)  # character count, 8 bits for versions 1 to 9
    for byte in payload:
        put(byte, 8)
    put(0, min(4, capacity - len(bits)))  # terminator
    put(0, -len(bits) % 8)
    pad = 0xEC
    while len(bits) < capacity:
        put(pad, 8)
        pad ^= 0xEC ^ 0x11
    return [
        int("".join(str(b) for b in bits[i : i + 8]), 2) for i in range(0, len(bits), 8)
    ]


def _interleave(data: Sequence[int], version: int) -> List[int]:
    """Split ``data`` into blocks, add each block's ECC and interleave them."""
    num_blocks = _NUM_BLOCKS[version]
    ecc_len = _ECC_PER_BLOCK[version]
    raw = _raw_codewords(version)
    num_short = num_blocks - raw % num_blocks
    short_len = raw // num_blocks
    blocks: List[List[int]] = []
    k = 0
    for i in range(num_blocks):
        length = short_len - ecc_len + (0 if i < num_short else 1)
        block = data[k : k + length]
        k += length
        ecc = rs_remainder(block, ecc_len)
        if i < num_short:
            block = block + [0]  # placeholder, skipped when interleaving
        blocks.append(block + ecc)

    result: List[int] = []
    for i in range(len(blocks[0])):
        for j, block in enumerate(blocks):
            if i != short_len - ecc_len or j >= num_short:
                result.append(block[i])
    return result


def _codewords(payload: bytes, version: int) -> List[int]:
    """Every codeword of the symbol, in placement order."""
    return _interleave(_data_bytes(payload, version), version)


# ---- matrix ----


def _mask_applies(mask: int, x: int, y: int) -> bool:
    if mask == 0:
        return (x + y) % 2 == 0
    if mask == 1:
        return y % 2 == 0
    if mask == 2:
        return x % 3 == 0
    if mask == 3:
        return (x + y) % 3 == 0
    if mask == 4:
        return (x // 3 + y // 2) % 2 == 0
    if mask == 5:
        return x * y % 2 + x * y % 3 == 0
    if mask == 6:
        return (x * y % 2 + x * y % 3) % 2 == 0
    return ((x + y) % 2 + x * y % 3) % 2 == 0


class _Builder:
    def __init__(self, version: int) -> None:
        self.version = version
        self.size = _size(version)
        self.modules: Matrix = [[False] * self.size for _ in range(self.size)]
        self.function: Matrix = [[False] * self.size for _ in range(self.size)]

    def set_function(self, x: int, y: int, dark: bool) -> None:
        self.modules[y][x] = dark
        self.function[y][x] = True

    def draw_function_patterns(self) -> None:
        size = self.size
        for i in range(size):
            self.set_function(6, i, i % 2 == 0)
            self.set_function(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < size and 0 <= y < size:
                        self.set_function(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        if self.version >= 2:  # one alignment pattern below version 7
            c = size - 7
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    self.set_function(c + dx, c + dy, max(abs(dx), abs(dy)) != 1)
        self.draw_format_bits(0)  # reserve the area; redrawn once the mask is known

    def draw_format_bits(self, mask: int) -> None:
        size = self.size
        bits = format_bits(mask)

        def bit(i: int) -> bool:
            return (bits >> i) & 1 != 0

        for i in range(6):
            self.set_function(8, i, bit(i))
        self.set_function(8, 7, bit(6))
        self.set_function(8, 8, bit(7))
        self.set_function(7, 8, bit(8))
        for i in range(9, 15):
            self.set_function(14 - i, 8, bit(i))
        for i in range(8):
            self.set_function(size - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.set_function(8, size - 15 + i, bit(i))
        self.set_function(8, size - 8, True)  # the dark module

    def draw_codewords(self, codewords: Sequence[int]) -> None:
        size = self.size
        total = len(codewords) * 8
        i = 0
        right = size - 1
        while right >= 1:
            if right == 6:  # skip the vertical timing pattern
                right = 5
            upward = ((right + 1) & 2) == 0
            for vert in range(size):
                y = size - 1 - vert if upward else vert
                for x in (right, right - 1):
                    if not self.function[y][x] and i < total:
                        self.modules[y][x] = (
                            codewords[i >> 3] >> (7 - (i & 7))
                        ) & 1 != 0
                        i += 1
            right -= 2

    def apply_mask(self, mask: int) -> None:
        for y in range(self.size):
            for x in range(self.size):
                if not self.function[y][x] and _mask_applies(mask, x, y):
                    self.modules[y][x] = not self.modules[y][x]


def _penalty(modules: Matrix) -> int:
    size = len(modules)
    score = 0
    lines = [row[:] for row in modules] + [
        [modules[y][x] for y in range(size)] for x in range(size)
    ]
    finder_like = ("10111010000", "00001011101")
    for line in lines:
        run, last = 0, None
        for dark in line:
            if dark == last:
                run += 1
                if run == 5:
                    score += 3
                elif run > 5:
                    score += 1
            else:
                run, last = 1, dark
        text = "0000" + "".join("1" if d else "0" for d in line) + "0000"
        for pattern in finder_like:
            start = text.find(pattern)
            while start != -1:
                score += 40
                start = text.find(pattern, start + 1)
    for y in range(size - 1):
        for x in range(size - 1):
            c = modules[y][x]
            if c == modules[y][x + 1] == modules[y + 1][x] == modules[y + 1][x + 1]:
                score += 3
    dark = sum(sum(row) for row in modules)
    total = size * size
    score += ((abs(dark * 20 - total * 10) + total - 1) // total - 1) * 10
    return score


def encode(text: str) -> Optional[Matrix]:
    """The QR code for ``text`` as rows of modules (True is dark).

    Returns None when ``text`` is too long for version 6.
    """
    payload = text.encode("utf-8")
    version = next(
        (
            v
            for v in range(1, MAX_VERSION + 1)
            if len(payload) + 2 <= _data_codewords(v)
        ),
        None,
    )
    if version is None:
        return None
    codewords = _codewords(payload, version)
    best: Optional[Matrix] = None
    best_score = 0
    for mask in range(8):
        modules = _matrix(codewords, version, mask)
        score = _penalty(modules)
        if best is None or score < best_score:
            best, best_score = modules, score
    return best


def _matrix(codewords: Sequence[int], version: int, mask: int) -> Matrix:
    builder = _Builder(version)
    builder.draw_function_patterns()
    builder.draw_codewords(codewords)
    builder.apply_mask(mask)
    builder.draw_format_bits(mask)
    return builder.modules


def console_lines(matrix: Matrix, border: int = 2) -> List[str]:
    """Draw ``matrix`` for a console with light text on a dark background.

    Light modules (and the quiet zone around the code) are drawn as block
    characters and dark modules are left blank, so the console background
    shows through as the dark part of the code.
    """
    size = len(matrix)
    full = size + 2 * border

    def light(x: int, y: int) -> bool:
        mx, my = x - border, y - border
        if 0 <= mx < size and 0 <= my < size:
            return not matrix[my][mx]
        return 0 <= x < full and 0 <= y < full  # quiet zone; outside it is blank

    chars = {(True, True): "█", (True, False): "▀", (False, True): "▄"}
    lines = []
    for y in range(0, full, 2):
        lines.append(
            "".join(chars.get((light(x, y), light(x, y + 1)), " ") for x in range(full))
        )
    return lines


__all__ = ["MAX_VERSION", "console_lines", "encode", "format_bits", "rs_remainder"]
