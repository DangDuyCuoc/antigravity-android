#!/data/user/0/com.agy/files/usr/bin/python3
# -*- coding: utf-8 -*-
"""
Antigravity -> Free AI Agent Context Handoff Bridge
Reads recent Antigravity conversations (transcript.jsonl + markdown artifacts)
from ~/.gemini/antigravity-app/brain/ so the Free AI Agent can seamlessly
continue interrupted tasks when Gemini quota runs out.
Zero external dependencies (Python stdlib only).
"""

import os
import re
import json
import datetime


def get_brain_dir():
    home = os.environ.get("HOME") or os.path.expanduser("~")
    candidates = [
        os.path.join(home, ".gemini", "antigravity-app", "brain"),
        "/data/user/0/com.agy/files/.gemini/antigravity-app/brain",
    ]
    for p in candidates:
        if os.path.isdir(p):
            return p
    return candidates[0]


def _clean_user_text(raw):
    if not raw:
        return ""
    text = str(raw)
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", text, flags=re.S)
    if m:
        text = m.group(1)
    text = re.sub(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", "", text, flags=re.S)
    text = re.sub(r"<USER_SETTINGS_CHANGE>.*?</USER_SETTINGS_CHANGE>", "", text, flags=re.S)
    return text.strip()


def _truncate(text, limit):
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + " ...[cắt bớt]"


def _get_transcript_path(conv_dir):
    p = os.path.join(conv_dir, ".system_generated", "logs", "transcript.jsonl")
    return p if os.path.isfile(p) else None


def _list_artifacts(conv_dir):
    arts = []
    try:
        for name in sorted(os.listdir(conv_dir)):
            if name.startswith(".") or not name.endswith(".md"):
                continue
            full = os.path.join(conv_dir, name)
            if os.path.isfile(full):
                arts.append(full)
    except Exception:
        pass
    return arts


def _read_jsonl_steps(transcript_path):
    steps = []
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    steps.append(json.loads(line))
                except Exception:
                    continue
    except Exception:
        pass
    return steps


def _load_real_titles(brain_dir):
    titles = {}
    app_dir = os.path.dirname(os.path.abspath(brain_dir))
    # 1. Read conversation_summaries.db (SQLite read-only)
    db_path = os.path.join(app_dir, "conversation_summaries.db")
    if os.path.isfile(db_path):
        try:
            import sqlite3
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            for cid, t in conn.execute("SELECT conversation_id, title FROM conversation_summaries"):
                if cid and t and str(t).strip():
                    titles[str(cid).strip()] = str(t).strip()
            conn.close()
        except Exception:
            pass
    # 2. Override with user-renamed titles in annotations/<cid>.pbtxt
    ann_dir = os.path.join(app_dir, "annotations")
    if os.path.isdir(ann_dir):
        try:
            for fn in os.listdir(ann_dir):
                if not fn.endswith(".pbtxt"):
                    continue
                cid = fn[:-6]
                raw = open(os.path.join(ann_dir, fn), "r", encoding="utf-8", errors="ignore").read()
                m = re.search(r'title\s*:\s*"((?:\\.|[^"\\])*)"', raw)
                if m:
                    t = m.group(1).replace('\\"', '"').replace('\\\\', '\\').strip()
                    if t:
                        titles[cid] = t
        except Exception:
            pass
    return titles


def _load_subagent_ids(brain_dir):
    """Nhận diện các phiên con (subagent như image-generator) trong agyhub_summaries_proto.pb để không hiện thành đoạn chat lẻ."""
    sub_ids = set()
    app_dir = os.path.dirname(os.path.abspath(brain_dir))
    pb_path = os.path.join(app_dir, "agyhub_summaries_proto.pb")
    if not os.path.isfile(pb_path):
        return sub_ids
    try:
        raw = open(pb_path, "rb").read()
        # Mỗi subagent có cấu trúc trong proto chứa UUID của chính nó theo sau bởi tên subagent + parent UUID (*$<parent_uuid>)
        for m in re.finditer(rb"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", raw):
            cid = m.group(1).decode("ascii")
            window = raw[m.end():m.end() + 260]
            if b"\n\x0fimage-generator" in window or b"*$" in window[:200]:
                # Xác nhận không phải UUID của cha xuất hiện sau dấu *$
                prefix_before = raw[max(0, m.start() - 4):m.start()]
                if b"*$" not in prefix_before and b"2$" not in prefix_before:
                    sub_ids.add(cid)
    except Exception:
        pass
    return sub_ids


def list_conversations(limit=12):
    brain = get_brain_dir()
    if not os.path.isdir(brain):
        return []

    real_titles = _load_real_titles(brain)
    subagent_ids = _load_subagent_ids(brain)
    items = []
    try:
        for cid in os.listdir(brain):
            if cid.startswith(".") or cid == "tempmediaStorage":
                continue
            if cid in subagent_ids and cid not in real_titles:
                continue
            conv_dir = os.path.join(brain, cid)
            if not os.path.isdir(conv_dir):
                continue
            tp = _get_transcript_path(conv_dir)
            if not tp:
                continue
            try:
                mtime = os.path.getmtime(tp)
            except Exception:
                mtime = 0
            items.append((mtime, cid, conv_dir, tp))
    except Exception:
        return []

    items.sort(key=lambda x: x[0], reverse=True)
    result = []
    for mtime, cid, conv_dir, tp in items[:limit]:
        steps = _read_jsonl_steps(tp)
        first_user = ""
        last_user = ""
        user_count = 0
        for st in steps:
            if st.get("type") == "USER_INPUT":
                txt = _clean_user_text(st.get("content", ""))
                if txt:
                    user_count += 1
                    if not first_user:
                        first_user = txt
                    last_user = txt
        title = real_titles.get(cid) or _truncate(first_user.replace("\n", " "), 72) or f"Phiên {cid[:8]}"
        preview = _truncate(last_user.replace("\n", " "), 120)
        arts = [os.path.basename(a) for a in _list_artifacts(conv_dir)]
        updated_str = datetime.datetime.fromtimestamp(mtime).strftime("%H:%M %d/%m") if mtime else ""
        result.append({
            "id": cid,
            "title": title,
            "last_user": preview,
            "turns": user_count,
            "artifacts": arts,
            "updated_at": updated_str,
            "mtime": mtime,
        })
    return result


def build_handoff_context(conv_id=None, max_turns=6, max_chars=7500):
    convs = list_conversations(limit=25)
    if not convs:
        return {"ok": False, "error": "Không tìm thấy lịch sử trò chuyện nào của Antigravity."}

    target = None
    if not conv_id or conv_id == "latest":
        target = convs[0]
    else:
        for c in convs:
            if c["id"] == conv_id:
                target = c
                break
    if not target:
        return {"ok": False, "error": f"Không tìm thấy phiên Antigravity: {conv_id}"}

    brain = get_brain_dir()
    conv_dir = os.path.join(brain, target["id"])
    tp = _get_transcript_path(conv_dir)
    steps = _read_jsonl_steps(tp)

    # Extract recent conversation turns and touched files/commands
    dialogue = []
    touched_files = []
    recent_cmds = []

    for st in steps:
        stype = st.get("type")
        if stype == "USER_INPUT":
            txt = _clean_user_text(st.get("content", ""))
            if txt:
                dialogue.append(("USER", _truncate(txt, 800)))
        elif stype == "PLANNER_RESPONSE":
            txt = (st.get("content") or "").strip()
            if txt:
                dialogue.append(("ASSISTANT", _truncate(txt, 1000)))
            for tc in st.get("tool_calls") or []:
                if not isinstance(tc, dict):
                    continue
                tname = tc.get("name") or tc.get("tool_name") or ""
                args = tc.get("arguments") or tc.get("args") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except Exception:
                        args = {}
                if isinstance(args, dict):
                    for key in ("AbsolutePath", "TargetFile", "Path", "Cwd"):
                        val = args.get(key)
                        if val and isinstance(val, str) and val not in touched_files:
                            touched_files.append(val)
                    cmd = args.get("CommandLine")
                    if cmd and isinstance(cmd, str):
                        recent_cmds.append(_truncate(cmd, 140))

    # Keep only the most recent dialogue turns
    recent_dialogue = dialogue[-(max_turns * 2):]

    parts = []
    parts.append(f"# TIẾP SỨC CÔNG VIỆC TỪ ANTIGRAVITY (Handoff)")
    parts.append(f"- **Phiên Antigravity:** `{target['id']}` (cập nhật lúc {target['updated_at']})")
    parts.append(f"- **Chủ đề:** {target['title']}")
    if touched_files:
        parts.append("- **Các đường dẫn / tệp gần đây:**")
        for fp in touched_files[-12:]:
            parts.append(f"  - `{fp}`")
    if recent_cmds:
        parts.append("- **Các lệnh gần đây:**")
        for c in recent_cmds[-5:]:
            parts.append(f"  - `{c}`")

    # Include compact artifacts if present (task.md, implementation_plan.md, etc.)
    art_paths = _list_artifacts(conv_dir)
    if art_paths:
        parts.append("\n## Tài liệu kế hoạch / Artifacts hiện có")
        art_budget = 1800
        for ap in art_paths[:4]:
            try:
                with open(ap, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read().strip()
                if content:
                    chunk = _truncate(content, min(900, art_budget))
                    parts.append(f"### {os.path.basename(ap)}\n{chunk}")
                    art_budget -= len(chunk)
                    if art_budget <= 150:
                        break
            except Exception:
                pass

    parts.append("\n## Diễn biến gần nhất giữa Chú Cuội và Antigravity")
    for role, msg in recent_dialogue:
        label = "Chú Cuội" if role == "USER" else "Antigravity"
        parts.append(f"**{label}:** {msg}\n")

    context_md = _truncate("\n".join(parts), max_chars)

    return {
        "ok": True,
        "conv_id": target["id"],
        "title": target["title"],
        "updated_at": target["updated_at"],
        "artifacts": [os.path.basename(a) for a in art_paths],
        "touched_files": touched_files[-12:],
        "context_markdown": context_md,
        "suggested_prompt": (
            "Gemini bên Antigravity vừa hết quota. Dưới đây là toàn bộ ngữ cảnh công việc đang làm dở. "
            "Hãy đọc kỹ và làm tiếp đúng phần còn dang dở giúp Chú Cuội nhé!"
        ),
    }
