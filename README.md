# hmitool — sửa giao diện Nextion (.HMI) như sửa code

`hmitool` chuyển file project `.HMI` của Nextion Editor thành các file **text** dễ đọc
(mỗi page một file), cho phép sửa bằng VS Code / Notepad / git, rồi **ghi ngược lại** thành
`.HMI` hợp lệ để mở bằng Nextion Editor và Compile ra `.tft`.

- Yêu cầu Python ≥ 3.9; tự động cài đủ thư viện qua 1 lệnh (`scripts/install.ps1` hoặc `pip install -e .`).
- Đóng gói sẵn cho **Python CLI + Antigravity + Claude Code + Codex** — clone về và chạy 1 lệnh là AI trên cả 3 công cụ và CLI dùng được ngay.
- Mọi lần ghi đều tính lại CRC của page + checksum bảng mục lục và **kiểm tra lại** file vừa ghi.
- Tự sao lưu file gốc trước khi ghi đè.

## Cài đặt & dùng ngay

### Cách 1: Clone về và cài 1 lệnh cho Antigravity, Claude Code & Codex (Khuyên dùng)

```powershell
git clone https://github.com/Thuong180702/nextion-hmitool.git hmitool
cd hmitool
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
```

Script sẽ tự động:
1. Tạo `.venv` riêng và cài đủ thư viện (`Pillow`, `pyserial`, `uiautomation`).
2. Thêm `hmitool` vào `PATH` của user (mở terminal mới là gõ `hmitool` ở mọi nơi).
3. **Tự phát hiện và cài plugin/skill** cho các AI agent đang có trên máy:
   - **Antigravity**: `~/.gemini/config/plugins/hmitool` (gồm `plugin.json`, skill `nextion-hmitool`, rule `AGENTS.md`).
   - **Claude Code**: `~/.claude/skills/nextion-hmitool/SKILL.md`.
   - **Codex**: `~/.codex/skills/nextion-hmitool/SKILL.md`.
4. Chạy `hmitool doctor` để kiểm tra Python, Nextion Editor, `ffmpeg` và cổng COM.

Tuỳ chọn đích cài đặt:
```powershell
# Cài cho tất cả (Antigravity + Claude Code + Codex), kể cả chưa mở app lần đầu:
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -Targets all

# Chỉ cài riêng cho Claude Code và Codex:
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -Targets claude,codex

# Chỉ cài Python CLI, không cài plugin/skill:
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -NoPlugin
```

*(Trên Linux/macOS: `bash ./scripts/install.sh` hoặc `bash ./scripts/install.sh --targets all` / `--targets claude,codex`.)*

### Cách 2: Thêm trực tiếp làm Plugin cho AI Agent

- **Antigravity**: clone thẳng vào `~/.gemini/config/plugins/hmitool` (hoặc `agy plugin install https://github.com/Thuong180702/nextion-hmitool.git`).
- **Claude Code**: repo có sẵn `.claude-plugin/plugin.json` và `skills/nextion-hmitool/SKILL.md` (hoặc copy `skills/nextion-hmitool/` vào `~/.claude/skills/`).
- **Codex**: copy `skills/nextion-hmitool/` vào `~/.codex/skills/`.

### Cách 3: Cài thuần Python CLI (pip / uv)

```powershell
pip install -e .
# hoặc cài trực tiếp từ Git:
pip install git+https://github.com/Thuong180702/nextion-hmitool.git
# hoặc dùng uv:
uv tool install .
```

### Cách 4: Chạy trực tiếp không cần cài PATH

```bat
.\hmitool.bat doctor
.\hmitool.bat info path\to\project.HMI
```

> Sau khi cài, luôn có thể kiểm tra nhanh môi trường trên máy mới bằng `hmitool doctor` (tự động phát hiện `Nextion Editor.exe` qua Registry/ổ đĩa và `ffmpeg`/`ffmpegmaker.exe`).

## Quy trình làm việc

> **Luôn đóng project trong Nextion Editor trước khi `build`** (Editor khoá file khi đang mở).

```bat
hmitool check hmi.HMI              :: 1. (lần đầu / sau khi cập nhật Editor) kiểm tra tool đọc-ghi được file này
hmitool dump  hmi.HMI hmi_src      :: 2. xuất ra thư mục text
::                                    3. sửa hmi_src\pages\*.txt, hmi_src\Program.s
hmitool build hmi_src --dry-run    :: 4. xem trước thay đổi (không ghi)
hmitool build hmi_src              :: 5. ghi đè hmi.HMI (bản cũ lưu ở hmi_src\.backups\)
::                                    6. mở hmi.HMI bằng Nextion Editor → Compile → nạp .tft
```

Nếu sau đó bạn sửa tiếp **trong Nextion Editor** và lưu, file text sẽ bị cũ; `build` sẽ từ chối
và nhắc bạn chạy lại `hmitool dump hmi.HMI hmi_src --force` (hoặc `build --force` để ghi đè
bằng nội dung text).

Thư mục dự án:

```
hmi_src/
  project.json        đường dẫn file HMI gốc, mã băm, danh sách page
  Program.s           code toàn cục (Program.s trong Editor)
  pages/page0.txt     mỗi page một file
  .backups/           các bản sao lưu tự động
```

## Cú pháp file page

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
    font     = 0              # 0.zi, cao 16px
    pco      = rgb(0,200,80)  # màu chữ
    xcen     = 1              # căn giữa
    txt      = "RUNNING"
    txt_maxl = 20
    event codesdown {}
}
```

Quy tắc:

| Muốn | Làm |
|---|---|
| Đổi chữ, vị trí, màu, font… | sửa giá trị sau dấu `=` |
| Màu | số RGB565 như trong Editor (`65535`) hoặc `rgb(r,g,b)` |
| Chuỗi | trong ngoặc kép, escape kiểu JSON: `"dòng 1\r\ndòng 2"`, `"\"trích\""` |
| Dữ liệu thô | `hex:0a0b0c` |
| Chú thích | sau dấu `#` (chú thích do tool sinh ra chỉ để đọc, sửa/xoá thoải mái) |
| Code sự kiện | trong `event TÊN { ... }`, **mỗi dòng thụt lề đúng 8 dấu cách**, đóng bằng `    }` |
| Thêm component | chép nguyên một khối cùng loại rồi đổi tên; hoặc viết `component t5 : t0 {` rồi chỉ ghi các thuộc tính muốn khác mẫu `t0` (mẫu có thể ở page khác: `: page1.b0`) |
| Xoá component | xoá cả khối |
| Đổi thứ tự / id | đổi thứ tự khối — id = thứ tự khối (page luôn là id 0) |
| Đổi tên | sửa tên ở dòng `component TÊN {` (tối đa 14 ký tự: chữ, số, `_`) |

- `id`, `endx`, `endy` do tool tự tính, không cần (và không nên) ghi.
- Thuộc tính không ghi trong khối = giữ nguyên giá trị cũ (hoặc của mẫu với component mới).
- Component mới **không** kế thừa code sự kiện của mẫu.
- Nếu `txt` dài hơn `txt_maxl`, tool tự tăng `txt_maxl` và cảnh báo.
- Lỗi luôn báo kèm `tên_file:số_dòng`.
- `build` cảnh báo khi code sự kiện dùng `tên.thuộc_tính` mà page không có component `tên`
  (lỗi "Invalid Variables" của Editor) — nhớ sửa code khi xoá/đổi tên component.

## Các lệnh

| Lệnh | Tác dụng |
|---|---|
| `hmitool doctor [--json]` | kiểm tra môi trường: Python, thư viện, Nextion Editor (tự động tìm), `ffmpeg`, cổng COM |
| `hmitool info FILE.HMI` | model màn hình, phiên bản Editor, encoding, danh sách page/component/font/ảnh/video/audio |
| `hmitool check FILE.HMI` | kiểm tra checksum + thử dump→build xem có giữ nguyên từng byte không |
| `hmitool dump FILE.HMI THƯ_MỤC [--force] [--encoding utf-8]` | xuất ra text, font (.zi), ảnh (PNG), video và audio (.wav) |
| `hmitool build THƯ_MỤC [-o KHÁC.HMI] [--dry-run] [--force] [--no-backup]` | ghi text, thêm/xoá page và tự động nạp font, ảnh, video, audio vào HMI |
| `hmitool set FILE.HMI page0.t0.txt="Xin chao" page0.t0.x=10 page0.bco=0` | sửa nhanh vài thuộc tính, không cần dump |
| `hmitool preview THƯ_MỤC_hoặc_FILE.HMI [-o preview.html]` | tạo trang HTML xem trước bố cục |
| `hmitool font-gen FONT -s 24,32,40 [-o THƯ_MỤC]` | tự tạo font .zi từ font hệ thống (vd 'arial') hoặc file .ttf/.otf |
| `hmitool video-conv VIDEO_IN -o VIDEO_OUT.video` | chuyển đổi MP4/AVI sang định dạng .video cho màn hình Nextion |
| `hmitool audio-conv AUDIO_IN -o AUDIO_OUT.wav` | chuyển đổi MP3/WAV/M4A sang định dạng chuẩn Nextion WAV (PCM 16-bit) |
| `hmitool pic-conv IMG_IN [-o OUT.xi] [--direction 0\|90\|180\|270] [--format xi\|jpg]` | thay thế PictureBox: chuyển ảnh (hoặc hàng loạt cả thư mục) sang `.xi` hoặc Baseline `.jpg` cho `ExPicture` |
| `hmitool gmov-conv INPUT... -o OUT.gmov [--fps 10] [--delay MS]` | thay thế GmovMaker: tạo hoạt ảnh `.gmov` từ GIF, thư mục ảnh, danh sách ảnh hoặc video |
| `hmitool upload PORT [FILE.tft] [--baud 921600]` | nạp trực tiếp file firmware .tft vào màn hình qua cổng COM (UART) |
| `hmitool compile MỤC_TIÊU [-o FILE.tft] [--upload PORT]` | tự động biên dịch project text hoặc file .HMI thành firmware .tft (và nạp thẳng nếu có --upload) |

## Quản lý Page và Component từ Code

### 1. Thêm / Xoá Page trực tiếp bằng file text
- **Thêm page mới**: Chỉ cần tạo thêm file `src/pages/page1.txt` (hoặc `pageN.txt`), bắt đầu bằng khối `page page1 { ... }`. Khi chạy `hmitool build`, tool sẽ tự động cấp phát `1.pa` và chèn vào HMI mà **không cần mở Nextion Editor**.
- **Xoá page**: Chỉ cần xoá file `.txt` tương ứng trong thư mục `pages/` (hoặc bỏ khỏi `project.json`) rồi chạy `build`.

### 2. Tạo Component từ số 0 (Không cần template)
`hmitool` tích hợp sẵn nguyên mẫu (prototype) của **tất cả 30 loại component** của Nextion dòng Intelligent:
- Có thể dùng từ khóa loại component trực tiếp:
  ```text
  button btnStart {
      x   = 100
      y   = 80
      w   = 120
      h   = 40
      txt = "START"
  }

  gauge zSpeed {
      x   = 250
      y   = 50
      w   = 120
      h   = 120
      val = 60
  }

  slider hVolume {
      x   = 100
      y   = 150
      w   = 200
      h   = 30
      val = 50
  }
  ```
- Hoặc dùng cú pháp kế thừa loại: `component b1 : button { ... }`, `component z1 : gauge { ... }`.
- Các loại hỗ trợ: `text`, `button`, `gauge`, `waveform`, `slider`, `timer`, `variable`, `dualstatebutton`, `checkbox`, `radio`, `progress`, `picture`, `crop`, `hotspot`, `touchcap`, `number`, `scrolltext`, `data_record`, `file_browser`, `qrcode`, `videobox`, `audio`, `switch`, `combobox`, `pie`, `custom`, `slider_custom`, `text_select`, `ex_picture`.

## Quản lý Font, Ảnh, Video và Audio tự động

`hmitool` cho phép tự động hoá hoàn toàn việc tạo và thêm tài nguyên vào Nextion HMI:

### 1. Tự động tạo và thêm Font (.zi)
- **Tự sinh file .zi từ font hệ thống / TTF**:
  ```bat
  hmitool font-gen arial -s 24,32,40 -o src\fonts
  ```
  Hỗ trợ thuật toán nén Dynamic Programming RLE chuẩn Nextion (chế độ 3-bit anti-aliasing siêu mịn hoặc 1-bit monochrome).
- **Tự động nhúng font vào HMI**:
  Chỉ cần thả các file `.zi` vào thư mục `src\fonts\` (vd `0_Sans.zi`, `1_Title.zi`), hoặc khai báo trong `project.json`.

### 2. Tự động thêm Hình ảnh (.png, .jpg)
- Chỉ cần thả ảnh vào thư mục `src\images\` (đặt tên theo ID ví dụ: `0_logo.png`, `1_arrow.png`...) hoặc khai báo trong `project.json`.
- Khi `build`, tool tự động tạo cả 2 entry: `<id>.is` (ảnh gốc) và `<id>.i` (dữ liệu RGB565) nạp trực tiếp vào HMI.

### 3. Tự động chuyển đổi & thêm Video (.mp4 -> .video / .v)
- **Chuyển đổi thủ công**:
  ```bat
  hmitool video-conv intro.mp4 -o intro.video --width 800 --height 480 --fps 15
  ```
- **Tự động chuyển đổi khi build**:
  Thả file video vào `src\videos\` (vd `0_intro.mp4`, `4_bg.mp4`). Tool tự nhận diện độ phân giải màn hình, gọi `ffmpeg` chuyển sang chuẩn Motion-JPEG Nextion và nhúng vào HMI dưới dạng `<id>.v`.

### 4. Tự động chuyển đổi & thêm Âm thanh Audio (.mp3, .wav -> .w)
- **Chuyển đổi thủ công**:
  ```bat
  hmitool audio-conv sound.mp3 -o sound.wav --rate 16000
  ```
- **Tự động chuyển đổi khi build**:
  Thả file âm thanh (`.wav`, `.mp3`, `.m4a`, `.ogg`) vào `src\audio\` (vd `0_beep.wav`, `1_alert.mp3`). Tool tự động convert sang chuẩn 16-bit PCM WAV tương thích Nextion Intelligent và nhúng vào HMI dưới dạng `<id>.w`.

### 5. Thay thế PictureBox — Xuất ảnh ngoài `.xi` / `.jpg` cho `ExPicture` (`pic-conv`)
- **Chuyển 1 ảnh hoặc hàng loạt cả thư mục ảnh** (chạy hoàn toàn bằng Python, không mở UI):
  ```bat
  hmitool pic-conv logo.png -o sd0\logo.xi --width 200 --height 120 --direction 0
  hmitool pic-conv raw_images\ -o sd0\ --format xi
  hmitool pic-conv photo.png -o sd0\photo.jpg --format jpg --quality 85
  ```

### 6. Thay thế GmovMaker — Tạo hoạt ảnh `.gmov` (`gmov-conv`)
- **Tạo file `.gmov` từ GIF động, thư mục chứa các frame ảnh, danh sách ảnh hoặc video**:
  ```bat
  hmitool gmov-conv loading.gif -o loading.gmov --width 128 --height 128
  hmitool gmov-conv frames_dir\ -o anim.gmov --fps 12
  ```
- **Tự động nhúng vào HMI khi `build`**:
  Thả file `.gmov`, `.gif`, hoặc thư mục ảnh (vd `src\gmov\0_loading.gif`, `src\gmov\1_spinner\`) — khi chạy `hmitool build`, tool tự chuyển đổi sang `.gmov` và đóng gói thành `<id>.v` trong `.HMI`.

## Nạp Firmware trực tiếp qua COM / UART (`upload`)

Không cần phải chép file `.tft` vào thẻ nhớ SD hay mở Nextion Editor để nạp!
- Xem danh sách cổng COM:
  ```bat
  hmitool upload list
  ```
- Nạp firmware với tốc độ cao (hỗ trợ chuyển baud rate lên đến 921600):
  ```bat
  hmitool upload COM3 output.tft --baud 921600
  ```
  Tool sẽ tự động gửi lệnh bắt tay `connect`, thiết lập giao thức `whmi-wri`, đàm phán baud rate và truyền firmware dạng gói 4096 byte kèm thanh tiến trình trực quan.

## Biên dịch Firmware tự động sang file .tft (`compile`)

Tự động build dự án text sang `.HMI`, điều khiển Nextion Editor xuất file `.tft` và có tuỳ chọn nạp thẳng vào màn hình. Mặc định chạy ở **chế độ ngầm (chế độ ẩn hoàn toàn, không hiển thị cửa sổ Nextion)**:

- **Biên dịch ngầm ra file .tft**:
  ```bat
  hmitool compile src/ -o output.tft
  ```
- **Biên dịch và nạp thẳng vào màn hình qua cổng COM (1 bước duy nhất)**:
  ```bat
  hmitool compile src/ -o output.tft --upload COM3 --baud 115200
  ```
- **Nếu muốn xem giao diện Nextion khi biên dịch (debug)**:
  ```bat
  hmitool compile src/ -o output.tft --gui
  ```

## Lưu ý & Tương thích

- Đã kiểm tra đọc/ghi giữ nguyên từng byte với **cả 30 loại** trong Toolbox của dòng Intelligent (Text … ExPicture).
- Thuộc tính dạng chuỗi (`path` của Combo Box / Text Select, `dir`/`format` của Data Record, `dir`/`filter` của File Browser) hiện dạng `"..."`; các giới hạn `txt_maxl`, `path_m`, `dir_m`, `filter_m`… tự tăng khi chuỗi dài hơn.
- Định dạng .HMI không có tài liệu chính thức. Tool đã được kiểm chứng với Nextion Editor 1.61 và 1.68.1; sau mỗi lần cập nhật Editor hãy chạy `hmitool check` trước.

## An toàn

- `build`/`set` ghi ra file tạm rồi mới thay thế, tự sao lưu bản cũ, sau đó mở lại file vừa ghi và
  kiểm tra lại toàn bộ CRC.
- Vùng dữ liệu luôn được sắp xếp lại đúng kiểu Nextion Editor: mỗi mục một khối, liền nhau, không
  lỗ hổng, kết thúc đúng cuối file. Editor cấp chỗ cho tài nguyên mới (font, ảnh…) ngay sau mục cuối
  cùng của bảng mục lục, nên bố cục khác đi sẽ khiến Editor **ghi đè** dữ liệu.
- **hmitool 1.0.x** ghi page mới vào cuối file mà không sắp xếp lại → sau đó thêm font/ảnh trong Editor
  sẽ làm hỏng page (lỗi compile kiểu `Invalid Variables: &&&&??`). Với file từng được ghi bằng bản cũ,
  chạy `hmitool repair FILE.HMI` (lệnh `check`/`info` sẽ báo nếu cần). Page đã bị ghi đè thì phải build
  lại từ file text.
- `component TÊN : MẪU {` chỉ dùng mẫu khi TÊN chưa có trong file; component đã có giữ nguyên dữ liệu của nó.

## Kiểm thử

```powershell
python -m unittest discover -s tests -v
```

## Ghi công

- Thuật toán CRC page và checksum bảng mục lục: dịch ngược từ `achmi.dll` bởi
  [eseverson/nextion-hmi](https://github.com/eseverson/nextion-hmi) (MIT).
- Cấu trúc page/component và bảng model: [MMMZZZZ/Nextion2Text](https://github.com/MMMZZZZ/Nextion2Text) (MPL-2.0).
- Bảng encoding: `sim/font.py` của eseverson/nextion-hmi.

Công cụ độc lập, không liên quan tới Nextion/ITEAD.
