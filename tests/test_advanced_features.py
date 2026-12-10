"""Unit tests for the 4 advanced features in hmitool:
1. Add Page from text
2. Delete Page from text
3. Built-in Component Prototypes (scratch component creation)
4. Audio (.wav) conversion, metadata parsing and HMI synchronization
5. Serial firmware upload protocol (mocked)
"""
from __future__ import annotations

import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from hmitool.audio import generate_tone_wav, parse_wav_metadata
from hmitool.container import HMIFile
from hmitool.errors import HMIError
from hmitool.page import Page
from hmitool.project import build, compile_project, dump, load_pages
from hmitool.prototypes import available_builtin_types, get_builtin_prototype
from hmitool.uploader import CHUNK_SIZE, list_com_ports, print_cli_progress, upload_tft

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SAMPLE = FIXTURES / "sample_nx8048p070.HMI"


class AdvancedFeaturesTest(unittest.TestCase):
    def setUp(self):
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp_dir.name)
        self.hmi_copy = self.tmp / "test.HMI"
        shutil.copy(SAMPLE, self.hmi_copy)

    def tearDown(self):
        self._tmp_dir.cleanup()

    def test_builtin_prototypes_available(self):
        types = available_builtin_types()
        self.assertIn(98, types)   # Button
        self.assertIn(116, types)  # Text
        self.assertIn(122, types)  # Gauge
        self.assertIn(1, types)    # Slider
        self.assertIn(0, types)    # Waveform
        self.assertIn(51, types)   # Timer
        self.assertIn(58, types)   # QR Code

        btn = get_builtin_prototype(98)
        self.assertIsNotNone(btn)
        self.assertEqual(btn.type, 98)

        gauge = get_builtin_prototype(122)
        self.assertIsNotNone(gauge)
        self.assertEqual(gauge.type, 122)

    def test_create_component_from_scratch_without_templates(self):
        # SAMPLE has only 1 text component t0
        src = self.tmp / "src_scratch"
        dump(self.hmi_copy, src)

        page_file = src / "pages" / "page0.txt"
        content = page_file.read_text(encoding="utf-8")
        # Add Button, Gauge, and Slider without any template HMI
        content += "\nbutton btnStart {\n    x = 50\n    y = 50\n    w = 120\n    h = 45\n    txt = \"START\"\n}\n"
        content += "\ngauge zSpeed {\n    x = 200\n    y = 50\n    w = 100\n    h = 100\n    val = 75\n}\n"
        content += "\nslider hVol {\n    x = 50\n    y = 120\n    w = 200\n    h = 30\n    val = 50\n}\n"
        page_file.write_text(content, encoding="utf-8")

        res = compile_project(src)
        self.assertTrue(res.modified)
        page0 = res.pages[0][1]
        comp_names = [c.name for c in page0.components]
        self.assertIn("btnStart", comp_names)
        self.assertIn("zSpeed", comp_names)
        self.assertIn("hVol", comp_names)

        btn = next(c for c in page0.components if c.name == "btnStart")
        self.assertEqual(btn.type, 98)
        self.assertEqual(btn.attr("txt").value, b"START")

        gauge = next(c for c in page0.components if c.name == "zSpeed")
        self.assertEqual(gauge.type, 122)
        self.assertEqual(gauge.get_int("val"), 75)

    def test_add_page_directly_from_text(self):
        src = self.tmp / "src_add_page"
        dump(self.hmi_copy, src)

        # Create a new page file pages/page1.txt
        p1_file = src / "pages" / "page1.txt"
        p1_content = """# Page 1
page page1 {
    sta = 1
    bco = 63488
}

button bNext {
    x = 100
    y = 100
    w = 150
    h = 50
    txt = "HELLO PAGE 1"
}
"""
        p1_file.write_text(p1_content, encoding="utf-8")

        res = build(src)
        self.assertTrue(res.modified)

        # Verify built HMI has 1.pa
        hmi_updated = HMIFile.open(self.hmi_copy)
        self.assertEqual(hmi_updated.page_entries(), ["0.pa", "1.pa"])
        self.assertFalse(hmi_updated.verify())

        pages = load_pages(hmi_updated)
        self.assertEqual(pages["1.pa"].name, "page1")
        self.assertEqual(len(pages["1.pa"].components), 2)
        self.assertEqual(pages["1.pa"].components[1].name, "bNext")
        self.assertEqual(pages["1.pa"].components[1].attr("txt").value, b"HELLO PAGE 1")

    def test_delete_page_directly_from_text(self):
        src = self.tmp / "src_del_page"
        dump(self.hmi_copy, src)

        # Add page1
        p1_file = src / "pages" / "page1.txt"
        p1_file.write_text("page page1 {\n    sta = 1\n}\n", encoding="utf-8")
        build(src)

        hmi_2pages = HMIFile.open(self.hmi_copy)
        self.assertEqual(hmi_2pages.page_entries(), ["0.pa", "1.pa"])

        # Now delete page1.txt and rebuild
        p1_file.unlink()
        res = build(src)
        self.assertTrue(res.modified)

        hmi_1page = HMIFile.open(self.hmi_copy)
        self.assertEqual(hmi_1page.page_entries(), ["0.pa"])
        self.assertFalse(hmi_1page.verify())

    def test_audio_metadata_and_sync(self):
        # Generate 1 sec tone WAV
        tone_wav = generate_tone_wav(duration_s=1.0, freq=440.0, sample_rate=16000)
        meta = parse_wav_metadata(tone_wav)
        self.assertEqual(meta["channels"], 1)
        self.assertEqual(meta["sample_rate"], 16000)
        self.assertEqual(meta["duration_ms"], 1000)

        src = self.tmp / "src_audio"
        dump(self.hmi_copy, src)

        # Put audio into src/audio/0_beep.wav
        audio_dir = src / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        (audio_dir / "0_beep.wav").write_bytes(tone_wav)

        build(src)

        hmi_with_audio = HMIFile.open(self.hmi_copy)
        self.assertEqual(hmi_with_audio.audio_entries(), ["0.w"])
        self.assertEqual(hmi_with_audio.blob("0.w"), tone_wav)
        self.assertFalse(hmi_with_audio.verify())

        # Test dump of audio
        src_dump2 = self.tmp / "src_dump2"
        dump(self.hmi_copy, src_dump2)
        self.assertTrue((src_dump2 / "audio" / "0.wav").exists())
        self.assertEqual((src_dump2 / "audio" / "0.wav").read_bytes(), tone_wav)

    def test_upload_protocol_mock(self):
        # Test serial firmware upload protocol with mocked serial
        fake_tft = self.tmp / "test.tft"
        # 10 KB dummy firmware
        dummy_data = b"\xAA" * (CHUNK_SIZE * 2 + 500)
        fake_tft.write_bytes(dummy_data)

        progress_calls = []

        def mock_progress(sent, total, speed):
            progress_calls.append((sent, total))

        class MockSerial:
            def __init__(self, port, baudrate, timeout):
                self.port = port
                self.baudrate = baudrate
                self.timeout = timeout
                self.in_waiting = 0
                self.written = bytearray()
                self._resp_queue = [
                    b"comok 1,101,NX8048P070_011,1.68.1,1,0\r\n",  # connect
                    b"\x05",  # whmi-wri ACK
                    b"\x05",  # chunk 1 ACK
                    b"\x05",  # chunk 2 ACK
                    b"\x05",  # chunk 3 ACK
                ]

            def write(self, data):
                self.written += data

            def read(self, size=1):
                if self._resp_queue:
                    return self._resp_queue.pop(0)
                return b"\x05"

            def reset_input_buffer(self):
                pass

            def reset_output_buffer(self):
                pass

            def close(self):
                pass

        with patch("serial.Serial", side_effect=MockSerial):
            res = upload_tft("COM3", fake_tft, upload_baud=921600, init_baud=115200, progress_cb=mock_progress)
            self.assertEqual(res["filesize"], len(dummy_data))
            self.assertEqual(res["port"], "COM3")
            self.assertEqual(res["baud"], 921600)
            self.assertGreater(len(progress_calls), 0)
            self.assertEqual(progress_calls[-1][0], len(dummy_data))

    def test_compiler_helpers(self):
        import os
        import time
        from hmitool.compiler import (
            _find_editor_in_registry,
            _find_new_tft,
            find_nextion_editor,
            find_nextion_editor_optional,
        )
        editor = find_nextion_editor()
        self.assertTrue(editor.is_file())

        # Explicit path & directory resolution (portable installs)
        fake_dir = self.tmp / "portable_nextion"
        fake_dir.mkdir()
        fake_exe = fake_dir / "Nextion Editor.exe"
        fake_exe.write_bytes(b"MZ")
        self.assertEqual(find_nextion_editor(fake_exe), fake_exe.resolve())
        self.assertEqual(find_nextion_editor(fake_dir), fake_exe.resolve())
        with patch.dict(os.environ, {"NEXTION_EDITOR": str(fake_dir)}):
            self.assertEqual(find_nextion_editor_optional(), fake_exe.resolve())

        # Registry discovery (on Windows with Nextion Editor installed)
        reg_hit = _find_editor_in_registry()
        if reg_hit is not None:
            self.assertTrue(reg_hit.is_file())

        # Fallback to bundled ffmpegmaker.exe inside Nextion Editor folder
        from hmitool import video as video_mod
        fake_vb = fake_dir / "VideoBox"
        fake_vb.mkdir()
        fake_ff = fake_vb / "ffmpegmaker.exe"
        fake_ff.write_bytes(b"MZ")
        with patch("shutil.which", return_value=None), \
             patch.dict(os.environ, {"NEXTION_EDITOR": str(fake_dir), "FFMPEG_PATH": "", "LOCALAPPDATA": "", "USERPROFILE": "", "ProgramFiles": ""}):
            found_ff = video_mod.find_ffmpeg()
            self.assertEqual(Path(found_ff).resolve(), fake_ff.resolve())

        fake_tft = self.tmp / "test.tft"
        fake_tft.write_bytes(b"\x00" * 2000)
        found = _find_new_tft([self.tmp], time.time() - 10, "test")
        self.assertEqual(found, fake_tft)

    def test_cli_doctor_and_plugin_manifest(self):
        import io
        import json
        from contextlib import redirect_stdout
        from hmitool.cli import main as cli_main

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["doctor", "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertTrue(data["dependencies"]["Pillow"])
        self.assertIn("hmitool_version", data)
        self.assertIn("nextion_editor", data)

        # Verify plugin bundle manifest and skill exist in repo root
        repo_root = Path(__file__).resolve().parent.parent
        manifest = json.loads((repo_root / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "hmitool")
        self.assertTrue((repo_root / "skills" / "nextion-hmitool" / "SKILL.md").is_file())
        self.assertTrue((repo_root / "rules" / "AGENTS.md").is_file())
        self.assertTrue((repo_root / ".claude-plugin" / "plugin.json").is_file())


if __name__ == "__main__":
    unittest.main()
