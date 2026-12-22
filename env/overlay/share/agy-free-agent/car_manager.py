import os
import sys
import json
import socket
import subprocess
import concurrent.futures

CAR_DIR = os.path.expanduser("~/AIAgent")
CAR_DEVICE_FILE = os.path.join(CAR_DIR, "car_device.json")
CAR_TOOLS_DIR = os.path.join(CAR_DIR, "car_tools")
SCREENSHOTS_DIR = os.path.join(CAR_DIR, "screenshots")

os.makedirs(CAR_TOOLS_DIR, exist_ok=True)
os.makedirs(SCREENSHOTS_DIR, exist_ok=True)

def get_car_target():
    if os.path.exists(CAR_DEVICE_FILE):
        try:
            with open(CAR_DEVICE_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                return d.get("ip")
        except Exception:
            pass
    return None

def set_car_target(ip):
    if ":" not in ip:
        ip = f"{ip}:5555"
    os.makedirs(CAR_DIR, exist_ok=True)
    with open(CAR_DEVICE_FILE, "w", encoding="utf-8") as f:
        json.dump({"ip": ip}, f, indent=2)
    return ip

def get_candidate_subnets():
    subnets = ["192.168.43", "192.168.1"]  # 192.168.43 là dải Hotspot Android mặc định, 192.168.1 là Wi-Fi nhà
    try:
        res = subprocess.run(["ip", "route"], capture_output=True, text=True, timeout=2)
        for line in res.stdout.splitlines():
            parts = line.split()
            if len(parts) > 0 and "/" in parts[0]:
                net = parts[0].split("/")[0]
                octets = net.split(".")
                if len(octets) >= 3 and octets[0] in ("192", "172", "10"):
                    prefix = ".".join(octets[:3])
                    if prefix not in subnets:
                        subnets.insert(0, prefix)
    except Exception:
        pass
    return subnets

def scan_car_devices():
    found = []

    # 1. Ưu tiên 1: Quét bảng ARP và ip neigh (Khi điện thoại phát Hotspot, xe kết nối vào sẽ hiện ngay lập tức!)
    arp_ips = set()
    try:
        if os.path.exists("/proc/net/arp"):
            with open("/proc/net/arp", "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    parts = line.split()
                    if parts and parts[0] != "IP" and "." in parts[0]:
                        arp_ips.add(parts[0])
    except Exception:
        pass

    try:
        res = subprocess.run(["ip", "neigh"], capture_output=True, text=True, timeout=2)
        for line in res.stdout.splitlines():
            parts = line.split()
            if parts and "." in parts[0]:
                arp_ips.add(parts[0])
    except Exception:
        pass

    def check_ip(ip):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.35)
            if s.connect_ex((ip, 5555)) == 0:
                return ip
        return None

    # Kiểm tra nhanh các thiết bị đang kết nối vào Hotspot/Wi-Fi (mất < 0.1 giây)
    for ip in arp_ips:
        if check_ip(ip):
            found.append(f"{ip}:5555")

    if found:
        return found

    # 2. Ưu tiên 2: Quét dải Hotspot (192.168.43.x) và dải Wi-Fi (192.168.1.x)
    subnets = get_candidate_subnets()
    scan_list = []
    for subnet in subnets:
        for i in range(1, 255):
            scan_list.append(f"{subnet}.{i}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=60) as ex:
        results = ex.map(check_ip, scan_list)
        for r in results:
            if r:
                found.append(f"{r}:5555")
    return found

def run_adb(args, target=None, timeout=180):
    if not target:
        target = get_car_target()
    cmd = ["adb"]
    if target:
        cmd += ["-s", target]
    cmd += args
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return res.returncode, res.stdout.strip(), res.stderr.strip()
    except subprocess.TimeoutExpired:
        return -1, "", f"Timeout {timeout}s"
    except Exception as e:
        return -1, "", str(e)

def handle_car_action(action, ip=None, apk_name=None, density=None):
    target = ip or get_car_target()
    if ip:
        target = set_car_target(ip)

    if action == "scan":
        devices = scan_car_devices()
        if devices:
            target = set_car_target(devices[0])
            code, out, err = run_adb(["connect", target])
            return {
                "status": "success",
                "message": f"Tìm thấy màn hình ô tô tại {target} và đã kết nối thành công!",
                "devices_found": devices,
                "active_target": target
            }
        else:
            return {
                "status": "not_found",
                "message": "Chưa tìm thấy thiết bị mở cổng 5555. Hãy đảm bảo màn hình xe đã kết nối vào Hotspot hoặc Wi-Fi của điện thoại và app WiFi ADB trên xe đã bấm BẬT (ON)."
            }

    elif action == "connect":
        if not target:
            return {"status": "error", "message": "Vui lòng cung cấp địa chỉ IP màn hình ô tô (ví dụ: 192.168.1.xxx:5555)"}
        target = set_car_target(target)
        code, out, err = run_adb(["connect", target])
        time_check, devices_out, _ = run_adb(["devices"])
        connected = target in devices_out
        if connected:
            return {"status": "success", "message": f"Đã kết nối thành công với màn hình ô tô tại {target}", "target": target}
        else:
            return {"status": "failed", "message": f"Không thể kết nối tới {target}. Kết quả: {out or err}"}

    elif action == "status":
        if not target:
            return {"status": "error", "message": "Chưa có thiết bị ô tô nào được kết nối. Hãy quét hoặc nhập IP trước."}
        _, model, _ = run_adb(["shell", "getprop ro.product.model"], target)
        _, brand, _ = run_adb(["shell", "getprop ro.product.brand"], target)
        _, ver, _ = run_adb(["shell", "getprop ro.build.version.release"], target)
        _, mem, _ = run_adb(["shell", "free -m | grep -i mem"], target)
        _, wm_size, _ = run_adb(["shell", "wm size"], target)
        _, wm_density, _ = run_adb(["shell", "wm density"], target)
        return {
            "status": "connected",
            "target": target,
            "device_model": model,
            "brand": brand,
            "android_version": ver,
            "screen_size": wm_size,
            "screen_density": wm_density,
            "memory": mem
        }

    elif action == "debloat":
        if not target:
            return {"status": "error", "message": "Chưa kết nối màn hình ô tô."}
        # 1. Trim caches
        run_adb(["shell", "pm trim-caches 200M"], target)
        # 2. Kill background tasks
        run_adb(["shell", "am kill-all"], target)
        # 3. Clean local temp
        run_adb(["shell", "rm -rf /data/local/tmp/* 2>/dev/null"], target)
        # 4. Read memory after debloat
        _, mem_after, _ = run_adb(["shell", "free -m | grep -i mem"], target)
        return {
            "status": "success",
            "message": "Đã dọn dẹp bộ nhớ đệm (Cache), giải phóng tiến trình ngầm và dọn rác thành công trên màn hình xe!",
            "memory_after": mem_after
        }

    elif action == "install_launcher":
        if not target:
            return {"status": "error", "message": "Chưa kết nối màn hình ô tô."}
        apk_target_name = apk_name or "CuoiCarLauncher.apk"
        apk_path = os.path.join(CAR_TOOLS_DIR, apk_target_name)
        if not os.path.exists(apk_path):
            return {"status": "error", "message": f"Không tìm thấy file APK {apk_target_name} trong thư mục car_tools."}

        code, out, err = run_adb(["install", "-r", "-g", apk_path], target)
        if "Success" in out or code == 0:
            # Grant critical permissions
            if "Cuoi" in apk_target_name or "cuoi" in apk_target_name:
                pkg_name = "com.cuoi.carlauncher"
            elif "AutoOS" in apk_target_name:
                pkg_name = "com.mertcicen.autooslauncher"
            else:
                pkg_name = "com.telenav.launcher"

            run_adb(["shell", f"appops set {pkg_name} SYSTEM_ALERT_WINDOW allow"], target)
            run_adb(["shell", f"pm grant {pkg_name} android.permission.WRITE_SECURE_SETTINGS 2>/dev/null"], target)
            run_adb(["shell", f"appops set {pkg_name} GET_USAGE_STATS allow"], target)
            # Launch app
            run_adb(["shell", f"monkey -p {pkg_name} -c android.intent.category.LAUNCHER 1"], target)
            return {
                "status": "success",
                "message": f"Đã cài đặt thành công {apk_target_name} lên màn hình ô tô và cấp đủ quyền hệ thống cao nhất!",
                "package": pkg_name
            }
        else:
            return {"status": "failed", "message": f"Cài đặt thất bại: {out or err}"}

    elif action == "set_density":
        if not target:
            return {"status": "error", "message": "Chưa kết nối màn hình ô tô."}
        dens = density or 180
        run_adb(["shell", f"wm density {dens}"], target)
        _, cur, _ = run_adb(["shell", "wm density"], target)
        return {"status": "success", "message": f"Đã đặt lại mật độ điểm ảnh màn hình xe: {cur}"}

    elif action == "screenshot":
        if not target:
            return {"status": "error", "message": "Chưa kết nối màn hình ô tô."}
        ss_path = os.path.join(SCREENSHOTS_DIR, "car_screen.png")
        try:
            with open(ss_path, "wb") as f:
                subprocess.run(["adb", "-s", target, "exec-out", "screencap", "-p"], stdout=f, timeout=15)
            if os.path.exists(ss_path) and os.path.getsize(ss_path) > 1000:
                return {"status": "success", "message": "Đã chụp ảnh màn hình xe thành công!", "path": ss_path}
            else:
                return {"status": "failed", "message": "Chụp màn hình không thành công."}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    return {"status": "error", "message": f"Hành động không hợp lệ: {action}"}
