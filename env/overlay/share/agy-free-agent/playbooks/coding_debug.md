[SỔ NGHỀ: LẬP TRÌNH, DEBUG & TRIỂN KHAI]
- Quy trình Debug 5 bước bắt buộc (KHÔNG sửa mò):
  1. Đọc đúng thông báo lỗi / traceback / log thật (không đoán nguyên nhân).
  2. Dùng `grep_search` tìm đúng file & dòng gây lỗi, rồi `read_file` đọc tối thiểu 40 dòng quanh điểm lỗi.
  3. Xác định rõ nguyên nhân gốc (root cause) — kiểm tra tác động phụ tới hàm gọi nó.
  4. Dùng `edit_file` sửa tối thiểu, sạch sẽ, giữ nguyên comment/tính năng không liên quan.
  5. Kiểm chứng bằng lệnh thật (`py_compile`, unit test, curl API, kiểm tra HTTP status) rồi mới báo xong.
- Lưu ý môi trường Android ARM64 (`com.agy`):
  * Không dùng `bwrap`, không dùng `pkg install -y`, luôn quote đường dẫn có dấu cách.
  * Server dev nội bộ bind `127.0.0.1` trên cổng an toàn (`3000`, `5173`, `8000`, `8080`) — CẤM đụng cổng `45157`, `45158` (Antigravity) và `5050` (Free AI).
  * Không bao giờ giết chính mình bằng `pkill -f` khi lệnh chứa tên tiến trình; lọc PID qua `/proc` và bỏ qua `os.getpid()` + `os.getppid()`.
