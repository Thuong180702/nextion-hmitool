"""Command line interface: ``hmitool <command> ...``."""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

from . import __version__
from .compiler import compile_hmi_to_tft, find_nextion_editor_optional, kill_existing_editor
from .container import HMIFile
from .errors import HMIError
from .audio import convert_to_nextion_wav, parse_wav_metadata
from .font import generate_zi, parse_zi_metadata
from .gmov import convert_to_gmov, parse_gmov_metadata
from .image import convert_to_ex_jpg, convert_to_xi, parse_xi_metadata
from .page import Page
from .preview import render_html
from .project import build, check, compile_project, dump, load_pages, repair, set_attributes
from .schema import TextCodec, type_name
from .uploader import list_com_ports, print_cli_progress, upload_tft
from .video import convert_to_nextion_video, find_ffmpeg, parse_video_metadata


def _cmd_info(args) -> int:
    hmi = HMIFile.open(args.hmi)
    model, desc = hmi.model
    codec = TextCodec(hmi.encoding_id)
    problems = hmi.verify()
    print(f"File       : {Path(args.hmi).resolve()}  ({len(hmi.data):,} byte)")
    print(f"Màn hình   : {model} — {desc}")
    print(f"Editor     : {hmi.editor_version}")
    print(f"Encoding   : {codec.label} (id {hmi.encoding_id})")
    print(f"Checksum   : {'OK' if not problems else 'LỖI — ' + '; '.join(problems)}")
    print("Page:")
    for entry in hmi.page_entries():
        try:
            page = Page.parse(hmi.blob(entry), entry)
        except HMIError as exc:
            print(f"  {entry:<6} KHÔNG ĐỌC ĐƯỢC: {exc}")
            continue
        kinds = ", ".join(f"{c.name}:{type_name(c.type)}" for c in page.components[1:]) or "—"
        print(f"  {entry:<6} {page.components[0].name:<14} {len(page.components) - 1:>3} component  [{kinds}]")
    fonts = hmi.font_heights()
    print("Font       : " + (", ".join(f"{i}.zi (cao {h}px)" for i, h in fonts.items()) or "không có"))
    pic_ents = hmi.picture_entries()
    print(f"Ảnh        : {len(pic_ents)}" + (f" -> ID [{', '.join(e[:-2] for e in pic_ents)}]" if pic_ents else ""))
    vid_ents = hmi.video_entries()
    if vid_ents:
        vids_info = []
        for v_ent in vid_ents:
            vid = v_ent[:-2]
            vblob = hmi.blob(v_ent)
            try:
                if vblob[:4] == b"GMOV":
                    vmeta = parse_gmov_metadata(vblob)
                    vids_info.append(f"{vid}.v [GMOV] ({vmeta['width']}x{vmeta['height']}, {vmeta['nframes']}f, {vmeta['duration_ms'] / 1000:.1f}s)")
                else:
                    vmeta = parse_video_metadata(vblob)
                    vids_info.append(f"{vid}.v ({vmeta['width']}x{vmeta['height']}, {vmeta['duration_ms'] / 1000:.1f}s)")
            except Exception:
                vids_info.append(f"{vid}.v")
        print(f"Video/Gmov : {len(vid_ents)} -> {', '.join(vids_info)}")
    else:
        print("Video/Gmov : không có")
    aud_ents = hmi.audio_entries()
    if aud_ents:
        auds_info = []
        for a_ent in aud_ents:
            aid = a_ent[:-2]
            try:
                ameta = parse_wav_metadata(hmi.blob(a_ent))
                auds_info.append(f"{aid}.w ({ameta['sample_rate']}Hz, {ameta['duration_ms'] / 1000:.1f}s)")
            except Exception:
                auds_info.append(f"{aid}.w")
        print(f"Audio      : {len(aud_ents)} -> {', '.join(auds_info)}")
    else:
        print("Audio      : không có")
    if hmi.has("Program.s"):
        print(f"Program.s  : {len(hmi.blob('Program.s'))} byte")
    return 0


def _cmd_check(args) -> int:
    problems = check(args.hmi)
    if problems:
        print("KHÔNG ĐẠT:")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("OK — checksum đúng, đọc/ghi lại giữ nguyên từng byte. Có thể dùng hmitool với file này.")
    return 0


def _cmd_dump(args) -> int:
    summary = dump(args.hmi, args.out_dir, force=args.force, encoding=args.encoding, templates=args.templates)
    print(f"Đã xuất {args.hmi} → {Path(args.out_dir).resolve()}")
    for line in summary:
        print(f"  {line}")
    print(f"Sửa các file text rồi chạy:  hmitool build {args.out_dir}")
    return 0


def _print_warnings(warnings: list[str]) -> None:
    for w in dict.fromkeys(warnings):
        print(f"  CẢNH BÁO: {w}")


def _cmd_build(args) -> int:
    result = build(args.src_dir, out_path=args.output, base_path=args.base, force=args.force,
                   dry_run=args.dry_run, backup=not args.no_backup)
    _print_warnings(result.warnings)
    if not result.modified:
        print("Không có thay đổi nào so với file HMI." + (f" Đã ghi {result.output}" if result.output else ""))
        return 0
    print("Thay đổi:")
    for line in result.changes:
        print(f"  {line}")
    if args.dry_run:
        print("(--dry-run: chưa ghi file)")
        return 0
    if result.backup:
        print(f"Sao lưu bản cũ : {result.backup}")
    print(f"Đã ghi         : {result.output}  (checksum đã kiểm tra lại: OK)")
    print("Mở file bằng Nextion Editor rồi bấm Compile để tạo .tft.")
    return 0


def _cmd_set(args) -> int:
    changes, saved = set_attributes(args.hmi, args.assign, out_path=args.output, backup=not args.no_backup)
    for c in changes:
        print(f"  {c}")
    if saved:
        print(f"Sao lưu bản cũ : {saved}")
    print(f"Đã ghi         : {Path(args.output or args.hmi).resolve()}")
    return 0


def _cmd_repair(args) -> int:
    messages, saved = repair(args.hmi, out_path=args.output, backup=not args.no_backup)
    for m in messages:
        print(f"  {m}")
    if saved:
        print(f"Sao lưu bản cũ : {saved}")
    return 1 if any(m.startswith("CẢNH BÁO") for m in messages) else 0


def _cmd_preview(args) -> int:
    target = Path(args.target)
    if target.is_dir():
        result = compile_project(target, force=True)
        _print_warnings(result.warnings)
        hmi, codec, pages = result.hmi, result.codec, [p for _, p in result.pages]
    else:
        hmi = HMIFile.open(target)
        codec = TextCodec(hmi.encoding_id)
        pages = list(load_pages(hmi).values())
    out = Path(args.output).resolve()
    out.write_text(render_html(pages, codec, hmi.font_heights(), f"Xem trước — {target.name}"), encoding="utf-8")
    print(f"Đã tạo {out}")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hmitool",
        description="Đọc/ghi file Nextion Editor .HMI dưới dạng text (sửa giao diện như sửa code).")
    parser.add_argument("--version", action="version", version=f"hmitool {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True, metavar="LỆNH")

    p = sub.add_parser("info", help="xem thông tin file HMI")
    p.add_argument("hmi")
    p.set_defaults(func=_cmd_info)

    p = sub.add_parser("check", help="kiểm tra checksum và thử đọc/ghi lại (nên chạy với file mới/Editor mới)")
    p.add_argument("hmi")
    p.set_defaults(func=_cmd_check)

    p = sub.add_parser("dump", help="xuất file HMI ra thư mục text")
    p.add_argument("hmi")
    p.add_argument("out_dir")
    p.add_argument("--force", action="store_true", help="ghi đè thư mục đã có / bỏ qua lỗi kiểm tra")
    p.add_argument("--encoding", help="ép encoding chữ (vd utf-8) nếu tự nhận sai")
    p.add_argument("--templates", action="append", metavar="MẪU.HMI",
                   help="file HMI khác (cùng model) chứa component mẫu để clone; dùng được nhiều lần")
    p.set_defaults(func=_cmd_dump)

    p = sub.add_parser("build", help="ghi thư mục text trở lại file HMI")
    p.add_argument("src_dir")
    p.add_argument("-o", "--output", help="file HMI đầu ra (mặc định: ghi đè file gốc, có sao lưu)")
    p.add_argument("--base", help="dùng file HMI gốc khác với file trong project.json")
    p.add_argument("--force", action="store_true", help="vẫn build dù file HMI gốc đã đổi sau lần dump")
    p.add_argument("--dry-run", action="store_true", help="chỉ kiểm tra và in thay đổi, không ghi file")
    p.add_argument("--no-backup", action="store_true", help="không sao lưu file gốc trước khi ghi đè")
    p.set_defaults(func=_cmd_build)

    p = sub.add_parser("set", help="sửa nhanh: hmitool set hmi.HMI page0.t0.txt=\"Hello\" page0.t0.x=10")
    p.add_argument("hmi")
    p.add_argument("assign", nargs="+", metavar="page.comp.attr=value")
    p.add_argument("-o", "--output", help="file đầu ra (mặc định: ghi đè, có sao lưu)")
    p.add_argument("--no-backup", action="store_true")
    p.set_defaults(func=_cmd_set)

    p = sub.add_parser("repair", help="sắp xếp lại vùng dữ liệu của file do hmitool 1.0 ghi (tránh Editor ghi đè)")
    p.add_argument("hmi")
    p.add_argument("-o", "--output", help="file đầu ra (mặc định: ghi đè, có sao lưu)")
    p.add_argument("--no-backup", action="store_true")
    p.set_defaults(func=_cmd_repair)

    p = sub.add_parser("preview", help="tạo file HTML xem trước bố cục từ thư mục text hoặc file HMI")
    p.add_argument("target", help="thư mục dự án (đã dump) hoặc file .HMI")
    p.add_argument("-o", "--output", default="preview.html")
    p.set_defaults(func=_cmd_preview)

    p = sub.add_parser("font-gen", help="tự tạo font .zi từ font hệ thống hoặc file .ttf/.otf")
    p.add_argument("font", help="đường dẫn file .ttf/.otf hoặc tên font hệ thống (vd 'arial')")
    p.add_argument("-s", "--sizes", required=True, help="danh sách chiều cao px, phân cách bằng dấu phẩy (vd '24,32,40')")
    p.add_argument("-o", "--output-dir", default=".", help="thư mục xuất file .zi (mặc định: thư mục hiện tại)")
    p.add_argument("--name", help="tên font bên trong file .zi (mặc định: tự đặt theo chiều cao)")
    p.add_argument("--encoding", default="ascii", choices=["ascii", "utf-8"], help="bảng mã ký tự (mặc định: ascii)")
    p.add_argument("--mono", action="store_true", help="dùng 1-bit monochrome thay vì 3-bit anti-aliasing")
    p.set_defaults(func=_cmd_font_gen)

    p = sub.add_parser("video-conv", help="chuyển đổi video thông thường (mp4, avi, mov) sang định dạng Nextion .video")
    p.add_argument("input", help="file video nguồn (vd intro.mp4)")
    p.add_argument("-o", "--output", required=True, help="file đầu ra .video (vd intro.video)")
    p.add_argument("--width", type=int, default=800, help="chiều rộng video px (mặc định: 800)")
    p.add_argument("--height", type=int, default=480, help="chiều cao video px (mặc định: 480)")
    p.add_argument("--fps", type=int, default=15, help="khung hình mỗi giây (mặc định: 15)")
    p.add_argument("--quality", type=int, default=3, help="chất lượng JPEG (1 tốt nhất .. 31 thấp nhất, mặc định: 3)")
    p.set_defaults(func=_cmd_video_conv)

    p = sub.add_parser("audio-conv", help="chuyển đổi file âm thanh (mp3, wav, m4a, ogg) sang chuẩn Nextion WAV")
    p.add_argument("input", help="file âm thanh nguồn (vd sound.mp3)")
    p.add_argument("-o", "--output", required=True, help="file đầu ra .wav (vd sound.wav)")
    p.add_argument("--rate", type=int, default=16000, help="tần số lấy mẫu Hz (mặc định: 16000)")
    p.add_argument("--channels", type=int, default=1, help="số kênh âm thanh (1 = mono, 2 = stereo, mặc định: 1)")
    p.set_defaults(func=_cmd_audio_conv)

    p = sub.add_parser("pic-conv", help="thay thế PictureBox: chuyển ảnh (hoặc thư mục ảnh) sang .xi / Baseline .jpg cho ExPicture")
    p.add_argument("input", help="file ảnh nguồn (png/jpg/bmp) hoặc thư mục chứa nhiều ảnh")
    p.add_argument("-o", "--output", help="file đầu ra (.xi/.jpg) hoặc thư mục đầu ra (mặc định: cùng thư mục với nguồn)")
    p.add_argument("--width", type=int, help="chiều rộng đích px (tuỳ chọn, tự giữ tỉ lệ nếu chỉ nhập 1 chiều)")
    p.add_argument("--height", type=int, help="chiều cao đích px (tuỳ chọn)")
    p.add_argument("--direction", type=int, default=0, choices=[0, 90, 180, 270], help="góc xoay ảnh (0/90/180/270, mặc định: 0)")
    p.add_argument("--format", dest="fmt", default="xi", choices=["xi", "jpg"], help="định dạng xuất: xi (PictureBox) hoặc jpg (Baseline DCT, mặc định: xi)")
    p.add_argument("--quality", type=int, default=85, help="chất lượng JPEG 1..100 khi dùng --format jpg (mặc định: 85)")
    p.set_defaults(func=_cmd_pic_conv)

    p = sub.add_parser("gmov-conv", help="thay thế GmovMaker: tạo file hoạt ảnh .gmov từ GIF, thư mục ảnh, danh sách ảnh hoặc video")
    p.add_argument("inputs", nargs="+", help="file GIF, thư mục chứa các frame ảnh, danh sách file ảnh, hoặc file video")
    p.add_argument("-o", "--output", required=True, help="file đầu ra .gmov (vd anim.gmov)")
    p.add_argument("--width", type=int, help="chiều rộng khung hình px (mặc định: theo frame đầu tiên)")
    p.add_argument("--height", type=int, help="chiều cao khung hình px (mặc định: theo frame đầu tiên)")
    p.add_argument("--fps", type=int, default=10, help="khung hình mỗi giây mặc định (mặc định: 10)")
    p.add_argument("--delay", type=int, help="thời gian hiển thị cố định mỗi frame tính bằng ms (ghi đè --fps và delay gốc của GIF)")
    p.add_argument("--quality", type=int, default=86, help="chất lượng nén JPEG 1..100 (mặc định: 86)")
    p.set_defaults(func=_cmd_gmov_conv)

    p = sub.add_parser("upload", help="nạp trực tiếp firmware .tft vào màn hình Nextion qua cổng COM/UART")
    p.add_argument("port", help="cổng COM (vd COM3) hoặc 'list' để xem danh sách cổng")
    p.add_argument("tft", nargs="?", default="", help="đường dẫn file .tft cần nạp")
    p.add_argument("--baud", type=int, default=115200, help="tốc độ truyền nạp baud (vd 115200 hoặc 921600, mặc định: 115200)")
    p.add_argument("--init-baud", type=int, default=115200, help="tốc độ kết nối ban đầu baud (mặc định: 115200)")
    p.set_defaults(func=_cmd_upload)

    p = sub.add_parser("compile", help="biên dịch tự động project text hoặc file .HMI thành firmware .tft")
    p.add_argument("target", help="thư mục dự án text (vd src/) hoặc file .HMI")
    p.add_argument("-o", "--output", help="đường dẫn file .tft đầu ra (mặc định: cùng tên với file HMI)")
    p.add_argument("--editor", help="đường dẫn Nextion Editor.exe (hoặc thư mục cài đặt) nếu cài bản Portable")
    p.add_argument("--upload", help="cổng COM (vd COM7) để tự động nạp luôn vào màn hình sau khi biên dịch")
    p.add_argument("--baud", type=int, default=115200, help="tốc độ truyền nạp baud (mặc định: 115200)")
    p.add_argument("--timeout", type=int, default=60, help="thời gian chờ tối đa giây (mặc định: 60)")
    p.set_defaults(func=_cmd_compile)

    p = sub.add_parser("doctor", help="kiểm tra môi trường (Python, thư viện, Nextion Editor, ffmpeg, cổng COM)")
    p.add_argument("--json", action="store_true", help="xuất kết quả dạng JSON")
    p.set_defaults(func=_cmd_doctor)
    return parser


def _cmd_font_gen(args) -> int:
    heights = [int(s.strip()) for s in args.sizes.split(",") if s.strip()]
    out_dir = Path(args.output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Đang tạo font từ '{args.font}' cho các chiều cao: {heights}...")
    for h in heights:
        fname = args.name or f"Sans{h}"
        out_file = out_dir / f"{fname}.zi"
        generate_zi(args.font, h, encoding=args.encoding, font_name=fname, anti_alias=not args.mono, output_path=out_file)
        meta = parse_zi_metadata(out_file.read_bytes())
        print(f"  Đã tạo {out_file.name} (cao {meta['height']}px, {meta['glyph_count']} ký tự, {meta['total_bytes']:,} byte)")
    return 0


def _cmd_video_conv(args) -> int:
    in_path = Path(args.input).resolve()
    out_path = Path(args.output).resolve()
    print(f"Đang chuyển đổi {in_path.name} -> {out_path.name} ({args.width}x{args.height}, {args.fps}fps)...")
    blob = convert_to_nextion_video(in_path, out_path, width=args.width, height=args.height, fps=args.fps, quality=args.quality)
    meta = parse_video_metadata(blob)
    print(f"Thành công: {out_path.name} ({meta['width']}x{meta['height']}, {meta['nframes']} frame, {meta['duration_ms'] / 1000:.1f}s, {meta['total_size']:,} byte)")
    return 0


def _cmd_audio_conv(args) -> int:
    in_path = Path(args.input).resolve()
    out_path = Path(args.output).resolve()
    print(f"Đang chuyển đổi {in_path.name} -> {out_path.name} ({args.rate}Hz)...")
    blob = convert_to_nextion_wav(in_path, out_path, sample_rate=args.rate, channels=args.channels)
    meta = parse_wav_metadata(blob)
    print(f"Thành công: {out_path.name} ({meta['sample_rate']}Hz, {meta['duration_ms'] / 1000:.1f}s, {meta['total_size']:,} byte)")
    return 0


def _cmd_pic_conv(args) -> int:
    in_path = Path(args.input).resolve()
    if not in_path.exists():
        raise HMIError(f"Không tìm thấy nguồn ảnh: {in_path}")
    ext = ".xi" if args.fmt == "xi" else ".jpg"
    img_exts = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif"}

    if in_path.is_dir():
        out_dir = Path(args.output).resolve() if args.output else in_path
        out_dir.mkdir(parents=True, exist_ok=True)
        sources = sorted(f for f in in_path.iterdir() if f.is_file() and f.suffix.lower() in img_exts)
        if not sources:
            raise HMIError(f"Thư mục {in_path} không có file ảnh nào để chuyển đổi.")
        print(f"Đang chuyển đổi hàng loạt {len(sources)} ảnh sang {ext} → {out_dir}...")
        for src_file in sources:
            dst_file = out_dir / f"{src_file.stem}{ext}"
            if args.fmt == "xi":
                blob = convert_to_xi(src_file, dst_file, width=args.width, height=args.height, direction=args.direction)
                meta = parse_xi_metadata(blob)
                print(f"  {src_file.name} -> {dst_file.name} ({meta['width']}x{meta['height']}, {meta['total_size']:,} byte)")
            else:
                blob = convert_to_ex_jpg(src_file, dst_file, width=args.width, height=args.height, direction=args.direction, quality=args.quality)
                print(f"  {src_file.name} -> {dst_file.name} ({len(blob):,} byte)")
        return 0

    out_path = Path(args.output).resolve() if args.output else in_path.with_suffix(ext)
    if out_path.is_dir():
        out_path = out_path / f"{in_path.stem}{ext}"
    print(f"Đang chuyển đổi {in_path.name} -> {out_path.name} (xoay {args.direction}°, định dạng {args.fmt})...")
    if args.fmt == "xi":
        blob = convert_to_xi(in_path, out_path, width=args.width, height=args.height, direction=args.direction)
        meta = parse_xi_metadata(blob)
        print(f"Thành công: {out_path.name} ({meta['width']}x{meta['height']}, {meta['total_size']:,} byte)")
    else:
        blob = convert_to_ex_jpg(in_path, out_path, width=args.width, height=args.height, direction=args.direction, quality=args.quality)
        print(f"Thành công: {out_path.name} (Baseline JPEG, {len(blob):,} byte)")
    return 0


def _cmd_gmov_conv(args) -> int:
    out_path = Path(args.output).resolve()
    src_desc = args.inputs[0] if len(args.inputs) == 1 else f"{len(args.inputs)} nguồn"
    print(f"Đang tạo hoạt ảnh .gmov từ {src_desc} -> {out_path.name}...")
    blob = convert_to_gmov(
        args.inputs,
        out_path,
        width=args.width,
        height=args.height,
        fps=args.fps,
        delay_ms=args.delay,
        quality=args.quality,
    )
    meta = parse_gmov_metadata(blob)
    print(
        f"Thành công: {out_path.name} ({meta['width']}x{meta['height']}, "
        f"{meta['nframes']} frame, {meta['duration_ms'] / 1000:.2f}s, {meta['total_size']:,} byte)"
    )
    return 0


def _cmd_upload(args) -> int:
    if args.port.lower() in ("list", "ls"):
        ports = list_com_ports()
        if not ports:
            print("Không tìm thấy cổng COM nào.")
        else:
            print("Các cổng COM khả dụng:")
            for dev, desc in ports:
                print(f"  {dev:<8} - {desc}")
        return 0

    if not args.tft:
        print("LỖI: Cần chỉ định đường dẫn file .tft để nạp (vd: hmitool upload COM3 output.tft)", file=sys.stderr)
        return 1

    tft_path = Path(args.tft).resolve()
    if not tft_path.is_file():
        print(f"LỖI: Không tìm thấy file {tft_path}", file=sys.stderr)
        return 1

    print(f"Đang chuẩn bị nạp {tft_path.name} ({tft_path.stat().st_size:,} byte) vào {args.port}...")
    print(f"Baud rate: khởi tạo {args.init_baud} -> nạp {args.baud}")
    res = upload_tft(args.port, tft_path, upload_baud=args.baud, init_baud=args.init_baud, progress_cb=print_cli_progress)
    print(f"Nạp thành công! Đã gửi {res['filesize']:,} byte trong {res['total_time']:.1f}s (trung bình {res['avg_speed'] / 1024:.1f} KB/s).")
    return 0


def _cmd_compile(args) -> int:
    kill_existing_editor()
    target = Path(args.target).resolve()
    hmi_path = None
    if target.is_dir():
        print(f"Đang đồng bộ và build project từ {target}...")
        res = build(target)
        _print_warnings(res.warnings)
        if res.changes:
            print("Thay đổi:")
            for line in res.changes:
                print(f"  {line}")
        hmi_path = res.output or res.base_path
    elif target.is_file():
        hmi_path = target
    else:
        print(f"LỖI: Không tìm thấy {target}", file=sys.stderr)
        return 1

    out_tft = Path(args.output).resolve() if args.output else hmi_path.with_suffix(".tft")
    print(f"Đang biên dịch {hmi_path.name} → {out_tft.name} qua Nextion Editor...")

    tft_file = compile_hmi_to_tft(hmi_path, out_tft, timeout=args.timeout, progress_cb=print, editor_path=args.editor)
    print(f"Biên dịch thành công! File TFT: {tft_file} ({tft_file.stat().st_size:,} byte)")

    if args.upload:
        print(f"\nBắt đầu nạp firmware vào {args.upload} (baud {args.baud})...")
        res = upload_tft(args.upload, tft_file, upload_baud=args.baud, init_baud=115200, progress_cb=print_cli_progress)
        print(f"Nạp thành công! Đã gửi {res['filesize']:,} byte trong {res['total_time']:.1f}s.")

    return 0


def _cmd_doctor(args) -> int:
    has_pillow = importlib.util.find_spec("PIL") is not None
    has_pyserial = importlib.util.find_spec("serial") is not None
    has_uia = importlib.util.find_spec("uiautomation") is not None

    editor_path = find_nextion_editor_optional()
    ffmpeg_path = None
    try:
        ffmpeg_path = find_ffmpeg()
    except HMIError:
        ffmpeg_path = None

    com_ports: list[dict[str, str]] = []
    if has_pyserial:
        try:
            com_ports = [{"port": dev, "description": desc} for dev, desc in list_com_ports()]
        except Exception:
            com_ports = []

    report = {
        "hmitool_version": __version__,
        "package_dir": str(Path(__file__).resolve().parent.parent),
        "python_version": sys.version.split()[0],
        "python_executable": sys.executable,
        "platform": sys.platform,
        "dependencies": {
            "Pillow": has_pillow,
            "pyserial": has_pyserial,
            "uiautomation": has_uia,
        },
        "nextion_editor": str(editor_path) if editor_path else None,
        "ffmpeg": str(ffmpeg_path) if ffmpeg_path else None,
        "com_ports": com_ports,
    }

    missing_core = not has_pillow
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if missing_core else 0

    def _badge(ok: bool, optional: bool = False) -> str:
        if ok:
            return "[OK]  "
        return "[WARN]" if optional else "[MISS]"

    print(f"hmitool {report['hmitool_version']} ({report['package_dir']})")
    print(f"Python  : {report['python_version']} ({report['python_executable']})")
    print("Thư viện:")
    print(f"  {_badge(has_pillow)} Pillow        (font-gen, pic-conv, gmov-conv, video-conv, ảnh)")
    print(f"  {_badge(has_pyserial, True)} pyserial      (upload qua cổng COM)")
    if sys.platform == "win32":
        print(f"  {_badge(has_uia, True)} uiautomation  (compile tự động qua Nextion Editor)")
    print("Công cụ ngoài:")
    if editor_path:
        print(f"  [OK]   Nextion Editor : {editor_path}")
    else:
        print("  [WARN] Nextion Editor : chưa tìm thấy (chỉ cần cho lệnh 'compile'; đặt biến NEXTION_EDITOR hoặc --editor)")
    if ffmpeg_path:
        print(f"  [OK]   ffmpeg         : {ffmpeg_path}")
    else:
        print("  [WARN] ffmpeg         : chưa tìm thấy (chỉ cần cho video-conv / audio-conv / gmov từ video)")
    if com_ports:
        ports_str = ", ".join(f"{p['port']} ({p['description']})" for p in com_ports)
        print(f"  [OK]   COM ports      : {ports_str}")
    else:
        print("  [INFO] COM ports      : không có thiết bị UART đang cắm")

    if not (has_pillow and has_pyserial and (sys.platform != "win32" or has_uia)):
        print("\nGợi ý cài đủ thư viện: pip install -e \"" + report["package_dir"] + "\"")
    return 1 if missing_core else 0


def main(argv=None) -> int:
    # Windows reports NUL as a tty but encodes it with the ANSI code page, so
    # never let a Vietnamese message crash the program.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            if stream.isatty():
                stream.reconfigure(errors="replace")
            else:
                stream.reconfigure(encoding="utf-8", errors="replace")
    args = _parser().parse_args(argv)
    try:
        return args.func(args)
    except HMIError as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 1
