# nextion-hmitool

**Let AI coding agents (Claude Code, Codex, Antigravity) — or your own IDE — design, edit, compile, and flash Nextion `.HMI` displays automatically.**

Stop clicking through Nextion Editor, Font Generator, PictureBox, GmovMaker, and VideoBox by hand. `nextion-hmitool` turns binary `.HMI` files into clean, Git-friendly text and handles every Nextion asset, `.tft` build, and UART flash headlessly.

- **Version-control friendly**: dumps every page into clean `.txt` files (`pages/page0.txt`, `Program.s`) you can edit in any IDE, diff in Git, and rebuild back into a byte-valid `.HMI`.
- **Replaces all 4 Nextion Editor GUI asset tools headlessly**: Font Generator (`.zi`), PictureBox (`.xi` / Baseline `.jpg`), GmovMaker (`.gmov`), and VideoBox (`.video`), plus Nextion PCM `.wav` audio.
- **Safe round-trip builds**: recalculates page CRCs and directory checksums, backs up the original `.HMI` before overwriting, and re-verifies every written file.
- **Ready for Antigravity, Claude Code, and Codex**: ships with native plugin manifests, skills, and rules out of the box.

---

## Installation

### Option 1: Install Directly as a Plugin

**Antigravity**
```bash
agy plugin install https://github.com/Thuong180702/nextion-hmitool.git
```

**Claude Code**
```bash
claude plugin marketplace add Thuong180702/nextion-hmitool
claude plugin install hmitool@nextion-hmitool
```
*(Or inside an interactive Claude session: `/plugin marketplace add Thuong180702/nextion-hmitool` then `/plugin install hmitool@nextion-hmitool`.)*

**OpenAI Codex**
```bash
codex plugin marketplace add https://github.com/Thuong180702/nextion-hmitool.git
# Or install the skill directly:
npx skills add https://github.com/Thuong180702/nextion-hmitool --skill nextion-hmitool
```

### Option 2: Install Python Package (pip / uv)

```bash
pip install git+https://github.com/Thuong180702/nextion-hmitool.git
# or
uv tool install git+https://github.com/Thuong180702/nextion-hmitool.git
```

### Option 3: Clone & One-Command Setup (Installs CLI + Auto-Detects Agents)

**Windows (PowerShell)**
```powershell
git clone https://github.com/Thuong180702/nextion-hmitool.git hmitool
cd hmitool
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
```

**macOS / Linux**
```bash
git clone https://github.com/Thuong180702/nextion-hmitool.git hmitool
cd hmitool
bash ./scripts/install.sh
```

The install script creates an isolated `.venv`, installs dependencies (`Pillow`, `pyserial`, `uiautomation` on Windows), adds `hmitool` to your `PATH`, installs the plugin/skill for every detected agent (`Antigravity`, `Claude Code`, `Codex`), and runs `hmitool doctor`.

Optional installer flags:
```powershell
# Force install for all 3 agents (Antigravity, Claude Code, Codex):
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -Targets all

# Install only for Claude Code and Codex:
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -Targets claude,codex

# CLI only (skip plugin/skill installation):
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -NoPlugin
```

### Verify Your Environment

```bash
hmitool doctor
```

Checks Python, installed packages, auto-detected `Nextion Editor.exe` (via Windows Registry, `NEXTION_EDITOR`, or common install folders), `ffmpeg` / bundled `ffmpegmaker.exe`, and available COM ports.

---

## Quick Workflow

> **Important**: Always close the `.HMI` project in Nextion Editor before running `hmitool build` (Nextion Editor locks open files).

```bash
hmitool check project.HMI              # 1. Verify checksums & round-trip compatibility
hmitool dump  project.HMI src          # 2. Export pages, Program.s, and assets
#                                        3. Edit src/pages/*.txt, src/Program.s, or assets
hmitool build src --dry-run            # 4. Preview changes without writing
hmitool build src                      # 5. Rebuild project.HMI (backup saved in src/.backups/)
hmitool compile src -o firmware.tft    # 6. Compile .tft via Nextion Editor (Windows)
hmitool upload COM7 firmware.tft --baud 921600   # 7. Flash directly over UART
```

If you later edit and save the `.HMI` inside Nextion Editor, `hmitool build` detects the checksum mismatch and refuses to overwrite stale text; re-dump with `hmitool dump project.HMI src --force` (or override with `hmitool build src --force`).

---

## Project Layout

```text
src/
  project.json      # Source HMI path, checksum, page list, optional resource mappings
  Program.s         # Global Nextion script
  pages/
    page0.txt       # One text file per page
    page1.txt
  fonts/            # .zi fonts (or .ttf/.otf auto-converted on build)
  images/           # .png/.jpg/.bmp auto-synced to picture IDs
  videos/           # .video / .gmov / .mp4 auto-synced to <id>.v
  gmov/             # .gmov / .gif / frame folders auto-synced to <id>.v
  audio/            # .wav / .mp3 auto-synced to <id>.w
  .backups/         # Automatic timestamped backups before every write
```

---

## Commands Reference

| Command | Description |
| :--- | :--- |
| `hmitool doctor [--json]` | Check Python, dependencies, `Nextion Editor.exe`, `ffmpeg`, and COM ports |
| `hmitool info FILE.HMI` | Show display model, Editor version, encoding, pages, components, fonts, images, videos/gmov, audio |
| `hmitool check FILE.HMI` | Verify checksums and test a byte-for-byte dump → build round trip |
| `hmitool dump FILE.HMI DIR [--force] [--encoding utf-8]` | Export `.HMI` into editable text pages, `Program.s`, and resource folders |
| `hmitool build DIR [-o OUT.HMI] [--dry-run] [--force] [--no-backup]` | Sync edited text pages, added/removed pages, and resource folders back into `.HMI` |
| `hmitool set FILE.HMI page0.t0.txt="Ready" page0.bco=0` | Modify attributes directly without a full dump |
| `hmitool preview DIR_OR_HMI [-o preview.html]` | Render a visual HTML preview of all pages |
| `hmitool font-gen FONT -s 16,24,32 [-o DIR]` | Generate Nextion `.zi` fonts from system fonts or `.ttf`/`.otf` files |
| `hmitool pic-conv INPUT [-o OUT.xi] [--direction 0\|90\|180\|270] [--format xi\|jpg]` | Headless **PictureBox**: convert images (or whole folders) to `.xi` or Baseline `.jpg` for `ExPicture` |
| `hmitool gmov-conv INPUT... -o OUT.gmov [--fps 10] [--delay MS]` | Headless **GmovMaker**: create `.gmov` animations from GIF, frame folders, image lists, or video |
| `hmitool video-conv IN.mp4 -o OUT.video [--width 800 --height 480 --fps 15]` | Headless **VideoBox**: convert MP4/AVI/MOV to Nextion `.video` |
| `hmitool audio-conv IN.mp3 -o OUT.wav [--rate 16000 --channels 1]` | Convert MP3/WAV/M4A/OGG to Nextion PCM 16-bit `.wav` |
| `hmitool compile TARGET [-o OUT.tft] [--editor PATH] [--upload PORT]` | Automatically build & compile a dumped project or `.HMI` to `.tft` (and optionally flash) |
| `hmitool upload PORT [FILE.tft] [--baud 921600]` | Flash `.tft` firmware directly to a Nextion display over UART (`hmitool upload list` lists COM ports) |
| `hmitool repair FILE.HMI [-o FIXED.HMI]` | Reorder data blocks and recompute checksums/directory table |

---

## Page `.txt` Syntax

```text
page page0 {                  # Page, id 0
    sta      = 1              # solid color
    bco      = 65535          # rgb(255,255,255)
    event codesload {         # Preinitialize Event
        t0.txt="RUNNING"
        if(sys0==1)
        {
          page 1
        }
    }
    event codesdown {}        # Touch Press Event
}

component t0 {                # Text, id 1
    x        = 238
    y        = 98
    w        = 318
    h        = 160
    font     = 0              # 0.zi, 16px
    pco      = rgb(0,200,80)
    xcen     = 1              # center
    txt      = "RUNNING"
    txt_maxl = 20
    event codesdown {}
}
```

Key conventions:
- **Colors**: RGB565 integer (`65535`) or `rgb(r,g,b)`.
- **Strings**: JSON-escaped in double quotes (`"Line 1\r\nLine 2"`).
- **Raw bytes**: `hex:0a0b0c`.
- **Event code**: lines inside `event NAME { ... }` must be indented by **8 spaces**, closed by `    }`.
- **Add a component**: copy a block or inherit from an existing template with `component t5 : t0 {` (or `: page1.b0`). New components do not inherit event code.
- **Auto-managed fields**: never manually set `id`, `endx`, or `endy`; `txt_maxl` (and similar limits) automatically grow when strings exceed the current limit.
- **Validation**: `hmitool build` warns about `name.attr` references in event code that point to missing components (preventing Nextion Editor `Invalid Variables` errors).

---

## Headless Asset Conversion Examples

### Fonts (`.zi`)
```bash
hmitool font-gen arial -s 16,24,32 -o src/fonts
hmitool font-gen ./Roboto-Bold.ttf -s 28 --encoding utf-8 --name Roboto28 -o src/fonts
```

### PictureBox (`.xi` & Baseline `.jpg` for `ExPicture`)
```bash
# Single image to .xi with resize & 90° rotation
hmitool pic-conv logo.png -o logo.xi --width 320 --height 240 --direction 90

# Batch-convert an entire folder to .xi
hmitool pic-conv ./raw_images -o ./sd_card_xi

# Baseline DCT JPEG for ExPicture
hmitool pic-conv banner.png -o banner.jpg --format jpg --quality 85
```

### GmovMaker (`.gmov`)
```bash
# From an animated GIF (preserves per-frame delays)
hmitool gmov-conv spinner.gif -o src/gmov/0.gmov

# From a folder of PNG/JPG frames (natural sorted)
hmitool gmov-conv ./frames_dir -o src/gmov/0.gmov --fps 12 --width 200 --height 200
```

### VideoBox (`.video`) & Audio (`.wav`)
```bash
hmitool video-conv intro.mp4 -o src/videos/0.video --width 800 --height 480 --fps 15
hmitool audio-conv chime.mp3 -o src/audio/0.wav --rate 16000 --channels 1
```

---

## Portability & Nextion Editor Discovery

For `hmitool compile` (Windows), `Nextion Editor.exe` is auto-discovered in this order:
1. `--editor <path-to-exe-or-folder>` CLI flag
2. `NEXTION_EDITOR` environment variable
3. Windows Registry (`.HMI` file association, `App Paths`, `Uninstall` entries)
4. Standard install folders across fixed drives (`Program Files (x86)`, `Program Files`, `LocalAppData`, `Nextion Editor`) and `PATH`

For `video-conv` and `audio-conv`, `ffmpeg` is auto-discovered from `FFMPEG_PATH`, `PATH`, WinGet/Scoop, or automatically reuses `VideoBox\ffmpegmaker.exe` bundled inside Nextion Editor.

---

## Compatibility & Testing

- Verified byte-for-byte round-trip across **all 30 Intelligent Series component types** (`Text` through `ExPicture`).
- Tested against Nextion Editor `1.61` and `1.68.1`. Always run `hmitool check` after upgrading Nextion Editor.
- Run the test suite:
  ```bash
  python -m unittest discover -s tests -v
  ```

---

## Credits & License

- Page CRC and directory checksum algorithms: reverse-engineered from `achmi.dll` by [eseverson/nextion-hmi](https://github.com/eseverson/nextion-hmi) (MIT).
- Page/component layout and model tables: [MMMZZZZ/Nextion2Text](https://github.com/MMMZZZZ/Nextion2Text) (MPL-2.0).
- Encoding tables: `sim/font.py` from `eseverson/nextion-hmi`.

Released under the [MIT License](LICENSE). Independent open-source tool; not affiliated with Nextion/ITEAD.
