---
name: nextion-hmitool
description: Complete headless CLI workflow for Nextion Editor .HMI projects using hmitool. Use whenever the user asks to inspect, dump, edit, build, preview, compile (.tft), or upload (.tft via UART/COM) Nextion HMI projects, or convert Nextion assets headlessly (Font Generator .zi, PictureBox .xi/Baseline .jpg, GmovMaker .gmov, VideoBox .video, Audio .wav).
---

# Nextion HMI Tool (`hmitool`)

`hmitool` lets you read, edit, build, convert assets, compile, and flash Nextion `.HMI` projects completely from the CLI — without opening Nextion Editor's GUI helper tools.

## 1. How to Invoke `hmitool`

Try `hmitool` on `PATH` first. If `hmitool` is not installed globally on `PATH`, run the bundled launcher inside this plugin/repo root (two directories above this `SKILL.md` file):

- **Windows (PowerShell / cmd)**:
  ```powershell
  # If installed on PATH:
  hmitool doctor
  # Otherwise, run directly from the plugin/repo root:
  & "<plugin_root>\hmitool.bat" doctor
  ```
- **macOS / Linux**:
  ```bash
  hmitool doctor
  # Or directly from the plugin/repo root:
  "<plugin_root>/hmitool.sh" doctor
  ```

If `hmitool doctor` reports missing Python dependencies (`Pillow`, `pyserial`, `uiautomation`), run the one-command bootstrapper once:
- Windows: `powershell -ExecutionPolicy Bypass -File "<plugin_root>\scripts\install.ps1"`
- macOS/Linux: `bash "<plugin_root>/scripts/install.sh"`

## 2. Core Commands

| Command | Purpose |
| :--- | :--- |
| `hmitool doctor [--json]` | Check Python, dependencies, auto-detected `Nextion Editor.exe`, `ffmpeg`, and COM ports |
| `hmitool info FILE.HMI` | Inspect display model, Editor version, encoding, pages, components, fonts, pictures, video/gmov, audio |
| `hmitool check FILE.HMI` | Verify checksums and round-trip integrity before editing |
| `hmitool dump FILE.HMI OUT_DIR [--force] [--encoding utf-8]` | Export `.HMI` to editable `pages/*.txt`, `Program.s`, `fonts/`, `images/`, `videos/`, `audio/` |
| `hmitool build DIR [-o OUT.HMI] [--dry-run] [--force] [--no-backup]` | Sync edited text pages and resource folders (`fonts/`, `images/`, `videos/`, `gmov/`, `audio/`) back into `.HMI` |
| `hmitool set FILE.HMI page0.t0.txt="OK" page0.t0.bco=0` | Quick attribute edits without a full dump |
| `hmitool preview DIR_OR_HMI [-o preview.html]` | Render an HTML visual preview of all pages |
| `hmitool repair FILE.HMI [-o FIXED.HMI]` | Recompute checksums/directory table if corrupted |

## 3. Headless Asset Generators (Replaces Nextion Editor Tools Menu)

Never launch Nextion Editor's GUI tools — use these pure-CLI commands instead:

- **Font Generator (`.zi`)**:
  ```powershell
  hmitool font-gen arial -s 16,24,32 -o src/fonts
  hmitool font-gen path/to/font.ttf -s 28 --encoding utf-8 --name MyFont -o src/fonts
  ```
- **PictureBox (`.xi` or Baseline DCT `.jpg` for `ExPicture`)**:
  ```powershell
  # Single image -> .xi (or pass a directory to batch-convert all images)
  hmitool pic-conv photo.png -o photo.xi --width 320 --height 240 --direction 90
  # Baseline DCT JPEG for ExPicture
  hmitool pic-conv photo.png -o photo.jpg --format jpg --quality 85
  ```
- **GmovMaker (`.gmov` animation for `Gmov` component)**:
  ```powershell
  # From animated GIF, folder of image frames, list of images, or video file
  hmitool gmov-conv spinner.gif -o src/gmov/0.gmov
  hmitool gmov-conv ./frames_dir -o src/gmov/0.gmov --fps 12 --width 200 --height 200
  ```
- **VideoBox (`.video` for `Video` component)**:
  ```powershell
  hmitool video-conv intro.mp4 -o src/videos/0.video --width 800 --height 480 --fps 15
  ```
- **Audio (Nextion PCM 16-bit `.wav`)**:
  ```powershell
  hmitool audio-conv beep.mp3 -o src/audio/0.wav --rate 16000 --channels 1
  ```

## 4. Compile & Upload (`.tft`)

- **Compile `.HMI` or dumped project directory to `.tft`** (Windows; auto-discovers `Nextion Editor.exe` via Registry, `NEXTION_EDITOR`, or common folders):
  ```powershell
  hmitool compile src_dir -o output.tft
  # If Nextion Editor is a portable install in a custom folder:
  hmitool compile src_dir --editor "D:\Tools\Nextion Editor"
  # Compile and upload immediately:
  hmitool compile src_dir --upload COM7 --baud 921600
  ```
- **Upload `.tft` via UART/COM**:
  ```powershell
  hmitool upload list
  hmitool upload COM7 output.tft --baud 921600
  ```

## 5. Page `.txt` Syntax & Project Layout

Dumped project layout:
```text
src/
  project.json      # base HMI path, checksum, page list, optional fonts/images/videos/gmov/audio maps
  Program.s         # global Nextion script
  pages/page0.txt   # one file per page
  fonts/            # .zi files (or .ttf/.otf auto-converted)
  images/           # .png/.jpg/.bmp auto-synced into picture IDs
  videos/           # .video / .gmov / .mp4 auto-synced into <id>.v
  gmov/             # .gmov / .gif / frame folders auto-synced into <id>.v
  audio/            # .wav / .mp3 auto-synced into <id>.w
```

Key syntax rules in `pages/*.txt`:
- Colors: RGB565 integer (`65535`) or `rgb(r,g,b)`.
- Strings: JSON-escaped in double quotes (`"line1\r\nline2"`).
- Event code blocks: lines inside `event codesdown { ... }` must be indented by **8 spaces**, closed by `    }`.
- New component: clone an existing one with `component t5 : t0 { ... }` (or `: page1.b0`). New components do not inherit event code.
- Never manually set `id`, `endx`, or `endy` (auto-computed on `build`).
- Always run `hmitool build <dir> --dry-run` first when making large edits to preview changes and catch invalid variable warnings.
