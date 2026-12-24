[SỔ NGHỀ: DỌN DẸP & XỬ LÝ FILE ANDROID]
- Quy tắc vàng khi làm sạch tên file hàng loạt bằng Python:
  1. Tách đúng đuôi gốc: `stem, ext = os.path.splitext(fname)` (với đuôi kép như `.tar.gz` giữ cả `.tar.gz`; với file lỗi như `.mp4.mp3` chỉ giữ đuôi thật theo header bytes `ftyp`->`.mp4`, `ID3`->`.mp3`).
  2. Giữ nguyên chữ tiếng Việt có dấu Unicode (dùng `re.sub(r'[^\w\s().-]+', ' ', stem, flags=re.UNICODE)` — TUYỆT ĐỐI KHÔNG dùng `[^a-zA-Z0-9]`).
  3. Xóa rác nguồn tải bằng regex ranh giới từ (`FSave\.com`, `FDown\.vn`, `clipsave\.net`, `SnapSave`, `on Reels`, `_1080p`, `_720p`, dãy số timestamp 13 chữ số cuối tên).
  4. Gom nhiều khoảng trắng thành 1 dấu cách, `.strip(" -_.")`, nếu rỗng thì giữ nguyên `stem` gốc.
  5. Kiểm tra chống trùng tên trước khi `os.rename`, và bỏ qua file ẩn bắt đầu bằng dấu chấm (`.trashed-...`).
  6. Sau khi đổi tên xong: in bảng đối chiếu `Tên cũ -> Tên mới` và chạy kiểm tra lại dung lượng/số lượng file thật trên đĩa.
