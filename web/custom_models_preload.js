/* Antigravity Android — Native Vietnamese Custom Models UI (v3.8.3)
 * Đồng bộ 100% bố cục, font chữ, màu sắc với giao diện gốc Antigravity.
 * Nói chuyện trực tiếp với vahapogut/antigravity-add-model v2.3.0 qua AndroidBridge.addonRpcAsync.
 */
(function () {
  if (window.__AGY_VN_CUSTOM_MODELS_LOADED__) return;
  window.__AGY_VN_CUSTOM_MODELS_LOADED__ = true;

  const PRESETS = [
    { id: 'google', label: 'Google Gemini API', provider: 'google', apiFormat: 'google', apiUrl: 'https://generativelanguage.googleapis.com/v1beta', sampleModel: 'gemini-3-flash-preview' },
    { id: 'github', label: 'GitHub (GPT-4.1 / 4o)', provider: 'openai', apiFormat: 'openai', apiUrl: 'https://models.github.ai/inference', sampleModel: 'openai/gpt-4.1' },
    { id: 'groq', label: 'Groq (Miễn phí / Nhanh)', provider: 'openai', apiFormat: 'openai', apiUrl: 'https://api.groq.com/openai/v1', sampleModel: 'openai/gpt-oss-120b' },
    { id: 'openrouter', label: 'OpenRouter', provider: 'openrouter', apiFormat: 'openai', apiUrl: 'https://openrouter.ai/api/v1', sampleModel: 'openrouter/free' },
    { id: 'openai', label: 'OpenAI', provider: 'openai', apiFormat: 'openai', apiUrl: 'https://api.openai.com/v1', sampleModel: 'gpt-4o-mini' },
    { id: 'anthropic', label: 'Anthropic Claude', provider: 'anthropic', apiFormat: 'anthropic', apiUrl: 'https://api.anthropic.com/v1', sampleModel: 'claude-3-5-sonnet-latest' },
    { id: 'deepseek', label: 'DeepSeek', provider: 'openai', apiFormat: 'openai', apiUrl: 'https://api.deepseek.com/v1', sampleModel: 'deepseek-chat' },
    { id: 'mistral', label: 'Mistral AI', provider: 'openai', apiFormat: 'openai', apiUrl: 'https://api.mistral.ai/v1', sampleModel: 'mistral-small-latest' },
    { id: 'ollama', label: 'Ollama (Local)', provider: 'ollama', apiFormat: 'openai', apiUrl: 'http://127.0.0.1:11434/v1', sampleModel: 'llama3.2' },
    { id: 'custom', label: 'Tùy chỉnh (OpenAI API)', provider: 'openai', apiFormat: 'openai', apiUrl: '', sampleModel: '' },
  ];

  // --- RPC Bridge ---
  const pending = new Map();
  let seq = 0;

  window.__agyAddonRpcResolve = function (reqId, payloadStr) {
    const entry = pending.get(reqId);
    if (!entry) return;
    pending.delete(reqId);
    try {
      const parsed = JSON.parse(payloadStr);
      if (parsed && parsed.ok) entry.resolve(parsed.data);
      else entry.reject(new Error((parsed && parsed.error) || 'Lỗi kết nối Proxy'));
    } catch (e) {
      entry.reject(e);
    }
  };

  function rpc(channel, ...args) {
    return new Promise((resolve, reject) => {
      const android = window.Android || window.AndroidBridge;
      const token = window.__AG_NATIVE_BRIDGE_TOKEN__ || '';
      if (!android || typeof android.addonRpcAsync !== 'function') {
        reject(new Error('Không tìm thấy cầu kết nối native'));
        return;
      }
      const id = 'rpc_' + (++seq) + '_' + Date.now();
      const timerId = setTimeout(() => {
        if (pending.has(id)) {
          pending.delete(id);
          reject(new Error('Quá thời gian chờ phản hồi từ Proxy (18s)'));
        }
      }, 18000);
      pending.set(id, {
        resolve: (v) => { clearTimeout(timerId); resolve(v); },
        reject: (e) => { clearTimeout(timerId); reject(e); },
      });
      try {
        android.addonRpcAsync(token, id, String(channel), JSON.stringify(args));
      } catch (err) {
        clearTimeout(timerId);
        pending.delete(id);
        reject(err);
      }
    });
  }

  // --- Styles matching native Antigravity Settings ---
  function injectStyles() {
    if (document.getElementById('agy-vn-cm-style')) return;
    const st = document.createElement('style');
    st.id = 'agy-vn-cm-style';
    st.textContent = `
      #agy-custom-models-section {
        margin-top: 20px;
        margin-bottom: 16px;
        font-family: inherit;
        color: inherit;
        box-sizing: border-box;
      }
      #agy-custom-models-section * { box-sizing: border-box; }
      .agy-cm-hdr {
        display: flex;
        align-items: center;
        justify-content: space-between;
        margin-bottom: 8px;
        padding: 0 2px;
      }
      .agy-cm-title {
        font-size: 13px;
        font-weight: 500;
        color: #d1d5db;
        letter-spacing: 0.01em;
      }
      html.light .agy-cm-title { color: #374151; }
      .agy-cm-btn-primary {
        background: #2563eb;
        color: #ffffff;
        border: none;
        border-radius: 6px;
        padding: 5px 10px;
        font-size: 12px;
        font-weight: 500;
        cursor: pointer;
        display: inline-flex;
        align-items: center;
        gap: 4px;
        line-height: 1.2;
      }
      .agy-cm-btn-primary:active { opacity: 0.85; }
      .agy-cm-btn-sec {
        background: rgba(255,255,255,0.06);
        color: #d1d5db;
        border: 1px solid rgba(255,255,255,0.1);
        border-radius: 6px;
        padding: 5px 10px;
        font-size: 12px;
        font-weight: 500;
        cursor: pointer;
        line-height: 1.2;
      }
      html.light .agy-cm-btn-sec {
        background: rgba(0,0,0,0.05);
        color: #374151;
        border-color: rgba(0,0,0,0.12);
      }
      .agy-cm-card {
        background: rgba(255,255,255,0.025);
        border: 1px solid rgba(255,255,255,0.08);
        border-radius: 10px;
        overflow: hidden;
      }
      html.light .agy-cm-card {
        background: rgba(0,0,0,0.02);
        border-color: rgba(0,0,0,0.08);
      }
      .agy-cm-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        padding: 11px 12px;
      }
      .agy-cm-row + .agy-cm-row {
        border-top: 1px solid rgba(255,255,255,0.06);
      }
      html.light .agy-cm-row + .agy-cm-row {
        border-top-color: rgba(0,0,0,0.06);
      }
      .agy-cm-info {
        min-width: 0;
        flex: 1;
      }
      .agy-cm-name {
        font-size: 13px;
        font-weight: 500;
        color: #f3f4f6;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      html.light .agy-cm-name { color: #111827; }
      .agy-model-bold {
        font-weight: 600;
      }
      .agy-model-sub {
        font-weight: 400;
        opacity: 0.62;
        margin-left: 4px;
      }
      .agy-model-note {
        font-size: 0.94em;
        font-weight: 500;
        margin-left: 5px;
        white-space: nowrap;
        color: #fbbf24;
      }
      .agy-model-note.agy-note-code { color: #34d399; }
      .agy-model-note.agy-note-chat { color: #60a5fa; }
      .agy-model-note.agy-note-multi { color: #38bdf8; }
      .agy-model-note.agy-note-deep { color: #fbbf24; }
      .agy-model-note.agy-note-reason { color: #c084fc; }
      .agy-model-note.agy-note-backup { color: #fb923c; }
      .agy-model-note.agy-note-fast { color: #2dd4bf; }
      html.light .agy-model-note { color: #d97706; }
      html.light .agy-model-note.agy-note-code { color: #16a34a; }
      html.light .agy-model-note.agy-note-chat { color: #2563eb; }
      html.light .agy-model-note.agy-note-multi { color: #0284c7; }
      html.light .agy-model-note.agy-note-deep { color: #d97706; }
      html.light .agy-model-note.agy-note-reason { color: #9333ea; }
      html.light .agy-model-note.agy-note-backup { color: #ea580c; }
      html.light .agy-model-note.agy-note-fast { color: #0d9488; }
      .agy-tts-btn {
        width: 30px;
        height: 30px;
        border-radius: 50%;
        border: none;
        background: transparent;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        cursor: pointer;
        padding: 0;
        color: #fbbf24;
        transition: background .15s, transform .12s, box-shadow .2s, color .15s;
        flex-shrink: 0;
      }
      .agy-tts-btn:hover, .agy-tts-btn:active {
        background: rgba(251,191,36,0.14);
        transform: scale(1.06);
      }
      .agy-tts-btn.speaking {
        color: #38bdf8;
        background: rgba(56,189,248,0.14);
        box-shadow: 0 0 10px rgba(56,189,248,0.28);
      }
      .agy-tts-btn.paused {
        color: #fbbf24;
        background: rgba(251,191,36,0.12);
      }
      @keyframes agyWavePulse {
        0%, 100% { opacity: 0.25; transform: scaleY(0.55); }
        50% { opacity: 1; transform: scaleY(1); }
      }
      .agy-tts-btn .agy-w1, .agy-tts-btn .agy-w2, .agy-tts-btn .agy-w3 {
        transform-box: fill-box;
        transform-origin: center;
        animation: agyWavePulse 0.9s ease-in-out infinite;
      }
      .agy-tts-btn .agy-w2 { animation-delay: 0.18s; }
      .agy-tts-btn .agy-w3 { animation-delay: 0.36s; }
      #agy-tts-fab {
        position: fixed;
        top: 58px;
        right: 14px;
        z-index: 9998;
        width: 40px;
        height: 40px;
        border-radius: 50%;
        border: none;
        background: #38bdf8;
        color: #0b1220;
        display: none;
        align-items: center;
        justify-content: center;
        cursor: pointer;
        padding: 0;
        box-shadow: 0 6px 20px rgba(56,189,248,0.42);
        transition: transform .15s, background .15s, box-shadow .2s;
        -webkit-tap-highlight-color: transparent;
      }
      #agy-tts-fab.visible { display: inline-flex; }
      #agy-tts-fab.paused {
        background: #93c5fd;
        box-shadow: 0 6px 18px rgba(147,197,253,0.38);
      }
      #agy-tts-fab:active { transform: scale(0.92); }
      html.light .agy-tts-btn { color: #d97706; }
      html.light .agy-tts-btn.speaking { color: #0284c7; background: rgba(2,132,199,0.12); }
      html.light #agy-tts-fab { background: #60a5fa; color: #0f172a; box-shadow: 0 6px 18px rgba(37,99,235,0.28); }
      .agy-asr-mic {
        width: 34px !important;
        height: 34px !important;
        min-width: 34px !important;
        min-height: 34px !important;
        margin-right: 12px !important;
        border-radius: 50% !important;
        transition: background .15s, transform .12s, box-shadow .2s, color .15s !important;
      }
      .agy-asr-mic svg {
        width: 20px !important;
        height: 20px !important;
      }
      .agy-asr-mic.listening {
        background: #ef4444 !important;
        color: #ffffff !important;
        box-shadow: 0 0 0 4px rgba(239,68,68,0.28), 0 4px 14px rgba(239,68,68,0.45) !important;
        animation: agyMicPulse 1.2s ease-in-out infinite;
      }
      .agy-asr-mic.listening svg { color: #ffffff !important; }
      .agy-asr-mic.loading {
        background: rgba(245,158,11,0.22) !important;
        color: #f59e0b !important;
      }
      @keyframes agyMicPulse {
        0%, 100% { box-shadow: 0 0 0 3px rgba(239,68,68,0.24), 0 4px 12px rgba(239,68,68,0.4); }
        50% { box-shadow: 0 0 0 7px rgba(239,68,68,0.14), 0 4px 18px rgba(239,68,68,0.55); }
      }
      #agy-asr-toast {
        position: fixed;
        left: 50%;
        bottom: 84px;
        transform: translateX(-50%);
        z-index: 9999;
        background: rgba(20, 22, 28, 0.92);
        color: #f3f4f6;
        border: 1px solid rgba(255,255,255,0.12);
        border-radius: 999px;
        padding: 6px 14px;
        font-size: 12px;
        font-weight: 500;
        white-space: nowrap;
        max-width: 90vw;
        overflow: hidden;
        text-overflow: ellipsis;
        box-shadow: 0 8px 24px rgba(0,0,0,0.4);
        pointer-events: none;
        display: none;
      }
      #agy-asr-toast.visible { display: block; }
      html.light #agy-asr-toast {
        background: rgba(17, 24, 39, 0.9);
        color: #ffffff;
      }
      .agy-tts-rates {
        display: flex;
        gap: 6px;
        flex-wrap: wrap;
      }
      .agy-tts-rate {
        border: 1px solid rgba(255,255,255,0.12);
        background: rgba(255,255,255,0.04);
        color: #d1d5db;
        border-radius: 999px;
        padding: 3px 9px;
        font-size: 11.5px;
        cursor: pointer;
      }
      .agy-tts-rate.active {
        border-color: #fbbf24;
        background: rgba(251,191,36,0.16);
        color: #fbbf24;
        font-weight: 600;
      }
      html.light .agy-tts-rate { border-color: rgba(0,0,0,0.12); color: #374151; background: rgba(0,0,0,0.03); }
      html.light .agy-tts-rate.active { border-color: #d97706; color: #b45309; background: rgba(217,119,6,0.12); }
      .agy-cm-sub {
        font-size: 11px;
        color: #8b949e;
        margin-top: 2px;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .agy-cm-actions {
        display: flex;
        align-items: center;
        gap: 6px;
        flex-shrink: 0;
      }
      .agy-cm-icon-btn {
        width: 28px;
        height: 28px;
        border-radius: 50%;
        border: none;
        background: rgba(255,255,255,0.06);
        display: inline-flex;
        align-items: center;
        justify-content: center;
        cursor: pointer;
        padding: 0;
      }
      html.light .agy-cm-icon-btn { background: rgba(0,0,0,0.06); }
      .agy-cm-icon-btn:active { transform: scale(0.92); }
      .agy-cm-switch {
        position: relative;
        width: 34px;
        height: 20px;
        border-radius: 999px;
        background: #374151;
        border: none;
        padding: 0;
        cursor: pointer;
        transition: background 0.15s;
        flex-shrink: 0;
      }
      .agy-cm-switch.on { background: #2563eb; }
      .agy-cm-switch::after {
        content: '';
        position: absolute;
        top: 2px;
        left: 2px;
        width: 16px;
        height: 16px;
        border-radius: 50%;
        background: #ffffff;
        transition: transform 0.15s;
      }
      .agy-cm-switch.on::after { transform: translateX(14px); }
      .agy-cm-empty {
        padding: 16px 12px;
        text-align: center;
        font-size: 12px;
        color: #8b949e;
      }

      /* Native-style modal overlay */
      .agy-cm-backdrop {
        position: fixed;
        inset: 0;
        z-index: 99999;
        background: rgba(0,0,0,0.65);
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 16px;
      }
      .agy-cm-backdrop.confirm-pos {
        align-items: flex-start;
        padding-top: 26vh;
      }
      .agy-cm-modal {
        width: 100%;
        max-width: 360px;
        max-height: 86vh;
        overflow-y: auto;
        background: #16181d;
        border: 1px solid rgba(255,255,255,0.1);
        border-radius: 12px;
        padding: 16px;
        color: #f3f4f6;
        box-shadow: 0 16px 40px rgba(0,0,0,0.55);
      }
      html.light .agy-cm-modal {
        background: #ffffff;
        border-color: rgba(0,0,0,0.12);
        color: #111827;
      }
      .agy-cm-modal.confirm-box {
        max-width: 290px;
        padding: 14px 16px;
      }
      .agy-cm-modal h3 {
        margin: 0 0 12px 0;
        font-size: 14px;
        font-weight: 600;
      }
      .agy-cm-field {
        margin-bottom: 10px;
      }
      .agy-cm-field label {
        display: block;
        font-size: 11px;
        color: #9ca3af;
        margin-bottom: 4px;
      }
      .agy-cm-input, .agy-cm-select {
        width: 100%;
        background: #0f1115;
        color: #f3f4f6;
        border: 1px solid rgba(255,255,255,0.12);
        border-radius: 7px;
        padding: 7px 10px;
        font-size: 12.5px;
        outline: none;
        font-family: inherit;
      }
      html.light .agy-cm-input, html.light .agy-cm-select {
        background: #f9fafb;
        color: #111827;
        border-color: rgba(0,0,0,0.15);
      }
      .agy-cm-input:focus, .agy-cm-select:focus {
        border-color: #3b82f6;
      }
      .agy-dd {
        position: relative;
        width: 100%;
      }
      .agy-dd-trigger {
        width: 100%;
        background: #0f1115;
        color: #f3f4f6;
        border: 1px solid rgba(255,255,255,0.12);
        border-radius: 7px;
        padding: 7px 10px;
        font-size: 12.5px;
        font-family: inherit;
        text-align: left;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        cursor: pointer;
        outline: none;
      }
      .agy-dd-trigger:focus, .agy-dd.open .agy-dd-trigger {
        border-color: #3b82f6;
      }
      .agy-dd-label {
        flex: 1;
        min-width: 0;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .agy-dd-caret {
        flex-shrink: 0;
        opacity: 0.65;
        transition: transform .15s;
      }
      .agy-dd.open .agy-dd-caret {
        transform: rotate(180deg);
      }
      .agy-dd-menu {
        display: none;
        position: absolute;
        top: calc(100% + 4px);
        left: 0;
        right: 0;
        z-index: 30;
        max-height: 210px;
        overflow-y: auto;
        background: #1b1d23;
        border: 1px solid rgba(255,255,255,0.14);
        border-radius: 8px;
        padding: 4px;
        box-shadow: 0 10px 28px rgba(0,0,0,0.55);
      }
      .agy-dd.agy-dd-up .agy-dd-menu {
        top: auto;
        bottom: calc(100% + 4px);
      }
      .agy-dd.open .agy-dd-menu {
        display: block;
      }
      .agy-dd-opt {
        width: 100%;
        border: none;
        background: transparent;
        color: #e5e7eb;
        font-size: 12.5px;
        font-family: inherit;
        padding: 7px 9px;
        border-radius: 6px;
        text-align: left;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        cursor: pointer;
      }
      .agy-dd-opt:hover, .agy-dd-opt:active {
        background: rgba(255,255,255,0.08);
      }
      .agy-dd-opt.selected {
        background: rgba(59,130,246,0.16);
        color: #93c5fd;
        font-weight: 500;
      }
      .agy-dd-opt-text {
        flex: 1;
        min-width: 0;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .agy-dd-check {
        flex-shrink: 0;
        color: #60a5fa;
        font-size: 12px;
      }
      html.light .agy-dd-trigger {
        background: #f9fafb;
        color: #111827;
        border-color: rgba(0,0,0,0.15);
      }
      html.light .agy-dd-menu {
        background: #ffffff;
        border-color: rgba(0,0,0,0.12);
        box-shadow: 0 10px 28px rgba(0,0,0,0.16);
      }
      html.light .agy-dd-opt {
        color: #111827;
      }
      html.light .agy-dd-opt:hover, html.light .agy-dd-opt:active {
        background: rgba(0,0,0,0.05);
      }
      html.light .agy-dd-opt.selected {
        background: rgba(37,99,235,0.1);
        color: #2563eb;
      }
      .agy-cm-inline {
        display: flex;
        gap: 6px;
        align-items: center;
      }
      .agy-cm-inline .agy-cm-input { flex: 1; }
      .agy-cm-status {
        font-size: 11.5px;
        min-height: 16px;
        margin: 6px 0 10px;
        color: #9ca3af;
      }
      .agy-cm-status.ok { color: #34d399; }
      .agy-cm-status.err { color: #f87171; }
      .agy-cm-footer {
        display: flex;
        justify-content: flex-end;
        gap: 8px;
        margin-top: 6px;
      }
      .agy-cm-discovered {
        max-height: 110px;
        overflow-y: auto;
        margin-top: 6px;
        border: 1px solid rgba(255,255,255,0.08);
        border-radius: 7px;
        background: #0f1115;
      }
      .agy-cm-disc-item {
        padding: 6px 9px;
        font-size: 11.5px;
        cursor: pointer;
        border-bottom: 1px solid rgba(255,255,255,0.05);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .agy-cm-disc-item:last-child { border-bottom: none; }
      .agy-cm-disc-item:active { background: rgba(37,99,235,0.25); }

      /* Excel-like horizontal scrolling & adaptive column widths for ALL Markdown tables on mobile */
      .md-table-scroll,
      div.overflow-x-auto:has(> table.border-separate) {
        overflow-x: auto !important;
        overflow-y: hidden !important;
        -webkit-overflow-scrolling: touch;
        touch-action: pan-x pan-y;
        scrollbar-width: thin;
        scrollbar-color: rgba(148,163,184,0.35) transparent;
      }
      .md-table-scroll::-webkit-scrollbar,
      div.overflow-x-auto:has(> table.border-separate)::-webkit-scrollbar {
        height: 5px;
      }
      .md-table-scroll::-webkit-scrollbar-thumb,
      div.overflow-x-auto:has(> table.border-separate)::-webkit-scrollbar-thumb {
        background: rgba(148,163,184,0.35);
        border-radius: 999px;
      }
      [data-md-table],
      [data-md-table] table,
      div.overflow-x-auto > table.border-separate {
        width: max-content !important;
        min-width: 100% !important;
        table-layout: auto !important;
      }
      [data-md-table] th,
      [data-md-table] th > div,
      div.overflow-x-auto > table.border-separate th {
        white-space: nowrap !important;
        min-width: max-content !important;
        max-width: none !important;
        overflow-wrap: normal !important;
      }
      [data-md-table] td,
      [data-md-table] td > div,
      div.overflow-x-auto > table.border-separate td {
        max-width: 260px !important;
        white-space: normal !important;
        overflow-wrap: break-word !important;
        word-break: normal !important;
        vertical-align: top;
      }
      [data-md-table] td code,
      div.overflow-x-auto > table.border-separate td code {
        white-space: nowrap !important;
      }
    `;
    (document.head || document.documentElement).appendChild(st);
  }

  let cachedModels = [];
  let loadingModels = false;

  function guessPreset(model) {
    if (!model) return PRESETS[0];
    const url = (model.apiUrl || '').toLowerCase();
    if (url.includes('generativelanguage.googleapis.com')) return PRESETS.find(p => p.id === 'google');
    if (url.includes('models.github.ai')) return PRESETS.find(p => p.id === 'github');
    if (url.includes('groq.com')) return PRESETS.find(p => p.id === 'groq');
    if (url.includes('openrouter.ai')) return PRESETS.find(p => p.id === 'openrouter');
    if (url.includes('api.openai.com')) return PRESETS.find(p => p.id === 'openai');
    if (url.includes('anthropic.com')) return PRESETS.find(p => p.id === 'anthropic');
    if (url.includes('deepseek.com')) return PRESETS.find(p => p.id === 'deepseek');
    if (url.includes('mistral.ai')) return PRESETS.find(p => p.id === 'mistral');
    if (url.includes('11434') || model.provider === 'ollama') return PRESETS.find(p => p.id === 'ollama');
    return PRESETS.find(p => p.id === 'custom');
  }

  function providerBadge(model) {
    const p = guessPreset(model);
    if (p && p.id !== 'custom') return p.label.split(' ')[0];
    return model.provider || 'API';
  }

  function triggerNativeModelRefresh() {
    try {
      const btn = document.querySelector('[data-testid="model-selector-header-refresh"]:not([disabled])');
      if (btn) btn.click();
    } catch (_) {}
  }

  async function refreshModels() {
    if (loadingModels) return;
    loadingModels = true;
    try {
      const res = await rpc('storage:get-custom-models');
      cachedModels = Array.isArray(res) ? res : (Array.isArray(res?.models) ? res.models : []);
    } catch (e) {
      console.warn('[agy-vn-cm] load failed:', e);
    } finally {
      loadingModels = false;
      renderSection();
    }
  }

  function openConfirmDelete(model) {
    const backdrop = document.createElement('div');
    backdrop.className = 'agy-cm-backdrop confirm-pos';
    backdrop.innerHTML = `
      <div class="agy-cm-modal confirm-box">
        <h3>Xóa Model API?</h3>
        <div style="font-size:12px;color:#9ca3af;margin-bottom:14px;line-height:1.45">
          Xóa <strong style="color:#f3f4f6">${escapeHtml(model.displayName || model.externalModelName)}</strong> khỏi danh sách?
        </div>
        <div class="agy-cm-footer">
          <button type="button" class="agy-cm-btn-sec" id="agy-del-no">Huỷ</button>
          <button type="button" class="agy-cm-btn-primary" id="agy-del-yes" style="background:#dc2626">Xóa</button>
        </div>
      </div>
    `;
    backdrop.addEventListener('click', (e) => { if (e.target === backdrop) backdrop.remove(); });
    backdrop.querySelector('#agy-del-no').onclick = () => backdrop.remove();
    backdrop.querySelector('#agy-del-yes').onclick = async () => {
      const btn = backdrop.querySelector('#agy-del-yes');
      btn.disabled = true;
      btn.textContent = 'Đang xóa...';
      try {
        await rpc('storage:delete-custom-model', model.name);
        backdrop.remove();
        await refreshModels();
        triggerNativeModelRefresh();
      } catch (err) {
        btn.disabled = false;
        btn.textContent = 'Xóa';
      }
    };
    document.body.appendChild(backdrop);
  }

  const DRAFT_KEY = 'agy_cm_add_draft_v1';
  function loadDraft() {
    try { return JSON.parse(sessionStorage.getItem(DRAFT_KEY) || 'null') || {}; } catch (_) { return {}; }
  }
  function saveDraft(obj) {
    try { sessionStorage.setItem(DRAFT_KEY, JSON.stringify(obj)); } catch (_) {}
  }
  function clearDraft() {
    try { sessionStorage.removeItem(DRAFT_KEY); } catch (_) {}
  }

  function openModelModal(existingModel) {
    injectStyles();
    const isEdit = Boolean(existingModel);
    const draft = isEdit ? {} : loadDraft();
    const initialPreset = isEdit
      ? (guessPreset(existingModel) || PRESETS[0])
      : (PRESETS.find(p => p.id === draft.preset) || PRESETS[0]);

    const backdrop = document.createElement('div');
    backdrop.className = 'agy-cm-backdrop';

    const selectedFb = isEdit ? (existingModel?.fallbackModels?.[0] || '') : (draft.fallback || '');
    const presetItems = PRESETS.map(p => ({ value: p.id, label: p.label }));
    const fallbackItems = [
      { value: '', label: 'Không dùng' },
      ...cachedModels
        .filter(m => !existingModel || m.name !== existingModel.name)
        .map(m => ({ value: m.name, label: m.displayName || m.externalModelName })),
    ];

    const CARET_SVG = '<svg class="agy-dd-caret" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>';
    const renderDropdown = (id, items, selectedVal, dropUp) => {
      const cur = items.find(x => x.value === selectedVal) || items[0] || { value: '', label: '' };
      return `
        <div class="agy-dd${dropUp ? ' agy-dd-up' : ''}" data-dd-for="${id}">
          <input type="hidden" id="${id}" value="${escapeAttr(cur.value)}">
          <button type="button" class="agy-dd-trigger">
            <span class="agy-dd-label">${escapeHtml(cur.label)}</span>
            ${CARET_SVG}
          </button>
          <div class="agy-dd-menu">
            ${items.map(it => `
              <button type="button" class="agy-dd-opt${it.value === cur.value ? ' selected' : ''}" data-val="${escapeAttr(it.value)}">
                <span class="agy-dd-opt-text">${escapeHtml(it.label)}</span>
                ${it.value === cur.value ? '<span class="agy-dd-check">✓</span>' : ''}
              </button>
            `).join('')}
          </div>
        </div>
      `;
    };

    const initUrl = isEdit ? (existingModel.apiUrl || '') : (draft.url !== undefined ? draft.url : initialPreset.apiUrl);
    const initKey = isEdit ? '' : (draft.key || '');
    const initId = isEdit ? (existingModel.externalModelName || '') : (draft.id || '');
    const initName = isEdit ? (existingModel.displayName || '') : (draft.name || '');

    backdrop.innerHTML = `
      <div class="agy-cm-modal">
        <h3>${isEdit ? 'Chỉnh sửa Model API' : 'Thêm Model API'}</h3>

        <div class="agy-cm-field">
          <label>Nhà cung cấp</label>
          ${renderDropdown('agy-f-preset', presetItems, initialPreset.id, false)}
        </div>

        <div class="agy-cm-field" id="agy-f-url-wrap">
          <label>Địa chỉ API (Base URL)</label>
          <input class="agy-cm-input" id="agy-f-url" type="url" placeholder="https://api.example.com/v1" value="${escapeAttr(initUrl)}">
        </div>

        <div class="agy-cm-field">
          <label>Khóa API (API Key)${isEdit ? ' — để trống để giữ khóa cũ' : ''}</label>
          <input class="agy-cm-input" id="agy-f-key" type="password" autocomplete="off" placeholder="${isEdit ? '•••••••• (đã lưu)' : 'Nhập API key...'}" value="${escapeAttr(initKey)}">
        </div>

        <div class="agy-cm-field">
          <label>Mã Model (Model ID)</label>
          <div class="agy-cm-inline">
            <input class="agy-cm-input" id="agy-f-id" type="text" placeholder="${escapeAttr(initialPreset.sampleModel || 'vd: gpt-4o-mini')}" value="${escapeAttr(initId)}">
            <button type="button" class="agy-cm-btn-sec" id="agy-f-scan">Quét</button>
          </div>
          <div id="agy-f-disc" class="agy-cm-discovered" style="display:none"></div>
        </div>

        <div class="agy-cm-field">
          <label>Tên hiển thị</label>
          <input class="agy-cm-input" id="agy-f-name" type="text" placeholder="vd: GPT-4.1 (GitHub Free)" value="${escapeAttr(initName)}">
        </div>

        <div class="agy-cm-field">
          <label>Model dự phòng khi lỗi / hết hạn mức</label>
          ${renderDropdown('agy-f-fallback', fallbackItems, selectedFb, true)}
        </div>

        <div class="agy-cm-status" id="agy-f-status"></div>

        <div class="agy-cm-footer">
          <button type="button" class="agy-cm-btn-sec" id="agy-f-test" style="margin-right:auto">Kiểm tra</button>
          <button type="button" class="agy-cm-btn-sec" id="agy-f-cancel">Huỷ</button>
          <button type="button" class="agy-cm-btn-primary" id="agy-f-save">Lưu</button>
        </div>
      </div>
    `;

    backdrop.addEventListener('click', (e) => {
      if (e.target === backdrop) {
        backdrop.remove();
        return;
      }
      if (!e.target.closest('.agy-dd')) {
        backdrop.querySelectorAll('.agy-dd.open').forEach(d => d.classList.remove('open'));
      }
    });
    backdrop.querySelectorAll('.agy-dd').forEach((dd) => {
      const hidden = dd.querySelector('input[type="hidden"]');
      const trigger = dd.querySelector('.agy-dd-trigger');
      const labelEl = dd.querySelector('.agy-dd-label');
      trigger.addEventListener('click', (e) => {
        e.stopPropagation();
        const wasOpen = dd.classList.contains('open');
        backdrop.querySelectorAll('.agy-dd.open').forEach(d => d.classList.remove('open'));
        if (!wasOpen) dd.classList.add('open');
      });
      dd.querySelectorAll('.agy-dd-opt').forEach((opt) => {
        opt.addEventListener('click', (e) => {
          e.stopPropagation();
          const val = opt.dataset.val ?? '';
          const txt = opt.querySelector('.agy-dd-opt-text')?.textContent || '';
          hidden.value = val;
          labelEl.textContent = txt;
          dd.querySelectorAll('.agy-dd-opt').forEach((o) => {
            const isSel = o === opt;
            o.classList.toggle('selected', isSel);
            const oldChk = o.querySelector('.agy-dd-check');
            if (isSel && !oldChk) {
              const sp = document.createElement('span');
              sp.className = 'agy-dd-check';
              sp.textContent = '✓';
              o.appendChild(sp);
            } else if (!isSel && oldChk) {
              oldChk.remove();
            }
          });
          dd.classList.remove('open');
          hidden.dispatchEvent(new Event('change', { bubbles: true }));
        });
      });
    });
    const $ = (id) => backdrop.querySelector(id);
    const setStatus = (msg, cls) => {
      const el = $('#agy-f-status');
      el.textContent = msg || '';
      el.className = 'agy-cm-status' + (cls ? ' ' + cls : '');
    };

    const persistDraft = () => {
      if (isEdit) return;
      saveDraft({
        preset: $('#agy-f-preset').value,
        url: $('#agy-f-url').value,
        key: $('#agy-f-key').value,
        id: $('#agy-f-id').value,
        name: $('#agy-f-name').value,
        fallback: $('#agy-f-fallback').value,
      });
    };

    ['#agy-f-url', '#agy-f-key', '#agy-f-id', '#agy-f-name'].forEach((sel) => {
      $(sel).addEventListener('input', persistDraft);
    });
    $('#agy-f-fallback').addEventListener('change', persistDraft);

    $('#agy-f-preset').addEventListener('change', () => {
      const p = PRESETS.find(x => x.id === $('#agy-f-preset').value) || PRESETS[0];
      if (p.apiUrl) $('#agy-f-url').value = p.apiUrl;
      $('#agy-f-id').placeholder = p.sampleModel || 'Nhập mã model...';
      $('#agy-f-disc').style.display = 'none';
      persistDraft();
    });

    function buildPayload() {
      const p = PRESETS.find(x => x.id === $('#agy-f-preset').value) || PRESETS[0];
      const apiUrl = $('#agy-f-url').value.trim();
      const apiKey = $('#agy-f-key').value.trim();
      const extId = $('#agy-f-id').value.trim();
      const displayName = $('#agy-f-name').value.trim() || extId;
      const fb = $('#agy-f-fallback').value;
      const slug = extId.replace(/[^a-zA-Z0-9._-]+/g, '-');
      const model = {
        ...(isEdit ? existingModel : {}),
        name: isEdit ? existingModel.name : `models/${p.id}-${slug}`,
        displayName,
        provider: p.provider,
        apiFormat: p.apiFormat,
        apiUrl,
        externalModelName: extId,
        contextWindow: existingModel?.contextWindow || (p.id === 'google' ? 1000000 : 131072),
        maxOutputTokens: existingModel?.maxOutputTokens || (p.id === 'google' ? 65536 : 16384),
        enabled: isEdit ? (existingModel.enabled !== false) : true,
        supportsVision: p.id === 'google' || p.id === 'openai' || p.id === 'anthropic' || p.id === 'github',
        supportsTools: true,
        fallbackModels: fb ? [fb] : [],
      };
      if (apiKey) {
        model.apiKey = apiKey;
        model.encrypted = false;
      }
      return model;
    }

    // Quét danh sách model từ API (ưu tiên fetch trực tiếp siêu nhanh, fallback sang RPC proxy)
    async function discoverDirect(payload) {
      const base = (payload.apiUrl || '').replace(/\/+$/, '');
      if (!/^https:\/\//i.test(base) || !payload.apiKey) return null;
      const ctrl = new AbortController();
      const tid = setTimeout(() => ctrl.abort(), 10000);
      try {
        let url = base + '/models';
        const headers = { 'Accept': 'application/json' };
        if (payload.apiFormat === 'google') {
          url = `${base}/models?key=${encodeURIComponent(payload.apiKey)}`;
        } else {
          headers['Authorization'] = `Bearer ${payload.apiKey}`;
        }
        const resp = await fetch(url, { method: 'GET', headers, signal: ctrl.signal });
        if (!resp.ok) {
          let errMsg = `HTTP ${resp.status}`;
          try {
            const j = await resp.json();
            errMsg = j?.error?.message || j?.message || errMsg;
          } catch (_) {}
          return { error: errMsg, models: [] };
        }
        const data = await resp.json();
        const raw = Array.isArray(data?.data) ? data.data : (Array.isArray(data?.models) ? data.models : []);
        const models = raw.map(it => {
          const rawId = typeof it === 'string' ? it : (it.id || it.name || '');
          return payload.apiFormat === 'google' ? rawId.replace(/^models\//, '') : rawId;
        }).filter(Boolean);
        return { models };
      } catch (_) {
        return null; // CORS or network -> fallback to proxy RPC
      } finally {
        clearTimeout(tid);
      }
    }

    $('#agy-f-scan').onclick = async () => {
      const payload = buildPayload();
      if (!payload.apiUrl) { setStatus('Vui lòng nhập Địa chỉ API trước.', 'err'); return; }
      const btn = $('#agy-f-scan');
      btn.disabled = true;
      btn.textContent = '...';
      setStatus('Đang quét danh sách model...', '');
      try {
        let res = await discoverDirect(payload);
        if (res === null) {
          res = await rpc('storage:discover-models', {
            provider: payload.provider,
            apiFormat: payload.apiFormat,
            apiUrl: payload.apiUrl,
            apiKey: payload.apiKey || undefined,
            existingModelName: isEdit ? existingModel.name : undefined,
          });
        }
        const list = Array.isArray(res) ? res : (res?.models || []);
        if (!list.length) {
          setStatus(res?.error || 'Hãng này không hỗ trợ quét danh sách — hãy nhập Mã Model trực tiếp.', 'err');
        } else {
          setStatus(`Tìm thấy ${list.length} model — chạm để chọn:`, 'ok');
          const box = $('#agy-f-disc');
          box.innerHTML = '';
          list.slice(0, 80).forEach((item) => {
            const id = typeof item === 'string' ? item : (item.id || item.name || '');
            if (!id) return;
            const row = document.createElement('div');
            row.className = 'agy-cm-disc-item';
            row.textContent = id;
            row.onclick = () => {
              $('#agy-f-id').value = id;
              if (!$('#agy-f-name').value.trim()) {
                $('#agy-f-name').value = id.split('/').pop();
              }
              box.style.display = 'none';
              persistDraft();
            };
            box.appendChild(row);
          });
          box.style.display = 'block';
        }
      } catch (err) {
        setStatus('Lỗi quét: ' + err.message, 'err');
      } finally {
        btn.disabled = false;
        btn.textContent = 'Quét';
      }
    };

    // Kiểm tra kết nối (tự chuyển sang gửi test thật nếu hãng không mở /models như GitHub Models)
    $('#agy-f-test').onclick = async () => {
      const payload = buildPayload();
      if (!payload.apiUrl || !payload.externalModelName) {
        setStatus('Cần nhập Địa chỉ API và Mã Model.', 'err');
        return;
      }
      const btn = $('#agy-f-test');
      btn.disabled = true;
      setStatus('Đang kiểm tra kết nối...', '');
      try {
        let res = await rpc('storage:test-model-connection', payload);
        if (!res?.success && /model list|404|not found|JSON/i.test(String(res?.error || ''))) {
          const gen = await rpc('storage:test-model-generation', payload);
          if (gen && gen.success) res = gen;
        }
        if (res && res.success) {
          setStatus(`Kết nối thành công${res.latencyMs ? ' (' + res.latencyMs + 'ms)' : ''}!`, 'ok');
        } else {
          setStatus((res && res.error) || 'Kết nối thất bại.', 'err');
        }
      } catch (err) {
        setStatus('Lỗi: ' + err.message, 'err');
      } finally {
        btn.disabled = false;
      }
    };

    $('#agy-f-cancel').onclick = () => {
      if (!isEdit) clearDraft();
      backdrop.remove();
    };

    $('#agy-f-save').onclick = async () => {
      const payload = buildPayload();
      if (!payload.apiUrl) { setStatus('Vui lòng nhập Địa chỉ API.', 'err'); return; }
      if (!payload.externalModelName) { setStatus('Vui lòng nhập Mã Model.', 'err'); return; }
      if (!isEdit && !payload.apiKey && payload.provider !== 'ollama') {
        setStatus('Vui lòng nhập API Key.', 'err');
        return;
      }
      const btn = $('#agy-f-save');
      btn.disabled = true;
      btn.textContent = 'Đang lưu...';
      try {
        const res = await rpc('storage:save-custom-model', payload);
        if (res && res.success === false) {
          setStatus(res.error || 'Không lưu được model.', 'err');
          btn.disabled = false;
          btn.textContent = 'Lưu';
          return;
        }
        if (!isEdit) clearDraft();
        backdrop.remove();
        await refreshModels();
        triggerNativeModelRefresh();
      } catch (err) {
        setStatus('Lỗi lưu: ' + err.message, 'err');
        btn.disabled = false;
        btn.textContent = 'Lưu';
      }
    };

    document.body.appendChild(backdrop);
  }

  // Expose quick add modal for bottom model selector button
  window.__agyOpenQuickAddModel = function () {
    if (!cachedModels.length) {
      refreshModels().then(() => openModelModal(null));
    } else {
      openModelModal(null);
    }
  };

  function escapeHtml(s) {
    return String(s || '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function escapeAttr(s) { return escapeHtml(s); }

  const ICON_EDIT = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#f59e0b" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>';
  const ICON_DEL = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#ef4444" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/></svg>';

  function renderSection() {
    const sec = document.getElementById('agy-custom-models-section');
    if (!sec) return;
    const listHtml = cachedModels.length
      ? cachedModels.map((m, idx) => {
          const on = m.enabled !== false;
          const fbName = m.fallbackModels?.[0]
            ? (cachedModels.find(x => x.name === m.fallbackModels[0])?.displayName || '')
            : '';
          return `
            <div class="agy-cm-row" data-idx="${idx}">
              <div class="agy-cm-info">
                <div class="agy-cm-name">${escapeHtml(m.displayName || m.externalModelName)}</div>
                <div class="agy-cm-sub">${escapeHtml(providerBadge(m))} · ${escapeHtml(m.externalModelName || '')}${fbName ? ' · ↻ ' + escapeHtml(fbName) : ''}</div>
              </div>
              <div class="agy-cm-actions">
                <button type="button" class="agy-cm-switch ${on ? 'on' : ''}" data-act="toggle" aria-label="Bật/Tắt"></button>
                <button type="button" class="agy-cm-icon-btn" data-act="edit" title="Sửa">${ICON_EDIT}</button>
                <button type="button" class="agy-cm-icon-btn" data-act="del" title="Xóa">${ICON_DEL}</button>
              </div>
            </div>
          `;
        }).join('')
      : '<div class="agy-cm-empty">Chưa có Model API ngoài nào. Bấm "+ Thêm Model" để thêm.</div>';

    const autoTts = isAutoTtsEnabled();
    const curRate = getTtsRate();
    const curVoice = getTtsVoice();
    const rateChoices = [0.9, 1.05, 1.25, 1.5];
    const voiceChoices = [
      { id: 'gemini:Aoede', label: 'Gemini Nữ (Aoede)' },
      { id: 'gemini:Puck', label: 'Gemini Nam (Puck)' },
      { id: 'vi-VN-HoaiMyNeural', label: 'Hoài My (Edge)' },
      { id: 'vi-VN-NamMinhNeural', label: 'Nam Minh (Edge)' },
      { id: 'android', label: 'Android (Offline)' },
    ];

    sec.innerHTML = `
      <div class="agy-cm-hdr">
        <span class="agy-cm-title">Model API Ngoài</span>
        <button type="button" class="agy-cm-btn-primary" id="agy-cm-add-btn">+ Thêm Model</button>
      </div>
      <div class="agy-cm-card">${listHtml}</div>
      <div class="agy-cm-hdr" style="margin-top:16px">
        <span class="agy-cm-title">Đọc giọng nói (TTS)</span>
        <button type="button" class="agy-cm-btn-sec" id="agy-tts-test-btn" style="padding:4px 10px;font-size:11.5px">Đọc thử</button>
      </div>
      <div class="agy-cm-card">
        <div class="agy-cm-row" style="flex-direction:column;align-items:stretch;gap:8px">
          <div class="agy-cm-info">
            <div class="agy-cm-name">Giọng đọc</div>
            <div class="agy-cm-sub">Gemini truyền cảm như người thật (tự dự phòng Hoài My → Android)</div>
          </div>
          <div class="agy-tts-rates" id="agy-tts-voices">
            ${voiceChoices.map(v => `<button type="button" class="agy-tts-rate${curVoice === v.id ? ' active' : ''}" data-voice="${v.id}">${v.label}</button>`).join('')}
          </div>
        </div>
        <div class="agy-cm-row">
          <div class="agy-cm-info">
            <div class="agy-cm-name">Tự đọc khi AI trả lời xong</div>
            <div class="agy-cm-sub">Tiện nghe báo cáo rảnh tay khi đang lái xe</div>
          </div>
          <div class="agy-cm-actions">
            <button type="button" class="agy-cm-switch ${autoTts ? 'on' : ''}" id="agy-tts-auto-sw" aria-label="Tự đọc TTS"></button>
          </div>
        </div>
        <div class="agy-cm-row">
          <div class="agy-cm-info">
            <div class="agy-cm-name">Tốc độ đọc</div>
          </div>
          <div class="agy-tts-rates" id="agy-tts-rates">
            ${rateChoices.map(r => `<button type="button" class="agy-tts-rate${Math.abs(curRate - r) < 0.06 ? ' active' : ''}" data-rate="${r}">${r}x</button>`).join('')}
          </div>
        </div>
      </div>
    `;

    sec.querySelector('#agy-cm-add-btn').onclick = () => openModelModal(null);
    sec.querySelector('#agy-tts-auto-sw').onclick = (e) => {
      const next = !isAutoTtsEnabled();
      setAutoTtsEnabled(next);
      e.currentTarget.classList.toggle('on', next);
    };
    sec.querySelector('#agy-tts-test-btn').onclick = () => {
      if (ttsSpeaking) {
        ttsStop();
      } else {
        ttsSpeakText('Xin chào Chú Cuội, giọng đọc tiếng Việt của Antigravity đã sẵn sàng phục vụ.', 'tts_test');
      }
    };
    sec.querySelectorAll('#agy-tts-voices .agy-tts-rate').forEach((b) => {
      b.onclick = () => {
        const v = b.dataset.voice || 'vi-VN-HoaiMyNeural';
        setTtsVoice(v);
        sec.querySelectorAll('#agy-tts-voices .agy-tts-rate').forEach(x => x.classList.toggle('active', x === b));
      };
    });
    sec.querySelectorAll('#agy-tts-rates .agy-tts-rate').forEach((b) => {
      b.onclick = () => {
        const r = parseFloat(b.dataset.rate) || 1.05;
        setTtsRate(r);
        sec.querySelectorAll('#agy-tts-rates .agy-tts-rate').forEach(x => x.classList.toggle('active', x === b));
      };
    });
    sec.querySelectorAll('.agy-cm-row[data-idx]').forEach((row) => {
      const m = cachedModels[Number(row.dataset.idx)];
      if (!m) return;
      row.querySelector('[data-act="toggle"]').onclick = async (e) => {
        const sw = e.currentTarget;
        const nextEnabled = !(m.enabled !== false);
        sw.classList.toggle('on', nextEnabled);
        try {
          await rpc('storage:save-custom-model', { ...m, enabled: nextEnabled });
          m.enabled = nextEnabled;
          triggerNativeModelRefresh();
        } catch (_) {
          sw.classList.toggle('on', !nextEnabled);
        }
      };
      row.querySelector('[data-act="edit"]').onclick = () => openModelModal(m);
      row.querySelector('[data-act="del"]').onclick = () => openConfirmDelete(m);
    });
  }

  function findModelsMount() {
    const nodes = Array.from(document.querySelectorAll('h1,h2,h3,h4,div,span,button'));
    // Never inject into the quick chat "< Usage" quota drawer
    const isUsageDrawer = nodes.some((n) =>
      n.children.length === 0 &&
      /^Usage$/i.test((n.textContent || '').trim()) &&
      !n.closest('#agy-custom-models-section')
    );
    if (isUsageDrawer) return null;

    // Only mount inside Settings -> Models (has Model Credits or Models & Usage or Back + Claude and GPT models)
    const hasBack = nodes.some((n) =>
      n.children.length === 0 && /^Back$/i.test((n.textContent || '').trim())
    );
    const anchor = nodes.find((n) =>
      n.children.length === 0 &&
      /^(Model Credits|Models & Usage|Claude and GPT models)$/i.test((n.textContent || '').trim()) &&
      !n.closest('#agy-custom-models-section')
    );
    if (!anchor) return null;
    if (/^Claude and GPT models$/i.test((anchor.textContent || '').trim()) && !hasBack) {
      return null;
    }

    // Climb to the scrollable Settings container, then prefer its padded inner content wrapper
    let scroller = anchor.parentElement;
    while (scroller && scroller !== document.body) {
      const cls = typeof scroller.className === 'string' ? scroller.className : '';
      if (cls.includes('overflow-y-auto') || cls.includes('overflow-auto')) break;
      scroller = scroller.parentElement;
    }
    if (!scroller || scroller === document.body) return null;

    // If the scroller has a single inner content wrapper that holds the cards, append inside it so padding aligns pixel-perfectly
    const inner = scroller.firstElementChild;
    if (inner && inner.contains(anchor) && inner.id !== 'agy-custom-models-section') {
      return inner;
    }
    return scroller;
  }

  function ensureMounted() {
    const mount = findModelsMount();
    const existing = document.getElementById('agy-custom-models-section');
    if (!mount) {
      if (existing) existing.remove();
      return;
    }
    if (mount.querySelector('#agy-custom-models-section')) return;
    if (existing) existing.remove();
    injectStyles();
    const sec = document.createElement('div');
    sec.id = 'agy-custom-models-section';
    // Match sibling horizontal inset if mount itself has 0 horizontal padding
    const cs = window.getComputedStyle(mount);
    const padL = parseFloat(cs.paddingLeft) || 0;
    const padR = parseFloat(cs.paddingRight) || 0;
    if (padL < 8 && padR < 8) {
      sec.style.paddingLeft = '20px';
      sec.style.paddingRight = '20px';
    }
    mount.appendChild(sec);
    renderSection();
    refreshModels();
  }

  function classifyNoteClass(tag) {
    const t = String(tag || '').toLowerCase();
    if (/suy lu[aậ]n/.test(t)) return 'agy-note-reason';
    if (/code|l[aậ]p tr[iì]nh/.test(t)) return 'agy-note-code';
    if (/chat|[aả]nh/.test(t)) return 'agy-note-chat';
    if (/[đd]a n[aă]ng|[đd][oọ]c d[aà]i/.test(t)) return 'agy-note-multi';
    if (/chuy[eê]n s[aâ]u/.test(t)) return 'agy-note-deep';
    if (/d[uự] ph[oò]ng|t[uự] ch[oọ]n/.test(t)) return 'agy-note-backup';
    if (/h[oỏ]i [đd][aá]p|nhanh/.test(t)) return 'agy-note-fast';
    return '';
  }

  function decorateElementNote(el) {
    if (!el || !el.firstChild || el.firstChild.nodeType !== 3) return;
    const textNode = el.firstChild;
    const raw = textNode.nodeValue || '';
    if (raw.indexOf('[') === -1 && raw.indexOf('(') === -1) return;

    // Parse: "<MainName> (<SubLabel>) [<Note>]" (subLabel and note each optional)
    const m = raw.match(/^(.+?)(?:\s+(\([^)]+\)))?(?:\s+(\[[^\]]+\]))\s*$/)
      || raw.match(/^(.+?)\s+(\([^)]+\))\s*$/);
    if (!m) return;

    const mainName = (m[1] || '').trim();
    const subLabel = m[2] || '';
    const noteTag = m[3] || '';
    if (!mainName || (!subLabel && !noteTag)) return;

    // Keep React's original text node intact to prevent reconciliation errors
    textNode.nodeValue = mainName;
    el.classList.add('agy-model-bold');

    let subEl = el.querySelector(':scope > span.agy-model-sub');
    if (subLabel) {
      if (!subEl) {
        subEl = document.createElement('span');
        subEl.className = 'agy-model-sub';
        el.appendChild(subEl);
      }
      subEl.textContent = subLabel;
    } else if (subEl) {
      subEl.remove();
    }

    let badge = el.querySelector(':scope > span.agy-model-note');
    if (noteTag) {
      if (!badge) {
        badge = document.createElement('span');
        el.appendChild(badge);
      } else if (subEl && badge.previousSibling !== subEl) {
        el.appendChild(badge);
      }
      const cls = classifyNoteClass(noteTag);
      badge.className = cls ? ('agy-model-note ' + cls) : 'agy-model-note';
      badge.textContent = noteTag;
    } else if (badge) {
      badge.remove();
    }
  }

  function decorateModelTags() {
    const panels = document.querySelectorAll('[data-testid="model-selector-panel"]');
    panels.forEach((panel) => {
      const nodes = panel.querySelectorAll('span, div, button');
      for (let i = 0; i < nodes.length; i++) {
        const el = nodes[i];
        if (el.firstChild && el.firstChild.nodeType === 3) {
          const v = el.firstChild.nodeValue || '';
          if (v.indexOf('[') !== -1 || v.indexOf('(') !== -1) {
            decorateElementNote(el);
          }
        }
      }
    });
    const cmNames = document.querySelectorAll('#agy-custom-models-section .agy-cm-name');
    for (let i = 0; i < cmNames.length; i++) {
      decorateElementNote(cmNames[i]);
    }
  }

  // --- Native & Web Fallback TTS Controller ---
  const TTS_AUTO_KEY = 'agy_tts_auto_v1';
  const TTS_RATE_KEY = 'agy_tts_rate_v1';
  const TTS_VOICE_KEY = 'agy_tts_voice_v1';
  // Idle/paused: clean 18px speaker icon matching adjacent Copy/Like/Dislike icons
  const ICON_TTS_IDLE = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 5 7.5 9.5 3 9.5 3 14.5 7.5 14.5 13 19 13 5"/></svg>';
  // Playing: 18px speaker + 3 animated pulsing soundwave bars
  const ICON_TTS_WAVES = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polygon points="11 5 6 9.5 2 9.5 2 14.5 6 14.5 11 19 11 5"/><line class="agy-w1" x1="15" y1="9" x2="15" y2="15"/><line class="agy-w2" x1="18.5" y1="6.5" x2="18.5" y2="17.5"/><line class="agy-w3" x1="22" y1="9.5" x2="22" y2="14.5"/></svg>';
  const ICON_FAB_PAUSE = '<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="5" width="4" height="14" rx="1.2"/><rect x="14" y="5" width="4" height="14" rx="1.2"/></svg>';
  const ICON_FAB_PLAY = '<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" style="margin-left:2px"><polygon points="6 4 20 12 6 20 6 4"/></svg>';

  let ttsState = 'idle'; // 'idle' | 'playing' | 'paused'
  let ttsSpeaking = false;
  let ttsActiveId = '';
  let ttsSeq = 0;
  let ttsBootReady = false;
  const ttsSeenBars = new WeakSet();

  function isAutoTtsEnabled() {
    try { return localStorage.getItem(TTS_AUTO_KEY) === '1'; } catch (_) { return false; }
  }
  function setAutoTtsEnabled(on) {
    try { localStorage.setItem(TTS_AUTO_KEY, on ? '1' : '0'); } catch (_) {}
  }
  function getTtsVoice() {
    const android = window.Android || window.AndroidBridge;
    if (android && typeof android.ttsGetVoice === 'function') {
      try { const v = String(android.ttsGetVoice() || '').trim(); if (v) return v; } catch (_) {}
    }
    try { return localStorage.getItem(TTS_VOICE_KEY) || 'gemini:Aoede'; } catch (_) { return 'gemini:Aoede'; }
  }
  function setTtsVoice(voice) {
    const v = String(voice || 'gemini:Aoede').trim();
    try { localStorage.setItem(TTS_VOICE_KEY, v); } catch (_) {}
    const android = window.Android || window.AndroidBridge;
    if (android && typeof android.ttsSetVoice === 'function') {
      try { android.ttsSetVoice(v); } catch (_) {}
    }
  }
  function getTtsRate() {
    const android = window.Android || window.AndroidBridge;
    if (android && typeof android.ttsGetRate === 'function') {
      try { const r = Number(android.ttsGetRate()); if (r >= 0.75 && r <= 2.0) return r; } catch (_) {}
    }
    try { const s = parseFloat(localStorage.getItem(TTS_RATE_KEY) || '1.05'); return isFinite(s) ? s : 1.05; } catch (_) { return 1.05; }
  }
  function setTtsRate(rate) {
    try { localStorage.setItem(TTS_RATE_KEY, String(rate)); } catch (_) {}
    const android = window.Android || window.AndroidBridge;
    if (android && typeof android.ttsSetRate === 'function') {
      try { android.ttsSetRate(rate); } catch (_) {}
    }
  }

  function ensureTtsFab() {
    let fab = document.getElementById('agy-tts-fab');
    if (fab) return fab;
    fab = document.createElement('button');
    fab.id = 'agy-tts-fab';
    fab.type = 'button';
    fab.setAttribute('aria-label', 'Tạm dừng / Đọc tiếp');
    fab.title = 'Chạm: Tạm dừng / Nghe tiếp · Giữ: Tắt hẳn';
    let holdTimer = null;
    let held = false;
    const startHold = () => {
      held = false;
      clearTimeout(holdTimer);
      holdTimer = setTimeout(() => {
        held = true;
        ttsStop();
      }, 520);
    };
    const cancelHold = () => { clearTimeout(holdTimer); };
    fab.addEventListener('pointerdown', startHold);
    fab.addEventListener('pointerup', cancelHold);
    fab.addEventListener('pointercancel', cancelHold);
    fab.addEventListener('pointerleave', cancelHold);
    fab.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (held) { held = false; return; }
      ttsTogglePause();
    });
    document.body.appendChild(fab);
    return fab;
  }

  function updateTtsButtonsUi() {
    document.querySelectorAll('.agy-tts-btn').forEach((btn) => {
      const isActive = ttsState !== 'idle' && btn.dataset.ttsId === ttsActiveId;
      const isPlaying = isActive && ttsState === 'playing';
      const isPaused = isActive && ttsState === 'paused';
      btn.classList.toggle('speaking', isPlaying);
      btn.classList.toggle('paused', isPaused);
      btn.innerHTML = isPlaying ? ICON_TTS_WAVES : ICON_TTS_IDLE;
      btn.setAttribute('aria-label', isPlaying ? 'Dừng đọc' : (isPaused ? 'Đọc tiếp' : 'Đọc câu trả lời'));
      btn.title = isPlaying ? 'Dừng đọc' : (isPaused ? 'Đọc tiếp' : 'Đọc câu trả lời');
    });
    const fab = ensureTtsFab();
    if (ttsState === 'playing') {
      fab.classList.add('visible');
      fab.classList.remove('paused');
      fab.innerHTML = ICON_FAB_PAUSE;
      fab.setAttribute('aria-label', 'Tạm dừng đọc');
    } else if (ttsState === 'paused') {
      fab.classList.add('visible', 'paused');
      fab.innerHTML = ICON_FAB_PLAY;
      fab.setAttribute('aria-label', 'Đọc tiếp');
    } else {
      fab.classList.remove('visible', 'paused');
    }
  }

  window.__agyTtsState = function (stateOrBool, msgId) {
    if (typeof stateOrBool === 'boolean') {
      ttsState = stateOrBool ? 'playing' : 'idle';
    } else {
      const s = String(stateOrBool || 'idle');
      ttsState = (s === 'playing' || s === 'paused') ? s : 'idle';
    }
    ttsSpeaking = ttsState === 'playing';
    ttsActiveId = ttsState === 'idle' ? '' : String(msgId || ttsActiveId || '');
    updateTtsButtonsUi();
  };

  function ttsStop() {
    const android = window.Android || window.AndroidBridge;
    if (android && typeof android.ttsStop === 'function') {
      try { android.ttsStop(); } catch (_) {}
    }
    if (window.speechSynthesis) {
      try { window.speechSynthesis.cancel(); } catch (_) {}
    }
    window.__agyTtsState('idle', '');
  }

  function ttsPause() {
    const android = window.Android || window.AndroidBridge;
    if (android && typeof android.ttsPause === 'function') {
      try { android.ttsPause(); return; } catch (_) {}
    }
    if (window.speechSynthesis) {
      try { window.speechSynthesis.pause(); } catch (_) {}
    }
    window.__agyTtsState('paused', ttsActiveId);
  }

  function ttsResume() {
    const android = window.Android || window.AndroidBridge;
    if (android && typeof android.ttsResume === 'function') {
      try { android.ttsResume(); return; } catch (_) {}
    }
    if (window.speechSynthesis) {
      try { window.speechSynthesis.resume(); } catch (_) {}
    }
    window.__agyTtsState('playing', ttsActiveId);
  }

  function ttsTogglePause() {
    if (ttsState === 'playing') ttsPause();
    else if (ttsState === 'paused') ttsResume();
  }

  function ttsSpeakText(text, msgId) {
    const clean = String(text || '').trim();
    if (!clean) return;
    const id = String(msgId || ('tts_' + (++ttsSeq)));
    const android = window.Android || window.AndroidBridge;
    if (android && typeof android.ttsSpeak === 'function') {
      try {
        android.ttsSpeak(clean, id);
        return;
      } catch (_) {}
    }
    if (window.speechSynthesis && typeof SpeechSynthesisUtterance === 'function') {
      try {
        window.speechSynthesis.cancel();
        const u = new SpeechSynthesisUtterance(clean);
        u.lang = 'vi-VN';
        u.rate = getTtsRate();
        u.onstart = () => window.__agyTtsState('playing', id);
        u.onend = () => window.__agyTtsState('idle', '');
        u.onerror = () => window.__agyTtsState('idle', '');
        window.__agyTtsState('playing', id);
        window.speechSynthesis.speak(u);
      } catch (_) {
        window.__agyTtsState('idle', '');
      }
    }
  }

  function cleanTextForSpeech(rootEl) {
    if (!rootEl) return '';
    const clone = rootEl.cloneNode(true);
    clone.querySelectorAll('button, svg, style, script, nav, [role="tooltip"], .agy-tts-btn').forEach(n => n.remove());
    clone.querySelectorAll('pre').forEach((pre) => {
      const sp = document.createElement('span');
      sp.textContent = ' (có một đoạn mã). ';
      pre.replaceWith(sp);
    });
    let txt = (clone.innerText || clone.textContent || '');
    txt = txt
      .replace(/https?:\/\/\S+/gi, ' đường dẫn ')
      .replace(/[`*_~#>|]/g, ' ')
      .replace(/\s*\n+\s*/g, '. ')
      .replace(/\.{2,}/g, '.')
      .replace(/\s{2,}/g, ' ')
      .trim();
    return txt;
  }

  function findMessageContentForBar(bar) {
    let cur = bar.parentElement;
    for (let depth = 0; cur && cur !== document.body && depth < 7; depth++) {
      const barsInside = cur.querySelectorAll('button[aria-label="Bad response"]').length;
      if (barsInside > 1) break;
      const prose = cur.querySelector('.prose, [class*="markdown"], [data-testid*="message"]');
      if (prose && (prose.innerText || '').trim().length > 10) {
        return prose;
      }
      if ((cur.innerText || '').trim().length > 20) {
        const prev = cur.previousElementSibling;
        if (prev && (prev.innerText || '').trim().length > 15 && !prev.querySelector('button[aria-label="Bad response"]')) {
          return prev;
        }
        return cur;
      }
      cur = cur.parentElement;
    }
    return bar.parentElement;
  }

  function injectTtsButtons() {
    const badBtns = document.querySelectorAll('button[aria-label="Bad response"]');
    for (let i = 0; i < badBtns.length; i++) {
      const badBtn = badBtns[i];
      const bar = badBtn.parentElement;
      if (!bar) continue;
      if (bar.querySelector('.agy-tts-btn')) continue;

      const ttsId = 'msg_' + (++ttsSeq);
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'agy-tts-btn';
      btn.dataset.ttsId = ttsId;
      btn.innerHTML = ICON_TTS_IDLE;
      btn.setAttribute('aria-label', 'Đọc câu trả lời');
      btn.title = 'Đọc câu trả lời';
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        if (ttsActiveId === ttsId && ttsState === 'playing') {
          ttsStop();
          return;
        }
        if (ttsActiveId === ttsId && ttsState === 'paused') {
          ttsResume();
          return;
        }
        const contentEl = findMessageContentForBar(bar);
        const text = cleanTextForSpeech(contentEl);
        if (text) ttsSpeakText(text, ttsId);
      });
      badBtn.insertAdjacentElement('afterend', btn);

      if (!ttsSeenBars.has(bar)) {
        ttsSeenBars.add(bar);
        if (ttsBootReady && isAutoTtsEnabled() && i === badBtns.length - 1) {
          setTimeout(() => {
            const contentEl = findMessageContentForBar(bar);
            const text = cleanTextForSpeech(contentEl);
            if (text && text.length > 5) ttsSpeakText(text, ttsId);
          }, 350);
        }
      }
    }
  }

  // --- Offline TinyASR Mic Controller (wires native composer mic button) ---
  let asrState = 'idle'; // 'idle' | 'loading' | 'listening'
  let asrBaseText = '';
  let asrToastTimer = null;

  function showAsrToast(msg, autoHideMs) {
    let el = document.getElementById('agy-asr-toast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'agy-asr-toast';
      document.body.appendChild(el);
    }
    clearTimeout(asrToastTimer);
    if (!msg) {
      el.classList.remove('visible');
      return;
    }
    el.textContent = msg;
    el.classList.add('visible');
    if (autoHideMs > 0) {
      asrToastTimer = setTimeout(() => { el.classList.remove('visible'); }, autoHideMs);
    }
  }

  function findChatComposer() {
    // Prefer Lexical/contenteditable chat input box, fallback to visible textarea
    const editables = Array.from(document.querySelectorAll('[contenteditable="true"]'))
      .filter(el => el.offsetParent !== null && !el.closest('#agy-custom-models-section'));
    if (editables.length) return editables[editables.length - 1];
    const textareas = Array.from(document.querySelectorAll('textarea'))
      .filter(el => el.offsetParent !== null && !el.closest('.agy-cm-modal'));
    if (textareas.length) return textareas[textareas.length - 1];
    return null;
  }

  function getComposerText(el) {
    if (!el) return '';
    if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') return (el.value || '').trim();
    return (el.innerText || el.textContent || '').trim();
  }

  function setComposerText(el, fullText) {
    if (!el) return;
    if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') {
      const proto = el.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
      if (setter) setter.call(el, fullText);
      else el.value = fullText;
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return;
    }
    try {
      el.focus();
      const sel = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(el);
      sel.removeAllRanges();
      sel.addRange(range);
      document.execCommand('insertText', false, fullText);
    } catch (_) {
      el.textContent = fullText;
      el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: fullText }));
    }
  }

  function updateMicButtonsUi() {
    document.querySelectorAll('.agy-asr-mic').forEach((btn) => {
      btn.classList.toggle('listening', asrState === 'listening');
      btn.classList.toggle('loading', asrState === 'loading');
      btn.title = asrState === 'listening' ? 'Đang nghe offline (bấm để dừng)' : 'Nhập giọng nói offline (TinyASR)';
    });
  }

  window.__agyAsrEvent = function (type, payload) {
    if (type === 'state') {
      asrState = String(payload || 'idle');
      updateMicButtonsUi();
      if (asrState === 'idle') {
        showAsrToast('', 0);
      }
      return;
    }
    if (type === 'status') {
      const persist = (asrState === 'loading' || asrState === 'listening');
      showAsrToast(String(payload || ''), persist ? 0 : 2800);
      return;
    }
    if (type === 'partial' || type === 'final') {
      const spoken = String(payload || '').trim();
      if (!spoken) return;
      const composer = findChatComposer();
      if (!composer) return;
      const combined = asrBaseText ? (asrBaseText + ' ' + spoken) : spoken;
      setComposerText(composer, combined);
      if (type === 'final') {
        showAsrToast('Đã nhận diện xong', 1600);
      }
    }
  };

  function wireNativeMicButtons() {
    const btns = document.querySelectorAll('button[aria-label="Record voice memo"], button[aria-label="Stop recording"]');
    for (let i = 0; i < btns.length; i++) {
      const btn = btns[i];
      if (!btn.classList.contains('agy-asr-mic')) {
        btn.classList.add('agy-asr-mic');
      }
      if (btn.dataset.agyAsrWired === '1') continue;
      btn.dataset.agyAsrWired = '1';
      btn.addEventListener('click', (e) => {
        const android = window.Android || window.AndroidBridge;
        if (!android || typeof android.asrToggle !== 'function') return;
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation();
        if (asrState === 'idle') {
          const composer = findChatComposer();
          asrBaseText = getComposerText(composer);
        }
        try {
          android.asrToggle('vi');
        } catch (err) {
          showAsrToast('Lỗi Mic: ' + err.message, 2800);
        }
      }, true);
    }
    updateMicButtonsUi();
  }

  // Observe DOM changes lightly (debounced) to mount whenever Settings -> Models or Usage opens
  let timer = null;
  let rafId = 0;
  const obs = new MutationObserver(() => {
    if (!rafId) {
      rafId = window.requestAnimationFrame(() => {
        rafId = 0;
        decorateModelTags();
      });
    }
    if (timer) return;
    timer = setTimeout(() => {
      timer = null;
      ensureMounted();
      decorateModelTags();
      injectTtsButtons();
      wireNativeMicButtons();
    }, 180);
  });

  function boot() {
    injectStyles();
    obs.observe(document.documentElement, { childList: true, subtree: true });
    ensureMounted();
    decorateModelTags();
    injectTtsButtons();
    wireNativeMicButtons();
    // Avoid auto-reading historical messages on initial chat load
    setTimeout(() => { ttsBootReady = true; }, 2000);
    // Pre-warm model list silently in background
    setTimeout(refreshModels, 1200);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
