"""What the tool knows about component types, attributes and value encodings."""
from __future__ import annotations

import codecs

from .errors import HMIError

PAGE_TYPE = 121

TYPE_NAMES = {
    121: "Page", 52: "Variable", 54: "Number", 59: "XFloat", 116: "Text",
    55: "Scrolling Text", 112: "Picture", 113: "Crop Picture", 58: "QR Code",
    106: "Progress Bar", 122: "Gauge", 0: "Waveform", 1: "Slider", 98: "Button",
    53: "Dual-state Button", 56: "Checkbox", 57: "Radio", 67: "Switch",
    61: "Combo Box", 68: "Text Select", 62: "SLText", 4: "Audio",
    60: "External Picture", 2: "Gmov", 3: "Video", 66: "Data Record",
    63: "File Stream", 65: "File Browser", 109: "Hotspot", 51: "Timer", 5: "TouchCap",
}
MEDIA_TYPES = (2, 3, 4)       # Gmov, Video, Audio
NUMERIC_TYPES = (54, 59)      # Number, XFloat
LIST_TYPES = (61, 68)         # Combo Box, Text Select: path = items
FILE_TYPES = (2, 3, 4, 60, 63, 65, 66)

EVENT_LABELS = {
    "codesload": "Preinitialize Event",
    "codesloadend": "Postinitialize Event",
    "codesdown": "Touch Press Event",
    "codesup": "Touch Release Event",
    "codesunload": "Page Exit Event",
    "codestimer": "Timer Event",
    "codesplayend": "Play Complete Event",
    "codesslide": "Touch Move Event",
}

# Attributes the tool computes itself; they are not written to the text form.
DERIVED_ATTRS = ("id", "endx", "endy")
HIDDEN_ATTRS = frozenset(("objname",) + DERIVED_ATTRS)
# Always strings, whatever their stored length.
STRING_ATTRS = frozenset({"objname", "txt", "path", "filter"})
# Strings only for some component types (numbers elsewhere).
TYPE_STRING_ATTRS = {
    65: frozenset({"dir"}),            # File Browser: current folder
    66: frozenset({"dir", "format"}),  # Data Record: column headers / formats
}
# String attribute -> attributes holding its maximum length (first one present wins).
MAX_LEN_ATTRS = {
    "txt": ("txt_maxl", "txt_m"),
    "path": ("path_m",),
    "dir": ("dir_m",),
    "filter": ("filter_m",),
    "format": ("format_m",),
    "vvs2": ("vvs2_m",),
}
COLOR_ATTRS = frozenset({"bco", "bco1", "bco2", "pco", "pco0", "pco1", "pco2", "pco3", "borderc", "gdc"})

# main.HMI "encode" byte -> Python codec (table from eseverson/nextion-hmi sim/font.py).
ENCODINGS = {
    0x00: "iso-8859-1", 0x01: "ascii", 0x02: "gb2312", 0x03: "iso-8859-1",
    0x04: "iso-8859-2", 0x05: "iso-8859-3", 0x06: "iso-8859-4", 0x07: "iso-8859-5",
    0x08: "iso-8859-6", 0x09: "iso-8859-7", 0x0A: "iso-8859-8", 0x0B: "iso-8859-9",
    0x0C: "iso-8859-13", 0x0D: "iso-8859-15", 0x0E: "iso-8859-11", 0x0F: "ks_c_5601-1987",
    0x10: "big5", 0x11: "windows-1255", 0x12: "windows-1256", 0x13: "windows-1257",
    0x14: "windows-1258", 0x15: "windows-874", 0x16: "koi8-r", 0x17: "shift-jis",
    0x18: "utf-8",
}

# Comments are only attached where the meaning is the same for every type;
# attributes whose meaning depends on the type go in the TYPE_* tables.
_YES_NO = {0: "no", 1: "yes"}
_NONE = {65535: "không có"}
VALUE_LABELS = {
    "vscope": {0: "local", 1: "global"},
    "style": {0: "flat", 1: "border", 2: "3D down", 3: "3D up", 4: "3D auto"},
    "xcen": {0: "căn trái", 1: "căn giữa", 2: "căn phải"},
    "ycen": {0: "căn trên", 1: "căn giữa", 2: "căn dưới"},
    "isbr": {0: "không xuống dòng", 1: "tự xuống dòng"},
    "pw": {0: "character", 1: "password"},
    "key": {255: "không có bàn phím"},
    "drag": _YES_NO, "disup": _YES_NO, "lockobj": _YES_NO,
    "sendkey": {0: "không gửi id", 1: "gửi id khi nhả", 2: "gửi id khi nhấn", 3: "gửi id khi nhấn + nhả"},
    "effect": {0: "load", 1: "top fly in", 2: "bottom fly in", 3: "left fly in", 4: "right fly in",
               5: "top-left fly in", 6: "top-right fly in", 7: "bottom-left fly in",
               8: "bottom-right fly in", 9: "fade in", 10: "middle zoom"},
    "pic": _NONE, "pic1": _NONE, "pic2": _NONE, "picc": _NONE, "picc1": _NONE, "picc2": _NONE,
    "bpic": _NONE, "ppic": _NONE, "vid": _NONE,
}
_FORMAT = {0: "decimal", 1: "hex", 2: "decimal có phân nhóm"}
_SWIPE = {255: "tắt (không vuốt chuyển page)"}
# (attribute, component type) -> labels, overriding VALUE_LABELS.
TYPE_VALUE_LABELS = {
    ("en", 51): _YES_NO,
    **{("en", t): {0: "dừng", 1: "phát", 2: "tạm dừng"} for t in MEDIA_TYPES},
    **{("from", t): {0: "tài nguyên trong project (vid)", 1: "file ngoài (path)"} for t in MEDIA_TYPES},
    **{("loop", t): _YES_NO for t in MEDIA_TYPES},
    **{("format", t): _FORMAT for t in NUMERIC_TYPES},
    **{(side, PAGE_TYPE): _SWIPE for side in ("up", "down", "left", "right")},
    ("dir", 55): {0: "trái → phải", 1: "phải → trái", 2: "trên → dưới", 3: "dưới → trên"},
    ("dir", 0): {0: "trái → phải", 1: "phải → trái", 2: "căn phải"},
    ("mode", 1): {0: "ngang", 1: "dọc"},
    ("psta", 1): {0: "con trượt tròn", 1: "con trượt ảnh", 2: "con trượt vuông"},
    ("wid", 1): {255: "tự động"},
}
STA_LABELS = {
    -1: {0: "crop image", 1: "solid color", 2: "image", 3: "transparent"},
    PAGE_TYPE: {0: "không nền", 1: "solid color", 2: "image"},
    106: {0: "solid color", 1: "image"},
    52: {0: "int32", 1: "string"},
    58: {0: "không logo", 1: "có logo"},
}
_INTERNAL = "nội bộ, không nên sửa"
ATTR_HELP = {
    "txt_maxl": "số byte chữ tối đa",
    "aph": "độ đục 0..127",
    "time": "thời gian hiệu ứng (ms)",
    "spax": "giãn chữ ngang", "spay": "giãn chữ dọc",
    "borderw": "độ dày viền",
    "dis": "bo góc (%)",
    "pic": "id ảnh", "picc": "id ảnh crop", "bpic": "id ảnh nền", "ppic": "id ảnh phía trước",
    "vid": "id tài nguyên video/âm thanh/gmov",
    **{name: _INTERNAL for name in ("molloc", "molloc_s", "objWid", "objHig", "inittrue",
                                    "open", "read", "write", "find", "close",
                                    "clear", "delete", "insert", "buff")},
}
TYPE_ATTR_HELP = {
    **{("vvs0", t): "số chữ số phần nguyên" for t in NUMERIC_TYPES},
    **{("vvs1", t): "số chữ số thập phân" for t in NUMERIC_TYPES},
    ("lenth", 54): "số chữ số hiển thị (0 = tất cả)",
    ("tim", 51): "chu kỳ (ms)",
    ("ch", 0): "số kênh", ("gdw", 0): "khoảng lưới ngang", ("gdh", 0): "khoảng lưới dọc",
    ("maxval", 1): "giá trị lớn nhất", ("minval", 1): "giá trị nhỏ nhất",
    ("wid", 1): "rộng con trượt", ("hig", 1): "cao con trượt",
    ("wid", 122): "độ dày kim", ("hig", 122): "đường kính tâm",
    **{("path", t): "danh sách mục, ngăn cách bởi \\r\\n" for t in LIST_TYPES},
    **{("path", t): "đường dẫn file" for t in FILE_TYPES},
}


def type_name(t) -> str:
    return TYPE_NAMES.get(t, f"type {t}")


TYPE_BY_NAME: dict[str, int] = {}
for _tid, _tname in TYPE_NAMES.items():
    TYPE_BY_NAME[_tname.lower()] = _tid
    TYPE_BY_NAME[_tname.lower().replace(" ", "")] = _tid
    TYPE_BY_NAME[_tname.lower().replace("-", "")] = _tid
    TYPE_BY_NAME[_tname.lower().replace(" ", "_")] = _tid
TYPE_BY_NAME.update({
    "ex_picture": 60,
    "expicture": 60,
    "videobox": 3,
})


def resolve_type(val: int | str | None) -> int | None:
    """Resolve a type representation (int, name, or string number) to its int type ID."""
    if val is None:
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        v = val.strip().lower()
        if v.isdigit() or (v.startswith("-") and v[1:].isdigit()):
            return int(v)
        return TYPE_BY_NAME.get(v)
    return None


def rgb565_to_rgb(v: int) -> tuple[int, int, int]:
    return (((v >> 11) & 0x1F) * 255 + 15) // 31, (((v >> 5) & 0x3F) * 255 + 31) // 63, ((v & 0x1F) * 255 + 15) // 31


def rgb_to_rgb565(r: int, g: int, b: int) -> int:
    return ((r * 31 + 127) // 255) << 11 | ((g * 63 + 127) // 255) << 5 | ((b * 31 + 127) // 255)


class TextCodec:
    """Encodes text (txt values, code, Program.s) the way the project stores it."""

    def __init__(self, encoding_id: int | None, override: str | None = None):
        name = override or ENCODINGS.get(encoding_id)
        self.label = name or f"không rõ (id {encoding_id})"
        self.ascii_only = name == "ascii"
        codec = "latin-1" if name in (None, "ascii") else name
        try:
            codecs.lookup(codec)
        except LookupError:
            raise HMIError(f"Encoding '{codec}' không được Python hỗ trợ.") from None
        self.codec = codec
        self.warnings: list[str] = []

    def decode(self, data: bytes) -> str:
        return data.decode(self.codec, "surrogateescape")

    def encode(self, text: str, where: str = "") -> bytes:
        try:
            data = text.encode(self.codec, "surrogateescape")
        except UnicodeEncodeError as exc:
            raise HMIError(
                f"{where}ký tự {text[exc.start]!r} không có trong encoding '{self.label}' của project. "
                "Hãy đổi Character encoding của project (vd utf-8) trong Nextion Editor "
                "và dùng font có chứa ký tự này.") from None
        if self.ascii_only and any(b > 0x7F for b in data):
            msg = f"{where}có ký tự ngoài ASCII — font ASCII sẽ không hiển thị được."
            if msg not in self.warnings:
                self.warnings.append(msg)
        return data


def _texty(raw: bytes) -> bool:
    return all(32 <= b < 127 or b in (9, 10, 13) for b in raw)


def attr_kind(name: str, raw: bytes, comp_type: int = -1) -> str:
    """How a value is shown/parsed: 'int', 'str' or 'hex'."""
    if name in STRING_ATTRS or name in TYPE_STRING_ATTRS.get(comp_type, ()):
        return "str"
    if not raw:
        return "str"  # numbers are never empty; empty values are blank strings
    if len(raw) in (1, 2, 4):
        return "int"
    return "str" if _texty(raw) else "hex"


def decode_value(name: str, raw: bytes, codec: TextCodec, comp_type: int = -1):
    kind = attr_kind(name, raw, comp_type)
    if kind == "int":
        return int.from_bytes(raw, "little", signed=len(raw) == 4)
    if kind == "str":
        return codec.decode(raw)
    return bytes(raw)


def encode_value(name: str, value, ref_raw: bytes, codec: TextCodec, where: str = "", comp_type: int = -1) -> bytes:
    """Encode a parsed text value using the width/kind of ``ref_raw``."""
    if isinstance(value, bytes):
        return value
    if attr_kind(name, ref_raw, comp_type) == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise HMIError(f"{where}'{name}' cần giá trị là số")
        width = len(ref_raw)
        lo, hi = -(1 << (8 * width - 1)), (1 << 8 * width) - 1
        if not lo <= value <= hi:
            raise HMIError(f"{where}'{name}' = {value} vượt giới hạn {width} byte ({lo}..{hi})")
        return (value & hi).to_bytes(width, "little")
    if not isinstance(value, str):
        raise HMIError(f"{where}'{name}' cần chuỗi trong ngoặc kép, vd \"abc\"")
    return codec.encode(value, where)


def describe(name: str, value, comp_type: int, fonts: dict[int, int]) -> str:
    """Short comment shown next to a value in the text form."""
    if not isinstance(value, int):
        return TYPE_ATTR_HELP.get((name, comp_type), "")
    if name == "type":
        return type_name(value)
    if name in COLOR_ATTRS:
        return "rgb({},{},{})".format(*rgb565_to_rgb(value & 0xFFFF))
    if name == "font":
        height = fonts.get(value)
        return f"{value}.zi, cao {height}px" if height else f"{value}.zi — KHÔNG có trong project!"
    if name == "sta":
        labels = STA_LABELS.get(comp_type, STA_LABELS[-1])
    else:
        labels = TYPE_VALUE_LABELS.get((name, comp_type), VALUE_LABELS.get(name))
    if labels and value in labels:
        return labels[value]
    if name.endswith("_m") and name[:-2] in MAX_LEN_ATTRS:
        return f"số byte tối đa của {name[:-2]}"
    return TYPE_ATTR_HELP.get((name, comp_type)) or ATTR_HELP.get(name, "")
