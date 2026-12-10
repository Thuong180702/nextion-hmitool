"""Nextion GmovMaker (.gmov) animation encoder, parser, and extractor.

Converts animated GIFs, image sequences (PNG/JPG/BMP/WEBP), or video files
(MP4/AVI/MOV/MKV) into Nextion Intelligent Series ``.gmov`` containers
purely in Python without opening GmovMaker.exe.
"""
from __future__ import annotations

import io
import re
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from .errors import HMIError
from .video import find_ffmpeg

try:
    from PIL import Image, ImageSequence
except ImportError:
    Image = None
    ImageSequence = None

GMOV_MAGIC = b"GMOV"
IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".webp"})
VIDEO_EXTS = frozenset({".mp4", ".avi", ".mov", ".mkv"})
_NAT_KEY = re.compile(r"(\d+)")


def _natural_sort_key(path: Path) -> list:
    return [int(part) if part.isdigit() else part.lower() for part in _NAT_KEY.split(path.name)]


def _ensure_pillow() -> None:
    if Image is None or ImageSequence is None:
        raise HMIError("Chưa cài đặt Pillow. Hãy chạy 'pip install Pillow' để tạo file .gmov.")


def _frame_to_jpeg(
    im_rgba,
    target_size: Tuple[int, int],
    quality: int,
    bg_color: Tuple[int, int, int],
) -> bytes:
    if im_rgba.size != target_size:
        im_rgba = im_rgba.resize(target_size, Image.Resampling.LANCZOS)
    bg = Image.new("RGBA", target_size, (*bg_color, 255))
    rgb = Image.alpha_composite(bg, im_rgba).convert("RGB")
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=max(1, min(100, quality)), progressive=False, optimize=False)
    return buf.getvalue()


def _load_frames_from_gif(
    gif_path: Path,
    default_delay_ms: int,
    override_delay_ms: Optional[int],
) -> List[Tuple[object, int]]:
    _ensure_pillow()
    frames: List[Tuple[object, int]] = []
    with Image.open(gif_path) as im:
        for frame in ImageSequence.Iterator(im):
            rgba = frame.convert("RGBA").copy()
            dur = override_delay_ms
            if dur is None:
                raw_dur = int(frame.info.get("duration", 0) or 0)
                dur = raw_dur if raw_dur > 0 else default_delay_ms
            frames.append((rgba, max(10, dur)))
    if not frames:
        raise HMIError(f"Không trích xuất được khung hình nào từ {gif_path.name}")
    return frames


def _load_frames_from_video(
    video_path: Path,
    width: Optional[int],
    height: Optional[int],
    fps: int,
) -> List[Tuple[object, int]]:
    _ensure_pillow()
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise HMIError("Không tìm thấy 'ffmpeg'. Hãy cài đặt ffmpeg để chuyển đổi video sang .gmov.")
    delay_ms = max(10, int(round(1000 / max(1, fps))))
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        pattern = tmp_path / "f_%05d.png"
        cmd = [ffmpeg, "-y", "-i", str(video_path)]
        if width and height:
            cmd += ["-vf", f"scale={width}:{height}"]
        elif width:
            cmd += ["-vf", f"scale={width}:-1"]
        elif height:
            cmd += ["-vf", f"scale=-1:{height}"]
        cmd += ["-r", str(max(1, fps)), str(pattern)]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0:
            raise HMIError(f"Lỗi khi tách khung hình bằng ffmpeg: {res.stderr[-300:]}")
        files = sorted(tmp_path.glob("f_*.png"))
        if not files:
            raise HMIError(f"Không trích xuất được khung hình nào từ {video_path.name}")
        frames = []
        for f in files:
            with Image.open(f) as im:
                frames.append((im.convert("RGBA").copy(), delay_ms))
        return frames


def _collect_source_frames(
    inputs: str | Path | Sequence[str | Path],
    width: Optional[int],
    height: Optional[int],
    fps: int,
    delay_ms: Optional[int],
) -> List[Tuple[object, int]]:
    _ensure_pillow()
    default_delay = delay_ms if delay_ms is not None else max(10, int(round(1000 / max(1, fps))))
    items = [Path(inputs)] if isinstance(inputs, (str, Path)) else [Path(p) for p in inputs]
    if not items:
        raise HMIError("Chưa cung cấp file nguồn (GIF, thư mục ảnh, danh sách ảnh hoặc video) để tạo .gmov.")

    frames: List[Tuple[object, int]] = []
    for item in items:
        p = item.resolve()
        if not p.exists():
            raise HMIError(f"Không tìm thấy nguồn đầu vào: {p}")
        if p.is_dir():
            img_files = sorted(
                (f for f in p.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTS),
                key=_natural_sort_key,
            )
            if not img_files:
                raise HMIError(f"Thư mục {p} không có file ảnh nào ({', '.join(sorted(IMAGE_EXTS))}).")
            for f in img_files:
                with Image.open(f) as im:
                    frames.append((im.convert("RGBA").copy(), default_delay))
        else:
            ext = p.suffix.lower()
            if ext == ".gif":
                frames.extend(_load_frames_from_gif(p, default_delay, delay_ms))
            elif ext in IMAGE_EXTS:
                with Image.open(p) as im:
                    frames.append((im.convert("RGBA").copy(), default_delay))
            elif ext in VIDEO_EXTS:
                frames.extend(_load_frames_from_video(p, width, height, fps))
            else:
                raise HMIError(f"Định dạng không hỗ trợ cho .gmov: {p.name}")

    if not frames:
        raise HMIError("Không có khung hình nào để đóng gói thành .gmov.")
    return frames


def convert_to_gmov(
    inputs: str | Path | Sequence[str | Path],
    output_path: Optional[str | Path] = None,
    width: Optional[int] = None,
    height: Optional[int] = None,
    fps: int = 10,
    delay_ms: Optional[int] = None,
    quality: int = 86,
    bg_color: Tuple[int, int, int] = (0, 0, 0),
) -> bytes:
    """Create a Nextion ``.gmov`` animation container from GIF, images, or video."""
    if fps <= 0 or fps > 255:
        raise HMIError(f"FPS không hợp lệ: {fps} (phải từ 1..255).")
    if quality < 1 or quality > 100:
        raise HMIError(f"Chất lượng JPEG không hợp lệ: {quality} (phải từ 1..100).")

    frames = _collect_source_frames(inputs, width=width, height=height, fps=fps, delay_ms=delay_ms)
    first_w, first_h = frames[0][0].size
    target_w = width if width is not None else (max(1, round(first_w * height / first_h)) if height else first_w)
    target_h = height if height is not None else (max(1, round(first_h * width / first_w)) if width else first_h)
    target_size = (target_w, target_h)

    frame_jpegs: List[bytes] = []
    frame_delays: List[int] = []
    for rgba, d_ms in frames:
        frame_jpegs.append(_frame_to_jpeg(rgba, target_size, quality=quality, bg_color=bg_color))
        frame_delays.append(int(d_ms))

    nframes = len(frame_jpegs)
    table_size = nframes * 40
    total_data = table_size + sum(len(b) for b in frame_jpegs)
    duration_ms = sum(frame_delays)
    eff_fps = max(1, min(255, int(round(nframes * 1000 / duration_ms)))) if duration_ms > 0 else fps

    # 76-byte GMOV header (same Videoxinxi layout as Nextion GmovMaker)
    H = bytearray(76)
    H[0:4] = GMOV_MAGIC
    H[4] = 10               # dire = 10 (default orientation)
    H[5] = quality & 0xFF   # quality (default 86 = 0x56)
    H[6] = eff_fps & 0xFF   # fps
    H[7] = 0                # encodeen = 0
    struct.pack_into("<I", H, 8, 76)
    struct.pack_into("<I", H, 12, nframes)
    struct.pack_into("<H", H, 16, target_w)
    struct.pack_into("<H", H, 18, target_h)
    struct.pack_into("<I", H, 20, 0)
    struct.pack_into("<I", H, 24, total_data)
    struct.pack_into("<I", H, 28, 0)
    struct.pack_into("<I", H, 32, 0)
    struct.pack_into("<I", H, 36, duration_ms)
    struct.pack_into("<I", H, 40, total_data)
    struct.pack_into("<I", H, 44, 0x00001000)

    # 40-byte frame table per frame
    table = bytearray()
    cur_offset_from_hdr = table_size
    for jdata, d_ms in zip(frame_jpegs, frame_delays):
        flen = len(jdata)
        entry = bytearray(40)
        entry[0:4] = b"\x0a\x00\x00\x01"
        struct.pack_into("<I", entry, 4, d_ms)
        struct.pack_into("<I", entry, 8, cur_offset_from_hdr)
        struct.pack_into("<H", entry, 12, target_w)
        struct.pack_into("<H", entry, 14, target_h)
        struct.pack_into("<I", entry, 16, flen)
        table += entry
        cur_offset_from_hdr += flen

    full_data = bytearray(H)
    full_data += table
    for jdata in frame_jpegs:
        full_data += jdata

    result = bytes(full_data)
    if output_path is not None:
        out = Path(output_path).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(result)
    return result


def parse_gmov_metadata(source: str | Path | bytes) -> dict:
    """Parse header of a Nextion .gmov file."""
    raw = Path(source).read_bytes() if isinstance(source, (str, Path)) else source
    if len(raw) < 76 or raw[0:4] != GMOV_MAGIC:
        raise HMIError("Không phải định dạng file Nextion .gmov hợp lệ (thiếu header 'GMOV').")

    quality = raw[5]
    fps = raw[6]
    nframes = struct.unpack_from("<I", raw, 12)[0]
    w, h = struct.unpack_from("<HH", raw, 16)
    total_data = struct.unpack_from("<I", raw, 24)[0]
    duration_ms = struct.unpack_from("<I", raw, 36)[0]

    return {
        "magic": "GMOV",
        "nframes": nframes,
        "width": w,
        "height": h,
        "fps": fps,
        "quality": quality,
        "duration_ms": duration_ms,
        "total_data": total_data,
        "total_size": 76 + total_data,
    }


def extract_gmov_frames(source: str | Path | bytes, out_dir: str | Path) -> List[Path]:
    """Extract all JPEG frames from a .gmov file into ``out_dir``."""
    raw = Path(source).read_bytes() if isinstance(source, (str, Path)) else source
    meta = parse_gmov_metadata(raw)
    nframes = meta["nframes"]
    dest = Path(out_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    saved: List[Path] = []
    for i in range(nframes):
        entry_off = 76 + i * 40
        if entry_off + 40 > len(raw):
            raise HMIError(f"Bảng frame .gmov bị cắt ngắn tại frame {i}.")
        data_rel = struct.unpack_from("<I", raw, entry_off + 8)[0]
        flen = struct.unpack_from("<I", raw, entry_off + 16)[0]
        start = 76 + data_rel
        end = start + flen
        if end > len(raw):
            raise HMIError(f"Dữ liệu frame {i} vượt quá kích thước file .gmov.")
        out_file = dest / f"frame_{i:05d}.jpg"
        out_file.write_bytes(raw[start:end])
        saved.append(out_file)
    return saved
