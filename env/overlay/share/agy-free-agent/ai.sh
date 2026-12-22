#!/usr/bin/env bash
# AI Agent Runner (Antigravity Native Edition - Zero Termux Dependency)

AI_DIR="${AGY_AI_AGENT_DIR:-$HOME/.gemini/config/AIAgent}"
if [ ! -d "$AI_DIR" ]; then
    AI_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi

WEB_SCRIPT="$AI_DIR/web_agent.py"
CLI_SCRIPT="$AI_DIR/agent.py"
PORT="${AGY_FREE_PORT:-5050}"

PYTHON_BIN="${PREFIX:-/data/user/0/com.agy/files/usr}/bin/python3"
if [ ! -x "$PYTHON_BIN" ]; then
    PYTHON_BIN="$(command -v python3 2>/dev/null || echo 'python3')"
fi

is_running() {
    curl -s --max-time 1 "http://127.0.0.1:${PORT}/api/sessions" >/dev/null 2>&1
}

if [ "$1" = "restart" ]; then
    pkill -9 -f "[w]eb_agent.py" 2>/dev/null || true
    sleep 0.4
    AGY_FREE_PORT="$PORT" "$PYTHON_BIN" "$WEB_SCRIPT" --daemon
    echo "⚡ Đã khởi động lại AI Agent Web Server tại http://127.0.0.1:${PORT}"
    exit 0
fi

if ! is_running; then
    AGY_FREE_PORT="$PORT" "$PYTHON_BIN" "$WEB_SCRIPT" --daemon
    sleep 0.5
fi

if [ "$1" = "web" ]; then
    echo "🌐 AI Agent Web đang chạy tại http://127.0.0.1:${PORT}"
elif [ "$1" = "cli" ]; then
    "$PYTHON_BIN" "$CLI_SCRIPT"
else
    echo "⚡ AI Agent Web sẵn sàng tại http://127.0.0.1:${PORT}"
fi
