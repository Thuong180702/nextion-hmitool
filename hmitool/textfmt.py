"""The editable text form of a page and its parser.

Example::

    page page0 {                     # Page, id 0
        sta = 1                      # solid color
        bco = 65535                  # rgb(255,255,255)
        event codesload {            # Preinitialize Event
            t0.txt="hello"
        }
    }

    component t0 {                   # Text, id 1
        x   = 238
        txt = "a"
        event codesdown {}           # Touch Press Event
    }
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from . import __version__
from .errors import HMIError
from .page import Component, Page
from .schema import EVENT_LABELS, HIDDEN_ATTRS, TextCodec, decode_value, describe, resolve_type, rgb_to_rgb565, type_name

CODE_INDENT = " " * 8
_COMMENT_COLUMN_MAX = 56

_BLOCK = re.compile(r"([A-Za-z_]\w*)\s+([A-Za-z_]\w*)\s*(?::\s*([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)\s*)?\{\s*(?:#.*)?")
_EVENT = re.compile(r"event\s+([A-Za-z_]\w*)\s*\{\s*(\})?\s*(?:#.*)?")
_ATTR = re.compile(r"([A-Za-z_]\w*)\s*=\s*(.*)")
_CLOSE = re.compile(r"\}\s*(?:#.*)?")
_RGB = re.compile(r"rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)", re.IGNORECASE)
_JSON = json.JSONDecoder()

_FILE_HELP = """\
# ==========================================================================
#  Page "{page}"  -  mục {entry} trong {source}  -  tạo bởi hmitool {version}
#
#  Sửa file này như sửa code, rồi chạy:   hmitool build <thư mục dự án>
#   * Mỗi khối "component TÊN {{ ... }}" là một component; thứ tự khối = id.
#   * Thêm component: chép một khối cùng loại rồi đổi TÊN (hoặc viết
#     "component TÊN : MẪU {{" để lấy component MẪU làm khuôn). Xoá: xoá khối.
#   * id, endx, endy tự tính. Thuộc tính không ghi = giữ giá trị cũ / của mẫu.
#   * Giá trị: số (12, 0xFF, -5), "chuỗi" (escape kiểu JSON: \\r\\n, \\"),
#     rgb(r,g,b) cho màu, hex:0a0b cho dữ liệu thô. Sau dấu # là chú thích.
#   * Code sự kiện nằm trong "event TÊN {{" ... "}}", mỗi dòng thụt 8 dấu cách.
# =========================================================================="""


def format_value(value) -> str:
    if isinstance(value, bytes):
        return "hex:" + value.hex()
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _with_comment(text: str, comment: str, column: int) -> str:
    return f"{text:<{column}}  # {comment}" if comment else text


def _render_component(lines: list[str], comp: Component, index: int, codec: TextCodec, fonts: dict[int, int]) -> None:
    keyword = "page" if index == 0 else "component"
    shown = [a for a in comp.attrs if a.name not in HIDDEN_ATTRS]
    width = max((len(a.name) for a in shown), default=0)
    rows = []
    for a in shown:
        value = decode_value(a.name, a.value, codec, comp.type)
        rows.append((f"    {a.name:<{width}} = {format_value(value)}", describe(a.name, value, comp.type, fonts)))
    column = min(max((len(r) for r, _ in rows), default=0), _COMMENT_COLUMN_MAX)

    lines.append(_with_comment(f"{keyword} {comp.name} {{", f"{type_name(comp.type)}, id {index}", column))
    for text, comment in rows:
        lines.append(_with_comment(text, comment, column))
    for group in comp.events:
        label = EVENT_LABELS.get(group.name, "")
        if not group.records:
            lines.append(_with_comment(f"    event {group.name} {{}}", label, column))
            continue
        lines.append(_with_comment(f"    event {group.name} {{", label, column))
        for rec in group.records:
            code = codec.decode(rec)
            if "\n" in code or "\r" in code:
                raise HMIError(f"{comp.name}.{group.name}: dòng code chứa ký tự xuống dòng — chưa hỗ trợ")
            lines.append(CODE_INDENT + code if code else "")
        lines.append("    }")
    lines.append("}")


def render_page(page: Page, codec: TextCodec, fonts: dict[int, int], entry: str, source: str) -> str:
    lines = [_FILE_HELP.format(page=page.components[0].name, entry=entry, source=source, version=__version__)]
    for index, comp in enumerate(page.components):
        lines.append("")
        _render_component(lines, comp, index, codec, fonts)
    return "\n".join(lines) + "\n"


def parse_value(text: str, where: str = ""):
    """Parse one attribute value: int, "string", rgb(r,g,b) or hex:...."""
    s = text.strip()
    if s.startswith('"'):
        try:
            value, end = _JSON.raw_decode(s)
        except json.JSONDecodeError as exc:
            raise HMIError(f"{where}chuỗi không hợp lệ ({exc.msg})") from None
        rest = s[end:].strip()
        if rest and not rest.startswith("#"):
            raise HMIError(f"{where}thừa ký tự sau chuỗi: {rest[:30]}")
        return value
    body = s.split("#", 1)[0].strip()
    if not body:
        raise HMIError(f"{where}thiếu giá trị")
    if body[:4].lower() == "hex:":
        try:
            return bytes.fromhex(body[4:])
        except ValueError:
            raise HMIError(f"{where}giá trị hex không hợp lệ: {body}") from None
    m = _RGB.fullmatch(body)
    if m:
        r, g, b = (int(x) for x in m.groups())
        if max(r, g, b) > 255:
            raise HMIError(f"{where}rgb() chỉ nhận 0..255")
        return rgb_to_rgb565(r, g, b)
    try:
        return int(body, 0)
    except ValueError:
        raise HMIError(f"{where}giá trị '{body}' không hợp lệ — dùng số, \"chuỗi\", rgb(r,g,b) hoặc hex:..") from None


@dataclass
class TextComponent:
    kind: str            # "page" or "component"
    name: str
    ref: str | None      # template given as "component NAME : REF {"
    lineno: int
    attrs: list = field(default_factory=list)   # (name, value, lineno)
    events: list = field(default_factory=list)  # (name, [code lines], lineno)
    type_hint: int | None = None

    def value(self, name: str):
        val = next((v for n, v, _ in self.attrs if n == name), None)
        if val is None and name == "type" and self.type_hint is not None:
            return self.type_hint
        if name == "type" and val is not None:
            resolved = resolve_type(val)
            if resolved is not None:
                return resolved
        return val


def parse_page(text: str, where: str) -> list[TextComponent]:
    comps: list[TextComponent] = []
    cur: TextComponent | None = None
    event: tuple[str, list[str], int] | None = None
    for no, line in enumerate(text.splitlines(), 1):
        if event is not None:
            if line.startswith(CODE_INDENT):
                event[1].append(line[len(CODE_INDENT):])
                continue
            if line.startswith("\t\t"):
                event[1].append(line[2:])
                continue
            s = line.strip()
            if _CLOSE.fullmatch(s):
                cur.events.append(event)
                event = None
            elif not s:
                event[1].append("")
            else:
                raise HMIError(f"{where}:{no}: code trong event '{event[0]}' phải thụt lề 8 dấu cách "
                               "(dòng '    }' để đóng event)")
            continue

        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if cur is None:
            m = _BLOCK.fullmatch(s)
            if not m:
                raise HMIError(f"{where}:{no}: cần 'page TÊN {{' hoặc 'component TÊN {{', gặp: {s[:50]}")
            kw = m.group(1).lower()
            if kw == "page":
                kind = "page"
                type_hint = None
            elif kw == "component":
                kind = "component"
                type_hint = None
            else:
                t_id = resolve_type(kw)
                if t_id is None:
                    raise HMIError(f"{where}:{no}: từ khóa hoặc loại component không hợp lệ: '{m.group(1)}'")
                kind = "component"
                type_hint = t_id
            cur = TextComponent(kind, m.group(2), m.group(3), no, type_hint=type_hint)
            continue
        if _CLOSE.fullmatch(s):
            comps.append(cur)
            cur = None
            continue
        m = _EVENT.fullmatch(s)
        if m:
            name = m.group(1)
            if any(e[0] == name for e in cur.events):
                raise HMIError(f"{where}:{no}: event '{name}' của '{cur.name}' bị lặp")
            if m.group(2):
                cur.events.append((name, [], no))
            else:
                event = (name, [], no)
            continue
        m = _ATTR.fullmatch(s)
        if m:
            name = m.group(1)
            if any(a[0] == name for a in cur.attrs):
                raise HMIError(f"{where}:{no}: thuộc tính '{name}' của '{cur.name}' bị lặp")
            cur.attrs.append((name, parse_value(m.group(2), f"{where}:{no}: "), no))
            continue
        raise HMIError(f"{where}:{no}: không hiểu dòng này: {s[:60]}")

    if event is not None:
        raise HMIError(f"{where}: event '{event[0]}' (dòng {event[2]}) chưa được đóng bằng '    }}'")
    if cur is not None:
        raise HMIError(f"{where}: khối '{cur.name}' (dòng {cur.lineno}) chưa được đóng bằng '}}'")
    return comps
