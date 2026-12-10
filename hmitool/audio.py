"""Nextion Audio (.wav) conversion, metadata parsing and handling.

Nextion Intelligent Series displays support onboard audio playback of 16-bit PCM WAV files
via internal resources (<id>.w) or external SD card paths.
"""
from __future__ import annotations

import math
import os
import shutil
import struct
import subprocess
from pathlib import Path
from typing import BinaryIO

from .errors import HMIError
from .video import find_ffmpeg as _find_ffmpeg_optional


def find_ffmpeg() -> str:
    """Return the path to an available ffmpeg executable, or raise HMIError."""
    found = _find_ffmpeg_optional()
    if found:
        return found
    raise HMIError(
        "Không tìm thấy 'ffmpeg' trên hệ thống. "
        "Hãy cài đặt ffmpeg (vd 'winget install Gyan.FFmpeg') hoặc cài Nextion Editor."
    )


def parse_wav_metadata(blob: bytes) -> dict:
    """Parse RIFF/WAVE headers and extract metadata (channels, sample rate, duration)."""
    if len(blob) < 44 or not blob.startswith(b"RIFF") or blob[8:12] != b"WAVE":
        raise HMIError("Dữ liệu không phải là định dạng RIFF/WAVE chuẩn.")
    offset = 12
    fmt_found = False
    channels = 1
    sample_rate = 16000
    byte_rate = 32000
    bits_per_sample = 16
    data_size = 0

    while offset + 8 <= len(blob):
        chunk_id = blob[offset:offset + 4]
        chunk_size = struct.unpack_from("<I", blob, offset + 4)[0]
        chunk_data_offset = offset + 8
        if chunk_id == b"fmt " and chunk_size >= 16:
            audio_format, channels, sample_rate, byte_rate, block_align, bits_per_sample = struct.unpack_from(
                "<HHIIHH", blob, chunk_data_offset
            )
            fmt_found = True
        elif chunk_id == b"data":
            data_size = min(chunk_size, len(blob) - chunk_data_offset)
            break
        offset = chunk_data_offset + chunk_size
        # Chunk padding for 2-byte word alignment
        if chunk_size % 2 == 1:
            offset += 1

    if not fmt_found:
        raise HMIError("Không tìm thấy khối 'fmt ' trong file WAV.")

    duration_ms = int((data_size / byte_rate) * 1000) if byte_rate > 0 else 0
    return {
        "channels": channels,
        "sample_rate": sample_rate,
        "bits_per_sample": bits_per_sample,
        "duration_ms": duration_ms,
        "total_size": len(blob),
    }


def convert_to_nextion_wav(
    input_audio_path: str | Path,
    output_wav_path: str | Path | None = None,
    sample_rate: int = 16000,
    channels: int = 1,
) -> bytes:
    """Convert any source audio file (mp3, wav, m4a, ogg) to 16-bit PCM WAV for Nextion."""
    in_path = Path(input_audio_path).resolve()
    if not in_path.is_file():
        raise HMIError(f"Không tìm thấy file âm thanh nguồn: {in_path}")

    ffmpeg = find_ffmpeg()
    out_target = Path(output_wav_path).resolve() if output_wav_path else in_path.with_suffix(".nextion.wav")
    out_target.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(in_path),
        "-vn",
        "-c:a",
        "pcm_s16le",
        "-ar",
        str(sample_rate),
        "-ac",
        str(channels),
        str(out_target),
    ]

    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    except subprocess.CalledProcessError as exc:
        err_msg = exc.stderr.decode("utf-8", errors="replace")
        raise HMIError(f"Lỗi chuyển đổi âm thanh bằng ffmpeg:\n{err_msg[-400:]}")

    data = out_target.read_bytes()
    if output_wav_path is None:
        out_target.unlink(missing_ok=True)
    return data


def generate_tone_wav(duration_s: float = 1.0, freq: float = 440.0, sample_rate: int = 16000) -> bytes:
    """Generate a clean PCM 16-bit sine wave in memory without external tools."""
    num_samples = int(duration_s * sample_rate)
    samples = bytearray()
    for i in range(num_samples):
        val = int(32767.0 * 0.5 * math.sin(2.0 * math.pi * freq * i / sample_rate))
        samples += struct.pack("<h", val)

    byte_rate = sample_rate * 2
    block_align = 2
    bits_per_sample = 16
    data_len = len(samples)
    riff_len = 36 + data_len

    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        riff_len,
        b"WAVE",
        b"fmt ",
        16,
        1,  # PCM
        1,  # Mono
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
        b"data",
        data_len,
    )
    return header + samples
