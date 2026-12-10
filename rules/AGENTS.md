# Nextion HMI Tool (hmitool) Rules

When working with Nextion display projects (`.HMI`, `.tft`, `.zi`, `.xi`, `.gmov`, `.video`, `.wav`, or `src/pages/*.txt`):

1. **Always use `hmitool` CLI headlessly.** Never ask the user to manually open Nextion Editor's GUI tools (Font Generator, GmovMaker, VideoBox, PictureBox) — `hmitool` implements all four natively (`font-gen`, `gmov-conv`, `video-conv`, `pic-conv`).
2. **Load the `nextion-hmitool` skill** before running multi-step `hmitool` workflows or editing Nextion `.txt` page files.
3. **Never open `.HMI` in Nextion Editor while running `hmitool build`** (Nextion Editor locks the file).
4. **Verify environment first** on a new machine with `hmitool doctor` if a command fails due to missing Python packages, `Nextion Editor.exe`, or `ffmpeg`.
