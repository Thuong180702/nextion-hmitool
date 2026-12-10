"""Module for automating Nextion Editor compilation of .HMI to .tft firmware."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .errors import HMIError

EDITOR_NAMES = ("Nextion Editor.exe", "NextionEditor.exe")


def kill_existing_editor() -> None:
    """Kill any running Nextion Editor instances to free file locks."""
    try:
        subprocess.run(
            ["taskkill", "/F", "/IM", "Nextion Editor.exe"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def _resolve_editor_candidate(candidate: str | Path | None) -> Path | None:
    """Resolve a path or directory to an existing Nextion Editor executable."""
    if not candidate:
        return None
    raw = str(candidate).strip().strip('"').strip("'")
    if not raw:
        return None
    # Strip command-line arguments like `"C:\...\Nextion Editor.exe" "%1"`
    if ".exe" in raw.lower():
        idx = raw.lower().find(".exe") + 4
        raw = raw[:idx].strip().strip('"')
    p = Path(raw)
    if p.is_file():
        return p.resolve()
    if p.is_dir():
        for name in EDITOR_NAMES:
            exe = p / name
            if exe.is_file():
                return exe.resolve()
    return None


def _find_editor_in_registry() -> Path | None:
    """Search Windows Registry (.HMI file association, App Paths, Uninstall) for Nextion Editor."""
    if sys.platform != "win32":
        return None
    try:
        import winreg
    except ImportError:
        return None

    def _read_default(root, subkey: str) -> str | None:
        try:
            with winreg.OpenKey(root, subkey) as k:
                val, _ = winreg.QueryValueEx(k, "")
                return str(val) if val else None
        except OSError:
            return None

    # 1. File association for .HMI / .hmi
    for root, prefix in (
        (winreg.HKEY_CURRENT_USER, r"Software\Classes"),
        (winreg.HKEY_CLASSES_ROOT, ""),
    ):
        for ext in (".HMI", ".hmi"):
            key_path = f"{prefix}\\{ext}" if prefix else ext
            prog_id = _read_default(root, key_path)
            if prog_id:
                cmd_key = f"{prefix}\\{prog_id}\\shell\\open\\command" if prefix else f"{prog_id}\\shell\\open\\command"
                found = _resolve_editor_candidate(_read_default(root, cmd_key))
                if found:
                    return found

    # 2. App Paths
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for name in EDITOR_NAMES:
            found = _resolve_editor_candidate(
                _read_default(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{name}")
            )
            if found:
                return found

    # 3. Uninstall entries (handles custom install locations like D:\Tools\Nextion Editor)
    uninstall_roots = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for root, base in uninstall_roots:
        try:
            with winreg.OpenKey(root, base) as parent:
                subcount = winreg.QueryInfoKey(parent)[0]
                for i in range(subcount):
                    try:
                        subname = winreg.EnumKey(parent, i)
                        with winreg.OpenKey(parent, subname) as item:
                            try:
                                disp, _ = winreg.QueryValueEx(item, "DisplayName")
                            except OSError:
                                continue
                            if "nextion" not in str(disp).lower():
                                continue
                            for val_name in ("InstallLocation", "DisplayIcon", "UninstallString"):
                                try:
                                    val, _ = winreg.QueryValueEx(item, val_name)
                                except OSError:
                                    continue
                                cand = _resolve_editor_candidate(val)
                                if cand:
                                    return cand
                                # Also check parent directory of UninstallString / DisplayIcon
                                s = str(val).strip().strip('"').split(",")[0]
                                if s:
                                    cand = _resolve_editor_candidate(Path(s).parent)
                                    if cand:
                                        return cand
                    except OSError:
                        continue
        except OSError:
            continue
    return None


def _default_editor_candidates() -> list[Path]:
    """Generate common installation paths across standard Windows folders and drives."""
    dirs: list[Path] = []
    for env_key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        val = os.environ.get(env_key)
        if val:
            dirs.append(Path(val) / "Nextion Editor")
    # Standard fallbacks & common secondary drives
    for drive in ("C:", "D:", "E:", "F:"):
        dirs.append(Path(f"{drive}\\Program Files (x86)\\Nextion Editor"))
        dirs.append(Path(f"{drive}\\Program Files\\Nextion Editor"))
        dirs.append(Path(f"{drive}\\Nextion Editor"))
    seen: set[str] = set()
    out: list[Path] = []
    for d in dirs:
        for name in EDITOR_NAMES:
            p = d / name
            k = str(p).lower()
            if k not in seen:
                seen.add(k)
                out.append(p)
    return out


def find_nextion_editor_optional(editor_path: str | Path | None = None) -> Path | None:
    """Locate Nextion Editor executable, returning None if not found."""
    # 1. Explicit argument or NEXTION_EDITOR environment variable
    for hint in (editor_path, os.environ.get("NEXTION_EDITOR")):
        found = _resolve_editor_candidate(hint)
        if found:
            return found

    # 2. Common installation directories
    for p in _default_editor_candidates():
        if p.is_file():
            return p.resolve()

    # 3. PATH
    for name in EDITOR_NAMES:
        which = shutil.which(name)
        if which:
            return Path(which).resolve()

    # 4. Windows Registry (.HMI association, App Paths, Uninstall)
    return _find_editor_in_registry()


def find_nextion_editor(editor_path: str | Path | None = None) -> Path:
    """Find Nextion Editor executable on the local system."""
    found = find_nextion_editor_optional(editor_path)
    if found:
        return found
    raise HMIError(
        "Không tìm thấy Nextion Editor trên máy tính. "
        "Hãy cài đặt Nextion Editor, đặt biến môi trường NEXTION_EDITOR, "
        "hoặc truyền đường dẫn qua --editor."
    )


def _update_editor_data_xml(out_dir: Path) -> None:
    """Update Nextion Editor's data.xml to set default TFT output folder."""
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return
    xml_path = Path(appdata) / "Nextion Editor" / "data.xml"
    if not xml_path.is_file():
        return
    try:
        content = xml_path.read_text(encoding="utf-8")
        out_str = str(out_dir)
        if "<TftOutPutFolder_user>" in content:
            content = re.sub(
                r"<TftOutPutFolder_user>.*?</TftOutPutFolder_user>",
                f"<TftOutPutFolder_user>{out_str}</TftOutPutFolder_user>",
                content,
            )
        else:
            content = content.replace("</HMI>", f"  <TftOutPutFolder_user>{out_str}</TftOutPutFolder_user>\n</HMI>")
        xml_path.write_text(content, encoding="utf-8")
    except Exception:
        pass


def _find_new_tft(search_dirs: list[Path], start_time: float, hmi_stem: str) -> Path | None:
    """Check search directories for a newly generated .tft file."""
    for d in search_dirs:
        if not d.is_dir():
            continue
        exact = d / f"{hmi_stem}.tft"
        if exact.is_file() and exact.stat().st_mtime >= start_time - 1.0:
            return exact
        for f in d.glob("**/*.tft"):
            if f.is_file() and f.stat().st_mtime >= start_time - 1.0 and f.stat().st_size > 1000:
                return f
    return None


def compile_hmi_to_tft(
    hmi_path: str | Path,
    out_tft_path: str | Path | None = None,
    timeout: int = 60,
    progress_cb=None,
    editor_path: str | Path | None = None,
) -> Path:
    """Compile an .HMI file into a .tft file using Nextion Editor automation."""
    hmi = Path(hmi_path).resolve()
    if not hmi.is_file():
        raise HMIError(f"Không tìm thấy file HMI: {hmi}")

    editor_exe = find_nextion_editor(editor_path)
    out_tft = Path(out_tft_path).resolve() if out_tft_path else hmi.with_suffix(".tft")
    out_dir = out_tft.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    _update_editor_data_xml(out_dir)

    appdata = os.environ.get("APPDATA")
    appdata_work = (Path(appdata) / "Nextion Editor" / "work") if appdata else None
    search_dirs = [out_dir, hmi.parent]
    if appdata_work and appdata_work.is_dir():
        search_dirs.append(appdata_work)

    start_time = time.time()

    if progress_cb:
        progress_cb(f"Đang khởi động Nextion Editor để biên dịch {hmi.name}...")

    kill_existing_editor()
    proc = subprocess.Popen([str(editor_exe), str(hmi)])
    tft_file = None

    try:
        import uiautomation as uia

        # --- Bước 1: Chờ MAIN WINDOW (bỏ qua splash screen) ---
        # Splash window: name='', size=700x400 — xuất hiện sau ~1s
        # Main window: name='Nextion Editor', size lớn — xuất hiện sau ~4s
        if progress_cb:
            progress_cb("Đang chờ Nextion Editor load file HMI...")

        window = None
        deadline_find = time.time() + 30
        while time.time() < deadline_find:
            candidate = uia.WindowControl(searchDepth=2, ProcessId=proc.pid)
            if candidate.Exists(1) and candidate.Name:
                window = candidate
                break
            time.sleep(1)

        if window is None:
            raise HMIError(
                "Nextion Editor không mở được cửa sổ chính.\n"
                "Kiểm tra file HMI có hợp lệ không."
            )

        # --- Bước 2: Chờ File menu + InvokePattern sẵn sàng ---
        # Main window xuất hiện sau ~4s nhưng HMI cần thêm thời gian load.
        # InvokePattern chỉ available khi HMI đã load xong hoàn toàn.
        if progress_cb:
            progress_cb("Đang chờ Nextion Editor load xong file HMI...")

        file_invoke = None
        for attempt in range(20):
            fm = window.MenuItemControl(Name="File")
            if fm.Exists(1):
                pat = fm.GetInvokePattern()
                if pat is not None:
                    file_invoke = pat
                    file_menu = fm
                    break
            time.sleep(1)

        if file_invoke is None:
            raise HMIError(
                "Nextion Editor chưa load xong file HMI (File menu không sẵn sàng).\n"
                "Thử tăng thời gian chờ bằng --timeout."
            )

        if progress_cb:
            progress_cb("HMI đã load xong, đang mở menu File → TFT file output...")
        file_invoke.Invoke()
        time.sleep(0.8)

        # --- Bước 3: Chọn "TFT file output" bằng InvokePattern ---
        tft_item = None
        for _ in range(5):
            ti = file_menu.MenuItemControl(Name="TFT file output")
            if ti.Exists(1):
                tft_item = ti
                break
            time.sleep(0.5)

        if tft_item is None:
            raise HMIError("Không tìm thấy menu 'TFT file output'.")

        pat = tft_item.GetInvokePattern()
        if pat is None:
            raise HMIError("Menu 'TFT file output' không hỗ trợ InvokePattern.")
        pat.Invoke()
        time.sleep(1.5)

        # --- Bước 4: Tìm và bấm nút "Output" bằng InvokePattern ---
        if progress_cb:
            progress_cb("Đã mở 'TFT file output', đang tìm nút Output...")

        btn_found = False
        for _ in range(15):
            btn_output = uia.ButtonControl(searchDepth=5, AutomationId="buttonX2")
            if not btn_output.Exists(0.3):
                btn_output = uia.ButtonControl(searchDepth=5, Name="Output")
            if btn_output.Exists(0.3):
                pat = btn_output.GetInvokePattern()
                if pat:
                    if progress_cb:
                        progress_cb("Đang tạo firmware .tft...")
                    pat.Invoke()
                    btn_found = True
                    break
            time.sleep(0.5)

        if not btn_found:
            raise HMIError("Không tìm thấy nút 'Output' trong dialog TFT.")

        if progress_cb:
            progress_cb("Đang đợi Nextion Editor hoàn tất quá trình xuất file .tft...")

        deadline = time.time() + timeout
        while time.time() < deadline:
            tft_file = _find_new_tft(search_dirs, start_time, hmi.stem)
            if tft_file and tft_file.stat().st_size > 1000:
                size1 = tft_file.stat().st_size
                time.sleep(0.5)
                size2 = tft_file.stat().st_size
                if size1 == size2 and size2 > 1000:
                    break
            time.sleep(0.5)

    finally:
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        kill_existing_editor()

    if not tft_file or not tft_file.is_file():
        raise HMIError(
            f"Hết thời gian chờ ({timeout}s) hoặc không tìm thấy file .tft được tạo ra.\n"
            f"Bạn có thể mở {hmi.name} trong Nextion Editor và chọn File > TFT file output thủ công."
        )

    if tft_file.resolve() != out_tft.resolve():
        shutil.copy2(tft_file, out_tft)
        tft_file = out_tft

    return tft_file
