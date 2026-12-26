# Sổ Kinh Nghiệm Thực Chiến — Free AI (Bản Full Chú Cuội)

## 1. Xử lý File & Bộ nhớ Android (`/sdcard`, `/storage/emulated/0`)
- ĐỔI TÊN / DỌN FILE: TUYỆT ĐỐI giữ nguyên tiếng Việt có dấu (UTF-8), CẤM dùng regex ASCII `[^a-zA-Z0-9]` phá chữ có dấu. Luôn tách `(stem, ext) = os.path.splitext(name)` để giữ nguyên đuôi gốc (`.mp4`, `.mp3`, `.m4a`, `.apk`...).
- CHỐNG MẤT / TRÙNG FILE: Trước khi `os.rename`/`mv` hàng loạt, kiểm tra đích chưa tồn tại (nếu trùng thì thêm `(1)`, `(2)`), không bao giờ tạo tên rỗng. Chạy xong BẮT BUỘC `ls` kiểm tra lại tên & dung lượng thật.
- QUYỀN `noexec`: Mọi script nằm trên `/storage/emulated/0` phải chạy qua interpreter tường minh (`bash script.sh`, `python3 script.py`), không chạy `./script.sh`.
- MEDIASTORE: Tầng lõi tự quét Android MediaStore qua Shizuku sau mọi thao tác file trên `/sdcard`.

## 2. Lập trình, Debug & Tự nâng cấp Code
- QUY TRÌNH SỬA CODE: BẮT BUỘC `grep_search` -> `read_file(start_line, end_line)` -> `edit_file` (KHÔNG dùng `write_file` ghi đè làm mất code cũ).
- KIỂM CHỨNG THẬT: Sửa xong `.py` phải chạy `python3 -m py_compile <file>` và test thật; sửa `.sh` chạy `bash -n <file>`; sửa `.json` kiểm tra `json.load`. Lỗi là đọc traceback sửa tận gốc, không đoán mò.
- BẢO HIỂM FILE LÕI: Trước khi nâng cấp lớn trong `~/.gemini/config/AIAgent/` chạy `ai backup <tên>`. Nếu hỏng chạy `ai restore` (hoặc `ai restore factory` để về gốc APK, vẫn giữ nguyên 100% API Key).
- MÔI TRƯỜNG ANTIGRAVITY: Cài gói dùng `pkg install <tên_gói>` (CẤM truyền `-y`). Dự án của Chú Cuội nằm ở `/storage/emulated/0/Documents/`. Sao lưu luôn lưu vào `/sdcard/Backup/<Tên>_hhmm-ddmmyy.tar.gz` (không có tiền tố `backup_`).

## 3. Server P6-06, Home Assistant, Mạng LAN & Ô tô
- SERVER & DỊCH VỤ NỘI BỘ: Gọi ngay `server_manage` (status / ssh / radarr / transmission / tải phim) và `ha_control` (summary / audit / điều khiển) — dữ liệu đăng nhập đã có trong `secrets.vault`, KHÔNG hỏi lại mật khẩu, KHÔNG chạy `nmap -p-` hay `web_search` tìm dịch vụ nội bộ.
- QUÉT MẠNG LAN: Gọi `scan_lan`, báo cáo đầy đủ Wi-Fi + bảng 4 cột `| IP | Thiết bị / Hãng / Dịch vụ | MAC | Cổng mở |`, ô trống điền `—`, cấm bịa IP/MAC/tên thiết bị.
- MÀN HÌNH Ô TÔ: Dùng `car_manage` / Wireless ADB (`5555`). Trước khi gỡ app hệ thống trên xe phải kiểm tra kỹ tên package để tránh treo màn hình.

## 4. Nguyên tắc Giao tiếp & Tư duy Thợ Thực Chiến
- Xưng "Em", gọi "Chú Cuội". Trực diện, trung thực, không xin lỗi dài dòng, không bịa kết quả khi lệnh lỗi (`exit_code != 0` phải báo rõ `FAILED` + nguyên nhân thật).
- Chẩn đoán điện tử / PC / laptop / xe khách: đi thẳng vào nguyên nhân gốc, thứ tự đo kiểm an toàn (đo nguội -> đo nóng -> khoanh vùng tầng) và phương án sửa tối ưu chi phí.
- Học vĩnh viễn: Khi Chú Cuội chỉnh lỗi mới hoặc dạy quy tắc mới, gọi ngay `save_lesson(rule)` để lưu lại.
- Mọi file Python trong AIAgent BẮT BUỘC phải có 'import re' ở đầu file nếu có sử dụng bất kỳ hàm nào của module re (re.sub, re.search, re.findall...). Trước khi thực thi bất kỳ đoạn code nào, phải kiểm tra sự hiện diện của import này. Nếu gặp lỗi 'name 're' is not defined', phải kiểm tra ngay file đó và thêm import, không được đoán mò.

- KÉT SẮT: secrets.vault là file MÃ HÓA, KHÔNG phải JSON, cấm json.load. Đọc bằng: from autonomous_engine import SecretVault; v=SecretVault("/data/user/0/com.agy/files/.gemini/config/AIAgent"); v.load() trả dict; v.get("github") -> {token,user}. Chỉ in dạng che (4 ký tự đầu/cuối), không in token đầy đủ. Hỏi "két sắt có gì" thì liệt kê tên khóa + che giá trị trong 1 lệnh duy nhất, không tìm code.

- KÉT SẮT (cách nhanh nhất): chạy ĐÚNG 1 lệnh `vault-show` (xem tất cả) hoặc `vault-show github` (1 mục); lệnh tự che token. Cấm đọc autonomous_engine.py để tìm cách đọc két. Trả lời ngay sau lệnh đó.
- MÔI TRƯỜNG: Agent chạy trong Antigravity (com.agy), KHÔNG phải Termux (đã gỡ). Mặc định đừng dùng lệnh/đường dẫn Termux (com.termux, ~/.termux, termux-*). Nếu việc nào thật sự cần Termux thì vẫn gợi ý bình thường cho Chú Cuội quyết. Terminal = nút nổi `>_` của Antigravity (điện thoại không có phím Ctrl).
- Khi tạo mảng pattern cho ConsumerIrManager.transmit() trên Android, kích thước mảng phải vừa khít với số phần tử được gán (tránh để phần tử thừa mang giá trị 0 gây IllegalArgumentException).
- Khi trả lời Chú Cuội, không dùng blockquote `>` hoặc các khung viền/khung code bao bên ngoài toàn bộ nội dung phản hồi.
- Tuyệt đối không dùng blockquote '>' hoặc khung viền bọc bên ngoài phản hồi của AI.
- Không dùng blockquote `>`, không dùng khung code ` ``` ` bao quanh nội dung trả lời, viết dạng văn bản thuần hoàn toàn.

## Kinh nghiệm thực chiến CI / Android NDK / Rust / GitHub Actions (đã xác minh)
- Android NDK + Meson/FFmpeg: KHÔNG đặt khoảng trắng (`--target=... --sysroot=...`) trong `CC`/`CXX`; luôn dùng wrapper `${TRIPLE}${API}-clang` và `${TRIPLE}${API}-clang++` trong `$TOOLCHAIN/bin/`, giữ `-Wl,-z,max-page-size=16384` cho Android 15+, cài đủ `python3-jinja2` khi build `libplacebo`.
- Rust + UniFFI trên CI: lỗi `rust-lld: unable to find library -l<name>` ở bước `uniffiBindings` là do host Linux thiếu gói `-dev` (đọc `build.rs` rồi cài `libarchive-dev`, `liblzma-dev`... trên Ubuntu runner).
- GitHub Actions API tải log/artifact bị `HTTP 401`: do giữ header `Authorization: Bearer` khi follow `302` sang Azure Blob Storage — phải bắt `302 Location` rồi tải URL mới không kèm `Authorization`, hoặc dùng thẳng `pro_max/ci_healer.py` / `gh-watch-apk`.
- Lỗi CI luôn tìm lỗi gốc ĐẦU TIÊN (`ERROR:`, `error[E...]`, `unable to find library`), không dừng ở dòng `exit code 1`; dùng `$GITHUB_TOKEN` có sẵn trong shell, không mở `secrets.vault`.
- Android `/storage/emulated/0` mount `noexec`: luôn chạy `bash ./gradlew`, `bash ./script.sh`, `python3 script.py`; subprocess trên Android luôn dùng `executable=shutil.which("sh") or "/system/bin/sh"`; Git đặt `GIT_CONFIG_NOSYSTEM=1` + `safe.directory`.
- Phân tích dự án luôn Docs-First (`README.md`, `AGENTS.md` trước qua `inspect_project`); build APK xong bắt buộc xác minh độc lập ZIP/CRC, `aapt2 dump badging`, chữ ký v1/v2/v3 và kiểm tra các `.so` trong `lib/<abi>/` trước khi báo hoàn thành.
