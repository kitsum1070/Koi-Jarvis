"""Tests for the console QR code encoder.

``_decode`` is a separate reader for a perfectly aligned matrix: it finds the
function areas by region rather than by drawing them, checks the
Reed-Solomon syndromes instead of recomputing the remainder, and parses the
byte-mode payload.
"""

from __future__ import annotations

import pytest

from openjarvis.voiceclip import qr

# ISO/IEC 18004 format information for level M, masks 0 to 7.
_FORMAT_M = (
    "101010000010010",
    "101000100100101",
    "101111001111100",
    "101101101001011",
    "100010111111001",
    "100000011001110",
    "100111110010111",
    "100101010100000",
)


def _exp_table() -> list[int]:
    table, value = [], 1
    for _ in range(255):
        table.append(value)
        value <<= 1
        if value & 0x100:
            value ^= 0x11D
    return table


_EXP = _exp_table()


def _mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[(_EXP.index(a) + _EXP.index(b)) % 255]


def _syndromes_zero(block: list[int], ecc_len: int) -> bool:
    for i in range(ecc_len):
        acc = 0
        for coef in block:
            acc = _mul(acc, _EXP[i]) ^ coef
        if acc:
            return False
    return True


def _is_function(x: int, y: int, size: int, version: int) -> bool:
    if (x < 9 and y < 9) or (x >= size - 8 and y < 9) or (x < 9 and y >= size - 8):
        return True
    if x == 6 or y == 6:
        return True
    c = size - 7
    return version >= 2 and abs(x - c) <= 2 and abs(y - c) <= 2


def _decode(matrix: list[list[bool]]) -> bytes:
    size = len(matrix)
    version = (size - 17) // 4
    # Format bits, first copy: (8,0..5), (8,7), (8,8), (7,8), then (5..0, 8).
    spots = [(8, i) for i in range(6)] + [(8, 7), (8, 8), (7, 8)]
    spots += [(14 - i, 8) for i in range(9, 15)]
    raw = sum(int(matrix[y][x]) << i for i, (x, y) in enumerate(spots))
    fmt = raw ^ 0x5412
    assert fmt >> 13 == 0, "expected error correction level M"
    mask = (fmt >> 10) & 7
    assert format(raw, "015b") == _FORMAT_M[mask]

    order = []
    col, up = size - 1, True
    while col > 0:
        if col == 6:
            col = 5
        rows = range(size - 1, -1, -1) if up else range(size)
        for y in rows:
            for x in (col, col - 1):
                if not _is_function(x, y, size, version):
                    order.append((x, y))
        up = not up
        col -= 2

    masks = {
        0: lambda x, y: (x + y) % 2 == 0,
        1: lambda x, y: y % 2 == 0,
        2: lambda x, y: x % 3 == 0,
        3: lambda x, y: (x + y) % 3 == 0,
        4: lambda x, y: (x // 3 + y // 2) % 2 == 0,
        5: lambda x, y: (x * y) % 2 + (x * y) % 3 == 0,
        6: lambda x, y: ((x * y) % 2 + (x * y) % 3) % 2 == 0,
        7: lambda x, y: ((x + y) % 2 + (x * y) % 3) % 2 == 0,
    }
    bits = [matrix[y][x] ^ masks[mask](x, y) for x, y in order]
    codewords = [
        int("".join("1" if b else "0" for b in bits[i : i + 8]), 2)
        for i in range(0, len(bits) - 7, 8)
    ]

    ecc_len = (0, 10, 16, 26, 18, 24, 16)[version]
    num_blocks = (0, 1, 1, 1, 2, 2, 4)[version]
    assert len(codewords) % num_blocks == 0  # equal blocks for versions 1 to 6, M
    blocks = [codewords[j::num_blocks] for j in range(num_blocks)]
    for block in blocks:
        assert _syndromes_zero(block, ecc_len)
    data_bits = "".join(
        "".join(format(b, "08b") for b in block[:-ecc_len]) for block in blocks
    )
    assert data_bits[:4] == "0100", "expected byte mode"
    count = int(data_bits[4:12], 2)
    body = data_bits[12 : 12 + count * 8]
    return bytes(int(body[i : i + 8], 2) for i in range(0, len(body), 8))


def test_reed_solomon_matches_reference_vector() -> None:
    # "HELLO WORLD", version 1-M, from the standard worked example.
    data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
    assert qr.rs_remainder(data, 10) == [196, 35, 39, 119, 235, 215, 231, 226, 93, 23]


@pytest.mark.parametrize("mask", range(8))
def test_format_bits_match_the_standard_table(mask: int) -> None:
    assert format(qr.format_bits(mask), "015b") == _FORMAT_M[mask]


@pytest.mark.parametrize(
    "text",
    [
        "a",
        "https://10.130.54.5:8443/ca.crt",
        "https://10.130.54.5:8443/?k=" + "x" * 32,
        "https://192.168.100.200:8443/?k=" + "AbC-_9" * 6,
        "z" * 106,  # the longest text version 6 holds
    ],
)
def test_round_trip(text: str) -> None:
    matrix = qr.encode(text)
    assert matrix is not None
    assert _decode(matrix) == text.encode()


def test_structure_of_a_version_4_code() -> None:
    matrix = qr.encode("https://10.130.54.5:8443/?k=" + "t" * 32)
    assert matrix is not None
    size = len(matrix)
    assert size == 33  # 60 bytes need version 4 at level M
    ring = [max(abs(x - 3), abs(y - 3)) for y in range(7) for x in range(7)]
    finder = [matrix[y][x] for y in range(7) for x in range(7)]
    assert finder == [d != 2 for d in ring]
    assert matrix[size - 8][8] is True  # dark module
    assert [matrix[6][x] for x in range(8, size - 8)] == [
        x % 2 == 0 for x in range(8, size - 8)
    ]


def test_too_long_returns_none() -> None:
    assert qr.encode("z" * 107) is None


def test_console_lines_shape_and_quiet_zone() -> None:
    matrix = qr.encode("hello")
    assert matrix is not None
    lines = qr.console_lines(matrix, border=2)
    full = len(matrix) + 4
    assert len(lines) == (full + 1) // 2
    assert all(len(line) == full for line in lines)
    assert set(lines[0]) == {"█"}  # quiet zone is light
    assert set("".join(lines)) <= {"█", "▀", "▄", " "}


def test_server_qr_block_puts_both_codes_side_by_side() -> None:
    from openjarvis.voiceclip.server import qr_block

    page = "https://10.130.54.5:8443/?k=" + "t" * 32
    rows = qr_block(page, "https://10.130.54.5:8443/ca.crt")
    assert rows[0].startswith("Open Voice Clip")
    assert "certificate" in rows[0]
    left_width = len(qr.console_lines(qr.encode(page))[0])
    assert all(row[left_width : left_width + 4] == "    " for row in rows[2:])
    assert len(rows) == 2 + (33 + 4 + 1) // 2  # titles plus the version 4 code


def _segno_style_data(payload: bytes, version: int) -> list[int]:
    """Our data codewords as segno writes them.

    segno always adds a zero byte after the terminator, even when the data
    already ends on a byte boundary; ISO/IEC 18004 7.4.10 pads only when it
    does not. Decoders stop at the terminator, so both read the same.
    """
    ours = qr._data_bytes(payload, version)
    used = len(payload) + 2  # mode, count and terminator fill whole bytes
    if used >= len(ours):
        return ours
    data = ours[:used] + [0]
    pad = 0xEC
    while len(data) < len(ours):
        data.append(pad)
        pad ^= 0xEC ^ 0x11
    return data


@pytest.mark.parametrize(
    "text",
    [
        "a",
        "hello",
        "https://10.130.54.5:8443/ca.crt",
        "https://10.130.54.5:8443/?k=" + "x" * 32,
        "https://192.168.100.200:8443/?k=" + "AbC-_9" * 6,
        "é漢字",
        "z" * 105,
        "z" * 106,
    ],
)
def test_every_mask_matches_segno(text: str) -> None:
    """Same data bytes: ECC, interleaving, placement, masks and format agree."""
    segno = pytest.importorskip("segno")
    payload = text.encode("utf-8")
    version = next(v for v in range(1, 7) if len(payload) + 2 <= qr._data_codewords(v))
    codewords = qr._interleave(_segno_style_data(payload, version), version)
    for mask in range(8):
        ref = segno.make(
            payload, error="m", mask=mask, boost_error=False, micro=False, mode="byte"
        )
        assert ref.version == version
        ours = [
            [int(module) for module in row]
            for row in qr._matrix(codewords, version, mask)
        ]
        assert ours == [list(row) for row in ref.matrix], f"mask {mask}"
