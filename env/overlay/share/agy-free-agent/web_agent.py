#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Antigravity AI Agent (Mobile & Web Edition - Live Timeline & Streaming)
Features:
- Multi-threaded HTTP server (ThreadingHTTPServer) - Never blocks UI or Cancel requests
- Real-time Server-Sent Events (SSE) streaming at /api/chat/stream
- Antigravity-style Live Timeline UI (current step, live terminal output, elapsed timer, Stop button)
- No 30s timeout kill (uses shared agent_core.py: default 600s, configurable/unlimited, background tasks)
- Multi-Conversation Sessions with Disk Persistence & Sliding Sidebar Drawer
- Multi-Model & Multi-API Key Failover with Circular Quota Ring
- APK Portal (/apk/), TTS with Stop button, PWA & Background Notifications
- Pure Python standard library - Zero pip dependencies!
"""

import os
import sys
import time
import json
import zlib
import struct
import datetime
import threading
import subprocess
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import agent_core as core
try:
    import agy_handoff
except Exception:
    agy_handoff = None
core.TTS_MODE = "browser"

PORT = int(os.environ.get("AGY_FREE_PORT", "5050" if ".gemini/config/AIAgent" in _THIS_DIR else "5000"))
HOME_AI_DIR = core.HOME_AI_DIR
AI_DIR = core.AI_DIR


# ----------------- SESSION MANAGER -----------------
class SessionManager:
    def __init__(self, base_dir):
        self._lock = threading.RLock()
        self.sessions_dir = os.path.join(base_dir, "sessions")
        try:
            os.makedirs(self.sessions_dir, exist_ok=True)
        except Exception:
            self.sessions_dir = os.path.expanduser("~/AIAgent/sessions")
            os.makedirs(self.sessions_dir, exist_ok=True)

        self.active_file = os.path.join(self.sessions_dir, "active_session.txt")
        self.active_id = self._load_active_id()
        if not self.active_id or not os.path.exists(self._get_path(self.active_id)):
            self.new_session("Đoạn chat mới")

    def _get_path(self, session_id):
        return os.path.join(self.sessions_dir, f"{session_id}.json")

    def _load_active_id(self):
        if os.path.exists(self.active_file):
            try:
                with open(self.active_file, "r", encoding="utf-8") as f:
                    sid = f.read().strip()
                    if sid:
                        return sid
            except Exception:
                pass
        return None

    def _save_active_id(self, session_id):
        self.active_id = session_id
        try:
            with open(self.active_file, "w", encoding="utf-8") as f:
                f.write(session_id)
        except Exception:
            pass

    def list_sessions(self):
        items = []
        try:
            for fname in os.listdir(self.sessions_dir):
                if fname.endswith(".json") and fname != "active_session.json":
                    sid = fname[:-5]
                    fpath = os.path.join(self.sessions_dir, fname)
                    try:
                        with open(fpath, "r", encoding="utf-8") as f:
                            d = json.load(f)
                            items.append({
                                "id": sid,
                                "title": d.get("title", "Đoạn chat"),
                                "created_at": d.get("created_at", ""),
                                "updated_at": d.get("updated_at", ""),
                                "message_count": len(d.get("messages", []))
                            })
                    except Exception:
                        continue
        except Exception:
            pass

        items.sort(key=lambda s: s.get("updated_at", ""), reverse=True)
        return {
            "active_id": self.active_id,
            "sessions": items
        }

    def get_session(self, session_id=None):
        if not session_id:
            session_id = self.active_id
        if not session_id:
            return self.new_session("Đoạn chat mới")

        fpath = self._get_path(session_id)
        if os.path.exists(fpath):
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return self.new_session("Đoạn chat mới")

    def new_session(self, title="Đoạn chat mới"):
        session_id = f"chat_{int(datetime.datetime.now().timestamp())}_{os.urandom(2).hex()}"
        now_str = datetime.datetime.now().isoformat()
        session_data = {
            "id": session_id,
            "title": title,
            "created_at": now_str,
            "updated_at": now_str,
            "messages": [],
            "gemini_history": []
        }
        self.save_session(session_data)
        self._save_active_id(session_id)
        return session_data

    def save_session(self, session_data):
        with self._lock:
            session_id = session_data["id"]
            session_data["updated_at"] = datetime.datetime.now().isoformat()
            fpath = self._get_path(session_id)
            try:
                with open(fpath, "w", encoding="utf-8") as f:
                    json.dump(session_data, f, ensure_ascii=False, indent=2)
            except Exception:
                pass

    def switch_session(self, session_id):
        fpath = self._get_path(session_id)
        if os.path.exists(fpath):
            self._save_active_id(session_id)
            return self.get_session(session_id)
        return self.get_session()

    def delete_session(self, session_id):
        fpath = self._get_path(session_id)
        if os.path.exists(fpath):
            try:
                os.remove(fpath)
            except Exception:
                pass
        if self.active_id == session_id:
            all_s = self.list_sessions()["sessions"]
            if all_s:
                self._save_active_id(all_s[0]["id"])
            else:
                self.new_session("Đoạn chat mới")
        return self.list_sessions()

    def clear_active(self, session_id=None):
        with self._lock:
            s = self.get_session(session_id)
            if s:
                s["messages"] = []
                s["gemini_history"] = []
                s["session_summary"] = ""
                self.save_session(s)
                return s
            return None

    def rename_session(self, session_id, new_title):
        fpath = self._get_path(session_id)
        if os.path.exists(fpath):
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    s = json.load(f)
                s["title"] = new_title.strip() or "Đoạn chat"
                s["updated_at"] = datetime.datetime.now().isoformat()
                with open(fpath, "w", encoding="utf-8") as f:
                    json.dump(s, f, ensure_ascii=False, indent=2)
                return s
            except Exception:
                pass
        return None


session_manager = SessionManager(AI_DIR)


# ----------------- EMBEDDED PWA ASSETS -----------------
def create_png_icon(size):
    width, height = size, size
    raw_data = bytearray()
    for y in range(height):
        raw_data.append(0)
        for x in range(width):
            dx = (x - width // 2) / float(width // 2)
            dy = (y - height // 2) / float(height // 2)
            dist = (dx * dx + dy * dy) ** 0.5
            if dist < 0.95:
                if dist < 0.35:
                    raw_data.extend([250, 204, 21, 255])
                else:
                    raw_data.extend([14, 165, 233, 255])
            else:
                raw_data.extend([15, 23, 42, 0])

    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)

    png = b'\x89PNG\r\n\x1a\n'
    png += chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0))
    png += chunk(b'IDAT', zlib.compress(bytes(raw_data)))
    png += chunk(b'IEND', b'')
    return png


def create_chime_wav():
    import math
    sample_rate = 22050
    duration = 0.65
    n_samples = int(sample_rate * duration)
    pcm = bytearray()
    for i in range(n_samples):
        t = i / float(sample_rate)
        # 2 nốt chuông trong trẻo: D5 (587.33Hz) -> A5 (880Hz)
        if t < 0.16:
            env = min(1.0, t / 0.01) * math.exp(-t * 8.0)
            val = math.sin(2.0 * math.pi * 587.33 * t) + 0.3 * math.sin(2.0 * math.pi * 1174.66 * t)
        else:
            t2 = t - 0.16
            env = min(1.0, t2 / 0.01) * math.exp(-t2 * 6.0)
            val = math.sin(2.0 * math.pi * 880.0 * t2) + 0.25 * math.sin(2.0 * math.pi * 1760.0 * t2)
        sample = max(-32767, min(32767, int(val * env * 22000)))
        pcm.extend(struct.pack('<h', sample))
    data_size = len(pcm)
    header = struct.pack(
        '<4sI4s4sIHHIIHH4sI',
        b'RIFF', 36 + data_size, b'WAVE',
        b'fmt ', 16, 1, 1, sample_rate, sample_rate * 2, 2, 16,
        b'data', data_size
    )
    return header + bytes(pcm)


ICON_192 = create_png_icon(192)
ICON_512 = create_png_icon(512)
CHIME_WAV = create_chime_wav()

MANIFEST_JSON = """{
  "name": "Termux AI",
  "short_name": "Termux AI",
  "description": "Termux AI Assistant on Android (Live Timeline)",
  "id": "/",
  "start_url": "/",
  "scope": "/",
  "display": "standalone",
  "background_color": "#0f172a",
  "theme_color": "#0f172a",
  "orientation": "portrait-primary",
  "icons": [
    { "src": "/icon-192.png", "sizes": "192x192", "type": "image/png" },
    { "src": "/icon-512.png", "sizes": "512x512", "type": "image/png" }
  ]
}"""

SW_JS = """
const CACHE_NAME = 'termux-ai-v26';
self.addEventListener('install', (e) => {
  self.skipWaiting();
});
self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys().then((keys) => Promise.all(
      keys.map((k) => caches.delete(k))
    )).then(() => clients.claim())
  );
});
self.addEventListener('fetch', (e) => {
  if (e.request.url.includes('/api/')) {
    return;
  }
  if (e.request.mode === 'navigate' || e.request.destination === 'document') {
    e.respondWith(
      fetch(e.request, { cache: 'no-store' }).catch(() => caches.match(e.request))
    );
    return;
  }
  e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});

const watchedRuns = new Set();
const notifiedRuns = new Set();
self.addEventListener('message', (event) => {
  const msg = event.data || {};
  if (msg.type === 'WATCH_RUN' && msg.runId && !watchedRuns.has(msg.runId) && !notifiedRuns.has(msg.runId)) {
    watchedRuns.add(msg.runId);
    const runId = msg.runId;
    const job = (async () => {
      try {
        const res = await fetch('/api/chat/wait?run_id=' + encodeURIComponent(runId), { cache: 'no-store' });
        if (!res.ok) return;
        const data = await res.json();
        if (!data || !data.done || data.cancelled) return;
        if (notifiedRuns.has(runId)) return;
        notifiedRuns.add(runId);

        const cleanText = String(data.reply || 'Đã hoàn thành công việc!')
          .replace(/```[\\s\\S]*?```/g, ' ')
          .replace(/<[^>]*>/g, '')
          .replace(/[*_#`]/g, '')
          .replace(/\\s+/g, ' ')
          .trim();
        const snippet = cleanText.length > 120 ? cleanText.substring(0, 120) + '...' : cleanText;
        const stepsN = data.steps_count || 0;
        const title = stepsN > 0 ? ('⚡ Termux AI • Xong (' + stepsN + ' bước)') : '⚡ Termux AI';

        await self.registration.showNotification(title, {
          body: snippet || 'Đã hoàn thành công việc!',
          icon: '/icon-192.png',
          badge: '/icon-192.png',
          vibrate: [250, 100, 250],
          silent: false,
          tag: 'termux-task-' + runId,
          renotify: false,
          data: { url: '/', runId: runId }
        });

        const winClients = await clients.matchAll({ type: 'window', includeUncontrolled: true });
        for (const c of winClients) {
          c.postMessage({ type: 'SW_NOTIFIED', runId: runId });
        }
      } catch (e) {
      } finally {
        watchedRuns.delete(runId);
      }
    })();
    event.waitUntil(job);
  }
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  event.waitUntil(
    clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if ('focus' in client) {
          return client.focus();
        }
      }
      if (clients.openWindow) {
        return clients.openWindow('/');
      }
    })
  );
});
"""

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>AI Agent</title>
  <link rel="manifest" href="/manifest.json">
  <meta name="theme-color" content="#0f172a">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <meta name="apple-mobile-web-app-title" content="Termux AI">
  <link rel="apple-touch-icon" href="/icon-192.png">
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    body { background-color: #0f172a; color: #f8fafc; display: flex; flex-direction: column; height: 100vh; height: 100dvh; overflow: hidden; }

    header { background-color: #1e293b; padding: 10px 14px; display: flex; align-items: center; justify-content: space-between; border-bottom: 1px solid #334155; box-shadow: 0 2px 4px rgba(0,0,0,0.2); z-index: 10; }
    .header-left { display: flex; align-items: center; gap: 8px; }
    .menu-btn { background: none; border: none; color: #38bdf8; font-size: 1.35rem; cursor: pointer; padding: 2px 6px; display: flex; align-items: center; border-radius: 6px; }
    .menu-btn:active { background: #334155; }
    header .title { font-size: 1.02rem; font-weight: 700; color: #38bdf8; display: flex; align-items: center; gap: 6px; white-space: nowrap; }

    .header-actions { display: flex; align-items: center; gap: 8px; }
    .notif-btn { background: none; border: none; font-size: 1.15rem; cursor: pointer; padding: 2px 4px; border-radius: 6px; color: #64748b; display: flex; align-items: center; justify-content: center; transition: color 0.2s, transform 0.2s; }
    .notif-btn.active { color: #38bdf8; }
    .notif-btn:active { background: #334155; transform: scale(0.92); }
    .clear-btn { background: #334155; color: #94a3b8; border: none; padding: 5px 10px; border-radius: 8px; font-size: 0.78rem; cursor: pointer; }
    .clear-btn:active { background: #475569; }

    /* Circular Progress Ring */
    .quota-badge { display: flex; align-items: center; gap: 6px; background: #0f172a; padding: 4px 8px; border-radius: 20px; border: 1px solid #334155; cursor: pointer; user-select: none; }
    .quota-badge:active { background: #1e293b; }
    .ring-svg { width: 28px; height: 28px; transform: rotate(-90deg); }
    .ring-bg { fill: none; stroke: #334155; stroke-width: 3; }
    .ring-val { fill: none; stroke-width: 3; stroke-linecap: round; stroke-dasharray: 81.68; stroke-dashoffset: 0; transition: stroke-dashoffset 0.4s ease, stroke 0.4s ease; }
    .model-name { font-size: 0.72rem; color: #cbd5e1; font-weight: 600; max-width: 82px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

    /* Sliding Sidebar Drawer */
    .sidebar-overlay { display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.6); z-index: 1000; backdrop-filter: blur(2px); }
    .sidebar-overlay.open { display: block; }
    .sidebar { position: fixed; top: 0; bottom: 0; left: 0; width: 290px; max-width: 85vw; background: #0f172a; border-right: 1px solid #334155; z-index: 1001; transform: translateX(-100%); transition: transform 0.28s cubic-bezier(0.4, 0, 0.2, 1); display: flex; flex-direction: column; box-shadow: 4px 0 20px rgba(0,0,0,0.5); }
    .sidebar.open { transform: translateX(0); }
    .sidebar-header { display: flex; align-items: center; justify-content: space-between; padding: 14px 16px; border-bottom: 1px solid #334155; background: #1e293b; }
    .sidebar-title { font-weight: 700; color: #38bdf8; font-size: 0.95rem; display: flex; align-items: center; gap: 6px; }
    .sidebar-close { background: none; border: none; color: #94a3b8; font-size: 1.25rem; cursor: pointer; padding: 4px; border-radius: 6px; }
    .sidebar-close:active { color: #f8fafc; }
    .new-chat-btn { width: 100%; background: #2563eb; color: #fff; border: none; padding: 10px 14px; border-radius: 10px; font-size: 0.88rem; font-weight: 600; cursor: pointer; display: flex; align-items: center; justify-content: center; gap: 6px; box-shadow: 0 2px 6px rgba(37,99,235,0.3); }
    .new-chat-btn:active { background: #1d4ed8; }
    .sessions-list { flex: 1; overflow-y: auto; padding: 4px 10px 14px; display: flex; flex-direction: column; gap: 6px; }
    .session-item { display: flex; align-items: center; justify-content: space-between; padding: 10px 12px; border-radius: 10px; background: #1e293b; border: 1px solid transparent; cursor: pointer; transition: background 0.2s, border-color 0.2s; -webkit-user-select: none; user-select: none; }
    .session-item:active { background: #334155; }
    .session-item.active { background: #1e3a5f; border-color: #38bdf8; }
    .session-info { flex: 1; min-width: 0; padding-right: 6px; }
    .session-title { font-size: 0.86rem; color: #f8fafc; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .session-item.active .session-title { color: #38bdf8; font-weight: 600; }
    .session-meta { font-size: 0.7rem; color: #94a3b8; margin-top: 2px; }
    .session-actions-btns { display: flex; align-items: center; gap: 2px; }
    .session-action-btn { background: none; border: none; font-size: 0.82rem; padding: 4px 5px; cursor: pointer; border-radius: 6px; opacity: 0.75; transition: opacity 0.15s; }
    .session-action-btn:hover, .session-action-btn:active { opacity: 1; }
    .session-action-btn.edit-btn:hover, .session-action-btn.edit-btn:active { color: #38bdf8; background: rgba(56,189,248,0.15); }
    .session-action-btn.del-btn:hover, .session-action-btn.del-btn:active { color: #f87171; background: rgba(248,113,113,0.15); }

    #chat-box { flex: 1; overflow-y: auto; padding: 14px; display: flex; flex-direction: column; gap: 12px; }
    .msg { max-width: 92%; padding: 10px 14px; border-radius: 16px; font-size: 0.92rem; line-height: 1.48; word-wrap: break-word; }
    .msg.user { align-self: flex-end; background-color: #2563eb; color: #fff; border-bottom-right-radius: 4px; box-shadow: 0 2px 4px rgba(37,99,235,0.25); max-width: 86%; }
    .msg.bot { align-self: flex-start; background-color: #1e293b; color: #f8fafc; border-bottom-left-radius: 4px; border: 1px solid #334155; box-shadow: 0 2px 4px rgba(0,0,0,0.15); width: 95%; }
    .msg-img { max-width: 100%; border-radius: 10px; margin-bottom: 8px; display: block; max-height: 220px; object-fit: contain; background: #000; }

    .msg-content p { margin-bottom: 8px; }
    .msg-content p:last-child { margin-bottom: 0; }
    .msg-content pre { background: #0b1120; border: 1px solid #334155; padding: 8px 10px; border-radius: 8px; overflow-x: auto; margin: 6px 0; font-family: monospace; font-size: 0.82rem; color: #38bdf8; }
    .msg-content code { background: rgba(0,0,0,0.3); padding: 2px 5px; border-radius: 4px; font-family: monospace; font-size: 0.85rem; color: #38bdf8; }
    .msg-content pre code { background: none; padding: 0; }
    .msg-content ul, .msg-content ol { margin-left: 18px; margin-bottom: 6px; }
    .tts-ctrl { margin-top: 8px; padding-top: 6px; border-top: 1px solid rgba(255,255,255,0.08); display: flex; align-items: center; }
    .tts-stop-btn { background: rgba(239,68,68,0.18); color: #f87171; border: 1px solid rgba(239,68,68,0.45); border-radius: 8px; padding: 6px 12px; font-size: 0.82rem; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; }
    .tts-stop-btn:active { background: rgba(239,68,68,0.35); transform: scale(0.97); }
    .msg-footer { display: flex; justify-content: flex-end; align-items: center; gap: 6px; margin-top: 8px; padding-top: 6px; border-top: 1px solid rgba(255,255,255,0.06); }
    .msg-copy-btn { background: rgba(148,163,184,0.12); color: #94a3b8; border: 1px solid rgba(148,163,184,0.22); border-radius: 6px; padding: 4px 9px; font-size: 0.76rem; font-weight: 500; cursor: pointer; display: inline-flex; align-items: center; gap: 4px; transition: all 0.15s ease; }
    .msg-copy-btn:active { transform: scale(0.95); background: rgba(56,189,248,0.2); color: #38bdf8; }
    .msg-copy-btn.copied { background: rgba(34,197,94,0.18); color: #4ade80; border-color: rgba(34,197,94,0.4); }
    .task-plan-bar { display: none; align-items: center; justify-content: space-between; gap: 8px; padding: 7px 12px; background: linear-gradient(90deg, rgba(14,165,233,0.16), rgba(30,41,59,0.95)); border-bottom: 1px solid rgba(56,189,248,0.28); font-size: 0.8rem; color: #e2e8f0; flex-shrink: 0; }
    .task-plan-info { display: flex; align-items: center; gap: 6px; min-width: 0; flex: 1; }
    .task-plan-title { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-weight: 600; color: #f8fafc; }
    .task-plan-progress { color: #38bdf8; font-weight: 700; white-space: nowrap; font-size: 0.76rem; }
    .task-plan-actions { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
    .task-resume-btn { background: #0284c7; color: #fff; border: none; border-radius: 7px; padding: 5px 10px; font-size: 0.76rem; font-weight: 600; cursor: pointer; }
    .task-resume-btn:active { background: #0369a1; transform: scale(0.96); }
    .task-dismiss-btn { background: transparent; color: #94a3b8; border: 1px solid rgba(148,163,184,0.25); border-radius: 6px; padding: 4px 7px; font-size: 0.74rem; cursor: pointer; }

    /* ============ ANTIGRAVITY LIVE TIMELINE ============ */
    .tl-card { background: #0b1222; border: 1px solid #334155; border-radius: 12px; margin-bottom: 10px; overflow: hidden; font-size: 0.82rem; }
    .tl-card.live { border-color: #38bdf8; box-shadow: 0 0 0 1px rgba(56,189,248,0.2); }
    .tl-header { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 8px 12px; background: #131d33; cursor: pointer; user-select: none; }
    .tl-header-left { display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1; }
    .tl-pulse { width: 8px; height: 8px; border-radius: 50%; background: #38bdf8; flex-shrink: 0; animation: tl-pulse 1s infinite ease-in-out; }
    .tl-pulse.done { background: #22c55e; animation: none; }
    .tl-pulse.cancelled { background: #f59e0b; animation: none; }
    .tl-pulse.error { background: #ef4444; animation: none; }
    @keyframes tl-pulse { 0%,100% { opacity: 0.35; transform: scale(0.85); } 50% { opacity: 1; transform: scale(1.2); } }
    .tl-status-text { color: #e2e8f0; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 0.81rem; }
    .tl-header-right { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
    .tl-timer { font-family: monospace; font-size: 0.76rem; color: #38bdf8; background: rgba(56,189,248,0.12); padding: 2px 7px; border-radius: 10px; border: 1px solid rgba(56,189,248,0.25); }
    .tl-stop-btn { background: rgba(239,68,68,0.2); color: #fca5a5; border: 1px solid rgba(239,68,68,0.5); border-radius: 8px; padding: 3px 9px; font-size: 0.75rem; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; gap: 4px; }
    .tl-stop-btn:active { background: rgba(239,68,68,0.4); }
    .tl-chevron { color: #94a3b8; font-size: 0.72rem; transition: transform 0.2s; }
    .tl-card.collapsed .tl-body { display: none; }
    .tl-card.collapsed .tl-chevron { transform: rotate(-90deg); }

    .tl-body { padding: 6px 10px 8px 14px; border-top: 1px solid #1e293b; display: flex; flex-direction: column; gap: 6px; }
    .tl-step { position: relative; padding-left: 16px; border-left: 2px solid #263449; }
    .tl-step:last-child { border-left-color: transparent; }
    .tl-dot { position: absolute; left: -6px; top: 5px; width: 10px; height: 10px; border-radius: 50%; background: #38bdf8; border: 2px solid #0b1222; }
    .tl-step.running .tl-dot { background: #38bdf8; box-shadow: 0 0 8px #38bdf8; animation: tl-pulse 0.9s infinite; }
    .tl-step.done .tl-dot { background: #22c55e; }
    .tl-step.error .tl-dot { background: #ef4444; }
    .tl-step.cancelled .tl-dot, .tl-step.timeout .tl-dot { background: #f59e0b; }
    .tl-step.note .tl-dot { background: #a78bfa; }

    .tl-step-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: nowrap; cursor: pointer; user-select: none; padding: 2px 4px; border-radius: 6px; transition: background 0.15s; }
    .tl-step-head:active { background: rgba(51,65,85,0.45); }
    .tl-step.note .tl-step-head { cursor: default; }
    .tl-step-title { color: #f1f5f9; font-weight: 600; font-size: 0.79rem; flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .tl-step:not(.step-collapsed) .tl-step-title { white-space: normal; word-break: break-word; }
    .tl-step.running .tl-step-title { color: #38bdf8; }
    .tl-step.note .tl-step-title { color: #c4b5fd; font-weight: 500; font-style: italic; }
    .tl-step-meta { font-family: monospace; font-size: 0.71rem; color: #94a3b8; display: flex; align-items: center; gap: 5px; flex-shrink: 0; }
    .tl-step-chevron { color: #64748b; font-size: 0.66rem; transition: transform 0.18s ease; display: inline-block; width: 12px; text-align: center; }
    .tl-step.step-collapsed .tl-step-chevron { transform: rotate(-90deg); }
    .tl-step.step-collapsed .tl-step-detail { display: none; }
    .tl-step-detail { margin-top: 4px; }
    .tl-badge { padding: 1px 6px; border-radius: 6px; font-size: 0.67rem; font-weight: 600; }
    .tl-badge-run { background: rgba(56,189,248,0.18); color: #38bdf8; }
    .tl-badge-ok { background: rgba(34,197,94,0.18); color: #4ade80; }
    .tl-badge-err { background: rgba(239,68,68,0.2); color: #f87171; }
    .tl-badge-warn { background: rgba(245,158,11,0.2); color: #fbbf24; }

    .tl-cmd-line { font-family: monospace; font-size: 0.73rem; color: #fbbf24; background: #070d19; padding: 4px 8px; border-radius: 6px; margin-top: 2px; word-break: break-all; border: 1px solid #1e293b; }
    .tl-term { background: #020617; border: 1px solid #1e293b; border-radius: 6px; padding: 6px 8px; margin-top: 5px; font-family: monospace; font-size: 0.73rem; line-height: 1.4; color: #cbd5e1; max-height: 180px; overflow-y: auto; white-space: pre-wrap; word-break: break-all; }
    .tl-term .err-line { color: #f87171; }
    .tl-term:empty { display: none; }

    /* Preview bar */
    #preview-container { display: none; background: #1e293b; padding: 8px 12px; align-items: center; gap: 8px; border-top: 1px solid #334155; }
    #preview-list { display: flex; flex-wrap: nowrap; gap: 8px; flex: 1; overflow-x: auto; align-items: center; }
    .preview-chip { position: relative; flex-shrink: 0; display: flex; align-items: center; gap: 6px; background: #0f172a; border-radius: 8px; padding: 3px 24px 3px 3px; max-width: 170px; }
    .preview-chip img { width: 38px; height: 38px; border-radius: 6px; object-fit: cover; }
    .preview-chip .chip-icon { font-size: 1.5rem; width: 38px; text-align: center; }
    .preview-chip .chip-name { font-size: 0.72rem; color: #cbd5e1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 90px; }
    .preview-chip .chip-x { position: absolute; top: 1px; right: 3px; background: none; border: none; color: #f87171; font-size: 0.9rem; cursor: pointer; padding: 0; line-height: 1; }
    #preview-count { font-size: 0.75rem; color: #94a3b8; flex-shrink: 0; }
    #preview-remove { background: none; border: none; color: #f87171; font-size: 1.1rem; cursor: pointer; padding: 4px; }

    /* Input section */
    #input-form { background-color: #1e293b; padding: 8px 10px; display: flex; align-items: flex-end; gap: 8px; border-top: 1px solid #334155; }
    .attach-btn { background: #334155; color: #38bdf8; border: none; width: 42px; height: 42px; border-radius: 50%; display: flex; align-items: center; justify-content: center; cursor: pointer; flex-shrink: 0; }
    .attach-btn:active { background: #475569; }
    .attach-btn svg { width: 22px; height: 22px; fill: currentColor; }

    #user-input { flex: 1; background: #0f172a; border: 1px solid #475569; color: #fff; padding: 10px 14px; border-radius: 20px; font-size: 0.95rem; outline: none; resize: none; line-height: 20px; height: 42px; max-height: 130px; overflow-y: hidden; font-family: inherit; box-sizing: border-box; scrollbar-width: none; }
    #user-input::-webkit-scrollbar { display: none; }
    #user-input:focus { border-color: #38bdf8; }

    #send-btn { background: #2563eb; color: #fff; border: none; width: 42px; height: 42px; border-radius: 50%; display: flex; align-items: center; justify-content: center; cursor: pointer; flex-shrink: 0; box-shadow: 0 2px 6px rgba(37,99,235,0.4); transition: background 0.15s; }
    #send-btn:active { background: #1d4ed8; }
    #send-btn.stop-mode { background: #dc2626; box-shadow: 0 2px 8px rgba(220,38,38,0.45); }
    #send-btn svg { width: 20px; height: 20px; fill: currentColor; }

    /* Quota Modal */
    .modal-overlay { display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.65); z-index: 1002; align-items: center; justify-content: center; padding: 16px; backdrop-filter: blur(4px); }
    .modal-card { background: #1e293b; border: 1px solid #334155; border-radius: 16px; width: 100%; max-width: 360px; padding: 18px; box-shadow: 0 10px 25px rgba(0,0,0,0.5); }
    .modal-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; border-bottom: 1px solid #334155; padding-bottom: 8px; }
    .modal-title { font-size: 1rem; font-weight: 700; color: #38bdf8; }
    .modal-close { background: none; border: none; color: #94a3b8; font-size: 1.2rem; cursor: pointer; padding: 4px; }
    .stat-row { display: flex; justify-content: space-between; padding: 6px 0; font-size: 0.86rem; border-bottom: 1px solid #283548; }
    .stat-label { color: #94a3b8; }
    .stat-val { font-weight: 600; color: #f8fafc; }
    .models-list { margin-top: 8px; font-size: 0.82rem; max-height: 220px; overflow-y: auto; display: flex; flex-direction: column; gap: 4px; }
    .model-item { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 6px 8px; border-radius: 8px; background: rgba(15,23,42,0.65); border: 1px solid #283548; cursor: pointer; transition: border-color 0.15s, background 0.15s; }
    .model-item:hover, .model-item:active { background: #172e4d; border-color: #38bdf8; }
    .model-item.is-active { background: #14322a; border-color: #22c55e; }
    .model-item-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; min-width: 0; font-family: monospace; font-size: 0.78rem; color: #e2e8f0; }
    .badge { padding: 2px 6px; border-radius: 6px; font-size: 0.72rem; font-weight: 600; flex-shrink: 0; }
    .badge-active { background: #14532d; color: #4ade80; }
    .badge-available { background: #1e3a5f; color: #38bdf8; }
    .badge-exhausted { background: #4c1d1d; color: #f87171; }
    .modal-actions { margin-top: 14px; display: flex; gap: 8px; }
    .reset-btn { flex: 1; background: #334155; color: #f8fafc; border: 1px solid #475569; padding: 8px; border-radius: 8px; font-size: 0.82rem; cursor: pointer; font-weight: 600; }
    .reset-btn:active { background: #475569; }
    .quota-note { font-size: 0.74rem; color: #94a3b8; margin-top: 12px; line-height: 1.4; border-top: 1px solid #334155; padding-top: 8px; }
    .provider-grid { display: flex; flex-direction: column; gap: 6px; margin-bottom: 12px; }
    .provider-btn { display: flex; align-items: center; justify-content: space-between; width: 100%; background: #0f172a; color: #cbd5e1; border: 1px solid #334155; border-radius: 10px; padding: 8px 10px; cursor: pointer; text-align: left; transition: border-color 0.15s, background 0.15s; }
    .provider-btn:active { background: #1e293b; }
    .provider-btn.active { background: #172e4d; border-color: #38bdf8; color: #f8fafc; box-shadow: 0 0 0 1px rgba(56,189,248,0.25); }
    .provider-btn-main { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
    .provider-btn-name { font-size: 0.84rem; font-weight: 700; }
    .provider-btn-key { font-family: monospace; font-size: 0.7rem; color: #94a3b8; }
  </style>
</head>
<body>
  <!-- Sliding Sidebar Drawer -->
  <div id="sidebar-overlay" class="sidebar-overlay" onclick="toggleSidebar(false)"></div>
  <aside id="sidebar" class="sidebar">
    <div class="sidebar-header">
      <div class="sidebar-title">💬 Các cuộc trò chuyện</div>
      <button class="sidebar-close" onclick="toggleSidebar(false)">✕</button>
    </div>
    <div style="padding: 12px;">
      <button class="new-chat-btn" onclick="startNewChat()">+ Đoạn chat mới</button>
    </div>
    <div id="sessions-list" class="sessions-list"></div>
  </aside>

  <!-- Header -->
  <header>
    <div class="header-left">
      <button class="menu-btn" onclick="toggleSidebar(true)" aria-label="Mở danh sách chat">☰</button>
      <div class="title" style="white-space:nowrap;">⚡ AI</div>
    </div>
    <div class="header-actions" style="gap:6px;">
      <button id="handoff-btn" class="notif-btn" onclick="openHandoffModal()" title="Tiếp sức công việc từ Antigravity khi hết quota" style="width:auto;height:30px;padding:0 9px;border-radius:15px;font-size:11px;font-weight:700;white-space:nowrap;flex-shrink:0;background:rgba(56,189,248,0.16);border:1px solid rgba(56,189,248,0.45);color:#38bdf8;">⚡ AGY</button>
      <button id="notif-btn" class="notif-btn" onclick="toggleNotifPermission()" title="Bật/Tắt chuông và thông báo khi xong việc">🔔</button>
      <div class="quota-badge" onclick="openQuotaModal()" title="Chọn API Key & Xem chi tiết Quota">
        <svg class="ring-svg" viewBox="0 0 32 32">
          <circle class="ring-bg" cx="16" cy="16" r="13"></circle>
          <circle id="quota-ring" class="ring-val" cx="16" cy="16" r="13" stroke="#22c55e"></circle>
        </svg>
        <span id="model-badge" class="model-name">...</span>
      </div>
      <button class="clear-btn" onclick="clearCurrentChat()">Xóa</button>
    </div>
  </header>

  <!-- Antigravity Handoff Modal -->
  <div id="handoff-modal" style="display:none;position:fixed;inset:0;z-index:2000;background:rgba(2,6,23,0.75);backdrop-filter:blur(4px);align-items:center;justify-content:center;padding:16px;" onclick="if(event.target===this)closeHandoffModal()">
    <div style="background:#0f172a;border:1px solid #334155;border-radius:14px;max-width:480px;width:100%;max-height:82vh;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 20px 50px rgba(0,0,0,0.6);">
      <div style="display:flex;align-items:center;justify-content:space-between;padding:14px 16px;border-bottom:1px solid #1e293b;">
        <div style="font-weight:700;font-size:15px;color:#38bdf8;">⚡ Tiếp sức từ Antigravity</div>
        <button onclick="closeHandoffModal()" style="background:none;border:none;color:#94a3b8;font-size:18px;cursor:pointer;">✕</button>
      </div>
      <div style="padding:12px 16px;font-size:13px;color:#94a3b8;border-bottom:1px solid #1e293b;">
        Đọc ngữ cảnh &amp; kế hoạch gần nhất bên Antigravity để AI Free làm tiếp đúng chỗ đang dang dở.
        <div style="margin-top:10px;display:flex;gap:8px;">
          <button onclick="runAgyHandoff('latest', true)" style="flex:1;padding:10px 12px;border:none;border-radius:10px;background:#0284c7;color:#fff;font-weight:700;font-size:13px;cursor:pointer;">🚀 Tiếp sức phiên mới nhất &amp; chạy ngay</button>
        </div>
      </div>
      <div id="handoff-list" style="padding:10px 14px;overflow-y:auto;flex:1;display:flex;flex-direction:column;gap:8px;">
        <div style="color:#64748b;font-size:13px;text-align:center;padding:18px;">Đang đọc danh sách phiên Antigravity...</div>
      </div>
    </div>
  </div>

  <div id="task-plan-bar" class="task-plan-bar">
    <div class="task-plan-info">
      <span>🔄</span>
      <span id="task-plan-title" class="task-plan-title">Nhiệm vụ đang chạy</span>
      <span id="task-plan-progress" class="task-plan-progress">0/0</span>
    </div>
    <div class="task-plan-actions">
      <button type="button" class="task-resume-btn" onclick="resumeActivePlan()">▶️ Tiếp tục</button>
      <button type="button" class="task-dismiss-btn" onclick="dismissActivePlan()" title="Ẩn nhiệm vụ này">✕</button>
    </div>
  </div>

  <div id="chat-box"></div>

  <div id="preview-container">
    <div id="preview-list"></div>
    <span id="preview-count"></span>
    <button id="preview-remove" onclick="removeAttachment()">✕</button>
  </div>

  <div id="input-form">
    <input type="file" id="file-input" accept="application/octet-stream" multiple style="display:none;" onchange="handleFile(event)">
    <input type="file" id="camera-input" accept="image/*" capture="environment" style="display:none;" onchange="handleFile(event)">
    <button type="button" class="attach-btn" onclick="document.getElementById('file-input').click()" aria-label="Đính kèm tệp hoặc ảnh" title="Đính kèm tệp / ảnh">
      <svg viewBox="0 0 24 24"><path d="M16.5 6v11.5c0 2.21-1.79 4-4 4s-4-1.79-4-4V5a2.5 2.5 0 0 1 5 0v10.5c0 .55-.45 1-1 1s-1-.45-1-1V6H10v9.5a2.5 2.5 0 0 0 5 0V5c0-2.21-1.79-4-4-4S7 2.79 7 5v12.5c0 3.04 2.46 5.5 5.5 5.5s5.5-2.46 5.5-5.5V6h-1.5z"/></svg>
    </button>
    <button type="button" class="attach-btn" onclick="document.getElementById('camera-input').click()" aria-label="Chụp ảnh trực tiếp" title="Chụp camera trực tiếp">
      <svg viewBox="0 0 24 24"><path d="M9 2L7.17 4H4c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2h-3.17L15 2H9zm3 15c-2.76 0-5-2.24-5-5s2.24-5 5-5 5 2.24 5 5-2.24 5-5 5zm0-8c-1.65 0-3 1.35-3 3s1.35 3 3 3 3-1.35 3-3-1.35-3-3-3z"/></svg>
    </button>
    <textarea id="user-input" rows="1" placeholder="Nhập yêu cầu..."></textarea>
    <button type="button" id="send-btn" onclick="handleSend()" aria-label="Gửi">
      <svg id="send-icon" viewBox="0 0 24 24"><path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z"/></svg>
    </button>
  </div>

  <!-- Quota & Provider Modal -->
  <div id="quota-modal" class="modal-overlay" onclick="closeQuotaModal(event)">
    <div class="modal-card" style="max-height:88vh;overflow-y:auto;">
      <div class="modal-header">
        <div class="modal-title">⚡ Chọn API Key & Quota Model</div>
        <button class="modal-close" onclick="closeQuotaModal(null, true)">✕</button>
      </div>

      <div style="font-size:0.8rem;font-weight:600;color:#94a3b8;margin-bottom:6px;">Chế độ làm việc:</div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:12px;">
        <button id="mode-btn-fast" type="button" class="provider-btn" style="justify-content:center;padding:8px 10px;" onclick="switchMode('fast')">
          <div class="provider-btn-main" style="align-items:center;text-align:center;">
            <span class="provider-btn-name">⚡ Nhanh</span>
            <span class="provider-btn-key">Chat &amp; chạy lệnh</span>
          </div>
        </button>
        <button id="mode-btn-pro" type="button" class="provider-btn" style="justify-content:center;padding:8px 10px;" onclick="switchMode('pro')">
          <div class="provider-btn-main" style="align-items:center;text-align:center;">
            <span class="provider-btn-name">🧠 Code Pro</span>
            <span class="provider-btn-key">Sửa code an toàn</span>
          </div>
        </button>
      </div>

      <div style="font-size:0.8rem;font-weight:600;color:#94a3b8;margin-bottom:6px;">Chọn nguồn AI đang dùng:</div>
      <div id="provider-grid" class="provider-grid"></div>

      <details style="margin:10px 0 12px;background:rgba(15,23,42,0.7);border:1px solid #334155;border-radius:10px;padding:8px 10px;">
        <summary style="cursor:pointer;font-size:0.8rem;font-weight:600;color:#38bdf8;user-select:none;">🔑 Thêm / Nâng cấp API Key (tự nhận diện 9 hãng AI)</summary>
        <div style="margin-top:8px;display:flex;flex-direction:column;gap:7px;">
          <input id="key-input-val" type="password" autocomplete="off" oninput="previewDetectedProvider()" placeholder="Dán bất kỳ API Key nào (Gemini, OpenAI, Claude, DeepSeek, Groq, Grok, OpenRouter...)" style="background:#0f172a;color:#f8fafc;border:1px solid #475569;border-radius:7px;padding:8px 10px;font-size:0.82rem;">
          <div id="key-detect-badge" style="font-size:0.76rem;color:#38bdf8;display:none;"></div>
          <input id="key-model-val" type="text" autocomplete="off" placeholder="Tên model ưu tiên (tùy chọn — bỏ trống tự chọn model tốt nhất)" style="background:#0f172a;color:#f8fafc;border:1px solid #475569;border-radius:7px;padding:7px 9px;font-size:0.82rem;">
          <button id="key-save-btn" type="button" onclick="verifyAndSaveKey()" style="background:#0284c7;color:#fff;border:none;border-radius:8px;padding:8px;font-size:0.82rem;font-weight:600;cursor:pointer;">🔍 Tự nhận diện, Kiểm tra sống &amp; Lưu Key</button>
          <div id="key-verify-status" style="font-size:0.78rem;line-height:1.4;display:none;"></div>
        </div>
      </details>

      <div class="stat-row">
        <span class="stat-label">Model hiện tại:</span>
        <span id="m-active" class="stat-val" style="color:#38bdf8;">-</span>
      </div>
      <div class="stat-row">
        <span class="stat-label">Hạn mức khả dụng:</span>
        <span id="m-pct" class="stat-val">100%</span>
      </div>
      <div class="stat-row">
        <span class="stat-label">Yêu cầu hôm nay:</span>
        <span id="m-reqs" class="stat-val">0 / 1500</span>
      </div>
      <div class="stat-row">
        <span class="stat-label">Tổng token đã dùng:</span>
        <span id="m-tokens" class="stat-val">0</span>
      </div>
      <div class="stat-row">
        <span class="stat-label">Nguồn Key đang dùng:</span>
        <span id="m-key" class="stat-val">Google Gemini</span>
      </div>

      <div style="margin-top:12px;display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
        <span style="font-size:0.82rem;font-weight:600;color:#94a3b8;">Chọn Model (bấm ghim #1):</span>
        <div style="display:flex;gap:5px;align-items:center;">
          <button id="reset-models-btn" type="button" onclick="resetProviderModels()" title="Khôi phục danh sách model tuyển chọn chuẩn ban đầu" style="background:#334155;color:#fbbf24;border:1px solid #475569;border-radius:7px;padding:4px 8px;font-size:0.73rem;font-weight:600;cursor:pointer;">↩️ Mặc định</button>
          <button id="load-models-btn" type="button" onclick="loadAllProviderModels()" style="background:#1e3a5f;color:#38bdf8;border:1px solid #2563eb;border-radius:7px;padding:4px 8px;font-size:0.73rem;font-weight:600;cursor:pointer;">🔄 Tải DS từ hãng</button>
        </div>
      </div>
      <input id="m-search" type="text" autocomplete="off" oninput="filterModelList()" placeholder="🔍 Tìm nhanh model (vd: claude, gemini, gpt, deepseek)..." style="display:none;width:100%;box-sizing:border-box;margin:6px 0 2px;background:#0f172a;color:#f8fafc;border:1px solid #475569;border-radius:7px;padding:7px 9px;font-size:0.8rem;">
      <div id="m-load-status" style="font-size:0.74rem;color:#94a3b8;display:none;margin-top:4px;"></div>
      <div id="m-list" class="models-list"></div>

      <div class="modal-actions">
        <button class="reset-btn" onclick="confirmResetQuota()">🔄 Đặt lại bộ đếm ước lượng</button>
      </div>

      <div class="quota-note">
        💡 <b>Cách hoạt động của Quota & Failover:</b><br>
        • Vòng tròn hiển thị <b>ước lượng cục bộ</b> theo số lượt gửi trong ngày.<br>
        • Khi hết Quota thật (mã <code>429</code>), hệ thống <b>tự động chuyển sang Model dự phòng</b> ngay lập tức và báo rõ trên Timeline.
      </div>
    </div>
  </div>

  <script>
    if ('serviceWorker' in navigator) {
      window.addEventListener('load', () => {
        navigator.serviceWorker.register('/sw.js').catch(() => {});
      });
    }

    const chatBox = document.getElementById('chat-box');
    const userInput = document.getElementById('user-input');
    const sendBtn = document.getElementById('send-btn');
    const previewContainer = document.getElementById('preview-container');
    const previewList = document.getElementById('preview-list');
    const previewCount = document.getElementById('preview-count');
    let attachedItems = [];
    const MAX_ATTACHMENTS = 10;
    let currentSessionId = null;

    async function cancelRun(runId, btnEl) {
      if (btnEl) {
        btnEl.disabled = true;
        btnEl.innerText = '⏳ Đang dừng...';
      }
      if (runId) {
        try {
          await fetch('/api/chat/cancel', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ run_id: runId })
          });
        } catch(e) {}
      }
    }

    function scrollToBottom() {
      chatBox.scrollTop = chatBox.scrollHeight;
    }

    function fmtDuration(sec) {
      const s = Math.max(0, Number(sec) || 0);
      if (s < 60) return s.toFixed(s < 10 ? 1 : 0) + 's';
      const m = Math.floor(s / 60);
      const r = Math.floor(s % 60);
      return `${m}p ${r.toString().padStart(2, '0')}s`;
    }

    // Sidebar
    function toggleSidebar(open) {
      const sidebar = document.getElementById('sidebar');
      const overlay = document.getElementById('sidebar-overlay');
      if (open) {
        sidebar.classList.add('open');
        overlay.classList.add('open');
        loadSessionsList();
      } else {
        sidebar.classList.remove('open');
        overlay.classList.remove('open');
      }
    }

    // Sessions API
    async function renameSession(e, sid, currentTitle) {
      if (e) { e.stopPropagation(); e.preventDefault(); }
      const promptVal = prompt('Đổi tên cuộc trò chuyện:', currentTitle || '');
      if (promptVal === null) return;
      const newTitle = promptVal.trim();
      if (!newTitle) return;
      try {
        await fetch('/api/sessions/rename', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id: sid, title: newTitle })
        });
        await loadSessionsList();
      } catch(err) {}
    }

    async function loadSessionsList() {
      try {
        const res = await fetch('/api/sessions');
        const data = await res.json();
        const listDiv = document.getElementById('sessions-list');
        listDiv.innerHTML = '';

        if (!data.sessions || data.sessions.length === 0) {
          listDiv.innerHTML = '<div style="color:#64748b;font-size:0.8rem;text-align:center;padding:20px;">Chưa có cuộc trò chuyện nào</div>';
          return;
        }

        data.sessions.forEach(s => {
          const item = document.createElement('div');
          item.className = 'session-item' + (s.id === currentSessionId ? ' active' : '');

          let pressTimer = null;
          let isLongPress = false;
          let startX = 0, startY = 0;

          const startPress = (x, y) => {
            isLongPress = false; startX = x; startY = y;
            pressTimer = setTimeout(() => {
              isLongPress = true;
              if (navigator.vibrate) { try { navigator.vibrate(45); } catch(ex) {} }
              renameSession(null, s.id, s.title);
            }, 500);
          };
          const cancelPress = () => { if (pressTimer) { clearTimeout(pressTimer); pressTimer = null; } };

          item.addEventListener('touchstart', (e) => {
            if (e.target.closest('button')) return;
            startPress(e.touches[0].clientX, e.touches[0].clientY);
          }, { passive: true });
          item.addEventListener('touchmove', (e) => {
            if (Math.abs(e.touches[0].clientX - startX) > 10 || Math.abs(e.touches[0].clientY - startY) > 10) cancelPress();
          }, { passive: true });
          item.addEventListener('touchend', (e) => {
            cancelPress();
            if (isLongPress) { e.preventDefault(); e.stopPropagation(); }
          });
          item.addEventListener('touchcancel', cancelPress);
          item.addEventListener('mousedown', (e) => {
            if (e.target.closest('button') || e.button !== 0) return;
            startPress(e.clientX, e.clientY);
          });
          item.addEventListener('mousemove', (e) => {
            if (Math.abs(e.clientX - startX) > 8 || Math.abs(e.clientY - startY) > 8) cancelPress();
          });
          item.addEventListener('mouseup', cancelPress);
          item.addEventListener('mouseleave', cancelPress);

          item.onclick = (e) => {
            if (isLongPress) { isLongPress = false; return; }
            if (e.target.closest('button')) return;
            switchSession(s.id);
          };

          let timeStr = '';
          if (s.updated_at) {
            try {
              const d = new Date(s.updated_at);
              timeStr = `${d.getHours().toString().padStart(2, '0')}:${d.getMinutes().toString().padStart(2, '0')} - ${d.getDate()}/${d.getMonth()+1}`;
            } catch(e) {}
          }

          const rawTitle = s.title || 'Đoạn chat';
          const safeTitle = escapeHtml(rawTitle);
          const escapedForAttr = rawTitle.replace(/\\/g, '\\\\').replace(/'/g, "\\'").replace(/"/g, '&quot;');

          item.innerHTML = `
            <div class="session-info">
              <div class="session-title" title="Nhấn giữ để đổi tên">${safeTitle}</div>
              <div class="session-meta">${timeStr} • ${s.message_count || 0} tin nhắn</div>
            </div>
            <div class="session-actions-btns">
              <button class="session-action-btn edit-btn" title="Đổi tên" onclick="renameSession(event, '${s.id}', '${escapedForAttr}')">✏️</button>
              <button class="session-action-btn del-btn" title="Xóa đoạn chat này" onclick="deleteSession(event, '${s.id}')">🗑️</button>
            </div>
          `;
          listDiv.appendChild(item);
        });
      } catch(e) {}
    }

    async function switchSession(sid) {
      if (sid === currentSessionId) { toggleSidebar(false); return; }
      try {
        const res = await fetch('/api/sessions/switch', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id: sid })
        });
        renderSessionData(await res.json());
        refreshTaskPlanBar();
        toggleSidebar(false);
      } catch(e) {}
    }

    async function startNewChat() {
      try {
        const res = await fetch('/api/sessions/new', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ title: 'Đoạn chat mới' })
        });
        renderSessionData(await res.json());
        refreshTaskPlanBar();
        toggleSidebar(false);
      } catch(e) {}
    }

    async function deleteSession(e, sid) {
      e.stopPropagation();
      if (!confirm('Bạn có chắc chắn muốn xóa cuộc trò chuyện này?')) return;
      try {
        await fetch('/api/sessions/delete', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id: sid })
        });
        if (sid === currentSessionId) loadActiveSession();
        else loadSessionsList();
      } catch(e) {}
    }

    async function clearCurrentChat() {
      if (!confirm('Bạn có chắc muốn xóa nội dung đoạn chat này?')) return;
      try {
        await fetch('/api/clear', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: currentSessionId })
        });
        chatBox.innerHTML = '';
        loadSessionsList();
      } catch(e) {}
    }

    function closeHandoffModal() {
      const m = document.getElementById('handoff-modal');
      if (m) m.style.display = 'none';
    }

    async function openHandoffModal() {
      const m = document.getElementById('handoff-modal');
      const list = document.getElementById('handoff-list');
      if (!m || !list) return;
      m.style.display = 'flex';
      list.innerHTML = '<div style="color:#94a3b8;font-size:13px;text-align:center;padding:18px;">Đang tải các phiên Antigravity...</div>';
      try {
        const res = await fetch('/api/agy/conversations');
        const data = await res.json();
        const items = data.conversations || [];
        if (!items.length) {
          list.innerHTML = '<div style="color:#94a3b8;font-size:13px;text-align:center;padding:18px;">Chưa tìm thấy phiên Antigravity nào.</div>';
          return;
        }
        list.innerHTML = items.map(c => {
          const title = (c.title || c.id).replace(/</g, '&lt;');
          const lastU = (c.last_user || '').replace(/</g, '&lt;');
          const arts = (c.artifacts && c.artifacts.length) ? (' • 📄 ' + c.artifacts.join(', ')) : '';
          return `
            <div style="background:#1e293b;border:1px solid #334155;border-radius:10px;padding:10px 12px;display:flex;flex-direction:column;gap:6px;">
              <div style="font-weight:600;font-size:13px;color:#f1f5f9;">${title}</div>
              <div style="font-size:11px;color:#94a3b8;">🕒 ${c.updated_at || ''} • ${c.turns || 0} lượt${arts}</div>
              ${lastU ? `<div style="font-size:12px;color:#cbd5e1;opacity:0.85;">"${lastU}"</div>` : ''}
              <div style="display:flex;gap:8px;margin-top:2px;">
                <button onclick="runAgyHandoff('${c.id}', true)" style="flex:1;padding:7px 10px;border:none;border-radius:8px;background:#0ea5e9;color:#082f49;font-weight:700;font-size:12px;cursor:pointer;">⚡ Làm tiếp ngay</button>
                <button onclick="runAgyHandoff('${c.id}', false)" style="padding:7px 10px;border:1px solid #475569;border-radius:8px;background:transparent;color:#cbd5e1;font-size:12px;cursor:pointer;">Chỉ nạp ngữ cảnh</button>
              </div>
            </div>
          `;
        }).join('');
      } catch (e) {
        list.innerHTML = '<div style="color:#f87171;font-size:13px;text-align:center;padding:18px;">Lỗi đọc dữ liệu Antigravity: ' + e + '</div>';
      }
    }

    async function runAgyHandoff(convId, autoSend) {
      closeHandoffModal();
      try {
        const res = await fetch('/api/agy/handoff', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ conv_id: convId || 'latest' })
        });
        const data = await res.json();
        if (!data.ok || !data.session) {
          alert(data.error || 'Không thể tiếp sức phiên này.');
          return;
        }
        renderSessionData(data.session);
        loadSessionsList();
        const inp = document.getElementById('msg-input');
        if (inp) {
          inp.value = data.suggested_prompt || 'Hãy tiếp tục xử lý công việc dang dở ở trên.';
          inp.focus();
          if (autoSend && typeof sendMessage === 'function') {
            sendMessage();
          }
        }
      } catch (e) {
        alert('Lỗi kết nối khi tiếp sức: ' + e);
      }
    }

    // Build static Timeline card for saved history messages
    function buildSavedTimelineCard(steps, elapsed) {
      const card = document.createElement('div');
      card.className = 'tl-card collapsed';

      const errCount = steps.filter(s => s.status === 'error' || s.status === 'timeout').length;
      const hasErr = errCount > 0;
      const allErr = steps.length > 0 && errCount === steps.length;
      const hasCancel = steps.some(s => s.status === 'cancelled');
      const pulseClass = hasCancel ? 'cancelled' : (hasErr ? 'error' : 'done');
      const icon = hasCancel ? '⏹️' : (allErr ? '❌' : (hasErr ? '⚠️' : '✅'));
      const timeLabel = elapsed ? ` • ${fmtDuration(elapsed)}` : '';
      const labelTxt = allErr
        ? `Thất bại (${errCount}/${steps.length} bước lỗi)${timeLabel}`
        : (hasErr ? `Có lỗi (${errCount}/${steps.length} bước lỗi)${timeLabel}` : `${steps.length} bước thực thi${timeLabel}`);

      const header = document.createElement('div');
      header.className = 'tl-header';
      header.innerHTML = `
        <div class="tl-header-left">
          <span class="tl-pulse ${pulseClass}"></span>
          <span class="tl-status-text">${icon} ${labelTxt}</span>
        </div>
        <div class="tl-header-right">
          <span class="tl-chevron">▼</span>
        </div>
      `;
      header.onclick = () => card.classList.toggle('collapsed');
      card.appendChild(header);

      const body = document.createElement('div');
      body.className = 'tl-body';

      steps.forEach((step, idx) => {
        const st = step.status || 'done';
        const stepDiv = document.createElement('div');
        stepDiv.className = 'tl-step ' + st + ' step-collapsed';
        const label = step.label || `[${step.tool || 'tool'}]`;
        const badgeCls = st === 'done' ? 'tl-badge-ok' : (st === 'cancelled' || st === 'timeout' ? 'tl-badge-warn' : 'tl-badge-err');
        const badgeTxt = st === 'done' ? 'Xong' : (st === 'cancelled' ? 'Dừng' : (st === 'timeout' ? 'Timeout' : 'Lỗi'));
        const elTxt = step.elapsed != null ? fmtDuration(step.elapsed) : '';

        let cmdHtml = '';
        if (step.tool === 'run_command' && step.args && step.args.command) {
          cmdHtml = `<div class="tl-cmd-line">$ ${escapeHtml(step.args.command)}</div>`;
        } else if (step.args && Object.keys(step.args).length) {
          cmdHtml = `<div class="tl-cmd-line">${escapeHtml(JSON.stringify(step.args))}</div>`;
        }

        let resText = '';
        if (step.result) {
          if (typeof step.result === 'string') {
            resText = step.result;
          } else if (step.tool === 'run_command') {
            const parts = [];
            if (step.result.stdout) parts.push(step.result.stdout);
            if (step.result.stderr) parts.push('[stderr]\n' + step.result.stderr);
            if (step.result.note) parts.push(step.result.note);
            if (step.result.error) parts.push(step.result.error);
            resText = parts.join('\n').trim() || `(exit=${step.result.exit_code ?? 0})`;
          } else {
            resText = JSON.stringify(step.result, null, 2);
          }
        }

        stepDiv.innerHTML = `
          <span class="tl-dot"></span>
          <div class="tl-step-head">
            <span class="tl-step-title">#${idx + 1} ${escapeHtml(label)}</span>
            <span class="tl-step-meta">
              ${elTxt ? `<span>${elTxt}</span>` : ''}
              <span class="tl-badge ${badgeCls}">${badgeTxt}</span>
              <span class="tl-step-chevron">▼</span>
            </span>
          </div>
          <div class="tl-step-detail">
            ${cmdHtml}
            ${resText ? `<div class="tl-term">${escapeHtml(resText)}</div>` : ''}
          </div>
        `;
        stepDiv.querySelector('.tl-step-head').onclick = () => stepDiv.classList.toggle('step-collapsed');
        body.appendChild(stepDiv);
      });

      card.appendChild(body);
      return card;
    }

    // Render loaded session
    function renderSessionData(sessionData) {
      chatBox.innerHTML = '';
      currentSessionId = sessionData.id;
      if (sessionData.messages && sessionData.messages.length > 0) {
        sessionData.messages.forEach(renderSingleMessage);
      }
      scrollToBottom();
    }

    function renderSingleMessage(msg) {
      if (msg.role === 'user') {
        const userMsgDiv = document.createElement('div');
        userMsgDiv.className = 'msg user';

        const imgList = (msg.images && msg.images.length) ? msg.images : (msg.image ? [msg.image] : []);
        imgList.forEach(imgObj => {
          const im = document.createElement('img');
          im.src = imgObj.url || ('data:' + imgObj.mime_type + ';base64,' + imgObj.data);
          im.className = 'msg-img';
          userMsgDiv.appendChild(im);
        });
        if (msg.file_name) {
          const fCard = document.createElement('div');
          fCard.style.cssText = 'background:rgba(0,0,0,0.3);padding:6px 10px;border-radius:8px;margin-bottom:6px;font-size:0.84rem;display:flex;align-items:center;gap:6px;';
          fCard.innerHTML = `📄 <b>${escapeHtml(msg.file_name)}</b>`;
          userMsgDiv.appendChild(fCard);
        }
        if (msg.text) {
          const t = document.createElement('div');
          t.innerHTML = escapeHtml(msg.text).replace(/\n/g, '<br>');
          userMsgDiv.appendChild(t);
        }
        chatBox.appendChild(userMsgDiv);
        return userMsgDiv;
      } else {
        const botMsg = document.createElement('div');
        botMsg.className = 'msg bot';

        if (msg.steps && msg.steps.length > 0) {
          botMsg.appendChild(buildSavedTimelineCard(msg.steps, msg.elapsed));
        }

        if (msg.text) {
          const contentDiv = document.createElement('div');
          contentDiv.className = 'msg-content';
          contentDiv.innerHTML = formatMarkdown(msg.text);
          botMsg.appendChild(contentDiv);
          appendCopyButton(botMsg, msg.text);
        }
        chatBox.appendChild(botMsg);
        return botMsg;
      }
    }

    function appendCopyButton(botMsg, rawText) {
      if (!botMsg || !rawText) return;
      const old = botMsg.querySelector('.msg-footer');
      if (old) old.remove();
      const footer = document.createElement('div');
      footer.className = 'msg-footer';
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'msg-copy-btn';
      btn.innerText = '📋 Copy';
      btn.onclick = async () => {
        const text = String(rawText);
        let ok = false;
        try {
          if (navigator.clipboard && window.isSecureContext) {
            await navigator.clipboard.writeText(text);
            ok = true;
          }
        } catch(e) {}
        if (!ok) {
          try {
            const ta = document.createElement('textarea');
            ta.value = text;
            ta.style.position = 'fixed';
            ta.style.top = '-9999px';
            ta.style.left = '-9999px';
            document.body.appendChild(ta);
            ta.focus();
            ta.select();
            ok = document.execCommand('copy');
            ta.remove();
          } catch(e) {}
        }
        btn.classList.add('copied');
        btn.innerText = ok ? '✅ Đã copy' : '❌ Lỗi copy';
        setTimeout(() => {
          btn.classList.remove('copied');
          btn.innerText = '📋 Copy';
        }, 1800);
      };
      footer.appendChild(btn);
      botMsg.appendChild(footer);
    }

    let activePlanTaskId = null;

    async function refreshTaskPlanBar() {
      const bar = document.getElementById('task-plan-bar');
      if (!bar) return;
      try {
        const res = await fetch('/api/task_states');
        const data = await res.json();
        const tasks = (data && data.tasks) || [];
        const active = tasks.find(t =>
          (t.status === 'running' || t.status === 'in_progress' || t.status === 'paused') &&
          (!currentSessionId || t.session_id === currentSessionId)
        );
        if (!active) {
          activePlanTaskId = null;
          bar.style.display = 'none';
          return;
        }
        activePlanTaskId = active.task_id;
        const steps = active.steps || [];
        const doneCount = steps.filter(s => s.status === 'done').length;
        document.getElementById('task-plan-title').innerText = active.goal || 'Nhiệm vụ đang chạy';
        document.getElementById('task-plan-progress').innerText = `${doneCount}/${steps.length} bước`;
        bar.style.display = 'flex';
      } catch(e) {
        bar.style.display = 'none';
      }
    }

    async function resumeActivePlan() {
      if (!activePlanTaskId) return;
      try {
        const res = await fetch('/api/task_states/resume', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ task_id: activePlanTaskId })
        });
        const data = await res.json();
        if (data && data.resume_prompt) {
          userInput.value = data.resume_prompt;
          handleSend();
        }
      } catch(e) {}
    }

    async function dismissActivePlan() {
      if (!activePlanTaskId) return;
      try {
        await fetch('/api/task_states/dismiss', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ task_id: activePlanTaskId })
        });
        activePlanTaskId = null;
        document.getElementById('task-plan-bar').style.display = 'none';
      } catch(e) {}
    }

    async function loadActiveSession() {
      try {
        const res = await fetch('/api/session/active');
        renderSessionData(await res.json());
        refreshTaskPlanBar();
      } catch(e) {}
    }

    // Quota Ring Updates
    const CIRCUMFERENCE = 81.68;
    function updateQuotaUI(q) {
      if (!q) return;
      const ring = document.getElementById('quota-ring');
      const badge = document.getElementById('model-badge');
      const pct = Math.max(0, Math.min(100, q.remaining_percent || 100));
      ring.style.strokeDashoffset = CIRCUMFERENCE * (1 - pct / 100);

      let color = '#22c55e';
      if (pct <= 20) color = '#ef4444';
      else if (pct <= 50) color = '#f59e0b';
      ring.style.stroke = color;

      const provShort = q.active_provider_short || 'Gemini';
      const isPro = (q.agent_mode === 'pro');
      const modePrefix = isPro ? '🧠 ' : '';
      let shortName = (q.active_model || 'ai').split('/').pop().replace('gemini-', '').replace('-latest', '').replace(':free', '');
      badge.innerText = (q.active_provider && q.active_provider !== 'gemini')
        ? `${modePrefix}${provShort}: ${shortName}`
        : `${modePrefix}${shortName} (${pct}%)`;

      const mFast = document.getElementById('mode-btn-fast');
      const mPro = document.getElementById('mode-btn-pro');
      if (mFast && mPro) {
        mFast.className = 'provider-btn' + (!isPro ? ' active' : '');
        mPro.className = 'provider-btn' + (isPro ? ' active' : '');
      }

      document.getElementById('m-active').innerText = q.active_model;
      document.getElementById('m-pct').innerText = `${pct}%`;
      document.getElementById('m-reqs').innerText = `${q.used_today} / ${q.limit_today}`;
      document.getElementById('m-tokens').innerText = (q.tokens_used || 0).toLocaleString();
      document.getElementById('m-key').innerText = q.active_provider_name || `Key #${q.active_key_index}`;

      const pGrid = document.getElementById('provider-grid');
      if (pGrid && Array.isArray(q.providers)) {
        pGrid.innerHTML = '';
        const icons = {
          gemini: '🔵', openrouter: '🟣', groq: '⚡',
          openai: '🟢', deepseek: '🐋', anthropic: '🟠',
          xai: '⚫', cerebras: '🔷', nvidia: '💚'
        };
        q.providers.forEach(p => {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'provider-btn' + (p.active ? ' active' : '');
          btn.onclick = () => switchProvider(p.id);
          btn.innerHTML = `
            <div class="provider-btn-main">
              <span class="provider-btn-name">${icons[p.id] || '🔑'} ${escapeHtml(p.name)}</span>
              <span class="provider-btn-key">${escapeHtml(p.masked_key)} • ${escapeHtml(p.default_model)}</span>
            </div>
            <span class="badge ${p.active ? 'badge-active' : 'badge-available'}">${p.active ? 'Đang chọn' : 'Chọn'}</span>
          `;
          pGrid.appendChild(btn);
        });
      }

      window._lastQuotaInfo = q;
      if (window._catalogProvider && window._catalogProvider !== q.active_provider) {
        window._catalogProvider = null;
        window._catalogModels = null;
        const ms = document.getElementById('m-search');
        const st = document.getElementById('m-load-status');
        if (ms) { ms.value = ''; ms.style.display = 'none'; }
        if (st) { st.style.display = 'none'; }
      }
      if (window._catalogProvider === q.active_provider && Array.isArray(window._catalogModels)) {
        filterModelList();
      } else {
        const listKeys = q.models_status ? Object.keys(q.models_status) : [];
        renderModelList(listKeys, q.active_model, q.models_status || {});
      }
    }

    function renderModelList(modelNames, activeModel, statusMap) {
      const list = document.getElementById('m-list');
      if (!list) return;
      list.innerHTML = '';
      if (!modelNames || !modelNames.length) {
        list.innerHTML = '<div style="font-size:0.78rem;color:#64748b;padding:6px 0;">Không tìm thấy model phù hợp.</div>';
        return;
      }
      modelNames.forEach(m => {
        const st = (m === activeModel) ? 'active' : ((statusMap && statusMap[m]) || 'available');
        const row = document.createElement('div');
        row.className = 'model-item' + (st === 'active' ? ' is-active' : '');
        row.title = 'Bấm để chọn model: ' + m;
        row.onclick = () => selectModel(m);
        let stText = 'Chọn', bClass = 'badge badge-available';
        if (st === 'active') { stText = '✓ Đang dùng'; bClass = 'badge badge-active'; }
        else if (st === 'exhausted') { stText = 'Hết Quota'; bClass = 'badge badge-exhausted'; }
        row.innerHTML = `<span class="model-item-name">${escapeHtml(m)}</span><span class="${bClass}">${stText}</span>`;
        list.appendChild(row);
      });
    }

    async function selectModel(modelName) {
      if (!modelName) return;
      try {
        const res = await fetch('/api/model', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ model: modelName })
        });
        const data = await res.json();
        if (data && !data.error) {
          updateQuotaUI(data);
        }
      } catch(e) {}
    }

    async function resetProviderModels() {
      const st = document.getElementById('m-load-status');
      const searchEl = document.getElementById('m-search');
      try {
        const res = await fetch('/api/model/reset', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: '{}'
        });
        const data = await res.json();
        if (data && !data.error) {
          window._catalogProvider = null;
          window._catalogModels = null;
          if (searchEl) { searchEl.value = ''; searchEl.style.display = 'none'; }
          updateQuotaUI(data);
          if (st) {
            st.style.display = 'block';
            st.style.color = '#fbbf24';
            st.innerText = '↩️ Đã khôi phục danh sách model tuyển chọn mặc định!';
          }
        }
      } catch(e) {}
    }

    async function loadAllProviderModels() {
      const btn = document.getElementById('load-models-btn');
      const st = document.getElementById('m-load-status');
      const searchEl = document.getElementById('m-search');
      if (btn) { btn.disabled = true; btn.innerText = '⏳ Đang tải...'; }
      if (st) { st.style.display = 'block'; st.style.color = '#94a3b8'; st.innerText = 'Đang lấy danh sách model trực tiếp từ hãng...'; }
      try {
        const res = await fetch('/api/provider/models');
        const data = await res.json();
        if (data && Array.isArray(data.models) && data.models.length > 0) {
          window._catalogProvider = data.provider;
          window._catalogModels = data.models;
          if (searchEl) { searchEl.style.display = 'block'; searchEl.value = ''; }
          if (st) {
            st.style.color = '#4ade80';
            st.innerText = `✅ Đã tải ${data.models.length}/${data.total || data.models.length} model từ hãng. Bấm chọn bất kỳ model nào bên dưới:`;
          }
          const q = window._lastQuotaInfo || {};
          renderModelList(data.models, data.active_model || q.active_model, q.models_status || {});
        } else {
          if (st) { st.style.color = '#f87171'; st.innerText = (data && data.error) || '⚠️ Không tải được danh sách model từ hãng.'; }
        }
      } catch(e) {
        if (st) { st.style.color = '#f87171'; st.innerText = '❌ Lỗi kết nối khi tải danh sách model.'; }
      } finally {
        if (btn) { btn.disabled = false; btn.innerText = '🔄 Tải DS từ hãng'; }
      }
    }

    function filterModelList() {
      const q = window._lastQuotaInfo || {};
      const query = ((document.getElementById('m-search') || {}).value || '').trim().toLowerCase();
      const base = (window._catalogProvider === q.active_provider && Array.isArray(window._catalogModels))
        ? window._catalogModels
        : (q.models_status ? Object.keys(q.models_status) : []);
      const filtered = query ? base.filter(m => m.toLowerCase().includes(query)) : base;
      renderModelList(filtered, q.active_model, q.models_status || {});
    }

    async function switchMode(mode) {
      try {
        const res = await fetch('/api/mode', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ mode })
        });
        const data = await res.json();
        if (data && !data.error) {
          updateQuotaUI(data);
        }
      } catch(e) {}
    }

    async function switchProvider(pid) {
      try {
        const res = await fetch('/api/provider', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ provider: pid })
        });
        const data = await res.json();
        if (data && !data.error) {
          updateQuotaUI(data);
        }
      } catch(e) {}
    }

    function previewDetectedProvider() {
      const k = (document.getElementById('key-input-val').value || '').trim();
      const b = document.getElementById('key-detect-badge');
      if (!b) return;
      if (!k) { b.style.display = 'none'; return; }
      let label = '';
      if (k.startsWith('AIza')) label = '🔵 Tự nhận diện: Google Gemini';
      else if (k.startsWith('sk-or-')) label = '🟣 Tự nhận diện: OpenRouter';
      else if (k.startsWith('gsk_')) label = '⚡ Tự nhận diện: Groq';
      else if (k.startsWith('sk-ant-')) label = '🟠 Tự nhận diện: Anthropic Claude';
      else if (k.startsWith('xai-')) label = '⚫ Tự nhận diện: xAI (Grok)';
      else if (k.startsWith('csk-')) label = '🔷 Tự nhận diện: Cerebras';
      else if (k.startsWith('nvapi-')) label = '💚 Tự nhận diện: NVIDIA NIM';
      else if (k.startsWith('sk-proj-')) label = '🟢 Tự nhận diện: OpenAI (GPT)';
      else if (k.startsWith('sk-')) label = '🟢 Tự nhận diện: OpenAI hoặc 🐋 DeepSeek (sẽ tự kiểm tra)';
      else label = '⚠️ Chưa nhận diện được tiền tố Key này';
      b.innerText = label;
      b.style.display = 'block';
    }

    async function verifyAndSaveKey() {
      const apiKey = document.getElementById('key-input-val').value.trim();
      const customModel = document.getElementById('key-model-val').value.trim();
      const btn = document.getElementById('key-save-btn');
      const st = document.getElementById('key-verify-status');
      st.style.display = 'block';
      if (!apiKey) {
        st.style.color = '#f87171';
        st.innerText = '❌ Vui lòng dán API Key trước khi kiểm tra.';
        return;
      }
      btn.disabled = true;
      btn.innerText = '⏳ Đang tự nhận diện & kiểm tra sống...';
      st.style.color = '#94a3b8';
      st.innerText = 'Đang gửi yêu cầu xác thực trực tiếp...';
      try {
        const res = await fetch('/api/provider/key', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ provider: 'auto', api_key: apiKey, custom_model: customModel })
        });
        const data = await res.json();
        if (data && data.ok) {
          st.style.color = '#4ade80';
          st.innerText = data.message || '✅ Key hợp lệ và đã thêm vào danh sách!';
          document.getElementById('key-input-val').value = '';
          previewDetectedProvider();
          if (data.quota_info) updateQuotaUI(data.quota_info);
        } else {
          st.style.color = '#f87171';
          st.innerText = (data && data.error) || '❌ Key không hợp lệ.';
        }
      } catch(e) {
        st.style.color = '#f87171';
        st.innerText = '❌ Lỗi kết nối tới máy chủ cục bộ.';
      } finally {
        btn.disabled = false;
        btn.innerText = '🔍 Tự nhận diện, Kiểm tra sống & Lưu Key';
      }
    }

    function openQuotaModal() {
      fetch('/status').then(r => r.json()).then(updateQuotaUI).catch(()=>{});
      document.getElementById('quota-modal').style.display = 'flex';
    }
    function closeQuotaModal(e, force=false) {
      if (force || e.target.id === 'quota-modal') {
        document.getElementById('quota-modal').style.display = 'none';
      }
    }
    function confirmResetQuota() {
      if (confirm('Bạn có chắc muốn đặt lại bộ đếm ước lượng này về 0?')) {
        fetch('/api/reset_quota', { method: 'POST' }).then(r => r.json()).then(updateQuotaUI).catch(()=>{});
      }
    }

    // Auto-expand textarea
    function adjustInputHeight() {
      userInput.style.height = '42px';
      const scrollH = userInput.scrollHeight;
      if (scrollH > 42) userInput.style.height = Math.min(scrollH, 130) + 'px';
    }
    userInput.addEventListener('input', adjustInputHeight);

    // Multi-file attachments (tự nhận diện ảnh + nén nhẹ ảnh chụp màn hình để Vision đọc nhanh & sắc nét)
    function compressImageDataUrl(dataUrl, fallbackMime) {
      return new Promise((resolve) => {
        const img = new Image();
        img.onload = () => {
          try {
            const MAX_DIM = 1600;
            let w = img.naturalWidth || img.width;
            let h = img.naturalHeight || img.height;
            if (w <= MAX_DIM && h <= MAX_DIM && dataUrl.length < 900000) {
              resolve({ mime: fallbackMime || 'image/jpeg', url: dataUrl });
              return;
            }
            const scale = Math.min(1, MAX_DIM / Math.max(w, h));
            const canvas = document.createElement('canvas');
            canvas.width = Math.max(1, Math.round(w * scale));
            canvas.height = Math.max(1, Math.round(h * scale));
            const ctx = canvas.getContext('2d');
            ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
            const outUrl = canvas.toDataURL('image/jpeg', 0.86);
            resolve({ mime: 'image/jpeg', url: outUrl });
          } catch (e) {
            resolve({ mime: fallbackMime || 'image/jpeg', url: dataUrl });
          }
        };
        img.onerror = () => resolve({ mime: fallbackMime || 'image/jpeg', url: dataUrl });
        img.src = dataUrl;
      });
    }

    function readOneFile(file) {
      return new Promise((resolve) => {
        const isImage = (file.type && file.type.startsWith('image/')) || /\.(png|jpe?g|webp|gif|bmp)$/i.test(file.name || '');
        const reader = new FileReader();
        reader.onerror = () => resolve(null);
        if (isImage) {
          reader.onload = async (e) => {
            const rawUrl = e.target.result;
            const res = await compressImageDataUrl(rawUrl, file.type || 'image/jpeg');
            resolve({
              type: 'image', name: file.name, size: file.size,
              mime_type: res.mime,
              data: res.url.split(',')[1], url: res.url
            });
          };
          reader.readAsDataURL(file);
        } else {
          reader.onload = (e) => resolve({
            type: 'file', name: file.name, size: file.size,
            mime_type: file.type || 'text/plain', content: e.target.result
          });
          reader.readAsText(file);
        }
      });
    }

    async function handleFile(event) {
      const files = Array.from(event.target.files || []);
      event.target.value = '';
      if (!files.length) return;
      const room = MAX_ATTACHMENTS - attachedItems.length;
      if (room <= 0) { alert('Tối đa ' + MAX_ATTACHMENTS + ' tệp mỗi lần gửi.'); return; }
      const results = await Promise.all(files.slice(0, room).map(readOneFile));
      results.forEach(r => { if (r) attachedItems.push(r); });
      renderPreview();
    }

    function renderPreview() {
      previewList.innerHTML = '';
      if (!attachedItems.length) {
        previewContainer.style.display = 'none';
        previewCount.innerText = '';
        return;
      }
      attachedItems.forEach((it, idx) => {
        const chip = document.createElement('div');
        chip.className = 'preview-chip';
        if (it.type === 'image') {
          const im = document.createElement('img'); im.src = it.url; chip.appendChild(im);
        } else {
          const ic = document.createElement('div'); ic.className = 'chip-icon'; ic.innerText = '📄'; chip.appendChild(ic);
        }
        const nm = document.createElement('span'); nm.className = 'chip-name'; nm.innerText = it.name; chip.appendChild(nm);
        const x = document.createElement('button'); x.className = 'chip-x'; x.innerText = '✕'; x.onclick = () => removeAttachment(idx); chip.appendChild(x);
        previewList.appendChild(chip);
      });
      previewCount.innerText = attachedItems.length + ' tệp';
      previewContainer.style.display = 'flex';
    }

    function removeAttachment(idx) {
      if (typeof idx === 'number') attachedItems.splice(idx, 1);
      else attachedItems = [];
      renderPreview();
    }

    // Markdown Formatter
    function formatMarkdown(text) {
      if (!text) return '';
      let escaped = escapeHtml(text);
      escaped = escaped.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, (m, lang, code) => `<pre><code>${code.trim()}</code></pre>`);
      escaped = escaped.replace(/`([^`]+)`/g, '<code>$1</code>');
      escaped = escaped.replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>');
      escaped = escaped.replace(/__([^_]+)__/g, '<b>$1</b>');
      escaped = escaped.replace(/\*([^*]+)\*/g, '<i>$1</i>');
      escaped = escaped.replace(/^\* (.*$)/gim, '<ul><li>$1</li></ul>');
      escaped = escaped.replace(/<\/ul>\s*<ul>/g, '');
      const parts = escaped.split(/(<pre>[\s\S]*?<\/pre>)/g);
      for (let i = 0; i < parts.length; i++) {
        if (!parts[i].startsWith('<pre>')) parts[i] = parts[i].replace(/\n/g, '<br>');
      }
      return parts.join('');
    }

    function escapeHtml(str) {
      if (str === null || str === undefined) return '';
      return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
    }

    // TTS Engine
    function cleanTextForTTS(text) {
      if (!text) return '';
      return text
        .replace(/```[\s\S]*?```/g, ' ')
        .replace(/`([^`]+)`/g, '$1')
        .replace(/\*\*([^*]+)\*\*/g, '$1')
        .replace(/__([^_]+)__/g, '$1')
        .replace(/\*([^*]+)\*/g, '$1')
        .replace(/#+\s*/g, '')
        .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
        .replace(/<[^>]*>/g, '')
        .replace(/[•\-\*]/g, ' ')
        .replace(/\n+/g, '. ')
        .replace(/\s+/g, ' ')
        .trim();
    }

    let ttsSessionToken = 0;
    window._activeUtterance = null;

    function showStopTTSButton(targetMsgEl) {
      document.querySelectorAll('.tts-ctrl').forEach(el => el.remove());
      if (!targetMsgEl) return;
      const ctrl = document.createElement('div');
      ctrl.className = 'tts-ctrl';
      ctrl.innerHTML = '<button type="button" class="tts-stop-btn" onclick="stopSpeaking()">⏹️ Dừng đọc</button>';
      targetMsgEl.appendChild(ctrl);
      scrollToBottom();
    }

    function stopSpeaking() {
      ttsSessionToken++;
      window._activeUtterance = null;
      if ('speechSynthesis' in window) {
        try {
          window.speechSynthesis.cancel();
        } catch(e) {}
      }
      fetch('/api/tts_stop', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}'
      }).catch(()=>{});
      document.querySelectorAll('.tts-ctrl').forEach(el => el.remove());
    }

    function splitTTSSentences(text) {
      const raw = text.split(/(?<=[.!?;:\n])\s+/).map(s => s.trim()).filter(Boolean);
      const chunks = [];
      for (const s of raw) {
        if (s.length <= 180) {
          chunks.push(s);
        } else {
          // Cắt tiếp theo dấu phẩy hoặc khoảng trắng nếu câu quá dài
          let cur = '';
          for (const w of s.split(/\s+/)) {
            if ((cur + ' ' + w).trim().length > 160 && cur) {
              chunks.push(cur.trim());
              cur = w;
            } else {
              cur = cur ? (cur + ' ' + w) : w;
            }
          }
          if (cur.trim()) chunks.push(cur.trim());
        }
      }
      return chunks;
    }

    function speakText(text, targetMsgEl, engine) {
      ttsSessionToken++;
      const myToken = ttsSessionToken;
      showStopTTSButton(targetMsgEl);
      if (engine === 'termux') return;
      if (!('speechSynthesis' in window)) return;
      try {
        window.speechSynthesis.cancel();
        window.speechSynthesis.resume();
      } catch(e) {}
      const clean = cleanTextForTTS(text);
      if (!clean) {
        document.querySelectorAll('.tts-ctrl').forEach(el => el.remove());
        return;
      }
      const chunks = splitTTSSentences(clean);
      if (!chunks.length) return;
      const voices = window.speechSynthesis.getVoices();
      const viVoice = voices.find(v => v.lang && (v.lang.startsWith('vi') || v.lang.includes('VIE')));

      let idx = 0;
      function speakNext() {
        if (myToken !== ttsSessionToken) return;
        if (idx >= chunks.length) {
          window._activeUtterance = null;
          document.querySelectorAll('.tts-ctrl').forEach(el => el.remove());
          return;
        }
        const utter = new SpeechSynthesisUtterance(chunks[idx++]);
        utter.lang = 'vi-VN';
        if (viVoice) utter.voice = viVoice;
        window._activeUtterance = utter;
        utter.onend = () => {
          if (myToken !== ttsSessionToken) return;
          speakNext();
        };
        utter.onerror = () => {
          if (myToken !== ttsSessionToken) return;
          window._activeUtterance = null;
          document.querySelectorAll('.tts-ctrl').forEach(el => el.remove());
        };
        try {
          window.speechSynthesis.speak(utter);
        } catch(e) {
          document.querySelectorAll('.tts-ctrl').forEach(el => el.remove());
        }
      }

      setTimeout(speakNext, 60);
    }

    // Standard Android PWA Notifications (không dùng Web Audio / HTML5 Audio để không làm nhỏ nhạc YouTube)
    function updateNotifBtn() {
      const btn = document.getElementById('notif-btn');
      if (!btn) return;
      if ('Notification' in window && Notification.permission === 'granted') {
        btn.classList.add('active');
        btn.title = 'Thông báo: ĐANG BẬT';
      } else {
        btn.classList.remove('active');
        btn.title = 'Nhấn để bật thông báo khi xong việc';
      }
    }

    function toggleNotifPermission() {
      if (!('Notification' in window)) { alert('Trình duyệt không hỗ trợ Web Notification.'); return; }
      if (Notification.permission === 'granted') {
        if (navigator.vibrate) navigator.vibrate([200, 100, 200]);
        notifyTaskComplete('Thông báo đang hoạt động bình thường!');
        return;
      }
      Notification.requestPermission().then(perm => {
        updateNotifBtn();
        if (perm === 'granted') notifyTaskComplete('Đã kích hoạt thông báo nền thành công!');
      });
    }

    const swWatchedRuns = new Set();
    const swNotifiedRuns = new Set();
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.addEventListener('message', (event) => {
        const msg = event.data || {};
        if (msg.type === 'SW_NOTIFIED' && msg.runId) {
          swNotifiedRuns.add(msg.runId);
          if (navigator.vibrate) { try { navigator.vibrate([250, 100, 250]); } catch(e) {} }
        }
      });
    }

    function watchRunInSW(runId) {
      if (!runId || !('serviceWorker' in navigator)) return;
      navigator.serviceWorker.ready.then((reg) => {
        if (reg && reg.active) {
          swWatchedRuns.add(runId);
          reg.active.postMessage({ type: 'WATCH_RUN', runId: runId });
        }
      }).catch(() => {});
    }

    function notifyTaskComplete(text, runId, stepsCount) {
      if (navigator.vibrate) { try { navigator.vibrate([250, 100, 250]); } catch(e) {} }
      // Nếu Service Worker đã nhận theo dõi runId này -> chỉ để duy nhất SW bắn thông báo, tuyệt đối không bắn trùng!
      if (runId && (swWatchedRuns.has(runId) || swNotifiedRuns.has(runId))) return;
      const cleanText = (text || 'Đã hoàn thành công việc!').replace(/```[\s\S]*?```/g, ' ').replace(/<[^>]*>/g, '').replace(/[*_#`]/g, '').replace(/\s+/g, ' ').trim();
      const snippet = cleanText.length > 120 ? cleanText.substring(0, 120) + '...' : cleanText;
      const title = (stepsCount && stepsCount > 0) ? `⚡ Termux AI • Xong (${stepsCount} bước)` : '⚡ Termux AI';
      const tag = runId ? ('termux-task-' + runId) : 'termux-task';
      if ('Notification' in window && Notification.permission === 'granted') {
        if (navigator.serviceWorker && navigator.serviceWorker.ready) {
          navigator.serviceWorker.ready.then(reg => {
            reg.showNotification(title, {
              body: snippet, icon: '/icon-192.png', badge: '/icon-192.png',
              vibrate: [250, 100, 250], silent: false, tag: tag, renotify: false
            });
          }).catch(() => { try { new Notification(title, { body: snippet, icon: '/icon-192.png' }); } catch(e) {} });
        } else {
          try { new Notification(title, { body: snippet, icon: '/icon-192.png' }); } catch(e) {}
        }
      }
    }

    // ============ LIVE TIMELINE CONTROLLER ============
    function createLiveBotMessage(targetSessionId) {
      const botMsg = document.createElement('div');
      botMsg.className = 'msg bot';

      const tlCard = document.createElement('div');
      tlCard.className = 'tl-card live';
      tlCard.innerHTML = `
        <div class="tl-header">
          <div class="tl-header-left">
            <span class="tl-pulse"></span>
            <span class="tl-status-text">🚀 Đang khởi tạo tác vụ...</span>
          </div>
          <div class="tl-header-right">
            <span class="tl-timer">0.0s</span>
            <button type="button" class="tl-stop-btn">⏹ Dừng</button>
            <span class="tl-chevron">▼</span>
          </div>
        </div>
        <div class="tl-body"></div>
      `;

      const header = tlCard.querySelector('.tl-header');
      header.onclick = () => tlCard.classList.toggle('collapsed');

      const contentDiv = document.createElement('div');
      contentDiv.className = 'msg-content';
      contentDiv.style.display = 'none';

      botMsg.appendChild(tlCard);
      botMsg.appendChild(contentDiv);
      chatBox.appendChild(botMsg);
      scrollToBottom();

      const pulseEl = tlCard.querySelector('.tl-pulse');
      const statusEl = tlCard.querySelector('.tl-status-text');
      const timerEl = tlCard.querySelector('.tl-timer');
      const stopBtnEl = tlCard.querySelector('.tl-stop-btn');
      const bodyEl = tlCard.querySelector('.tl-body');

      let cardRunId = null;
      let cancelPending = false;
      stopBtnEl.onclick = (e) => {
        e.stopPropagation();
        if (cardRunId) {
          cancelRun(cardRunId, stopBtnEl);
        } else {
          cancelPending = true;
          stopBtnEl.disabled = true;
          stopBtnEl.innerText = '⏳ Đang dừng...';
        }
      };

      const stepMap = {};
      const startTs = Date.now();
      const timerInterval = setInterval(() => {
        const sec = (Date.now() - startTs) / 1000;
        timerEl.innerText = fmtDuration(sec);
      }, 250);

      function addNoteStep(text) {
        const div = document.createElement('div');
        div.className = 'tl-step note';
        div.innerHTML = `
          <span class="tl-dot"></span>
          <div class="tl-step-head">
            <span class="tl-step-title">💭 ${escapeHtml(text)}</span>
          </div>
        `;
        bodyEl.appendChild(div);
        scrollToBottom();
      }

      function onEvent(ev) {
        if (!ev || !ev.type) return;
        const t = ev.type;

        if (t === 'run_start') {
          cardRunId = ev.run_id || null;
          if (cardRunId) {
            watchRunInSW(cardRunId);
          }
          if (cancelPending && cardRunId) {
            cancelRun(cardRunId, stopBtnEl);
          }
          if (ev.session_id && (!targetSessionId || targetSessionId === currentSessionId)) {
            currentSessionId = ev.session_id;
          }
          statusEl.innerText = '🧠 Đang gửi yêu cầu đến AI...';
        }
        else if (t === 'thinking') {
          statusEl.innerText = `🧠 ${ev.message || 'Đang phân tích...'}`;
        }
        else if (t === 'model_switch') {
          addNoteStep(`🔄 ${ev.message || 'Đang chuyển model dự phòng...'}`);
        }
        else if (t === 'assistant_note') {
          if (ev.text) addNoteStep(ev.text.split('\n')[0].slice(0, 140));
        }
        else if (t === 'tool_start') {
          const sid = ev.step_id;
          const label = ev.label || ev.tool;
          statusEl.innerText = `⚙️ ${label}`;

          // Thu gọn các bước cũ đã hoàn thành nếu người dùng chưa tự mở
          Object.values(stepMap).forEach(prev => {
            if (prev && !prev.userToggled && !prev.el.classList.contains('running')) {
              prev.el.classList.add('step-collapsed');
            }
          });

          const stepDiv = document.createElement('div');
          stepDiv.className = 'tl-step running';
          let cmdHtml = '';
          if (ev.tool === 'run_command' && ev.args && ev.args.command) {
            cmdHtml = `<div class="tl-cmd-line">$ ${escapeHtml(ev.args.command)}</div>`;
          } else if (ev.args && Object.keys(ev.args).length) {
            cmdHtml = `<div class="tl-cmd-line">${escapeHtml(JSON.stringify(ev.args))}</div>`;
          }

          stepDiv.innerHTML = `
            <span class="tl-dot"></span>
            <div class="tl-step-head">
              <span class="tl-step-title">#${ev.step_index || ''} ${escapeHtml(label)}</span>
              <span class="tl-step-meta">
                <span class="step-time">0s</span>
                <span class="tl-badge tl-badge-run">Đang chạy</span>
                <span class="tl-step-chevron">▼</span>
              </span>
            </div>
            <div class="tl-step-detail">
              ${cmdHtml}
              <div class="tl-term"></div>
            </div>
          `;
          const stObj = {
            el: stepDiv,
            timeEl: stepDiv.querySelector('.step-time'),
            badgeEl: stepDiv.querySelector('.tl-badge'),
            termEl: stepDiv.querySelector('.tl-term'),
            hasStreamed: false,
            userToggled: false
          };
          stepDiv.querySelector('.tl-step-head').onclick = () => {
            stObj.userToggled = true;
            stepDiv.classList.toggle('step-collapsed');
          };
          bodyEl.appendChild(stepDiv);
          stepMap[sid] = stObj;
          if (ev.tool === 'tts_speak') {
            showStopTTSButton(botMsg);
          }
          scrollToBottom();
        }
        else if (t === 'tool_output') {
          const st = stepMap[ev.step_id];
          if (st && ev.text) {
            st.hasStreamed = true;
            if (ev.stream === 'stderr') {
              const span = document.createElement('span');
              span.className = 'err-line';
              span.textContent = ev.text;
              st.termEl.appendChild(span);
            } else {
              st.termEl.appendChild(document.createTextNode(ev.text));
            }
            // Giữ terminal không quá nặng DOM
            if (st.termEl.textContent.length > 16000) {
              st.termEl.textContent = '...[Cắt bớt đầu]...\n' + st.termEl.textContent.slice(-12000);
            }
            st.termEl.scrollTop = st.termEl.scrollHeight;
            scrollToBottom();
          }
        }
        else if (t === 'tool_heartbeat') {
          const st = stepMap[ev.step_id];
          if (st && ev.elapsed != null) {
            st.timeEl.innerText = fmtDuration(ev.elapsed);
          }
        }
        else if (t === 'tool_end') {
          const st = stepMap[ev.step_id];
          if (st) {
            const status = ev.status || 'done';
            st.el.classList.remove('running');
            st.el.classList.add(status);
            st.timeEl.innerText = fmtDuration(ev.elapsed || 0);

            st.badgeEl.className = 'tl-badge ' + (
              status === 'done' ? 'tl-badge-ok' :
              (status === 'cancelled' || status === 'timeout' ? 'tl-badge-warn' : 'tl-badge-err')
            );
            const rcStr = (ev.exit_code !== null && ev.exit_code !== undefined && ev.exit_code !== 0) ? ` (${ev.exit_code})` : '';
            st.badgeEl.innerText = status === 'done' ? 'Xong' : (status === 'cancelled' ? 'Dừng' : (status === 'timeout' ? 'Timeout' : `Lỗi${rcStr}`));

            if (!st.hasStreamed && ev.result) {
              let txt = '';
              if (typeof ev.result === 'string') txt = ev.result;
              else if (ev.tool === 'run_command') {
                const p = [];
                if (ev.result.stdout) p.push(ev.result.stdout);
                if (ev.result.stderr) p.push('[stderr]\n' + ev.result.stderr);
                if (ev.result.note) p.push(ev.result.note);
                txt = p.join('\n').trim();
              } else {
                txt = JSON.stringify(ev.result, null, 2);
              }
              if (txt) st.termEl.textContent = txt;
            }

            // Tự động thu gọn tác vụ con về 1 dòng gọn gàng ngay khi xong
            if (!st.userToggled) {
              st.el.classList.add('step-collapsed');
            }
          }
          scrollToBottom();
        }
        else if (t === 'error') {
          addNoteStep(`❌ ${ev.message || 'Lỗi xử lý'}`);
        }
        else if (t === 'final') {
          finish(ev);
        }
      }

      function finish(finalData) {
        clearInterval(timerInterval);
        tlCard.classList.remove('live');
        if (stopBtnEl) stopBtnEl.remove();

        const stepsArr = finalData.steps || [];
        const stepsCount = stepsArr.length;
        const elapsed = finalData.elapsed != null ? finalData.elapsed : ((Date.now() - startTs) / 1000);
        const cancelled = !!finalData.cancelled;
        const errCount = stepsArr.filter(s => s.status === 'error' || s.status === 'timeout').length;
        const hasErr = errCount > 0;
        const allErr = stepsCount > 0 && errCount === stepsCount;

        timerEl.innerText = fmtDuration(elapsed);

        if (stepsCount === 0 && !cancelled && !hasErr) {
          // Trò chuyện bình thường không chạy tool -> ẩn thanh timeline trống cho gọn
          tlCard.remove();
        } else {
          pulseEl.className = 'tl-pulse ' + (cancelled ? 'cancelled' : (hasErr ? 'error' : 'done'));
          const icon = cancelled ? '⏹️' : (allErr ? '❌' : (hasErr ? '⚠️' : '✅'));
          statusEl.innerText = cancelled
            ? `${icon} Đã dừng tác vụ (${stepsCount} bước)`
            : (allErr
                ? `${icon} Thất bại (${errCount}/${stepsCount} bước lỗi)`
                : (hasErr
                    ? `${icon} Có lỗi (${errCount}/${stepsCount} bước lỗi)`
                    : `${icon} Hoàn thành (${stepsCount} bước)`));
          if (!cancelled && !hasErr) {
            tlCard.classList.add('collapsed');
          }
        }

        const replyText = finalData.reply || finalData.error || 'Đã hoàn thành.';
        contentDiv.style.display = 'block';
        contentDiv.innerHTML = formatMarkdown(replyText);
        appendCopyButton(botMsg, replyText);

        if (finalData.quota_info) updateQuotaUI(finalData.quota_info);
        refreshTaskPlanBar();
        if (finalData.session_id && (!targetSessionId || targetSessionId === currentSessionId)) {
          currentSessionId = finalData.session_id;
        }

        scrollToBottom();

        if (!cancelled) {
          notifyTaskComplete(replyText, cardRunId, stepsCount);
        }

        if (finalData.steps && finalData.steps.length > 0) {
          const ttsStep = finalData.steps.find(s => s.tool === 'tts_speak');
          if (ttsStep && ttsStep.args && ttsStep.args.text) {
            const ttsEngine = (ttsStep.result && ttsStep.result.engine) || 'browser';
            speakText(ttsStep.args.text, botMsg, ttsEngine);
          }
        }
      }

      function fail(errMsg) {
        clearInterval(timerInterval);
        tlCard.classList.remove('live');
        if (stopBtnEl) stopBtnEl.remove();
        pulseEl.className = 'tl-pulse error';
        statusEl.innerText = '❌ Mất kết nối hoặc lỗi xử lý';
        contentDiv.style.display = 'block';
        contentDiv.innerHTML = `<span style="color:#f87171;">⚠️ ${escapeHtml(errMsg)}</span>`;
        scrollToBottom();
      }

      return { onEvent, fail };
    }

    async function consumeSSEStream(res, live, state) {
      const reader = res.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const blocks = buffer.split('\n\n');
        buffer = blocks.pop();

        for (const block of blocks) {
          const lines = block.split('\n');
          for (const ln of lines) {
            if (ln.startsWith('data: ')) {
              try {
                const ev = JSON.parse(ln.slice(6));
                if (typeof ev._idx === 'number') state.lastIdx = ev._idx;
                if (ev.run_id) state.runId = ev.run_id;
                if (ev.type === 'final') state.receivedFinal = true;
                live.onEvent(ev);
              } catch(parseErr) {}
            }
          }
        }
      }
    }

    // Send Message via Resilient SSE Stream (hỗ trợ chạy song song nhiều đoạn chat cùng lúc)
    async function handleSend() {
      if ('Notification' in window && Notification.permission === 'default') {
        try { Notification.requestPermission().then(updateNotifBtn); } catch(e) {}
      }

      const text = userInput.value.trim();
      const items = attachedItems.slice();
      if (!text && !items.length) return;
      const imageItems = items.filter(i => i.type === 'image');
      const fileItems = items.filter(i => i.type === 'file');

      const targetSessionId = currentSessionId;

      userInput.value = '';
      adjustInputHeight();
      removeAttachment();

      renderSingleMessage({
        role: 'user',
        text: text,
        images: imageItems.map(i => ({ url: i.url })),
        file_name: fileItems.length ? fileItems.map(f => f.name).join(', ') : null
      });
      scrollToBottom();

      let fullMsg = text;
      if (fileItems.length) {
        fullMsg = fileItems.map(f => `[Tệp đính kèm: ${f.name}]:\n\`\`\`\n${f.content}\n\`\`\`\n\n`).join('') + text;
      }

      const payload = { message: fullMsg, session_id: targetSessionId };
      if (imageItems.length) {
        payload.images = imageItems.map(i => ({ mime_type: i.mime_type, data: i.data, name: i.name }));
        payload.image = payload.images[0];
      }
      if (fileItems.length) {
        payload.attached_file_name = fileItems.map(f => f.name).join(', ');
      }

      const live = createLiveBotMessage(targetSessionId);
      const streamState = { runId: null, lastIdx: -1, receivedFinal: false };

      try {
        const res = await fetch('/api/chat/stream', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });

        if (!res.ok || !res.body) {
          throw new Error('HTTP ' + res.status);
        }

        try {
          await consumeSSEStream(res, live, streamState);
        } catch (readErr) {
          if (readErr.name === 'AbortError') throw readErr;
        }

        // Nếu tab bị Android đóng băng khi chuyển sang YouTube làm đứt socket,
        // tự động nối lại stream theo run_id để lấy tiếp tiến độ/kết quả (server vẫn đang chạy!)
        let retries = 0;
        while (!streamState.receivedFinal && streamState.runId && retries < 25) {
          retries++;
          await new Promise(r => setTimeout(r, Math.min(2500, 600 * retries)));
          try {
            const reRes = await fetch(
              `/api/chat/events?run_id=${encodeURIComponent(streamState.runId)}&after=${streamState.lastIdx}`,
              { cache: 'no-store' }
            );
            if (reRes.ok && reRes.body) {
              await consumeSSEStream(reRes, live, streamState);
            } else if (reRes.status === 404) {
              break;
            }
          } catch (reErr) {
            // Tiếp tục chờ đến khi tab Chrome hoạt động lại
          }
        }

        if (!streamState.receivedFinal && targetSessionId === currentSessionId) {
          await loadActiveSession();
        }
      } catch (err) {
        if (err.name === 'AbortError') {
          live.fail('Đã hủy yêu cầu.');
        } else if (streamState.runId) {
          if (targetSessionId === currentSessionId) await loadActiveSession();
        } else {
          live.fail('Lỗi kết nối: ' + err.message);
        }
      }
    }

    userInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        handleSend();
      }
    });

    // Initial load
    fetch('/status').then(r => r.json()).then(updateQuotaUI).catch(()=>{});
    loadActiveSession();
    updateNotifBtn();
    if ('speechSynthesis' in window) {
      window.speechSynthesis.onvoiceschanged = () => {};
    }
  </script>
</body>
</html>
"""


# ----------------- CHAT SESSION PERSISTENCE HELPER -----------------
def _prepare_chat_turn(data):
    sid = data.get("session_id")
    session = session_manager.get_session(sid)
    if not session:
        session = session_manager.new_session("Đoạn chat mới")

    user_text = data.get("message", "") or data.get("prompt", "")
    img_list = data.get("images")
    if not isinstance(img_list, list) or not img_list:
        single_img = data.get("image")
        img_list = [single_img] if single_img else []
    img_list = [im for im in img_list if isinstance(im, dict) and im.get("data")]
    att_name = data.get("attached_file_name")

    if not session.get("messages") and user_text:
        clean_title = user_text[:32].strip().replace("\n", " ")
        if len(user_text) > 32:
            clean_title += "..."
        session["title"] = clean_title

    active_parts = []
    for im in img_list:
        active_parts.append({
            "inline_data": {
                "mime_type": im.get("mime_type", "image/jpeg"),
                "data": im["data"]
            }
        })
    if user_text:
        active_parts.append({"text": user_text})
    elif not active_parts:
        active_parts.append({"text": "Hãy phân tích nội dung này."})

    turn_messages = []
    sess_summary = (session.get("session_summary") or "").strip()
    if sess_summary:
        turn_messages.append({
            "role": "user",
            "parts": [{"text": f"[TÓM TẮT NGỮ CẢNH TRƯỚC ĐÓ CỦA ĐOẠN CHAT NÀY (chỉ thuộc dự án hiện tại)]:\n{sess_summary}"}]
        })
        turn_messages.append({
            "role": "model",
            "parts": [{"text": "Dạ, em đã nắm toàn bộ ngữ cảnh trước đó của đoạn chat này rồi ạ."}]
        })
    turn_messages.extend(list(session.get("gemini_history", [])))
    turn_messages.append({"role": "user", "parts": active_parts})

    return session, user_text, img_list, att_name, turn_messages


def _commit_chat_turn(session, user_text, img_list, att_name, result):
    final_reply = result.get("reply", "").strip()
    steps = result.get("steps", [])
    elapsed = result.get("elapsed", 0)
    sid = session.get("id")
    pending_title = session.get("title")

    with session_manager._lock:
        fresh = session_manager.get_session(sid) if sid else None
        target = fresh if fresh else session
        if pending_title and (not target.get("messages")) and target.get("title") in ("Đoạn chat mới", ""):
            target["title"] = pending_title

        history_user_parts = []
        if img_list:
            names = ", ".join(im.get("name", "Hình ảnh") for im in img_list)
            history_user_parts.append({"text": f"[Đã đính kèm {len(img_list)} ảnh: {names}]"})
            if att_name:
                history_user_parts.append({"text": f"[Đã đính kèm tệp: {att_name}]"})
        elif att_name:
            history_user_parts.append({"text": f"[Đã đính kèm tệp: {att_name}]"})
        if user_text:
            history_user_parts.append({"text": user_text})

        gem_hist = target.get("gemini_history", [])
        gem_hist.append({"role": "user", "parts": history_user_parts})

        # Lưu tóm tắt ngữ cảnh thao tác (đường dẫn, file vừa sửa, lệnh vừa chạy) vào bộ nhớ AI để lượt sau không bị quên!
        model_hist_text = final_reply
        if steps:
            step_notes = []
            for st in steps[-6:]:
                tname = st.get("tool", "")
                st_args = st.get("args") or {}
                st_ok = "OK" if st.get("status") == "done" else st.get("status", "err")
                if tname == "run_command":
                    cmd_s = str(st_args.get("command", "")).replace("\n", " ")[:90]
                    step_notes.append(f"cmd({cmd_s})->{st_ok}")
                elif tname in ("read_file", "edit_file", "write_file", "list_dir", "grep_search"):
                    p_s = str(st_args.get("path", ""))[:80]
                    step_notes.append(f"{tname}({p_s})->{st_ok}")
                elif tname:
                    step_notes.append(f"{tname}->{st_ok}")
            if step_notes:
                memo = "; ".join(step_notes)[:450]
                model_hist_text = f"{final_reply}\n\n[Bộ nhớ thao tác vừa chạy: {memo}]"

        gem_hist.append({"role": "model", "parts": [{"text": model_hist_text}]})
        if len(gem_hist) > 24:
            dropped = gem_hist[:-20]
            gem_hist = gem_hist[-20:]
            target["session_summary"] = core.memory_compactor.compact(
                target.get("session_summary", ""),
                dropped,
                max_chars=1800
            )
        target["gemini_history"] = gem_hist

        ui_messages = target.get("messages", [])
        ui_user_msg = {
            "role": "user",
            "text": user_text,
            "timestamp": datetime.datetime.now().isoformat()
        }
        if att_name:
            ui_user_msg["file_name"] = att_name
        ui_messages.append(ui_user_msg)

        ui_messages.append({
            "role": "model",
            "text": final_reply,
            "steps": steps,
            "elapsed": elapsed,
            "timestamp": datetime.datetime.now().isoformat()
        })
        target["messages"] = ui_messages
        session_manager.save_session(target)


# ----------------- DECOUPLED BACKGROUND RUN MANAGER -----------------
class ChatRunManager:
    """
    Tách hẳn tiến trình thực thi AI khỏi kết nối HTTP của trình duyệt Chrome:
    - Khi Chú chuyển sang YouTube / ẩn trình duyệt / tắt màn hình, tác vụ VẪN chạy tiếp đến xong.
    - Xong việc lập tức lưu session và bắn thông báo Android gốc (termux-notification) NGAY LẬP TỨC.
    - Khi quay lại trình duyệt, client tự nối lại /api/chat/events để nhận đủ tiến độ & kết quả.
    """
    def __init__(self, max_keep=20):
        self._runs = {}
        self._order = []
        self._lock = threading.Lock()
        self._max_keep = max_keep

    def start_run(self, session, user_text, img_list, att_name, turn_messages):
        run_id = f"run_{int(time.time() * 1000)}_{os.urandom(2).hex()}"
        cancel_event = core.active_runs.register(run_id)
        cond = threading.Condition()
        run_obj = {
            "id": run_id,
            "session_id": session["id"],
            "events": [],
            "cond": cond,
            "done": False,
            "final_summary": None,
            "cancel_event": cancel_event,
            "created_at": time.time()
        }

        with self._lock:
            self._runs[run_id] = run_obj
            self._order.append(run_id)
            while len(self._order) > self._max_keep:
                old_id = self._order.pop(0)
                old_run = self._runs.get(old_id)
                if old_run and old_run["done"]:
                    self._runs.pop(old_id, None)

        def _push(ev):
            with cond:
                ev_copy = dict(ev)
                ev_copy["_idx"] = len(run_obj["events"])
                run_obj["events"].append(ev_copy)
                cond.notify_all()

        _push({
            "type": "run_start",
            "run_id": run_id,
            "session_id": session["id"]
        })

        def _worker():
            try:
                result = core.run_agent_turn(
                    turn_messages,
                    emit=_push,
                    cancel_event=cancel_event,
                    session_id=session["id"]
                )
                _commit_chat_turn(session, user_text, img_list, att_name, result)

                run_obj["final_summary"] = {
                    "done": True,
                    "run_id": run_id,
                    "cancelled": bool(result.get("cancelled")),
                    "reply": result.get("reply", ""),
                    "steps_count": len(result.get("steps", [])),
                    "elapsed": result.get("elapsed", 0)
                }

                _push({
                    "type": "final",
                    "reply": result["reply"],
                    "steps": result["steps"],
                    "elapsed": result["elapsed"],
                    "cancelled": result["cancelled"],
                    "quota_info": result["quota_info"],
                    "session_id": session["id"],
                    "title": session["title"]
                })
            except Exception as ex:
                run_obj["final_summary"] = {
                    "done": True,
                    "run_id": run_id,
                    "cancelled": False,
                    "reply": f"⚠️ Lỗi thực thi: {ex}",
                    "steps_count": 0,
                    "elapsed": 0
                }
                _push({
                    "type": "final",
                    "reply": f"⚠️ Lỗi thực thi: {ex}",
                    "steps": [],
                    "elapsed": 0,
                    "cancelled": False,
                    "quota_info": core.quota_tracker.get_info(),
                    "session_id": session["id"],
                    "title": session.get("title", "")
                })
            finally:
                core.active_runs.unregister(run_id)
                with cond:
                    run_obj["done"] = True
                    cond.notify_all()

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        return run_obj

    def get_run(self, run_id):
        with self._lock:
            return self._runs.get(run_id)


chat_runs = ChatRunManager()


# ----------------- HTTP SERVER HANDLER -----------------
class AgentHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def _send_json(self, obj, code=200):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _stream_run_events(self, run_obj, after_idx=-1):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        cond = run_obj["cond"]
        cursor = max(0, int(after_idx) + 1)

        try:
            while True:
                batch = []
                is_done = False
                with cond:
                    if cursor >= len(run_obj["events"]) and not run_obj["done"]:
                        cond.wait(timeout=10.0)
                    if cursor < len(run_obj["events"]):
                        batch = run_obj["events"][cursor:]
                        cursor = len(run_obj["events"])
                    is_done = run_obj["done"]

                if batch:
                    for ev in batch:
                        payload = ("data: " + json.dumps(ev, ensure_ascii=False) + "\n\n").encode("utf-8")
                        self.wfile.write(payload)
                    self.wfile.flush()
                elif not is_done:
                    # Gửi keep-alive ping để tránh proxy/browser cắt kết nối
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()

                if is_done and cursor >= len(run_obj["events"]):
                    break
        except (BrokenPipeError, ConnectionResetError, OSError):
            # Chrome bị đưa xuống nền hoặc ngắt socket -> KHÔNG hủy tác vụ trên server!
            pass
        finally:
            self.close_connection = True

    def do_HEAD(self):
        if self.path in ("/", "/index.html", "/apk", "/apk/"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
        elif self.path.startswith("/apk/"):
            fname = os.path.basename(self.path)
            apk_path = os.path.join(HOME_AI_DIR, "car_tools", fname)
            if not os.path.exists(apk_path):
                cand = os.path.join(os.path.dirname(__file__), "car_tools", fname)
                if os.path.exists(cand):
                    apk_path = cand
            if os.path.exists(apk_path):
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.android.package-archive")
                self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                self.send_header("Content-Length", str(os.path.getsize(apk_path)))
                self.end_headers()
            else:
                self.send_error(404, "File not found")
        elif self.path == "/status":
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
        else:
            self.send_response(200)
            self.end_headers()

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            raw = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass
        elif self.path.startswith("/api/chat/events"):
            from urllib.parse import urlparse, parse_qs
            qs = parse_qs(urlparse(self.path).query)
            run_id = (qs.get("run_id") or [""])[0]
            try:
                after_idx = int((qs.get("after") or ["-1"])[0])
            except Exception:
                after_idx = -1
            run_obj = chat_runs.get_run(run_id)
            if not run_obj:
                self._send_json({"error": "Run not found"}, code=404)
                return
            self._stream_run_events(run_obj, after_idx=after_idx)
        elif self.path.startswith("/api/chat/wait"):
            from urllib.parse import urlparse, parse_qs
            qs = parse_qs(urlparse(self.path).query)
            run_id = (qs.get("run_id") or [""])[0]
            run_obj = chat_runs.get_run(run_id)
            if not run_obj:
                self._send_json({"done": False, "error": "Run not found"}, code=404)
                return
            cond = run_obj["cond"]
            with cond:
                while not run_obj["done"]:
                    cond.wait(timeout=15.0)
            summary = run_obj.get("final_summary") or {"done": True, "run_id": run_id, "cancelled": False, "reply": "Đã hoàn thành.", "steps_count": 0}
            self._send_json(summary)
        elif self.path in ("/apk/", "/apk"):
            try:
                import apk_portal
                raw = apk_portal.APK_HTML.encode("utf-8")
            except Exception:
                raw = b"<h1>APK Portal unavailable</h1>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass
        elif self.path.startswith("/apk/"):
            fname = os.path.basename(self.path)
            apk_path = os.path.join(HOME_AI_DIR, "car_tools", fname)
            if not os.path.exists(apk_path):
                cand = os.path.join(os.path.dirname(__file__), "car_tools", fname)
                if os.path.exists(cand):
                    apk_path = cand
            if os.path.exists(apk_path):
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.android.package-archive")
                self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                self.send_header("Content-Length", str(os.path.getsize(apk_path)))
                self.end_headers()
                try:
                    with open(apk_path, "rb") as f:
                        while True:
                            chunk = f.read(65536)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            else:
                self.send_error(404, "File not found")
        elif self.path == "/status":
            self._send_json(core.quota_tracker.get_info())
        elif self.path == "/api/provider/models":
            self._send_json(core.fetch_provider_models())
        elif self.path == "/api/tasks":
            self._send_json({"tasks": core.bg_tasks.list_tasks()})
        elif self.path == "/api/task_states":
            self._send_json({"tasks": core.task_state.list_tasks()})
        elif self.path == "/api/sessions":
            self._send_json(session_manager.list_sessions())
        elif self.path == "/api/session/active":
            self._send_json(session_manager.get_session())
        elif self.path == "/api/agy/conversations":
            convs = agy_handoff.list_conversations(limit=15) if agy_handoff else []
            self._send_json({"ok": True, "conversations": convs})
        elif self.path == "/manifest.json":
            raw = MANIFEST_JSON.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/manifest+json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        elif self.path == "/sw.js":
            raw = SW_JS.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        elif self.path == "/icon-192.png":
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(ICON_192)))
            self.end_headers()
            self.wfile.write(ICON_192)
        elif self.path == "/icon-512.png":
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(ICON_512)))
            self.end_headers()
            self.wfile.write(ICON_512)
        elif self.path == "/chime.wav":
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("Content-Length", str(len(CHIME_WAV)))
            self.end_headers()
            try:
                self.wfile.write(CHIME_WAV)
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def do_POST(self):
        content_len = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(content_len) if content_len > 0 else b"{}"
        try:
            body_str = raw_body.decode("utf-8")
        except UnicodeDecodeError:
            body_str = raw_body.decode("utf-8", errors="replace")

        try:
            data = json.loads(body_str) if body_str else {}
        except Exception:
            data = {}

        if self.path == "/api/clear":
            session_manager.clear_active(data.get("session_id"))
            self._send_json({"status": "cleared"})

        elif self.path == "/api/tts_stop":
            try:
                core.stop_tts(flush_silence=True)
            except Exception:
                pass
            self._send_json({"status": "stopped"})

        elif self.path == "/api/reset_quota":
            core.quota_tracker.reset()
            self._send_json(core.quota_tracker.get_info())

        elif self.path == "/api/provider":
            pid = core.set_active_provider(data.get("provider", ""))
            if not pid:
                self._send_json({"error": "Provider không hợp lệ (chọn: gemini, openrouter, groq)"}, code=400)
            else:
                self._send_json(core.quota_tracker.get_info())

        elif self.path == "/api/provider/key":
            res = core.verify_and_save_provider_key(
                data.get("provider", ""),
                data.get("api_key", ""),
                custom_model=data.get("custom_model", ""),
                test_only=bool(data.get("test_only", False))
            )
            self._send_json(res, code=200 if res.get("ok") else 400)

        elif self.path == "/api/model":
            info = core.set_active_model(data.get("model", ""), data.get("provider"))
            if not info:
                self._send_json({"error": "Tên model không hợp lệ"}, code=400)
            else:
                self._send_json(info)

        elif self.path == "/api/model/reset":
            info = core.reset_provider_models(data.get("provider"))
            if not info:
                self._send_json({"error": "Không khôi phục được danh sách model"}, code=400)
            else:
                self._send_json(info)

        elif self.path == "/api/mode":
            mode = core.set_agent_mode(data.get("mode", ""))
            if not mode:
                self._send_json({"error": "Chế độ không hợp lệ (chọn: fast, pro)"}, code=400)
            else:
                self._send_json(core.quota_tracker.get_info())

        elif self.path == "/api/sessions/new":
            self._send_json(session_manager.new_session(data.get("title", "Đoạn chat mới")))

        elif self.path == "/api/agy/handoff":
            if not agy_handoff:
                self._send_json({"ok": False, "error": "Thiếu module agy_handoff.py"}, code=500)
                return
            conv_id = data.get("conv_id") or "latest"
            hdata = agy_handoff.build_handoff_context(conv_id=conv_id)
            if not hdata.get("ok"):
                self._send_json(hdata, code=404)
                return
            title = "⚡ Tiếp sức: " + (hdata.get("title") or "Antigravity")[:48]
            sess = session_manager.new_session(title)
            ctx_md = hdata.get("context_markdown", "")
            sess["gemini_history"] = [
                {"role": "user", "parts": [{"text": ctx_md}]},
                {"role": "model", "parts": [{"text": "Em đã đọc đầy đủ ngữ cảnh công việc đang làm dở từ Antigravity. Chú Cuội cho lệnh để em làm tiếp ngay nhé!"}]},
            ]
            sess["messages"] = [
                {
                    "role": "bot",
                    "text": (
                        f"⚡ **Đã nạp ngữ cảnh tiếp sức từ Antigravity**\n\n"
                        f"- **Chủ đề:** {hdata.get('title', '')}\n"
                        f"- **Cập nhật:** {hdata.get('updated_at', '')}\n"
                        + (f"- **Artifacts:** {', '.join(hdata.get('artifacts', []))}\n" if hdata.get("artifacts") else "")
                        + (f"- **Đường dẫn liên quan:** `{', '.join(hdata.get('touched_files', [])[:5])}`\n" if hdata.get("touched_files") else "")
                        + "\nChú Cuội có thể bấm gửi ngay để AI Free làm tiếp phần dang dở."
                    ),
                    "time": datetime.datetime.now().strftime("%H:%M"),
                }
            ]
            session_manager.save_session(sess)
            self._send_json({
                "ok": True,
                "session": sess,
                "suggested_prompt": hdata.get("suggested_prompt", ""),
            })

        elif self.path == "/api/sessions/switch":
            self._send_json(session_manager.switch_session(data.get("id")))

        elif self.path == "/api/sessions/delete":
            self._send_json(session_manager.delete_session(data.get("id")))

        elif self.path == "/api/sessions/rename":
            res = session_manager.rename_session(data.get("id"), data.get("title", ""))
            self._send_json(res or {"error": "Không tìm thấy phiên chat"})

        elif self.path == "/api/chat/cancel":
            run_id = data.get("run_id")
            ok = core.active_runs.cancel(run_id) if run_id else False
            self._send_json({"cancelled": ok, "run_id": run_id})

        elif self.path == "/api/tasks/kill":
            tid = data.get("task_id", "")
            self._send_json(core.bg_tasks.kill_task(tid))

        elif self.path == "/api/task_states/resume":
            tid = data.get("task_id", "")
            prompt = core.task_state.get_resume_prompt(tid) if tid else None
            if not prompt:
                self._send_json({"error": "Không tìm thấy nhiệm vụ để khôi phục"}, code=404)
            else:
                self._send_json({"task_id": tid, "resume_prompt": prompt})

        elif self.path == "/api/task_states/dismiss":
            tid = data.get("task_id", "")
            self._send_json(core.task_state.dismiss_task(tid))

        elif self.path == "/api/chat/stream":
            session, user_text, img_list, att_name, turn_messages = _prepare_chat_turn(data)
            run_obj = chat_runs.start_run(session, user_text, img_list, att_name, turn_messages)
            self._stream_run_events(run_obj, after_idx=-1)

        elif self.path == "/api/chat":
            session, user_text, img_list, att_name, turn_messages = _prepare_chat_turn(data)
            result = core.run_agent_turn(turn_messages, session_id=session["id"])
            _commit_chat_turn(session, user_text, img_list, att_name, result)
            if not result.get("cancelled"):
                threading.Thread(
                    target=core.send_android_notification,
                    args=("⚡ AI Agent đã xong việc", result.get("reply", "")),
                    daemon=True
                ).start()
            self._send_json({
                "reply": result["reply"],
                "steps": result["steps"],
                "elapsed": result["elapsed"],
                "cancelled": result["cancelled"],
                "quota_info": result["quota_info"],
                "session_id": session["id"],
                "title": session["title"]
            })

        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def run_server():
    server_address = ("0.0.0.0", PORT)
    httpd = ReusableThreadingHTTPServer(server_address, AgentHandler)
    print(f"⚡ AI Agent Web Server (Live Timeline) đang chạy tại http://0.0.0.0:{PORT}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    if "--daemon" in sys.argv:
        try:
            if os.fork() > 0:
                sys.exit(0)
            os.setsid()
            if os.fork() > 0:
                sys.exit(0)
            sys.stdout.flush()
            sys.stderr.flush()
            log_path = os.path.expanduser("~/AIAgent/web_agent.log")
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            si = open(os.devnull, 'r')
            so = open(log_path, 'a+')
            se = open(log_path, 'a+')
            os.dup2(si.fileno(), sys.stdin.fileno())
            os.dup2(so.fileno(), sys.stdout.fileno())
            os.dup2(se.fileno(), sys.stderr.fileno())
        except Exception:
            pass

    try:
        subprocess.run("termux-wake-lock", shell=True)
    except Exception:
        pass
    run_server()
