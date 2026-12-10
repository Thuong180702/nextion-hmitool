"""Unit tests for Font generator, Image packer, Video converter, and HMI resource integration."""
from __future__ import annotations

import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hmitool.container import HMIFile
from hmitool.font import generate_zi, parse_zi_metadata
from hmitool.gmov import convert_to_gmov, extract_gmov_frames, parse_gmov_metadata
from hmitool.image import (
    build_i_entry,
    build_is_entry,
    convert_to_ex_jpg,
    convert_to_xi,
    decode_i_to_png,
    decode_xi_to_png,
    extract_png_from_is,
    parse_xi_metadata,
)
from hmitool.project import build, dump
from hmitool.video import convert_to_nextion_video, find_ffmpeg, parse_video_metadata

try:
    from PIL import Image
except ImportError:
    Image = None

FIXTURES = ROOT / "tests" / "fixtures"
SAMPLE = FIXTURES / "sample_nx8048p070.HMI"


class FontTest(unittest.TestCase):
    def test_generate_and_parse_aa(self):
        blob = generate_zi("arial.ttf", 24, font_name="TestSans24", anti_alias=True)
        meta = parse_zi_metadata(blob)
        self.assertEqual(meta["version"], 4)
        self.assertEqual(meta["height"], 24)
        self.assertEqual(meta["glyph_count"], 95)
        self.assertEqual(meta["font_name"], "TestSans24")
        self.assertGreater(meta["total_bytes"], 1000)

    def test_generate_and_parse_mono(self):
        blob = generate_zi("arial.ttf", 16, font_name="Mono16", anti_alias=False)
        meta = parse_zi_metadata(blob)
        self.assertEqual(meta["version"], 4)
        self.assertEqual(meta["height"], 16)
        self.assertEqual(meta["glyph_count"], 95)
        self.assertEqual(meta["font_name"], "Mono16")


class ImageTest(unittest.TestCase):
    def setUp(self):
        if Image is None:
            self.skipTest("Pillow not installed")
        # Create a small test PNG in memory
        im = Image.new("RGBA", (32, 24), color=(255, 128, 64, 255))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        self.png_bytes = buf.getvalue()

    def test_build_is_and_extract(self):
        is_blob = build_is_entry(self.png_bytes)
        self.assertGreaterEqual(len(is_blob), 27)
        self.assertEqual(is_blob[:4], b"\x0a\x64\x01\x01")
        png_out, w, h = extract_png_from_is(is_blob)
        self.assertEqual((w, h), (32, 24))
        self.assertEqual(png_out, self.png_bytes)

    def test_build_i_and_decode(self):
        i_blob = build_i_entry(self.png_bytes)
        self.assertEqual(len(i_blob), 24 + 32 * 24 * 2)
        png_out, w, h = decode_i_to_png(i_blob)
        self.assertEqual((w, h), (32, 24))
        self.assertGreater(len(png_out), 0)


class VideoTest(unittest.TestCase):
    def test_find_ffmpeg(self):
        ffmpeg = find_ffmpeg()
        self.assertIsNotNone(ffmpeg)

    def test_convert_video_and_parse(self):
        # Use existing FACE 1.mp4 in workspace
        sample_mp4 = Path(r"e:\nextion\oht_hmi\src\videos\800x480\FACE 1.mp4")
        if not sample_mp4.exists():
            self.skipTest("sample MP4 not found")

        blob = convert_to_nextion_video(sample_mp4, width=400, height=240, fps=10)
        meta = parse_video_metadata(blob)
        self.assertEqual(meta["magic"], "VIDE")
        self.assertEqual(meta["width"], 400)
        self.assertEqual(meta["height"], 240)
        self.assertGreater(meta["nframes"], 0)
        self.assertGreater(meta["duration_ms"], 0)


class ContainerResourceTest(unittest.TestCase):
    def test_add_and_verify_resources(self):
        hmi = HMIFile.open(SAMPLE)
        font_blob = generate_zi("arial.ttf", 20, font_name="Arial20")
        im = Image.new("RGBA", (16, 16), color=(0, 255, 0, 255))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        png_data = buf.getvalue()

        # Add resources
        hmi.set_entry("1.zi", font_blob)
        hmi.set_entry("0.is", build_is_entry(png_data))
        hmi.set_entry("0.i", build_i_entry(png_data))

        # Check entries
        self.assertIn("1.zi", hmi.font_entries())
        self.assertIn("0.i", hmi.picture_entries())
        self.assertIn("0.is", hmi.picture_src_entries())

        # Check integrity
        problems = hmi.verify()
        self.assertEqual(problems, [])

        # Remove entry
        hmi.remove_entry("0.is")
        self.assertNotIn("0.is", hmi.picture_src_entries())
        self.assertEqual(hmi.verify(), [])


class ProjectResourceSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sync_auto_generation(self):
        dump(SAMPLE, self.tmp)
        proj_file = self.tmp / "project.json"
        import json
        cfg = json.loads(proj_file.read_text(encoding="utf-8"))
        cfg["fonts"].append({
            "id": 1,
            "font": "arial.ttf",
            "height": 24,
            "file": "fonts/1_Arial24.zi"
        })
        proj_file.write_text(json.dumps(cfg), encoding="utf-8")

        res = build(self.tmp, dry_run=True)
        self.assertTrue(any("font 1" in c for c in res.changes))
        self.assertTrue(res.hmi.has("1.zi"))
        self.assertEqual(res.hmi.verify(), [])

    def test_sync_gmov_folder_gif(self):
        if Image is None:
            self.skipTest("Pillow not installed")
        dump(SAMPLE, self.tmp)
        gmov_dir = self.tmp / "gmov"
        gmov_dir.mkdir(exist_ok=True)
        frames = [
            Image.new("RGB", (32, 24), color=(255, 0, 0)),
            Image.new("RGB", (32, 24), color=(0, 255, 0)),
            Image.new("RGB", (32, 24), color=(0, 0, 255)),
        ]
        gif_path = gmov_dir / "0_spin.gif"
        frames[0].save(gif_path, save_all=True, append_images=frames[1:], duration=[80, 120, 100], loop=0)

        res = build(self.tmp, dry_run=True)
        self.assertTrue(res.hmi.has("0.v"))
        meta = parse_gmov_metadata(res.hmi.blob("0.v"))
        self.assertEqual(meta["magic"], "GMOV")
        self.assertEqual(meta["nframes"], 3)
        self.assertEqual((meta["width"], meta["height"]), (32, 24))
        self.assertEqual(res.hmi.verify(), [])


class PictureBoxXiTest(unittest.TestCase):
    def setUp(self):
        if Image is None:
            self.skipTest("Pillow not installed")
        self.tmp = Path(tempfile.mkdtemp())
        im = Image.new("RGBA", (40, 20), color=(200, 100, 50, 255))
        self.png_path = self.tmp / "sample.png"
        im.save(self.png_path, format="PNG")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_convert_to_xi_and_decode(self):
        out_xi = self.tmp / "sample.xi"
        blob = convert_to_xi(self.png_path, out_xi)
        self.assertTrue(out_xi.is_file())
        self.assertTrue(blob.startswith(b"hmipicxi"))
        meta = parse_xi_metadata(blob)
        self.assertEqual(meta["picture_id"], 0xFFFF)
        self.assertEqual(meta["data_offset"], 32)
        self.assertEqual((meta["width"], meta["height"]), (40, 20))
        self.assertEqual(meta["data_size"], 40 * 20 * 2)
        self.assertEqual(meta["total_size"], 32 + 40 * 20 * 2)

        png_out, w, h = decode_xi_to_png(blob)
        self.assertEqual((w, h), (40, 20))
        self.assertTrue(png_out.startswith(b"\x89PNG"))

    def test_convert_to_xi_rotate_and_resize(self):
        blob = convert_to_xi(self.png_path, width=30, height=10, direction=90)
        meta = parse_xi_metadata(blob)
        # 30x10 rotated 90 degrees becomes 10x30
        self.assertEqual((meta["width"], meta["height"]), (10, 30))

    def test_convert_to_ex_jpg_baseline(self):
        out_jpg = self.tmp / "sample.jpg"
        blob = convert_to_ex_jpg(self.png_path, out_jpg, width=24, height=12, quality=85)
        self.assertTrue(out_jpg.is_file())
        self.assertTrue(blob.startswith(b"\xff\xd8"))
        # Must be Baseline DCT (SOF0 = 0xFFC0), not Progressive (SOF2 = 0xFFC2)
        self.assertIn(b"\xff\xc0", blob)
        self.assertNotIn(b"\xff\xc2", blob)


class GmovMakerTest(unittest.TestCase):
    def setUp(self):
        if Image is None:
            self.skipTest("Pillow not installed")
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_convert_gif_to_gmov_and_extract(self):
        frames = [
            Image.new("RGB", (48, 32), color=(255, 0, 0)),
            Image.new("RGB", (48, 32), color=(0, 255, 0)),
            Image.new("RGB", (48, 32), color=(0, 0, 255)),
        ]
        gif_path = self.tmp / "anim.gif"
        frames[0].save(gif_path, save_all=True, append_images=frames[1:], duration=[100, 150, 50], loop=0)

        out_gmov = self.tmp / "anim.gmov"
        blob = convert_to_gmov(gif_path, out_gmov)
        self.assertTrue(out_gmov.is_file())
        meta = parse_gmov_metadata(blob)
        self.assertEqual(meta["magic"], "GMOV")
        self.assertEqual(meta["nframes"], 3)
        self.assertEqual((meta["width"], meta["height"]), (48, 32))
        self.assertEqual(meta["duration_ms"], 300)

        extracted = extract_gmov_frames(out_gmov, self.tmp / "frames_out")
        self.assertEqual(len(extracted), 3)
        for p in extracted:
            self.assertTrue(p.read_bytes().startswith(b"\xff\xd8"))

    def test_convert_image_dir_to_gmov(self):
        img_dir = self.tmp / "seq"
        img_dir.mkdir()
        for idx, color in [(1, (255, 0, 0)), (2, (0, 255, 0)), (10, (0, 0, 255))]:
            Image.new("RGBA", (64, 48), color=(*color, 255)).save(img_dir / f"frame_{idx}.png")

        blob = convert_to_gmov(img_dir, width=32, height=24, delay_ms=120)
        meta = parse_gmov_metadata(blob)
        self.assertEqual(meta["nframes"], 3)
        self.assertEqual((meta["width"], meta["height"]), (32, 24))
        self.assertEqual(meta["duration_ms"], 360)


if __name__ == "__main__":
    unittest.main()
