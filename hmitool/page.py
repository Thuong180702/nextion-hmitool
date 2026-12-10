"""Page blobs (``N.pa``): header, component table and component records.

Layout (little-endian)::

    0x00  u32  crc            see crc.page_crc
    0x04  u32  datasize       == blob length
    0x08  u32  table offset   always 0x38
    0x0c  u32  count          number of components (the page itself is #0)
    0x18  16s  page name
    0x38  count x (u32 start, u32 size, u32 extra); start is relative to 0x38
    ....  component data, contiguous, in table order

A component is a run of length-prefixed records (u32 length + payload) forming
groups: a header record ``b"<group>-<count>"`` followed by ``count`` records.
The first group is ``att`` (attributes: 16-byte NUL-padded name + raw value);
the others are event scripts, one record per code line (``codesdown`` ...).
Records after the last group (always one empty record so far) are kept as-is.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from .crc import page_crc
from .errors import HMIError

HEADER_SIZE = 0x38
PCH = struct.Struct("<III")
_U32 = struct.Struct("<I")


@dataclass
class Attr:
    name: str
    value: bytes
    raw_name: bytes  # on-disk 16-byte name field, kept for byte-exact output


@dataclass
class Group:
    name: str
    records: list[bytes]


def _split_records(raw: bytes, where: str) -> list[bytes]:
    records, i = [], 0
    while i < len(raw):
        if i + 4 > len(raw):
            raise HMIError(f"{where}: record bị cắt cụt")
        (length,) = _U32.unpack_from(raw, i)
        i += 4
        if i + length > len(raw):
            raise HMIError(f"{where}: record dài hơn dữ liệu")
        records.append(bytes(raw[i:i + length]))
        i += length
    return records


def _group_header(record: bytes) -> tuple[str, int] | None:
    if not 3 <= len(record) <= 48:
        return None
    name, sep, count = record.rpartition(b"-")
    if not sep or not name or not count.isdigit():
        return None
    if not all(0x21 <= c < 0x7F for c in name):
        return None
    return name.decode("ascii"), int(count)


def _put(buf: bytearray, payload: bytes) -> None:
    buf += _U32.pack(len(payload))
    buf += payload


@dataclass
class Component:
    attrs: list[Attr]
    events: list[Group]
    tail: list[bytes]

    @classmethod
    def from_bytes(cls, raw: bytes, where: str) -> "Component":
        records = _split_records(raw, where)
        groups: list[Group] = []
        i = 0
        while i < len(records):
            header = _group_header(records[i])
            if header is None:
                break
            name, count = header
            if i + 1 + count > len(records):
                raise HMIError(f"{where}: nhóm '{name}' thiếu dữ liệu")
            groups.append(Group(name, records[i + 1:i + 1 + count]))
            i += 1 + count
        if not groups or groups[0].name != "att" or any(g.name == "att" for g in groups[1:]):
            raise HMIError(f"{where}: cấu trúc component lạ (thiếu nhóm 'att') — chưa hỗ trợ")
        attrs = []
        for rec in groups[0].records:
            if len(rec) < 16:
                raise HMIError(f"{where}: thuộc tính bị hỏng")
            attrs.append(Attr(rec[:16].split(b"\0", 1)[0].decode("latin-1"), rec[16:], rec[:16]))
        return cls(attrs, groups[1:], records[i:])

    def to_bytes(self) -> bytes:
        out = bytearray()
        groups = [("att", [a.raw_name + a.value for a in self.attrs])]
        groups += [(g.name, g.records) for g in self.events]
        for name, records in groups:
            _put(out, f"{name}-{len(records)}".encode("ascii"))
            for rec in records:
                _put(out, rec)
        for rec in self.tail:
            _put(out, rec)
        return bytes(out)

    def attr(self, name: str) -> Attr | None:
        return next((a for a in self.attrs if a.name == name), None)

    def get_int(self, name: str, default: int | None = None) -> int | None:
        a = self.attr(name)
        if a is None or len(a.value) not in (1, 2, 4):
            return default
        return int.from_bytes(a.value, "little")

    def set_int(self, name: str, value: int) -> None:
        a = self.attr(name)
        if a is None:
            return
        width = len(a.value)
        if not 0 <= value < 1 << (8 * width):
            raise HMIError(f"{self.name}.{name} = {value} vượt quá {width} byte")
        a.value = value.to_bytes(width, "little")

    @property
    def name(self) -> str:
        a = self.attr("objname")
        return a.value.split(b"\0", 1)[0].decode("latin-1") if a else ""

    @property
    def type(self) -> int:
        return self.get_int("type", -1)

    def update_derived(self, index: int) -> None:
        """Recompute the attributes the editor derives: id, endx, endy."""
        self.set_int("id", index)
        for end, pos, size in (("endx", "x", "w"), ("endy", "y", "h")):
            a, p, s = self.attr(end), self.get_int(pos), self.get_int(size)
            if a is not None and p is not None and s is not None:
                self.set_int(end, (p + s - 1) & ((1 << 8 * len(a.value)) - 1))


@dataclass
class Page:
    header: bytes
    components: list[Component]
    pch_extra: list[int]  # third u32 of each component-table row

    @classmethod
    def parse(cls, blob: bytes, where: str = "page") -> "Page":
        if len(blob) < HEADER_SIZE:
            raise HMIError(f"{where}: page quá ngắn")
        datasize, table, count = struct.unpack_from("<III", blob, 4)
        if table != HEADER_SIZE or datasize != len(blob) or HEADER_SIZE + count * PCH.size > len(blob):
            raise HMIError(f"{where}: header page có định dạng lạ — chưa hỗ trợ")
        comps, extras = [], []
        expected = count * PCH.size
        for k in range(count):
            start, size, extra = PCH.unpack_from(blob, HEADER_SIZE + k * PCH.size)
            if start != expected or HEADER_SIZE + start + size > len(blob):
                raise HMIError(f"{where}: component #{k} không nằm liền mạch — định dạng chưa hỗ trợ")
            chunk = blob[HEADER_SIZE + start:HEADER_SIZE + start + size]
            comps.append(Component.from_bytes(chunk, f"{where} component #{k}"))
            extras.append(extra)
            expected = start + size
        if HEADER_SIZE + expected != len(blob):
            raise HMIError(f"{where}: có dữ liệu thừa sau component cuối — định dạng chưa hỗ trợ")
        if not comps:
            raise HMIError(f"{where}: page không có component nào")
        return cls(bytes(blob[:HEADER_SIZE]), comps, extras)

    def to_bytes(self) -> bytes:
        bodies = [c.to_bytes() for c in self.components]
        table = bytearray()
        offset = len(bodies) * PCH.size
        for i, body in enumerate(bodies):
            extra = self.pch_extra[i] if i < len(self.pch_extra) else 0
            table += PCH.pack(offset, len(body), extra)
            offset += len(body)
        blob = bytearray(self.header) + table + b"".join(bodies)
        _U32.pack_into(blob, 4, len(blob))
        _U32.pack_into(blob, 12, len(bodies))
        _U32.pack_into(blob, 0, page_crc(bytes(blob)))
        return bytes(blob)

    @property
    def name(self) -> str:
        return self.header[0x18:0x28].split(b"\0", 1)[0].decode("latin-1")
