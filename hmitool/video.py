"""Nextion .video converter and parser.

Converts standard video formats (MP4, AVI, MKV, MOV) to Nextion-compatible .video
files (Motion-JPEG container with 76-byte header and 40-byte frame table).
"""
from __future__ import annotations

import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import Optional, Tuple

from .compiler import find_nextion_editor_optional
from .errors import HMIError


def find_ffmpeg() -> Optional[str]:
    """Locate ffmpeg (or Nextion Editor's bundled ffmpegmaker.exe) on the system."""
    # 1. Explicit env var or PATH
    env_ff = os.environ.get("FFMPEG_PATH")
    if env_ff and Path(env_ff).is_file():
        return str(Path(env_ff).resolve())
    cmd = shutil.which("ffmpeg")
    if cmd:
        return cmd

    # 2. Common Windows user/system install locations (no hardcoded usernames)
    candidates: list[Path] = []
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        candidates.append(Path(local_app) / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe")
    user_prof = os.environ.get("USERPROFILE", "")
    if user_prof:
        candidates.append(Path(user_prof) / "scoop" / "shims" / "ffmpeg.exe")
    for pf in (os.environ.get("ProgramFiles", r"C:\Program Files"), r"C:\Program Files"):
        if pf:
            candidates.append(Path(pf) / "ffmpeg" / "bin" / "ffmpeg.exe")

    # 3. Bundled ffmpegmaker.exe inside discovered Nextion Editor installation
    editor = find_nextion_editor_optional()
    if editor:
        candidates.append(editor.parent / "VideoBox" / "ffmpegmaker.exe")

    for p in candidates:
        if p.is_file():
            return str(p.resolve())
    return None


def convert_to_nextion_video(
    input_path: str | Path,
    output_path: Optional[str | Path] = None,
    width: int = 800,
    height: int = 480,
    fps: int = 15,
    quality: int = 3,
) -> bytes:
    """Convert a video file (MP4, etc.) to Nextion .video format using ffmpeg."""
    input_p = Path(input_path).resolve()
    if not input_p.exists():
        raise HMIError(f"Không tìm thấy file video {input_p}")

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise HMIError("Không tìm thấy 'ffmpeg'. Hãy cài đặt ffmpeg để chuyển đổi video sang định dạng Nextion.")

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        pattern = tmp_path / "f_%05d.jpg"

        # Run ffmpeg to extract frames as JPEG
        args = [
            ffmpeg,
            "-y",
            "-i", str(input_p),
            "-vf", f"scale={width}:{height}",
            "-r", str(fps),
            "-q:v", str(quality),
            str(pattern),
        ]
        res = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0:
            raise HMIError(f"Lỗi khi chuyển đổi video bằng ffmpeg: {res.stderr[-300:]}")

        # Gather frames in order
        frame_files = sorted(tmp_path.glob("f_*.jpg"))
        if not frame_files:
            raise HMIError(f"Không trích xuất được khung hình nào từ {input_p.name}")

        nframes = len(frame_files)
        frame_jpegs = [f.read_bytes() for f in frame_files]

        table_size = nframes * 40
        total_data = table_size + sum(len(b) for b in frame_jpegs)
        duration_ms = int(nframes * 1000 / fps)

        # Build 76-byte header
        H = bytearray(76)
        H[0:4] = b"VIDE"
        H[4:8] = b"\x0a\x50\x0c\x00"
        struct.pack_into("<I", H, 8, 76)  # header size
        struct.pack_into("<I", H, 12, nframes)
        struct.pack_into("<H", H, 16, width)
        struct.pack_into("<H", H, 18, height)
        struct.pack_into("<I", H, 20, 0)
        struct.pack_into("<I", H, 24, total_data)
        struct.pack_into("<I", H, 28, 0)
        struct.pack_into("<I", H, 32, 0)
        struct.pack_into("<I", H, 36, duration_ms)
        struct.pack_into("<I", H, 40, total_data)
        struct.pack_into("<I", H, 44, 0x00001000)

        # Build 40-byte frame table
        table = bytearray()
        cur_offset_from_hdr = table_size
        for jdata in frame_jpegs:
            flen = len(jdata)
            entry = bytearray(40)
            entry[0:8] = b"\x0a\x00\x00\x01\x00\x00\x00\x00"
            struct.pack_into("<I", entry, 8, cur_offset_from_hdr)
            struct.pack_into("<H", entry, 12, width)
            struct.pack_into("<H", entry, 14, height)
            struct.pack_into("<I", entry, 16, flen)
            table += entry
            cur_offset_from_hdr += flen

        # Combine header + table + all JPEGs
        full_data = bytearray(H)
        full_data += table
        for jdata in frame_jpegs:
            full_data += jdata

        result = bytes(full_data)
        if output_path:
            out = Path(output_path).resolve()
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(result)
        return result


def parse_video_metadata(source: str | Path | bytes) -> dict:
    """Parse header of a .video file."""
    if isinstance(source, (str, Path)):
        header = Path(source).read_bytes()[:76]
    else:
        header = source[:76]

    if len(header) < 76 or header[0:4] != b"VIDE":
        raise HMIError("Không phải định dạng file Nextion .video hợp lệ.")

    nframes = struct.unpack_from("<I", header, 12)[0]
    w, h = struct.unpack_from("<HH", header, 16)
    total_data = struct.unpack_from("<I", header, 24)[0]
    duration_ms = struct.unpack_from("<I", header, 36)[0]

    return {
        "magic": "VIDE",
        "nframes": nframes,
        "width": w,
        "height": h,
        "duration_ms": duration_ms,
        "total_data": total_data,
        "total_size": 76 + total_data,
    }
