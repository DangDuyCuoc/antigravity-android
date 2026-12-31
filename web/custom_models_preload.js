/* Antigravity Android — Native Vietnamese Custom Models UI (v3.8.3)
 * Đồng bộ 100% bố cục, font chữ, màu sắc với giao diện gốc Antigravity.
 * Nói chuyện trực tiếp với vahapogut/antigravity-add-model v2.3.0 qua AndroidBridge.addonRpcAsync.
 */
(function () {
  if (window.__AGY_VN_CUSTOM_MODELS_LOADED__) return;
  window.__AGY_VN_CUSTOM_MODELS_LOADED__ = true;

  const PRESETS = [
    { id: 'google', label: 'Google Gemini API', provider: 'google', apiFormat: 'google', apiUrl: 'https://generativelanguage.googleapis.com/v1beta', sampleModel: 'gemini-3-flash-preview' },
    { id: 'github', label: 'GitHub Models (GPT-4.1 / 4o Free)', provider: 'openai', apiFormat: 'openai', apiUrl: 'https://models.github.ai/inference', sampleModel: 'openai/gpt-4.1' },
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
      pending.set(id, { resolve, reject });
      try {
        android.addonRpcAsync(token, id, String(channel), JSON.stringify(args));
      } catch (err) {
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
    const fallbackOptions = cachedModels
      .filter(m => !existingModel || m.name !== existingModel.name)
      .map(m => `<option value="${escapeAttr(m.name)}" ${selectedFb === m.name ? 'selected' : ''}>${escapeHtml(m.displayName || m.externalModelName)}</option>`)
      .join('');

    const initUrl = isEdit ? (existingModel.apiUrl || '') : (draft.url !== undefined ? draft.url : initialPreset.apiUrl);
    const initKey = isEdit ? '' : (draft.key || '');
    const initId = isEdit ? (existingModel.externalModelName || '') : (draft.id || '');
    const initName = isEdit ? (existingModel.displayName || '') : (draft.name || '');

    backdrop.innerHTML = `
      <div class="agy-cm-modal">
        <h3>${isEdit ? 'Chỉnh sửa Model API' : 'Thêm Model API'}</h3>

        <div class="agy-cm-field">
          <label>Nhà cung cấp</label>
          <select class="agy-cm-select" id="agy-f-preset">
            ${PRESETS.map(p => `<option value="${p.id}" ${p.id === initialPreset.id ? 'selected' : ''}>${escapeHtml(p.label)}</option>`).join('')}
          </select>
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
          <select class="agy-cm-select" id="agy-f-fallback">
            <option value="">Không dùng</option>
            ${fallbackOptions}
          </select>
        </div>

        <div class="agy-cm-status" id="agy-f-status"></div>

        <div class="agy-cm-footer">
          <button type="button" class="agy-cm-btn-sec" id="agy-f-test" style="margin-right:auto">Kiểm tra</button>
          <button type="button" class="agy-cm-btn-sec" id="agy-f-cancel">Huỷ</button>
          <button type="button" class="agy-cm-btn-primary" id="agy-f-save">Lưu</button>
        </div>
      </div>
    `;

    backdrop.addEventListener('click', (e) => { if (e.target === backdrop) backdrop.remove(); });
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

    // Quét danh sách model từ API
    $('#agy-f-scan').onclick = async () => {
      const payload = buildPayload();
      if (!payload.apiUrl) { setStatus('Vui lòng nhập Địa chỉ API trước.', 'err'); return; }
      const btn = $('#agy-f-scan');
      btn.disabled = true;
      btn.textContent = '...';
      setStatus('Đang quét danh sách model...', '');
      try {
        const res = await rpc('storage:discover-models', {
          provider: payload.provider,
          apiFormat: payload.apiFormat,
          apiUrl: payload.apiUrl,
          apiKey: payload.apiKey || undefined,
          existingModelName: isEdit ? existingModel.name : undefined,
        });
        const list = Array.isArray(res) ? res : (res?.models || []);
        if (!list.length) {
          setStatus(res?.error || 'Hãng này không hỗ trợ quét danh sách — hãy nhập Mã Model trực tiếp.', 'err');
        } else {
          setStatus(`Tìm thấy ${list.length} model — chạm để chọn:`, 'ok');
          const box = $('#agy-f-disc');
          box.innerHTML = '';
          list.slice(0, 60).forEach((item) => {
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

    sec.innerHTML = `
      <div class="agy-cm-hdr">
        <span class="agy-cm-title">Model API Ngoài</span>
        <button type="button" class="agy-cm-btn-primary" id="agy-cm-add-btn">+ Thêm Model</button>
      </div>
      <div class="agy-cm-card">${listHtml}</div>
    `;

    sec.querySelector('#agy-cm-add-btn').onclick = () => openModelModal(null);
    sec.querySelectorAll('.agy-cm-row').forEach((row) => {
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

  // Observe DOM changes lightly (debounced) to mount whenever Settings -> Models or Usage opens
  let timer = null;
  const obs = new MutationObserver(() => {
    if (timer) return;
    timer = setTimeout(() => {
      timer = null;
      ensureMounted();
    }, 180);
  });

  function boot() {
    injectStyles();
    obs.observe(document.documentElement, { childList: true, subtree: true });
    ensureMounted();
    // Pre-warm model list silently in background
    setTimeout(refreshModels, 1200);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
