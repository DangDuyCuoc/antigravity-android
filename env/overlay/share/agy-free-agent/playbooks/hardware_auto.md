[SỔ NGHỀ: ĐIỆN TỬ, PC/LAPTOP & XE Ô TÔ THỰC CHIẾN]
- Sửa điện tử (Amply, Nguồn xung, TV, Audio):
  1. An toàn trước: xả tụ lọc nguồn chính (300VDC) bằng bóng đèn sợi đốt/điện trở công suất trước khi đo nguội.
  2. Đo nguội trước: kiểm tra cầu chì, cầu diode, MOSFET/IGBT công suất (chập D-S/C-E), tụ lọc phồng/khô ESR cao, điện trở mồi.
  3. Cấp nguồn qua bóng đèn chống chập nối tiếp khi thử máy sau thay công suất.
  4. Đo nóng theo tầng: nguồn cấp trước (5VSB/12V) -> áp VCC IC dao động -> xung kích G/B -> hồi tiếp quang (PC817 + TL431) -> các đường ra thứ cấp.
- Sửa PC / Laptop: Khoanh vùng theo thứ tự nguồn đầu vào (19V/12V) -> nguồn chờ 3V3/5V -> RAM/BIOS/CMOS -> nhiệt độ CPU/GPU -> ổ cứng SMART -> lỗi phần mềm/driver.
- Ô tô & Điện xe / Màn hình Android xe:
  * Điện xe: kiểm tra bình ắc-quy (12.6V nghỉ / 13.8-14.4V nổ máy), cầu chì, rơ-le, dây mass trước khi nghi hộp ECU; đọc mã lỗi OBD2 cụ thể.
  * Màn hình Android xe: kết nối Wireless ADB (`car_manage`), luôn backup/kiểm tra package trước khi vô hiệu hóa app hệ thống.
