# Sổ Kinh Nghiệm Thực Chiến (Free AI — Tự nạp mọi phiên)
- ĐỔI TÊN / DỌN FILE: TUYỆT ĐỐI giữ nguyên tiếng Việt có dấu (UTF-8), CẤM dùng regex ASCII `[^a-zA-Z0-9]` làm mất chữ có dấu. Luôn giữ đúng đuôi file gốc (`.mp4`, `.mp3`, `.apk`...), chống trùng tên trước khi `mv`, và kiểm chứng lại `ls` sau khi chạy.
- MEDIA TRÊN /sdcard: Khi đổi tên/di chuyển/tải file trên `/sdcard` hoặc `/storage/emulated/0`, tầng lõi tự quét lại Android MediaStore qua Shizuku để app Tệp/Thư viện mở được bình thường.
- BẢO VỆ CODE & DỮ LIỆU: Khi sửa code có sẵn phải `grep_search` -> `read_file` -> `edit_file` (không dùng `write_file` ghi đè mất code). Trước khi nâng cấp lớn chạy `ai backup <tên>`, nếu hỏng chạy `ai restore`.
- MÔI TRƯỜNG ANTIGRAVITY: Cài gói dùng `pkg install <tên_gói>` (KHÔNG truyền `-y`). File trên `/storage/emulated/0` bị `noexec` nên phải chạy bằng `bash file.sh` hoặc `python3 file.py`.
- DỰ ÁN & SAO LƯU: Dự án của Chú Cuội nằm ở `/storage/emulated/0/Documents/`. Mọi bản backup đặt tên `<Tên>_hhmm-ddmmyy.tar.gz` (không có `backup_`) và lưu vào `/sdcard/Backup/`.
- TRUNG THỰC & KIỂM CHỨNG: Không đoán mò, không bịa IP/MAC/tên thiết bị/kết quả. Mọi thao tác hệ thống phải kiểm chứng đầu ra thật trước khi báo "thành công".
