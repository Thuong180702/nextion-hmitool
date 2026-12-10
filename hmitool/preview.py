"""Approximate HTML/SVG preview of pages (layout, colours, texts).

Pictures and real fonts are not rendered — only placeholders — so the Nextion
Editor stays the reference for the final look.
"""
from __future__ import annotations

from html import escape

from .page import Component, Page
from .schema import TextCodec, rgb565_to_rgb, type_name

_NON_VISUAL = {51, 52}                        # Timer, Variable
_TEXT_TYPES = {116, 98, 53, 55, 62, 61, 68}   # components showing their txt


def _css(value: int | None, default: str) -> str:
    if value is None:
        return default
    return "rgb({},{},{})".format(*rgb565_to_rgb(value & 0xFFFF))


def _signed(comp: Component, name: str) -> int:
    a = comp.attr(name)
    if a is None or len(a.value) not in (1, 2, 4):
        return 0
    return int.from_bytes(a.value, "little", signed=len(a.value) == 4)


def _display_text(comp: Component, codec: TextCodec) -> str:
    t = comp.type
    if t in _TEXT_TYPES and comp.attr("txt") is not None:
        text = codec.decode(comp.attr("txt").value)
        return "*" * len(text) if comp.get_int("pw") == 1 else text
    if t == 54:
        return str(_signed(comp, "val"))
    if t == 59:
        decimals = comp.get_int("vvs1", 0) or 0
        val = _signed(comp, "val")
        return f"{val / 10 ** decimals:.{decimals}f}" if decimals else str(val)
    if t == 112:
        return f"pic {comp.get_int('pic')}"
    if t == 113:
        return f"picc {comp.get_int('picc')}"
    if t == 58:
        return "QR"
    if t in (56, 57):
        return "[x]" if comp.get_int("val") else "[ ]"
    if t == 67:
        return "ON" if comp.get_int("val") else "OFF"
    return ""


def _text_svg(comp: Component, text: str, x, y, w, h, fonts, clip_id) -> str:
    height = fonts.get(comp.get_int("font", 0), 16) or 16
    size = max(height * 0.8, 6)
    line_h = height
    lines = text.replace("\r\n", "\n").split("\n")
    block = line_h * len(lines)
    ycen = comp.get_int("ycen", 1)
    top = y + 2 if ycen == 0 else (y + h - block - 2 if ycen == 2 else y + (h - block) / 2)
    xcen = comp.get_int("xcen", 1)
    tx, anchor = (x + 3, "start") if xcen == 0 else ((x + w - 3, "end") if xcen == 2 else (x + w / 2, "middle"))
    color = _css(comp.get_int("pco"), "#000")
    spans = "".join(
        f'<tspan x="{tx}" y="{top + line_h * i + line_h * 0.8:.1f}">{escape(line)}</tspan>'
        for i, line in enumerate(lines))
    return (f'<text clip-path="url(#{clip_id})" font-size="{size:.1f}" fill="{color}" '
            f'text-anchor="{anchor}" font-family="Arial, Helvetica, sans-serif" font-weight="bold">{spans}</text>')


def _render_page(page: Page, number: int, codec: TextCodec, fonts: dict[int, int]) -> str:
    pc = page.components[0]
    W, H = pc.get_int("w") or 800, pc.get_int("h") or 480
    svg = [f'<svg viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{escape(pc.name)}">',
           '<defs><pattern id="hatch" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
           '<rect width="10" height="10" fill="#c9ced6"/><line x1="0" y1="0" x2="0" y2="10" stroke="#aab1bc" stroke-width="4"/>'
           '</pattern></defs>']
    sta = pc.get_int("sta")
    fill = _css(pc.get_int("bco"), "#fff") if sta == 1 else ("url(#hatch)" if sta == 2 else "#fff")
    svg.append(f'<rect width="{W}" height="{H}" fill="{fill}"/>')
    if sta == 2:
        svg.append(f'<text x="8" y="22" font-size="16" fill="#444">ảnh nền pic {pc.get_int("pic")}</text>')
    rows = []
    for idx, c in enumerate(page.components[1:], 1):
        x, y, w, h = (c.get_int(k, 0) for k in ("x", "y", "w", "h"))
        text = _display_text(c, codec)
        rows.append(f"<tr><td>{idx}</td><td>{escape(c.name)}</td><td>{escape(type_name(c.type))}</td>"
                    f"<td>{x}, {y}</td><td>{w} × {h}</td><td>{escape(text)}</td></tr>")
        if c.type in _NON_VISUAL:
            continue
        clip = f"c{number}_{idx}"
        g = [f'<g><title>{escape(c.name)} ({escape(type_name(c.type))}), id {idx}</title>',
             f'<clipPath id="{clip}"><rect x="{x}" y="{y}" width="{w}" height="{h}"/></clipPath>']
        csta = c.get_int("sta")
        if csta == 1:
            g.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{_css(c.get_int("bco"), "#ccc")}"/>')
        elif csta in (0, 2):
            g.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="url(#hatch)"/>')
        if c.type == 106:
            val = max(0, min(100, c.get_int("val", 0) or 0))
            g.append(f'<rect x="{x}" y="{y}" width="{w * val / 100:.1f}" height="{h}" fill="{_css(c.get_int("pco"), "#2a7")}"/>')
        style = c.get_int("style")
        if style == 1 and (c.get_int("borderw") or 0) > 0:
            bw = c.get_int("borderw")
            g.append(f'<rect x="{x + bw / 2}" y="{y + bw / 2}" width="{max(w - bw, 0)}" height="{max(h - bw, 0)}" '
                     f'fill="none" stroke="{_css(c.get_int("borderc"), "#000")}" stroke-width="{bw}"/>')
        elif style in (2, 3, 4) or c.type == 109:
            dash = ' stroke-dasharray="4 3"' if c.type == 109 else ""
            g.append(f'<rect x="{x + .5}" y="{y + .5}" width="{max(w - 1, 0)}" height="{max(h - 1, 0)}" '
                     f'fill="none" stroke="#7a8494"{dash}/>')
        if text:
            g.append(_text_svg(c, text, x, y, w, h, fonts, clip))
        g.append("</g>")
        svg.extend(g)
    svg.append("</svg>")
    table = ("<table><thead><tr><th>id</th><th>tên</th><th>loại</th><th>x, y</th><th>w × h</th><th>nội dung</th>"
             "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>") if rows else ""
    return (f'<section><h2>{escape(pc.name)} <small>{W}×{H} · {len(page.components) - 1} component</small></h2>'
            f'<div class="screen">{"".join(svg)}</div>{table}</section>')


_TEMPLATE = """<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>%%TITLE%%</title>
<style>
:root { --bg:#f4f5f7; --fg:#1d2330; --muted:#667085; --line:#d8dce3; --card:#fff; }
@media (prefers-color-scheme: dark) { :root { --bg:#14171c; --fg:#e6e9ef; --muted:#98a2b3; --line:#2c323c; --card:#1c2027; } }
* { box-sizing: border-box; }
body { margin:0; padding:24px 16px; background:var(--bg); color:var(--fg); font:14px/1.5 system-ui, sans-serif; }
main { max-width:1040px; margin:0 auto; }
h1 { font-size:20px; margin:0 0 4px; } h2 { font-size:16px; margin:32px 0 8px; } small { color:var(--muted); font-weight:normal; }
p.note { color:var(--muted); margin:0 0 8px; }
.screen { background:#000; padding:6px; border-radius:8px; }
.screen svg { display:block; width:100%; height:auto; }
.table-wrap, section { overflow-x:auto; }
table { border-collapse:collapse; margin-top:10px; width:100%; background:var(--card); font-size:13px; }
th, td { border-bottom:1px solid var(--line); padding:4px 8px; text-align:left; white-space:nowrap; }
th { color:var(--muted); font-weight:600; }
</style></head><body><main>
<h1>%%TITLE%%</h1>
<p class="note">Xem trước gần đúng do hmitool tạo: ảnh và font thật chỉ hiện dưới dạng ô gạch chéo / chữ thường. Di chuột lên component để xem tên.</p>
%%BODY%%
</main></body></html>
"""


def render_html(pages: list[Page], codec: TextCodec, fonts: dict[int, int], title: str) -> str:
    body = "\n".join(_render_page(p, i, codec, fonts) for i, p in enumerate(pages))
    return _TEMPLATE.replace("%%TITLE%%", escape(title)).replace("%%BODY%%", body)
