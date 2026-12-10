"""The .HMI container: directory, mirrored backup directory and data blobs.

File layout::

    0x000000  u32 count, count x 28-byte entries, u32 directory checksum
    0x080000  byte-identical copy of the above
    ...       data area: one chunk per directory entry

Directory entry: 16s name, u32 start, u32 size, u8 deleted, 3 undecoded bytes
(preserved verbatim).

The editor treats the directory as an ordered chunk list: chunks are
contiguous and ascending, the last one ends at EOF, and deleted entries are
free chunks it reuses. It allocates new data after the end of the *last
entry*, not after EOF, so a live blob placed anywhere else gets overwritten
the next time the editor adds a resource. Every write here therefore
re-lays the data area the same way: live entries only, in directory order,
packed back to back from the start of the data area.
"""
from __future__ import annotations

import hashlib
import os
import re
import struct
from dataclasses import dataclass
from pathlib import Path

from .crc import directory_checksum, page_crc
from .errors import HMIError

ENTRY = struct.Struct("<16sII4s")
BACKUP_DIR_OFFSET = 0x80000
_U32 = struct.Struct("<I")
_PAGE_NAME = re.compile(r"(\d+)\.pa")
_FONT_NAME = re.compile(r"(\d+)\.zi")
_PICTURE_NAME = re.compile(r"(\d+)\.i")
_PICTURE_SRC_NAME = re.compile(r"(\d+)\.is")
_VIDEO_NAME = re.compile(r"(\d+)\.v")
_AUDIO_NAME = re.compile(r"(\d+)\.w")


def _entry_sort_key(name: str) -> tuple[int, int, str]:
    if name == "Program.s":
        return (0, 0, name)
    m = _FONT_NAME.fullmatch(name)
    if m:
        return (1, int(m.group(1)), name)
    m_is = _PICTURE_SRC_NAME.fullmatch(name)
    if m_is:
        return (2, int(m_is.group(1)) * 2, name)
    m_i = _PICTURE_NAME.fullmatch(name)
    if m_i:
        return (2, int(m_i.group(1)) * 2 + 1, name)
    m_p = _PAGE_NAME.fullmatch(name)
    if m_p:
        return (3, int(m_p.group(1)), name)
    m_v = _VIDEO_NAME.fullmatch(name)
    if m_v:
        return (4, int(m_v.group(1)), name)
    m_w = _AUDIO_NAME.fullmatch(name)
    if m_w:
        return (5, int(m_w.group(1)), name)
    if name == "main.HMI":
        return (9, 0, name)
    return (6, 0, name)

# Model CRC (main.HMI +0x10) -> (model id, description). From Nextion2Text.
MODELS = {
    0x9AA696A7: ("TJC3224T022_011", 'TJC 2.2" Basic 320x240'),
    0xEA4C3169: ("TJC3224T024_011", 'TJC 2.4" Basic 320x240'),
    0x0B997EF5: ("TJC3224T028_011", 'TJC 2.8" Basic 320x240'),
    0x72930B67: ("TJC4024T032_011", 'TJC 3.2" Basic 400x240'),
    0xADE186D6: ("TJC4832T035_011", 'TJC 3.5" Basic 480x320'),
    0xD5F3287F: ("TJC4827T043_011", 'TJC 4.3" Basic 480x272'),
    0x98777C2D: ("TJC8048T050_011", 'TJC 5.0" Basic 800x480'),
    0x17C5FB02: ("TJC8048T070_011", 'TJC 7.0" Basic 800x480'),
    0x334E7201: ("TJC3224K022_011", 'TJC 2.2" Enhanced 320x240'),
    0x43A4D5CF: ("TJC3224K024_011", 'TJC 2.4" Enhanced 320x240'),
    0xA2719A53: ("TJC3224K028_011", 'TJC 2.8" Enhanced 320x240'),
    0xDB7BEFC1: ("TJC4024K032_011", 'TJC 3.2" Enhanced 400x240'),
    0x04096270: ("TJC4832K035_011", 'TJC 3.5" Enhanced 480x320'),
    0x7C1BCCD9: ("TJC4827K043_011", 'TJC 4.3" Enhanced 480x272'),
    0x319F988B: ("TJC8048K050_011", 'TJC 5.0" Enhanced 800x480'),
    0xBE2D1FA4: ("TJC8048K070_011", 'TJC 7.0" Enhanced 800x480'),
    0xF52FDC1D: ("TJC4827X343_011", 'TJC 4.3" X3 480x272'),
    0xB8AB884F: ("TJC8048X350_011", 'TJC 5.0" X3 800x480'),
    0x37190F60: ("TJC8048X370_011", 'TJC 7.0" X3 800x480'),
    0xA7FF9055: ("TJC1060X3A1_011", 'TJC 10.1" X3 1024x600'),
    0x51841CCD: ("TJC4827X543_011", 'TJC 4.3" X5 480x272'),
    0x1C00489F: ("TJC8048X550_011", 'TJC 5.0" X5 800x480'),
    0x93B2CFB0: ("TJC8048X570_011", 'TJC 7.0" X5 800x480'),
    0x8DA106D5: ("TJC1060X570_011", 'TJC 7.0" X5 1024x600'),
    0x03545085: ("TJC1060X5A1_011", 'TJC 10.1" X5 1024x600'),
    0xF59677A7: ("NX3224T024_011", 'Nextion 2.4" Basic 320x240'),
    0x1443383B: ("NX3224T028_011", 'Nextion 2.8" Basic 320x240'),
    0x6D494DA9: ("NX4024T032_011", 'Nextion 3.2" Basic 400x240'),
    0xB23BC018: ("NX4832T035_011", 'Nextion 3.5" Basic 480x320'),
    0xCA296EB1: ("NX4827T043_011", 'Nextion 4.3" Basic 480x272'),
    0x87AD3AE3: ("NX8048T050_011", 'Nextion 5.0" Basic 800x480'),
    0x081FBDCC: ("NX8048T070_011", 'Nextion 7.0" Basic 800x480'),
    0x5B49C1BC: ("NX3224F024_011", 'Nextion 2.4" Discovery 320x240'),
    0xBA9C8E20: ("NX3224F028_011", 'Nextion 2.8" Discovery 320x240'),
    0x1CE47603: ("NX4832F035_011", 'Nextion 3.5" Discovery 480x320'),
    0x5C7E9301: ("NX3224K024_011", 'Nextion 2.4" Enhanced 320x240'),
    0xBDABDC9D: ("NX3224K028_011", 'Nextion 2.8" Enhanced 320x240'),
    0xC4A1A90F: ("NX4024K032_011", 'Nextion 3.2" Enhanced 400x240'),
    0x1BD324BE: ("NX4832K035_011", 'Nextion 3.5" Enhanced 480x320'),
    0x63C18A17: ("NX4827K043_011", 'Nextion 4.3" Enhanced 480x272'),
    0x2E45DE45: ("NX8048K050_011", 'Nextion 5.0" Enhanced 800x480'),
    0xA1F7596A: ("NX8048K070_011", 'Nextion 7.0" Enhanced 800x480'),
    0x181169DA: ("NX4827P043_011", 'Nextion 4.3" Intelligent 480x272'),
    0x55953D88: ("NX8048P050_011", 'Nextion 5.0" Intelligent 800x480'),
    0xDA27BAA7: ("NX8048P070_011", 'Nextion 7.0" Intelligent 800x480'),
    0xC43473C2: ("NX1060P070_011", 'Nextion 7.0" Intelligent 1024x600'),
    0x4FC44FA0: ("NX1060P101_011", 'Nextion 10.1" Intelligent 1024x600'),
}


@dataclass
class Entry:
    index: int
    raw_name: bytes
    start: int
    size: int
    flags: bytes  # byte 0: deleted flag; bytes 1..3: undecoded, kept as-is

    @property
    def name(self) -> str:
        return self.raw_name.split(b"\0", 1)[0].decode("latin-1")

    @property
    def deleted(self) -> bool:
        return self.flags[0] != 0


class HMIFile:
    def __init__(self, data: bytes, path: Path | None = None):
        self.data = bytearray(data)
        self.path = path
        if len(data) < 8:
            raise HMIError("File quá nhỏ, không phải file .HMI của Nextion.")
        count = _U32.unpack_from(data, 0)[0]
        if not 0 < count < 65536 or 8 + count * ENTRY.size > len(data):
            raise HMIError("Không đọc được bảng mục lục — đây có phải file .HMI của Nextion Editor không?")
        self.entries = [Entry(i, *ENTRY.unpack_from(data, 4 + i * ENTRY.size)) for i in range(count)]
        head = bytes(self.data[:self._dir_len + 4])
        self._has_backup = self.data[BACKUP_DIR_OFFSET:BACKUP_DIR_OFFSET + len(head)] == head
        self._live: dict[str, Entry] = {}
        for e in self.entries:
            if e.deleted:
                continue
            if e.start + e.size > len(data):
                raise HMIError(f"Mục '{e.name}' trỏ ra ngoài file — file bị hỏng hoặc bị cắt.")
            if e.name in self._live:
                raise HMIError(f"Có hai mục '{e.name}' cùng đang dùng — định dạng lạ, dừng lại để an toàn.")
            self._live[e.name] = e

    @classmethod
    def open(cls, path) -> "HMIFile":
        path = Path(path)
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            raise HMIError(f"Không tìm thấy file {path}") from None
        except PermissionError:
            raise HMIError(f"Không đọc được {path} — file đang bị Nextion Editor mở? Hãy đóng Editor rồi thử lại.") from None
        return cls(data, path)

    @property
    def _dir_len(self) -> int:
        return 4 + len(self.entries) * ENTRY.size

    # ---- blobs ---------------------------------------------------------

    def has(self, name: str) -> bool:
        return name in self._live

    def blob(self, name: str) -> bytes:
        e = self._live.get(name)
        if e is None:
            raise HMIError(f"File HMI không có mục '{name}'.")
        return bytes(self.data[e.start:e.start + e.size])

    def replace(self, name: str, blob: bytes) -> None:
        """Swap the content of live entry ``name`` and re-lay the data area."""
        if name not in self._live:
            raise HMIError(f"File HMI không có mục '{name}'.")
        blobs = {n: self.blob(n) for n in self._live}
        blobs[name] = bytes(blob)
        self._relayout(blobs)

    def set_entry(self, name: str, blob: bytes, flags: bytes | None = None) -> None:
        """Add or replace an entry ``name`` and re-lay the data area."""
        entries: dict[str, tuple[bytes, bytes]] = {}
        for n in self._live:
            entries[n] = (self.blob(n), self._live[n].flags)
        curr_flags = flags if flags is not None else (self._live[name].flags if name in self._live else b"\x00\x00\x00\x00")
        entries[name] = (bytes(blob), curr_flags)
        self._relayout(entries)

    def remove_entry(self, name: str) -> None:
        """Remove a live entry ``name`` and re-lay the data area."""
        if name not in self._live:
            return
        entries = {n: (self.blob(n), self._live[n].flags) for n in self._live if n != name}
        self._relayout(entries)

    def compact(self) -> None:
        """Re-lay the data area the editor's way without changing any content."""
        self._relayout({n: self.blob(n) for n in self._live})

    def _relayout(self, entries: dict[str, bytes] | dict[str, tuple[bytes, bytes]]) -> None:
        data_start = min(e.start for e in self.entries)
        flags_map = {e.name: e.flags for e in self.entries}
        blobs: dict[str, bytes] = {}
        for name, val in entries.items():
            if isinstance(val, tuple):
                blobs[name], flags_map[name] = val[0], val[1]
            else:
                blobs[name] = bytes(val)
                if name not in flags_map:
                    flags_map[name] = b"\x00\x00\x00\x00"

        sorted_names = sorted(blobs.keys(), key=_entry_sort_key)
        directory = bytearray(_U32.pack(len(sorted_names)))
        body = bytearray()
        for name in sorted_names:
            raw_name = name.encode("latin-1").ljust(16, b"\x00")[:16]
            blob = blobs[name]
            flags = flags_map.get(name, b"\x00\x00\x00\x00")
            directory += ENTRY.pack(raw_name, data_start + len(body), len(blob), flags)
            body += blob
        directory += _U32.pack(directory_checksum(bytes(directory)))

        head = bytearray(self.data[:data_start])
        old = self._dir_len + 4
        clear_len = max(old, len(directory))
        head[:clear_len] = bytes(clear_len)
        head[:len(directory)] = directory
        if self._has_backup:
            head[BACKUP_DIR_OFFSET:BACKUP_DIR_OFFSET + clear_len] = bytes(clear_len)
            head[BACKUP_DIR_OFFSET:BACKUP_DIR_OFFSET + len(directory)] = directory
        self.__init__(bytes(head + body), self.path)

    def save(self, path) -> None:
        path = Path(path)
        tmp = path.with_name(path.name + ".tmp")
        try:
            tmp.write_bytes(self.data)
            os.replace(tmp, path)
        except PermissionError:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise HMIError(f"Không ghi được {path} — file đang bị chương trình khác (Nextion Editor?) mở. "
                           "Hãy đóng lại rồi chạy lại.") from None

    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()

    # ---- checks ----------------------------------------------------------

    def overlaps(self) -> list[tuple[str, str]]:
        """Pairs of live entries whose data overlap (i.e. one overwrote the other)."""
        live = sorted((e for e in self.entries if not e.deleted), key=lambda e: e.start)
        return [(a.name, b.name) for a, b in zip(live, live[1:]) if a.start + a.size > b.start]

    def layout_ok(self) -> bool:
        """True when the directory is the contiguous chunk list the editor expects."""
        ents = self.entries
        chained = all(a.start + a.size == b.start for a, b in zip(ents, ents[1:]))
        return chained and ents[-1].start + ents[-1].size == len(self.data)

    def verify(self) -> list[str]:
        problems = []
        for a, b in self.overlaps():
            problems.append(f"Dữ liệu của '{a}' và '{b}' chồng lên nhau — nội dung đã bị ghi đè.")
        if not self.layout_ok():
            problems.append("Vùng dữ liệu không liền mạch (file ghi bởi hmitool bản cũ?) — Nextion Editor có thể "
                            "ghi đè dữ liệu khi thêm tài nguyên. Chạy 'hmitool repair' để sắp xếp lại.")
        stored = _U32.unpack_from(self.data, self._dir_len)[0]
        if stored != directory_checksum(bytes(self.data[:self._dir_len])):
            problems.append("Checksum bảng mục lục sai.")
        if not self._has_backup:
            problems.append("Bản sao bảng mục lục (offset 0x80000) không khớp bản chính.")
        for name in self.page_entries():
            blob = self.blob(name)
            if len(blob) < 0x38 or _U32.unpack_from(blob, 0)[0] != page_crc(blob):
                problems.append(f"CRC của page {name} sai.")
        return problems

    # ---- project information --------------------------------------------

    def page_entries(self) -> list[str]:
        names = [n for n in self._live if _PAGE_NAME.fullmatch(n)]
        return sorted(names, key=lambda n: int(n[:-3]))

    def font_heights(self) -> dict[int, int]:
        fonts = {}
        for n in self._live:
            m = _FONT_NAME.fullmatch(n)
            if m:
                blob = self.blob(n)
                fonts[int(m.group(1))] = blob[7] if len(blob) > 8 else 0
        return dict(sorted(fonts.items()))

    def font_entries(self) -> list[str]:
        names = [n for n in self._live if _FONT_NAME.fullmatch(n)]
        return sorted(names, key=lambda n: int(n[:-3]))

    def picture_entries(self) -> list[str]:
        names = [n for n in self._live if _PICTURE_NAME.fullmatch(n)]
        return sorted(names, key=lambda n: int(n[:-2]))

    def picture_src_entries(self) -> list[str]:
        names = [n for n in self._live if _PICTURE_SRC_NAME.fullmatch(n)]
        return sorted(names, key=lambda n: int(n[:-3]))

    def video_entries(self) -> list[str]:
        names = [n for n in self._live if _VIDEO_NAME.fullmatch(n)]
        return sorted(names, key=lambda n: int(n[:-2]))

    def audio_entries(self) -> list[str]:
        names = [n for n in self._live if _AUDIO_NAME.fullmatch(n)]
        return sorted(names, key=lambda n: int(n[:-2]))

    def picture_count(self) -> int:
        return len(self.picture_entries())

    def video_count(self) -> int:
        return len(self.video_entries())

    def audio_count(self) -> int:
        return len(self.audio_entries())

    def _main(self) -> bytes:
        return self.blob("main.HMI") if self.has("main.HMI") else b""

    @property
    def model(self) -> tuple[str, str]:
        main = self._main()
        if len(main) < 0x14:
            return ("?", "không rõ")
        crc = _U32.unpack_from(main, 0x10)[0]
        return MODELS.get(crc, (f"0x{crc:08x}", "model chưa biết"))

    @property
    def editor_version(self) -> str:
        main = self._main()
        if len(main) < 0x25:
            return "?"
        return f"{main[0x08]}.{main[0x09]}.{main[0x24]}"

    @property
    def encoding_id(self) -> int | None:
        main = self._main()
        return main[0x0D] if len(main) > 0x0D else None
