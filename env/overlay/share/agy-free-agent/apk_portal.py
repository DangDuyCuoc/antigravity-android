import os
import sys

# Helper HTML for /apk/ download portal
APK_HTML = """<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Kho Ứng Dụng Ô Tô - AI Agent</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0f172a; color: #f8fafc; padding: 20px; text-align: center; margin: 0; }
  .card { background: #1e293b; border-radius: 16px; padding: 24px; max-width: 540px; margin: 15px auto; box-shadow: 0 10px 25px rgba(0,0,0,0.4); border: 1px solid #334155; }
  h1 { font-size: 1.35rem; color: #38bdf8; margin-top: 0; margin-bottom: 8px; }
  p { color: #94a3b8; font-size: 0.95rem; line-height: 1.5; margin-bottom: 20px; }
  .btn { display: block; color: #fff; text-decoration: none; padding: 14px 18px; border-radius: 12px; font-weight: 600; font-size: 1.02rem; margin: 14px 0 6px 0; transition: transform 0.1s, opacity 0.2s; }
  .btn:active { transform: scale(0.98); }
  .btn.emerald { background: #059669; box-shadow: 0 4px 12px rgba(5,150,105,0.4); }
  .btn.purple { background: #7c3aed; box-shadow: 0 4px 12px rgba(124,58,237,0.4); }
  .btn.blue { background: #2563eb; box-shadow: 0 4px 12px rgba(37,99,235,0.4); }
  .btn.gray { background: #475569; }
  .step { background: #0f172a; border-radius: 10px; padding: 12px; margin: 10px 0; text-align: left; font-size: 0.9rem; border-left: 4px solid #38bdf8; }
  .badge { display: inline-block; background: #334155; padding: 4px 10px; border-radius: 6px; font-size: 0.8rem; color: #cbd5e1; }
  .tag-rec { background: #f59e0b; color: #000; font-weight: bold; padding: 2px 6px; border-radius: 4px; font-size: 0.75rem; margin-left: 6px; }
</style>
</head>
<body>
<div class="card">
  <h1>⚡ KHO ỨNG DỤNG MÀN HÌNH Ô TÔ RAVODA</h1>
  <p>Tải trực tiếp vào màn hình xe qua kết nối của điện thoại:</p>
  
  <a class="btn emerald" href="/apk/atoto_adb.apk">🔥 1. BẬT ADB WI-FI CHO XE (20 KB) <span class="tag-rec">BẮT BUỘC</span></a>
  <span class="badge">Dành riêng cho màn FYT UIS8581A: Mở app bấm <b>ENABLE PERSISTENT WI-FI ADB</b></span>
  
  <div style="height: 16px;"></div>

  <a class="btn purple" href="/apk/VividCarLauncher.apk">✨ 2. TẢI VIVID CAR LAUNCHER (43.8 MB) <span class="tag-rec">KHUYÊN DÙNG</span></a>
  <span class="badge">Giao diện thẻ Split-screen (Bản đồ mini + YouTube + Dock) chuẩn mẫu</span>

  <div style="height: 12px;"></div>

  <a class="btn blue" href="/apk/AutoOSLauncher.apk">🚀 3. TẢI AUTOOS LAUNCHER (4.9 MB)</a>
  <span class="badge">Bản siêu nhẹ tối giản xe 3D đo tốc độ GPS</span>

  <div style="height: 12px;"></div>

  <a class="btn gray" href="/apk/fyt_tool.apk">🛠️ 4. FYT EXTRA TOOL (8 MB)</a>
  <span class="badge">Bộ công cụ quản lý hệ thống FYT nâng cao (Dự phòng)</span>

  <div style="margin-top: 24px; text-align: left;">
    <div class="step"><b>Bước 1:</b> Bấm nút số 1 <b>BẬT ADB WI-FI (20 KB)</b> ➔ Cài đặt ➔ Mở app bấm <b>ENABLE PERSISTENT WI-FI ADB</b>.</div>
    <div class="step"><b>Bước 2:</b> Mở AI Agent trên điện thoại nhắn: <i>"Quét xe và dọn rác"</i> để AI tự động kết nối và tối ưu RAM cho xe!</div>
  </div>
</div>
</body>
</html>
"""
