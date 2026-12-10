"""Tests for hmitool. Run from the hmitool folder:  python -m unittest -v"""
from __future__ import annotations

import os
import random
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hmitool.container import HMIFile  # noqa: E402
from hmitool.crc import crc32_bytewise, crc32_bytewise_reference  # noqa: E402
from hmitool.errors import HMIError  # noqa: E402
from hmitool.page import Page  # noqa: E402
from hmitool.project import build, check, compile_project, dump, load_pages, set_attributes  # noqa: E402
from hmitool.preview import render_html  # noqa: E402
from hmitool.schema import TextCodec  # noqa: E402
from hmitool.textfmt import parse_value  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
SAMPLE = FIXTURES / "sample_nx8048p070.HMI"   # page0: Page + Text t0 (txt "a")
ALL_FIXTURES = sorted(FIXTURES.glob("*.HMI"))


class CrcTest(unittest.TestCase):
    def test_fast_matches_reference(self):
        rnd = random.Random(1)
        for n in (0, 1, 3, 57, 1000):
            data = bytes(rnd.randrange(256) for _ in range(n))
            self.assertEqual(crc32_bytewise(0xFFFFFFFF, data), crc32_bytewise_reference(0xFFFFFFFF, data))

    def test_fixtures_verify(self):
        for path in ALL_FIXTURES:
            with self.subTest(path=path.name):
                self.assertEqual(HMIFile.open(path).verify(), [])


class RoundTripTest(unittest.TestCase):
    def test_pages_serialize_identically(self):
        for path in ALL_FIXTURES:
            hmi = HMIFile.open(path)
            for entry in hmi.page_entries():
                with self.subTest(file=path.name, page=entry):
                    blob = hmi.blob(entry)
                    self.assertEqual(Page.parse(blob, entry).to_bytes(), blob)

    def test_check_passes(self):
        for path in ALL_FIXTURES:
            with self.subTest(path=path.name):
                self.assertEqual(check(path), [])


class ProjectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.hmi = self.tmp / "hmi.HMI"
        shutil.copy(SAMPLE, self.hmi)
        self.src = self.tmp / "src"
        dump(self.hmi, self.src)
        self.page_file = self.src / "pages" / "page0.txt"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def edit(self, func):
        text = self.page_file.read_text(encoding="utf-8")
        self.page_file.write_text(func(text), encoding="utf-8")

    def page(self, path=None) -> Page:
        hmi = HMIFile.open(path or self.hmi)
        self.assertEqual(hmi.verify(), [])
        return load_pages(hmi)["0.pa"]

    @staticmethod
    def comp(page, name):
        return next(c for c in page.components if c.name == name)

    def test_no_change_keeps_file(self):
        before = self.hmi.read_bytes()
        result = build(self.src)
        self.assertFalse(result.modified)
        self.assertEqual(self.hmi.read_bytes(), before)

    def test_edit_attributes(self):
        self.edit(lambda t: re.sub(r'(txt\s*=\s*)"a"', r'\1"Xin chao OHT"', t))
        self.edit(lambda t: re.sub(r"(\n    x\s*=\s*)238", r"\g<1>100", t))
        self.edit(lambda t: re.sub(r"(\n    pco\s*=\s*)\d+", r"\1rgb(255,0,0)", t, count=1))
        result = build(self.src)
        self.assertTrue(result.modified)
        self.assertIsNotNone(result.backup)
        t0 = self.comp(self.page(), "t0")
        self.assertEqual(t0.attr("txt").value, b"Xin chao OHT")
        self.assertEqual(t0.get_int("x"), 100)
        self.assertEqual(t0.get_int("endx"), 100 + t0.get_int("w") - 1)
        self.assertEqual(t0.get_int("pco"), 0xF800)
        self.assertGreaterEqual(t0.get_int("txt_maxl"), len("Xin chao OHT"))
        # a second build with no edits is a no-op and the hash was refreshed
        self.assertFalse(build(self.src).modified)

    def test_add_component_by_reference_and_by_copy(self):
        self.edit(lambda t: t + '\ncomponent tNew : t0 {\n    x = 5\n    y = 400\n    txt = "moi"\n}\n')
        text = self.page_file.read_text(encoding="utf-8")
        block = text[text.index("component t0 {"):]
        block = block[:block.index("\n}\n") + 3].replace("component t0 {", "component tCopy {")
        self.page_file.write_text(text + "\n" + block, encoding="utf-8")
        build(self.src)
        page = self.page()
        self.assertEqual([c.name for c in page.components], ["page0", "t0", "tNew", "tCopy"])
        new = self.comp(page, "tNew")
        self.assertEqual(new.get_int("id"), 2)
        self.assertEqual((new.get_int("x"), new.get_int("y")), (5, 400))
        self.assertEqual(new.get_int("endy"), 400 + new.get_int("h") - 1)
        self.assertEqual(self.comp(page, "tCopy").get_int("id"), 3)

    def test_new_component_without_template_needs_type(self):
        self.edit(lambda t: t + "\ncomponent zz {\n    x = 1\n}\n")
        with self.assertRaisesRegex(HMIError, "type"):
            build(self.src)

    def test_delete_component(self):
        self.edit(lambda t: re.sub(r"\ncomponent t0 \{.*?\n\}\n", "\n", t, flags=re.S))
        build(self.src)
        self.assertEqual([c.name for c in self.page().components], ["page0"])

    def test_event_code(self):
        code = '        t0.txt="RUNNING"\n        if(sys0==1)\n        {\n          page 0\n        }\n    }'
        self.edit(lambda t: t.replace("    event codesload {}", "    event codesload {\n" + code, 1))
        build(self.src)
        page = self.page()
        load = next(g for g in page.components[0].events if g.name == "codesload")
        self.assertEqual(load.records, [b't0.txt="RUNNING"', b"if(sys0==1)", b"{", b"  page 0", b"}"])
        # the dump of the result shows the same code again
        src2 = self.tmp / "src2"
        dump(self.hmi, src2)
        self.assertIn('        t0.txt="RUNNING"', (src2 / "pages" / "page0.txt").read_text(encoding="utf-8"))

    def test_warns_about_missing_component_in_code(self):
        code = '        t9.txt="x" // t8.txt\n        t0.txt="a.b"\n        page0.t0.txt="c"\n    }'
        self.edit(lambda t: t.replace("    event codesload {}", "    event codesload {\n" + code, 1))
        refs = [w for w in compile_project(self.src).warnings if "Invalid Variables" in w]
        self.assertEqual(len(refs), 1)
        self.assertIn("'t9.txt'", refs[0])

    def test_program_s(self):
        prog = self.src / "Program.s"
        with open(prog, "a", encoding="utf-8", newline="") as f:
            f.write("int counter=0\r\n")
        build(self.src)
        self.assertTrue(HMIFile.open(self.hmi).blob("Program.s").endswith(b"int counter=0\r\n"))

    def test_output_to_other_file_leaves_base(self):
        before = self.hmi.read_bytes()
        self.edit(lambda t: t.replace('"a"', '"b"', 1))
        out = self.tmp / "out.HMI"
        build(self.src, out_path=out)
        self.assertEqual(self.hmi.read_bytes(), before)
        self.assertEqual(self.comp(self.page(out), "t0").attr("txt").value, b"b")

    def test_stale_base_is_refused(self):
        set_attributes(self.hmi, ["page0.t0.x=1"], backup=False)
        with self.assertRaisesRegex(HMIError, "đã thay đổi"):
            build(self.src)
        build(self.src, force=True)

    def test_errors_point_to_lines(self):
        cases = [
            (lambda t: t.replace("    x   ", "    xx  ", 1), "không có thuộc tính 'xx'"),
            (lambda t: t.replace("component t0 {", "component page0 {"), "trùng"),
            (lambda t: t.replace("    event codesload {}", "    event codesload {\n  bad indent\n    }"), "thụt lề"),
            (lambda t: t.replace('"a"', '"Đ"'), "encoding"),
            (lambda t: re.sub(r"(\n    x\s*=\s*)238", r"\g<1>70000", t), "vượt giới hạn"),
        ]
        original = self.page_file.read_text(encoding="utf-8")
        for func, message in cases:
            with self.subTest(message=message):
                edited = func(original)
                self.assertNotEqual(edited, original, "test pattern did not match")
                self.page_file.write_text(edited, encoding="utf-8")
                with self.assertRaisesRegex(HMIError, message):
                    compile_project(self.src)
        self.page_file.write_text(original, encoding="utf-8")

    def test_set_command(self):
        changes, backup = set_attributes(self.hmi, ["page0.t0.txt=Hello world", "page0.t0.y=10", "page0.bco=0"])
        self.assertEqual(len([c for c in changes if not c.startswith("CẢNH BÁO")]), 3)
        self.assertTrue(any("txt_maxl" in c for c in changes))  # "Hello world" > txt_maxl 10
        self.assertTrue(backup and backup.exists())
        page = self.page()
        t0 = self.comp(page, "t0")
        self.assertEqual(t0.attr("txt").value, b"Hello world")
        self.assertEqual(t0.get_int("endy"), 10 + t0.get_int("h") - 1)
        self.assertEqual(page.components[0].get_int("bco"), 0)

    def test_preview(self):
        hmi = HMIFile.open(self.hmi)
        html = render_html(list(load_pages(hmi).values()), TextCodec(hmi.encoding_id), hmi.font_heights(), "t")
        self.assertIn("<svg", html)
        self.assertIn("t0", html)


ALL_TYPES = FIXTURES / "all_types_nx8048p070.HMI"  # page0 holds one component of every Toolbox type


@unittest.skipUnless(ALL_TYPES.exists(), "cần fixture all_types_nx8048p070.HMI")
class AllTypesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.hmi = self.tmp / "hmi.HMI"
        shutil.copy(ALL_TYPES, self.hmi)
        self.src = self.tmp / "src"
        dump(self.hmi, self.src)
        self.page_file = self.src / "pages" / "page0.txt"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def base_page(self) -> Page:
        return load_pages(HMIFile.open(self.hmi))["0.pa"]

    def test_every_value_is_readable(self):
        text = self.page_file.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"(?m)^\s+\w+\s*= hex:")
        self.assertIn('"40V\\r\\n60V\\r\\n80V', text)      # Combo Box items
        self.assertRegex(text, r'dir\s+= "sd0/"')           # File Browser folder
        self.assertRegex(text, r'dir\s+= "head0\^head1')     # Data Record headers

    def test_clone_every_type(self):
        originals = self.base_page().components[1:]
        names = {c.name: c.name[:12] + "c" for c in originals}
        with open(self.page_file, "a", encoding="utf-8") as f:
            for orig, clone in names.items():
                f.write(f"\ncomponent {clone} : {orig} {{\n}}\n")
        build(self.src)
        self.assertFalse(build(self.src).modified)   # ": template" must not re-clone existing components
        page = self.base_page()
        self.assertEqual(len(page.components), 1 + 2 * len(originals))
        by_name = {c.name: c for c in page.components}
        for orig in originals:
            with self.subTest(type=orig.type, name=orig.name):
                clone = by_name[names[orig.name]]
                self.assertEqual([a.name for a in clone.attrs], [a.name for a in orig.attrs])
                for a in orig.attrs:
                    if a.name not in ("id", "objname"):
                        self.assertEqual(clone.attr(a.name).value, a.value, a.name)
                self.assertEqual([g.name for g in clone.events], [g.name for g in orig.events])
                self.assertTrue(all(not g.records for g in clone.events))

    def test_templates_from_other_file(self):
        tmp = self.tmp / "other"
        shutil.copy(SAMPLE, self.tmp / "plain.HMI")
        dump(self.tmp / "plain.HMI", tmp, templates=[str(self.hmi)])
        page_file = tmp / "pages" / "page0.txt"
        with open(page_file, "a", encoding="utf-8") as f:
            f.write('\ncomponent tmr : tm0 {\n    tim = 1000\n}\n\ncomponent v1 : va0 {\n    sta = 1\n    txt = "abc"\n}\n')
        with self.assertRaisesRegex(HMIError, "không tìm thấy component mẫu"):
            dump(self.tmp / "plain.HMI", self.tmp / "none")
            p = self.tmp / "none" / "pages" / "page0.txt"
            p.write_text(p.read_text(encoding="utf-8") + "\ncomponent tmr {\n    type = 999\n}\n", encoding="utf-8")
            compile_project(self.tmp / "none")
        build(tmp)
        page = load_pages(HMIFile.open(self.tmp / "plain.HMI"))["0.pa"]
        self.assertEqual([c.name for c in page.components], ["page0", "t0", "tmr", "v1"])
        self.assertEqual(page.components[2].get_int("tim"), 1000)
        self.assertEqual(page.components[3].attr("txt").value, b"abc")
        dump(self.tmp / "plain.HMI", tmp, force=True)      # re-dump keeps the template list
        self.assertTrue(compile_project(tmp).pages)

    def test_string_limit_grows(self):
        items = "\\r\\n".join(f"item{i:03d}" for i in range(40))   # 318 bytes > path_m 256
        text = self.page_file.read_text(encoding="utf-8")
        text, n = re.subn(r'path(\s+)= "40V[^\n]*', lambda m: f'path{m.group(1)}= "{items}"', text)
        self.assertEqual(n, 1)
        self.page_file.write_text(text, encoding="utf-8")
        result = build(self.src)
        self.assertTrue(any("path_m" in w for w in result.warnings))
        cb0 = next(c for c in self.base_page().components if c.name == "cb0")
        self.assertEqual(cb0.get_int("path_m"), len(cb0.attr("path").value))


class LayoutTest(unittest.TestCase):
    """Written files must keep the editor's chunk-list layout (see container.py)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.hmi = self.tmp / "hmi.HMI"
        shutil.copy(SAMPLE, self.hmi)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def assert_editor_layout(self, hmi):
        self.assertTrue(hmi.layout_ok())
        self.assertFalse(any(e.deleted for e in hmi.entries))
        self.assertEqual(hmi.verify(), [])

    def test_build_keeps_editor_layout(self):
        src = self.tmp / "src"
        dump(self.hmi, src)
        page = src / "pages" / "page0.txt"
        page.write_text(page.read_text(encoding="utf-8").replace('"a"', '"layout"'), encoding="utf-8")
        (src / "Program.s").write_text("page 0\r\n", encoding="utf-8")
        build(src)
        hmi = HMIFile.open(self.hmi)
        self.assert_editor_layout(hmi)
        base = HMIFile.open(SAMPLE)
        for name in ("main.HMI", "0.zi"):
            self.assertEqual(hmi.blob(name), base.blob(name))

    def test_repair_old_layout(self):
        import struct
        from hmitool.container import BACKUP_DIR_OFFSET, ENTRY
        from hmitool.crc import directory_checksum
        from hmitool.project import repair
        # Reproduce what hmitool 1.0 did: re-point the entry at a copy appended at EOF.
        hmi = HMIFile.open(self.hmi)
        e = hmi._live["0.pa"]
        data = bytearray(hmi.data)
        blob = hmi.blob("0.pa")
        start = len(data)
        data += blob
        ENTRY.pack_into(data, 4 + e.index * ENTRY.size, e.raw_name, start, len(blob), e.flags)
        struct.pack_into("<I", data, hmi._dir_len, directory_checksum(bytes(data[:hmi._dir_len])))
        data[BACKUP_DIR_OFFSET:BACKUP_DIR_OFFSET + hmi._dir_len + 4] = data[:hmi._dir_len + 4]
        self.hmi.write_bytes(data)
        self.assertTrue(any("repair" in p for p in HMIFile.open(self.hmi).verify()))
        repair(self.hmi, backup=False)
        fixed = HMIFile.open(self.hmi)
        self.assert_editor_layout(fixed)
        self.assertEqual(fixed.blob("0.pa"), blob)


class ValueParserTest(unittest.TestCase):
    def test_values(self):
        self.assertEqual(parse_value("12  # c"), 12)
        self.assertEqual(parse_value("0xFF"), 255)
        self.assertEqual(parse_value("-5"), -5)
        self.assertEqual(parse_value('"a # b\\r\\n"  # c'), "a # b\r\n")
        self.assertEqual(parse_value("rgb(255, 255, 255)"), 65535)
        self.assertEqual(parse_value("hex:0a0B"), b"\x0a\x0b")
        with self.assertRaises(HMIError):
            parse_value("abc")


if __name__ == "__main__":
    unittest.main()
