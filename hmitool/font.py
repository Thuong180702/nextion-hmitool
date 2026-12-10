"""Nextion .zi font generator and parser.

Generates Nextion-compatible .zi font files directly from TrueType / OpenType
fonts (using Pillow) with 3-bit anti-aliasing (mode 0x03) or 1-bit monochrome
(mode 0x01) and Nextion DP RLE compression.
"""
from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import List, Tuple

from .errors import HMIError

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    Image = None
    ImageDraw = None
    ImageFont = None


def _q3(v8: int) -> int:
    """Quantize 8-bit grayscale (0..255) to 3-bit (0..7)."""
    return (v8 * 7 + 127) // 255


def _runlen_aa(n: int, flags: List[bool], start: int, maxlen: int) -> int:
    j = start
    lim = min(n, start + maxlen)
    while j < lim and flags[j]:
        j += 1
    return j - start


def encode_glyph_aa_dp(src8: List[int], w: int, h: int) -> bytes:
    """Encode an 8-bit grayscale glyph into Nextion 3-bit anti-aliased RLE stream (mode 0x03)."""
    n = w * h
    if n == 0:
        return bytes([0x03, 0x00])

    a = [_q3(v) for v in src8]

    cost = [0xFFFFFFFF] * (n + 1)
    tag = [0] * (n + 1)
    p0 = [0] * (n + 1)
    p1 = [0] * (n + 1)

    cost[n] = 0
    tag[n] = 0xFF

    is_zero = [v == 0 for v in a]
    is_opaque = [v == 7 for v in a]

    for i in range(n - 1, -1, -1):
        best = 0xFFFFFFFF
        btag, bp0, bp1 = 0, 0, 0

        # 00: run of 0 or 7, len 1..31
        if a[i] == 0 or a[i] == 7:
            v = a[i]
            flag = is_zero if v == 0 else is_opaque
            rl = _runlen_aa(n, flag, i, 31)
            for L in range(1, rl + 1):
                cand = 1 + cost[i + L]
                if cand < best:
                    best = cand
                    btag = 0
                    bp0 = 1 if v == 7 else 0
                    bp1 = L

        # 01: trans run (1..31) then 1 or 2 opaque 7s
        if a[i] == 0:
            t = _runlen_aa(n, is_zero, i, 31)
            if t >= 1:
                j = i + t
                if j < n and a[j] == 7:
                    cand1 = 1 + cost[j + 1]
                    if cand1 < best:
                        best = cand1
                        btag = 1
                        bp0 = 0
                        bp1 = t
                    if j + 1 < n and a[j + 1] == 7:
                        cand2 = 1 + cost[j + 2]
                        if cand2 < best:
                            best = cand2
                            btag = 1
                            bp0 = 1
                            bp1 = t

        # 10: short (0..7) trans then one mid-tone (1..6)
        t = 0
        while t < 8 and (i + t) < n and a[i + t] == 0:
            t += 1
        if t <= 7 and (i + t) < n and 1 <= a[i + t] <= 6:
            cand = 1 + cost[i + t + 1]
            if cand < best:
                best = cand
                btag = 2
                bp0 = t
                bp1 = a[i + t] & 7

        # 11: two alphas
        c = a[i] & 7
        d = a[i + 1] & 7 if i + 1 < n else 0
        next_i = min(n, i + 2)
        cand = 1 + cost[next_i]
        if cand < best:
            best = cand
            btag = 3
            bp0 = c
            bp1 = d

        cost[i] = best
        tag[i] = btag
        p0[i] = bp0
        p1[i] = bp1

    out = bytearray([0x03])  # anti-aliased mode
    i = 0
    while i < n:
        t = tag[i]
        A = p0[i]
        B = p1[i]
        if t == 0:
            out.append(((A & 1) << 5) | (B & 31))
            i += B
        elif t == 1:
            out.append((1 << 6) | ((A & 1) << 5) | (B & 31))
            i += B + 1 + (1 if A else 0)
        elif t == 2:
            out.append((2 << 6) | ((A & 7) << 3) | (B & 7))
            i += A + 1
        else:
            out.append((3 << 6) | ((A & 7) << 3) | (B & 7))
            i += 2
    return bytes(out)


def encode_glyph_bw_dp(src8: List[int], w: int, h: int) -> bytes:
    """Encode a monochrome glyph into Nextion 1-bit RLE stream (mode 0x01)."""
    n = w * h
    if n == 0:
        return bytes([0x01, 0x00])

    a = [1 if v >= 128 else 0 for v in src8]

    cost = [0xFFFFFFFF] * (n + 1)
    tag = [0] * (n + 1)
    p0 = [0] * (n + 1)
    p1 = [0] * (n + 1)

    cost[n] = 0
    tag[n] = 0xFF

    for i in range(n - 1, -1, -1):
        best = 0xFFFFFFFF
        btag, bp0, bp1 = 0, 0, 0

        # 00 b xxxxx: run of val (0 or 1), len 1..31
        v = a[i]
        rl = 0
        while i + rl < n and rl < 31 and a[i + rl] == v:
            rl += 1
        for L in range(1, rl + 1):
            cand = 1 + cost[i + L]
            if cand < best:
                best = cand
                btag = 0
                bp0 = v
                bp1 = L

        # 01 b xxxxx: trans run (1..31) then 1 or 2 opaque
        if a[i] == 0:
            t = 0
            while i + t < n and t < 31 and a[i + t] == 0:
                t += 1
            if t >= 1:
                j = i + t
                if j < n and a[j] == 1:
                    cand1 = 1 + cost[j + 1]
                    if cand1 < best:
                        best = cand1
                        btag = 1
                        bp0 = 0
                        bp1 = t
                    if j + 1 < n and a[j + 1] == 1:
                        cand2 = 1 + cost[j + 2]
                        if cand2 < best:
                            best = cand2
                            btag = 1
                            bp0 = 1
                            bp1 = t

        # 10 b xxxxx: t trans then 3 (b=0) or 4 (b=1) opaque
        if a[i] == 0:
            t = 0
            while i + t < n and t < 31 and a[i + t] == 0:
                t += 1
            if t <= 31 and i + t + 2 < n:
                j = i + t
                if a[j] == 1 and a[j + 1] == 1 and a[j + 2] == 1:
                    cand3 = 1 + cost[j + 3]
                    if cand3 < best:
                        best = cand3
                        btag = 2
                        bp0 = 0
                        bp1 = t
                    if j + 3 < n and a[j + 3] == 1:
                        cand4 = 1 + cost[j + 4]
                        if cand4 < best:
                            best = cand4
                            btag = 2
                            bp0 = 1
                            bp1 = t

        # 11 www bbb: www trans (0..7) then bbb opaque (0..7)
        t = 0
        while i + t < n and t < 7 and a[i + t] == 0:
            t += 1
        o = 0
        while i + t + o < n and o < 7 and a[i + t + o] == 1:
            o += 1
        adv = t + o
        if adv > 0:
            cand = 1 + cost[i + adv]
            if cand < best:
                best = cand
                btag = 3
                bp0 = t
                bp1 = o

        cost[i] = best
        tag[i] = btag
        p0[i] = bp0
        p1[i] = bp1

    out = bytearray([0x01])  # 1-bit mode
    i = 0
    while i < n:
        t = tag[i]
        A = p0[i]
        B = p1[i]
        if t == 0:
            out.append(((A & 1) << 5) | (B & 31))
            i += B
        elif t == 1:
            out.append((1 << 6) | ((A & 1) << 5) | (B & 31))
            i += B + 1 + (1 if A else 0)
        elif t == 2:
            out.append((2 << 6) | ((A & 1) << 5) | (B & 31))
            i += B + (4 if A else 3)
        else:
            out.append((3 << 6) | ((A & 7) << 3) | (B & 7))
            i += A + B
    return bytes(out)


def _load_pillow_font(font_source: str, height: int) -> Tuple[object, int]:
    """Load a FreeType font through Pillow, calibrated to the given pixel height."""
    if ImageFont is None:
        raise HMIError("Chưa cài đặt Pillow. Hãy chạy 'pip install Pillow' để tự tạo Font.")

    # Try resolving path directly or through system fonts
    candidates = [font_source]
    if not os.path.isabs(font_source):
        # Check system fonts folder on Windows
        win_fonts = Path(os.environ.get("WINDIR", "C:\\Windows")) / "Fonts"
        for ext in ("", ".ttf", ".otf"):
            candidates.append(str(win_fonts / f"{font_source}{ext}"))
            candidates.append(f"{font_source}{ext}")

    font = None
    for cand in candidates:
        try:
            # Calibrate pt size to achieve desired pixel height
            test_size = max(8, int(height * 0.85))
            font = ImageFont.truetype(cand, test_size)
            break
        except OSError:
            continue

    if font is None:
        raise HMIError(f"Không tìm thấy font '{font_source}'. Hãy truyền đường dẫn file .ttf/.otf hoặc tên font hệ thống (vd 'arial').")

    # Fine-tune size so max glyph height fits within `height`
    best_size = int(height * 0.85)
    for delta in (-4, -3, -2, -1, 0, 1, 2, 3, 4):
        trial = max(8, int(height * 0.82) + delta)
        f = ImageFont.truetype(cand, trial)
        bbox = f.getbbox("Mgjpqy108")
        if bbox:
            h_measured = bbox[3] - bbox[1]
            if h_measured <= height:
                best_size = trial
                font = f
            else:
                break
    return font, best_size


def generate_zi(font_source: str, height: int, encoding: str = "ascii",
                font_name: str | None = None, anti_alias: bool = True,
                output_path: str | Path | None = None) -> bytes:
    """Generate a Nextion-compatible .zi font file."""
    font, _ = _load_pillow_font(font_source, height)

    encoding_lower = encoding.lower()
    is_utf8 = "utf" in encoding_lower

    if not is_utf8:
        # Standard ASCII: 95 characters (32..126)
        chars = [chr(c) for c in range(32, 127)]
    else:
        # ASCII + basic extended
        chars = [chr(c) for c in range(32, 127)]

    glyph_count = len(chars)
    clean_name = font_name or f"Sans{height}{'utf8' if is_utf8 else 'ascii'}"
    # Nextion editor names usually padded with space
    name_bytes = (clean_name.strip() + " ").encode("ascii", errors="replace")
    desc_len = len(name_bytes)

    # Render each glyph
    rendered_glyphs = []
    for ch in chars:
        code = ord(ch)
        if ch == " ":
            # Space glyph: approximate width
            bbox = font.getbbox("n")
            w = max(4, (bbox[2] - bbox[0]) if bbox else height // 3)
            src8 = [0] * (w * height)
        else:
            bbox = font.getbbox(ch)
            if bbox:
                x0, y0, x1, y1 = bbox
                w = max(1, x1 - x0 + 2)
            else:
                w = max(4, height // 3)
            img = Image.new("L", (w, height), 0)
            draw = ImageDraw.Draw(img)
            # Baseline offset
            draw.text((1, 0), ch, font=font, fill=255)
            src8 = list(img.tobytes())

        if anti_alias:
            enc = encode_glyph_aa_dp(src8, w, height)
        else:
            enc = encode_glyph_bw_dp(src8, w, height)

        rendered_glyphs.append((code, w, enc))

    # Char map table (10 bytes per glyph)
    # File layout:
    # 0x00..0x2C: Header 44 bytes
    # 0x2C..0x2C+desc_len: font name
    # Charmap begins at: 0x2C + desc_len
    cmap_start = 0x2C + desc_len
    charmap_bytes = 10 * glyph_count

    # First glyph starts right after charmap
    base_glyph_offset = charmap_bytes
    cur_offset = base_glyph_offset

    table_entries = []
    glyph_streams = []
    for code, width, enc in rendered_glyphs:
        table_entries.append((code, width, cur_offset, len(enc)))
        glyph_streams.append(enc)
        cur_offset += len(enc)

    total_glyph_bytes = cur_offset - base_glyph_offset
    total_data_len = desc_len + charmap_bytes + total_glyph_bytes

    # Build Header (44 bytes = 0x2C)
    H = bytearray(0x2C)
    H[0x00] = 0x04  # version 4
    H[0x01] = 0xFF
    H[0x02] = 0x00
    H[0x03] = 0x0A  # orientation
    H[0x04] = 0x18 if is_utf8 else 0x01  # encoding: 0x01 = ASCII, 0x18 = UTF-8
    H[0x05] = 0x02 if is_utf8 else 0x01
    H[0x06] = 0x00
    H[0x07] = height & 0xFF
    H[0x08] = 0xFF
    H[0x09] = 0xFF
    H[0x0A] = 0x20  # first char (space = 32)
    H[0x0B] = 0x7E  # last char (~ = 126)
    struct.pack_into("<H", H, 0x0C, glyph_count)
    H[0x10] = 0x06 if is_utf8 else 0x04  # version
    H[0x11] = desc_len
    # total len
    struct.pack_into("<I", H, 0x14, total_data_len)
    # data addr (0x2C)
    struct.pack_into("<I", H, 0x18, 0x2C)
    H[0x1C] = 0xFF
    H[0x1E] = 0x01
    H[0x1F] = 0x01  # variable width
    H[0x20] = desc_len
    H[0x21] = 0x00  # align8 = 0
    struct.pack_into("<I", H, 0x24, glyph_count)

    body = bytearray(H)
    body += name_bytes

    # Append 10-byte entries for each character
    for code, width, offset_from_cmap, size in table_entries:
        # e[0..1]: code (uint16)
        # e[2]: width (uint8)
        # e[3..4]: kerning / reserved = 0
        # e[5..7]: 24-bit offset from cmap start
        # e[8..9]: size (uint16)
        entry = bytearray(10)
        struct.pack_into("<H", entry, 0, code)
        entry[2] = width & 0xFF
        entry[5] = offset_from_cmap & 0xFF
        entry[6] = (offset_from_cmap >> 8) & 0xFF
        entry[7] = (offset_from_cmap >> 16) & 0xFF
        struct.pack_into("<H", entry, 8, size)
        body += entry

    # Append all glyph bitstreams
    for enc in glyph_streams:
        body += enc

    result = bytes(body)
    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(result)
    return result


def parse_zi_metadata(blob: bytes) -> dict:
    """Parse header and metadata of a .zi font file."""
    if len(blob) < 0x2C:
        raise HMIError("Dữ liệu font .zi quá ngắn (nhỏ hơn 44 byte).")
    version = blob[0]
    encoding_id = blob[4]
    height = blob[7]
    glyph_count = struct.unpack_from("<H", blob, 12)[0]
    desc_len = blob[0x11] if len(blob) > 0x11 else 12
    font_name = blob[0x2C:0x2C + desc_len].split(b"\x00")[0].decode("latin-1", errors="replace").strip()
    return {
        "version": version,
        "encoding_id": encoding_id,
        "height": height,
        "glyph_count": glyph_count,
        "font_name": font_name,
        "total_bytes": len(blob),
    }
