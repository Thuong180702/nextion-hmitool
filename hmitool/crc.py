"""Checksums used inside .HMI files.

The algorithms were reverse-engineered from the Nextion Editor's achmi.dll by
the eseverson/nextion-hmi project (MIT licence). This is a table-accelerated
port of its scripts/lib/page_crc.py.

Both variants use the CRC-32/MPEG-2 table (poly 0x04C11DB7, MSB-first). After
XOR-ing input into the register, the editor runs four table rounds, i.e. it
pushes the whole 32-bit register through the table once per input unit.
"""
from __future__ import annotations

import struct

_MASK = 0xFFFFFFFF


def _make_table() -> list[int]:
    table = []
    for i in range(256):
        c = i << 24
        for _ in range(8):
            c = ((c << 1) ^ 0x04C11DB7) if c & 0x80000000 else (c << 1)
            c &= _MASK
        table.append(c)
    return table


TAB256 = _make_table()


def _mix4(r: int) -> int:
    for _ in range(4):
        r = ((r << 8) & _MASK) ^ TAB256[r >> 24]
    return r


# _mix4 is GF(2)-linear, so it can be evaluated one byte lane at a time.
_F0 = [_mix4(x) for x in range(256)]
_F1 = [_mix4(x << 8) for x in range(256)]
_F2 = [_mix4(x << 16) for x in range(256)]
_F3 = [_mix4(x << 24) for x in range(256)]


def crc32_bytewise_reference(seed: int, data: bytes) -> int:
    """Straightforward port of the editor routine (used by the tests)."""
    r = seed & _MASK
    for b in data:
        r = _mix4(r ^ b)
    return r


def crc32_bytewise(seed: int, data: bytes) -> int:
    """Byte-wise Nextion CRC (hmitype.AppServer.CRC32)."""
    f0, f1, f2, f3 = _F0, _F1, _F2, _F3
    r = seed & _MASK
    for b in data:
        r ^= b
        r = f0[r & 0xFF] ^ f1[(r >> 8) & 0xFF] ^ f2[(r >> 16) & 0xFF] ^ f3[r >> 24]
    return r


def crc32_words(seed: int, data: bytes) -> int:
    """Word-wise variant (achmi.dll CRC32_T): XORs one little-endian u32 per step.

    Like the native routine, returns the seed unchanged for unaligned input.
    """
    if len(data) % 4:
        return seed & _MASK
    f0, f1, f2, f3 = _F0, _F1, _F2, _F3
    r = seed & _MASK
    for (word,) in struct.iter_unpack("<I", data):
        r ^= word
        r = f0[r & 0xFF] ^ f1[(r >> 8) & 0xFF] ^ f2[(r >> 16) & 0xFF] ^ f3[r >> 24]
    return r


DIRECTORY_SENTINEL = b"ADEC"


def directory_checksum(directory: bytes) -> int:
    """Checksum stored right after the directory (``count`` + entries)."""
    return crc32_words(_MASK, directory + DIRECTORY_SENTINEL)


def page_crc(blob: bytes) -> int:
    """CRC stored in the first 4 bytes of a ``N.pa`` page blob.

    The body is checksummed, then a few header bytes are chained in again.
    """
    crc = crc32_bytewise(_MASK, blob[4:])
    crc = crc32_bytewise(crc, blob[4:8])        # datasize
    crc = crc32_bytewise(crc, blob[0x0C:0x10])  # component count
    crc = crc32_bytewise(crc, blob[0x14:0x16])  # page lock + format magic
    return crc
