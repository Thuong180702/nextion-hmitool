"""Nextion serial firmware (.tft) upload implementation using whmi-wri protocol.

Supports baud rate negotiation (e.g. 9600/115200 -> 921600), automatic COM port detection,
chunk streaming (4096-byte blocks with 0x05 ACK), and live progress reporting.
"""
from __future__ import annotations

import math
import sys
import time
from pathlib import Path
from typing import Callable

from .errors import HMIError

CHUNK_SIZE = 4096
PROT_TERMINATOR = b"\xff\xff\xff"


def list_com_ports() -> list[tuple[str, str]]:
    """List available serial communication ports on the system."""
    try:
        import serial.tools.list_ports
        ports = list(serial.tools.list_ports.comports())
        return [(p.device, p.description or p.device) for p in ports]
    except ImportError:
        raise HMIError("Cần thư viện 'pyserial' để nạp qua cổng COM. Hãy chạy: pip install pyserial")


def upload_tft(
    port: str,
    tft_path: str | Path,
    upload_baud: int = 115200,
    init_baud: int = 115200,
    progress_cb: Callable[[int, int, float], None] | None = None,
) -> dict:
    """Upload a .tft file to a Nextion screen connected on a serial COM port."""
    try:
        import serial
    except ImportError:
        raise HMIError("Cần thư viện 'pyserial' để nạp qua cổng COM. Hãy chạy: pip install pyserial")

    tft_file = Path(tft_path).resolve()
    if not tft_file.is_file():
        raise HMIError(f"Không tìm thấy file firmware: {tft_file}")

    data = tft_file.read_bytes()
    filesize = len(data)
    if filesize == 0:
        raise HMIError(f"File {tft_file.name} rỗng (0 byte).")

    try:
        ser = serial.Serial(port, baudrate=init_baud, timeout=1.0)
    except Exception as exc:
        raise HMIError(f"Không thể mở cổng serial {port}: {exc}")

    try:
        # Step 1: Protocol recovery / handshake
        ser.reset_input_buffer()
        ser.reset_output_buffer()

        # Send abort/reset sequence in case display is in Protocol Reparse Mode
        ser.write(b"DRAKJHSUYDGBNCJHGJKSHBDN" + PROT_TERMINATOR)
        time.sleep(0.1)
        ser.write(b"connect" + PROT_TERMINATOR)
        time.sleep(0.1)
        _ = ser.read(ser.in_waiting or 1)  # drain response (comok ...)

        # Step 2: Send whmi-wri instruction
        cmd = f"whmi-wri {filesize},{upload_baud},res0".encode("ascii") + PROT_TERMINATOR
        ser.write(cmd)
        time.sleep(0.05)

        # Step 3: Wait for 0x05 ready signal from Nextion screen
        ack = ser.read(1)
        if not ack or ack[0] != 0x05:
            # Try fallback to 9600 baud if initial 115200 failed
            if init_baud != 9600:
                ser.baudrate = 9600
                ser.reset_input_buffer()
                ser.write(b"DRAKJHSUYDGBNCJHGJKSHBDN" + PROT_TERMINATOR)
                time.sleep(0.1)
                ser.write(b"connect" + PROT_TERMINATOR)
                time.sleep(0.1)
                _ = ser.read(ser.in_waiting or 1)
                ser.write(f"whmi-wri {filesize},{upload_baud},res0".encode("ascii") + PROT_TERMINATOR)
                time.sleep(0.05)
                ack = ser.read(1)

        if not ack or ack[0] != 0x05:
            raise HMIError(
                f"Màn hình trên {port} không phản hồi sẵn sàng (nhận được {ack.hex() if ack else 'hết thời gian chờ'}). "
                "Hãy kiểm tra lại dây TX/RX và nguồn cấp của màn hình."
            )

        # Step 4: Switch baud rate if requested
        if upload_baud != ser.baudrate:
            time.sleep(0.05)
            ser.baudrate = upload_baud
            time.sleep(0.05)

        # Step 5: Stream chunks
        t_start = time.time()
        sent = 0
        total_chunks = math.ceil(filesize / CHUNK_SIZE)

        for i in range(total_chunks):
            chunk = data[sent:sent + CHUNK_SIZE]
            ser.write(chunk)
            sent += len(chunk)

            # Wait for 0x05 ACK from Nextion
            c_ack = ser.read(1)
            if not c_ack or c_ack[0] != 0x05:
                raise HMIError(
                    f"Mất tín hiệu xác nhận ở khối #{i + 1}/{total_chunks} ({sent}/{filesize} byte)."
                )

            now = time.time()
            elapsed = max(0.001, now - t_start)
            speed_bps = sent / elapsed
            if progress_cb:
                progress_cb(sent, filesize, speed_bps)

        total_time = max(0.001, time.time() - t_start)
        return {
            "filesize": filesize,
            "total_time": total_time,
            "avg_speed": filesize / total_time,
            "port": port,
            "baud": upload_baud,
        }
    finally:
        ser.close()


def print_cli_progress(sent: int, total: int, speed: float) -> None:
    """Print an interactive ASCII progress bar to stdout."""
    pct = int(sent * 100 / total) if total > 0 else 0
    bar_width = 30
    filled = int(bar_width * sent / total) if total > 0 else 0
    bar = "█" * filled + "░" * (bar_width - filled)
    speed_kb = speed / 1024.0
    sent_kb = sent / 1024.0
    total_kb = total / 1024.0

    msg = f"\r  [{bar}] {pct:3d}% ({sent_kb:,.1f}/{total_kb:,.1f} KB, {speed_kb:,.1f} KB/s)"
    sys.stdout.write(msg)
    sys.stdout.flush()
    if sent >= total:
        sys.stdout.write("\n")
        sys.stdout.flush()
