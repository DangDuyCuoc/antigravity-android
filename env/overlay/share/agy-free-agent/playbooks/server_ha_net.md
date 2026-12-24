[SỔ NGHỀ: SERVER P6-06, HOME ASSISTANT & MẠNG LAN]
- P6-06-Server: Luôn dùng `server_manage` (đã tích hợp failover LAN `192.168.1.11` <-> Tailscale `100.91.45.7` từ `secrets.vault`). Khi báo cáo sức khỏe server phải đủ: Uptime, CPU°C, RAM, dung lượng HDD `/home/storage`, container Docker, systemd failed và bảng UP/DOWN từng dịch vụ (AdGuard :3000, FileBrowser :8080, Radarr :7878, Bazarr :6767, Prowlarr :9696, Transmission :9091).
- Tải phim: Ưu tiên công cụ có sẵn trong `server_manage` (tải phim Lồng Tiếng / Thuyết Minh FHD đa nguồn KKPhim -> OPhim -> NguonC về `/home/storage/data/media/movies/` hoặc đẩy qua Radarr/Transmission).
- Home Assistant: Dùng `ha_control` để kiểm tra version, tổng entities, điện năng EVN (W, V, A, kWh) và liệt kê ĐÍCH DANH các entity `unavailable` / automation lỗi (không tóm tắt số lượng chung chung).
- Quét mạng LAN: Dùng `scan_lan`. Nếu không đọc được ARP do Shizuku tắt -> nhắc Chú Cuội bật Shizuku, KHÔNG bịa MAC/hãng.
