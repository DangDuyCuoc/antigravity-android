#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
CI Self-Healer & Independent APK Verifier for Free AI Universal Agent (100% Python stdlib).
- Theo dõi GitHub Actions không đốt LLM quota (polling xác định).
- Tải log đầy đủ của job thất bại (xử lý chuẩn redirect 302 Azure Blob Storage).
- Trích xuất lỗi gốc đầu tiên & phân loại lỗi: tool_or_compiler, environment_or_dependency,
  auth_or_permission, logic_or_test, network_or_quota.
- Tải artifact APK & xác minh độc lập: cấu trúc ZIP/APK, AndroidManifest.xml, classes*.dex,
  chữ ký (v1 META-INF hoặc v2/v3 APK Signing Block), các ABI và thư viện native lib/<abi>/*.so.
"""

import os
import re
import json
import time
import shutil
import struct
import zipfile
import subprocess
import urllib.request
import urllib.error


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_ERROR_CLASSIFIERS = (
    ("auth_or_permission", re.compile(r"(?i)(403 forbidden|401 unauthorized|permission denied|authentication failed|bad credentials|resource not accessible)")),
    ("tool_or_compiler", re.compile(r"(?i)(unknown compiler|no such file or directory.*clang|linker.*failed|undefined reference|cannot find -l|rustc.*error|cargo.*failed|meson\.build:.*error:|cmake error)")),
    ("environment_or_dependency", re.compile(r"(?i)(modulenotfounderror|no module named|pkg-config.*not found|command not found|missing.*ndk|sdk.*not found|could not find)")),
    ("network_or_quota", re.compile(r"(?i)(429 too many requests|rate limit|timed out|connection reset|could not resolve host|503 service unavailable)")),
    ("logic_or_test", re.compile(r"(?i)(assertionerror|test.*failed|failures=|error:.*expected|compilation failed|syntaxerror|typeerror|valueerror)")),
)

_FIRST_ERROR_LINE_RX = re.compile(
    r"(?i)(meson\.build:\d+:\d+:\s*ERROR:|CMake Error|error\[E\d+\]:|fatal error:|##\[error\]|ERROR:\s+|FAILED:|Exception:|Traceback \(most recent call last\):|cannot find -l|undefined reference to)"
)


def classify_ci_error(text):
    """Phân loại lỗi CI thành 1 trong các nhóm: auth_or_permission, tool_or_compiler, environment_or_dependency, network_or_quota, logic_or_test, unknown."""
    s = str(text or "")
    for cat, rx in _ERROR_CLASSIFIERS:
        if rx.search(s):
            return cat
    return "unknown"


def extract_first_root_error(log_text, context_before=5, context_after=25):
    """
    Tìm lỗi ĐẦU TIÊN thực sự gây thất bại trong log CI (bỏ qua dòng tổng kết Process completed with exit code 1).
    Trả dict: {category, first_error_line, line_number, excerpt}.
    """
    lines = str(log_text or "").splitlines()
    hit_idx = -1
    for i, ln in enumerate(lines):
        if "Process completed with exit code" in ln:
            continue
        if _FIRST_ERROR_LINE_RX.search(ln):
            hit_idx = i
            break
    if hit_idx == -1:
        # Fallback: tìm ##[error] hoặc lấy 30 dòng cuối
        for i, ln in enumerate(lines):
            if "##[error]" in ln:
                hit_idx = i
                break
    if hit_idx == -1:
        excerpt = "\n".join(lines[-30:])
        return {
            "category": classify_ci_error(excerpt),
            "first_error_line": lines[-1] if lines else "",
            "line_number": len(lines),
            "excerpt": excerpt,
        }

    lo = max(0, hit_idx - context_before)
    hi = min(len(lines), hit_idx + context_after)
    excerpt = "\n".join(lines[lo:hi])
    return {
        "category": classify_ci_error(excerpt),
        "first_error_line": lines[hit_idx].strip(),
        "line_number": hit_idx + 1,
        "excerpt": excerpt,
    }


def _has_apk_v2_sig_block(apk_path):
    """Kiểm tra APK Signing Block magic 'APK Sig Block 42' (Signature Scheme v2/v3)."""
    try:
        with open(apk_path, "rb") as f:
            data = f.read()
        return b"APK Sig Block 42" in data
    except Exception:
        return False


def verify_apk_artifact(apk_path, expected_so_libs=None):
    """
    Xác minh độc lập file APK thực tế:
    - Tồn tại, đọc được, là ZIP hợp lệ chứa AndroidManifest.xml & classes*.dex.
    - Kiểm tra chữ ký (v1 META-INF/*.RSA|DSA|EC + *.SF hoặc v2/v3 APK Sig Block 42).
    - Liệt kê các ABI & thư viện native (.so) thực sự có bên trong APK.
    - Nếu có aapt/aapt2 hoặc apksigner thì đọc thêm package_name, versionCode, versionName.
    """
    if not apk_path or not os.path.isfile(apk_path):
        return {"valid": False, "error": f"File APK không tồn tại: {apk_path}"}

    size_bytes = os.path.getsize(apk_path)
    if size_bytes < 10240:
        return {"valid": False, "error": f"File APK quá nhỏ ({size_bytes} bytes), có thể bị hỏng."}

    try:
        with zipfile.ZipFile(apk_path, "r") as zf:
            names = zf.namelist()
            bad = zf.testzip()
    except Exception as e:
        return {"valid": False, "error": f"File APK không phải ZIP hợp lệ: {e}"}

    if bad is not None:
        return {"valid": False, "error": f"APK bị lỗi CRC tại entry: {bad}"}

    has_manifest = "AndroidManifest.xml" in names
    dex_files = [n for n in names if re.match(r"^classes\d*\.dex$", n)]
    v1_sig = any(n.startswith("META-INF/") and n.upper().endswith((".RSA", ".DSA", ".EC")) for n in names)
    v2_sig = _has_apk_v2_sig_block(apk_path)

    abis = {}
    for n in names:
        m = re.match(r"^lib/([^/]+)/([^/]+\.so)$", n)
        if m:
            abis.setdefault(m.group(1), []).append(m.group(2))
    for k in abis:
        abis[k] = sorted(abis[k])

    missing_libs = {}
    if expected_so_libs:
        for abi, libs in abis.items():
            miss = [lib for lib in expected_so_libs if lib not in libs]
            if miss:
                missing_libs[abi] = miss
        if not abis:
            missing_libs["ALL"] = list(expected_so_libs)

    # Đọc package name & version nếu có aapt2/aapt trên hệ thống
    pkg_info = {"package": None, "version_code": None, "version_name": None, "tool_used": None}
    for tool_bin in ("aapt2", "aapt"):
        tp = shutil.which(tool_bin)
        if tp:
            try:
                args = [tp, "dump", "badging", apk_path]
                r = subprocess.run(args, capture_output=True, text=True, timeout=20)
                if r.returncode == 0:
                    pkg_info["tool_used"] = tool_bin
                    mp = re.search(r"package:\s+name='([^']+)'\s+versionCode='([^']*)'\s+versionName='([^']*)'", r.stdout)
                    if mp:
                        pkg_info["package"] = mp.group(1)
                        pkg_info["version_code"] = mp.group(2)
                        pkg_info["version_name"] = mp.group(3)
                    break
            except Exception:
                pass

    valid = bool(has_manifest and len(dex_files) >= 1 and (v1_sig or v2_sig) and not missing_libs)
    return {
        "valid": valid,
        "path": apk_path,
        "size_mb": round(size_bytes / 1048576, 2),
        "has_manifest": has_manifest,
        "dex_count": len(dex_files),
        "signed_v1": v1_sig,
        "signed_v2_or_v3": v2_sig,
        "abis": sorted(abis.keys()),
        "native_libs": abis,
        "missing_expected_libs": missing_libs,
        "package_info": pkg_info,
    }


class CISelfHealer:
    """Điều phối theo dõi GitHub Actions, trích xuất lỗi gốc và tải/xác minh APK không tốn LLM quota."""

    def __init__(self, runtime=None):
        self.rt = runtime

    def _get_token(self, explicit_token=""):
        if explicit_token:
            return explicit_token
        tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
        if tok:
            return tok.strip()
        if self.rt and self.rt.core and hasattr(self.rt.core, "secret_vault"):
            try:
                gh = self.rt.core.secret_vault.get("github")
                if isinstance(gh, dict):
                    return str(gh.get("token") or "").strip()
                return str(gh or "").strip()
            except Exception:
                pass
        return ""

    def _headers(self, token):
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "agy-ci-healer",
        }

    def fetch_run_status(self, repo, run_id, token=""):
        tok = self._get_token(token)
        hdrs = self._headers(tok)
        api = f"https://api.github.com/repos/{repo}"
        with urllib.request.urlopen(urllib.request.Request(f"{api}/actions/runs/{run_id}", headers=hdrs), timeout=30) as r:
            run = json.loads(r.read().decode("utf-8"))
        with urllib.request.urlopen(urllib.request.Request(f"{api}/actions/runs/{run_id}/jobs", headers=hdrs), timeout=30) as r:
            jobs = json.loads(r.read().decode("utf-8")).get("jobs") or []
        summary_jobs = []
        for j in jobs:
            steps = [{"number": s["number"], "name": s["name"], "status": s["status"], "conclusion": s["conclusion"]} for s in j.get("steps", [])]
            summary_jobs.append({"id": j["id"], "name": j["name"], "status": j["status"], "conclusion": j["conclusion"], "steps": steps})
        return {
            "run_id": run["id"],
            "head_sha": run["head_sha"],
            "status": run["status"],
            "conclusion": run["conclusion"],
            "html_url": run.get("html_url", ""),
            "jobs": summary_jobs,
        }

    def fetch_failed_job_log(self, repo, run_id, token=""):
        tok = self._get_token(token)
        hdrs = self._headers(tok)
        st = self.fetch_run_status(repo, run_id, token=tok)
        failed_jobs = [j for j in st["jobs"] if j["conclusion"] == "failure"] or st["jobs"]
        if not failed_jobs:
            return {"error": "Không tìm thấy job nào trong workflow run."}
        job_id = failed_jobs[0]["id"]
        log_url = f"https://api.github.com/repos/{repo}/actions/jobs/{job_id}/logs"
        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(urllib.request.Request(log_url, headers=hdrs), timeout=30) as r:
                raw_log = r.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            if e.code not in (301, 302, 303, 307, 308):
                raise
            signed = e.headers.get("Location")
            with urllib.request.urlopen(urllib.request.Request(signed, headers={"User-Agent": "agy-ci-healer"}), timeout=60) as r:
                raw_log = r.read().decode("utf-8", errors="replace")

        root_err = extract_first_root_error(raw_log)
        return {
            "run_id": run_id,
            "job_id": job_id,
            "job_name": failed_jobs[0]["name"],
            "total_lines": len(raw_log.splitlines()),
            "root_error": root_err,
        }

    def download_and_verify_apk(self, repo, run_id, out_dir, token="", expected_so_libs=None):
        tok = self._get_token(token)
        hdrs = self._headers(tok)
        api = f"https://api.github.com/repos/{repo}"
        with urllib.request.urlopen(urllib.request.Request(f"{api}/actions/runs/{run_id}/artifacts", headers=hdrs), timeout=30) as r:
            arts = json.loads(r.read().decode("utf-8")).get("artifacts") or []
        if not arts:
            return {"ok": False, "error": f"Run #{run_id} không có artifact nào."}

        os.makedirs(out_dir, exist_ok=True)
        opener = urllib.request.build_opener(_NoRedirect)
        verified_apks = []

        for art in arts:
            dl_url = art.get("archive_download_url", "")
            if not dl_url:
                continue
            try:
                opener.open(urllib.request.Request(dl_url, headers=hdrs), timeout=30)
                signed_url = dl_url
            except urllib.error.HTTPError as e:
                if e.code not in (301, 302, 303, 307, 308):
                    raise
                signed_url = e.headers.get("Location")

            tmp_zip = os.path.join(out_dir, f".tmp_art_{run_id}_{art['name']}.zip")
            with urllib.request.urlopen(urllib.request.Request(signed_url, headers={"User-Agent": "agy-ci-healer"}), timeout=300) as r, open(tmp_zip, "wb") as f:
                shutil.copyfileobj(r, f)

            with zipfile.ZipFile(tmp_zip, "r") as zf:
                for member in zf.namelist():
                    if member.lower().endswith(".apk"):
                        dest = os.path.join(out_dir, os.path.basename(member))
                        tmp_dest = dest + ".new"
                        with zf.open(member) as src, open(tmp_dest, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        os.replace(tmp_dest, dest)
                        verified_apks.append(verify_apk_artifact(dest, expected_so_libs=expected_so_libs))
            try:
                os.remove(tmp_zip)
            except Exception:
                pass

        return {
            "ok": bool(verified_apks and all(v.get("valid") for v in verified_apks)),
            "run_id": run_id,
            "apks": verified_apks,
        }
