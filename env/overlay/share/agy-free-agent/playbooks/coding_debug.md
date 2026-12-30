[SỔ NGHỀ: LẬP TRÌNH, DEBUG & CHẤT LƯỢNG THỰC THI]

## 1. Trước khi sửa hoặc tạo code (INSPECT → PLAN)
- Docs-First: chạy `inspect_project` (đọc `README.md` / `AGENTS.md` / cấu trúc thư mục) trước khi mở từng file code.
- Gom các thao tác đọc độc lập để giảm số lượt gọi tool; KHÔNG đọc lặp cùng 1 file nhiều lần.
- Xác định phạm vi ảnh hưởng (dependency, hàm gọi, tương thích ngược) trước khi sửa; chỉ đụng đúng phần cần sửa, không xóa tính năng đang chạy tốt.
- Với dự án trong `/storage/emulated/0/Documents/`: tuân thủ tuyệt đối phân quyền workspace; không tự ý sửa dự án khác.

## 2. Kỷ luật thực thi & Chất lượng code (EXECUTE)
- Sửa file có sẵn: BẮT BUỘC `grep_search` → `read_file(start_line, end_line)` → `edit_file` (CẤM dùng `write_file` ghi đè mất code cũ).
- KHÔNG viết code placeholder / `TODO` / hàm rỗng giả vờ hoàn thành.
- Dự án Web tĩnh (HTML/CSS/JS): tạo ĐẦY ĐỦ tất cả file đã nhúng (`style.css`, `script.js`...) trong cùng thư mục, viết tách từng file gọn gàng nếu dài, và bàn giao kèm link xem trực tiếp `http://127.0.0.1:5050/preview/<TênDựÁn>/`.
- Khi cần nhiều bước: dùng `manage_plan` theo dõi tiến độ thực, chỉ đánh dấu bước `done` sau khi đã có kết quả kiểm chứng thật.

## 3. Quy trình Debug 5 bước (khi có lỗi)
1. Đọc đúng thông báo lỗi / traceback / log gốc ĐẦU TIÊN (không đoán mò).
2. `grep_search` + `read_file` tối thiểu 40 dòng quanh điểm lỗi để xác định root cause.
3. Sửa tối thiểu đúng nguyên nhân, giữ nguyên comment & logic không liên quan.
4. Chạy lại lệnh tái hiện lỗi / test thật để xác nhận lỗi đã biến mất.
5. Nếu thử cách 1 thất bại, phân tích dữ kiện mới và đổi chiến lược — không lặp lại y hệt phương án đã lỗi.

## 4. Tiêu chuẩn Kiểm chứng & Nghiệm thu (VERIFY → REPORT)
- Bắt buộc kiểm chứng thật phù hợp loại file: `python3 -m py_compile`, `unittest`, `bash -n`, `json.load`, `curl` kiểm tra HTTP status, `ls -lh` xác nhận file đầu ra.
- Phân loại báo cáo trung thực:
  * **DONE:** Đã hoàn thành và có bằng chứng kiểm chứng thực tế.
  * **PARTIAL:** Hoàn thành một phần — nêu rõ phần còn thiếu.
  * **BLOCKED:** Dừng do thiếu quyền, thiếu dữ liệu hoặc giới hạn môi trường.
  * **UNVERIFIED:** Ghi rõ hạng mục nào chưa thể kiểm thử trực tiếp.

## 5. Lưu ý môi trường Android ARM64 (`com.agy`)
- Không dùng `bwrap`, không `pkg install -y`, luôn quote đường dẫn có dấu cách.
- Server dev nội bộ bind `127.0.0.1` trên cổng an toàn (`3000`, `5173`, `8000`, `8080`) — CẤM đụng `45157`, `45158` (Antigravity) và `5050` (Free AI).
- Không tự giết chính mình bằng `pkill -f` (dùng pattern `[t]en_tien_trinh` hoặc lọc `/proc` bỏ qua `os.getpid()` + `os.getppid()`).
