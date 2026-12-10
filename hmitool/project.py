"""Dump an HMI into a text project folder, and build the folder back into an HMI.

Project folder::

    project.json      base HMI path + hash, page file mapping, encoding
    Program.s         global program script
    pages/<name>.txt  one text file per page (see textfmt)
    .backups/         copies of the base HMI taken before it is overwritten
"""
from __future__ import annotations

import copy
import datetime
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__
from .audio import convert_to_nextion_wav, parse_wav_metadata
from .container import HMIFile
from .errors import HMIError
from .font import generate_zi, parse_zi_metadata
from .gmov import convert_to_gmov, parse_gmov_metadata
from .image import build_i_entry, build_is_entry, decode_i_to_png, extract_png_from_is
from .page import Attr, Component, Group, Page
from .schema import MAX_LEN_ATTRS, PAGE_TYPE, TextCodec, attr_kind, encode_value, type_name
from .textfmt import TextComponent, parse_page, parse_value, render_page
from .video import convert_to_nextion_video, parse_video_metadata

PROJECT_FILE = "project.json"
PROGRAM_FILE = "Program.s"
MAX_COMPONENTS = 250
MAX_NAME = 14
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


# ---------------------------------------------------------------- helpers

def _rel(target: Path, start: Path) -> str:
    try:
        return Path(os.path.relpath(target, start)).as_posix()
    except ValueError:  # different drives on Windows
        return str(target)


def _backup(path: Path, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = folder / f"{path.stem}_{stamp}{path.suffix}"
    n = 1
    while dest.exists():
        dest = folder / f"{path.stem}_{stamp}_{n}{path.suffix}"
        n += 1
    shutil.copy2(path, dest)
    return dest


def _read_text(path: Path, keep_newlines: bool = False) -> str:
    with open(path, encoding="utf-8-sig", errors="surrogateescape", newline="" if keep_newlines else None) as f:
        return f.read()


def _write_text(path: Path, text: str, keep_newlines: bool = False) -> None:
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="" if keep_newlines else "\n") as f:
        f.write(text)


def _load_project(src: Path) -> dict:
    path = src / PROJECT_FILE
    if not path.exists():
        raise HMIError(f"Không thấy {path}. Thư mục này chưa được tạo bằng 'hmitool dump'?")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise HMIError(f"{path} bị hỏng: {exc}") from None


def _save_project(src: Path, project: dict) -> None:
    (src / PROJECT_FILE).write_text(json.dumps(project, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _check_name(name: str, loc: str) -> None:
    if not _NAME.fullmatch(name) or len(name) > MAX_NAME:
        raise HMIError(f"{loc}tên '{name}' không hợp lệ (chữ, số, _, bắt đầu bằng chữ, tối đa {MAX_NAME} ký tự)")


def load_pages(hmi: HMIFile) -> dict[str, Page]:
    return {entry: Page.parse(hmi.blob(entry), entry) for entry in hmi.page_entries()}


# ---------------------------------------------------------------- dump

def dump(hmi_path, out_dir, force: bool = False, encoding: str | None = None,
         templates: list[str] | None = None) -> list[str]:
    """Write the text project for ``hmi_path`` into ``out_dir``. Returns a summary."""
    hmi_path, out = Path(hmi_path).resolve(), Path(out_dir).resolve()
    hmi = HMIFile.open(hmi_path)
    problems = hmi.verify()
    if problems and not force:
        raise HMIError("File HMI không qua được kiểm tra:\n  - " + "\n  - ".join(problems) +
                       "\nThêm --force nếu vẫn muốn xuất.")
    if out.exists() and not out.is_dir():
        raise HMIError(f"{out} không phải là thư mục.")
    old_templates: list[str] = []
    if out.exists() and any(out.iterdir()):
        if not force:
            raise HMIError(f"Thư mục {out} đã có dữ liệu. Thêm --force để ghi đè (file page cũ sẽ bị thay).")
        if (out / PROJECT_FILE).exists():
            old = _load_project(out)
            old_templates = old.get("templates", [])
            for item in old.get("pages", []):
                (out / item["file"]).unlink(missing_ok=True)
    if templates:
        for t in templates:
            HMIFile.open(t)  # fail early on a missing/unreadable template file
        template_paths = [_rel(Path(t).resolve(), out) for t in templates]
    else:
        template_paths = old_templates

    codec = TextCodec(hmi.encoding_id, encoding)
    fonts = hmi.font_heights()
    (out / "pages").mkdir(parents=True, exist_ok=True)
    pages_meta, used, summary = [], set(), []
    for entry, page in load_pages(hmi).items():
        stem = re.sub(r"[^\w.-]", "_", page.components[0].name or entry) or entry
        fname = stem
        n = 2
        while fname.lower() in used:
            fname = f"{stem}_{n}"
            n += 1
        used.add(fname.lower())
        rel = f"pages/{fname}.txt"
        _write_text(out / rel, render_page(page, codec, fonts, entry, hmi_path.name))
        pages_meta.append({"entry": entry, "file": rel})
        summary.append(f"{rel}  ({len(page.components)} component)")
    if hmi.has(PROGRAM_FILE):
        _write_text(out / PROGRAM_FILE, codec.decode(hmi.blob(PROGRAM_FILE)), keep_newlines=True)
        summary.append(PROGRAM_FILE)

    # Dump fonts
    fonts_meta = []
    font_entries = hmi.font_entries()
    if font_entries:
        (out / "fonts").mkdir(parents=True, exist_ok=True)
        for f_ent in font_entries:
            fid = int(f_ent[:-3])
            blob = hmi.blob(f_ent)
            try:
                meta = parse_zi_metadata(blob)
                fname = f"{fid}_{meta['font_name'] or 'font'}.zi"
            except Exception:
                fname = f_ent
            rel_f = f"fonts/{fname}"
            (out / rel_f).write_bytes(blob)
            fonts_meta.append({"id": fid, "file": rel_f})
            summary.append(f"{rel_f} (font {fid})")

    # Dump images
    images_meta = []
    pic_srcs = hmi.picture_src_entries()
    pic_ents = hmi.picture_entries()
    all_pic_ids = sorted(set([int(e[:-3]) for e in pic_srcs] + [int(e[:-2]) for e in pic_ents]))
    if all_pic_ids:
        (out / "images").mkdir(parents=True, exist_ok=True)
        for pid in all_pic_ids:
            png_bytes = None
            is_name = f"{pid}.is"
            i_name = f"{pid}.i"
            if hmi.has(is_name):
                try:
                    png_bytes, _, _ = extract_png_from_is(hmi.blob(is_name))
                except Exception:
                    pass
            if not png_bytes and hmi.has(i_name):
                try:
                    png_bytes, _, _ = decode_i_to_png(hmi.blob(i_name))
                except Exception:
                    pass
            if png_bytes:
                rel_img = f"images/{pid}.png"
                (out / rel_img).write_bytes(png_bytes)
                images_meta.append({"id": pid, "file": rel_img})
                summary.append(f"{rel_img} (ảnh {pid})")

    # Dump videos & gmov animations
    videos_meta = []
    vid_entries = hmi.video_entries()
    if vid_entries:
        (out / "videos").mkdir(parents=True, exist_ok=True)
        for v_ent in vid_entries:
            vid = int(v_ent[:-2])
            blob = hmi.blob(v_ent)
            ext = ".gmov" if blob[:4] == b"GMOV" else ".video"
            rel_v = f"videos/{vid}{ext}"
            (out / rel_v).write_bytes(blob)
            videos_meta.append({"id": vid, "file": rel_v})
            label = "gmov" if ext == ".gmov" else "video"
            summary.append(f"{rel_v} ({label} {vid})")

    # Dump audio
    audio_meta = []
    aud_entries = hmi.audio_entries()
    if aud_entries:
        (out / "audio").mkdir(parents=True, exist_ok=True)
        for a_ent in aud_entries:
            aid = int(a_ent[:-2])
            blob = hmi.blob(a_ent)
            rel_a = f"audio/{aid}.wav"
            (out / rel_a).write_bytes(blob)
            audio_meta.append({"id": aid, "file": rel_a})
            summary.append(f"{rel_a} (audio {aid})")

    _save_project(out, {
        "tool": "hmitool",
        "version": __version__,
        "base_hmi": _rel(hmi_path, out),
        "base_sha256": hmi.sha256(),
        "model": hmi.model[0],
        "encoding": codec.label,
        "encoding_override": encoding,
        "templates": template_paths,
        "program_s": PROGRAM_FILE,
        "pages": pages_meta,
        "fonts": fonts_meta,
        "images": images_meta,
        "videos": videos_meta,
        "audio": audio_meta,
    })
    return summary


# ---------------------------------------------------------------- build

class _Templates:
    """Components of the base HMI, used as byte templates for new components."""

    def __init__(self, pages: dict[str, Page]):
        self.by_page: dict[str, dict[str, Component]] = {}
        self.by_type: dict[int, list[tuple[str, Component]]] = {}
        self.add(pages)

    def add(self, pages: dict[str, Page]) -> None:
        """Register more pages; components added earlier win on name clashes."""
        for page in pages.values():
            pname = page.components[0].name
            names = self.by_page.setdefault(pname, {})
            for c in page.components:
                names.setdefault(c.name, c)
            for c in page.components[1:]:
                self.by_type.setdefault(c.type, []).append((pname, c))

    def named(self, ref: str, page_name: str) -> Component | None:
        if "." in ref:
            pname, obj = ref.split(".", 1)
            return self.by_page.get(pname, {}).get(obj)
        comp = self.by_page.get(page_name, {}).get(ref)
        if comp is None:
            comp = next((comps[ref] for comps in self.by_page.values() if ref in comps), None)
        return comp

    def of_type(self, comp_type: int, page_name: str) -> Component | None:
        candidates = self.by_type.get(comp_type, [])
        same_page = [c for p, c in candidates if p == page_name]
        if same_page:
            return same_page[0]
        if candidates:
            return candidates[0][1]
        from .prototypes import get_builtin_prototype
        return get_builtin_prototype(comp_type)


def _pick_reference(idx, tc: TextComponent, base: Page, base_by_name, templates: _Templates, loc):
    """Return (reference component, index in base page if it is the same component)."""
    if idx == 0:
        return base.components[0], 0
    page_name = base.components[0].name
    ttype = tc.value("type")
    ref = None
    if tc.ref:
        ref = templates.named(tc.ref, page_name)
        if ref is None:
            raise HMIError(f"{loc}không tìm thấy component mẫu '{tc.ref}'")
        if ref.type == PAGE_TYPE:
            raise HMIError(f"{loc}'{tc.ref}' là page, không dùng làm mẫu cho component được")
    # A component that already exists keeps its own bytes; ": TEMPLATE" only shapes new ones.
    hit = base_by_name.get(tc.name)
    wanted = ref.type if ref is not None else ttype
    if hit and hit[0] != 0 and (wanted is None or wanted == hit[1].type):
        return hit[1], hit[0]
    if ref is not None:
        return ref, None
    if ttype is None:
        raise HMIError(f"{loc}component mới '{tc.name}' cần dòng 'type = ...' "
                       f"hoặc viết 'component {tc.name} : TÊN_MẪU {{' hoặc dùng từ khóa (vd 'button {tc.name} {{')")
    if not isinstance(ttype, int) or ttype == PAGE_TYPE:
        raise HMIError(f"{loc}type = {ttype!r} không hợp lệ cho component")
    ref = templates.of_type(ttype, page_name)
    if ref is None:
        raise HMIError(f"{loc}không tìm thấy component mẫu cho loại {type_name(ttype)}")
    return ref, None


def _encode_objname(name: str, ref_value: bytes) -> bytes:
    data = name.encode("ascii")
    if ref_value.endswith(b"\0") and len(data) <= len(ref_value):
        return data.ljust(len(ref_value), b"\0")  # keep the editor's padded form
    return data


def _build_component(tc: TextComponent, ref: Component, same: bool, idx: int,
                     codec: TextCodec, loc: str, warnings: list[str]) -> Component:
    ref_names = [a.name for a in ref.attrs]
    values = {}
    for name, value, lineno in tc.attrs:
        where = f"{loc.rsplit(':', 2)[0]}:{lineno}: "
        if name in ("id", "endx", "endy"):
            warnings.append(f"{where}'{name}' được tự tính — bỏ qua giá trị ghi tay")
            continue
        if name == "objname":
            raise HMIError(f"{where}đổi tên ở dòng 'component TÊN {{', không dùng objname")
        if name not in ref_names:
            raise HMIError(f"{where}'{tc.name}' ({type_name(ref.type)}) không có thuộc tính '{name}'")
        values[name] = (value, where)
    if "type" in values and values["type"][0] != ref.type:
        raise HMIError(f"{values['type'][1]}không đổi được type của component (mẫu là {type_name(ref.type)})")

    attrs = []
    for a in ref.attrs:
        if a.name == "objname":
            raw = _encode_objname(tc.name, a.value)
        elif a.name in values:
            value, where = values[a.name]
            raw = encode_value(a.name, value, a.value, codec, f"{where}{tc.name}.", ref.type)
        else:
            raw = a.value
        attrs.append(Attr(a.name, raw, a.raw_name))

    event_names = [g.name for g in ref.events]
    code = {}
    for name, lines, lineno in tc.events:
        if name not in event_names:
            raise HMIError(f"{loc.rsplit(':', 2)[0]}:{lineno}: '{tc.name}' không có event '{name}' "
                           f"(có: {', '.join(event_names) or 'không có'})")
        where = f"{loc.rsplit(':', 2)[0]}:{lineno}: "
        code[name] = [codec.encode(line, where) for line in lines]
    events = []
    for g in ref.events:
        if g.name in code:
            records = code[g.name]
        else:
            records = list(g.records) if same else []  # new components start without code
        events.append(Group(g.name, records))

    comp = Component(attrs, events, list(ref.tail))
    comp.update_derived(idx)
    _fit_max_lengths(comp, ref, loc, warnings)
    return comp


def _fit_max_lengths(comp: Component, ref: Component, loc: str, warnings: list[str]) -> None:
    """Grow txt_maxl-style limits that an edited string no longer fits in.

    Only values the user edited are touched, so untouched projects stay byte-identical.
    """
    for name, limits in MAX_LEN_ATTRS.items():
        value = comp.attr(name)
        limit = next((lim for lim in limits if comp.get_int(lim) is not None), None)
        if value is None or limit is None:
            continue
        maxl = comp.get_int(limit)
        old = ref.attr(name)
        edited = old is None or value.value != old.value or maxl != ref.get_int(limit)
        if len(value.value) > maxl and edited:
            comp.set_int(limit, len(value.value))
            warnings.append(f"{loc}{comp.name}.{name} dài {len(value.value)} byte > {limit}={maxl} → tự tăng "
                            f"{limit} lên {len(value.value)} (nên sửa luôn {limit} trong file text)")


def _assemble_page(base: Page, tcomps: list[TextComponent], templates: _Templates,
                   codec: TextCodec, where: str, warnings: list[str]) -> Page:
    if not tcomps:
        raise HMIError(f"{where}: file không có khối nào")
    if tcomps[0].kind != "page":
        raise HMIError(f"{where}:{tcomps[0].lineno}: khối đầu tiên phải là 'page TÊN {{'")
    if len(tcomps) > MAX_COMPONENTS:
        raise HMIError(f"{where}: tối đa {MAX_COMPONENTS} component mỗi page (đang có {len(tcomps)})")
    base_by_name = {c.name: (i, c) for i, c in enumerate(base.components)}
    seen: dict[str, TextComponent] = {}
    comps, extras = [], []
    for idx, tc in enumerate(tcomps):
        loc = f"{where}:{tc.lineno}: "
        if idx and tc.kind == "page":
            raise HMIError(f"{loc}chỉ được có một khối 'page', ở đầu file")
        _check_name(tc.name, loc)
        if tc.name in seen:
            raise HMIError(f"{loc}tên '{tc.name}' bị trùng (dòng {seen[tc.name].lineno})")
        clash = next((o for o in seen.values() if o.name.lower() == tc.name.lower()), None)
        if clash:
            warnings.append(f"{loc}tên '{tc.name}' chỉ khác '{clash.name}' ở chữ hoa/thường")
        seen[tc.name] = tc
        ref, same_idx = _pick_reference(idx, tc, base, base_by_name, templates, loc)
        comps.append(_build_component(tc, ref, same_idx is not None, idx, codec, loc, warnings))
        extras.append(base.pch_extra[same_idx] if same_idx is not None else 0)
        if same_idx is not None and same_idx != idx:
            warnings.append(f"{where}: id của '{tc.name}' đổi {same_idx} → {idx} "
                            "(kiểm tra code nào dùng id hoặc b[...])")
    header = bytearray(base.header)
    if tcomps[0].name != base.name:
        header[0x18:0x28] = tcomps[0].name.encode("ascii").ljust(16, b"\0")
    return Page(bytes(header), comps, extras)


def _describe_changes(entry: str, base: Page, new: Page) -> str:
    old = {c.name: c.to_bytes() for c in base.components}
    names = [c.name for c in new.components]
    parts = []
    added = [n for n in names if n not in old]
    removed = [n for n in old if n not in names]
    edited = [c.name for c in new.components if c.name in old and c.to_bytes() != old[c.name]]
    if edited:
        parts.append("sửa " + ", ".join(edited))
    if added:
        parts.append("thêm " + ", ".join(added))
    if removed:
        parts.append("xoá " + ", ".join(removed))
    return f"{new.components[0].name} ({entry}): " + ("; ".join(parts) or "sắp xếp lại")


_CODE_STRING = re.compile(r'"[^"]*"')
_CODE_REF = re.compile(r"(?<![\w.\]])([A-Za-z_]\w*)\.[A-Za-z_]\w*")


def _check_code_references(tcomps: list[TextComponent], page_names: set[str], where: str,
                           warnings: list[str]) -> None:
    """Warn about ``name.attr`` in event code when ``name`` is neither on the page nor a page.

    The Nextion Editor rejects such code at compile time ("Invalid Variables").
    """
    names = {tc.name for tc in tcomps} | page_names
    for tc in tcomps:
        for event, lines, lineno in tc.events:
            for offset, line in enumerate(lines, 1):
                code = _CODE_STRING.sub('""', line).split("//", 1)[0]
                for m in _CODE_REF.finditer(code):
                    if m.group(1) not in names:
                        warnings.append(
                            f"{where}:{lineno + offset}: code của '{tc.name}' ({event}) dùng '{m.group(0)}' nhưng "
                            f"page không có component '{m.group(1)}' — Nextion Editor sẽ báo Invalid Variables")


@dataclass
class CompileResult:
    hmi: HMIFile
    base_path: Path
    codec: TextCodec
    pages: list  # [(entry, Page)]
    changes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    output: Path | None = None
    backup: Path | None = None

    @property
    def modified(self) -> bool:
        return bool(self.changes)


def _create_empty_page(name: str, ref_page: Page | None, width: int = 800, height: int = 480) -> Page:
    """Create a new blank Page instance using a reference page or default values."""
    if ref_page is not None:
        header = bytearray(ref_page.header)
        header[0x18:0x28] = name.encode("ascii", errors="replace").ljust(16, b"\0")[:16]
        c0 = copy.deepcopy(ref_page.components[0])
        c0.attrs = [copy.deepcopy(a) for a in ref_page.components[0].attrs]
        for a in c0.attrs:
            if a.name == "objname":
                a.value = name.encode("ascii", errors="replace").ljust(len(a.value), b"\0")
            elif a.name == "id":
                a.value = b"\x00"
            elif a.name == "w":
                a.value = width.to_bytes(len(a.value), "little")
            elif a.name == "h":
                a.value = height.to_bytes(len(a.value), "little")
            elif a.name == "endx":
                a.value = (width - 1).to_bytes(len(a.value), "little")
            elif a.name == "endy":
                a.value = (height - 1).to_bytes(len(a.value), "little")
        c0.events = [Group(g.name, []) for g in ref_page.components[0].events]
        return Page(bytes(header), [c0], [0])

    header = bytearray(56)
    header[8:12] = (56).to_bytes(4, "little")
    header[0x18:0x28] = name.encode("ascii", errors="replace").ljust(16, b"\0")[:16]
    c0 = Component([
        Attr("type", b"y", b"type\0\0\0\0\0\0\0\0\0\0\0\0"),
        Attr("id", b"\x00", b"id\0\0\0\0\0\0\0\0\0\0\0\0\0\0"),
        Attr("objname", name.encode("ascii", errors="replace").ljust(16, b"\0"), b"objname\0\0\0\0\0\0\0\0\0"),
        Attr("vscope", b"\x00", b"vscope\0\0\0\0\0\0\0\0\0\0"),
        Attr("w", width.to_bytes(2, "little"), b"w\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0"),
        Attr("h", height.to_bytes(2, "little"), b"h\0\0\0\0\0\0\0\0\0\0\0\0\0\0\0"),
        Attr("endx", (width - 1).to_bytes(2, "little"), b"endx\0\0\0\0\0\0\0\0\0\0\0\0"),
        Attr("endy", (height - 1).to_bytes(2, "little"), b"endy\0\0\0\0\0\0\0\0\0\0\0\0"),
        Attr("sta", b"\x01", b"sta\0\0\0\0\0\0\0\0\0\0\0\0\0"),
        Attr("bco", b"\xff\xff", b"bco\0\0\0\0\0\0\0\0\0\0\0\0\0"),
    ], [
        Group("codesload", []), Group("codesloadend", []), Group("codesdown", []), Group("codesup", []), Group("codesunload", [])
    ], [b""])
    return Page(bytes(header), [c0], [0])


def compile_project(src_dir, base_path=None, force: bool = False) -> CompileResult:
    """Apply the text project to an in-memory copy of the base HMI."""
    src = Path(src_dir).resolve()
    project = _load_project(src)
    base = Path(base_path).resolve() if base_path else (src / project["base_hmi"]).resolve()
    hmi = HMIFile.open(base)
    if not force and project.get("base_sha256") and hmi.sha256() != project["base_sha256"]:
        raise HMIError(f"File {base.name} đã thay đổi sau lần dump/build trước (có thể do sửa trong Nextion Editor), "
                       "nên các file text có thể đã cũ.\n"
                       "  → Chạy lại 'hmitool dump ... --force' để lấy bản mới, "
                       "hoặc thêm --force để ghi đè bằng nội dung text hiện tại.")
    codec = TextCodec(hmi.encoding_id, project.get("encoding_override"))
    base_pages = load_pages(hmi)
    templates = _Templates(base_pages)
    result = CompileResult(hmi, base, codec, [])
    for rel in project.get("templates") or []:
        extra = HMIFile.open((src / rel).resolve())
        if extra.model[0] != hmi.model[0] or extra.editor_version != hmi.editor_version:
            result.warnings.append(f"file mẫu {rel} là {extra.model[0]} / Editor {extra.editor_version}, "
                                   f"khác project ({hmi.model[0]} / {hmi.editor_version}) — component clone có thể lỗi")
        templates.add(load_pages(extra))

    mapped = {item["entry"]: item["file"] for item in project.get("pages", [])}
    pages_dir = src / "pages"
    if pages_dir.is_dir():
        known_files = set(mapped.values())
        for txt_file in sorted(pages_dir.glob("*.txt")):
            rel_txt = f"pages/{txt_file.name}"
            if rel_txt not in known_files:
                m_id = re.search(r"^(\d+)", txt_file.stem) or re.search(r"page(\d+)", txt_file.stem, re.I)
                if m_id:
                    cand_entry = f"{m_id.group(1)}.pa"
                else:
                    existing_nums = [
                        int(re.search(r"(\d+)", e).group(1))
                        for e in list(base_pages.keys()) + list(mapped.keys())
                        if re.search(r"(\d+)", e)
                    ]
                    cand_num = max(existing_nums, default=-1) + 1
                    cand_entry = f"{cand_num}.pa"
                if cand_entry not in mapped:
                    mapped[cand_entry] = rel_txt

    page_names = {}
    parsed = []

    # 1. Process base pages (handle updates and deletions)
    for entry, base_page in base_pages.items():
        if entry not in mapped:
            hmi.remove_entry(entry)
            result.changes.append(f"Xoá page: {entry} ({base_page.name})")
            continue
        path = src / mapped[entry]
        if not path.exists():
            hmi.remove_entry(entry)
            result.changes.append(f"Xoá page: {entry} ({base_page.name})")
            continue
        tcomps = parse_page(_read_text(path), mapped[entry])
        parsed.append((mapped[entry], tcomps))
        page = _assemble_page(base_page, tcomps, templates, codec, mapped[entry], result.warnings)
        pname = page.components[0].name
        if pname in page_names:
            raise HMIError(f"Tên page '{pname}' bị trùng ({page_names[pname]} và {mapped[entry]})")
        page_names[pname] = mapped[entry]
        blob = page.to_bytes()
        if blob != hmi.blob(entry):
            result.changes.append(_describe_changes(entry, base_page, page))
            hmi.replace(entry, blob)
        result.pages.append((entry, page))

    # 2. Process new pages (entry not in base_pages)
    res_w, res_h = _model_resolution(hmi)
    ref_base = next(iter(base_pages.values()), None)
    for entry, rel_file in sorted(mapped.items(), key=lambda x: int(re.search(r"\d+", x[0]).group(0)) if re.search(r"\d+", x[0]) else 999):
        if entry in base_pages:
            continue
        path = src / rel_file
        if not path.exists():
            continue
        tcomps = parse_page(_read_text(path), rel_file)
        pname = tcomps[0].name
        new_base = _create_empty_page(pname, ref_base, width=res_w, height=res_h)
        page = _assemble_page(new_base, tcomps, templates, codec, rel_file, result.warnings)
        if pname in page_names:
            raise HMIError(f"Tên page '{pname}' bị trùng ({page_names[pname]} và {rel_file})")
        page_names[pname] = rel_file
        blob = page.to_bytes()
        hmi.set_entry(entry, blob)
        result.changes.append(f"Thêm page mới: {entry} ({pname})")
        result.pages.append((entry, page))
        parsed.append((rel_file, tcomps))

    all_page_names = {p.components[0].name for _, p in result.pages}
    for where, tcomps in parsed:
        _check_code_references(tcomps, all_page_names, where, result.warnings)

    program = src / project.get("program_s", PROGRAM_FILE)
    if program.exists() and hmi.has(PROGRAM_FILE):
        data = codec.encode(_read_text(program, keep_newlines=True), f"{PROGRAM_FILE}: ")
        if data != hmi.blob(PROGRAM_FILE):
            hmi.replace(PROGRAM_FILE, data)
            result.changes.append(f"{PROGRAM_FILE}: đã sửa")

    # Sync fonts, images, videos, and audio
    _sync_fonts(src, project, hmi, result)
    _sync_images(src, project, hmi, result)
    _sync_videos(src, project, hmi, result)
    _sync_audio(src, project, hmi, result)

    result.warnings.extend(codec.warnings)
    return result


def _model_resolution(hmi: HMIFile) -> tuple[int, int]:
    model_id, desc = hmi.model
    m = re.search(r"(\d{3,4})x(\d{3,4})", desc)
    if m:
        return int(m.group(1)), int(m.group(2))
    m2 = re.search(r"(\d{2})(\d{2})", model_id)
    if m2:
        return int(m2.group(1)) * 10, int(m2.group(2)) * 10
    return 800, 480


def _parse_resource_id(name: str) -> int | None:
    m = re.match(r"^(\d+)", name)
    if m:
        return int(m.group(1))
    m2 = re.search(r"(\d+)", name)
    if m2:
        return int(m2.group(1))
    return None


def _sync_fonts(src: Path, project: dict, hmi: HMIFile, result: CompileResult) -> None:
    fonts_cfg = project.get("fonts")
    items_to_sync = []
    used_ids = set()

    if fonts_cfg is not None:
        for item in fonts_cfg:
            fid = item.get("id")
            if fid is not None:
                used_ids.add(fid)
                items_to_sync.append(item)
    fonts_dir = src / "fonts"
    if fonts_dir.is_dir():
        for f in sorted(fonts_dir.iterdir()):
            if f.is_file() and f.suffix.lower() == ".zi":
                fid = _parse_resource_id(f.name)
                if fid is not None and fid not in used_ids:
                    used_ids.add(fid)
                    items_to_sync.append({"id": fid, "file": _rel(f, src)})

    for item in items_to_sync:
        fid = item["id"]
        entry_name = f"{fid}.zi"
        blob = None
        if "font" in item:
            height = item.get("height", 24)
            enc = item.get("encoding", "ascii")
            fname = item.get("font_name", f"Sans{height}")
            aa = item.get("anti_alias", True)
            try:
                blob = generate_zi(item["font"], height, encoding=enc, font_name=fname, anti_alias=aa)
            except Exception as exc:
                result.warnings.append(f"Không tạo được font {item['font']}: {exc}")
                continue
            if "file" in item:
                target = src / item["file"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(blob)
        elif "file" in item:
            fpath = src / item["file"]
            if not fpath.exists():
                result.warnings.append(f"Không thấy file font {item['file']}")
                continue
            blob = fpath.read_bytes()

        if blob is not None:
            if not hmi.has(entry_name) or hmi.blob(entry_name) != blob:
                hmi.set_entry(entry_name, blob)
                result.changes.append(f"font {fid} ({entry_name}): đã thêm/cập nhật")


def _sync_images(src: Path, project: dict, hmi: HMIFile, result: CompileResult) -> None:
    images_cfg = project.get("images")
    items_to_sync = []
    used_ids = set()

    if images_cfg is not None:
        for item in images_cfg:
            pid = item.get("id")
            if pid is not None:
                used_ids.add(pid)
                items_to_sync.append(item)
    images_dir = src / "images"
    if images_dir.is_dir():
        for f in sorted(images_dir.iterdir()):
            if f.is_file() and f.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp"):
                fid = _parse_resource_id(f.name)
                if fid is not None and fid not in used_ids:
                    used_ids.add(fid)
                    items_to_sync.append({"id": fid, "file": _rel(f, src)})

    for item in items_to_sync:
        pid = item["id"]
        rel = item.get("file")
        if not rel:
            continue
        img_path = src / rel
        if not img_path.exists():
            result.warnings.append(f"Không thấy file ảnh {rel}")
            continue
        is_name = f"{pid}.is"
        i_name = f"{pid}.i"
        img_bytes = img_path.read_bytes()
        if hmi.has(is_name) and hmi.has(i_name):
            existing_is = hmi.blob(is_name)
            if len(existing_is) > 27 and existing_is[27:] == img_bytes:
                continue

        try:
            is_blob = build_is_entry(img_path, width=item.get("width"), height=item.get("height"))
            i_blob = build_i_entry(img_path, width=item.get("width"), height=item.get("height"))
        except Exception as exc:
            result.warnings.append(f"Lỗi đóng gói ảnh {rel}: {exc}")
            continue
        changed = False
        if not hmi.has(is_name) or hmi.blob(is_name) != is_blob:
            hmi.set_entry(is_name, is_blob)
            changed = True
        if not hmi.has(i_name) or hmi.blob(i_name) != i_blob:
            hmi.set_entry(i_name, i_blob)
            changed = True
        if changed:
            result.changes.append(f"ảnh {pid} ({img_path.name}): đã thêm/cập nhật")


def _sync_videos(src: Path, project: dict, hmi: HMIFile, result: CompileResult) -> None:
    videos_cfg = project.get("videos")
    gmov_cfg = project.get("gmov")
    items_to_sync = []
    used_ids = set()

    if videos_cfg is not None:
        for item in videos_cfg:
            vid = item.get("id")
            if vid is not None:
                used_ids.add(vid)
                items_to_sync.append(item)
    if gmov_cfg is not None:
        for item in gmov_cfg:
            vid = item.get("id")
            if vid is not None and vid not in used_ids:
                used_ids.add(vid)
                tagged = dict(item)
                tagged.setdefault("type", "gmov")
                items_to_sync.append(tagged)

    videos_dir = src / "videos"
    if videos_dir.is_dir():
        for f in sorted(videos_dir.iterdir()):
            if f.is_file() and f.suffix.lower() in (".mp4", ".avi", ".mov", ".mkv", ".video", ".gmov", ".gif"):
                vid = _parse_resource_id(f.name)
                if vid is not None and vid not in used_ids:
                    used_ids.add(vid)
                    items_to_sync.append({"id": vid, "file": _rel(f, src)})

    gmov_dir = src / "gmov"
    if gmov_dir.is_dir():
        for f in sorted(gmov_dir.iterdir()):
            if (f.is_file() and f.suffix.lower() in (".gmov", ".gif", ".mp4", ".avi", ".mov", ".mkv")) or f.is_dir():
                vid = _parse_resource_id(f.name)
                if vid is not None and vid not in used_ids:
                    used_ids.add(vid)
                    items_to_sync.append({"id": vid, "file": _rel(f, src), "type": "gmov"})

    model_w, model_h = _model_resolution(hmi)

    for item in items_to_sync:
        vid = item["id"]
        rel = item.get("file")
        if not rel:
            continue
        vpath = src / rel
        if not vpath.exists():
            result.warnings.append(f"Không thấy file video/gmov {rel}")
            continue

        ext = vpath.suffix.lower()
        is_gmov = item.get("type") == "gmov" or ext in (".gmov", ".gif") or vpath.is_dir()

        blob = None
        if ext in (".video", ".gmov"):
            blob = vpath.read_bytes()
        elif is_gmov:
            w = item.get("width")
            h = item.get("height")
            fps = item.get("fps", 10)
            delay_ms = item.get("delay_ms")
            quality = item.get("quality", 86)
            dim_tag = f"{w or 'auto'}x{h or 'auto'}"
            cache_name = f"{vpath.stem}_{dim_tag}_{fps}fps.gmov"
            cache_file = (vpath.parent / cache_name) if vpath.is_file() else (vpath.parent / f"{vpath.name}_{dim_tag}_{fps}fps.gmov")
            src_mtime = vpath.stat().st_mtime
            if vpath.is_dir():
                src_mtime = max((p.stat().st_mtime for p in vpath.iterdir() if p.is_file()), default=src_mtime)
            if cache_file.exists() and cache_file.stat().st_mtime >= src_mtime:
                blob = cache_file.read_bytes()
            else:
                try:
                    result.changes.append(f"gmov {vid}: đang convert {vpath.name} sang Nextion .gmov ({dim_tag}, {fps}fps)...")
                    blob = convert_to_gmov(vpath, cache_file, width=w, height=h, fps=fps, delay_ms=delay_ms, quality=quality)
                except Exception as exc:
                    result.warnings.append(f"Lỗi convert gmov {vpath.name}: {exc}")
                    continue
        else:
            w = item.get("width", model_w)
            h = item.get("height", model_h)
            fps = item.get("fps", 15)
            cache_name = f"{vpath.stem}_{w}x{h}_{fps}fps.video"
            cache_file = vpath.parent / cache_name
            if cache_file.exists() and cache_file.stat().st_mtime >= vpath.stat().st_mtime:
                blob = cache_file.read_bytes()
            else:
                try:
                    result.changes.append(f"video {vid}: đang convert {vpath.name} sang Nextion .video ({w}x{h}, {fps}fps)...")
                    blob = convert_to_nextion_video(vpath, cache_file, width=w, height=h, fps=fps)
                except Exception as exc:
                    result.warnings.append(f"Lỗi convert video {vpath.name}: {exc}")
                    continue

        if blob is not None:
            v_name = f"{vid}.v"
            if not hmi.has(v_name) or hmi.blob(v_name) != blob:
                hmi.set_entry(v_name, blob)
                kind = "gmov" if is_gmov else "video"
                result.changes.append(f"{kind} {vid} ({vpath.name}): đã thêm/cập nhật vào HMI")


def _sync_audio(src: Path, project: dict, hmi: HMIFile, result: CompileResult) -> None:
    audio_cfg = project.get("audio")
    items_to_sync = []
    used_ids = set()

    if audio_cfg is not None:
        for item in audio_cfg:
            aid = item.get("id")
            if aid is not None:
                used_ids.add(aid)
                items_to_sync.append(item)
    audio_dir = src / "audio"
    if audio_dir.is_dir():
        for f in sorted(audio_dir.iterdir()):
            if f.is_file() and f.suffix.lower() in (".wav", ".mp3", ".m4a", ".ogg", ".flac"):
                aid = _parse_resource_id(f.name)
                if aid is not None and aid not in used_ids:
                    used_ids.add(aid)
                    items_to_sync.append({"id": aid, "file": _rel(f, src)})

    for item in items_to_sync:
        aid = item["id"]
        rel = item.get("file")
        if not rel:
            continue
        apath = src / rel
        if not apath.exists():
            result.warnings.append(f"Không thấy file audio {rel}")
            continue

        raw_wav = None
        if apath.suffix.lower() == ".wav":
            raw_wav = apath.read_bytes()
        else:
            cache_file = apath.with_suffix(".nextion.wav")
            if cache_file.exists() and cache_file.stat().st_mtime >= apath.stat().st_mtime:
                raw_wav = cache_file.read_bytes()
            else:
                try:
                    result.changes.append(f"audio {aid}: đang convert {apath.name} sang Nextion WAV...")
                    raw_wav = convert_to_nextion_wav(apath, cache_file)
                except Exception as exc:
                    result.warnings.append(f"Lỗi convert audio {apath.name}: {exc}")
                    continue

        if raw_wav is not None:
            w_name = f"{aid}.w"
            if not hmi.has(w_name) or hmi.blob(w_name) != raw_wav:
                hmi.set_entry(w_name, raw_wav)
                result.changes.append(f"audio {aid} ({apath.name}): đã thêm/cập nhật vào HMI")


def build(src_dir, out_path=None, base_path=None, force: bool = False,
          dry_run: bool = False, backup: bool = True) -> CompileResult:
    src = Path(src_dir).resolve()
    result = compile_project(src, base_path, force)
    if dry_run:
        return result
    out = Path(out_path).resolve() if out_path else result.base_path
    if not result.modified and out == result.base_path:
        return result
    if out == result.base_path and backup:
        result.backup = _backup(result.base_path, src / ".backups")
    result.hmi.save(out)

    written = HMIFile.open(out)
    problems = written.verify()
    for entry, page in result.pages:
        if written.blob(entry) != page.to_bytes():
            problems.append(f"page {entry} ghi ra không khớp")
    if problems:
        raise HMIError("Kiểm tra file vừa ghi thất bại:\n  - " + "\n  - ".join(problems) +
                       (f"\nBản sao lưu: {result.backup}" if result.backup else ""))
    result.output = out
    if out == result.base_path:
        project = _load_project(src)
        project["base_sha256"] = written.sha256()
        _save_project(src, project)
    return result


# ---------------------------------------------------------------- set / check

def set_attributes(hmi_path, assignments: list[str], out_path=None, backup: bool = True) -> tuple[list[str], Path | None]:
    """Apply ``page.comp.attr=value`` edits directly to an HMI file."""
    path = Path(hmi_path).resolve()
    hmi = HMIFile.open(path)
    codec = TextCodec(hmi.encoding_id)
    pages = load_pages(hmi)
    originals = copy.deepcopy(pages)
    by_name = {p.components[0].name: (entry, p) for entry, p in pages.items()}
    touched: dict[str, set[int]] = {}
    changes = []
    for item in assignments:
        target, eq, raw = item.partition("=")
        parts = target.strip().split(".")
        if not eq or len(parts) not in (2, 3):
            raise HMIError(f"'{item}': cần dạng page.component.thuộc_tính=giá_trị (hoặc page.thuộc_tính=giá_trị)")
        pname, cname, attr = (parts[0], parts[0], parts[1]) if len(parts) == 2 else parts
        if pname not in by_name:
            raise HMIError(f"Không có page '{pname}' (có: {', '.join(by_name)})")
        entry, page = by_name[pname]
        idx = next((i for i, c in enumerate(page.components) if c.name == cname), None)
        if idx is None:
            raise HMIError(f"Page '{pname}' không có component '{cname}'")
        comp = page.components[idx]
        a = comp.attr(attr)
        if a is None or attr in ("objname", "id", "endx", "endy"):
            raise HMIError(f"'{cname}' không có thuộc tính sửa được tên '{attr}'")
        kind = attr_kind(attr, a.value, comp.type)
        try:
            value = parse_value(raw)
        except HMIError:
            if kind != "str":
                raise
            value = raw
        if kind == "str" and isinstance(value, int):
            value = raw.strip()
        a.value = encode_value(attr, value, a.value, codec, f"{target}: ", comp.type)
        touched.setdefault(entry, set()).add(idx)
        changes.append(f"{target} = {raw}")
    warnings: list[str] = []
    for entry, indexes in touched.items():
        page = pages[entry]
        for idx in sorted(indexes):
            comp = page.components[idx]
            comp.update_derived(idx)
            _fit_max_lengths(comp, originals[entry].components[idx], "", warnings)
        hmi.replace(entry, page.to_bytes())
    changes += [f"CẢNH BÁO: {w}" for w in warnings]
    out = Path(out_path).resolve() if out_path else path
    saved = _backup(path, path.parent / ".hmitool_backups") if out == path and backup else None
    hmi.save(out)
    problems = HMIFile.open(out).verify()
    if problems:
        raise HMIError("Kiểm tra file vừa ghi thất bại: " + "; ".join(problems))
    return changes, saved


def repair(hmi_path, out_path=None, backup: bool = True) -> tuple[list[str], Path | None]:
    """Re-lay an HMI written by an older hmitool so the editor's allocator is safe again.

    Returns (messages, backup path). Data that the editor already overwrote cannot be
    recovered here; such pages must be rebuilt from their text files.
    """
    path = Path(hmi_path).resolve()
    hmi = HMIFile.open(path)
    messages = [f"CẢNH BÁO: '{a}' và '{b}' đã chồng lên nhau — nội dung bị ghi đè không khôi phục được; "
                "hãy build lại page từ file text." for a, b in hmi.overlaps()]
    if hmi.layout_ok() and not messages:
        return ["File đã đúng bố cục, không cần sửa."], None
    before = len(hmi.data)
    hmi.compact()
    out = Path(out_path).resolve() if out_path else path
    saved = _backup(path, path.parent / ".hmitool_backups") if out == path and backup else None
    hmi.save(out)
    problems = [p for p in HMIFile.open(out).verify() if "chồng lên nhau" not in p]
    if problems:
        raise HMIError("Kiểm tra sau khi sửa thất bại: " + "; ".join(problems))
    messages.append(f"Đã sắp xếp lại vùng dữ liệu: {before:,} → {len(hmi.data):,} byte.")
    return messages, saved


def check(hmi_path) -> list[str]:
    """Verify checksums and that dump → build reproduces the file byte for byte."""
    path = Path(hmi_path).resolve()
    hmi = HMIFile.open(path)
    problems = hmi.verify()
    for entry in hmi.page_entries():
        blob = hmi.blob(entry)
        try:
            if Page.parse(blob, entry).to_bytes() != blob:
                problems.append(f"{entry}: đọc rồi ghi lại không giống hệt từng byte")
        except HMIError as exc:
            problems.append(str(exc))
    if problems:
        return problems
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        dump(path, src)
        result = compile_project(src)
        if result.modified or result.hmi.data != hmi.data:
            problems.append("dump → build không giữ nguyên file: " + "; ".join(result.changes))
    return problems
