"""Nextion image (.is and .i) engine.

Handles building and extracting Nextion image resources:
- <id>.is: Stores the source image (PNG) with a 27-byte Nextion header.
- <id>.i: Stores the runtime 16-bit RGB565 pixel buffer (with a 24-byte Nextion header).
"""
from __future__ import annotations

import io
import struct
from pathlib import Path
from typing import Tuple

from .errors import HMIError

try:
    from PIL import Image
except ImportError:
    Image = None


def _load_image(source: Path | str | bytes) -> Tuple[object, int, int, bytes]:
    """Load image using Pillow, returning (PIL.Image in RGBA, width, height, png_bytes)."""
    if Image is None:
        raise HMIError("Chưa cài đặt Pillow. Hãy chạy 'pip install Pillow' để quản lý hình ảnh.")

    if isinstance(source, (str, Path)):
        path = Path(source)
        if not path.exists():
            raise HMIError(f"Không tìm thấy file ảnh {path}")
        im = Image.open(path)
    else:
        im = Image.open(io.BytesIO(source))

    w, h = im.size
    im_rgba = im.convert("RGBA")

    # Save as PNG stream
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    png_bytes = buf.getvalue()
    return im_rgba, w, h, png_bytes


def build_is_entry(source: Path | str | bytes, width: int | None = None, height: int | None = None) -> bytes:
    """Build a Nextion <id>.is entry (27-byte header + PNG stream)."""
    im_rgba, w, h, png_bytes = _load_image(source)
    if width is not None and height is not None and (w != width or h != height):
        im_rgba = im_rgba.resize((width, height), Image.Resampling.LANCZOS)
        w, h = width, height
        buf = io.BytesIO()
        im_rgba.save(buf, format="PNG")
        png_bytes = buf.getvalue()

    header = bytearray(27)
    header[0:4] = b"\x0a\x64\x01\x01"
    struct.pack_into("<I", header, 8, 27)  # offset to PNG
    struct.pack_into("<H", header, 12, w)
    struct.pack_into("<H", header, 14, h)
    struct.pack_into("<I", header, 16, len(png_bytes))
    header[24:27] = b"png"
    return bytes(header) + png_bytes


def build_i_entry(source: Path | str | bytes, width: int | None = None, height: int | None = None) -> bytes:
    """Build a Nextion <id>.i entry (24-byte header + 16-bit RGB565 little-endian pixels)."""
    im_rgba, w, h, _ = _load_image(source)
    if width is not None and height is not None and (w != width or h != height):
        im_rgba = im_rgba.resize((width, height), Image.Resampling.LANCZOS)
        w, h = width, height

    # Convert RGBA to RGB565
    raw_rgba = im_rgba.tobytes()
    raw_pixels = bytearray(w * h * 2)
    for i in range(w * h):
        r = (raw_rgba[i * 4] >> 3) & 0x1F
        g = (raw_rgba[i * 4 + 1] >> 2) & 0x3F
        b = (raw_rgba[i * 4 + 2] >> 3) & 0x1F
        rgb565 = (r << 11) | (g << 5) | b
        raw_pixels[i * 2] = rgb565 & 0xFF
        raw_pixels[i * 2 + 1] = (rgb565 >> 8) & 0xFF

    # 24-byte header for uncompressed RGB565
    header = bytearray(24)
    header[0:4] = b"\x0a\x64\x01\x00"
    struct.pack_into("<I", header, 8, 24)  # header size
    struct.pack_into("<H", header, 12, w)
    struct.pack_into("<H", header, 14, h)
    struct.pack_into("<I", header, 16, len(raw_pixels))
    return bytes(header) + bytes(raw_pixels)


def extract_png_from_is(blob: bytes) -> Tuple[bytes, int, int]:
    """Extract raw PNG bytes and (width, height) from a <id>.is entry."""
    if len(blob) < 27:
        raise HMIError("Dữ liệu .is quá ngắn.")
    w, h = struct.unpack_from("<HH", blob, 12)
    png_data = blob[27:]
    return png_data, w, h


def decode_i_to_png(blob: bytes) -> Tuple[bytes, int, int]:
    """Decode a <id>.i (RGB565) entry back to PNG bytes."""
    if Image is None:
        raise HMIError("Chưa cài đặt Pillow để giải mã ảnh .i.")
    if len(blob) < 24:
        raise HMIError("Dữ liệu .i quá ngắn.")
    w, h = struct.unpack_from("<HH", blob, 12)
    data = blob[24:]
    if len(data) < w * h * 2:
        raise HMIError(f"Dữ liệu .i không đủ kích thước ({len(data)} < {w * h * 2})")

    img = Image.new("RGB", (w, h))
    pixels = img.load()
    idx = 0
    for y in range(h):
        for x in range(w):
            rgb565 = struct.unpack_from("<H", data, idx)[0]
            idx += 2
            r = ((rgb565 >> 11) & 0x1F) * 255 // 31
            g = ((rgb565 >> 5) & 0x3F) * 255 // 63
            b = (rgb565 & 0x1F) * 255 // 31
            pixels[x, y] = (r, g, b)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue(), w, h


# ---------------------------------------------------------------- PictureBox (.xi / ExPicture)

XI_MAGIC = b"hmipicxi"
VALID_DIRECTIONS = (0, 90, 180, 270)


def _prepare_rgb_image(
    source: Path | str | bytes,
    width: int | None = None,
    height: int | None = None,
    direction: int = 0,
    bg_color: Tuple[int, int, int] = (0, 0, 0),
):
    """Load, resize, rotate, and alpha-composite an image into an RGB PIL.Image."""
    if direction not in VALID_DIRECTIONS:
        raise HMIError(f"Góc xoay không hợp lệ: {direction} (chỉ hỗ trợ 0, 90, 180, 270).")
    im_rgba, w, h, _ = _load_image(source)
    if width is not None or height is not None:
        target_w = width if width is not None else max(1, round(w * height / h))
        target_h = height if height is not None else max(1, round(h * width / w))
        if (w, h) != (target_w, target_h):
            im_rgba = im_rgba.resize((target_w, target_h), Image.Resampling.LANCZOS)

    if direction == 90:
        im_rgba = im_rgba.transpose(Image.Transpose.ROTATE_270)
    elif direction == 180:
        im_rgba = im_rgba.transpose(Image.Transpose.ROTATE_180)
    elif direction == 270:
        im_rgba = im_rgba.transpose(Image.Transpose.ROTATE_90)

    # Alpha-composite onto background color so transparent PNGs don't get garbage RGB
    bg = Image.new("RGBA", im_rgba.size, (*bg_color, 255))
    composed = Image.alpha_composite(bg, im_rgba).convert("RGB")
    return composed


def convert_to_xi(
    source: Path | str | bytes,
    output_path: Path | str | None = None,
    width: int | None = None,
    height: int | None = None,
    direction: int = 0,
    bg_color: Tuple[int, int, int] = (0, 0, 0),
) -> bytes:
    """Convert an image (PNG/JPG/BMP/...) into a Nextion PictureBox .xi file.

    Binary layout (matching Nextion PictureBox.exe):
      - 8 bytes : ASCII magic ``hmipicxi``
      - 24 bytes: Picturexinxi header (format=0a 64 01 00, pictureid=0xFFFF,
                  dataaddr=24, width u16, height u16, data_size u32, reserved=0)
      - payload : 16-bit RGB565 little-endian pixel buffer (width * height * 2)
    """
    im_rgb = _prepare_rgb_image(source, width=width, height=height, direction=direction, bg_color=bg_color)
    w, h = im_rgb.size
    raw_rgb = im_rgb.tobytes()
    raw_pixels = bytearray(w * h * 2)
    for i in range(w * h):
        r = (raw_rgb[i * 3] >> 3) & 0x1F
        g = (raw_rgb[i * 3 + 1] >> 2) & 0x3F
        b = (raw_rgb[i * 3 + 2] >> 3) & 0x1F
        rgb565 = (r << 11) | (g << 5) | b
        raw_pixels[i * 2] = rgb565 & 0xFF
        raw_pixels[i * 2 + 1] = (rgb565 >> 8) & 0xFF

    header = bytearray(24)
    header[0:4] = b"\x0a\x64\x01\x00"
    struct.pack_into("<I", header, 4, 0x0000FFFF)  # pictureid = 65535 (external)
    struct.pack_into("<I", header, 8, 24)          # dataaddr = sizeof(Picturexinxi)
    struct.pack_into("<H", header, 12, w)
    struct.pack_into("<H", header, 14, h)
    struct.pack_into("<I", header, 16, len(raw_pixels))

    result = XI_MAGIC + bytes(header) + bytes(raw_pixels)
    if output_path is not None:
        out = Path(output_path).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(result)
    return result


def convert_to_ex_jpg(
    source: Path | str | bytes,
    output_path: Path | str | None = None,
    width: int | None = None,
    height: int | None = None,
    direction: int = 0,
    quality: int = 85,
    bg_color: Tuple[int, int, int] = (0, 0, 0),
) -> bytes:
    """Convert an image to a Nextion ExPicture-compatible Baseline DCT JPEG."""
    im_rgb = _prepare_rgb_image(source, width=width, height=height, direction=direction, bg_color=bg_color)
    buf = io.BytesIO()
    im_rgb.save(buf, format="JPEG", quality=max(1, min(100, quality)), progressive=False, optimize=False)
    result = buf.getvalue()
    if output_path is not None:
        out = Path(output_path).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(result)
    return result


def parse_xi_metadata(source: Path | str | bytes) -> dict:
    """Parse header metadata of a Nextion .xi external picture file."""
    raw = Path(source).read_bytes() if isinstance(source, (str, Path)) else source
    if len(raw) < 32 or raw[:8] != XI_MAGIC:
        raise HMIError("Không phải định dạng file Nextion .xi hợp lệ (thiếu header 'hmipicxi').")
    hdr = raw[8:32]
    pic_id = struct.unpack_from("<I", hdr, 4)[0]
    data_addr = struct.unpack_from("<I", hdr, 8)[0]
    w, h = struct.unpack_from("<HH", hdr, 12)
    data_size = struct.unpack_from("<I", hdr, 16)[0]
    return {
        "magic": "hmipicxi",
        "picture_id": pic_id,
        "data_offset": 8 + data_addr,
        "width": w,
        "height": h,
        "data_size": data_size,
        "total_size": len(raw),
    }


def decode_xi_to_png(source: Path | str | bytes) -> Tuple[bytes, int, int]:
    """Decode a Nextion .xi file back to PNG bytes."""
    raw = Path(source).read_bytes() if isinstance(source, (str, Path)) else source
    parse_xi_metadata(raw)
    return decode_i_to_png(raw[8:])
