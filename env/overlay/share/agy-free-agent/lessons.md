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
